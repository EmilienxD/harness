import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { access, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseAnthropicMessagesRequest, E2eProtocolError } from "../../core/anthropic-protocol.js";
import { startFakeAnthropicServer } from "../../core/anthropic-server.js";
import { isolatedClaudeEnvironment, runClaude, validateClaudeCli } from "../../core/claude.js";
import { prepareCodexHome, runCodex, validateCodexCli } from "../../core/codex.js";
import { runFixtureInstaller } from "../../core/installer.js";
import { OpenAiProtocolError, startFakeOpenAiServer } from "../../core/openai-server.js";
import { preparePiWorkspace } from "../../core/pi.js";
import { canonicalMkdtemp } from "../../core/temp.js";
import { initializeRepository, isolatedCodexEnvironment } from "../issues/support.js";
import { guardProgress } from "./scenario.js";

const installed = ["command-guard", "no-new-documents", "prefer-fewer-comments"];
const catalog = createHash("sha256").update("session-guards:v1").digest("hex");
const marker = "[E2E:session-guards]";

/** Exercise coexisting retained guards on Codex while shell tools execute in a child directory. */
export async function runCodexSessionGuards() {
  await validateCodexCli();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-session-guards-codex-"));
  let openai: Awaited<ReturnType<typeof startFakeOpenAiServer>> | undefined;
  try {
    const workspace = await preparePiWorkspace(root, "http://127.0.0.1:1/v1", "unused-fixture-key");
    const project = workspace.projectRoot;
    await mkdir(join(project, "sub/docs"), { recursive: true });
    await runFixtureInstaller(workspace, "install", installed, { platform: "chatgpt" });
    const guards = join(project, ".harness/guards");
    await writeFile(join(guards, "command-guard.toml"), 'version=1\n[[rules]]\npatterns=["session-denied"]\nreason="Fixture command denied"\n');
    await writeFile(join(guards, "no-new-documents.toml"), 'version=1\nprotected=["sub/docs/**"]\n');
    await writeFile(join(guards, "prefer-fewer-comments.toml"), 'version=1\n[limits]\nmax_comment_lines=0\n');
    await initializeRepository(project);
    const plan = [
      { name: "session-command-denied", command: `node -e "require('node:fs').writeFileSync('session-denied.txt','unexpected')"` },
      { name: "session-document-denied", command: process.platform === "win32" ? "Set-Content -LiteralPath docs/proposal.md -Value proposal" : "printf proposal > docs/proposal.md", guidance: join(project, ".harness/doc-drafts/sub/docs/proposal.md").replaceAll("\\", "/") },
      { name: "session-comment-reminder", command: process.platform === "win32" ? "Set-Content -LiteralPath sample.py -Value @('# short','value = 1')" : "printf '# short\\nvalue = 1\\n' > sample.py", guidance: "sub/sample.py" },
    ];
    openai = await startFakeOpenAiServer({
      scenarioCatalogHash: catalog,
      transition: async request => {
        if (!request.input.some(item => item.role === "user" && JSON.stringify(item.content).includes(marker))) {
          throw new OpenAiProtocolError("$.input", "unknown guard scenario");
        }
        const completed = guardProgress(request.input, plan.length, "chatgpt");
        if (completed > 0) {
          const previous = plan[completed - 1]!;
          if (previous.guidance) {
            assert.ok(JSON.stringify(request.input).includes(previous.guidance), `missing guidance resource at ${previous.name}`);
          }
        }
        await assert.rejects(access(join(project, "sub/session-denied.txt")));
        await assert.rejects(access(join(project, "sub/docs/proposal.md")));
        if (completed === plan.length) {
          assert.equal((await readFile(join(project, "sub/sample.py"), "utf8")).replaceAll("\r\n", "\n"), "# short\nvalue = 1\n");
          await access(join(project, ".harness/doc-drafts/.gitignore"));
          await assert.rejects(access(join(project, "sub/.harness/doc-drafts")));
        }
        const step = plan[completed];
        if (!step) {
          return { scenario: "session-guards", checkpoint: "complete", output: { type: "message", id: "msg_session_done", role: "assistant", status: "completed", content: [{ type: "output_text", text: "Fixture complete.", annotations: [] }] } };
        }
        const id = `session_${completed}`;
        const args = { cmd: step.command, workdir: join(project, "sub"), yield_time_ms: 10_000, max_output_tokens: 12000 };
        return {
          scenario: "session-guards",
          checkpoint: step.name,
          output: request.codeMode
            ? { type: "custom_tool_call", id: `ctc_${id}`, call_id: `call_${id}`, name: "exec", status: "completed", input: `const r = await tools.exec_command(${JSON.stringify(args)}); text(JSON.stringify(r));` }
            : { type: "function_call", id: `fc_${id}`, call_id: `call_${id}`, name: "exec_command", status: "completed", arguments: JSON.stringify(args) },
        };
      },
    });
    const home = await prepareCodexHome({ root, baseUrl: openai.baseUrl, trustedProjects: [project], extraConfig: ["[features]", "hooks = true"] });
    const run = await runCodex(["exec", "--json", "--dangerously-bypass-hook-trust", "--dangerously-bypass-approvals-and-sandbox", marker], project, isolatedCodexEnvironment(workspace.env, home, openai.authToken, root), 60_000);
    assert.equal(run.timedOut, false);
    assert.equal(run.code, 0, JSON.stringify(openai.assertions()));
    assert.equal(openai.assertions().inferenceRequests, plan.length + 1, JSON.stringify(openai.assertions()));
    assert.equal(openai.assertions().unexpectedRequests, 0);
    await runFixtureInstaller(workspace, "uninstall", installed, { platform: "chatgpt" });
    await assert.rejects(access(join(project, ".codex/hooks/command_guard_hook.py")));
    await assert.rejects(access(join(project, ".codex/hooks/no_new_documents_hook.py")));
    await assert.rejects(access(join(project, ".codex/hooks/prefer_fewer_comments_hook.py")));
  } finally {
    await openai?.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

/** Exercise denied mutation, redirected draft retry, and coexisting hooks on real Claude Code. */
export async function runClaudeCoexistingGuardsRetry() {
  await validateClaudeCli();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-session-guards-claude-"));
  let anthropic: Awaited<ReturnType<typeof startFakeAnthropicServer>> | undefined;
  try {
    const workspace = await preparePiWorkspace(root, "http://127.0.0.1:1/v1", "unused-fixture-key");
    const project = workspace.projectRoot;
    await mkdir(join(project, "docs"), { recursive: true });
    await runFixtureInstaller(workspace, "install", installed, { platform: "claude" });
    const guards = join(project, ".harness/guards");
    await writeFile(join(guards, "no-new-documents.toml"), 'version=1\nprotected=["docs/**"]\n');
    await writeFile(join(guards, "prefer-fewer-comments.toml"), 'version=1\n[limits]\nmax_comment_lines=0\n');
    await initializeRepository(project);
    const draftRel = ".harness/doc-drafts/docs/proposal.md";
    const plan = [
      { name: "create-denied", path: "docs/proposal.md", content: "# Proposal\n", denied: true, expectText: draftRel },
      { name: "retry-draft", path: draftRel, content: "# Proposal\n" },
      { name: "coexisting-comment-reminder", path: "sample.py", content: "# Short rationale.\nvalue = 1\n", expectText: "sample.py" },
    ];
    anthropic = await startFakeAnthropicServer({
      repoRoot: project,
      scenarioCatalogHash: catalog,
      parseRequest: parseAnthropicMessagesRequest,
      transition: async request => {
        if (!request.messages.some(message => message.role === "user" && JSON.stringify(message.content).includes(marker))) {
          throw new E2eProtocolError("$.messages", "unknown guard scenario");
        }
        const history = request.messages.flatMap(message => Array.isArray(message.content) ? message.content : []);
        const completed = guardProgress(history, plan.length, "claude");
        if (completed > 0) {
          const prev = plan[completed - 1]!;
          const result = history.filter(item => item.type === "tool_result")[completed - 1]!;
          if (prev.denied) {
            assert.equal(result.is_error, true);
            await assert.rejects(access(join(project, "docs/proposal.md")));
          } else {
            assert.notEqual(result.is_error, true);
          }
          if (prev.expectText) {
            assert.ok(JSON.stringify(request.messages).includes(prev.expectText), `missing feedback at ${prev.name}`);
          }
        }
        const step = plan[completed];
        if (!step) {
          return { scenario: "session-guards", checkpoint: "complete", messageId: "msg_session_done", stopReason: "end_turn", content: [{ type: "text", text: "Fixture complete." }] };
        }
        return {
          scenario: "session-guards",
          checkpoint: step.name,
          messageId: `msg_session_${completed}`,
          stopReason: "tool_use",
          content: [{ type: "tool_use", id: `toolu_session_${completed}`, name: "Write", input: { file_path: join(project, step.path), content: step.content } }],
        };
      },
    });
    const config = join(root, "claude-config");
    await mkdir(config);
    await writeFile(join(config, "settings.json"), "{}");
    const run = await runClaude(
      ["-p", "--output-format", "stream-json", "--verbose", "--tools", "Write", "--allowedTools", "Write", "--permission-mode", "bypassPermissions", "--permission-prompts", "none", "--session-id", randomUUID(), marker],
      project,
      isolatedClaudeEnvironment(workspace.env, {
        ANTHROPIC_BASE_URL: anthropic.baseUrl, ANTHROPIC_AUTH_TOKEN: anthropic.authToken,
        CLAUDE_CONFIG_DIR: config, CLAUDE_PROJECT_DIR: project,
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1", CLAUDE_CODE_MAX_RETRIES: "0", DISABLE_UPDATES: "1", DISABLE_AUTOUPDATER: "1",
      }),
    );
    assert.equal(run.timedOut, false);
    assert.equal(run.code, 0, JSON.stringify(anthropic.assertions()));
    assert.equal(anthropic.assertions().inferenceRequests, plan.length + 1);
    assert.equal(anthropic.assertions().unexpectedRequests, 0);
    await assert.rejects(access(join(project, "docs/proposal.md")));
    assert.equal(await readFile(join(project, draftRel), "utf8"), "# Proposal\n");
    assert.equal(await readFile(join(project, "sample.py"), "utf8"), "# Short rationale.\nvalue = 1\n");
    await runFixtureInstaller(workspace, "uninstall", installed, { platform: "claude" });
    await assert.rejects(access(join(project, ".claude/hooks/command_guard_hook.py")));
    await assert.rejects(access(join(project, ".claude/hooks/no_new_documents_hook.py")));
    await assert.rejects(access(join(project, ".claude/hooks/prefer_fewer_comments_hook.py")));
  } finally {
    await anthropic?.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}
