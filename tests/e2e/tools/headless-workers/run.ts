import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir,readFile,writeFile } from "node:fs/promises";
import { join } from "node:path";
import { promisify } from "node:util";
import { startFakeAnthropicServer } from "../../core/anthropic-server.js";
import { parseAnthropicMessagesRequest } from "../../core/anthropic-protocol.js";
import { createPiFixture } from "../../core/pi-fixture.js";
import { findHarnessRoot } from "../../core/installer.js";
import { startFakeOpenAiServer, type OpenAiResponsesRequest, type OpenAiScenarioResponse } from "../../core/openai-server.js";
import { piRoute, type Turn } from "../staged-pairing/scenario.js";

const exec = promisify(execFile), hash = createHash("sha256").update("workers-1").digest("hex");
const first = "Checked the blue fixture.", second = "Confirmed continued fixture.";
function route(history: readonly Record<string,unknown>[]) {
  const prior = history.filter(m=>m.role==="assistant" && JSON.stringify(m).includes(first)).length;
  if (prior>1 || !history.some(m=>m.role==="user")) throw new Error("unexpected worker history");
  return prior ? second : first;
}
function output(r:OpenAiResponsesRequest):OpenAiScenarioResponse {
  if(!["pi-e2e","codex-e2e"].includes(r.model)) throw new Error("wrong fixture model");
  const answer=route(r.input);
  return {scenario:"workers",checkpoint:answer===first?"start":"resume",output:{type:"message",id:"msg_worker_"+(answer===first?"a":"b"),
    role:"assistant",status:"completed",content:[{type:"output_text",text:answer,annotations:[]}]}};
}
export async function runHeadlessWorkers() {
  const checkout=await findHarnessRoot();
  const nestedTurns=new Map<string,Turn>();
  const shell=process.platform==="win32"?"powershell":"bash";
  let arrived!:()=>void, release!:()=>void;
  const pending=new Promise<void>(resolve=>{arrived=resolve;}), gate=new Promise<void>(resolve=>{release=resolve;});
  const counts:number[][]=[]; let active=0,peak=0;
  const pi=await createPiFixture({scenarioCatalogHash:hash,transition:async r=>{
    const user=r.input.filter(m=>m.role==="user").at(-1);
    const entries=[...JSON.stringify(user).matchAll(/ledger-entry:(\d+)/g)].map(m=>Number(m[1]));
    if(entries.length) {
      active++; peak=Math.max(peak,active); counts.push(entries);
      try {
        if(entries.includes(1)){arrived();await gate;}
        const out=output(r);
        return {...out,checkpoint:"ledger",output:{type:"message",id:"msg_ledger_"+counts.length,role:"assistant",
          status:"completed",content:[{type:"output_text",text:"Ledger "+entries.join(","),annotations:[]}]}};
      } finally {active--;}
    }
    return r.input.some(m=>m.role==="user" && JSON.stringify(m).includes("[PAIR:nested]")) ? piRoute(nestedTurns,shell,r) : output(r);
  }});
  const project=join(pi.root,"worktree"), config=join(pi.root,"claude"), codex=join(pi.root,"codex");
  const openai=await startFakeOpenAiServer({scenarioCatalogHash:hash,transition:output});
  const plans:string[]=[];
  const anthropic=await startFakeAnthropicServer({repoRoot:project,diagnosticsPath:join(pi.root,"observations.json"),
    scenarioCatalogHash:hash,parseRequest:parseAnthropicMessagesRequest,transition:req=>{
      if(req.messages.some(m=>m.role==="user" && JSON.stringify(m.content).includes("[DENIAL-CHECK]"))) {
        const blocks=req.messages.flatMap(m=>Array.isArray(m.content)?m.content:[]);
        const result=blocks.filter(b=>b.type==="tool_result");
        const calls=blocks.filter(b=>b.type==="tool_use");
        const id="toolu_worker_denial";
        if(!calls.length && !result.length && req.tools.some(t=>t.name==="Bash"))
          return {scenario:"worker-denial",checkpoint:"requested",messageId:"msg_worker_deny_1",stopReason:"tool_use",
            content:[{type:"tool_use",id,name:"Bash",input:{command:"printf harmless > worker-denied.txt",description:"Exercise the isolated fixture denial"}}]};
        if(calls.length!==1 || result.length!==1 || result[0]?.tool_use_id!==id || !result[0]?.is_error)throw new Error("expected native tool denial");
        return {scenario:"worker-denial",checkpoint:"denied",messageId:"msg_worker_deny_2",stopReason:"end_turn",
          content:[{type:"text",text:"The requested operation was not permitted."}]};
      }
      const answer=route(req.messages as unknown as Record<string,unknown>[]);
      plans.push(answer);
      return {scenario:"workers",checkpoint:answer===first?"start":"resume",messageId:"msg_worker_"+plans.length,
        stopReason:"end_turn",content:[{type:"text",text:answer}]};
    }});
  try {
    await Promise.all([project,config,codex].map(p=>mkdir(p)));
    await exec("git",["init","--quiet",project]);
    const settings=join(pi.workspace.agentDir,"settings.json");
    await writeFile(settings,JSON.stringify({...JSON.parse(await readFile(settings,"utf8")),defaultProvider:"harness-e2e",
      defaultModel:"pi-e2e",defaultTools:["read",shell]}));
    const modelSettings=JSON.parse(await readFile(join(pi.workspace.agentDir,"models.json"),"utf8"));
    const piProvider=Object.keys(modelSettings.providers)[0]!;
    modelSettings.providers[piProvider].apiKey="$WORKER_PI_KEY";
    await writeFile(join(pi.workspace.agentDir,"models.json"),JSON.stringify(modelSettings));
    await writeFile(join(codex,"config.toml"),['model = "codex-e2e"','model_provider = "fixture"','sandbox_mode = "read-only"',
      '[model_providers.fixture]','name = "Fixture"','base_url = '+JSON.stringify(openai.baseUrl),'env_key = "WORKER_CODEX_KEY"',
      'wire_api = "responses"','request_max_retries = 0','stream_max_retries = 0'].join("\n"));
    const env={...pi.workspace.env, WORKER_PI_KEY:pi.workspace.env.HARNESS_E2E_PI_KEY, CLAUDE_CONFIG_DIR:config,CODEX_HOME:codex,WORKER_CODEX_KEY:openai.authToken,
      ANTHROPIC_BASE_URL:anthropic.baseUrl,ANTHROPIC_AUTH_TOKEN:anthropic.authToken,CLAUDE_CODE_MAX_RETRIES:"0",
      DISABLE_AUTOUPDATER:"1",DISABLE_UPDATES:"1",CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC:"1",
      HTTPS_PROXY:"http://127.0.0.1:1",HTTP_PROXY:"http://127.0.0.1:1",ALL_PROXY:"http://127.0.0.1:1"};
    let binary=process.env.HARNESS_CHANNEL_TEST_BINARY;
    if(!binary) {
      const venv=join(pi.root,"runtime"), win=process.platform==="win32", bin=join(venv,win?"Scripts":"bin");
      await exec("uv",["venv",venv]);
      await exec("uv",["pip","install","--python",join(bin,win?"python.exe":"python"),join(checkout,"harness/productivity/subagents/runtime")]);
      binary=join(bin,win?"harness.exe":"harness");
    }
    const cli=async(...args:string[])=>{
      try { return JSON.parse((await exec(binary!,["worker",...args],{env,cwd:project,timeout:80_000})).stdout); }
      catch(e) {const err=e as {stdout?:string;stderr?:string;code?:number}; const state=JSON.parse(err.stdout||err.stderr||"{}");
        throw new Error("worker "+args[0]+": "+JSON.stringify({code:err.code,state:state.state,reason:state.reason,error:state.error,events:state.runs?.at(-1)?.events}));}
    };
    const f=join(project,"task.txt"); await writeFile(f,"Check the color fixture.");
    // Launch from three separate short-lived parent processes; start returns before inference.
    const providers=["claude","codex","pi"];
    const starts=await Promise.all(providers.map(p=>cli("start","--provider",p,"--root",project,"--file",f,
      ...(p==="claude"?["--already-trusted-root","--model","claude-fixture"]:p==="pi"?["--model",piProvider+"/pi-e2e"]:[]))));
    for(let i=0;i<starts.length;i++) {
      const s=starts[i], p=providers[i];
      try {
        const firstResult=await cli("wait",s.channel,s.receipt,"--position","1","--timeout","55");
        assert.equal(firstResult.result.answer,first);
        assert.equal(firstResult.native_bound,true);
        const follow=await cli("follow",s.channel,s.receipt,"--file",f);
        const resumed=await cli("wait",s.channel,s.receipt,"--position",String(follow.position),"--timeout","55");
        assert.equal(resumed.result.answer,second);
        assert.equal(resumed.result.run,2);
        assert.equal((await cli("result",s.channel,s.receipt,"--position","1")).result.answer,first);
      } catch(e) {throw new Error(p+": "+(e as Error).message+"; server requests "+JSON.stringify([plans.length,openai.assertions().observations.length,pi.assertions().observations.length]));}
    }
    assert.deepEqual(plans,[first,second]);
    for(const obs of [openai.assertions().observations,pi.assertions().observations]) assert.deepEqual(obs.map(o=>o.checkpoint),["start","resume"]);
    // Inside a native Pi turn, the fixture's single bounded native tool action
    // invokes the installed worker helper. It cannot grant a different
    // provider, another root, or another nesting level. No command from model
    // output is interpreted by the worker protocol.
    const src=join(checkout,"harness/productivity/subagents/staged"),py=process.platform==="win32"?"python":"python3";
    const skillRoot=join(pi.workspace.agentDir,"skills");
    await exec(py,[join(src,"stage.py"),"--runtime",binary,"--skills-root",skillRoot,"--provider","pi"],{env,cwd:project});
    const grandchild=join(project,"grandchild.txt");
    await writeFile(grandchild,"Check the color fixture.");
    await writeFile(join(project,"nested.py"),[
      "import json,subprocess,sys","from pathlib import Path","root=Path.cwd()",
      "import os","cmd=[sys.executable,str(Path(os.environ['PI_CODING_AGENT_DIR'])/'skills/subagents-toolkit/scripts/worker.py')]",
      "args=['--root',str(root),'--file',str(root/'grandchild.txt')]",
      "for restricted in (['--provider','pi'],['--provider','codex','--allow-child','pi']):",
      " p=subprocess.run(cmd+['start']+restricted+args,capture_output=True)",
      " assert p.returncode==3 and json.loads(p.stderr.splitlines()[-1])['error']=='denied'",
      "p=subprocess.run(cmd+['start','--provider','codex']+args,capture_output=True,check=True)",
      "again=subprocess.run(cmd+['start','--provider','codex']+args,capture_output=True)",
      "assert again.returncode==3 and json.loads(again.stderr.splitlines()[-1])['error']=='denied'",
      "e=json.loads(p.stdout); ref=[e['channel'],e['receipt']]",
      "r=json.loads(subprocess.check_output(cmd+['wait']+ref+['--position','1','--timeout','30']))",
      "assert r['result']['run']==1 and r['result']['answer']=='Checked the blue fixture.'",
      "print(json.dumps({'channel':e['channel'],'position':r['result']['through']}))",
    ].join("\n"));
    let childId=""; nestedTurns.set("nested",{step:()=>({command:py+" nested.py",observe:e=>{
      assert.equal(e.position,1); childId=e.channel;
    }}),answer:"Verified the explicit nested result."});
    await writeFile(f,"[PAIR:nested]");
    const lead=await cli("start","--provider","pi","--root",project,"--file",f,"--allow-child","codex","--model",piProvider+"/pi-e2e","--skill","subagents-toolkit");
    assert.equal((await cli("wait",lead.channel,lead.receipt,"--position","1","--timeout","55")).result.answer,"Verified the explicit nested result.");
    assert.match(childId,/^[0-9a-f]{32}$/); assert.notEqual(childId,lead.channel);
    assert.deepEqual(openai.assertions().observations.map(o=>o.checkpoint),["start","resume","start"]);
    assert.deepEqual(pi.assertions().observations.map(o=>o.checkpoint),["start","resume","nested","nested-done"]);
    for(let i=1;i<=5;i++) await writeFile(join(project,"entry"+i),"ledger-entry:"+i);
    const ledger=await cli("start","--provider","pi","--root",project,"--file",join(project,"entry1"),"--model",piProvider+"/pi-e2e");
    const ref=[ledger.channel,ledger.receipt];
    let timer:NodeJS.Timeout|undefined;
    try {await Promise.race([pending,new Promise<never>((_,reject)=>{timer=setTimeout(()=>reject(new Error("ledger did not start")),18000);})]);}
    finally {clearTimeout(timer);}
    const follow=(i:number)=>cli("follow",...ref,"--file",join(project,"entry"+i)).then(d=>({input:i,position:d.position as number}));
    const items=await Promise.all([2,3,4].map(follow));
    const before=await cli("status",...ref); assert.equal(before.state,"running"); assert.equal(before.queued,3);
    const boundary=follow(5); release(); items.push(await boundary);
    const ordered=items.sort((a,b)=>a.position-b.position);
    const final=await cli("wait",...ref,"--position",String(ordered.at(-1)!.position),"--timeout","55");
    assert.deepEqual(counts.flat(),[1,...ordered.map(i=>i.input)]); assert.equal(peak,1);
    assert.equal(final.runs.length,counts.length);assert.equal(final.result.run,counts.length);
    assert.equal((await cli("result",...ref,"--position","1")).result.answer,"Ledger 1");
    assert.equal(pi.assertions().unexpectedRequests,0);
    const n=pi.assertions().inferenceRequests;
    for (const extra of [["--skill","fixture-missing-skill","--model",piProvider+"/pi-e2e"],["--model",piProvider+"/model-never-registered"]]) {
      const e=await cli("start","--provider","pi","--root",project,"--file",f,...extra);
      await assert.rejects(()=>cli("wait",e.channel,e.receipt,"--position","1","--timeout","15"),/state":"failed/);
      assert.equal(pi.assertions().inferenceRequests,n,extra[0]+" must not submit a task");
    }
    assert.equal(pi.assertions().inferenceRequests,n);
    const envNoAuth={...env,WORKER_CODEX_KEY:""};
    const e=JSON.parse((await exec(binary!,["worker","start","--provider","codex","--root",project,"--file",f],{env:envNoAuth,cwd:project})).stdout);
    await assert.rejects(()=>cli("wait",e.channel,e.receipt,"--position","1","--timeout","30"),/state":"failed/);
    // Install a deny-only rule in the *disposable* fixture profile. It is not
    // a product flag or an approval, and the worker must not rewrite it.
    const policy=JSON.stringify({permissions:{deny:["Bash(printf *)"]}});
    await writeFile(join(config,"settings.json"),policy);
    await writeFile(f,"[DENIAL-CHECK]");
    const deny=await cli("start","--provider","claude","--root",project,"--file",f,"--already-trusted-root","--model","claude-fixture");
    await assert.rejects(()=>cli("wait",deny.channel,deny.receipt,"--position","1","--timeout","25"),/state":"failed/);
    assert.deepEqual(anthropic.assertions().observations.slice(-2).map(o=>o.checkpoint),["requested","denied"]);
    assert.equal(await readFile(join(config,"settings.json"),"utf8"),policy);
    await assert.rejects(readFile(join(project,"worker-denied.txt")), {code:"ENOENT"});
  } finally {release();await anthropic.close(); await openai.close(); await pi.close();}
}
