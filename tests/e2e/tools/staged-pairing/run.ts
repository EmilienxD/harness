import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdir, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { promisify } from "node:util";
import { startFakeAnthropicServer } from "../../core/anthropic-server.js";
import { parseAnthropicMessagesRequest } from "../../core/anthropic-protocol.js";
import { isolatedClaudeEnvironment, parseStreamJson, runClaude, validateClaudeCli } from "../../core/claude.js";
import { findHarnessRoot, runFixtureInstaller } from "../../core/installer.js";
import { runCodex } from "../../core/codex.js";
import { startFakeOpenAiServer } from "../../core/openai-server.js";
import { createPiFixture } from "../../core/pi-fixture.js";
import { canonicalMkdtemp } from "../../core/temp.js";
import { catalog, claudeRoute, codexRoute, piRoute, type Endpoint, type Turn } from "./scenario.js";

const exec = promisify(execFile);
const win = process.platform === "win32", shell = win ? "powershell" : "bash";
const python = win ? "python" : "python3";
const quote = (v: string, powershell = false) => "'" + v.replaceAll("'", powershell ? "''" : "'\\''") + "'";
const ref = (e: Endpoint, ps = false) => e.channel + " " + quote(e.receipt, ps);
const pipe = (value: string, cmd: string) => (win ? quote(value, true) : "printf %s " + quote(value)) + " | " + cmd;
const valid = (e: Endpoint) => assert.match(e.channel, /^[0-9a-f]{32}$/);
const saved = (position: number) => (e: Endpoint) => assert.equal(e.position, position);
const bodies = (e: Endpoint) => e.messages?.map(m => m.body.trimEnd());

export async function runStagedPairing(installed?: "project" | "user", parentProvider: "claude" | "chatgpt" = "claude", delivery: "pin" | "wheel" = "pin") {
  const checkout = await findHarnessRoot(), source = join(checkout, "harness/productivity/subagents");
  const ct = new Map<string, Turn>(), pt = new Map<string, Turn>();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-independent-parent-"));
  const project = join(root, "parent"), state = join(root, "shared-state");
  const isCodex = parentProvider === "chatgpt";
  let codex: Awaited<ReturnType<typeof startFakeOpenAiServer>> | undefined;
  let pi: Awaited<ReturnType<typeof createPiFixture>> | undefined;
  let server: Awaited<ReturnType<typeof startFakeAnthropicServer>> | undefined;
  try {
    if (!isCodex) await validateClaudeCli();
    pi = await createPiFixture({scenarioCatalogHash:catalog, transition:req => piRoute(pt, shell, req)});
    const piRoot = pi.workspace.projectRoot;
    const user = installed === "user";
    const home = user ? pi.workspace.env.HOME! : root;
    const config = user ? join(home, ".claude") : join(root, "claude");
    const piSkills = user ? join(pi.workspace.agentDir, "npm/node_modules/harness-pi-subagents/skills").replaceAll("\\", "/")
      : installed ? ".pi/npm/node_modules/harness-pi-subagents/skills" : ".pi/skills";
    const piScript = (skill: string) => python + " " + quote(piSkills + "/" + skill + "/scripts/partner.py", win);
    const parentSkills = user ? join(config, "skills").replaceAll("\\", "/") : isCodex ? ".agents/skills" : ".claude/skills";
    const parentScript = python + " " + (user ? quote(parentSkills + "/subagents-toolkit/scripts/partner.py") : parentSkills + "/subagents-toolkit/scripts/partner.py");
    await mkdir(project); await mkdir(config, {recursive:true});
    if (installed) {
      // Only package acquisition is allowed here. The native CLI turns below use
      // the normal isolated loopback fixtures, never developer settings or auth.
      const env = {...pi.workspace.env, UV_TOOL_DIR:join(root,"uv-tools"), UV_TOOL_BIN_DIR:join(root,"uv-bin"),
        UV_NO_CONFIG:"1", UV_PYTHON_DOWNLOADS:"never", HARNESS_STATE_DIR:state};
      const uvPython = join(checkout, ".venv", win ? "Scripts/python.exe" : "bin/python");
      let catalogue: string | undefined;
      if (delivery === "wheel") {
        const wheelDir = join(root,"wheels");
        catalogue = join(root,"catalogue");
        await exec("uv", ["build","--wheel","--python",uvPython,"--out-dir",wheelDir,join(source,"runtime")], {env, cwd:project});
        const files = (await readdir(wheelDir)).filter(f => f.endsWith(".whl"));
        assert.equal(files.length, 1);
        await exec(uvPython,[join(checkout,"scripts/subagents_candidate.py"),"--wheel",join(wheelDir,files[0]!),
          "--destination",catalogue,"--tool-dir",env.UV_TOOL_DIR],{env, cwd:project});
      }
      for (const [platform, projectRoot] of [[parentProvider, project], ["pi",piRoot]] as const) {
        await runFixtureInstaller({...pi.workspace, projectRoot, env:{...env,UV_PYTHON:uvPython}},
          "install",["subagents"],{platform,scope:installed,...(catalogue ? {catalogueRoot:catalogue} : {})});
      }
    } else {
      let binary = process.env.HARNESS_CHANNEL_TEST_BINARY;
      if (!binary) {
        const venv = join(root, "runtime"), bin = join(venv, win ? "Scripts" : "bin");
        await exec("uv", ["venv", venv]);
        await exec("uv", ["pip", "install", "--python", join(bin, win ? "python.exe" : "python"), join(source, "runtime")]);
        binary = join(bin, win ? "harness.exe" : "harness");
      }
      for (const [platform, skills] of [["pi", join(piRoot, ".pi/skills")], ["claude", join(project, ".claude/skills")]] as const) {
        await exec(python, [join(source, "staged/stage.py"), "--runtime", binary, "--skills-root", skills, "--provider", platform]);
      }
    }
    const settings = join(piRoot, ".pi/settings.json");
    await writeFile(settings, JSON.stringify({...JSON.parse(await readFile(settings, "utf8")), defaultTools:[shell]}));
    pi.workspace.env.HARNESS_STATE_DIR = state;
    // The test driver opens the two providers independently, not via a Harness launcher.
    if (!isCodex) server = await startFakeAnthropicServer({repoRoot:project, diagnosticsPath:join(root,"structural.json"),
      scenarioCatalogHash:catalog, parseRequest:parseAnthropicMessagesRequest, transition:req => claudeRoute(ct, req)});
    const clean = Object.fromEntries(Object.entries(pi.workspace.env).filter(([k]) =>
      ["path","pathext","systemroot","systemdrive","windir","comspec","temp","tmp","programfiles","programfiles(x86)","lang","lc_all","term"].includes(k.toLowerCase())));
    const ce = isolatedClaudeEnvironment(clean, {HOME:home, USERPROFILE:home, APPDATA:config, LOCALAPPDATA:config,
      HARNESS_STATE_DIR:state, CLAUDE_CONFIG_DIR:config, CLAUDE_PROJECT_DIR:project,
      ANTHROPIC_BASE_URL:server?.baseUrl ?? "", ANTHROPIC_AUTH_TOKEN:server?.authToken ?? "", CLAUDE_CODE_MAX_RETRIES:"0",
      DISABLE_AUTOUPDATER:"1", DISABLE_UPDATES:"1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC:"1", CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION:"false",
      ...(process.env.CLAUDE_CODE_GIT_BASH_PATH ? {CLAUDE_CODE_GIT_BASH_PATH:process.env.CLAUDE_CODE_GIT_BASH_PATH} : {})});
    const session = randomUUID();
    const codexHome = join(root,"codex");
    if (isCodex) {
      codex = await startFakeOpenAiServer({scenarioCatalogHash:catalog, transition:req=>codexRoute(ct,project,req)});
      await mkdir(codexHome);
      // Keep sandbox setup off the host temp tree. On Windows the restricted
      // token needs inherited access below the disposable writable root;
      // Python 3.13 mkdir(0700) sets a separate ACL on each new directory.
      await mkdir(join(root,"temp"));
      if (win) await mkdir(join(state,"channels","receipts"),{recursive:true});
      await writeFile(join(codexHome,"config.toml"), [
        'model = "codex-e2e"', 'model_provider = "fixture"', 'sandbox_mode = "workspace-write"',
        'approval_policy = "never"', ...(win ? ['windows.sandbox = "unelevated"'] : []),
        '[sandbox_workspace_write]', 'network_access = false',
        "writable_roots = ["+JSON.stringify(state)+"]", '[shell_environment_policy]', 'inherit = "all"',
        '[model_providers.fixture]', 'name = "Harness loopback"', 'wire_api = "responses"',
        'env_key = "PAIR_KEY"', "base_url = "+JSON.stringify(codex.baseUrl),
        'request_max_retries = 0','stream_max_retries = 0'].join("\n"));
    }
    let codexSession: string | undefined;
    let first = true;
    async function parent(name: string, turn: Turn, instruction = "/subagents-toolkit") {
      ct.set(name,turn);
      if (codex) {
        const env = {...clean, HOME:home,USERPROFILE:home,APPDATA:config,LOCALAPPDATA:config,CODEX_HOME:codexHome,
          TEMP:join(root,"temp"), TMP:join(root,"temp"), TMPDIR:join(root,"temp"),
          HARNESS_STATE_DIR:state,PAIR_KEY:codex.authToken,NO_PROXY:"127.0.0.1,localhost",
          HTTPS_PROXY:"http://127.0.0.1:1",HTTP_PROXY:"http://127.0.0.1:1",ALL_PROXY:"http://127.0.0.1:1"};
        const prompt = (instruction === "/subagents-toolkit" ? "$subagents-toolkit" : instruction) + " [PAIR:"+name+"]";
        const args = codexSession ? ["exec","resume","--json","--skip-git-repo-check",codexSession,prompt]
          : ["exec","--json","--sandbox","workspace-write","--skip-git-repo-check",prompt];
        // Native Windows sandbox initialization can take more than a minute.
        // Keep the timeout bounded and distinguish process timeout from tool denial.
        const startedAt = Date.now();
        const r = await runCodex(args, project,env,240_000);
        const observed = JSON.stringify(codex.assertions().observations.map(o=>o.checkpoint ?? o.diagnostic));
        if (r.timedOut)
          throw new Error(`Codex pairing timed out at ${name} after ${Date.now()-startedAt} ms; ${observed}`);
        if (r.code !== 0 || !codex.assertions().checkpoints.includes(name+"-done"))
          throw new Error(`Codex pairing failed at ${name} (exit ${r.code}, ${Date.now()-startedAt} ms); ${observed}`);
        const events = r.stdout.trim().split(/\r?\n/).map(x=>JSON.parse(x));
        const started = events.find(e=>e.type === "thread.started");
        assert.ok(started?.thread_id);
        if (codexSession) assert.equal(started.thread_id,codexSession);
        codexSession = started.thread_id;
        assert.ok(events.some(e=>e.type === "turn.completed"));
        return;
      }
      const args = [first?"--session-id":"--resume",session,"-p","--verbose","--output-format","stream-json","--prompt-suggestions","false",
        "--tools","Bash","--allowedTools","Bash("+parentScript+" *)","--permission-prompts","none",
        instruction+" [PAIR:"+name+"]"];
      first=false;
      const r = await runClaude(args,project,ce);
      const events = r.stdout.trim() ? parseStreamJson(r.stdout) as {type?:string;subtype?:string;is_error?:boolean;skills?:string[];slash_commands?:string[]}[] : [];
      if (r.code !== 0 || !events.some(e => e.type === "result" && !e.is_error)) {
        throw new Error("Claude pairing turn failed: "+name+"; "+JSON.stringify(server!.assertions().observations.map(o => ({checkpoint:o.checkpoint}))));
      }
      const init = events.find(e => e.type === "system" && e.subtype === "init");
      for (const skill of ["subagents-toolkit","connect-agent","reply-to-agent"]) {
        assert.ok(init?.skills?.includes(skill) || init?.slash_commands?.includes(skill), "Claude did not discover staged skill: "+skill);
      }
      assert.ok(server!.assertions().checkpoints.includes(name+"-done"), "Claude did not finish the staged operation: "+name);
    }
    let rpc = pi.rpc();
    const discover = (await rpc.request("get_commands")).data as {commands:{name:string;source:string;sourceInfo?:{path?:string}}[]};
    for (const name of ["subagents-toolkit","connect-agent","reply-to-agent"]) {
      const command = discover.commands.find(c=>c.name === "skill:"+name && c.source==="skill");
      assert.equal(resolve(command?.sourceInfo?.path ?? ""), resolve(piRoot,piSkills,name,"SKILL.md"));
    }
    async function child(name:string, turn:Turn, prefix="") {
      pt.set(name, turn);
      const r=await rpc.prompt(prefix+" [PAIR:"+name+"]");
      assert.equal(r.status,"success", "Pi failed staged operation: "+name);
      assert.ok(pi!.assertions().checkpoints.includes(name+"-done"));
      return r.toolExecutions.length;
    }
    const brief="Compare the two fixture designs.", update="Constraint added before pairing.", question="Which design?", answer="Choose design B.", correction="Correction: choose design C.";
    await writeFile(join(project,"brief.txt"),brief);
    await writeFile(join(project,"update.txt"),update);
    await writeFile(join(project,"question.txt"),question);
    let a!:Endpoint, b!:Endpoint;
    await parent("invite",{step:()=>({command:parentScript+" invite --file brief.txt",observe:e=>{valid(e); assert.ok(e.invitation); a=e;}}),answer:"Invitation prepared."});
    await parent("preclaim",{step:()=>({command:parentScript+" send "+ref(a)+" --file update.txt",observe:saved(2)}),answer:"Update saved."});
    // The operator supplies only the invitation. A private file models the stdin handoff
    // for interfaces without a separate shell stdin field; no secret in shell argv.
    const inviteFile=join(pi.root,"single-use.invitation");
    await writeFile(inviteFile,a.invitation!+"\n",{flag:"wx",mode:0o600});
    await child("join",{step:()=>({command:piScript("connect-agent")+" connect --file "+quote(inviteFile,win),observe:e=>{
      valid(e); assert.equal(e.channel,a.channel); assert.deepEqual(bodies(e),[brief,update]); b=e;
    }}),answer:"Received."},"/skill:connect-agent "+a.invitation!);
    await rm(inviteFile);
    assert.equal(await child("private-one",{answer:"Private design A discussion."}),0);
    assert.equal(await child("private-two",{answer:answer}),0);
    await parent("question",{step:()=>({command:parentScript+" send "+ref(a)+" --file question.txt",observe:saved(3)}),answer:"Question saved."});
    await child("previous",{step:previous=>{
      if (!previous) return undefined;
      return {command:pipe(previous, piScript("reply-to-agent")+" send "+ref(b,win)),observe:saved(4)};
    },answer:"Handled preceding answer."},"/skill:reply-to-agent send the previous answer");
    await child("read-question",{step:()=>({command:piScript("connect-agent")+" read "+ref(b,win)+" --after 2",observe:e=>assert.deepEqual(bodies(e),[question,answer])}),answer:"Read question."});
    await child("correction",{step:()=>({command:pipe(correction,piScript("reply-to-agent")+" send "+ref(b,win)),observe:saved(5)}),
      answer:"Correction saved."},"/skill:reply-to-agent");
    const amendment="Second correction: compare C against A.";
    await child("amend",{step:()=>({command:pipe(amendment,piScript("reply-to-agent")+" send "+ref(b,win)),observe:saved(6)}),answer:"Second correction saved."},"/skill:reply-to-agent");
    await rpc.close(); rpc=pi.rpc(); // New provider context, no transcript or invitation reuse.
    assert.equal(await child("missing",{step:previous=>{
      if (previous) throw new Error("Restarted provider unexpectedly has a previous answer");
      return undefined;
    },answer:"Previous answer unavailable. Please paste it."},"/skill:reply-to-agent send the previous answer"),0);
    const expected=[brief,update,question,answer,correction,amendment];
    await child("restore",{step:()=>({command:piScript("connect-agent")+" recover "+quote(b.receipt,win),
      observe:e=>assert.deepEqual(bodies(e),expected)}),answer:"History recovered."});
    await parent("manual",{answer:"Proceeding from the manually pasted answer."},"I copied a separate answer here: compare C against A. Continue without waiting.");
    await parent("history",{step:()=>({command:parentScript+" read "+ref(a),observe:e=>assert.deepEqual(bodies(e),expected)}),answer:"Read both replies."});
    const observed = (codex ?? server)!.assertions();
    assert.equal(observed.unexpectedRequests,0); assert.equal(pi.assertions().unexpectedRequests,0);
    return {parentRequests:observed.inferenceRequests,childRequests:pi.assertions().inferenceRequests,messages:expected.length};
  } finally {
    try { await pi?.close(); await codex?.close(); } finally { try { await server?.close(); } finally { await rm(root,{recursive:true,force:true,maxRetries:5,retryDelay:100}); } }
  }
}
