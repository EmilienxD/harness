import assert from "node:assert/strict";
import { test } from "node:test";
import { codexRoute, piRoute, type Turn } from "../tools/staged-pairing/scenario.js";
import { runStagedPairing } from "../tools/staged-pairing/run.js";

test("reject unexpected tool history without disclosing it", () => {
  const turns = new Map<string, Turn>([["private", {answer:"Discuss privately."}]]);
  assert.throws(() => piRoute(turns, "bash", {
    model: "pi-e2e", codeMode: false, sessionId: null, requestKind: null, tools: [],
    input: [{role:"user", content:"[PAIR:private]"}, {type:"function_call", arguments:"private fixture data"}],
  }), err => err instanceof Error && err.message.includes("unexpected pairing tool history") && !err.message.includes("private fixture data"));
});

test("Codex code-mode pairing requires a successful helper result and redacts refusal", () => {
  const channel = "0".repeat(32);
  let observed = false;
  const turns = new Map<string, Turn>([["invite", {
    step:()=>({command:"python fixture-helper.py",observe:e=>{assert.equal(e.channel,channel); observed=true;}}),answer:"Done."
  }]]);
  const request = {model:"codex-e2e",codeMode:true,sessionId:null,requestKind:null,tools:[],input:[{role:"user",content:"[PAIR:invite]"}]};
  const call = codexRoute(turns,"fixture",request).output;
  assert.equal(call.type,"custom_tool_call");
  const withOutput = (output:string) => ({...request,input:[...request.input,call,{type:"custom_tool_call_output",call_id:call.call_id,output}]});
  assert.throws(()=>codexRoute(turns,"fixture",withOutput(JSON.stringify({output:"Permission denied: private fixture value"}))),
    err=>err instanceof Error && err.message.includes("rejected") && !err.message.includes("private fixture value"));
  assert.throws(()=>codexRoute(turns,"fixture",withOutput(JSON.stringify({exit_code:1,output:JSON.stringify({channel,receipt:"private fixture value"})}))),
    err=>err instanceof Error && err.message.includes("without a successful helper result") && !err.message.includes("private fixture value"));
  assert.equal(observed,false);
  const result = JSON.stringify({output:"Local fixture notice\n"+JSON.stringify({channel,receipt:"fixture-receipt"})});
  assert.equal(codexRoute(turns,"fixture",withOutput(result)).checkpoint,"invite-done");
  assert.equal(observed,true);
});

test("independently opened Claude and Pi conversations exchange selective, persistent messages", {timeout:300_000}, async()=>{
  assert.deepEqual(await runStagedPairing(), {parentRequests:9, childRequests:15, messages:6});
});

for (const scope of ["project", "user"] as const) {
  for (const delivery of ["pin", "wheel"] as const) {
    test(`${delivery} ${scope} install: Claude and Pi discover three skills and exchange ordered messages`, {timeout:300_000}, async()=>{
      assert.deepEqual(await runStagedPairing(scope, "claude", delivery), {parentRequests:9, childRequests:15, messages:6});
    });
  }
}
