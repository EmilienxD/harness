import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { access, mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { delimiter, join, resolve } from "node:path";
import { promisify } from "node:util";
import { createPiFixture } from "../../core/pi-fixture.js";
import { runFixtureInstaller } from "../../core/installer.js";
import { bundledCommand } from "../../core/on-demand.js";
import { createPiToolScenario } from "../../core/pi-scenario.js";
import { containsPath } from "../../core/path.js";
import { createFakeGh, initializeRepository, pythonCommand, readPublishedIssues } from "../issues/support.js";

const execFileAsync = promisify(execFile);

async function setup(fixture: Awaited<ReturnType<typeof createPiFixture>>, packages: string[], scope: "project" | "user") {
  const gh = await createFakeGh(fixture.root);
  Object.assign(fixture.workspace.env, {
    PATH: `${gh.bin}${delimiter}${fixture.workspace.env.PATH ?? process.env.PATH ?? ""}`,
    PYTHONPATH: gh.bin, HARNESS_E2E_NODE: process.execPath, HARNESS_E2E_FAKE_GH: join(gh.bin, "fake-gh.cjs"),
  });
  await writeFile(join(fixture.workspace.projectRoot, ".gitignore"), ".pi/\n");
  await writeFile(join(fixture.workspace.projectRoot, "target.txt"), "before\n");
  await initializeRepository(fixture.workspace.projectRoot);
  await execFileAsync("git", ["remote", "add", "origin", "https://github.test/fixture/issues.git"], { cwd: fixture.workspace.projectRoot, windowsHide: true });
  await runFixtureInstaller(fixture.workspace, "install", packages, { scope });
  return gh;
}

function text(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(text).join("\n");
  if (value && typeof value === "object") return Object.values(value).map(text).join("\n");
  return "";
}

function parseJsonBlock(rendered: string): Record<string, unknown> {
  for (let i = 0; i < rendered.length; i += 1) {
    if (rendered[i] !== "{") continue;
    for (let end = rendered.length; end > i; end -= 1) {
      if (rendered[end - 1] !== "}") continue;
      try {
        const parsed = JSON.parse(rendered.slice(i, end)) as unknown;
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed) && ("ok" in parsed || "batches" in parsed)) {
          return parsed as Record<string, unknown>;
        }
      } catch { }
    }
  }
  throw new Error("Command output did not include expected JSON");
}

export async function runPiIssueReaders(scope: "project" | "user", mode: "json" | "rpc") {
  const shell = process.platform === "win32" ? "powershell" : "bash";
  const python = await pythonCommand();
  const addressMarker = "[E2E:pi-issue-readers:address]";
  const reviewMarker = "[E2E:pi-issue-readers:review]";
  const dirtyMarker = "[E2E:pi-issue-readers:dirty]";
  let addressCmd = "";
  let reviewCmd = "";

  const fixture = await createPiFixture({
    scenarioCatalogHash: createHash("sha256").update("pi-issue-readers:v2").digest("hex"),
    transition: (request) => {
      const userText = request.input.filter((item) => item.role === "user").map((item) => text(item.content)).join("\n");
      // Verify no stale pre-inference hook or Pi extension injected context into user prompts.
      if (/^# (Address|Review) context$/m.test(userText) || userText.includes("GitHub issue source material")) {
        throw new Error("Pi issue-readers received unexpected pre-inference injected context");
      }
      if (userText.includes(dirtyMarker)) {
        return createPiToolScenario({
          name: "pi-issue-readers-dirty",
          marker: dirtyMarker,
          steps: [
            {
              checkpoint: "prepare-dirty-address",
              tool: shell,
              input: { command: `${addressCmd} address 42 --format json` },
              verifyResult: (output) => {
                const rendered = text(output);
                const parsed = JSON.parse(rendered.slice(rendered.indexOf("{"))) as {
                  checkout: { clean: boolean; changed_files: string[] };
                  issues: { number: number }[];
                };
                assert.equal(parsed.checkout.clean, false);
                assert.ok(parsed.checkout.changed_files.some((entry) => entry.includes("target.txt")));
                assert.equal(parsed.issues[0]?.number, 42);
              },
            },
          ],
        }).transition(request);
      }
      if (userText.includes(reviewMarker)) {
        return createPiToolScenario({
          name: "pi-issue-readers-review",
          marker: reviewMarker,
          steps: [
            {
              checkpoint: "prepare-review",
              tool: shell,
              input: { command: `${reviewCmd} review https://github.com/fixture/issues/issues/42 --format json` },
              verifyResult: (output) => {
                const rendered = text(output);
                const parsed = JSON.parse(rendered.slice(rendered.indexOf("{"))) as {
                  scope: { kind: string; files: string[] };
                  issues: { number: number }[];
                };
                assert.equal(parsed.scope.kind, "working_tree");
                assert.ok(parsed.scope.files.some((entry) => entry.includes("target.txt")));
                assert.equal(parsed.issues[0]?.number, 42);
              },
            },
          ],
        }).transition(request);
      }
      return createPiToolScenario({
        name: "pi-issue-readers-address",
        marker: addressMarker,
        steps: [
          {
            checkpoint: "prepare-address",
            tool: shell,
            input: { command: `${addressCmd} address 42 --format json` },
            verifyResult: (output) => {
              const rendered = text(output);
              const parsed = JSON.parse(rendered.slice(rendered.indexOf("{"))) as {
                checkout: { clean: boolean };
                lookup_performed: boolean;
                issues: { number: number; title: string }[];
              };
              assert.equal(parsed.checkout.clean, true);
              assert.equal(parsed.lookup_performed, true);
              assert.equal(parsed.issues[0]?.number, 42);
              assert.equal(parsed.issues[0]?.title, "Address the deterministic fixture");
            },
          },
          { checkpoint: "implement", tool: "write", input: { path: "target.txt", content: "after\n" } },
        ],
      }).transition(request);
    },
  });
  try {
    const project = fixture.workspace.projectRoot;
    const settingsPath = join(project, ".pi", "settings.json");
    const settings = JSON.parse(await readFile(settingsPath, "utf8")) as Record<string, unknown>;
    settings.defaultTools = ["read", "write", "edit", shell];
    settings.enableSkillCommands = false;
    await writeFile(settingsPath, JSON.stringify(settings));
    const settingsBeforeInstall = await readFile(settingsPath, "utf8");

    const gh = await setup(fixture, ["issue-readers"], scope);
    assert.equal(await readFile(settingsPath, "utf8"), settingsBeforeInstall);

    const platform = scope === "project" ? join(project, ".pi") : fixture.workspace.agentDir;
    const addressSkill = join(platform, "skills", "address-this", "SKILL.md");
    const reviewSkill = join(platform, "skills", "review-this", "SKILL.md");
    const addressScript = join(platform, "skills", "address-this", "scripts", "issue_context.py");
    const reviewScript = join(platform, "skills", "review-this", "scripts", "issue_context.py");
    await access(addressSkill);
    await access(reviewSkill);
    await access(addressScript);
    await access(reviewScript);
    assert.deepEqual((await readdir(join(platform, "skills", "address-this"))).sort(), ["SKILL.md", "scripts"]);
    assert.deepEqual((await readdir(join(platform, "skills", "review-this"))).sort(), ["SKILL.md", "scripts"]);
    await assert.rejects(access(join(platform, "npm", "node_modules", "harness-pi-issue-readers")));
    await assert.rejects(access(join(platform, "npm", "node_modules", "harness-pi-pi-issue-workflows")));
    await assert.rejects(access(join(platform, "hooks")));

    addressCmd = bundledCommand(addressSkill, "issue_context.py", python, shell).shell;
    reviewCmd = bundledCommand(reviewSkill, "issue_context.py", python, shell).shell;

    const rpc = fixture.rpc();
    const discovered = await rpc.request("get_commands");
    const commands = (discovered.data as { commands: { name: string; source: string; sourceInfo?: { path?: string } }[] }).commands;
    for (const [name, expectedPath] of [["skill:address-this", addressSkill], ["skill:review-this", reviewSkill]] as const) {
      const cmd = commands.find((entry) => entry.name === name && entry.source === "skill");
      assert.ok(cmd?.sourceInfo?.path && resolve(cmd.sourceInfo.path) === resolve(expectedPath));
    }
    assert.equal(commands.some((entry) => entry.name === "address-this" || entry.name === "review-this"), false);

    // 1. Address workflow prepares context explicitly and implements target.txt.
    const addressPrompt = `/skill:address-this 42 ${addressMarker}`;
    const run = mode === "json" ? await fixture.runJson({ prompt: addressPrompt }) : await rpc.prompt(addressPrompt);
    assert.equal(run.status, "success");
    assert.equal(run.toolExecutions.some((tool) => tool.isError), false);
    assert.equal(await readFile(join(project, "target.txt"), "utf8"), "after\n");
    assert.equal(fixture.assertions().inferenceRequests, 3);

    // 2. Review workflow pins dirty working-tree target and loads issue #42 via its own bundled script.
    const review = await fixture.runJson({ prompt: `/skill:review-this https://github.com/fixture/issues/issues/42 ${reviewMarker}` });
    assert.equal(review.status, "success");
    assert.equal(review.toolExecutions.some((tool) => tool.isError), false);
    assert.equal(fixture.assertions().inferenceRequests, 5);

    // 3. Interactive dirty address succeeds and reports dirty state; strict automated check rejects dirty checkout.
    const dirtyRun = await fixture.rpc().prompt(`/skill:address-this 42 ${dirtyMarker}`);
    assert.equal(dirtyRun.status, "success");
    assert.equal(dirtyRun.toolExecutions.some((tool) => tool.isError), false);
    assert.equal(fixture.assertions().inferenceRequests, 7);

    await assert.rejects(
      execFileAsync(python, [addressScript, "address", "42", "--strict"], { cwd: project, env: fixture.workspace.env, windowsHide: true }),
      (error: { code?: number }) => error.code === 2,
    );

    const state = JSON.parse(await readFile(gh.statePath, "utf8")) as { calls: string[][] };
    assert.equal(state.calls.filter((call) => call[0] === "api").length, 3);

    // 4. GitHub failure exits non-zero rather than masquerading as empty context.
    await writeFile(join(gh.bin, "fake-gh.cjs"), "process.exitCode = 1;\n");
    await assert.rejects(
      execFileAsync(python, [reviewScript, "review", "42"], { cwd: project, env: fixture.workspace.env, windowsHide: true }),
      (error: { code?: number }) => error.code === 2,
    );

    // 5. Clean uninstall removes both standalone skills and leaves settings untouched.
    await runFixtureInstaller(fixture.workspace, "uninstall", ["issue-readers"], { scope });
    await assert.rejects(access(addressSkill));
    await assert.rejects(access(reviewSkill));
    await assert.rejects(access(addressScript));
    await assert.rejects(access(reviewScript));
    assert.equal(await readFile(settingsPath, "utf8"), settingsBeforeInstall);
    assert.equal(fixture.assertions().unexpectedRequests, 0);
    return { version: fixture.version, scope, mode, inferenceRequests: fixture.assertions().inferenceRequests };
  } finally { await fixture.close(); }
}

export async function runPiIssueWriters(scope: "project" | "user",
  previewElsewhere?: (root: string, workspace: Parameters<typeof runFixtureInstaller>[0], batchId: string) => Promise<void>) {
  const shell = process.platform === "win32" ? "powershell" : "bash";
  const python = await pythonCommand();
  const specMarker = "[E2E:pi-issue-writers:to-spec]";
  const draftMarker = "[E2E:pi-issue-writers:draft]";
  const publishMarker = "[E2E:pi-issue-writers:publish]";
  const reviewMarker = "[E2E:pi-issue-writers:review]";
  const refusalMarker = "[E2E:pi-issue-writers:keep-in-chat]";
  const blockedId = "blocked-aabbccdd";
  const firstPreview = "Dry run first.";
  const secondPreview = "Preview the edited batch.";
  const approval = "Yes, let's proceed.";

  const specContent = "# Pi Portable Spec\n\n> [AI]-spec\n\n## Problem Statement\n\nPi portable batch spec.\n";
  const childContent = "# Pi Portable Child\n\n> [AI]-basic-difficulty, [AI]-afk\n\n## Parent\n\n01-spec.md\n\n## What to build\n\nImplement 01-spec.md.\n\n## Blocked by\n\n- 01-spec.md\n";

  let draftCmd = "";
  let publishCmd = "";
  let referencePath = "";
  let storageCmd = "";
  let ghStatePath = "";
  let createdBatchId = "";
  let createdBatchRelPath = "";


  const fixture = await createPiFixture({
    scenarioCatalogHash: createHash("sha256").update("pi-issue-writers:v4").digest("hex"),
    transition: (request) => {
      const userText = request.input.filter((item) => item.role === "user").map((item) => text(item.content)).join("\n");
      if (userText.includes("Draft file path:")) {
        throw new Error("Pi issue-writers received unexpected legacy pre-inference draft path injection");
      }
      const outputs = request.input.filter((item) => item.type === "function_call_output");
      const callStep = (id: string, checkpoint: string, tool: string, input: Record<string, unknown>) => ({
        scenario: "pi-issue-writers",
        checkpoint,
        output: {
          type: "function_call" as const,
          id: `fc_${id}`,
          call_id: id,
          name: tool,
          arguments: JSON.stringify(input),
          status: "completed" as const,
        },
      });
      const done = (id: string, message: string) => ({
        scenario: "pi-issue-writers",
        checkpoint: "complete",
        output: {
          type: "message" as const,
          id: `msg_${id}`,
          role: "assistant" as const,
          status: "completed" as const,
          content: [{ type: "output_text" as const, text: message, annotations: [] as const }] as const,
        },
      });

      if (userText.includes(refusalMarker)) {
        const denied = outputs.find(item => item.call_id === "call_pi_iw_refuse");
        if (!denied) return callStep("call_pi_iw_refuse", "check-unprotected-drafts", shell, {
          command: `cd refusal-checkout; ${storageCmd} ${blockedId} 01-private.md`,
        });
        assert.equal(parseJsonBlock(text(denied)).ok, false);
        return done("private_chat_only", "Draft for review here in chat: keep the existing custom ignore rules. No Markdown file was saved.");
      }
      if (userText.includes(specMarker)) {
        assert.equal(outputs.length, 0);
        return done("chat_spec", "Problem: the developer needs portable drafts. Solution: keep editable Markdown in the target checkout.");
      }
      if (userText.includes(draftMarker)) {
        const startOut = outputs.find((item) => item.call_id === "call_pi_iw_start");
        if (!startOut) {
          return callStep("call_pi_iw_start", "start", shell, { command: `${draftCmd} start --name pi-plan --json` });
        }
        const started = parseJsonBlock(text(startOut));
        assert.equal(started.ok, true);
        createdBatchId = String(started.id);
        createdBatchRelPath = String(started.path);
        assert.ok(containsPath(fixture.workspace.projectRoot, join(fixture.workspace.projectRoot, createdBatchRelPath)));

        const guarded = outputs.find(item => item.call_id === "call_pi_iw_storage");
        if (!guarded) return callStep("call_pi_iw_storage", "check-storage", shell, {
          command: `${storageCmd} "${createdBatchId}" 01-spec.md 02-child.md`,
        });
        assert.equal(parseJsonBlock(text(guarded)).ok, true);
        if (!outputs.some((item) => item.call_id === "call_pi_iw_spec")) {
          return callStep("call_pi_iw_spec", "write-spec", "write", { path: `${createdBatchRelPath}/01-spec.md`, content: specContent });
        }
        if (!outputs.some((item) => item.call_id === "call_pi_iw_child")) {
          return callStep("call_pi_iw_child", "write-child", "write", { path: `${createdBatchRelPath}/02-child.md`, content: childContent });
        }
        return done("pi_iw_draft_done", "Drafted portable batch.");
      }

      if (userText.includes(publishMarker) || userText.includes(reviewMarker)) {
        const lastTurn = text(request.input.filter(item => item.role === "user").at(-1)?.content).trim();
        const result = (id: string) => outputs.find(item => item.call_id === id);
        if (!result("call_pi_iw_read_ref")) {
          return callStep("call_pi_iw_read_ref", "read-publishing-reference", "read", { path: referencePath });
        }
        const listOut = result("call_pi_iw_list");
        if (!listOut) {
          return callStep("call_pi_iw_list", "list", shell, { command: `${publishCmd} list --json` });
        }
        const listed = parseJsonBlock(text(listOut)) as { batches: { id: string }[] };
        assert.ok(listed.batches.some((entry) => entry.id === createdBatchId));
        let digestFlag = "";
        if (userText.includes(reviewMarker)) {
          if (lastTurn.includes(reviewMarker)) return done("options", "Publish or preview this batch?");
          if (lastTurn.endsWith("Yes.")) return done("clarify", "Which would you like: publication on GitHub or an offline preview?");
          // Choose a reviewed digest from this conversation's tool history, never from fixture memory.
          const revised = userText.includes(secondPreview);
          const dryId = revised ? "call_pi_iw_revised" : "call_pi_iw_dry";
          const dryOut = result(dryId);
          if (lastTurn.endsWith(firstPreview) || lastTurn.endsWith(secondPreview)) {
            if (!dryOut) return callStep(dryId, "dry-run", shell, { command: `${publishCmd} publish --batch "${createdBatchId}" --dry --json` });
            const dry = parseJsonBlock(text(dryOut));
            assert.equal(dry.ok, true);
            assert.equal(dry.dry, true);
            assert.match(String(dry.batch_digest), /^[a-f0-9]{64}$/);
            if (revised) assert.notEqual(dry.batch_digest, parseJsonBlock(text(result("call_pi_iw_dry"))).batch_digest);
            return done(revised ? "ask_revised" : "ask_reviewed", `Publish batch ${createdBatchId} to fixture/issues as previewed?`);
          }
          if (!dryOut || !lastTurn.endsWith(approval)) throw new Error("Unexpected continuation history");
          const reviewed = parseJsonBlock(text(dryOut));
          digestFlag = ` --digest "${reviewed.batch_digest}"`;
          if (!revised) {
            const stale = result("call_pi_iw_stale");
            if (!stale) return callStep("call_pi_iw_stale", "reject-stale-preview", shell, {
              command: `${publishCmd} publish --batch "${createdBatchId}"${digestFlag} --json`,
            });
            const rejected = parseJsonBlock(text(stale));
            assert.equal(rejected.ok, false);
            assert.match(String(rejected.error), /changed since preview/);
            return done("stale", "Nothing published. The draft changed; preview the edits before approving again.");
          }
        }
        const pubOut = result("call_pi_iw_pub");
        if (!pubOut) {
          assert.equal((JSON.parse(readFileSync(ghStatePath, "utf8")) as { calls: unknown[] }).calls.length, 0);
          return callStep("call_pi_iw_pub", "publish", shell, { command: `${publishCmd} publish --batch "${createdBatchId}"${digestFlag} --json` });
        }
        const pub = parseJsonBlock(text(pubOut)) as { ok: boolean; published: { number: number }[] };
        assert.equal(pub.ok, true);
        assert.deepEqual(pub.published.map((item) => item.number), [101, 102]);
        return done("pi_iw_pub_done", "Published portable batch.");
      }
      throw new Error("Unknown Pi issue writer fixture route");
    },
  });

  try {
    const project = fixture.workspace.projectRoot;
    const settingsPath = join(project, ".pi", "settings.json");
    const settings = JSON.parse(await readFile(settingsPath, "utf8")) as Record<string, unknown>;
    settings.defaultTools = ["read", "write", "edit", shell];
    settings.enableSkillCommands = false;
    await writeFile(settingsPath, JSON.stringify(settings));
    const settingsBeforeInstall = await readFile(settingsPath, "utf8");

    const gh = await setup(fixture, ["issue-writers", "issue-readers"], scope);
    ghStatePath = gh.statePath;
    assert.equal(await readFile(settingsPath, "utf8"), settingsBeforeInstall);

    const platform = scope === "project" ? join(project, ".pi") : fixture.workspace.agentDir;
    const toSpecSkill = join(platform, "skills", "to-spec", "SKILL.md");
    const draftSkill = join(platform, "skills", "draft-issues", "SKILL.md");
    const publishSkill = join(platform, "skills", "publish-issues", "SKILL.md");
    await assert.rejects(access(publishSkill));
    for (const skillFile of [toSpecSkill, draftSkill]) {
      await access(join(skillFile, "..", "references", "publishing.md"));
      await access(skillFile);
      const scriptsDir = join(skillFile, "..", "scripts");
      assert.deepEqual((await readdir(scriptsDir)).sort(), ["check_draft_storage.py", "issue_drafts.py", "issues_core.py"]);
    }
    await assert.rejects(access(join(platform, "skills", "draft-issue")));
    await assert.rejects(access(join(platform, "skills", "to-spec-draft-issue")));
    await assert.rejects(access(join(platform, "npm", "node_modules", "harness-pi-issue-writers")));
    await assert.rejects(access(join(platform, "npm", "node_modules", "harness-pi-pi-issue-workflows")));
    await assert.rejects(access(join(platform, "hooks")));

    draftCmd = bundledCommand(draftSkill, "issue_drafts.py", python, shell).shell;
    publishCmd = draftCmd;
    storageCmd = bundledCommand(draftSkill, "check_draft_storage.py", python, shell).shell;
    referencePath = join(draftSkill, "..", "references", "publishing.md");

    const rpc = fixture.rpc();
    const discovered = await rpc.request("get_commands");
    const commands = (discovered.data as { commands: { name: string; source: string; sourceInfo?: { path?: string } }[] }).commands;
    for (const [name, expectedPath] of [
      ["skill:to-spec", toSpecSkill],
      ["skill:draft-issues", draftSkill],
    ] as const) {
      const cmd = commands.find((entry) => entry.name === name && entry.source === "skill");
      assert.ok(cmd?.sourceInfo?.path && resolve(cmd.sourceInfo.path) === resolve(expectedPath));
    }
    assert.equal(commands.some((entry) => ["publish-issues", "skill:publish-issues"].includes(entry.name)), false);

    // 1. Default conversational /skill:to-spec creates zero drafts.
    const checkoutStatus = () => execFileAsync("git", ["status", "--porcelain", "--untracked-files=all"], { cwd: project, env: fixture.workspace.env, windowsHide: true });
    const beforeSpec = (await checkoutStatus()).stdout;
    const specRun = await fixture.runJson({ prompt: `/skill:to-spec fixture ${specMarker}` });
    assert.equal(specRun.status, "success");
    assert.equal(specRun.toolExecutions.length, 0);
    assert.equal((await checkoutStatus()).stdout, beforeSpec);
    assert.equal(existsSync(join(project, ".harness", "issue-drafts")), false);

    // 2. /skill:draft-issues starts a portable batch and writes spec + child.
    const gitignoreBefore = await readFile(join(project, ".gitignore"), "utf8");
    const draftRun = await rpc.prompt(`/skill:draft-issues fixture plan ${draftMarker}`);
    assert.equal(draftRun.status, "success");
    assert.equal(draftRun.toolExecutions.some((tool) => tool.isError), false);
    assert.equal(await readFile(join(project, ".gitignore"), "utf8"), gitignoreBefore);
    assert.ok((await readFile(join(project, ".git", "info", "exclude"), "utf8")).includes(".harness/issue-drafts/"));

    // Seed a concurrent batch beside it to verify isolation.
    const foreignDir = join(project, ".harness", "issue-drafts", "foreign-aabbccdd");
    await mkdir(foreignDir, { recursive: true });
    await writeFile(join(foreignDir, ".batch.json"), JSON.stringify({ version: 1, id: "foreign-aabbccdd", name: "foreign", repository: "fixture/issues", items: {} }));
    await writeFile(join(foreignDir, "01-foreign.md"), "# Foreign\n\n> [AI]-afk\n\nKeep untouched.\n");

    // A fresh Pi session continues without new drafts; all GitHub effects go to the fixture.
    const calls = () => (JSON.parse(readFileSync(gh.statePath, "utf8")) as { calls: unknown[] }).calls.length;
    const batchDir = join(project, createdBatchRelPath);
    const draftFile = join(batchDir, "01-spec.md");
    const branches = await readdir(join(project, ".harness", "issue-drafts"));
    assert.equal(calls(), 0);
    if (previewElsewhere) {
      await previewElsewhere(fixture.root, fixture.workspace, createdBatchId);
      assert.equal(calls(), 0);
      assert.deepEqual(await readdir(join(project, ".harness", "issue-drafts")), branches);
    }
    if (scope === "project") {
      const review = fixture.rpc();
      const offer = await review.prompt(`/skill:draft-issues Continue batch ${createdBatchId} for fixture/issues. ${reviewMarker}`);
      assert.equal(offer.status, "success");
      assert.deepEqual(offer.toolExecutions.map(tool => tool.name), ["read", shell]);
      const ambiguous = await review.prompt("Yes.");
      assert.equal(ambiguous.status, "success");
      assert.equal(ambiguous.toolExecutions.length, 0);
      assert.equal(calls(), 0);
      const original = await readFile(draftFile, "utf8");
      const preview = await review.prompt(firstPreview);
      assert.equal(preview.status, "success");
      assert.equal(preview.toolExecutions.length, 1);
      assert.equal(calls(), 0);
      assert.equal(await readFile(draftFile, "utf8"), original);
      // A real developer edit between turns invalidates the first approval.
      await writeFile(draftFile, original + "\nEdited after preview.\n");
      const stale = await review.prompt(approval);
      assert.equal(stale.status, "success");
      assert.equal(stale.toolExecutions.length, 1);
      assert.equal(calls(), 0);
      assert.deepEqual(await readdir(join(project, ".harness", "issue-drafts")), branches);
      assert.equal((await review.prompt(secondPreview)).status, "success");
      assert.equal(calls(), 0);
      const live = await review.prompt(approval);
      assert.equal(live.status, "success");
      assert.equal(live.toolExecutions.length, 1);
    } else {
      const live = await fixture.runJson({ prompt: `/skill:draft-issues Publish batch ${createdBatchId} to fixture/issues. ${publishMarker}` });
      assert.equal(live.status, "success");
      assert.deepEqual(live.toolExecutions.map(tool => tool.name), ["read", shell, shell]);
      assert.equal(live.toolExecutions.some(tool => tool.isError), false);
    }

    const published = await readPublishedIssues(gh.statePath);
    assert.equal(published.length, 2);
    assert.equal(published[0]!.number, 101);
    assert.deepEqual(published[0]!.labels, ["[AI]-spec"]);
    assert.equal(published[0]!.body.includes("Edited after preview."), scope === "project");
    assert.equal(published[1]!.number, 102);
    assert.deepEqual(published[1]!.labels, ["[AI]-basic-difficulty", "[AI]-afk"]);
    assert.equal(published[1]!.parent, 101);
    assert.deepEqual(published[1]!.blockedBy, [101]);
    assert.ok(published[1]!.body.includes("Implement #101."));
    assert.equal(published[1]!.body.includes("## Parent"), false);
    assert.equal(existsSync(join(project, createdBatchRelPath)), false);
    assert.equal(existsSync(join(foreignDir, "01-foreign.md")), true);

    if (scope === "project") {
      // An independently initialized checkout with existing local rules that do not ignore the planned Markdown.
      const nested = join(project, "refusal-checkout");
      const drafts = join(nested, ".harness", "issue-drafts");
      const dir = join(drafts, blockedId);
      await mkdir(dir, { recursive: true });
      await execFileAsync("git", ["init", "-b", "main"], { cwd: nested, env: fixture.workspace.env, windowsHide: true });
      await writeFile(join(dir, ".batch.json"), JSON.stringify({ version: 1, id: blockedId, name: "blocked", repository: "fixture/issues", items: {} }));
      await writeFile(join(drafts, ".gitignore"), "personal-rule.log\n");
      const callsBefore = calls();
      const refused = await fixture.runJson({ prompt: `/skill:draft-issues Save an issue in batch ${blockedId} in refusal-checkout. ${refusalMarker}` });
      assert.equal(refused.status, "success");
      assert.deepEqual(refused.toolExecutions.map(tool => tool.name), [shell]);
      assert.deepEqual(await readdir(dir), [".batch.json"]); // no private Markdown written
      assert.equal(await readFile(join(drafts, ".gitignore"), "utf8"), "personal-rule.log\n");
      assert.equal(calls(), callsBefore);
    }

    // 4. Uninstall issue-writers cleanly while preserving standalone issue-readers.
    await runFixtureInstaller(fixture.workspace, "uninstall", ["issue-writers"], { scope });
    await assert.rejects(access(toSpecSkill));
    await assert.rejects(access(draftSkill));
    await assert.rejects(access(publishSkill));
    await access(join(platform, "skills", "address-this", "SKILL.md"));
    await access(join(platform, "skills", "review-this", "SKILL.md"));
    await runFixtureInstaller(fixture.workspace, "uninstall", ["issue-readers"], { scope });
    await assert.rejects(access(join(platform, "skills", "address-this", "SKILL.md")));
    await assert.rejects(access(join(platform, "skills", "review-this", "SKILL.md")));
    assert.equal(await readFile(settingsPath, "utf8"), settingsBeforeInstall);
    assert.equal(fixture.assertions().unexpectedRequests, 0);
    assert.equal(fixture.assertions().inferenceRequests, scope === "project" ? 20 : 10);
    return { version: fixture.version, scope, inferenceRequests: fixture.assertions().inferenceRequests };
  } finally { await fixture.close(); }
}
