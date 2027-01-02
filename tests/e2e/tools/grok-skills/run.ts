import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { access, mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { promisify } from "node:util";
import { isolatedGrokEnvironment, prepareGrokHome, runGrokInspect, runGrokPrompt, validateGrokCli } from "../../core/grok.js";
import { findHarnessRoot, runFixtureInstaller } from "../../core/installer.js";
import { startFakeOpenAiServer, type OpenAiResponsesRequest, type OpenAiScenarioResponse } from "../../core/openai-server.js";
import { canonicalMkdtemp } from "../../core/temp.js";

const execFileAsync = promisify(execFile);
const CATALOG_HASH = createHash("sha256").update("grok-skills-e2e-v1").digest("hex");

function requestText(request: OpenAiResponsesRequest): string {
  return JSON.stringify(request.input);
}

function inspectSkills(inspect: Record<string, unknown>): { readonly name: string; readonly path: string }[] {
  const raw = Array.isArray(inspect.skills) ? inspect.skills : [];
  return raw
    .filter((item): item is Record<string, unknown> => typeof item === "object" && item !== null)
    .map((item) => ({
      name: typeof item.name === "string" ? item.name : "",
      path: typeof item.path === "string"
        ? item.path
        : typeof item.source === "object" && item.source !== null && typeof (item.source as Record<string, unknown>).path === "string"
          ? (item.source as Record<string, unknown>).path as string
          : JSON.stringify(item),
    }));
}

export async function runGrokSkillsJourney(scope: "project" | "user", platform: "grok" | "cursor") {
  await validateGrokCli();
  const checkout = await findHarnessRoot();
  const root = await canonicalMkdtemp(join(tmpdir(), `harness-grok-skills-${scope}-${platform}-`));
  const project = join(root, "repo");
  const observedPrompts: { readonly label: string; readonly hasManuallyAttached: boolean; readonly hasAuditPath: boolean }[] = [];
  let turnIndex = 0;

  const server = await startFakeOpenAiServer({
    diagnosticsPath: join(root, "diagnostics.json"),
    scenarioCatalogHash: CATALOG_HASH,
    grokCompat: true,
    grokModels: ["grok-e2e"],
    transition: (request): OpenAiScenarioResponse => {
      assert.equal(request.model, "grok-e2e");
      turnIndex += 1;
      const serialized = requestText(request);
      const label = serialized.includes("[GROK-SKILL:leading]")
        ? "leading-slash"
        : serialized.includes("[GROK-SKILL:mid-at]")
          ? "mid-at"
          : serialized.includes("[GROK-SKILL:mid-slash]")
            ? "mid-slash"
            : `turn-${turnIndex}`;
      observedPrompts.push({
        label,
        hasManuallyAttached: serialized.includes("<manually_attached_skills>"),
        hasAuditPath: serialized.includes("audit") && serialized.includes("SKILL.md"),
      });
      return {
        scenario: "grok-skills",
        checkpoint: label,
        output: {
          type: "message",
          id: `msg_grok_skill_${turnIndex}`,
          role: "assistant",
          status: "completed",
          content: [{ type: "output_text", text: `Observed ${label}.`, annotations: [] }],
        },
      };
    },
  });

  try {
    await mkdir(project, { recursive: true });
    await execFileAsync("git", ["init", "--quiet", project], { windowsHide: true });
    const dirs = await prepareGrokHome({
      root,
      baseUrl: server.baseUrl,
      model: "grok-e2e",
      trustedProjects: [project],
    });
    const env = isolatedGrokEnvironment({
      ...dirs,
      apiKey: server.authToken,
    });

    const cursorSkillDir = join(dirs.home, ".cursor", "skills", "custom-cursor-skill");
    await mkdir(cursorSkillDir, { recursive: true });
    await writeFile(
      join(cursorSkillDir, "SKILL.md"),
      "---\nname: custom-cursor-skill\ndescription: Seeded cursor skill for coexistence proof.\n---\n\nSeeded custom cursor skill body.\n",
      "utf8",
    );

    const workspace = { projectRoot: project, env };
    await runFixtureInstaller(workspace, "install", ["audit"], {
      platform,
      scope,
      catalogueRoot: checkout,
    });

    const expectedSkillFile = scope === "project"
      ? join(project, ".agents", "skills", "audit", "SKILL.md")
      : join(dirs.home, ".agents", "skills", "audit", "SKILL.md");
    await access(expectedSkillFile);

    const inspected = await runGrokInspect({ cwd: project, env });
    const discovered = inspectSkills(inspected);
    assert.ok(
      discovered.some((skill) => skill.name === "audit"),
      `Expected grok inspect to discover audit skill, saw: ${JSON.stringify(discovered.map((s) => s.name))}`,
    );
    assert.ok(
      discovered.some((skill) => skill.name === "custom-cursor-skill"),
      `Expected grok inspect to coexist with ~/.cursor/skills/custom-cursor-skill, saw: ${JSON.stringify(discovered.map((s) => s.name))}`,
    );

    const leaderSocket = join(root, "leader.sock");
    const leading = await runGrokPrompt({
      cwd: project,
      env,
      leaderSocket,
      prompt: "/audit [GROK-SKILL:leading]",
    });
    assert.equal(leading.code, 0, leading.stderr);
    assert.equal(leading.timedOut, false);
    assert.equal(leading.endEvent?.stopReason, "end_turn");

    const leadingObs = observedPrompts.find((entry) => entry.label === "leading-slash");
    assert.ok(leadingObs, "Missing leading /audit request");
    assert.equal(leadingObs.hasManuallyAttached, true, "Leading /audit must inject <manually_attached_skills>");

    if (scope === "project" && platform === "grok") {
      const midAt = await runGrokPrompt({
        cwd: project,
        env,
        leaderSocket,
        prompt: "Please inspect this with @audit [GROK-SKILL:mid-at]",
      });
      assert.equal(midAt.code, 0, midAt.stderr);
      const midSlash = await runGrokPrompt({
        cwd: project,
        env,
        leaderSocket,
        prompt: "Please inspect this with /audit [GROK-SKILL:mid-slash]",
      });
      assert.equal(midSlash.code, 0, midSlash.stderr);
    }

    await runFixtureInstaller(workspace, "uninstall", ["audit"], {
      platform,
      scope,
      catalogueRoot: checkout,
    });
    await assert.rejects(access(expectedSkillFile));
    await access(join(cursorSkillDir, "SKILL.md"));

    const afterUninstall = await runGrokInspect({ cwd: project, env });
    const afterSkills = inspectSkills(afterUninstall);
    assert.equal(afterSkills.some((skill) => skill.name === "audit"), false);
    assert.equal(afterSkills.some((skill) => skill.name === "custom-cursor-skill"), true);

    assert.equal(server.assertions().unexpectedRequests, 0);
    return {
      scope,
      platform,
      inferenceRequests: server.assertions().inferenceRequests,
      observedPrompts,
      expectedSkillPath: resolve(expectedSkillFile),
    };
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}
