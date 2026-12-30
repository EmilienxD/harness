import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { access, readFile, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { deflateSync } from "node:zlib";
import { createPiFixture } from "../../core/pi-fixture.js";
import { runFixtureInstaller } from "../../core/installer.js";
import { containsPath } from "../../core/path.js";
import { OpenAiProtocolError, type OpenAiResponsesRequest, type OpenAiScenarioResponse } from "../../core/openai-server.js";
import { startGrillBoard } from "./board.js";

const marker = "[E2E:pi-grill-portable]";
const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"><rect width="100" height="50" fill="teal"/></svg>';

function makePng(): Buffer {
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

const contentText = (content: any): string =>
  typeof content === "string" ? content : (content ?? []).map((block: any) => block.text ?? "").join("\n");

const question = (id: string, html: string) => ({
  id,
  question: `Fixture decision ${id}`,
  explanation_html: html,
  recommendation: "A",
  options: [
    { letter: "A", label: "Keep", detail: "Preserve fixture behavior" },
    { letter: "B", label: "Change", detail: "Change fixture behavior" },
  ],
});

export async function runPiGrill(options: {
  scope: "project" | "user";
  mode?: "rpc" | "json";
  origin?: string;
  code?: string;
  faults?: boolean;
}) {
  const board = options.origin ? undefined : await startGrillBoard();
  const origin = options.origin ?? board!.origin;
  const code = options.code ?? board!.code;
  const sessionId = randomUUID();
  const diagramBytes = makePng();
  const diagramSha = createHash("sha256").update(diagramBytes).digest("hex");
  let installedCli = "";
  let createdInterviewId = "";
  let round1Id = "";
  let round1File = "";
  let round1AssetsDir = "";
  let submittedV1 = false;
  let submittedV2 = false;

  const api = async (path: string, method = "GET", body?: any, idempotencyKey?: string): Promise<any> => {
    const response = await fetch(`${origin}/api/v1/${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${code}`,
        "Content-Type": "application/json",
        ...(idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {}),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      signal: AbortSignal.timeout(15_000),
    });
    if (!response.ok) throw new Error(`Grill E2E API ${method} ${path} failed with HTTP ${response.status}`);
    return response.json();
  };

  const submitBoardAnswer = async (roundId: string, option: "A" | "B", note: string, withDiagram: boolean) => {
    if (board) {
      return board.submitAnswer(roundId, {
        prompt: `Q1: ${option}. ${note}`,
        answers: [{ question_id: "Q1", selected_option: option, selected_label: option === "A" ? "Keep" : "Change", note, diagram_feedback: [] }],
        unanswered_question_ids: ["Q2"],
        notes: note,
        ...(withDiagram ? { diagramPng: { question_id: "Q1", diagram_id: "flow", bytes: diagramBytes } } : {}),
      });
    }
    await api(`rounds/${roundId}/answers/Q1`, "PUT", { selected_option: option, note, state: "queued" });
    const preview = await api(`rounds/${roundId}/prompt-preview`, "POST", {});
    const submitted = await api(
      `rounds/${roundId}/submissions`,
      "POST",
      { expected_prompt: preview.prompt, expected_diagram_revisions: preview.diagram_revisions },
      randomUUID(),
    );
    return submitted.submission;
  };

  const pythonBin = process.platform === "win32" ? "python" : "python3";
  const quoteArg = (value: string) => (process.platform === "win32" ? `'${value.replaceAll("'", "''")}'` : `'${value.replaceAll("'", "'\\''")}'`);
  const cliCmd = (args: string) => `${pythonBin} ${quoteArg(installedCli)} ${args}`;

  let fixture: Awaited<ReturnType<typeof createPiFixture>>;
  const transition = async (request: OpenAiResponsesRequest): Promise<OpenAiScenarioResponse> => {
    const reject = (detail: string): never => {
      throw new OpenAiProtocolError("$.input", detail, "pi-grill-portable");
    };
    if (request.model !== "pi-e2e") reject("unknown model");
    const users = request.input.filter((item) => item.role === "user").map((item) => contentText(item.content));
    const lastUser = users.at(-1) ?? "";

    // Unrelated turn must not invoke Grill or generate any board traffic.
    if (lastUser.includes("[E2E:unrelated-turn]")) {
      return {
        scenario: "pi-grill-portable",
        checkpoint: "unrelated-turn",
        output: {
          type: "message",
          id: "msg_grill_unrelated",
          role: "assistant",
          status: "completed",
          content: [{ type: "output_text", text: "Unrelated response.", annotations: [] }],
        },
      };
    }

    let startIdx = -1;
    for (let index = request.input.length - 1; index >= 0; index -= 1) {
      const item = request.input[index]!;
      if (item.role === "user" && contentText(item.content).includes(marker)) {
        startIdx = index;
        break;
      }
    }
    if (startIdx < 0) reject("unknown grill route");
    const history = request.input.slice(startIdx + 1);
    const calls = history.filter((item) => item.type === "function_call");
    const outputs = history.filter((item) => item.type === "function_call_output");
    if (calls.length !== outputs.length) reject("incomplete tool history");
    const shell = request.tools.some((tool) => tool.name === "powershell") ? "powershell" : "bash";
    const step = outputs.length;

    const callShell = (id: string, checkpoint: string, command: string): OpenAiScenarioResponse => ({
      scenario: "pi-grill-portable",
      checkpoint,
      output: {
        type: "function_call",
        id: `fc_${id}`,
        call_id: id,
        name: shell,
        arguments: JSON.stringify({ command }),
        status: "completed",
      },
    });
    const callWrite = (id: string, checkpoint: string, path: string, content: string): OpenAiScenarioResponse => ({
      scenario: "pi-grill-portable",
      checkpoint,
      output: {
        type: "function_call",
        id: `fc_${id}`,
        call_id: id,
        name: "write",
        arguments: JSON.stringify({ path, content }),
        status: "completed",
      },
    });

    // Step 0: start portable interview
    if (step === 0) {
      return callShell("call_grill_start", "start-interview", cliCmd(`start --title "Harness Pi portable E2E" --provider pi --json`));
    }
    if (step === 1) {
      const startOut = JSON.parse(contentText(outputs[0]!.output).trim());
      createdInterviewId = startOut.interview_id;
      round1File = startOut.round_json;
      round1AssetsDir = startOut.assets_dir;
      if (!containsPath(fixture.root, round1File) || containsPath(fixture.workspace.projectRoot, round1File)) {
        reject("round_file is not outside checkout inside fixture root");
      }
      return callWrite("call_grill_asset", "write-svg-asset", join(round1AssetsDir, "comparison.svg"), svg);
    }
    if (step === 2) {
      const payload = {
        questions: [
          question("Q1", '<p>Fixture comparison</p><img src="assets/comparison.svg" alt="Fixture comparison">'),
          question("Q2", "<p>Unanswered decision</p>"),
        ],
      };
      return callWrite("call_grill_round1", "write-round1-json", round1File, JSON.stringify(payload));
    }
    if (step === 3) {
      return callShell("call_grill_pub1", "publish-round1", cliCmd(`publish ${quoteArg(createdInterviewId)} --json`));
    }
    if (step === 4) {
      const pub1 = JSON.parse(contentText(outputs[3]!.output).trim());
      round1Id = pub1.round_id;
      // Submit v1 asynchronously just as a human developer would from a browser (no presence or Aboard!).
      if (!submittedV1) {
        submittedV1 = true;
        setTimeout(() => {
          void submitBoardAnswer(round1Id, "B", "Fixture v1 choice", Boolean(board));
        }, 150);
      }
      return callShell("call_grill_wait1", "wait-round1", cliCmd(`wait ${quoteArg(createdInterviewId)} --round ${quoteArg(round1Id)} --timeout 20 --json`));
    }
    if (step === 5) {
      const wait1 = JSON.parse(contentText(outputs[4]!.output).trim());
      assert.equal(wait1.state, "submitted");
      assert.equal(wait1.submission.version, 1);
      if (board) {
        assert.equal(wait1.submission.images.length, 1);
        const downloaded = await readFile(wait1.submission.images[0].local_path);
        assert.equal(createHash("sha256").update(downloaded).digest("hex"), diagramSha);
      }
      // Now simulate the developer submitting a corrected v2 BEFORE the agent publishes Round 2!
      if (!submittedV2) {
        submittedV2 = true;
        await submitBoardAnswer(round1Id, "A", "Corrected v2 choice", false);
      }
      const round2Payload = {
        questions: [question("Q2", "<p>Round 2 follow-up after correction</p>")],
      };
      return callWrite("call_grill_round2", "write-round2-json", round1File, JSON.stringify(round2Payload));
    }
    if (step === 6) {
      // Publishing against stale v1 MUST fail with stale_submission_version (exit 15); then refresh via wait --after-version 1.
      const cmd =
        process.platform === "win32"
          ? `${cliCmd(`publish ${quoteArg(createdInterviewId)} --after-round ${quoteArg(round1Id)} --after-version 1 --json`)} > $null 2>&1; if ($LASTEXITCODE -ne 15) { throw "Expected exit 15, got $LASTEXITCODE" }; ${cliCmd(`wait ${quoteArg(createdInterviewId)} --round ${quoteArg(round1Id)} --after-version 1 --timeout 10 --json`)}`
          : `${cliCmd(`publish ${quoteArg(createdInterviewId)} --after-round ${quoteArg(round1Id)} --after-version 1 --json`)} >/dev/null 2>&1; code=$?; if [ "$code" -ne 15 ]; then echo "Expected exit 15, got $code" >&2; exit 1; fi; ${cliCmd(`wait ${quoteArg(createdInterviewId)} --round ${quoteArg(round1Id)} --after-version 1 --timeout 10 --json`)}`;
      return callShell("call_grill_stale_and_refresh", "stale-check-and-refresh-v2", cmd);
    }
    if (step === 7) {
      const rawOut = contentText(outputs[6]!.output).trim();
      const wait2 = JSON.parse(rawOut.slice(rawOut.indexOf("{"), rawOut.lastIndexOf("}") + 1));
      assert.equal(wait2.state, "submitted");
      assert.equal(wait2.submission.version, 2);
      // Now publish Round 2 against v2!
      return callShell("call_grill_pub2", "publish-round2", cliCmd(`publish ${quoteArg(createdInterviewId)} --after-round ${quoteArg(round1Id)} --after-version 2 --json`));
    }
    if (step === 8) {
      const pub2 = JSON.parse(contentText(outputs[7]!.output).trim());
      assert.equal(pub2.round_number, 2);
      return callWrite("call_grill_receipt", "write-final-receipt", "cloud-answer.txt", `${createdInterviewId}:round2\n`);
    }
    if (step === 9) {
      return {
        scenario: "pi-grill-portable",
        checkpoint: "complete",
        output: {
          type: "message",
          id: "msg_grill_done",
          role: "assistant",
          status: "completed",
          content: [{ type: "output_text", text: "Fixture complete.", annotations: [] }],
        },
      };
    }
    return reject("unexpected extra step");
  };

  fixture = await createPiFixture({ scenarioCatalogHash: "pi-grill-portable-v1", transition }).catch(async (error) => {
    await board?.close();
    throw error;
  });

  try {
    const project = fixture.workspace.projectRoot;
    {
      const settingsPath = join(project, ".pi", "settings.json");
      const settings = JSON.parse(await readFile(settingsPath, "utf8"));
      settings.defaultTools.push(process.platform === "win32" ? "powershell" : "bash");
      await writeFile(settingsPath, JSON.stringify(settings));
    }
    Object.assign(fixture.workspace.env, { HARNESS_GRILL_URL: origin, HARNESS_GRILL_CODE: code });
    await runFixtureInstaller(fixture.workspace, "install", ["grill-me-in-cloud"], { scope: options.scope });

    const platformRoot = options.scope === "project" ? join(project, ".pi") : fixture.workspace.agentDir;
    const installedSkill = join(platformRoot, "skills", "grill-me-in-cloud", "SKILL.md");
    installedCli = join(platformRoot, "skills", "grill-me-in-cloud", "scripts", "grill.py");
    await access(installedSkill);
    await access(installedCli);
    // Portable package installs zero Pi extensions and zero pi-transport dependency!
    await assert.rejects(access(join(platformRoot, "npm", "node_modules", "harness-pi-grill-me-in-cloud")));
    await assert.rejects(access(join(platformRoot, "npm", "node_modules", "harness-pi-pi-transport")));

    // Verify native /skill:grill-me-in-cloud discovery and zero Grill traffic on an unrelated turn.
    const beforeUnrelated = board?.requestCount ?? 0;
    if (options.mode === "json") {
      const unrelated = await fixture.runJson({ sessionId, prompt: "[E2E:unrelated-turn] Say hello." });
      assert.equal(unrelated.status, "success", JSON.stringify(fixture.assertions()));
      if (board) assert.equal(board.requestCount, beforeUnrelated, "unrelated turn must generate zero Grill traffic");
      const run = await fixture.runJson({ sessionId, prompt: `/skill:grill-me-in-cloud ${marker}`, timeoutMs: 120_000 });
      assert.equal(run.status, "success", JSON.stringify(fixture.assertions()));
    } else {
      const rpc = fixture.rpc({ sessionId, timeoutMs: 120_000 });
      const commands = ((await rpc.request("get_commands")).data as { commands: { name: string; source: string; sourceInfo?: { path?: string } }[] }).commands;
      const skillCommand = commands.find((cmd) => cmd.name === "skill:grill-me-in-cloud" && cmd.source === "skill");
      assert.equal(resolve(skillCommand?.sourceInfo?.path ?? ""), resolve(installedSkill));
      assert.equal(commands.some((cmd) => cmd.name === "grill-me-in-cloud" && cmd.source === "extension"), false);

      const unrelated = await rpc.prompt("[E2E:unrelated-turn] Say hello.");
      assert.equal(unrelated.status, "success", JSON.stringify(fixture.assertions()));
      if (board) assert.equal(board.requestCount, beforeUnrelated, "unrelated turn must generate zero Grill traffic");

      const run = await rpc.prompt(`/skill:grill-me-in-cloud ${marker}`);
      assert.equal(run.status, "success", JSON.stringify(fixture.assertions()));
      await rpc.close();
    }

    assert.equal(await readFile(join(project, "cloud-answer.txt"), "utf8"), `${createdInterviewId}:round2\n`);
    const detail = await api(`interviews/${createdInterviewId}`);
    assert.equal(detail.rounds.length, 2);
    const round1 = await api(`rounds/${round1Id}`);
    const imagePath = /src="([^"]+)"/u.exec(round1.round.payload.questions[0].explanation_html)![1]!;
    const image = await fetch(`${origin}${imagePath}`, { headers: { Authorization: `Bearer ${code}` } });
    assert.equal(image.status, 200);
    assert.equal(await image.text(), svg);

    assert.equal(fixture.assertions().inferenceRequests, 11);
    assert.equal(fixture.assertions().unexpectedRequests, 0);

    await runFixtureInstaller(fixture.workspace, "uninstall", ["grill-me-in-cloud"], { scope: options.scope });
    await assert.rejects(access(installedSkill));
    await assert.rejects(access(installedCli));

    return {
      version: fixture.version,
      scope: options.scope,
      mode: options.mode ?? "rpc",
      inferenceRequests: fixture.assertions().inferenceRequests,
      unexpectedRequests: fixture.assertions().unexpectedRequests,
      hosted: board ? "fault-fixture" : new URL(origin).hostname,
    };
  } finally {
    await fixture.close();
    try {
      if (createdInterviewId) {
        const cleanup = await fetch(`${origin}/api/v1/interviews/${createdInterviewId}`, {
          method: "DELETE",
          headers: { Authorization: `Bearer ${code}` },
          signal: AbortSignal.timeout(15_000),
        });
        if (!cleanup.ok && cleanup.status !== 404) {
          throw new Error(`Grill E2E owned-interview cleanup failed with HTTP ${cleanup.status}`);
        }
      }
    } finally {
      await board?.close();
    }
  }
}
