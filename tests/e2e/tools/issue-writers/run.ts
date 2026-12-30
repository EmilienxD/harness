import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { access, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { promisify } from "node:util";

import { isolatedClaudeEnvironment, redactProcessError, runClaude, validateClaudeCli } from "../../core/claude.js";
import { runFixtureInstaller } from "../../core/installer.js";
import { canonicalMkdtemp } from "../../core/temp.js";
import { prepareCodexHome, redactCodexProcessError, runCodex, validateCodexCli } from "../../core/codex.js";
import { startFakeAnthropicServer } from "../../core/anthropic-server.js";
import { parseAnthropicMessagesRequest } from "../../core/anthropic-protocol.js";
import { startFakeOpenAiServer } from "../../core/openai-server.js";
import { DRAFT_MARKER, PUBLISH_MARKER, claudeTransition, codexTransition, scenarioCatalogHash } from "./scenario.js";
import { createFakeGh, initializeRepository, isolatedCodexEnvironment, pythonCommand, readPublishedIssues, type FakeIssue, type IssuePlatform } from "../issues/support.js";

const execFileAsync = promisify(execFile);
const DRAFTS_DIR = join(".harness", "issue-drafts");

export interface IssueWritersJourneyResult {
  readonly checkpoints: readonly string[];
  readonly batchExistsAfterPublish: boolean;
  readonly foreignBatchPreserved: boolean;
  readonly gitignoreUntouched: boolean;
  readonly gitExcludeConfigured: boolean;
  readonly hooksInstalled: boolean;
  readonly dryRunMadeGhCalls: boolean;
  readonly published: readonly FakeIssue[];
  readonly unexpectedRequests: number;
}

export async function runIssueWritersJourney(platform: IssuePlatform): Promise<IssueWritersJourneyResult> {
  if (platform === "claude") await validateClaudeCli(); else await validateCodexCli();
  const root = await canonicalMkdtemp(join(tmpdir(), `harness-issue-writers-${platform}-e2e-`));
  const projectRoot = join(root, "project");
  const diagnosticsPath = join(root, "structural-diagnostics.json");
  let server: Awaited<ReturnType<typeof startFakeAnthropicServer>> | Awaited<ReturnType<typeof startFakeOpenAiServer>> | undefined;
  try {
    await mkdir(projectRoot, { recursive: true });
    const python = await pythonCommand();
    const initialGitignore = "node_modules/\n";
    await writeFile(join(projectRoot, ".gitignore"), initialGitignore, "utf8");
    await writeFile(join(projectRoot, "README.md"), "# Fixture project\n", "utf8");
    await initializeRepository(projectRoot);
    await execFileAsync("git", ["remote", "add", "origin", "https://github.test/fixture/issues.git"], { cwd: projectRoot, windowsHide: true });

    const fakeGh = await createFakeGh(root);
    const commonEnvironment: NodeJS.ProcessEnv = {
      ...process.env,
      HARNESS_STATE_DIR: join(root, "harness-state"),
      PATH: `${fakeGh.bin}${delimiter}${process.env.PATH ?? ""}`,
      PYTHONPATH: `${fakeGh.bin}${delimiter}${process.env.PYTHONPATH ?? ""}`,
      HARNESS_E2E_NODE: process.execPath,
      HARNESS_E2E_FAKE_GH: join(fakeGh.bin, "fake-gh.cjs"),
      PYTHONIOENCODING: "utf-8",
      NO_PROXY: "127.0.0.1,localhost",
    };
    const installerWorkspace = { projectRoot, agentDir: join(root, "agent"), sessionsDir: join(root, "sessions"), env: commonEnvironment };
    await runFixtureInstaller(installerWorkspace, "install", ["issue-writers"], { platform });

    const skillRoot = platform === "claude" ? ".claude" : ".agents";
    const draftCli = `${python} "${skillRoot}/skills/draft-issues/scripts/issue_drafts.py"`;
    const publishCli = `${python} "${skillRoot}/skills/publish-issues/scripts/issue_drafts.py"`;
    const hooksInstalled = await exists(join(projectRoot, platform === "claude" ? ".claude/hooks" : ".codex/hooks"));

    // Seed an independent concurrent batch that must stay untouched.
    const foreignDir = join(projectRoot, DRAFTS_DIR, "foreign-11223344");
    await mkdir(foreignDir, { recursive: true });
    await writeFile(join(foreignDir, ".batch.json"), JSON.stringify({ version: 1, id: "foreign-11223344", name: "foreign", repository: "fixture/issues", items: {} }), "utf8");
    await writeFile(join(foreignDir, "01-foreign.md"), "# Foreign task\n\n> mode:afk\n\nKeep untouched.\n", "utf8");

    let createdBatchId = "";
    let dryRunGhCalls = 0;
    const commands = {
      draftCli,
      publishCli,
      onBatchStarted: (id: string) => { createdBatchId = id; },
      onBeforeLivePublish: () => {
        // Check fake-gh call count right after dry-run completed.
        const raw = readFileSync(fakeGh.statePath, "utf8");
        dryRunGhCalls = (JSON.parse(raw) as { calls: unknown[] }).calls.length;
      },
    };

    if (platform === "claude") {
      const configRoot = join(root, "claude-config");
      await mkdir(configRoot, { recursive: true });
      await writeFile(join(configRoot, "settings.json"), "{}\n", "utf8");
      const claudeServer = await startFakeAnthropicServer({
        repoRoot: projectRoot,
        diagnosticsPath,
        scenarioCatalogHash,
        parseRequest: parseAnthropicMessagesRequest,
        transition: (request, repo) => claudeTransition(request, repo, commands),
      });
      server = claudeServer;
      const env = isolatedClaudeEnvironment(commonEnvironment, {
        ANTHROPIC_BASE_URL: claudeServer.baseUrl, ANTHROPIC_AUTH_TOKEN: claudeServer.authToken,
        CLAUDE_CONFIG_DIR: configRoot, CLAUDE_PROJECT_DIR: projectRoot,
        CLAUDE_CODE_PROJECT_DIR_NAME: "harness-issue-writers-e2e", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
        CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION: "false", CLAUDE_CODE_MAX_RETRIES: "0", DISABLE_UPDATES: "1", DISABLE_AUTOUPDATER: "1",
      });
      // Turn 1: draft in session A.
      const first = await runClaude(claudeArgs(`/draft-issues ${DRAFT_MARKER}`, ["--session-id", randomUUID()], "Bash,Write"), projectRoot, env);
      requireClaudeSuccess(first, "draft-issues");
      // Turn 2: fresh session B proves cross-conversation continuation with no session ID dependency!
      const second = await runClaude(claudeArgs(`/publish-issues ${PUBLISH_MARKER}`, ["--session-id", randomUUID()], "Bash"), projectRoot, env);
      requireClaudeSuccess(second, "publish-issues");
    } else {
      const codexServer = await startFakeOpenAiServer({
        diagnosticsPath,
        scenarioCatalogHash,
        transition: (request) => codexTransition(request, projectRoot, commands),
      });
      server = codexServer;
      const codexHome = await prepareCodexHome({ root, baseUrl: codexServer.baseUrl, trustedProjects: [projectRoot] });
      const env = isolatedCodexEnvironment(commonEnvironment, codexHome, codexServer.authToken, fakeGh.bin);
      // Turn 1: draft.
      const first = await runCodex(codexArgs(["--output-last-message", join(root, "codex-draft.txt"), `$draft-issues ${DRAFT_MARKER}`]), projectRoot, env);
      requireCodexSuccess(first, codexServer, "draft-issues");
      // Turn 2: brand-new Codex thread proves cross-conversation continuation!
      const second = await runCodex(codexArgs(["--output-last-message", join(root, "codex-publish.txt"), `$publish-issues ${PUBLISH_MARKER}`]), projectRoot, env);
      requireCodexSuccess(second, codexServer, "publish-issues");
    }

    const assertions = server.assertions();
    const checkpoints = [
      "draft-start", "draft-write-spec", "draft-write-child", "draft-complete",
      "publish-list", "publish-dry", "publish-live", "publish-complete",
    ];
    if (checkpoints.some((checkpoint) => !assertions.checkpoints.includes(checkpoint))) {
      throw new Error(`issue-writers checkpoints incomplete: ${assertions.checkpoints.join(", ")}`);
    }

    const excludeText = await readFile(join(projectRoot, ".git", "info", "exclude"), "utf8");
    const gitignoreAfter = await readFile(join(projectRoot, ".gitignore"), "utf8");
    const published = await readPublishedIssues(fakeGh.statePath);
    const foreignBatchPreserved = await exists(join(foreignDir, "01-foreign.md"));
    const batchExistsAfterPublish = createdBatchId ? await exists(join(projectRoot, DRAFTS_DIR, createdBatchId)) : true;

    // Clean uninstall leaves no owned skills behind.
    await runFixtureInstaller(installerWorkspace, "uninstall", ["issue-writers"], { platform });
    for (const skill of ["to-spec", "draft-issues", "publish-issues"]) {
      if (await exists(join(projectRoot, skillRoot, "skills", skill))) {
        throw new Error(`uninstall left ${skill} behind`);
      }
    }

    return {
      checkpoints,
      batchExistsAfterPublish,
      foreignBatchPreserved,
      gitignoreUntouched: gitignoreAfter === initialGitignore,
      gitExcludeConfigured: excludeText.includes(".harness/issue-drafts/"),
      hooksInstalled,
      dryRunMadeGhCalls: dryRunGhCalls > 0,
      published,
      unexpectedRequests: assertions.unexpectedRequests,
    };
  } finally {
    await server?.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

function claudeArgs(prompt: string, session: readonly string[], tools: string): readonly string[] {
  return [
    ...session, "-p", "--output-format", "stream-json", "--verbose", "--prompt-suggestions", "false",
    "--tools", tools, "--allowedTools", tools, "--permission-mode", "acceptEdits", "--permission-prompts", "none", prompt,
  ];
}

function codexArgs(tail: readonly string[]): readonly string[] {
  return ["exec", "--json", "--dangerously-bypass-hook-trust", "--dangerously-bypass-approvals-and-sandbox", ...tail];
}

function requireClaudeSuccess(result: Awaited<ReturnType<typeof runClaude>>, turn: string): void {
  if (result.timedOut) throw new Error(`Claude Code timed out during ${turn}`);
  if (result.code !== 0) throw new Error(`Claude Code exited ${result.code} during ${turn}: ${redactProcessError(result.stderr)}`);
}

function requireCodexSuccess(result: Awaited<ReturnType<typeof runCodex>>, server: Awaited<ReturnType<typeof startFakeOpenAiServer>>, turn: string): void {
  if (result.timedOut) throw new Error(`Codex timed out during ${turn}`);
  if (result.code !== 0) {
    const structure = server.assertions().observations.map((item) => `${String(item.httpStatus)}:${String(item.checkpoint ?? item.diagnostic ?? "unknown")}`).join(", ");
    throw new Error(`Codex exited ${result.code} during ${turn}: ${redactCodexProcessError(result.stderr)}; endpoint: ${structure}`);
  }
}

async function exists(path: string): Promise<boolean> {
  try { await access(path); return true; } catch { return false; }
}
