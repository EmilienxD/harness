import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { access, mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { promisify } from "node:util";
import { deflateSync } from "node:zlib";
import { startFakeAnthropicServer } from "../../core/anthropic-server.js";
import { parseAnthropicMessagesRequest } from "../../core/anthropic-protocol.js";
import { isolatedClaudeEnvironment, runClaude } from "../../core/claude.js";
import { prepareCodexHome, runCodex } from "../../core/codex.js";
import { findHarnessRoot, runFixtureInstaller } from "../../core/installer.js";
import type { OpenAiResponsesRequest, OpenAiScenarioResponse } from "../../core/openai-server.js";
import { createPiFixture } from "../../core/pi-fixture.js";
import { isolatedCodexEnvironment } from "../issues/support.js";

const execute = promisify(execFile);
const origin = process.env.HARNESS_GRILL_URL ?? "http://localhost:8087";
const code = process.env.HARNESS_GRILL_CODE ?? "1234";
const quote = (value: string): string => `'${value.replaceAll("'", "''")}'`;

function png(): Buffer {
  const chunk = (kind: string, body: Buffer): Buffer => {
    const bytes = Buffer.concat([Buffer.from(kind), body]);
    let crc = 0xffffffff;
    for (const byte of bytes) {
      crc ^= byte;
      for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
    }
    const length = Buffer.alloc(4);
    const checksum = Buffer.alloc(4);
    length.writeUInt32BE(body.length);
    checksum.writeUInt32BE((crc ^ 0xffffffff) >>> 0);
    return Buffer.concat([length, bytes, checksum]);
  };
  return Buffer.concat([
    Buffer.from("89504e470d0a1a0a", "hex"),
    chunk("IHDR", Buffer.from("00000001000000010806000000", "hex")),
    chunk("IDAT", deflateSync(Buffer.from([0, 255, 0, 0, 255]))),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

async function api(path: string, body?: unknown, method = body ? "POST" : "GET", key?: string): Promise<any> {
  const response = await fetch(`${origin}/api/v1/${path}`, {
    method,
    redirect: "error",
    headers: {
      Authorization: `Bearer ${code}`,
      "Content-Type": "application/json",
      ...(key ? { "Idempotency-Key": key } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
    signal: AbortSignal.timeout(10_000),
  });
  if (!response.ok) throw new Error(`Local Grill ${method} ${path} returned ${response.status}`);
  return response.json();
}

async function findInstalledFile(root: string, name: string): Promise<string> {
  for (const entry of await readdir(root, { withFileTypes: true })) {
    if (entry.isFile() && entry.name === name) return join(root, entry.name);
    if (entry.isDirectory()) {
      try {
        return await findInstalledFile(join(root, entry.name), name);
      } catch {
        /* Continue the owned install tree. */
      }
    }
  }
  throw new Error(`Installed file missing: ${name}`);
}

/** Installed Claude, Codex, and Pi CLIs publish via grill.py and retrieve edited diagram PNGs without Aboard. */
export async function runGrillImages(platform: "claude" | "chatgpt" | "pi") {
  if (process.platform !== "win32") throw new Error("This acceptance currently certifies Windows PowerShell command delivery");
  let commands: string[] = [];
  const transition = (request: OpenAiResponsesRequest): OpenAiScenarioResponse => {
    const outputs = request.input.filter((item) => item.type === "function_call_output" || item.type === "custom_tool_call_output");
    const index = outputs.length;
    if (outputs.some((item) => JSON.stringify(item).includes("grill.py failed") || JSON.stringify(item).includes("image verification failed"))) {
      throw new Error("Real receiving command failed");
    }
    if (index > commands.length) throw new Error("Unexpected receiving history");
    if (index === commands.length) {
      return {
        scenario: "grill-images",
        checkpoint: "complete",
        output: {
          type: "message",
          id: "msg_grill_images",
          role: "assistant",
          status: "completed",
          content: [{ type: "output_text", text: "Diagram received.", annotations: [] }],
        },
      };
    }
    const id = `call_grill_images_${index}`;
    const command = commands[index]!;
    const output =
      platform === "pi"
        ? { type: "function_call" as const, id: `fc_${id}`, call_id: id, name: "powershell", arguments: JSON.stringify({ command }), status: "completed" as const }
        : request.codeMode
          ? {
              type: "custom_tool_call" as const,
              id: `ctc_${id}`,
              call_id: id,
              name: "exec",
              input: `const r = await tools.exec_command(${JSON.stringify({ cmd: command, shell: "powershell.exe", login: false, yield_time_ms: 10_000, max_output_tokens: 2000 })}); text(r.output);`,
              status: "completed" as const,
            }
          : {
              type: "function_call" as const,
              id: `fc_${id}`,
              call_id: id,
              name: "exec_command",
              arguments: JSON.stringify({ cmd: command, shell: "powershell.exe", login: false, yield_time_ms: 10_000, max_output_tokens: 2000 }),
              status: "completed" as const,
            };
    return { scenario: "grill-images", checkpoint: `command-${index}`, output };
  };

  const fixture = await createPiFixture({ scenarioCatalogHash: "grill-images-portable-v1", transition });
  let anthropic: Awaited<ReturnType<typeof startFakeAnthropicServer>> | undefined;
  let interviewId = "";
  try {
    const project = fixture.workspace.projectRoot;
    Object.assign(fixture.workspace.env, { HARNESS_GRILL_URL: origin, HARNESS_GRILL_CODE: code });
    await runFixtureInstaller(fixture.workspace, "install", ["grill-me-in-cloud"], { platform, pinnedRuntimes: false });
    const skillRoot = join(project, platform === "claude" ? ".claude" : platform === "chatgpt" ? ".agents" : ".pi");
    const cliScript = await findInstalledFile(skillRoot, "grill.py");
    const harness = await findHarnessRoot();
    const python = (
      await execute("uv", ["run", "--offline", "--no-sync", "--project", harness, "python", "-c", "import sys; print(sys.executable)"], {
        env: fixture.workspace.env,
        windowsHide: true,
        timeout: 10_000,
      })
    ).stdout.trim();

    // Start interview and publish a round with an editable Mermaid diagram via installed grill.py.
    const started = JSON.parse(
      (
        await execute(python, [cliScript, "start", "--title", `Images ${platform}`, "--provider", platform, "--json"], {
          cwd: project,
          env: fixture.workspace.env,
          windowsHide: true,
          timeout: 20_000,
        })
      ).stdout,
    ) as { interview_id: string; round_json: string };
    interviewId = started.interview_id;

    await writeFile(
      started.round_json,
      JSON.stringify({
        questions: [
          {
            id: "Q1",
            question: "Review diagram",
            explanation_html:
              '<figure data-grill-diagram="flow"><pre class="mermaid">flowchart LR\n A[Start] --&gt; B[Finish]</pre><figcaption>Flow</figcaption></figure>',
            recommendation: "A",
            options: [{ letter: "A", label: "Keep", detail: "Keep it" }],
          },
        ],
      }),
      "utf8",
    );

    const published = JSON.parse(
      (
        await execute(python, [cliScript, "publish", interviewId, "--json"], {
          cwd: project,
          env: fixture.workspace.env,
          windowsHide: true,
          timeout: 20_000,
        })
      ).stdout,
    ) as { round_id: string };
    const roundId = published.round_id;

    // Save edited diagram scene + PNG + explicit board submission (no Aboard, no presence).
    const baseline = { elements: [{ id: "node", type: "rectangle", x: 0, y: 0, width: 100, height: 50 }], appState: {}, files: {} };
    const scene = structuredClone(baseline);
    scene.elements[0]!.x = 80;
    const saved = await api(
      `rounds/${roundId}/scenes/Q1/flow`,
      { source: "flowchart LR\n A[Start] --> B[Finish]", baseline, scene, imageFallback: false, expected_revision: null },
      "PUT",
    );
    const bytes = png();
    await api(`rounds/${roundId}/scenes/Q1/flow/image`, { revision: saved.revision, png: bytes.toString("base64") });
    await api(`rounds/${roundId}/answers/Q1`, { selected_option: "A", note: "Reviewed image", state: "queued" }, "PUT");
    const preview = await api(`rounds/${roundId}/prompt-preview`, {});
    const submitted = await api(
      `rounds/${roundId}/submissions`,
      { expected_prompt: preview.prompt, expected_diagram_revisions: preview.diagram_revisions },
      "POST",
      randomUUID(),
    );
    const submission = submitted.submission;
    assert.equal(submission.images.length, 1);
    const expectedSha = createHash("sha256").update(bytes).digest("hex");
    assert.equal(submission.images[0].sha256, expectedSha);

    // Move credentials into Harness config files for Claude/Codex to test config resolution without env code.
    const configPath =
      platform === "claude"
        ? join(project, ".harness", "config.local.json")
        : platform === "chatgpt"
          ? join(fixture.workspace.env.HARNESS_STATE_DIR!, "config.json")
          : undefined;
    if (configPath) {
      await mkdir(join(configPath, ".."), { recursive: true });
      await writeFile(configPath, JSON.stringify({ version: 1, grill: { code, url: origin } }));
      delete fixture.workspace.env.HARNESS_GRILL_CODE;
    }

    const receipt = join(project, "received.json");
    const waitOut = join(project, "wait-output.json");
    commands = [
      `$ErrorActionPreference = 'Stop'; $out = & ${quote(python)} ${quote(cliScript)} wait ${quote(interviewId)} --round ${quote(roundId)} --timeout 10 --json; if ($LASTEXITCODE -ne 0) { throw 'grill.py failed' }; [IO.File]::WriteAllText(${quote(waitOut)}, ($out -join [Environment]::NewLine))`,
      `$ErrorActionPreference = 'Stop'; $data = Get-Content -LiteralPath ${quote(waitOut)} -Raw | ConvertFrom-Json; $img = $data.submission.images[0]; if ((Get-FileHash -Algorithm SHA256 -LiteralPath $img.local_path).Hash.ToLowerInvariant() -ne ${quote(expectedSha)}) { throw 'image verification failed' }; [IO.File]::WriteAllText(${quote(receipt)}, (@{ question_id = $img.question_id; diagram_id = $img.diagram_id; sha256 = $img.sha256; local_path = $img.local_path } | ConvertTo-Json -Compress))`,
    ];

    const prompt = `[E2E:grill-images] Retrieve submitted answers for interview ${interviewId}.`;
    let state;
    if (platform === "pi") {
      const settings = join(project, ".pi", "settings.json");
      const value = JSON.parse(await readFile(settings, "utf8"));
      value.defaultTools = ["read", "write", "powershell"];
      await writeFile(settings, JSON.stringify(value));
      const run = await fixture.runJson({ prompt });
      assert.equal(run.status, "success");
      state = fixture.assertions();
    } else if (platform === "chatgpt") {
      const models = JSON.parse(await readFile(join(fixture.workspace.agentDir, "models.json"), "utf8"));
      const baseUrl = Object.values(models.providers)[0] as { baseUrl: string };
      const home = await prepareCodexHome({ root: fixture.root, baseUrl: baseUrl.baseUrl, trustedProjects: [project] });
      const env = isolatedCodexEnvironment(fixture.workspace.env, home, fixture.workspace.env.HARNESS_E2E_PI_KEY!, fixture.root);
      const run = await runCodex(
        ["exec", "--json", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox", "--", prompt],
        project,
        env,
      );
      assert.equal(run.code, 0, `${platform} receiving process failed`);
      assert.equal(run.timedOut, false);
      state = fixture.assertions();
    } else {
      const config = join(fixture.root, "claude-config");
      await mkdir(config);
      await writeFile(join(config, "settings.json"), "{}");
      anthropic = await startFakeAnthropicServer({
        repoRoot: project,
        scenarioCatalogHash: "grill-images-portable-claude-v1",
        parseRequest: parseAnthropicMessagesRequest,
        transition: (request) => {
          const outputs = request.messages
            .flatMap((message) => (Array.isArray(message.content) ? message.content : []))
            .filter((block) => block.type === "tool_result");
          const index = outputs.length;
          if (outputs.some((item) => item.is_error)) throw new Error("Real receiving command failed");
          if (index > commands.length) throw new Error("Unexpected receiving history");
          return {
            scenario: "grill-images",
            checkpoint: index === commands.length ? "complete" : `command-${index}`,
            messageId: `msg_grill_images_${index}`,
            stopReason: index === commands.length ? "end_turn" : "tool_use",
            content:
              index === commands.length
                ? [{ type: "text", text: "Diagram received." }]
                : [
                    {
                      type: "tool_use",
                      id: `toolu_grill_images_${index}`,
                      name: "Bash",
                      input: {
                        command: `powershell.exe -NoProfile -NonInteractive -EncodedCommand ${Buffer.from(commands[index]!, "utf16le").toString("base64")}`,
                      },
                    },
                  ],
          };
        },
      });
      const env = isolatedClaudeEnvironment(fixture.workspace.env, {
        ANTHROPIC_BASE_URL: anthropic.baseUrl,
        ANTHROPIC_AUTH_TOKEN: anthropic.authToken,
        CLAUDE_CONFIG_DIR: config,
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
        CLAUDE_CODE_MAX_RETRIES: "0",
        DISABLE_UPDATES: "1",
        DISABLE_AUTOUPDATER: "1",
      });
      const run = await runClaude(
        ["-p", "--output-format", "stream-json", "--verbose", "--tools", "Bash", "--allowedTools", "Bash", "--permission-mode", "acceptEdits", "--permission-prompts", "none", "--", prompt],
        project,
        env,
      );
      assert.equal(run.code, 0, `${platform} receiving process failed`);
      assert.equal(run.timedOut, false);
      state = anthropic.assertions();
    }

    await access(receipt).catch(() => {
      throw new Error(`${platform} real CLI wrote no receipt`);
    });
    const parsedReceipt = JSON.parse(await readFile(receipt, "utf8")) as {
      question_id: string;
      diagram_id: string;
      sha256: string;
      local_path: string;
    };
    assert.equal(parsedReceipt.question_id, "Q1");
    assert.equal(parsedReceipt.diagram_id, "flow");
    assert.equal(parsedReceipt.sha256, expectedSha);
    assert.deepEqual(await readFile(parsedReceipt.local_path), bytes);
    assert.equal(state.unexpectedRequests, 0);
    assert.equal(state.inferenceRequests, commands.length + 1);
    return {
      platform,
      inferenceRequests: state.inferenceRequests,
      unexpectedRequests: state.unexpectedRequests,
      verifiedImages: 1,
    };
  } finally {
    if (interviewId) await api(`interviews/${interviewId}`, undefined, "DELETE").catch(() => undefined);
    await anthropic?.close();
    await fixture.close();
  }
}

if (require.main === module) {
  (async () => {
    for (const platform of ["claude", "chatgpt", "pi"] as const) {
      console.log(JSON.stringify(await runGrillImages(platform)));
    }
  })().catch((error) => {
    console.error(error instanceof Error ? error.message : "Grill image retrieval acceptance failed");
    process.exitCode = 1;
  });
}
