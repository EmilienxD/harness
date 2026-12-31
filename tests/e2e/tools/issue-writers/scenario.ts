import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { isAbsolute, join, normalize, relative } from "node:path";

import { E2eProtocolError, isRecord, type AnthropicMessagesRequest, type AnthropicScenarioResponse } from "../../core/anthropic-protocol.js";
import { OpenAiProtocolError, type OpenAiResponseOutput, type OpenAiResponsesRequest, type OpenAiScenarioResponse } from "../../core/openai-server.js";

export const DRAFT_MARKER = "[E2E:issue-writers:draft]";
export const PREVIEW_MARKER = "[E2E:issue-writers:preview-only]";
export const PUBLISH_MARKER = "[E2E:issue-writers:publish]";
export const SPEC_CONTENT = "# Fixture Platform Spec\n\n> [AI]-spec\n\n## Problem Statement\n\nExercise portable issue batch drafting and verified publication.\n";
export const CHILD_CONTENT = "# Implement portable publisher\n\n> [AI]-basic-difficulty, [AI]-afk\n\n## Parent\n\n01-spec.md\n\n## What to build\n\nImplement the requirements in 01-spec.md through the real CLI and fake endpoint.\n\n## Acceptance criteria\n\n- [ ] Native sub-issue and blocker links are verified.\n\n## Blocked by\n\n- 01-spec.md\n";
export const scenarioCatalogHash = createHash("sha256").update("issue-writers:v5").digest("hex");

const CLAUDE_START = "toolu_e2e_iw_start";
const CLAUDE_WRITE_SPEC = "toolu_e2e_iw_write_spec";
const CLAUDE_WRITE_CHILD = "toolu_e2e_iw_write_child";
const CLAUDE_LIST = "toolu_e2e_iw_list";
const CLAUDE_DRY = "toolu_e2e_iw_dry";
const CLAUDE_PUB = "toolu_e2e_iw_pub";

const CODEX_START = "call_e2e_iw_start";
const CODEX_WRITE_SPEC = "call_e2e_iw_write_spec";
const CODEX_WRITE_CHILD = "call_e2e_iw_write_child";
const CODEX_LIST = "call_e2e_iw_list";
const CODEX_DRY = "call_e2e_iw_dry";
const CODEX_PUB = "call_e2e_iw_pub";

export interface IssueWritersCommands {
  readonly storageCli: string;
  readonly selectedBatch: () => string;
  readonly draftCli: string;
  readonly publishCli: string;
  readonly onBatchStarted?: (batchId: string, localExclude: unknown) => void;
  readonly onBeforeLivePublish?: () => void;
}

export function claudeTransition(
  request: AnthropicMessagesRequest,
  repoRoot: string,
  commands: IssueWritersCommands,
): AnthropicScenarioResponse {
  const text = deepText(request);
  if (text.includes(PUBLISH_MARKER) || text.includes(PREVIEW_MARKER)) {
    const pubResult = resultFor(request, CLAUDE_PUB);
    if (pubResult) {
      requirePublishJson(pubResult, "claude");
      return {
        scenario: "issue-writers",
        checkpoint: "publish-complete",
        messageId: stableId("claude:pub-complete"),
        stopReason: "end_turn",
        content: [{ type: "text", text: "Published the reviewed draft batch." }],
      };
    }
    const dryResult = resultFor(request, CLAUDE_DRY);
    if (dryResult) {
      const dry = parseJsonFromToolOutput(dryResult, "claude");
      if (dry.ok !== true || dry.dry !== true || typeof dry.batch_digest !== "string") {
        throw new E2eProtocolError("$.messages", "dry-run preview did not succeed", "issue-writers");
      }
      if (text.includes(PREVIEW_MARKER)) {
        if (dry.batch_id !== commands.selectedBatch() || dry.repository !== "fixture/issues" ||
            !Array.isArray(dry.entries) || dry.entries.length !== 2) throw new E2eProtocolError("$.messages", "wrong preview", "issue-writers");
        return { scenario: "issue-writers", checkpoint: "preview-complete", messageId: stableId("claude:preview-complete"),
          stopReason: "end_turn", content: [{ type: "text", text: "Previewed the selected batch. No issues published." }] };
      }
      commands.onBeforeLivePublish?.();
      const batchId = String(dry.batch_id);
      return {
        scenario: "issue-writers",
        checkpoint: "publish-live",
        messageId: stableId("claude:pub-live"),
        stopReason: "tool_use",
        content: [{
          type: "tool_use",
          id: CLAUDE_PUB,
          name: "Bash",
          input: { command: `${commands.publishCli} publish --batch "${batchId}" --digest "${dry.batch_digest}" --json`, timeout: 30_000 },
        }],
      };
    }
    const listResult = resultFor(request, CLAUDE_LIST);
    if (listResult) {
      const batchId = findTargetBatchId(listResult, "claude", commands.selectedBatch());
      return {
        scenario: "issue-writers",
        checkpoint: "publish-dry",
        messageId: stableId("claude:pub-dry"),
        stopReason: "tool_use",
        content: [{
          type: "tool_use",
          id: CLAUDE_DRY,
          name: "Bash",
          input: { command: `${commands.publishCli} publish --batch "${batchId}" --dry --json`, timeout: 30_000 },
        }],
      };
    }
    return {
      scenario: "issue-writers",
      checkpoint: "publish-list",
      messageId: stableId("claude:pub-list"),
      stopReason: "tool_use",
      content: [{
        type: "tool_use",
        id: CLAUDE_LIST,
        name: "Bash",
        input: { command: `${commands.publishCli} list --json`, timeout: 30_000 },
      }],
    };
  }

  if (!text.includes(DRAFT_MARKER)) throw new E2eProtocolError("$.messages", "unknown fixture route", "issue-writers");
  const startResult = resultFor(request, CLAUDE_START);
  if (!startResult) {
    return {
      scenario: "issue-writers",
      checkpoint: "draft-start",
      messageId: stableId("claude:start"),
      stopReason: "tool_use",
      content: [{
        type: "tool_use",
        id: CLAUDE_START,
        name: "Bash",
        input: { command: `${commands.draftCli} start --name fixture-plan --json`, timeout: 30_000 },
      }],
    };
  }
  const started = parseJsonFromToolOutput(startResult, "claude");
  const batchPath = requireSafeBatchPath(String(started.path ?? ""), repoRoot, "claude");
  commands.onBatchStarted?.(String(started.id ?? ""), started.git_excluded);

  const guarded = resultFor(request, "toolu_e2e_iw_storage");
  if (!guarded) return { scenario: "issue-writers", checkpoint: "draft-check-storage", messageId: stableId("claude:storage"), stopReason: "tool_use", content: [{
    type: "tool_use", id: "toolu_e2e_iw_storage", name: "Bash",
    input: { command: `${commands.storageCli} "${started.id}" 01-spec.md 02-child.md`, timeout: 30_000 },
  }] };
  if (parseJsonFromToolOutput(guarded, "claude").ok !== true) throw new E2eProtocolError("$.messages", "unsafe draft storage; no Markdown authorized", "issue-writers");
  if (!resultFor(request, CLAUDE_WRITE_SPEC)) {
    return {
      scenario: "issue-writers",
      checkpoint: "draft-write-spec",
      messageId: stableId("claude:write-spec"),
      stopReason: "tool_use",
      content: [{
        type: "tool_use",
        id: CLAUDE_WRITE_SPEC,
        name: "Write",
        input: { file_path: join(batchPath, "01-spec.md"), content: SPEC_CONTENT },
      }],
    };
  }
  if (!resultFor(request, CLAUDE_WRITE_CHILD)) {
    return {
      scenario: "issue-writers",
      checkpoint: "draft-write-child",
      messageId: stableId("claude:write-child"),
      stopReason: "tool_use",
      content: [{
        type: "tool_use",
        id: CLAUDE_WRITE_CHILD,
        name: "Write",
        input: { file_path: join(batchPath, "02-child.md"), content: CHILD_CONTENT },
      }],
    };
  }
  requireDraftBytes(join(batchPath, "01-spec.md"), SPEC_CONTENT, "claude");
  requireDraftBytes(join(batchPath, "02-child.md"), CHILD_CONTENT, "claude");
  return {
    scenario: "issue-writers",
    checkpoint: "draft-complete",
    messageId: stableId("claude:draft-complete"),
    stopReason: "end_turn",
    content: [{ type: "text", text: "Drafted 01-spec.md and 02-child.md for review." }],
  };
}

export function codexTransition(
  request: OpenAiResponsesRequest,
  repoRoot: string,
  commands: IssueWritersCommands,
): OpenAiScenarioResponse {
  const text = deepText([request.instructions, request.input]);
  const outputs = request.input.filter((item) => item.type === "custom_tool_call_output" || item.type === "function_call_output");
  const outputFor = (callId: string) => outputs.find((item) => item.call_id === callId);

  const execCall = (callId: string, cmd: string): OpenAiResponseOutput => {
    const args = { cmd, yield_time_ms: 15_000, max_output_tokens: 4_000 };
    return request.codeMode
      ? { type: "custom_tool_call", id: `ctc_${callId}`, call_id: callId, name: "exec", status: "completed", input: `const result = await tools.exec_command(${JSON.stringify(args)}); text(JSON.stringify(result));` }
      : { type: "function_call", id: `fc_${callId}`, call_id: callId, name: "exec_command", status: "completed", arguments: JSON.stringify(args) };
  };

  if (text.includes(PUBLISH_MARKER)) {
    const pubResult = outputFor(CODEX_PUB);
    if (pubResult) {
      requirePublishJson(pubResult, "codex");
      return { scenario: "issue-writers", checkpoint: "publish-complete", output: finalOutput("Published the reviewed draft batch.") };
    }
    const dryResult = outputFor(CODEX_DRY);
    if (dryResult) {
      const dry = parseJsonFromToolOutput(dryResult, "codex");
      if (dry.ok !== true || dry.dry !== true || typeof dry.batch_digest !== "string") {
        throw new OpenAiProtocolError("$.input", "dry-run preview did not succeed", "issue-writers");
      }
      commands.onBeforeLivePublish?.();
      const batchId = String(dry.batch_id);
      return {
        scenario: "issue-writers",
        checkpoint: "publish-live",
        output: execCall(CODEX_PUB, `${commands.publishCli} publish --batch "${batchId}" --digest "${dry.batch_digest}" --json`),
      };
    }
    const listResult = outputFor(CODEX_LIST);
    if (listResult) {
      const batchId = findTargetBatchId(listResult, "codex", commands.selectedBatch());
      return {
        scenario: "issue-writers",
        checkpoint: "publish-dry",
        output: execCall(CODEX_DRY, `${commands.publishCli} publish --batch "${batchId}" --dry --json`),
      };
    }
    return {
      scenario: "issue-writers",
      checkpoint: "publish-list",
      output: execCall(CODEX_LIST, `${commands.publishCli} list --json`),
    };
  }

  if (!text.includes(DRAFT_MARKER)) throw new OpenAiProtocolError("$.input", "unknown fixture route", "issue-writers");
  const startResult = outputFor(CODEX_START);
  if (!startResult) {
    return {
      scenario: "issue-writers",
      checkpoint: "draft-start",
      output: execCall(CODEX_START, `${commands.draftCli} start --name fixture-plan --json`),
    };
  }
  const started = parseJsonFromToolOutput(startResult, "codex");
  const batchPath = requireSafeBatchPath(String(started.path ?? ""), repoRoot, "codex");
  commands.onBatchStarted?.(String(started.id ?? ""), started.git_excluded);

  const relDir = relative(repoRoot, batchPath).replaceAll("\\", "/");
  const guarded = outputFor("call_e2e_iw_storage");
  if (!guarded) return { scenario: "issue-writers", checkpoint: "draft-check-storage",
    output: execCall("call_e2e_iw_storage", `${commands.storageCli} "${started.id}" 01-spec.md 02-child.md`) };
  if (parseJsonFromToolOutput(guarded, "codex").ok !== true) throw new OpenAiProtocolError("$.input", "unsafe draft storage; no Markdown authorized", "issue-writers");
  if (!outputFor(CODEX_WRITE_SPEC)) {
    return {
      scenario: "issue-writers",
      checkpoint: "draft-write-spec",
      output: execCall(CODEX_WRITE_SPEC, writeFileCommand(`${relDir}/01-spec.md`, SPEC_CONTENT)),
    };
  }
  if (!outputFor(CODEX_WRITE_CHILD)) {
    return {
      scenario: "issue-writers",
      checkpoint: "draft-write-child",
      output: execCall(CODEX_WRITE_CHILD, writeFileCommand(`${relDir}/02-child.md`, CHILD_CONTENT)),
    };
  }
  requireDraftBytes(join(batchPath, "01-spec.md"), SPEC_CONTENT, "codex");
  requireDraftBytes(join(batchPath, "02-child.md"), CHILD_CONTENT, "codex");
  return {
    scenario: "issue-writers",
    checkpoint: "draft-complete",
    output: finalOutput("Drafted 01-spec.md and 02-child.md for review."),
  };
}

function writeFileCommand(path: string, content: string): string {
  const script = "const fs=require('node:fs'),p=Buffer.from(process.argv[1],'base64').toString();fs.mkdirSync(require('node:path').dirname(p),{recursive:true});fs.writeFileSync(p,Buffer.from(process.argv[2],'base64'))";
  return `node -e "${script}" ${Buffer.from(path).toString("base64")} ${Buffer.from(content).toString("base64")}`;
}

function parseJsonFromToolOutput(result: unknown, platform: "claude" | "codex"): Record<string, unknown> {
  const raw = deepText(result);
  // Extract the last complete JSON object from tool output (handles Codex exec wrappers).
  const candidates: string[] = [];
  for (let i = 0; i < raw.length; i += 1) {
    if (raw[i] === "{") candidates.push(raw.slice(i));
  }
  for (const snippet of candidates) {
    for (let end = snippet.length; end > 0; end -= 1) {
      if (snippet[end - 1] !== "}") continue;
      try {
        const parsed = JSON.parse(snippet.slice(0, end)) as unknown;
        if (isRecord(parsed) && ("ok" in parsed || "batches" in parsed)) return parsed;
      } catch { }
    }
  }
  if (platform === "claude") throw new E2eProtocolError("$.messages", "tool output did not contain expected JSON", "issue-writers");
  throw new OpenAiProtocolError("$.input", "tool output did not contain expected JSON", "issue-writers");
}

function findTargetBatchId(listResult: unknown, platform: "claude" | "codex", requested: string): string {
  const data = parseJsonFromToolOutput(listResult, platform);
  const batches = Array.isArray(data.batches) ? data.batches : [];
  const found = batches.find((item) => isRecord(item) && typeof item.id === "string" && item.id === requested);
  if (isRecord(found) && typeof found.id === "string") return found.id;
  if (platform === "claude") throw new E2eProtocolError("$.messages", "list output missing fixture-plan batch", "issue-writers");
  throw new OpenAiProtocolError("$.input", "list output missing fixture-plan batch", "issue-writers");
}

function requirePublishJson(result: unknown, platform: "claude" | "codex"): void {
  const data = parseJsonFromToolOutput(result, platform);
  if (data.ok !== true || !Array.isArray(data.published) || data.published.length !== 2) {
    if (platform === "claude") throw new E2eProtocolError("$.messages", "live publication did not report two published issues", "issue-writers");
    throw new OpenAiProtocolError("$.input", "live publication did not report two published issues", "issue-writers");
  }
}

function requireSafeBatchPath(relPath: string, repoRoot: string, platform: "claude" | "codex"): string {
  if (/^\.harness\/issue-drafts\/[a-z0-9][a-z0-9-]*-[0-9a-f]{8}$/u.test(relPath)) {
    const candidate = normalize(join(repoRoot, relPath));
    const outside = relative(repoRoot, candidate);
    if (!outside.startsWith("..") && !isAbsolute(outside)) return candidate;
  }
  if (platform === "claude") throw new E2eProtocolError("$.messages", "start returned an invalid batch directory", "issue-writers");
  throw new OpenAiProtocolError("$.input", "start returned an invalid batch directory", "issue-writers");
}

function requireDraftBytes(path: string, expected: string, platform: "claude" | "codex"): void {
  if (readFileSync(path, "utf8").replaceAll("\r\n", "\n") === expected) return;
  if (platform === "claude") throw new E2eProtocolError("$.messages", "draft bytes did not match expected content", "issue-writers");
  throw new OpenAiProtocolError("$.input", "draft bytes did not match expected content", "issue-writers");
}

function resultFor(request: AnthropicMessagesRequest, id: string): Record<string, unknown> | undefined {
  for (const message of request.messages) {
    if (!Array.isArray(message.content)) continue;
    for (const block of message.content) {
      if (isRecord(block) && block.type === "tool_result" && block.tool_use_id === id) return block;
    }
  }
  return undefined;
}

function finalOutput(text: string): OpenAiResponseOutput {
  return { type: "message", id: stableId(`codex:${text}`), role: "assistant", status: "completed", content: [{ type: "output_text", text, annotations: [] }] };
}

function deepText(value: unknown): string {
  const strings: string[] = [];
  const visit = (item: unknown): void => {
    if (typeof item === "string") strings.push(item);
    else if (Array.isArray(item)) item.forEach(visit);
    else if (typeof item === "object" && item !== null) Object.values(item).forEach(visit);
  };
  visit(value);
  return strings.join("\n");
}

function stableId(value: string): string {
  return `msg_e2e_${createHash("sha256").update(`issue-writers:${value}`).digest("hex").slice(0, 20)}`;
}
