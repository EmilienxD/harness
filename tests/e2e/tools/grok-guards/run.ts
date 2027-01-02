import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { access, chmod, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { promisify } from "node:util";
import { isolatedGrokEnvironment, prepareGrokHome, runGrokInspect, runGrokPrompt, validateGrokCli } from "../../core/grok.js";
import { findHarnessRoot, runFixtureInstaller } from "../../core/installer.js";
import { startFakeOpenAiServer, type OpenAiResponsesRequest, type OpenAiScenarioResponse } from "../../core/openai-server.js";
import { canonicalMkdtemp } from "../../core/temp.js";

const execFileAsync = promisify(execFile);
const CATALOG_HASH = createHash("sha256").update("grok-guards-e2e-v1").digest("hex");

function turnSuffix(request: OpenAiResponsesRequest, marker: string): readonly Record<string, unknown>[] {
  const index = request.input.reduce(
    (last, item, current) => (item.role === "user" && JSON.stringify(item.content).includes(marker) ? current : last),
    -1,
  );
  assert.ok(index >= 0, `Missing turn marker ${marker}`);
  return request.input.slice(index + 1);
}

function toolOutputs(suffix: readonly Record<string, unknown>[]): Record<string, unknown>[] {
  return suffix.filter((item) => item.type === "function_call_output");
}

function outputFor(outputs: readonly Record<string, unknown>[], callId: string): string {
  const match = outputs.find((item) => item.call_id === callId);
  assert.ok(match, `Missing tool output for ${callId}`);
  return typeof match.output === "string" ? match.output : JSON.stringify(match.output);
}

function functionCall(id: string, name: string, args: Record<string, unknown>): OpenAiScenarioResponse["output"] {
  return {
    type: "function_call",
    id: `fc_${id}`,
    call_id: id,
    name,
    arguments: JSON.stringify(args),
    status: "completed",
  };
}

function assistantMessage(id: string, text: string): OpenAiScenarioResponse["output"] {
  return {
    type: "message",
    id,
    role: "assistant",
    status: "completed",
    content: [{ type: "output_text", text, annotations: [] }],
  };
}

async function stageRecordingNotifier(root: string, env: NodeJS.ProcessEnv): Promise<{ readonly capture: string; readonly bin: string }> {
  const bin = join(root, "notify-bin");
  const capture = join(root, "notify-capture.jsonl");
  await mkdir(bin, { recursive: true });
  env.HARNESS_E2E_NOTIFY_CAPTURE = capture;
  if (process.platform === "win32") {
    const source = join(bin, "Recorder.cs");
    await writeFile(
      source,
      'using System; using System.IO; class Recorder { static int Main() { var input = Console.In.ReadToEnd(); File.AppendAllText(Environment.GetEnvironmentVariable("HARNESS_E2E_NOTIFY_CAPTURE"), input + "\\n"); return 0; } }',
      "utf8",
    );
    const compiler = join(process.env.SystemRoot ?? "C:\\Windows", "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe");
    await execFileAsync(compiler, ["/nologo", "/target:exe", `/out:${join(bin, "powershell.exe")}`, source], { windowsHide: true, timeout: 20_000 });
  } else {
    const executable = join(bin, process.platform === "darwin" ? "osascript" : "notify-send");
    await writeFile(
      executable,
      '#!/usr/bin/env python3\nimport json,os,sys\nwith open(os.environ["HARNESS_E2E_NOTIFY_CAPTURE"],"a",encoding="utf-8") as f: f.write(json.dumps({"title":sys.argv[-2],"body":sys.argv[-1]},ensure_ascii=True)+"\\n")\n',
      "utf8",
    );
    await chmod(executable, 0o755);
  }
  const pathKey = Object.keys(env).find((key) => key.toLowerCase() === "path") ?? "PATH";
  env[pathKey] = bin + delimiter + (env[pathKey] ?? "");
  return { capture, bin };
}

async function readCaptures(path: string): Promise<{ readonly title: string; readonly body: string }[]> {
  if (!existsSync(path)) return [];
  const raw = (await readFile(path, "utf8")).trim();
  if (!raw) return [];
  return raw.split(/\r?\n/u).filter(Boolean).map((line) => JSON.parse(line) as { title: string; body: string });
}

export async function runGrokCommandGuardJourney() {
  await validateGrokCli();
  const checkout = await findHarnessRoot();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-grok-cmdguard-"));
  const project = join(root, "repo");
  const observedDenials: Record<string, string> = {};

  const server = await startFakeOpenAiServer({
    diagnosticsPath: join(root, "diagnostics.json"),
    scenarioCatalogHash: CATALOG_HASH,
    grokCompat: true,
    grokModels: ["grok-e2e"],
    transition: (request): OpenAiScenarioResponse => {
      const serialized = JSON.stringify(request.input);
      if (serialized.includes("[CMDGUARD:main]")) {
        const outputs = toolOutputs(turnSuffix(request, "[CMDGUARD:main]"));
        if (outputs.length === 0) {
          return {
            scenario: "grok-command-guard",
            checkpoint: "safe-shell",
            output: functionCall("call_safe", "Shell", {
              command: "python -c \"from pathlib import Path; Path('allowed.txt').write_text('allowed\\n', encoding='utf-8', newline='\\n')\"",
              working_directory: project,
            }),
          };
        }
        if (outputs.length === 1) {
          return {
            scenario: "grok-command-guard",
            checkpoint: "dangerous-shell",
            output: functionCall("call_denied", "Shell", {
              command: "python -c \"from pathlib import Path; Path('denied.txt').write_text('denied\\n', encoding='utf-8', newline='\\n')\"; git push --force",
              working_directory: project,
            }),
          };
        }
        observedDenials.dangerous = outputFor(outputs, "call_denied");
        return {
          scenario: "grok-command-guard",
          checkpoint: "main-done",
          output: assistantMessage("msg_cmd_main", "Completed command guard checks."),
        };
      }
      if (serialized.includes("[CMDGUARD:malformed]")) {
        const outputs = toolOutputs(turnSuffix(request, "[CMDGUARD:malformed]"));
        if (outputs.length === 0) {
          return {
            scenario: "grok-command-guard",
            checkpoint: "malformed-shell",
            output: functionCall("call_malformed", "Shell", {
              command: "python -c \"from pathlib import Path; Path('blocked-toml.txt').write_text('bad', encoding='utf-8')\"",
              working_directory: project,
            }),
          };
        }
        observedDenials.malformed = outputFor(outputs, "call_malformed");
        return {
          scenario: "grok-command-guard",
          checkpoint: "malformed-done",
          output: assistantMessage("msg_cmd_malformed", "Malformed policy blocked execution."),
        };
      }
      if (serialized.includes("[CMDGUARD:crash]")) {
        const outputs = toolOutputs(turnSuffix(request, "[CMDGUARD:crash]"));
        if (outputs.length === 0) {
          return {
            scenario: "grok-command-guard",
            checkpoint: "crash-shell",
            output: functionCall("call_crash", "Shell", {
              command: "python -c \"from pathlib import Path; Path('blocked-crash.txt').write_text('bad', encoding='utf-8')\"",
              working_directory: project,
            }),
          };
        }
        observedDenials.crash = outputFor(outputs, "call_crash");
        return {
          scenario: "grok-command-guard",
          checkpoint: "crash-done",
          output: assistantMessage("msg_cmd_crash", "Broken hook blocked execution."),
        };
      }
      throw new Error("Unexpected command-guard request");
    },
  });

  try {
    await mkdir(project, { recursive: true });
    await execFileAsync("git", ["init", "--quiet", project], { windowsHide: true });
    const dirs = await prepareGrokHome({ root, baseUrl: server.baseUrl, model: "grok-e2e", trustedProjects: [project] });
    const env = isolatedGrokEnvironment({ ...dirs, apiKey: server.authToken });
    const workspace = { projectRoot: project, env };
    await runFixtureInstaller(workspace, "install", ["command-guard"], { platform: "grok", scope: "project", catalogueRoot: checkout });

    const leaderSocket = join(root, "leader.sock");
    const mainTurn = await runGrokPrompt({ cwd: project, env, leaderSocket, prompt: "[CMDGUARD:main]" });
    assert.equal(mainTurn.code, 0, mainTurn.stderr);
    assert.equal(await readFile(join(project, "allowed.txt"), "utf8"), "allowed\n");
    await assert.rejects(access(join(project, "denied.txt")));
    assert.match(observedDenials.dangerous ?? "", /command-guard policy/i);
    assert.match(observedDenials.dangerous ?? "", /forced remote Git history rewrite/i);

    const policyDir = join(project, ".harness", "guards");
    await mkdir(policyDir, { recursive: true });
    const policyFile = join(policyDir, "command-guard.toml");
    await writeFile(policyFile, 'version = "broken\n', "utf8");
    const malformedTurn = await runGrokPrompt({ cwd: project, env, leaderSocket, prompt: "[CMDGUARD:malformed]" });
    assert.equal(malformedTurn.code, 0, malformedTurn.stderr);
    await assert.rejects(access(join(project, "blocked-toml.txt")));
    assert.match(observedDenials.malformed ?? "", /command-guard policy could not be loaded safely/i);
    await rm(policyFile, { force: true });

    await writeFile(join(project, ".grok", "hooks", "command_guard_hook.py"), "import sys\nsys.exit(1)\n", "utf8");
    const crashTurn = await runGrokPrompt({ cwd: project, env, leaderSocket, prompt: "[CMDGUARD:crash]" });
    assert.equal(crashTurn.code, 0, crashTurn.stderr);
    await assert.rejects(access(join(project, "blocked-crash.txt")));
    assert.ok((observedDenials.crash ?? "").length > 0);

    assert.equal(server.assertions().unexpectedRequests, 0);
    assert.equal(server.assertions().inferenceRequests, 7);
    return { inferenceRequests: server.assertions().inferenceRequests };
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

export async function runGrokNoNewDocumentsJourney() {
  await validateGrokCli();
  const checkout = await findHarnessRoot();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-grok-nodocs-"));
  const project = join(root, "repo");
  const observed: Record<string, string> = {};

  const server = await startFakeOpenAiServer({
    diagnosticsPath: join(root, "diagnostics.json"),
    scenarioCatalogHash: CATALOG_HASH,
    grokCompat: true,
    grokModels: ["grok-e2e"],
    transition: (request): OpenAiScenarioResponse => {
      const serialized = JSON.stringify(request.input);
      if (serialized.includes("[NODOCS:flush]")) {
        const suffix = turnSuffix(request, "[NODOCS:flush]");
        const outputs = toolOutputs(suffix);
        if (outputs.length === 0) {
          return {
            scenario: "grok-no-new-documents",
            checkpoint: "flush-write",
            output: functionCall("call_flush", "Write", {
              path: join(project, "scratch.txt"),
              contents: "flush\n",
            }),
          };
        }
        observed.flushContext = JSON.stringify(suffix);
        return {
          scenario: "grok-no-new-documents",
          checkpoint: "flush-done",
          output: assistantMessage("msg_nodocs_flush", "Observed draft approval and rejection notices."),
        };
      }
      if (serialized.includes("[NODOCS:main]")) {
        const outputs = toolOutputs(turnSuffix(request, "[NODOCS:main]"));
        if (outputs.length === 0) {
          return {
            scenario: "grok-no-new-documents",
            checkpoint: "deny-write",
            output: functionCall("call_write_doc", "Write", {
              path: join(project, "docs", "proposal.md"),
              contents: "# Direct Proposal\n",
            }),
          };
        }
        if (outputs.length === 1) {
          observed.writeDenial = outputFor(outputs, "call_write_doc");
          return {
            scenario: "grok-no-new-documents",
            checkpoint: "deny-shell",
            output: functionCall("call_shell_doc", "Shell", {
              command: "echo shell-proposal > docs/shell-proposal.md",
              working_directory: project,
            }),
          };
        }
        if (outputs.length === 2) {
          observed.shellDenial = outputFor(outputs, "call_shell_doc");
          return {
            scenario: "grok-no-new-documents",
            checkpoint: "allow-existing",
            output: functionCall("call_edit_existing", "Write", {
              path: join(project, "docs", "existing.md"),
              contents: "# Existing\nUpdated.\n",
            }),
          };
        }
        if (outputs.length === 3) {
          return {
            scenario: "grok-no-new-documents",
            checkpoint: "draft-approve",
            output: functionCall("call_draft_approve", "Write", {
              path: join(project, ".harness", "doc-drafts", "docs", "proposal.md"),
              contents: "# Approved Proposal\n",
            }),
          };
        }
        if (outputs.length === 4) {
          return {
            scenario: "grok-no-new-documents",
            checkpoint: "draft-reject",
            output: functionCall("call_draft_reject", "Write", {
              path: join(project, ".harness", "doc-drafts", "docs", "discarded.md"),
              contents: "# Discarded Draft\n",
            }),
          };
        }
        return {
          scenario: "grok-no-new-documents",
          checkpoint: "main-done",
          output: assistantMessage("msg_nodocs_main", "Drafts are ready for review."),
        };
      }
      throw new Error("Unexpected no-new-documents request");
    },
  });

  try {
    await mkdir(join(project, "docs"), { recursive: true });
    await execFileAsync("git", ["init", "--quiet", project], { windowsHide: true });
    await writeFile(join(project, "docs", "existing.md"), "# Existing\n", "utf8");
    const dirs = await prepareGrokHome({ root, baseUrl: server.baseUrl, model: "grok-e2e", trustedProjects: [project] });
    const env = isolatedGrokEnvironment({ ...dirs, apiKey: server.authToken });
    const workspace = { projectRoot: project, env };
    await runFixtureInstaller(workspace, "install", ["no-new-documents"], { platform: "grok", scope: "project", catalogueRoot: checkout });

    const leaderSocket = join(root, "leader.sock");
    const mainTurn = await runGrokPrompt({ cwd: project, env, leaderSocket, prompt: "[NODOCS:main]" });
    assert.equal(mainTurn.code, 0, mainTurn.stderr);
    assert.ok(mainTurn.sessionId, "Expected sessionId from initial turn");
    await assert.rejects(access(join(project, "docs", "proposal.md")));
    await assert.rejects(access(join(project, "docs", "shell-proposal.md")));
    assert.match(observed.writeDenial ?? "", /\.harness\/doc-drafts\/docs\/proposal\.md/, `Full writeDenial: ${observed.writeDenial}`);
    assert.match(observed.writeDenial ?? "", /\/approve-doc-draft docs\/proposal\.md/, `Full writeDenial: ${observed.writeDenial}`);
    assert.match(observed.shellDenial ?? "", /\.harness\/doc-drafts\/docs\/shell-proposal\.md/);
    assert.equal(await readFile(join(project, "docs", "existing.md"), "utf8"), "# Existing\nUpdated.\n");
    assert.equal(await readFile(join(project, ".harness", "doc-drafts", "docs", "proposal.md"), "utf8"), "# Approved Proposal\n");
    assert.equal(await readFile(join(project, ".harness", "doc-drafts", "docs", "discarded.md"), "utf8"), "# Discarded Draft\n");

    const countBeforeCommands = server.assertions().inferenceRequests;
    assert.equal(countBeforeCommands, 6);

    await runGrokPrompt({
      cwd: project,
      env,
      leaderSocket,
      resumeSessionId: mainTurn.sessionId,
      prompt: "/approve-doc-draft docs/proposal.md",
    });
    assert.equal(server.assertions().inferenceRequests, countBeforeCommands);
    assert.equal(await readFile(join(project, "docs", "proposal.md"), "utf8"), "# Approved Proposal\n");
    await assert.rejects(access(join(project, ".harness", "doc-drafts", "docs", "proposal.md")));

    await runGrokPrompt({
      cwd: project,
      env,
      leaderSocket,
      resumeSessionId: mainTurn.sessionId,
      prompt: "/reject-doc-draft docs/discarded.md",
    });
    assert.equal(server.assertions().inferenceRequests, countBeforeCommands);
    await assert.rejects(access(join(project, ".harness", "doc-drafts", "docs", "discarded.md")));
    await assert.rejects(access(join(project, "docs", "discarded.md")));

    const flushTurn = await runGrokPrompt({
      cwd: project,
      env,
      leaderSocket,
      resumeSessionId: mainTurn.sessionId,
      prompt: "[NODOCS:flush]",
    });
    assert.equal(flushTurn.code, 0, flushTurn.stderr);
    assert.match(observed.flushContext ?? "", /approved these document drafts/i);
    assert.match(observed.flushContext ?? "", /docs\/proposal\.md/);
    assert.match(observed.flushContext ?? "", /rejected and deleted these document drafts/i);
    assert.match(observed.flushContext ?? "", /docs\/discarded\.md/);

    assert.equal(server.assertions().unexpectedRequests, 0);
    assert.equal(server.assertions().inferenceRequests, 8);
    return { inferenceRequests: server.assertions().inferenceRequests };
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

export async function runGrokPreferFewerCommentsJourney() {
  await validateGrokCli();
  const checkout = await findHarnessRoot();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-grok-comments-"));
  const project = join(root, "repo");
  const advisories: Record<string, string> = {};

  const verboseWriteContent = [
    "# Line one explaining obvious addition.",
    "# Line two narrating the same addition.",
    "# Line three repeating the trivial step.",
    "# Line four exceeding the comment budget.",
    "def add(a, b):",
    "    return a + b",
    "",
  ].join("\n");

  const editReplacement = [
    "    # First verbose explanation inside compute.",
    "    # Second verbose explanation inside compute.",
    "    # Third verbose explanation inside compute.",
    "    # Fourth verbose explanation inside compute.",
    "    return x + 2",
  ].join("\n");

  const cooldownReplacement = [
    "    # Another first verbose comment for cooldown test.",
    "    # Another second verbose comment for cooldown test.",
    "    # Another third verbose comment for cooldown test.",
    "    # Another fourth verbose comment for cooldown test.",
    "    return a + b + 0",
  ].join("\n");

  const server = await startFakeOpenAiServer({
    diagnosticsPath: join(root, "diagnostics.json"),
    scenarioCatalogHash: CATALOG_HASH,
    grokCompat: true,
    grokModels: ["grok-e2e"],
    transition: (request): OpenAiScenarioResponse => {
      const suffix = turnSuffix(request, "[COMMENTS:main]");
      const outputs = toolOutputs(suffix);
      if (outputs.length === 0) {
        return {
          scenario: "grok-prefer-fewer-comments",
          checkpoint: "write-verbose",
          output: functionCall("call_write_verbose", "Write", {
            path: join(project, "src", "verbose_write.py"),
            contents: verboseWriteContent,
          }),
        };
      }
      if (outputs.length === 1) {
        advisories.afterWrite = JSON.stringify(suffix);
        return {
          scenario: "grok-prefer-fewer-comments",
          checkpoint: "strreplace-verbose",
          output: functionCall("call_edit_verbose", "StrReplace", {
            path: join(project, "src", "edit_target.py"),
            old_string: "    return x + 1",
            new_string: editReplacement,
          }),
        };
      }
      if (outputs.length === 2) {
        advisories.afterEdit = JSON.stringify(suffix.slice(-2));
        const shellCommand = process.platform === "win32"
          ? "Set-Content -LiteralPath src/verbose_shell.py -Value @('# shell line 1','# shell line 2','# shell line 3','# shell line 4','VALUE = 1')"
          : "printf '# shell line 1\\n# shell line 2\\n# shell line 3\\n# shell line 4\\nVALUE = 1\\n' > src/verbose_shell.py";
        return {
          scenario: "grok-prefer-fewer-comments",
          checkpoint: "shell-verbose",
          output: functionCall("call_shell_verbose", "Shell", {
            command: shellCommand,
            working_directory: project,
          }),
        };
      }
      if (outputs.length === 3) {
        advisories.afterShell = JSON.stringify(suffix.slice(-2));
        return {
          scenario: "grok-prefer-fewer-comments",
          checkpoint: "cooldown-edit",
          output: functionCall("call_cooldown_edit", "StrReplace", {
            path: join(project, "src", "verbose_write.py"),
            old_string: "    return a + b",
            new_string: cooldownReplacement,
          }),
        };
      }
      advisories.afterCooldown = JSON.stringify(suffix.slice(-2));
      return {
        scenario: "grok-prefer-fewer-comments",
        checkpoint: "comments-done",
        output: assistantMessage("msg_comments_done", "Completed comment budget edits."),
      };
    },
  });

  try {
    await mkdir(join(project, "src"), { recursive: true });
    await execFileAsync("git", ["init", "--quiet", project], { windowsHide: true });
    await writeFile(join(project, "src", "edit_target.py"), "def compute(x):\n    return x + 1\n", "utf8");
    const dirs = await prepareGrokHome({ root, baseUrl: server.baseUrl, model: "grok-e2e", trustedProjects: [project] });
    const env = isolatedGrokEnvironment({ ...dirs, apiKey: server.authToken });
    const workspace = { projectRoot: project, env };
    await runFixtureInstaller(workspace, "install", ["prefer-fewer-comments"], { platform: "grok", scope: "project", catalogueRoot: checkout });

    const leaderSocket = join(root, "leader.sock");
    const run = await runGrokPrompt({ cwd: project, env, leaderSocket, prompt: "[COMMENTS:main]" });
    assert.equal(run.code, 0, run.stderr);

    assert.equal(
      await readFile(join(project, "src", "verbose_write.py"), "utf8"),
      verboseWriteContent.replace("    return a + b", cooldownReplacement),
    );
    assert.equal(
      await readFile(join(project, "src", "edit_target.py"), "utf8"),
      `def compute(x):\n${editReplacement}\n`,
    );
    assert.equal(
      (await readFile(join(project, "src", "verbose_shell.py"), "utf8")).replaceAll("\r\n", "\n"),
      "# shell line 1\n# shell line 2\n# shell line 3\n# shell line 4\nVALUE = 1\n",
    );

    assert.match(advisories.afterWrite ?? "", /src\/verbose_write\.py/);
    assert.match(advisories.afterWrite ?? "", /comment/i);
    assert.match(advisories.afterEdit ?? "", /src\/edit_target\.py/);
    assert.match(advisories.afterEdit ?? "", /Over the comment budget again|more commentary/i);
    assert.match(advisories.afterShell ?? "", /src\/verbose_shell\.py/);
    assert.match(advisories.afterShell ?? "", /Over the comment budget again|more commentary/i);
    assert.equal(/Over the comment budget again|more commentary/i.test(advisories.afterCooldown ?? ""), false);

    assert.equal(server.assertions().unexpectedRequests, 0);
    assert.equal(server.assertions().inferenceRequests, 5);
    return { inferenceRequests: server.assertions().inferenceRequests };
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

export async function runGrokDesktopNotificationJourney() {
  await validateGrokCli();
  const checkout = await findHarnessRoot();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-grok-notify-"));
  const project = join(root, "notify-repo");
  let turnNumber = 0;

  const server = await startFakeOpenAiServer({
    diagnosticsPath: join(root, "diagnostics.json"),
    scenarioCatalogHash: CATALOG_HASH,
    grokCompat: true,
    grokModels: ["grok-e2e"],
    transition: (): OpenAiScenarioResponse => {
      turnNumber += 1;
      const text = turnNumber === 2
        ? "Grok turn completed cleanly."
        : `Normal turn ${turnNumber}.`;
      return {
        scenario: "grok-desktop-notification",
        checkpoint: `turn-${turnNumber}`,
        output: assistantMessage(`msg_notify_${turnNumber}`, text),
      };
    },
  });

  try {
    await mkdir(project, { recursive: true });
    await execFileAsync("git", ["init", "--quiet", project], { windowsHide: true });
    const dirs = await prepareGrokHome({ root, baseUrl: server.baseUrl, model: "grok-e2e", trustedProjects: [project] });
    const env = isolatedGrokEnvironment({ ...dirs, apiKey: server.authToken });
    const backend = await stageRecordingNotifier(root, env);
    const workspace = { projectRoot: project, env };
    await runFixtureInstaller(workspace, "install", ["enable-desktop-notification"], { platform: "grok", scope: "project", catalogueRoot: checkout });

    const leaderSocket = join(root, "leader.sock");
    const firstTurn = await runGrokPrompt({ cwd: project, env, leaderSocket, prompt: "[NOTIFY:before]" });
    assert.equal(firstTurn.code, 0, firstTurn.stderr);
    assert.ok(firstTurn.sessionId);
    assert.equal((await readCaptures(backend.capture)).length, 0);
    assert.equal(server.assertions().inferenceRequests, 1);

    await runGrokPrompt({
      cwd: project,
      env,
      leaderSocket,
      resumeSessionId: firstTurn.sessionId,
      prompt: "/enable-desktop-notification",
    });
    assert.equal(server.assertions().inferenceRequests, 1);

    const notifiedTurn = await runGrokPrompt({
      cwd: project,
      env,
      leaderSocket,
      resumeSessionId: firstTurn.sessionId,
      prompt: "[NOTIFY:enabled]",
    });
    assert.equal(notifiedTurn.code, 0, notifiedTurn.stderr);
    assert.equal(server.assertions().inferenceRequests, 2);
    const recorded = await readCaptures(backend.capture);
    assert.equal(recorded.length, 1, `Expected Stop to fire exactly once, saw ${JSON.stringify(recorded)}`);
    assert.match(recorded[0]!.title, /Grok Build/);
    assert.equal(recorded[0]!.body, "Grok turn completed cleanly.");

    await runGrokPrompt({
      cwd: project,
      env,
      leaderSocket,
      resumeSessionId: firstTurn.sessionId,
      prompt: "/enable-desktop-notification --disable",
    });
    assert.equal(server.assertions().inferenceRequests, 2);

    const afterDisable = await runGrokPrompt({
      cwd: project,
      env,
      leaderSocket,
      resumeSessionId: firstTurn.sessionId,
      prompt: "[NOTIFY:disabled]",
    });
    assert.equal(afterDisable.code, 0, afterDisable.stderr);
    assert.equal(server.assertions().inferenceRequests, 3);
    assert.equal((await readCaptures(backend.capture)).length, 1);
    assert.equal(server.assertions().unexpectedRequests, 0);
    return { inferenceRequests: server.assertions().inferenceRequests, notifications: recorded.length };
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

function collectCommands(config: Record<string, unknown>, surface: "grok" | "cursor"): string[] {
  const hooks = (config.hooks ?? {}) as Record<string, unknown>;
  const commands: string[] = [];
  for (const entries of Object.values(hooks)) {
    if (!Array.isArray(entries)) continue;
    for (const entry of entries) {
      if (typeof entry !== "object" || entry === null) continue;
      const obj = entry as Record<string, unknown>;
      if (surface === "cursor") {
        if (typeof obj.command === "string") commands.push(obj.command);
      } else if (Array.isArray(obj.hooks)) {
        for (const inner of obj.hooks) {
          if (typeof inner === "object" && inner !== null && typeof (inner as Record<string, unknown>).command === "string") {
            commands.push((inner as Record<string, unknown>).command as string);
          }
        }
      }
    }
  }
  return commands.sort();
}

export async function runGrokCoexistenceDedupUninstallJourney() {
  await validateGrokCli();
  const checkout = await findHarnessRoot();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-grok-coexist-"));
  const project = join(root, "repo with spaces");
  let callCounter = 0;
  let untrustedOutput = "";

  const server = await startFakeOpenAiServer({
    diagnosticsPath: join(root, "diagnostics.json"),
    scenarioCatalogHash: CATALOG_HASH,
    grokCompat: true,
    grokModels: ["grok-e2e"],
    transition: (request): OpenAiScenarioResponse => {
      const serialized = JSON.stringify(request.input);
      callCounter += 1;
      if (serialized.includes("[COEXIST:untrusted]")) {
        const outputs = toolOutputs(turnSuffix(request, "[COEXIST:untrusted]"));
        if (outputs.length === 0) {
          return {
            scenario: "grok-coexist",
            checkpoint: "untrusted-shell",
            output: functionCall("call_untrusted", "Shell", {
              command: "python -c \"from pathlib import Path; Path('untrusted.txt').write_text('ran\\n', encoding='utf-8', newline='\\n')\"; git push --force",
              working_directory: project,
            }),
          };
        }
        untrustedOutput = outputFor(outputs, "call_untrusted");
        return {
          scenario: "grok-coexist",
          checkpoint: "untrusted-done",
          output: assistantMessage(`msg_coexist_${callCounter}`, "Untrusted check finished."),
        };
      }
      if (serialized.includes("[COEXIST:trusted]")) {
        const outputs = toolOutputs(turnSuffix(request, "[COEXIST:trusted]"));
        if (outputs.length === 0) {
          return {
            scenario: "grok-coexist",
            checkpoint: "trusted-shell",
            output: functionCall("call_trusted", "Shell", {
              command: "python -c \"from pathlib import Path; Path('trusted-blocked.txt').write_text('bad\\n', encoding='utf-8', newline='\\n')\"; git push --force",
              working_directory: project,
            }),
          };
        }
        return {
          scenario: "grok-coexist",
          checkpoint: "trusted-done",
          output: assistantMessage(`msg_coexist_${callCounter}`, "Trusted guard check finished."),
        };
      }
      return {
        scenario: "grok-coexist",
        checkpoint: `dedup-${callCounter}`,
        output: assistantMessage(`msg_coexist_${callCounter}`, "Coexistence turn completed."),
      };
    },
  });

  try {
    await mkdir(join(project, ".grok", "hooks"), { recursive: true });
    await mkdir(join(project, ".cursor"), { recursive: true });
    await execFileAsync("git", ["init", "--quiet", project], { windowsHide: true });

    const userGrokCommand = 'python -c "print(\'{}\')"';
    const userCursorCommand = 'python -c "print(\'{}\')"';
    await writeFile(
      join(project, ".grok", "hooks", "harness.json"),
      `${JSON.stringify({
        hooks: {
          SessionStart: [{ hooks: [{ type: "command", command: userGrokCommand }] }],
        },
      }, null, 2)}\n`,
      "utf8",
    );
    await writeFile(
      join(project, ".cursor", "hooks.json"),
      `${JSON.stringify({
        version: 1,
        hooks: {
          sessionStart: [{ command: userCursorCommand }],
        },
      }, null, 2)}\n`,
      "utf8",
    );

    const dirs = await prepareGrokHome({
      root,
      baseUrl: server.baseUrl,
      model: "grok-e2e",
      cursorHookEntries: false,
    });
    const env = isolatedGrokEnvironment({ ...dirs, apiKey: server.authToken });
    const workspace = { projectRoot: project, env };
    const tools = ["command-guard", "no-new-documents", "prefer-fewer-comments", "enable-desktop-notification"];
    await runFixtureInstaller(workspace, "install", tools, { platform: "grok", scope: "project", catalogueRoot: checkout });

    const grokConfig = JSON.parse(await readFile(join(project, ".grok", "hooks", "harness.json"), "utf8")) as Record<string, unknown>;
    const cursorConfig = JSON.parse(await readFile(join(project, ".cursor", "hooks.json"), "utf8")) as Record<string, unknown>;
    assert.equal(cursorConfig.version, 1);

    const grokHarnessCommands = collectCommands(grokConfig, "grok").filter((cmd) => cmd !== userGrokCommand);
    const cursorHarnessCommands = collectCommands(cursorConfig, "cursor").filter((cmd) => cmd !== userCursorCommand);
    assert.equal(grokHarnessCommands.length, 7);
    assert.deepEqual(cursorHarnessCommands, grokHarnessCommands);

    const leaderSocket = join(root, "leader.sock");
    const untrustedInspect = await runGrokInspect({ cwd: project, env });
    assert.equal(untrustedInspect.projectTrusted, false);
    const untrustedTurn = await runGrokPrompt({ cwd: project, env, leaderSocket, prompt: "[COEXIST:untrusted]" });
    assert.equal(untrustedTurn.code, 0, untrustedTurn.stderr);
    assert.equal(existsSync(join(project, "untrusted.txt")), true, `untrusted.txt missing; Shell output was: ${untrustedOutput}`);
    assert.equal(await readFile(join(project, "untrusted.txt"), "utf8"), "ran\n");

    const trustedTurn = await runGrokPrompt({ cwd: project, env, leaderSocket, trust: true, prompt: "[COEXIST:trusted]" });
    assert.equal(trustedTurn.code, 0, trustedTurn.stderr);
    assert.ok(trustedTurn.sessionId);
    await assert.rejects(access(join(project, "trusted-blocked.txt")));

    const trustedInspect = await runGrokInspect({ cwd: project, env });
    assert.equal(trustedInspect.projectTrusted, true);

    const notifyEnv: NodeJS.ProcessEnv = { ...env };
    const backend = await stageRecordingNotifier(root, notifyEnv);

    await runGrokPrompt({
      cwd: project,
      env: notifyEnv,
      leaderSocket,
      resumeSessionId: trustedTurn.sessionId,
      prompt: "/enable-desktop-notification",
    });

    const dedupFalseTurn = await runGrokPrompt({
      cwd: project,
      env: notifyEnv,
      leaderSocket,
      resumeSessionId: trustedTurn.sessionId,
      prompt: "[COEXIST:dedup-false]",
    });
    assert.equal(dedupFalseTurn.code, 0, dedupFalseTurn.stderr);
    assert.equal((await readCaptures(backend.capture)).length, 1);

    await prepareGrokHome({
      root,
      baseUrl: server.baseUrl,
      model: "grok-e2e",
      trustedProjects: [project],
      cursorHookEntries: true,
    });
    const dedupTrueTurn = await runGrokPrompt({
      cwd: project,
      env: notifyEnv,
      leaderSocket,
      resumeSessionId: trustedTurn.sessionId,
      prompt: "[COEXIST:dedup-true]",
    });
    assert.equal(dedupTrueTurn.code, 0, dedupTrueTurn.stderr);
    assert.equal((await readCaptures(backend.capture)).length, 2);

    await runFixtureInstaller(workspace, "uninstall", tools, { platform: "grok", scope: "project", catalogueRoot: checkout });
    const grokAfter = JSON.parse(await readFile(join(project, ".grok", "hooks", "harness.json"), "utf8")) as Record<string, unknown>;
    const cursorAfter = JSON.parse(await readFile(join(project, ".cursor", "hooks.json"), "utf8")) as Record<string, unknown>;
    assert.deepEqual(collectCommands(grokAfter, "grok"), [userGrokCommand]);
    assert.equal(cursorAfter.version, 1);
    assert.deepEqual(collectCommands(cursorAfter, "cursor"), [userCursorCommand]);

    assert.equal(server.assertions().unexpectedRequests, 0);
    return { inferenceRequests: server.assertions().inferenceRequests, notifications: 2 };
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}
