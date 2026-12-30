import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { access, readFile, readdir, writeFile } from "node:fs/promises";
import { delimiter, join, resolve } from "node:path";
import { promisify } from "node:util";
import { runFixtureInstaller } from "../../core/installer.js";
import { bundledCommand } from "../../core/on-demand.js";
import { createPiFixture } from "../../core/pi-fixture.js";
import { createPiToolScenario } from "../../core/pi-scenario.js";
import { createFakeGh, initializeRepository, pythonCommand } from "../issues/support.js";

const exec = promisify(execFile);
const MARKER = "[E2E:pi-cleanup-git]";
const WITHHELD = "[E2E:pi-cleanup-withheld]";
const APPROVAL = "[E2E:pi-cleanup-approved]";

export async function runPiCleanupGit(scope: "project" | "user", mode: "json" | "rpc") {
  const shell = process.platform === "win32" ? "powershell" : "bash";
  const python = await pythonCommand();
  let project = "";
  let linked = "";
  let baseline = "";
  let inventoryCmd = "";
  let inventoryGithub = "";
  const audit = createPiToolScenario({ name: "pi-cleanup-git", marker: MARKER, steps: [
    { checkpoint: "run-inventory", tool: shell, input: { command: "placeholder" } },
    { checkpoint: "inspect-checkout", tool: "read", input: { path: "target.txt" } },
  ] });
  const fixture = await createPiFixture({ scenarioCatalogHash: audit.scenarioCatalogHash, transition: (request) => {
    const input = request.input.filter((item) => item.role === "user").map((item) => text(item.content));
    // Verify no stale pre-inference hook or Pi extension injected an inventory into user prompts.
    if (input.some((value) => /^# Git cleanup inventory$/m.test(value) || /^inventory_cwd: /m.test(value))) {
      throw new Error("Pi cleanup received unexpected pre-inference injected inventory");
    }
    if (input.some((value) => value.includes("[E2E:cleanup-unrelated]"))) {
      return createPiToolScenario({ name: "cleanup-input", marker: "[E2E:cleanup-unrelated]", steps: [] }).transition(request);
    }
    const withheld = input.some((value) => value.includes(WITHHELD));
    const approved = input.some((value) => value.includes(APPROVAL));
    const removal = shell === "powershell" ? `git worktree remove '${linked.replaceAll("'", "''")}'` : `git worktree remove '${linked.replaceAll("'", `'"'"'`)}'`;
    const scenario = createPiToolScenario({ name: "pi-cleanup-git", marker: MARKER, steps: [
      { checkpoint: "run-inventory", tool: shell, input: { command: inventoryCmd }, verifyResult: (output) => {
        const rendered = text(output);
        if (!/^# Git cleanup inventory$/m.test(rendered)) throw new Error("Bundled inventory script did not return TOON inventory");
        if (!new RegExp(`^target_oid: ${baseline}\\r?$`, "m").test(rendered)) throw new Error("Bundled inventory script selected an unexpected target snapshot");
        const github = /^github_status: (.+?)\r?$/m.exec(rendered)?.[1];
        inventoryGithub = github ?? "missing";
        if (github !== "collected") throw new Error(`Cleanup GitHub data unavailable: ${github}`);
        for (const branch of ["merged-delete", "changed-later", "cleanup-linked", "release/keep", "keep-policy", "divergent-keep"]) {
          if (!rendered.includes(branch)) throw new Error(`Inventory omitted branch ${branch}`);
        }
      } },
      { checkpoint: "inspect-checkout", tool: "read", input: { path: "target.txt" } },
      { checkpoint: "recheck-live-state", tool: shell, input: { command: "git rev-list --count main..changed-later" }, verifyResult: (output) => {
        if (!/^1\r?$/m.test(text(output))) throw new Error("Cleanup did not observe changed live branch state");
      } },
      { checkpoint: "delete-approved-branch", tool: shell, input: { command: "git branch -d merged-delete" } },
      { checkpoint: "remove-approved-worktree", tool: shell, input: { command: removal } },
      { checkpoint: "delete-approved-worktree-branch", tool: shell, input: { command: "git branch -d cleanup-linked" } },
    ] });
    const response = scenario.transition(request);
    if (!approved && response.checkpoint === "recheck-live-state") {
      if (withheld) {
        return {
          scenario: "pi-cleanup-git",
          checkpoint: "approval-withheld",
          output: { type: "message", id: "msg_cleanup_withheld", role: "assistant", status: "completed", content: [{ type: "output_text", text: "Understood. No branches or worktrees were removed.", annotations: [] }] },
        };
      }
      return {
        scenario: "pi-cleanup-git",
        checkpoint: "awaiting-approval",
        output: { type: "message", id: "msg_cleanup_approval", role: "assistant", status: "completed", content: [{ type: "output_text", text: "Inventory inspected. Approve named cleanup actions before applying them.", annotations: [] }] },
      };
    }
    if (!approved && request.input.filter((item) => item.type === "function_call_output").length > 2) {
      throw new Error("Cleanup mutation history has no explicit approval");
    }
    return response;
  } });
  try {
    project = fixture.workspace.projectRoot;
    linked = join(fixture.root, "linked cleanup");
    const gh = await createFakeGh(fixture.root);
    await writeFile(join(gh.bin, "fake-gh.cjs"), `const fs = require('node:fs');
const path = ${JSON.stringify(gh.statePath)}; const args = process.argv.slice(2); const state = JSON.parse(fs.readFileSync(path, 'utf8')); state.calls.push(args); fs.writeFileSync(path, JSON.stringify(state));
if (args[0] === 'repo' && args[1] === 'view') console.log('fixture/cleanup');
else if (args[0] === 'api' && args[1] === '--paginate' && args[2] === '--slurp' && ['repos/fixture/cleanup/pulls?', 'repos/fixture/cleanup/issues?'].some(prefix => (args[3] ?? '').startsWith(prefix))) console.log('[[]]');
else process.exitCode = 2;
`);
    Object.assign(fixture.workspace.env, { PATH: `${gh.bin}${delimiter}${fixture.workspace.env.PATH ?? process.env.PATH ?? ""}`, PYTHONPATH: gh.bin, HARNESS_E2E_NODE: process.execPath, HARNESS_E2E_FAKE_GH: join(gh.bin, "fake-gh.cjs") });
    const git = async (...args: string[]) => (await exec("git", args, { cwd: project, env: fixture.workspace.env, windowsHide: true })).stdout.trim();
    await writeFile(join(project, ".gitignore"), ".pi/\n.harness/\n");
    await writeFile(join(project, "target.txt"), "baseline\n");
    await initializeRepository(project);
    await git("config", "core.autocrlf", "false");
    baseline = await git("rev-parse", "main");
    for (const name of ["merged-delete", "changed-later", "cleanup-linked", "release/keep", "keep-policy"]) await git("branch", name);
    await git("config", "branch.keep-policy.deleteMerged", "false");
    await git("switch", "-c", "divergent-keep");
    await writeFile(join(project, "divergent.txt"), "divergent\n");
    await git("add", "divergent.txt");
    await git("commit", "-m", "Divergent work");
    const divergentHead = await git("rev-parse", "HEAD");
    await git("switch", "main");
    await git("worktree", "add", linked, "cleanup-linked");

    const settingsPath = join(project, ".pi", "settings.json");
    const settings = JSON.parse(await readFile(settingsPath, "utf8")) as Record<string, unknown>;
    settings.defaultTools = ["read", "write", "edit", shell];
    // Native manual /skill:cleanup-git commands remain callable when interactive skill suggestions are disabled.
    settings.enableSkillCommands = false;
    await writeFile(settingsPath, JSON.stringify(settings));
    const settingsBeforeInstall = await readFile(settingsPath, "utf8");

    await runFixtureInstaller(fixture.workspace, "install", ["cleanup-git"], { scope });
    assert.equal(await readFile(settingsPath, "utf8"), settingsBeforeInstall);

    const platform = scope === "project" ? join(project, ".pi") : fixture.workspace.agentDir;
    const skillDir = join(platform, "skills", "cleanup-git");
    const skill = join(skillDir, "SKILL.md");
    const script = join(skillDir, "scripts", "inventory.py");
    await access(skill);
    await access(script);
    assert.deepEqual((await readdir(skillDir)).sort(), ["SKILL.md", "scripts"]);
    await assert.rejects(access(join(platform, "npm", "node_modules", "harness-pi-cleanup-git")));
    await assert.rejects(access(join(platform, "npm", "node_modules", "harness-pi-pi-transport")));
    await assert.rejects(access(join(platform, "hooks")));
    inventoryCmd = bundledCommand(skill, "inventory.py", python, shell).shell;

    const rpc = fixture.rpc();
    const discovered = await rpc.request("get_commands");
    const commands = (discovered.data as { commands: { name: string; source: string; sourceInfo?: { path?: string } }[] }).commands;
    const skillCommand = commands.find((command) => command.name === "skill:cleanup-git" && command.source === "skill");
    assert.ok(skillCommand?.sourceInfo?.path && resolve(skillCommand.sourceInfo.path) === resolve(skill));
    assert.equal(commands.some((command) => command.name === "cleanup-git"), false);

    const before = await git("show-ref", "--heads");
    const worktreesBefore = await git("worktree", "list", "--porcelain");
    const prompt = `/skill:cleanup-git ${MARKER}`;
    const result = mode === "json" ? await fixture.runJson({ prompt, sessionId: "cleanup-audit" }) : await rpc.prompt(prompt);
    assert.equal(result.status, "success", `GitHub inventory status: ${inventoryGithub}`);
    assert.equal(result.toolExecutions.some((tool) => tool.isError), false);
    assert.equal(await git("show-ref", "--heads"), before);
    assert.equal(await git("worktree", "list", "--porcelain"), worktreesBefore);
    assert.equal(await readFile(join(project, "target.txt"), "utf8"), "baseline\n");
    assert.equal(fixture.assertions().inferenceRequests, 3);

    let sessionFile: string | undefined;
    if (mode === "json") {
      const session = (await readdir(fixture.workspace.sessionsDir)).find((name) => name.includes("cleanup-audit"));
      assert.ok(session);
      sessionFile = join(fixture.workspace.sessionsDir, session);
    }

    // Withholding approval must preserve every branch and worktree without running any mutation tool.
    const withholdPrompt = `Hold off for now; do not remove anything yet. ${WITHHELD}`;
    const withheld = mode === "json"
      ? await fixture.runJson({ prompt: withholdPrompt, sessionFile: sessionFile! })
      : await rpc.prompt(withholdPrompt);
    assert.equal(withheld.status, "success");
    assert.equal(withheld.toolExecutions.length, 0);
    assert.equal(await git("show-ref", "--heads"), before);
    assert.equal(await git("worktree", "list", "--porcelain"), worktreesBefore);
    assert.equal(fixture.assertions().inferenceRequests, 4);

    // Local work arriving after the report must survive the separately approved cleanup.
    await writeFile(join(project, "target.txt"), "later work\n");
    await git("add", "target.txt");
    await git("commit", "-m", "Later work");
    const changed = await git("rev-parse", "HEAD");
    await git("update-ref", "refs/heads/changed-later", changed);
    await git("reset", "--hard", baseline);

    const approval = `Approved: delete merged-delete; remove the linked cleanup worktree and cleanup-linked branch only. Preserve changed-later if live checks show remaining commits. ${APPROVAL}`;
    const cleanup = mode === "json"
      ? await fixture.runJson({ prompt: approval, sessionFile: sessionFile! })
      : await rpc.prompt(approval);
    assert.equal(cleanup.status, "success");
    assert.equal([...result.toolExecutions, ...cleanup.toolExecutions].some((tool) => tool.isError), false);
    await assert.rejects(git("rev-parse", "--verify", "refs/heads/merged-delete"));
    await assert.rejects(git("rev-parse", "--verify", "refs/heads/cleanup-linked"));
    await assert.rejects(access(linked));
    assert.equal(await git("rev-parse", "changed-later"), changed);
    assert.equal(await git("rev-parse", "divergent-keep"), divergentHead);
    for (const name of ["main", "release/keep", "keep-policy"]) assert.equal(await git("rev-parse", name), baseline);
    assert.equal(await readFile(join(project, "target.txt"), "utf8"), "baseline\n");
    assert.equal(fixture.assertions().inferenceRequests, 9);

    const calls = (JSON.parse(await readFile(gh.statePath, "utf8")) as { calls: string[][] }).calls;
    assert.equal(calls.length, 9); // repository + seven branch PR inventories + open issues
    assert.equal(calls.every((args) => args[0] === "repo" && args[1] === "view" || args[0] === "api" && args.includes("--paginate") && !args.includes("--method")), true);

    // Unrelated prompt triggers no inventory script and no GitHub reads.
    assert.equal((await fixture.runJson({ prompt: "[E2E:cleanup-unrelated]" })).status, "success");
    assert.equal((JSON.parse(await readFile(gh.statePath, "utf8")) as { calls: unknown[] }).calls.length, calls.length);
    assert.equal(fixture.assertions().inferenceRequests, 10);

    await runFixtureInstaller(fixture.workspace, "uninstall", ["cleanup-git"], { scope });
    await assert.rejects(access(skill));
    await assert.rejects(access(script));
    assert.equal(await readFile(settingsPath, "utf8"), settingsBeforeInstall);
    assert.equal(fixture.assertions().unexpectedRequests, 0);
    return {
      scope,
      mode,
      version: fixture.version,
      inferenceRequests: fixture.assertions().inferenceRequests,
      readOnlyAudit: true,
      approvalWithheldPreserved: true,
      changedBranchPreserved: true,
      removed: true,
    };
  } finally { await fixture.close(); }
}

function text(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(text).join("\n");
  if (value && typeof value === "object") return Object.values(value).map(text).join("\n");
  return "";
}
