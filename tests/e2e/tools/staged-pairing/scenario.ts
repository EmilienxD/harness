import { createHash } from "node:crypto";
import { E2eProtocolError, type AnthropicMessagesRequest, type AnthropicScenarioResponse } from "../../core/anthropic-protocol.js";
import { OpenAiProtocolError, type OpenAiResponsesRequest, type OpenAiScenarioResponse } from "../../core/openai-server.js";

export const catalog = createHash("sha256").update("staged-pairing-v1").digest("hex");
export type Endpoint = {channel: string; receipt: string; invitation?: string; messages?: {body: string; sender: string; position: number}[]; position?: number};
type Step = {command: string; observe: (result: Endpoint) => void};
export type Turn = {step?: (previous: string | undefined) => Step | undefined; answer: string};

function fields(value: unknown): string[] {
  return typeof value === "string" ? [value] : Array.isArray(value) ? value.flatMap(fields) :
    value && typeof value === "object" ? Object.values(value).flatMap(fields) : [];
}
function endpoint(value: unknown, depth = 0): Endpoint {
  for (const text of fields(value)) {
    for (const line of text.split(/\r?\n/)) {
      try {
        const data = JSON.parse(line);
        if (typeof data?.channel === "string" && !("participant" in data)) return data;
        // Codex code-mode shells may serialize a result envelope around the
        // actual output. Walk only that output, not inputs or metadata.
        if (depth < 3 && typeof data?.output === "string") {
          const exit = data.exit_code ?? data.exitCode;
          if (exit !== undefined && exit !== 0 && exit !== "0") continue;
          if (data.session_id != null || data.sessionId != null) continue;
          return endpoint(data.output, depth + 1);
        }
      } catch { /* provider stderr may share this stream */ }
    }
  }
  throw new Error("Runtime tool output has no successful channel result");
}

function marker(content: unknown): string | undefined {
  return fields(content).flatMap(s => [...s.matchAll(/\[PAIR:([a-z-]+)\]/g)].map(m => m[1]!)).at(-1);
}

export function claudeRoute(turns: Map<string, Turn>, request: AnthropicMessagesRequest): AnthropicScenarioResponse {
  const pos = request.messages.map(m => m.role === "user" && !!marker(m.content)).lastIndexOf(true);
  const name = marker(request.messages[pos]?.content), turn = name && turns.get(name);
  if (!name || !turn) throw new E2eProtocolError("$.messages", "unknown pairing turn");
  const messages = request.messages.slice(pos + 1);
  const blocks = messages.flatMap(m => Array.isArray(m.content) ? m.content : []);
  const id = "toolu_pair_" + name.replaceAll("-", "_");
  const step = turn.step?.(undefined);
  const calls = blocks.filter(b => b.type === "tool_use");
  const results = blocks.filter(b => b.type === "tool_result");
  if (calls.length !== results.length || calls.length > (step ? 1 : 0)) throw new E2eProtocolError("$.messages", "unexpected pairing tool history");
  const base = {scenario: "pairing", checkpoint: name, messageId: "msg_pair_" + name};
  if (step && !calls.length) {
    if (!request.tools.some(t => t.name === "Bash")) throw new E2eProtocolError("$.tools", "Bash unavailable");
    return {...base, stopReason: "tool_use", content: [{type: "tool_use", id, name: "Bash", input: {command: step.command, description: "Use the staged local pairing endpoint"}}]};
  }
  if (step) {
    if (calls[0].id !== id || calls[0].name !== "Bash" || calls[0].input?.command !== step.command ||
        results[0].tool_use_id !== id || results[0].is_error) throw new E2eProtocolError("$.messages", "local pairing operation failed");
    step.observe(endpoint(results[0].content));
  }
  return {...base, checkpoint: name + "-done", messageId: base.messageId + "_done", stopReason: "end_turn", content: [{type: "text", text: turn.answer}]};
}

export function codexRoute(turns: Map<string, Turn>, project: string, request: OpenAiResponsesRequest): OpenAiScenarioResponse {
  const pos = request.input.map(m => m.role === "user" && !!marker(m.content)).lastIndexOf(true);
  const name = marker(request.input[pos]?.content), turn = name && turns.get(name);
  if (!name || !turn || request.model !== "codex-e2e") throw new OpenAiProtocolError("$.input", "unknown Codex pairing turn");
  const suffix = request.input.slice(pos + 1), step = turn.step?.(undefined);
  const calls = suffix.filter(i => ["function_call", "custom_tool_call"].includes(String(i.type)));
  const results = suffix.filter(i => ["function_call_output", "custom_tool_call_output"].includes(String(i.type)));
  if (calls.length !== results.length || calls.length > (step ? 1 : 0)) throw new OpenAiProtocolError("$.input", "unexpected Codex pairing tools");
  const id = "call_pair_" + name;
  if (step) {
    const input = JSON.stringify({cmd:step.command, workdir:project, login:false, yield_time_ms:15_000, max_output_tokens:4000});
    const tool = request.codeMode ? "exec" : "exec_command";
    const source = `const r = await tools.exec_command(${input}); text(JSON.stringify(r));`;
    if (!calls.length) {
      if (!request.codeMode && !request.tools.some(t => t.name === tool)) throw new OpenAiProtocolError("$.tools", "Codex shell unavailable");
      return {scenario:"codex-pairing", checkpoint:name, output:request.codeMode
        ? {type:"custom_tool_call", id:"ctc_"+id, call_id:id, name:tool, status:"completed", input:source}
        : {type:"function_call", id:"fc_"+id, call_id:id, name:tool, status:"completed", arguments:input}};
    }
    const call = calls[0]!;
    if (call.call_id !== id || results[0]!.call_id !== id || call.name !== tool ||
        (request.codeMode ? call.input !== source : JSON.stringify(JSON.parse(String(call.arguments))) !== input))
      throw new OpenAiProtocolError("$.input", "mismatched Codex pairing operation");
    let json:Endpoint;
    try { json = endpoint(results[0]!.output); }
    catch {
      const out = fields(results[0]!.output).join(" ").toLowerCase();
      // Report known failure classes only; never print the tool output, which
      // can contain private receipt paths and invitation material.
      const reason = out.includes("rejected") || out.includes("denied") || out.includes("permissionerror") ? "rejected"
        : /process (?:still )?running|session_id[\s"\\]*:[\s"\\]*\d/u.test(out) ? "helper did not settle within the shell yield"
        : out.includes("staged persistent runtime is unavailable") ? "installed runtime unavailable"
        : out.includes("unable to use this local receipt or installation") ? "helper reported local path or permission failure"
        : out.includes("access local channel storage") ? "channel input/output or storage failure"
        : out.includes("exit code") || out.includes("exit_code") ? "shell returned without a successful helper result"
        : "no successful helper result";
      throw new OpenAiProtocolError("$.input", "Codex native shell: " + reason);

    }
    step.observe(json);
  }
  return {scenario:"codex-pairing", checkpoint:name+"-done", output:{type:"message", id:"msg_pair_"+name, role:"assistant",
    status:"completed",content:[{type:"output_text",text:turn.answer,annotations:[]}]}};
}

export function piRoute(turns: Map<string, Turn>, shell: string, request: OpenAiResponsesRequest): OpenAiScenarioResponse {
  const pos = request.input.map(m => m.role === "user" && !!marker(m.content)).lastIndexOf(true);
  const name = marker(request.input[pos]?.content), turn = name && turns.get(name);
  if (!name || !turn || request.model !== "pi-e2e") throw new OpenAiProtocolError("$.input", "unknown pairing turn");
  // Only live context, no provider transcripts. On a new session there is no preceding answer.
  const prior = request.input.slice(0, pos).reverse().find(m => m.role === "assistant" && Array.isArray(m.content));
  const previous = prior && (prior.content as {text?: string}[]).map(b => b.text ?? "").join("");
  const step = turn.step?.(previous), id = "call_pair_" + name;
  const suffix = request.input.slice(pos + 1);
  const calls = suffix.filter(i => i.type === "function_call"), results = suffix.filter(i => i.type === "function_call_output");
  if (calls.length !== results.length || calls.length > (step ? 1 : 0)) throw new OpenAiProtocolError("$.input", "unexpected pairing tool history");
  if (step && !calls.length) {
    if (!request.tools.some(t => t.name === shell)) throw new OpenAiProtocolError("$.tools", "native shell unavailable");
    return {scenario: "pairing", checkpoint: name, output: {type:"function_call", id:"fc_" + id, call_id:id, name:shell, arguments: JSON.stringify({command:step.command}), status:"completed"}};
  }
  if (step) {
    if (calls[0]!.call_id !== id || calls[0]!.name !== shell || results[0]!.call_id !== id ||
        JSON.parse(String(calls[0]!.arguments)).command !== step.command) throw new OpenAiProtocolError("$.input", "mismatched pairing operation");
    step.observe(endpoint(results[0]!.output));
  }
  return {scenario:"pairing", checkpoint:name+"-done", output:{type:"message", id:"msg_pair_"+name, role:"assistant", status:"completed",
    content:[{type:"output_text", text:turn.answer, annotations:[]}]}};
}
