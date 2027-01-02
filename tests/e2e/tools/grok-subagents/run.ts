import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { delimiter, dirname, join } from "node:path";
import { promisify } from "node:util";
import {
  isolatedGrokEnvironment,
  locateGrokCli,
  prepareGrokHome,
  runGrokAcpInitialize,
  runGrokInspect,
  runGrokPrompt,
  validateGrokCli,
} from "../../core/grok.js";
import { findHarnessRoot, runFixtureInstaller } from "../../core/installer.js";
import { startFakeOpenAiServer, type OpenAiResponsesRequest, type OpenAiScenarioResponse } from "../../core/openai-server.js";
import { createPiFixture } from "../../core/pi-fixture.js";
import { canonicalMkdtemp } from "../../core/temp.js";
import { piRoute, type Endpoint, type Turn } from "../staged-pairing/scenario.js";

const execFileAsync = promisify(execFile);
const CATALOG_HASH = createHash("sha256").update("grok-subagents-e2e-v1").digest("hex");
const WIN = process.platform === "win32";
const PYTHON = WIN ? "python" : "python3";
const PI_SHELL = WIN ? "powershell" : "bash";

function withGrokOnPath(env: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  const grokDir = dirname(locateGrokCli());
  const pathKey = Object.keys(env).find((key) => key.toLowerCase() === "path") ?? "PATH";
  return { ...env, [pathKey]: `${grokDir}${delimiter}${env[pathKey] ?? ""}` };
}

function quote(value: string, powershell = false): string {
  return `'${value.replaceAll("'", powershell ? "''" : "'\\''")}'`;
}

function pipe(value: string, cmd: string): string {
  return `${WIN ? quote(value, true) : `printf %s ${quote(value)}`} | ${cmd}`;
}

function extractEndpoint(value: unknown): Endpoint {
  const texts = typeof value === "string"
    ? [value]
    : Array.isArray(value)
      ? value.map((item) => JSON.stringify(item))
      : [JSON.stringify(value)];
  for (const text of texts) {
    for (const line of text.split(/\r?\n/u)) {
      const trimmed = line.trim();
      if (!trimmed.startsWith("{")) continue;
      try {
        const parsed = JSON.parse(trimmed) as Record<string, unknown>;
        if (typeof parsed.channel === "string" && !("participant" in parsed)) {
          return parsed as unknown as Endpoint;
        }
        if (typeof parsed.stdout === "string") {
          for (const inner of parsed.stdout.split(/\r?\n/u)) {
            try {
              const nested = JSON.parse(inner) as Record<string, unknown>;
              if (typeof nested.channel === "string" && !("participant" in nested)) {
                return nested as unknown as Endpoint;
              }
            } catch { }
          }
        }
      } catch { }
    }
  }
  throw new Error(`No channel JSON payload found in tool output: ${JSON.stringify(value).slice(0, 400)}`);
}

export async function runGrokAcpHandshakeJourney() {
  await validateGrokCli();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-grok-acp-"));
  const project = join(root, "repo");
  try {
    await mkdir(project, { recursive: true });
    const dirs = await prepareGrokHome({ root, baseUrl: "http://127.0.0.1:1/v1", model: "grok-e2e" });
    const env = isolatedGrokEnvironment({ ...dirs });
    const result = await runGrokAcpInitialize({
      cwd: project,
      env,
      leaderSocket: join(root, "leader.sock"),
    });
    assert.equal(result.protocolVersion, 1);
    assert.equal(result.code, 0);
    return { protocolVersion: result.protocolVersion, code: result.code };
  } finally {
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

export async function runGrokHeadlessWorkersJourney() {
  await validateGrokCli();
  const checkout = await findHarnessRoot();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-grok-worker-"));
  const project = join(root, "worktree");
  const firstAnswer = "Checked the blue fixture.";
  const secondAnswer = "Confirmed continued fixture.";

  const server = await startFakeOpenAiServer({
    diagnosticsPath: join(root, "diagnostics.json"),
    scenarioCatalogHash: CATALOG_HASH,
    grokCompat: true,
    grokModels: ["grok-e2e"],
    transition: (request: OpenAiResponsesRequest): OpenAiScenarioResponse => {
      assert.equal(request.model, "grok-e2e");
      const prior = request.input.filter((item) => item.role === "assistant" && JSON.stringify(item).includes(firstAnswer)).length;
      if (prior > 1 || !request.input.some((item) => item.role === "user")) {
        throw new Error("unexpected Grok worker history");
      }
      const answer = prior ? secondAnswer : firstAnswer;
      return {
        scenario: "grok-workers",
        checkpoint: prior ? "resume" : "start",
        output: {
          type: "message",
          id: `msg_grok_worker_${prior ? "b" : "a"}`,
          role: "assistant",
          status: "completed",
          content: [{ type: "output_text", text: answer, annotations: [] }],
        },
      };
    },
  });

  try {
    await mkdir(project, { recursive: true });
    await execFileAsync("git", ["init", "--quiet", project], { windowsHide: true });
    const dirs = await prepareGrokHome({ root, baseUrl: server.baseUrl, model: "grok-e2e", envKey: "WORKER_GROK_KEY", trustedProjects: [project] });
    const env = withGrokOnPath(isolatedGrokEnvironment({ ...dirs, apiKey: server.authToken, envKey: "WORKER_GROK_KEY" }));

    let binary = process.env.HARNESS_CHANNEL_TEST_BINARY;
    if (!binary) {
      const venv = join(root, "runtime");
      const bin = join(venv, WIN ? "Scripts" : "bin");
      await execFileAsync("uv", ["venv", venv], { windowsHide: true });
      await execFileAsync(
        "uv",
        ["pip", "install", "--python", join(bin, WIN ? "python.exe" : "python"), join(checkout, "harness/productivity/subagents/runtime")],
        { windowsHide: true },
      );
      binary = join(bin, WIN ? "harness.exe" : "harness");
    }

    const cli = async (...args: string[]): Promise<Record<string, unknown>> => {
      try {
        const out = (await execFileAsync(binary!, ["worker", ...args], { env, cwd: project, timeout: 90_000, windowsHide: true })).stdout;
        return JSON.parse(out) as Record<string, unknown>;
      } catch (error) {
        const err = error as { stdout?: string; stderr?: string; code?: number };
        throw new Error(`worker ${args[0]} failed (code=${String(err.code)}): ${(err.stdout || err.stderr || "").slice(0, 800)}`);
      }
    };

    const taskFile = join(project, "task.txt");
    await writeFile(taskFile, "Check the color fixture.\n", "utf8");

    for (const provider of ["grok", "cursor"] as const) {
      const started = await cli("start", "--provider", provider, "--root", project, "--file", taskFile);
      const channel = String(started.channel);
      const receipt = String(started.receipt);
      const firstResult = await cli("wait", channel, receipt, "--position", "1", "--timeout", "55");
      assert.equal((firstResult.result as Record<string, unknown>).answer, firstAnswer);
      assert.equal(firstResult.native_bound, true);

      const follow = await cli("follow", channel, receipt, "--file", taskFile);
      const resumed = await cli("wait", channel, receipt, "--position", String(follow.position), "--timeout", "55");
      assert.equal((resumed.result as Record<string, unknown>).answer, secondAnswer);
      assert.equal((resumed.result as Record<string, unknown>).run, 2);

      const recalled = await cli("result", channel, receipt, "--position", "1");
      assert.equal((recalled.result as Record<string, unknown>).answer, firstAnswer);
    }

    assert.equal(server.assertions().unexpectedRequests, 0);
    assert.deepEqual(
      server.assertions().observations.map((obs) => obs.checkpoint),
      ["start", "resume", "start", "resume"],
    );
    return { inferenceRequests: server.assertions().inferenceRequests };
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

export async function runGrokPiPairingJourney() {
  await validateGrokCli();
  const checkout = await findHarnessRoot();
  const source = join(checkout, "harness/productivity/subagents");
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-grok-pairing-"));
  const grokProject = join(root, "grok-parent");
  const stateDir = join(root, "shared-state");
  const piTurns = new Map<string, Turn>();
  const grokTurns = new Map<string, { readonly command?: string; readonly observe?: (endpoint: Endpoint) => void; readonly answer: string }>();

  const grokServer = await startFakeOpenAiServer({
    diagnosticsPath: join(root, "grok-diagnostics.json"),
    scenarioCatalogHash: CATALOG_HASH,
    grokCompat: true,
    grokModels: ["grok-e2e"],
    transition: (request: OpenAiResponsesRequest): OpenAiScenarioResponse => {
      const pos = request.input.reduce(
        (last, item, current) => (item.role === "user" && /\[PAIR:([a-z-]+)\]/u.test(JSON.stringify(item.content)) ? current : last),
        -1,
      );
      assert.ok(pos >= 0, "Missing pairing marker in Grok request");
      const match = [...JSON.stringify(request.input[pos]?.content).matchAll(/\[PAIR:([a-z-]+)\]/gu)].at(-1);
      const name = match?.[1];
      const turn = name ? grokTurns.get(name) : undefined;
      assert.ok(name && turn, `Unknown Grok pairing turn ${String(name)}`);
      const suffix = request.input.slice(pos + 1);
      const calls = suffix.filter((item) => item.type === "function_call");
      const outputs = suffix.filter((item) => item.type === "function_call_output");
      const callId = `call_grok_pair_${name}`;
      if (turn.command && calls.length === 0) {
        return {
          scenario: "grok-pairing",
          checkpoint: name,
          output: {
            type: "function_call",
            id: `fc_${callId}`,
            call_id: callId,
            name: "Shell",
            arguments: JSON.stringify({ command: turn.command, working_directory: grokProject }),
            status: "completed",
          },
        };
      }
      if (turn.command) {
        assert.equal(outputs.length, 1);
        turn.observe?.(extractEndpoint(outputs[0]?.output));
      }
      return {
        scenario: "grok-pairing",
        checkpoint: `${name}-done`,
        output: {
          type: "message",
          id: `msg_grok_pair_${name}`,
          role: "assistant",
          status: "completed",
          content: [{ type: "output_text", text: turn.answer, annotations: [] }],
        },
      };
    },
  });

  const pi = await createPiFixture({
    scenarioCatalogHash: CATALOG_HASH,
    transition: (request) => piRoute(piTurns, PI_SHELL, request),
  });

  try {
    await mkdir(grokProject, { recursive: true });
    await mkdir(stateDir, { recursive: true });
    await execFileAsync("git", ["init", "--quiet", grokProject], { windowsHide: true });

    const dirs = await prepareGrokHome({ root, baseUrl: grokServer.baseUrl, model: "grok-e2e", trustedProjects: [grokProject] });
    const uvPython = join(checkout, ".venv", WIN ? "Scripts/python.exe" : "bin/python");
    const uvEnv = {
      ...pi.workspace.env,
      UV_TOOL_DIR: join(root, "uv-tools"),
      UV_TOOL_BIN_DIR: join(root, "uv-bin"),
      UV_NO_CONFIG: "1",
      UV_PYTHON_DOWNLOADS: "never",
      UV_PYTHON: uvPython,
      HARNESS_STATE_DIR: stateDir,
    };

    const wheelDir = join(root, "wheels");
    const catalogue = join(root, "catalogue");
    await execFileAsync("uv", ["build", "--wheel", "--python", uvPython, "--out-dir", wheelDir, join(source, "runtime")], { env: uvEnv, cwd: grokProject, windowsHide: true });
    const wheels = (await readdir(wheelDir)).filter((name) => name.endsWith(".whl"));
    assert.equal(wheels.length, 1);
    await execFileAsync(
      uvPython,
      [join(checkout, "scripts/subagents_candidate.py"), "--wheel", join(wheelDir, wheels[0]!), "--destination", catalogue, "--tool-dir", uvEnv.UV_TOOL_DIR],
      { env: uvEnv, cwd: grokProject, windowsHide: true },
    );

    const grokEnv = withGrokOnPath(isolatedGrokEnvironment({
      ...dirs,
      stateDir,
      apiKey: grokServer.authToken,
    }));
    await runFixtureInstaller(
      { projectRoot: grokProject, env: { ...uvEnv, HOME: dirs.home, USERPROFILE: dirs.home } },
      "install",
      ["subagents"],
      { platform: "grok", scope: "project", catalogueRoot: catalogue },
    );
    await runFixtureInstaller(
      { projectRoot: pi.workspace.projectRoot, env: uvEnv },
      "install",
      ["subagents"],
      { platform: "pi", scope: "project", catalogueRoot: catalogue },
    );

    const inspected = await runGrokInspect({ cwd: grokProject, env: grokEnv });
    const skillNames = (Array.isArray(inspected.skills) ? inspected.skills : [])
      .map((item) => (typeof item === "object" && item !== null ? (item as Record<string, unknown>).name : ""))
      .filter((name): name is string => typeof name === "string");
    for (const expectedSkill of ["subagents-toolkit", "connect-agent", "reply-to-agent"]) {
      assert.ok(skillNames.includes(expectedSkill), `Grok did not discover installed skill ${expectedSkill}`);
    }

    const piSettings = join(pi.workspace.projectRoot, ".pi/settings.json");
    await writeFile(piSettings, JSON.stringify({ ...JSON.parse(await readFile(piSettings, "utf8")), defaultTools: [PI_SHELL] }));
    pi.workspace.env.HARNESS_STATE_DIR = stateDir;

    const grokScript = `${PYTHON} .agents/skills/subagents-toolkit/scripts/partner.py`;
    const piScript = (skill: string) => `${PYTHON} ${quote(`.pi/npm/node_modules/harness-pi-subagents/skills/${skill}/scripts/partner.py`, WIN)}`;

    const brief = "Compare architecture options A and B.";
    const reply = "Recommend option B for determinism.";
    await writeFile(join(grokProject, "brief.txt"), brief, "utf8");

    const leaderSocket = join(root, "leader.sock");
    let parentEndpoint!: Endpoint;
    let childEndpoint!: Endpoint;

    grokTurns.set("invite", {
      command: `${grokScript} invite --file brief.txt`,
      observe: (endpoint) => {
        assert.match(endpoint.channel, /^[0-9a-f]{32}$/u);
        assert.ok(endpoint.invitation);
        parentEndpoint = endpoint;
      },
      answer: "Invitation created.",
    });
    const inviteRun = await runGrokPrompt({
      cwd: grokProject,
      env: grokEnv,
      leaderSocket,
      prompt: "/subagents-toolkit [PAIR:invite]",
    });
    assert.equal(inviteRun.code, 0, inviteRun.stderr);
    assert.ok(inviteRun.sessionId);

    const inviteFile = join(root, "single-use.invitation");
    await writeFile(inviteFile, `${parentEndpoint.invitation!}\n`, { flag: "wx", mode: 0o600 });

    const rpc = pi.rpc();
    piTurns.set("join", {
      step: () => ({
        command: `${piScript("connect-agent")} connect --file ${quote(inviteFile, WIN)}`,
        observe: (endpoint) => {
          assert.equal(endpoint.channel, parentEndpoint.channel);
          assert.deepEqual(endpoint.messages?.map((m) => m.body.trimEnd()), [brief]);
          childEndpoint = endpoint;
        },
      }),
      answer: "Connected to Grok parent.",
    });
    const joinRes = await rpc.prompt(`/skill:connect-agent [PAIR:join]`);
    assert.equal(joinRes.status, "success");
    await rm(inviteFile, { force: true });

    piTurns.set("reply", {
      step: () => ({
        command: pipe(reply, `${piScript("reply-to-agent")} send ${childEndpoint.channel} ${quote(childEndpoint.receipt, WIN)}`),
        observe: (endpoint) => assert.equal(endpoint.position, 2),
      }),
      answer: "Sent recommendation back to Grok parent.",
    });
    const replyRes = await rpc.prompt("/skill:reply-to-agent [PAIR:reply]");
    assert.equal(replyRes.status, "success");
    await rpc.close();

    grokTurns.set("read", {
      command: `${grokScript} read ${parentEndpoint.channel} ${quote(parentEndpoint.receipt)}`,
      observe: (endpoint) => {
        assert.deepEqual(endpoint.messages?.map((m) => m.body.trimEnd()), [brief, reply]);
      },
      answer: "Read Pi partner recommendation.",
    });
    const readRun = await runGrokPrompt({
      cwd: grokProject,
      env: grokEnv,
      leaderSocket,
      resumeSessionId: inviteRun.sessionId,
      prompt: "[PAIR:read]",
    });
    assert.equal(readRun.code, 0, readRun.stderr);

    assert.equal(grokServer.assertions().unexpectedRequests, 0);
    assert.equal(pi.assertions().unexpectedRequests, 0);
    assert.equal(grokServer.assertions().inferenceRequests, 4);
    assert.equal(pi.assertions().inferenceRequests, 4);
    return {
      grokRequests: grokServer.assertions().inferenceRequests,
      piRequests: pi.assertions().inferenceRequests,
      messages: 2,
    };
  } finally {
    await pi.close();
    await grokServer.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}
