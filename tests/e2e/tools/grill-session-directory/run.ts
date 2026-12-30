import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { access, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { prepareCodexHome, runCodex, validateCodexCli } from "../../core/codex.js";
import { runFixtureInstaller } from "../../core/installer.js";
import { OpenAiProtocolError, startFakeOpenAiServer } from "../../core/openai-server.js";
import { containsPath } from "../../core/path.js";
import { preparePiWorkspace } from "../../core/pi.js";
import { canonicalMkdtemp } from "../../core/temp.js";
import { isolatedCodexEnvironment } from "../issues/support.js";
import { startGrillBoard } from "../pi-grill/board.js";

const marker = "[E2E:grill-session-directory]";
const round = {
  questions: [
    {
      id: "Q1",
      question: "Fixture decision",
      explanation_html: "<p>Fixture</p>",
      recommendation: "A",
      options: [
        { letter: "A", label: "Keep", detail: "Keep" },
        { letter: "B", label: "Change", detail: "Change" },
      ],
    },
  ],
};

export async function runGrillSessionDirectoryJourney() {
  await validateCodexCli();
  const root = await canonicalMkdtemp(join(tmpdir(), "harness-grill-session-directory-"));
  const board = await startGrillBoard();
  let inference: Awaited<ReturnType<typeof startFakeOpenAiServer>> | undefined;
  try {
    const workspace = await preparePiWorkspace(root, "http://127.0.0.1:1/v1", "unused-fixture-key");
    const project = workspace.projectRoot;
    const child = join(project, "client");
    await mkdir(join(child, ".harness"), { recursive: true });
    await runFixtureInstaller(workspace, "install", ["grill-me-in-cloud"], { platform: "chatgpt" });

    // Codex target installs into .agents/skills/grill-me-in-cloud/ with ZERO .codex/ hooks.
    const cliScript = join(project, ".agents", "skills", "grill-me-in-cloud", "scripts", "grill.py");
    await access(join(project, ".agents", "skills", "grill-me-in-cloud", "SKILL.md"));
    await access(cliScript);
    await access(join(project, ".agents", "skills", "grill-me-in-cloud", "agents", "openai.yaml"));
    await assert.rejects(access(join(project, ".codex")));

    await writeFile(join(project, ".harness/config.local.json"), JSON.stringify({ version: 1, grill: { url: board.origin, code: board.code } }));
    await writeFile(join(child, ".harness/config.local.json"), JSON.stringify({ version: 1, grill: { url: "http://127.0.0.1:1", code: "0000" } }));

    const pythonBin = process.platform === "win32" ? "python" : "python3";
    const quote = (value: string) => (process.platform === "win32" ? `'${value.replaceAll("'", "''")}'` : `'${value.replaceAll("'", "'\\''")}'`);
    let interviewId = "";
    let roundFile = "";
    const runtime = join(workspace.env.HARNESS_STATE_DIR!, "grill");

    inference = await startFakeOpenAiServer({
      scenarioCatalogHash: createHash("sha256").update("grill-session-directory-portable:v1").digest("hex"),
      transition: async (request) => {
        const users = request.input
          .filter((item) => item.role === "user")
          .map((item) => (typeof item.content === "string" ? item.content : JSON.stringify(item.content)));
        if (users.some((u) => u.includes("[E2E:unrelated-codex]"))) {
          return {
            scenario: "grill-session-directory",
            checkpoint: "unrelated-turn",
            output: {
              type: "message",
              id: "msg_codex_unrelated",
              role: "assistant",
              status: "completed",
              content: [{ type: "output_text", text: "Unrelated complete.", annotations: [] }],
            },
          };
        }
        const calls = request.input.filter((item) => item.type === "function_call" || item.type === "custom_tool_call");
        const results = request.input.filter((item) => item.type === "function_call_output" || item.type === "custom_tool_call_output");
        if (calls.length !== results.length || calls.length > 2) {
          throw new OpenAiProtocolError("$.input", "unexpected grill directory history", "grill-session-directory");
        }
        const execCall = (callId: string, checkpoint: string, command: string) => {
          const args = { cmd: command, workdir: child, yield_time_ms: 15_000, max_output_tokens: 2000 };
          return {
            scenario: "grill-session-directory",
            checkpoint,
            output: request.codeMode
              ? {
                  type: "custom_tool_call" as const,
                  id: `ctc_${callId}`,
                  call_id: callId,
                  name: "exec",
                  status: "completed" as const,
                  input: `const r = await tools.exec_command(${JSON.stringify(args)}); text(r.output);`,
                }
              : {
                  type: "function_call" as const,
                  id: `fc_${callId}`,
                  call_id: callId,
                  name: "exec_command",
                  status: "completed" as const,
                  arguments: JSON.stringify(args),
                },
          };
        };

        if (results.length === 0) {
          // Run start from child workdir with --project pointing to the session project root.
          return execCall(
            "call_grill_start",
            "start-from-child-with-project",
            `${pythonBin} ${quote(cliScript)} start --project ${quote(project)} --title "Codex directory E2E" --provider codex --json`,
          );
        }
        if (results.length === 1) {
          const outputText = typeof results[0]!.output === "string" ? results[0]!.output : JSON.stringify(results[0]!.output);
          const firstBrace = outputText.indexOf("{");
          const lastBrace = outputText.lastIndexOf("}");
          const started = JSON.parse(outputText.slice(firstBrace, lastBrace + 1)) as { interview_id: string; round_json: string };
          interviewId = started.interview_id;
          roundFile = started.round_json;
          assert.ok(containsPath(root, roundFile), `expected roundFile inside fixture root: ${roundFile}`);
          assert.equal(containsPath(project, roundFile), false);
          const encoded = Buffer.from(JSON.stringify(round)).toString("base64");
          const writeAndPublish =
            process.platform === "win32"
              ? `[System.IO.File]::WriteAllBytes(${quote(roundFile)}, [System.Convert]::FromBase64String('${encoded}')); ${pythonBin} ${quote(cliScript)} publish ${quote(interviewId)} --project ${quote(project)} --json`
              : `node -e "require('node:fs').writeFileSync(process.argv[1],Buffer.from(process.argv[2],'base64'))" ${quote(roundFile)} ${encoded} && ${pythonBin} ${quote(cliScript)} publish ${quote(interviewId)} --project ${quote(project)} --json`;
          return execCall("call_grill_publish", "publish-from-child-with-project", writeAndPublish);
        }

        const authored = JSON.parse(await readFile(roundFile, "utf8"));
        assert.deepEqual(authored, round);
        const interview = board.interviews.get(interviewId);
        assert.ok(interview);
        assert.equal(interview.rounds.length, 1);
        assert.deepEqual(interview.rounds[0].payload, round);
        assert.equal(interview.project_name, "project");
        assert.equal(interview.project_path, project);
        await assert.rejects(access(join(child, "round.json")));
        return {
          scenario: "grill-session-directory",
          checkpoint: "published-with-project-config",
          output: {
            type: "message",
            id: "msg_grill_directory_done",
            role: "assistant",
            status: "completed",
            content: [{ type: "output_text", text: "Fixture complete.", annotations: [] }],
          },
        };
      },
    });

    const home = await prepareCodexHome({ root, baseUrl: inference.baseUrl, trustedProjects: [project] });
    const env = isolatedCodexEnvironment(workspace.env, home, inference.authToken, root);

    // Unrelated Codex turn sends ZERO requests to Grill.
    const unrelated = await runCodex(["exec", "--json", "--skip-git-repo-check", "--sandbox", "danger-full-access", "[E2E:unrelated-codex] Hello."], project, env, 60_000);
    assert.equal(unrelated.timedOut, false);
    assert.equal(unrelated.code, 0);
    assert.equal(board.requestCount, 0, "unrelated Codex turn must make zero Grill traffic");

    const run = await runCodex(
      ["exec", "--json", "--skip-git-repo-check", "--sandbox", "danger-full-access", `$grill-me-in-cloud ${marker}`],
      project,
      env,
      60_000,
    );
    assert.equal(run.timedOut, false);
    assert.equal(run.code, 0, JSON.stringify(inference.assertions()));
    assert.equal(inference.assertions().inferenceRequests, 4);
    assert.equal(inference.assertions().unexpectedRequests, 0);
    assert.equal(board.interviews.size, 1);

    await runFixtureInstaller(workspace, "uninstall", ["grill-me-in-cloud"], { platform: "chatgpt" });
    await assert.rejects(access(cliScript));
  } finally {
    await inference?.close();
    await board.close();
    await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}
