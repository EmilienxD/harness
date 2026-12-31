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
import { DRAFT_MARKER, PREVIEW_MARKER, PUBLISH_MARKER, claudeTransition, codexTransition, scenarioCatalogHash } from "./scenario.js";
import { createFakeGh, initializeRepository, isolatedCodexEnvironment, pythonCommand, readPublishedIssues, type FakeIssue, type IssuePlatform } from "../issues/support.js";

const execFileAsync = promisify(execFile);
const DRAFTS_DIR = join(".harness", "issue-drafts");

export interface IssueWritersJourneyResult {
  readonly checkpoints: readonly string[];
  readonly batchExistsAfterPublish: boolean;
  readonly foreignBatchPreserved: boolean;
  readonly gitignoreUntouched: boolean;
  readonly gitExcludeConfigured: boolean;
  readonly restrictedGitMetadata: boolean;
  readonly hooksInstalled: boolean;
  readonly dryRunMadeGhCalls: boolean;
  readonly published: readonly FakeIssue[];
  readonly unexpectedRequests: number;
}

export async function runIssueWritersJourney(platform: IssuePlatform): Promise<IssueWritersJourneyResult> {
  await Promise.all([validateClaudeCli(), validateCodexCli()]);
  const publisher = platform === "claude" ? "chatgpt" : "claude";
  const root = await canonicalMkdtemp(join(tmpdir(), `harness-issue-writers-${platform}-e2e-`));
  const projectRoot = join(root, "project");
  const diagnosticsPath = join(root, "structural-diagnostics.json");
  let claude: Awaited<ReturnType<typeof startFakeAnthropicServer>> | undefined;
  let codex: Awaited<ReturnType<typeof startFakeOpenAiServer>> | undefined;
  try {
    await mkdir(projectRoot, { recursive: true });
    const python = await pythonCommand();
    const initialGitignore = "node_modules/\n";
    await writeFile(join(projectRoot, ".gitignore"), initialGitignore, "utf8");
    await writeFile(join(projectRoot, "README.md"), "# Fixture project\n", "utf8");
    await initializeRepository(projectRoot);
    await execFileAsync("git", ["remote", "add", "origin", "https://github.test/fixture/issues.git"], { cwd: projectRoot, windowsHide: true });

    // The fake tracker is writable inside the disposable checkout, not in a personal or external directory.
    const fakeGh = await createFakeGh(join(projectRoot, ".fixture-gh"));
    const fixtureHome = join(root, "home");
    await mkdir(fixtureHome);
    const osKeys = /^(path|pathext|systemroot|systemdrive|windir|comspec|temp|tmp|tmpdir|programfiles(?:\(x86\))?|programw6432|lang|lc_all|term)$/i;
    const commonEnvironment: NodeJS.ProcessEnv = {
      ...Object.fromEntries(Object.entries(process.env).filter(([key]) => osKeys.test(key))),
      HOME: fixtureHome, USERPROFILE: fixtureHome, APPDATA: join(fixtureHome, "AppData", "Roaming"),
      LOCALAPPDATA: join(fixtureHome, "AppData", "Local"), GH_CONFIG_DIR: join(root, "gh-config"),
      HARNESS_STATE_DIR: join(root, "harness-state"),
      PATH: `${fakeGh.bin}${delimiter}${process.env.PATH ?? ""}`,
      PYTHONPATH: fakeGh.bin,
      HARNESS_E2E_NODE: process.execPath,
      HARNESS_E2E_FAKE_GH: join(fakeGh.bin, "fake-gh.cjs"),
      PYTHONIOENCODING: "utf-8",
      NO_PROXY: "127.0.0.1,localhost",
    };
    const installerWorkspace = { projectRoot, agentDir: join(root, "agent"), sessionsDir: join(root, "sessions"), env: commonEnvironment };
    await runFixtureInstaller(installerWorkspace, "install", ["issue-writers"], { platform });

    await runFixtureInstaller(installerWorkspace, "install", ["issue-writers"], { platform: publisher });
    const skillRoot = platform === "claude" ? ".claude" : ".agents";
    const draftCli = `${python} ${skillRoot}/skills/draft-issues/scripts/issue_drafts.py`;
    const storageCli = `${python} ${skillRoot}/skills/draft-issues/scripts/check_draft_storage.py`;
    const publishCli = `${python} ${publisher === "claude" ? ".claude" : ".agents"}/skills/draft-issues/scripts/issue_drafts.py`;
    for (const name of ["to-spec", "draft-issues"]) await access(join(projectRoot, skillRoot, "skills", name, "references/publishing.md"));
    if (await exists(join(projectRoot, skillRoot, "skills/publish-issues"))) throw new Error("Retired publishing skill installed");
    const hooksInstalled = await exists(join(projectRoot, platform === "claude" ? ".claude/hooks" : ".codex/hooks"));

    // Seed an independent concurrent batch that must stay untouched.
    const foreignDir = join(projectRoot, DRAFTS_DIR, "foreign-11223344");
    await mkdir(foreignDir, { recursive: true });
    await writeFile(join(foreignDir, ".batch.json"), JSON.stringify({ version: 1, id: "foreign-11223344", name: "foreign", repository: "fixture/issues", items: {} }), "utf8");
    await writeFile(join(foreignDir, "01-foreign.md"), "# Foreign task\n\n> [AI]-afk\n\nKeep untouched.\n", "utf8");

    let createdBatchId = "";
    let reportedLocalExclude: boolean | undefined;
    let dryRunGhCalls = 0;
    const commands = {
      draftCli, storageCli,
      selectedBatch: () => createdBatchId,
      publishCli,
      onBatchStarted: (id: string, localExclude: unknown) => {
        if (typeof localExclude !== "boolean") throw new Error("Missing Git exclude result from batch allocation");
        createdBatchId = id; reportedLocalExclude = localExclude;
      },
      onBeforeLivePublish: () => {
        // Check fake-gh call count right after dry-run completed.
        const raw = readFileSync(fakeGh.statePath, "utf8");
        dryRunGhCalls = (JSON.parse(raw) as { calls: unknown[] }).calls.length;
      },
    };

    const configRoot = join(root, "claude-config");
    await mkdir(configRoot);
    await writeFile(join(configRoot, "settings.json"), "{}\n", "utf8");
    claude = await startFakeAnthropicServer({
      repoRoot: projectRoot, diagnosticsPath, scenarioCatalogHash, parseRequest: parseAnthropicMessagesRequest,
      transition: (request, repo) => claudeTransition(request, repo, commands),
    });
    const claudeEnv = claudeFixtureEnv(commonEnvironment, projectRoot, configRoot, claude);
    codex = await startFakeOpenAiServer({
      diagnosticsPath: join(root, "codex-structural.json"), scenarioCatalogHash,
      transition: (request) => codexTransition(request, projectRoot, commands),
    });
    const codexHome = await prepareCodexHome({ root, baseUrl: codex.baseUrl, trustedProjects: [projectRoot] });
    const codexEnv = isolatedCodexEnvironment(commonEnvironment, codexHome, codex.authToken, fakeGh.bin);
    // Each second turn starts a fresh native CLI of the other provider in the same fixture checkout.
    for (const [provider, drafting] of [[platform, true], [publisher, false]] as const) {
      const task = drafting ? `Draft fixture-plan for review. ${DRAFT_MARKER}`
        : `Publish batch ${createdBatchId} to fixture/issues. ${PUBLISH_MARKER}`;
      if (provider === "claude") {
        // Native default permissions, limited to this helper, the selected batch and its two draft files.
        const allow = drafting ? [`Bash(${draftCli} start --name fixture-plan --json)`,
          `Bash(${storageCli} * 01-spec.md 02-child.md)`,
          "Edit(./.harness/issue-drafts/fixture-plan-*/01-spec.md)", "Edit(./.harness/issue-drafts/fixture-plan-*/02-child.md)"]
          : [`Bash(${publishCli} list --json)`, `Bash(${publishCli} publish --batch "${createdBatchId}" --dry --json)`,
            `Bash(${publishCli} publish --batch "${createdBatchId}" --digest * --json)`];
        await writeFile(join(configRoot, "settings.json"), JSON.stringify({ permissions: { allow } }));
        const run = await runClaude(claudeArgs(`/draft-issues ${task}`, ["--session-id", randomUUID()],
          drafting ? "Bash,Write" : "Bash"), projectRoot, claudeEnv);
        requireClaudeSuccess(run, drafting ? "draft" : "publish", claude);
      } else {
        const run = await runCodex(codexArgs(["--output-last-message", join(root, "last.txt"), `$draft-issues ${task}`]), projectRoot, codexEnv, 240_000);
        requireCodexSuccess(run, codex, drafting ? "draft" : "publish");
      }
    }
    const observations = [claude.assertions(), codex.assertions()];
    const assertions = {
      checkpoints: observations.flatMap(item => item.checkpoints),
      unexpectedRequests: observations.reduce((n, item) => n + item.unexpectedRequests, 0),
    };
    const checkpoints = [
      "draft-start", "draft-check-storage", "draft-write-spec", "draft-write-child", "draft-complete",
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

    const gitExcludeConfigured = excludeText.includes(".harness/issue-drafts/");
    let ignoredByGit: boolean;
    try {
      await execFileAsync("git", ["check-ignore", "-q", "--", join(foreignDir, "01-foreign.md")], { cwd: projectRoot, env: commonEnvironment, windowsHide: true });
      ignoredByGit = true;
    } catch (error) {
      if ((error as { code?: number }).code !== 1) throw error;
      ignoredByGit = false;
    }
    const restrictedGitMetadata = !gitExcludeConfigured && platform === "chatgpt" && process.platform === "win32";
    if (reportedLocalExclude !== gitExcludeConfigured || !ignoredByGit ||
        (!gitExcludeConfigured && !restrictedGitMetadata)) {
      throw new Error(`Unexpected Git ignore effects: reported=${reportedLocalExclude}, local=${gitExcludeConfigured}, ignored=${ignoredByGit}`);
    }
    if (restrictedGitMetadata && (await readFile(join(projectRoot, DRAFTS_DIR, ".gitignore"), "utf8")) !== "*\n") {
      throw new Error("Missing drafts-only fallback for protected Git metadata");
    }
    if (dryRunGhCalls !== 0 || assertions.unexpectedRequests !== 0 || published.length !== 2 ||
        published[1]?.parent !== published[0]?.number || !published[1]?.blockedBy?.includes(published[0]!.number) ||
        batchExistsAfterPublish || !foreignBatchPreserved || gitignoreAfter !== initialGitignore) {
      throw new Error("Cross-provider publication, native links, offline preview or isolated batch effects did not match");
    }
    await runFixtureInstaller(installerWorkspace, "uninstall", ["issue-writers"], { platform: publisher });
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
      gitExcludeConfigured, restrictedGitMetadata,
      hooksInstalled,
      dryRunMadeGhCalls: dryRunGhCalls > 0,
      published,
      unexpectedRequests: assertions.unexpectedRequests,
    };
  } finally {
    await Promise.all([claude?.close(), codex?.close()]);
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

function claudeFixtureEnv(parent: NodeJS.ProcessEnv, project: string, config: string, endpoint: { baseUrl: string; authToken: string }) {
  return isolatedClaudeEnvironment(parent, {
    ANTHROPIC_BASE_URL: endpoint.baseUrl, ANTHROPIC_AUTH_TOKEN: endpoint.authToken, CLAUDE_CONFIG_DIR: config,
    CLAUDE_PROJECT_DIR: project, CLAUDE_CODE_PROJECT_DIR_NAME: "harness-issue-writers-e2e",
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1", CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION: "false",
    CLAUDE_CODE_MAX_RETRIES: "0", DISABLE_UPDATES: "1", DISABLE_AUTOUPDATER: "1",
  });
}

/** Read-only handoff: a new Claude session may only list and preview Pi's selected batch. */
export async function previewInClaude(root: string, workspace: Parameters<typeof runFixtureInstaller>[0], batchId: string) {
  await validateClaudeCli();
  if (!/^pi-plan-[a-f0-9]{8}$/u.test(batchId)) throw new Error("Invalid fixture batch selection");
  const config = join(root, "preview-claude");
  await mkdir(config);
  const cli = `${await pythonCommand()} .claude/skills/draft-issues/scripts/issue_drafts.py`;
  const allowed = [`${cli} list --json`, `${cli} publish --batch "${batchId}" --dry --json`];
  await writeFile(join(config, "settings.json"), JSON.stringify({ permissions: { allow: allowed.map(cmd => `Bash(${cmd})`) } }));
  await runFixtureInstaller(workspace, "install", ["issue-writers"], { platform: "claude" });
  const endpoint = await startFakeAnthropicServer({
    repoRoot: workspace.projectRoot, diagnosticsPath: join(root, "handoff-structural.json"),
    scenarioCatalogHash, parseRequest: parseAnthropicMessagesRequest,
    transition: (request, repo) => claudeTransition(request, repo, { draftCli: cli, publishCli: cli, storageCli: "", selectedBatch: () => batchId }),
  });
  try {
    const run = await runClaude(["--session-id", randomUUID(), "-p", "--output-format", "stream-json", "--verbose",
      "--prompt-suggestions", "false", "--tools", "Bash", "--permission-mode", "default", "--permission-prompts", "none",
      `/draft-issues Preview batch ${batchId} in fixture/issues. ${PREVIEW_MARKER}`], workspace.projectRoot,
    claudeFixtureEnv(workspace.env, workspace.projectRoot, config, endpoint));
    requireClaudeSuccess(run, "cross-provider offline preview");
    const observed = endpoint.assertions();
    if (observed.unexpectedRequests || !observed.checkpoints.includes("preview-complete")) {
      throw new Error(`Claude preview incomplete: ${observed.checkpoints.join(", ")}`);
    }
  } finally {
    await endpoint.close();
    await runFixtureInstaller(workspace, "uninstall", ["issue-writers"], { platform: "claude" });
  }
}

function claudeArgs(prompt: string, session: readonly string[], tools: string): readonly string[] {
  return [
    ...session, "-p", "--output-format", "stream-json", "--verbose", "--prompt-suggestions", "false",
    "--tools", tools, "--permission-mode", "default", "--permission-prompts", "none", prompt,
  ];
}

function codexArgs(tail: readonly string[]): readonly string[] {
  return ["exec", "--json", "--sandbox", "workspace-write", ...tail];
}

function requireClaudeSuccess(result: Awaited<ReturnType<typeof runClaude>>, turn: string, endpoint?: Awaited<ReturnType<typeof startFakeAnthropicServer>>): void {
  if (result.timedOut) throw new Error(`Claude Code timed out during ${turn}`);
  if (result.code !== 0) {
    const trace = endpoint?.assertions().observations.map(item => `${item.httpStatus}:${item.checkpoint ?? item.diagnostic ?? "unknown"}`).join(", ");
    throw new Error(`Claude Code exited ${result.code} during ${turn}: ${redactProcessError(result.stderr)}; endpoint: ${trace ?? "unknown"}`);
  }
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
