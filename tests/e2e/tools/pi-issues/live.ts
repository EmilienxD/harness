import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { readFile, writeFile, access } from "node:fs/promises";
import { join } from "node:path";
import { promisify } from "node:util";
import { createPiFixture } from "../../core/pi-fixture.js";
import { runFixtureInstaller } from "../../core/installer.js";
import { bundledCommand } from "../../core/on-demand.js";
import { createPiToolScenario } from "../../core/pi-scenario.js";
import { OpenAiProtocolError } from "../../core/openai-server.js";
import { containsPath } from "../../core/path.js";
import { initializeRepository, pythonCommand } from "../issues/support.js";

const exec = promisify(execFile);
const REPOSITORY = "EmilienxD/harness-e2e";
const gh = async (...args: string[]) => {
  try { return (await exec("gh", args, { windowsHide: true, timeout: 60_000, maxBuffer: 4 * 1024 * 1024 })).stdout.trim(); }
  catch { throw new Error("Live Pi GitHub fixture command failed"); }
};
const labels = async (): Promise<string[]> => (JSON.parse(await gh("label", "list", "--repo", REPOSITORY, "--limit", "200", "--json", "name")) as { name: string }[]).map((item) => item.name).sort();

function text(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(text).join("\n");
  if (value && typeof value === "object" && "text" in value) return text(value.text);
  return "";
}

function parseJsonBlock(rendered: string): Record<string, unknown> {
  for (let i = 0; i < rendered.length; i += 1) {
    if (rendered[i] !== "{") continue;
    for (let end = rendered.length; end > i; end -= 1) {
      if (rendered[end - 1] !== "}") continue;
      try {
        const parsed = JSON.parse(rendered.slice(i, end)) as unknown;
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed) && "ok" in parsed) {
          return parsed as Record<string, unknown>;
        }
      } catch { }
    }
  }
  throw new OpenAiProtocolError("$.input", "live Pi command did not emit JSON", "pi-live-issues");
}

/** Real Pi + fake inference + real gh. Mutations stay in the exact private disposable repository. */
export async function runLivePiIssues(scope: "project" | "user") {
  assert.equal(await gh("api", "user", "--jq", ".login"), "EmilienxD");
  assert.deepEqual(JSON.parse(await gh("repo", "view", REPOSITORY, "--json", "nameWithOwner,isPrivate")), { nameWithOwner: REPOSITORY, isPrivate: true });
  const originalLabels = await labels();
  for (const name of ["[AI]-routine-difficulty", "[AI]-basic-difficulty", "[AI]-advanced-difficulty", "[AI]-expert-difficulty", "[AI]-afk", "[AI]-hitl"]) {
    assert.ok(originalLabels.includes(name), "Live Pi fixture requires canonical workflow labels; leave unprepared repositories untouched");
  }
  const shell = process.platform === "win32" ? "powershell" : "bash";
  const python = await pythonCommand();
  const prefix = `pi-issues-e2e-${randomUUID()}`;
  const titleParent = `${prefix} parent`;
  const titleChild = `${prefix} child`;
  const draftMarker = `[E2E:${prefix}:draft]`;
  const publishMarker = `[E2E:${prefix}:publish]`;
  const addressMarker = `[E2E:${prefix}:address]`;
  const reviewMarker = `[E2E:${prefix}:review]`;
  let parentNumber = 0;
  let childNumber = 0;
  let batchId = "";
  let batchRelPath = "";
  let draftCmd = "";
  let storageCmd = "";
  let addressCmd = "";
  let reviewCmd = "";

  const verifyLiveGraph = (output: unknown) => {
    const rendered = text(output);
    const parsed = JSON.parse(rendered.slice(rendered.indexOf("{"))) as {
      issues: { number: number; parent: { number: number } | null; sub_issues: { number: number }[]; blocked_by: { number: number }[]; comments: { body: string }[] }[];
    };
    const child = parsed.issues.find((item) => item.number === childNumber);
    const parent = parsed.issues.find((item) => item.number === parentNumber);
    if (!child || !parent || child.parent?.number !== parentNumber || !parent.sub_issues.some((item) => item.number === childNumber) || !child.comments.some((item) => item.body === `${prefix} maintainer acceptance comment`)) {
      throw new OpenAiProtocolError("$.input", "live GitHub relationships or comments missing", "pi-live-issues");
    }
  };

  const fixture = await createPiFixture({ scenarioCatalogHash: prefix, transition: (request) => {
    const userText = request.input.filter((item) => item.role === "user").map((item) => text(item.content)).join("\n");
    const outputs = request.input.filter((item) => item.type === "function_call_output" || item.type === "custom_tool_call_output");
    if (userText.includes(draftMarker)) {
      const startOut = outputs.find((item) => item.call_id === "call_live_start");
      if (!startOut) {
        return { scenario: "pi-live-draft", checkpoint: "start", output: { type: "function_call", id: "fc_live_start", call_id: "call_live_start", name: shell, arguments: JSON.stringify({ command: `${draftCmd} start --name live-batch --json` }), status: "completed" } };
      }
      const started = parseJsonBlock(text(startOut));
      batchId = String(started.id);
      batchRelPath = String(started.path);
      if (!containsPath(fixture.workspace.projectRoot, join(fixture.workspace.projectRoot, batchRelPath))) {
        throw new OpenAiProtocolError("$.input", "escaping batch destination", "pi-live-issues");
      }
      const guard = outputs.find(item => item.call_id === "call_live_storage");
      if (!guard) return { scenario: "pi-live-draft", checkpoint: "check-storage", output: { type: "function_call", id: "fc_live_storage", call_id: "call_live_storage", name: shell,
        arguments: JSON.stringify({ command: `${storageCmd} "${batchId}" 01-parent.md 02-child.md` }), status: "completed" } };
      assert.equal(parseJsonBlock(text(guard.output)).ok, true);
      if (!outputs.some((item) => item.call_id === "call_live_parent")) {
        return { scenario: "pi-live-draft", checkpoint: "draft-parent", output: { type: "function_call", id: "fc_live_parent", call_id: "call_live_parent", name: "write", arguments: JSON.stringify({ path: `${batchRelPath}/01-parent.md`, content: `# ${titleParent}\n\n> [AI]-routine-difficulty, [AI]-afk\n\nParent acceptance requirements.\n` }), status: "completed" } };
      }
      if (!outputs.some((item) => item.call_id === "call_live_child")) {
        return { scenario: "pi-live-draft", checkpoint: "draft-child", output: { type: "function_call", id: "fc_live_child", call_id: "call_live_child", name: "write", arguments: JSON.stringify({ path: `${batchRelPath}/02-child.md`, content: `# ${titleChild}\n\n> [AI]-basic-difficulty, [AI]-hitl\n\n## Parent\n\n01-parent.md\n\n## Requirements\n\nImplement the parent requirements from 01-parent.md.\n` }), status: "completed" } };
      }
      return { scenario: "pi-live-draft", checkpoint: "complete", output: { type: "message", id: "msg_live_draft_done", role: "assistant", status: "completed", content: [{ type: "output_text", text: "Drafted live batch.", annotations: [] }] } };
    }
    if (userText.includes(publishMarker)) {
      const dryId = "call_live_preview";
      const dry = outputs.find(item => item.call_id === dryId);
      const pubId = "call_live_publish";
      const live = outputs.find(item => item.call_id === pubId);
      if (live) {
        assert.equal(parseJsonBlock(text(live.output)).ok, true);
        return { scenario: "pi-live-publish", checkpoint: "complete", output: { type: "message", id: "msg_live_published", role: "assistant", status: "completed", content: [{ type: "output_text", text: "Batch published.", annotations: [] }] } };
      }
      const digest = dry && parseJsonBlock(text(dry.output)).batch_digest;
      if (dry) assert.match(String(digest), /^[a-f0-9]{64}$/);
      const id = dry ? pubId : dryId;
      const command = `${draftCmd} publish --batch "${batchId}" ${dry ? `--digest "${digest}"` : "--dry"} --json`;
      return { scenario: "pi-live-publish", checkpoint: dry ? "publish" : "dry-run", output: { type: "function_call", id: `fc_${id}`, call_id: id, name: shell, arguments: JSON.stringify({ command }), status: "completed" } };
    }
    const kind = userText.includes(addressMarker) ? "address" : userText.includes(reviewMarker) ? "review" : undefined;
    if (!kind) throw new OpenAiProtocolError("$.input", "unknown live issue fixture route", "pi-live-issues");
    const cmd = kind === "address"
      ? `${addressCmd} address ${childNumber} --format json`
      : `${reviewCmd} review https://github.com/${REPOSITORY}/issues/${childNumber} --format json`;
    return createPiToolScenario({
      name: kind,
      marker: kind === "address" ? addressMarker : reviewMarker,
      steps: [
        { checkpoint: `prepare-${kind}`, tool: shell, input: { command: cmd }, verifyResult: verifyLiveGraph },
        { checkpoint: "write-observed-issue-data", tool: "write", input: { path: `${kind}.json`, content: JSON.stringify({ parentNumber, childNumber }) + "\n" } },
      ],
    }).transition(request);
  } });

  const ownIssues = async (): Promise<{ number: number; title: string; state: string }[]> => (JSON.parse(await gh("issue", "list", "--repo", REPOSITORY, "--state", "all", "--limit", "100", "--json", "number,title,state")) as { number: number; title: string; state: string }[]).filter((item) => item.title === titleParent || item.title === titleChild);
  try {
    fixture.workspace.env.GH_TOKEN = await gh("auth", "token", "--hostname", "github.com");
    fixture.workspace.env.GH_HOST = "github.com";
    const project = fixture.workspace.projectRoot;
    await writeFile(join(project, ".gitignore"), ".pi/\n");
    await writeFile(join(project, "baseline.txt"), "fixture\n");
    await initializeRepository(project);
    await exec("git", ["remote", "add", "origin", `https://github.com/${REPOSITORY}.git`], { cwd: project, windowsHide: true });
    const settingsPath = join(project, ".pi", "settings.json");
    const settings = JSON.parse(await readFile(settingsPath, "utf8")) as Record<string, unknown>;
    settings.defaultTools = ["read", "write", "edit", shell];
    await writeFile(settingsPath, JSON.stringify(settings));
    await runFixtureInstaller(fixture.workspace, "install", ["issue-readers", "issue-writers"], { scope });
    const platform = scope === "project" ? join(project, ".pi") : fixture.workspace.agentDir;
    addressCmd = bundledCommand(join(platform, "skills", "address-this", "SKILL.md"), "issue_context.py", python, shell).shell;
    reviewCmd = bundledCommand(join(platform, "skills", "review-this", "SKILL.md"), "issue_context.py", python, shell).shell;
    draftCmd = bundledCommand(join(platform, "skills", "draft-issues", "SKILL.md"), "issue_drafts.py", python, shell).shell;

    storageCmd = bundledCommand(join(platform, "skills", "draft-issues", "SKILL.md"), "check_draft_storage.py", python, shell).shell;

    const rpc = fixture.rpc({ timeoutMs: 180_000 });
    assert.equal((await rpc.prompt(`/skill:draft-issues fixture batch ${draftMarker}`, 60_000)).status, "success");
    assert.equal((await fixture.runJson({ prompt: `/skill:draft-issues Publish batch ${batchId} to ${REPOSITORY}. ${publishMarker}` })).status, "success");
    const created = await ownIssues();
    assert.equal(created.length, 2);
    parentNumber = created.find((item) => item.title === titleParent)!.number;
    childNumber = created.find((item) => item.title === titleChild)!.number;
    const child = JSON.parse(await gh("issue", "view", String(childNumber), "--repo", REPOSITORY, "--json", "body,labels")) as { body: string; labels: { name: string }[] };
    assert.equal(child.body.trim(), `## Requirements\n\nImplement the parent requirements from #${parentNumber}.`);
    assert.deepEqual(child.labels.map((label) => label.name).sort(), ["[AI]-basic-difficulty", "[AI]-hitl"]);
    await gh("issue", "comment", String(childNumber), "--repo", REPOSITORY, "--body", `${prefix} maintainer acceptance comment`);
    assert.equal((await fixture.runJson({ prompt: `/skill:address-this ${childNumber} ${addressMarker}` })).status, "success");
    assert.equal(await readFile(join(project, "address.json"), "utf8"), JSON.stringify({ parentNumber, childNumber }) + "\n");
    assert.equal((await fixture.rpc().prompt(`/skill:review-this https://github.com/${REPOSITORY}/issues/${childNumber} ${reviewMarker}`, 120_000)).status, "success");
    assert.equal(await readFile(join(project, "review.json"), "utf8"), JSON.stringify({ parentNumber, childNumber }) + "\n");
    assert.equal(fixture.assertions().unexpectedRequests, 0);
    await runFixtureInstaller(fixture.workspace, "uninstall", ["issue-writers", "issue-readers"], { scope });
    await assert.rejects(access(join(platform, "skills", "publish-issues", "SKILL.md")));
    return { version: fixture.version, scope, repository: REPOSITORY, publishedIssues: [parentNumber, childNumber], inferenceRequests: fixture.assertions().inferenceRequests };
  } finally {
    try {
      for (const issue of await ownIssues()) {
        if (issue.state === "OPEN") await gh("issue", "close", String(issue.number), "--repo", REPOSITORY);
      }
      assert.ok((await ownIssues()).every((issue) => issue.state === "CLOSED"), "Live Pi run left an owned issue open");
      if (!originalLabels.includes("[AI]-spec") && (await labels()).includes("[AI]-spec")) await gh("label", "delete", "[AI]-spec", "--repo", REPOSITORY, "--yes");
      assert.deepEqual(await labels(), originalLabels);
    } finally {
      delete fixture.workspace.env.GH_TOKEN;
      await fixture.close();
    }
  }
}
