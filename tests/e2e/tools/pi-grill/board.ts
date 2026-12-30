import { createHash, randomInt, randomUUID } from "node:crypto";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";

/** Portable fault-injecting Grill board fixture. Real app/database/storage acceptance uses --live. */
export async function startGrillBoard() {
  const code = randomInt(10_000).toString().padStart(4, "0");
  const interviews = new Map<string, any>();
  const publications = new Map<string, any>();
  const rounds = new Map<string, any>();
  const assets = new Map<string, { bytes: Buffer; mediaType: string; sha256: string }>();
  let failCommitOnce = false;
  let offline = false;
  let requestCount = 0;
  let origin = "";

  const computeState = (interview: any) => {
    if (interview.finished_at) return "finished";
    const active = interview.rounds.find((r: any) => r.status === "active");
    if (!active) return "empty";
    return active.latest_submission_version > 0 ? "submitted" : "awaiting_answers";
  };

  const resolveInterview = (ref: string) => {
    if (interviews.has(ref)) return interviews.get(ref);
    for (const interview of interviews.values()) {
      if (interview.legacy_alias === ref) return interview;
    }
    return undefined;
  };

  const server = createServer(async (req, res) => {
    requestCount += 1;
    const reply = (value: any, status = 200) => {
      res.writeHead(status, { "Content-Type": "application/json" });
      res.end(JSON.stringify(value));
    };
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(Buffer.from(chunk));
    const bytes = Buffer.concat(chunks);
    const url = new URL(req.url ?? "/", origin);
    const path = url.pathname;
    if (offline) {
      reply({ error: { code: "unavailable", message: "Fixture outage" } }, 503);
      return;
    }
    if (!path.startsWith("/upload/") && req.headers.authorization !== `Bearer ${code}`) {
      reply({ error: { code: "unauthorized", message: "Unauthorized" } }, 401);
      return;
    }
    const body = bytes.length && !path.startsWith("/upload/") ? JSON.parse(bytes.toString("utf8")) : {};

    if (path === "/api/v1/capabilities" && req.method === "GET") {
      reply({
        schema_version: 1,
        known_providers: ["claude", "chatgpt", "pi", "antigravity"],
        video_assets: 1,
        portable_interviews: 1,
        durable_submissions: 1,
      });
      return;
    }

    if (path === "/api/v1/interviews" && req.method === "POST") {
      const id = randomUUID();
      const interview = {
        id,
        title: body.title ?? "",
        provider: body.provider ?? null,
        project_name: body.project?.name ?? null,
        project_path: body.project?.path ?? null,
        legacy_alias: null as string | null,
        finished_at: null as string | null,
        last_activity_at: new Date().toISOString(),
        rounds: [] as any[],
      };
      interviews.set(id, interview);
      reply({ interview: { ...interview, url: `${origin}/?interview=${id}` }, url: `${origin}/?interview=${id}` }, 201);
      return;
    }

    if (path === "/api/v1/interviews" && req.method === "GET") {
      const project = url.searchParams.get("project");
      const list = [...interviews.values()]
        .filter((i) => !project || i.project_path === project || i.project_name === project)
        .map((i) => {
          const active = i.rounds.find((r: any) => r.status === "active");
          return {
            id: i.id,
            title: i.title,
            provider: i.provider,
            project_name: i.project_name,
            project_path: i.project_path,
            legacy_alias: i.legacy_alias,
            state: computeState(i),
            last_activity_at: i.last_activity_at,
            finished_at: i.finished_at,
            active_round_id: active?.id ?? null,
            active_round_number: active?.number ?? null,
            latest_submission_id: active?.latest_submission_id ?? null,
            latest_submission_version: active?.latest_submission_version ?? 0,
            url: `${origin}/?interview=${i.id}`,
          };
        });
      reply({ interviews: list });
      return;
    }

    const prepMatch = /^\/api\/v1\/interviews\/([^/]+)\/publications\/prepare$/u.exec(path);
    if (prepMatch && req.method === "POST") {
      const interview = resolveInterview(decodeURIComponent(prepMatch[1]!));
      if (!interview) {
        reply({ error: { code: "interview_not_found", message: "Interview not found." } }, 404);
        return;
      }
      const key = String(req.headers["idempotency-key"] ?? "");
      let pub = [...publications.values()].find((entry) => entry.interview_id === interview.id && entry.key === key);
      if (!pub) {
        pub = {
          id: randomUUID(),
          interview_id: interview.id,
          key,
          status: "prepared",
          title: body.title ?? "",
          provider: body.provider ?? null,
          expected_round_id: body.expected_round_id ?? null,
          expected_submission_version: body.expected_submission_version ?? null,
          payload: body.payload,
          assets: (body.assets ?? []).map((asset: any) => ({ ...asset, id: randomUUID() })),
        };
        publications.set(pub.id, pub);
      }
      reply({
        publication: { id: pub.id, interview_id: interview.id, status: pub.status },
        upload_targets: pub.assets
          .filter((asset: any) => !assets.has(asset.id))
          .map((asset: any) => ({
            reference: asset.reference,
            signed_url: `${origin}/upload/${asset.id}?type=${encodeURIComponent(asset.media_type)}`,
          })),
      });
      return;
    }

    if (path.startsWith("/upload/") && req.method === "PUT") {
      const assetId = path.split("/").at(-1)!;
      const mediaType = url.searchParams.get("type") || String(req.headers["content-type"] || "application/octet-stream");
      assets.set(assetId, { bytes, mediaType, sha256: createHash("sha256").update(bytes).digest("hex") });
      reply({});
      return;
    }

    const assetMatch = /^\/api\/v1\/assets\/([^/]+)$/u.exec(path);
    if (assetMatch && (req.method === "GET" || req.method === "HEAD")) {
      const asset = assets.get(assetMatch[1]!);
      if (!asset) {
        reply({ error: { code: "asset_not_found", message: "Asset not found." } }, 404);
        return;
      }
      res.writeHead(200, { "Content-Type": asset.mediaType, ETag: `"${asset.sha256}"` });
      res.end(req.method === "HEAD" ? undefined : asset.bytes);
      return;
    }

    const commitMatch = /^\/api\/v1\/publications\/([^/]+)\/commit$/u.exec(path);
    if (commitMatch && req.method === "POST") {
      if (failCommitOnce) {
        failCommitOnce = false;
        reply({ error: { code: "unavailable", message: "Fixture commit outage" } }, 503);
        return;
      }
      const pub = publications.get(commitMatch[1]!);
      if (!pub) {
        reply({ error: { code: "publication_not_found", message: "Publication not found." } }, 404);
        return;
      }
      if (!pub.result) {
        const interview = interviews.get(pub.interview_id);
        const active = interview.rounds.find((r: any) => r.status === "active") ?? null;
        if (pub.expected_round_id === null) {
          if (interview.rounds.length > 0) {
            reply(
              {
                error: {
                  code: "stale_predecessor",
                  message: "Interview already has rounds.",
                  details: {
                    active_round_id: active?.id ?? null,
                    active_round_number: active?.number ?? null,
                    latest_submission_version: active?.latest_submission_version ?? 0,
                  },
                },
              },
              409,
            );
            return;
          }
        } else {
          if (!active || active.id !== pub.expected_round_id) {
            reply(
              {
                error: {
                  code: "stale_predecessor",
                  message: "Active round changed.",
                  details: {
                    active_round_id: active?.id ?? null,
                    active_round_number: active?.number ?? null,
                    latest_submission_version: active?.latest_submission_version ?? 0,
                  },
                },
              },
              409,
            );
            return;
          }
          if (active.latest_submission_version !== pub.expected_submission_version) {
            reply(
              {
                error: {
                  code: "stale_submission_version",
                  message: "Newer submission exists.",
                  details: {
                    active_round_id: active.id,
                    active_round_number: active.number,
                    latest_submission_id: active.latest_submission_id,
                    latest_submission_version: active.latest_submission_version,
                  },
                },
              },
              409,
            );
            return;
          }
        }

        for (const old of interview.rounds) old.status = "superseded";
        const payload = JSON.parse(JSON.stringify(pub.payload));
        for (const asset of pub.assets) {
          if (!assets.has(asset.id)) throw new Error("Fixture commit lacks uploaded asset");
          for (const q of payload.questions) {
            q.explanation_html = q.explanation_html.replaceAll(asset.reference, `/api/v1/assets/${asset.id}`);
          }
        }
        const round = {
          id: randomUUID(),
          interview_id: interview.id,
          number: interview.rounds.length + 1,
          status: "active",
          payload,
          answers: [],
          submissions: [] as any[],
          latest_submission_id: null as string | null,
          latest_submission_version: 0,
          latest_submitted_at: null as string | null,
        };
        rounds.set(round.id, round);
        interview.rounds.push(round);
        interview.last_activity_at = new Date().toISOString();
        pub.status = "committed";
        pub.result = {
          interview_id: interview.id,
          round_id: round.id,
          round_number: round.number,
          provider: interview.provider,
          url: `${origin}/?interview=${interview.id}`,
        };
      }
      reply(pub.result);
      return;
    }

    const historyMatch = /^\/api\/v1\/interviews\/([^/]+)\/history$/u.exec(path);
    if (historyMatch && req.method === "GET") {
      const interview = resolveInterview(decodeURIComponent(historyMatch[1]!));
      if (!interview) {
        reply({ error: { code: "interview_not_found", message: "Interview not found." } }, 404);
        return;
      }
      reply({
        interview: { ...interview, state: computeState(interview), url: `${origin}/?interview=${interview.id}` },
        rounds: interview.rounds.map((r: any) => ({
          id: r.id,
          number: r.number,
          status: r.status,
          questions: r.payload.questions,
          latest_submission_id: r.latest_submission_id,
          latest_submission_version: r.latest_submission_version,
          latest_submitted_at: r.latest_submitted_at,
          latest_submission: r.submissions.at(-1) ?? null,
          submissions: r.submissions,
        })),
      });
      return;
    }

    const interviewMatch = /^\/api\/v1\/interviews\/([^/]+)$/u.exec(path);
    if (interviewMatch) {
      const interview = resolveInterview(decodeURIComponent(interviewMatch[1]!));
      if (req.method === "DELETE") {
        if (interview) interviews.delete(interview.id);
        reply({ ok: true });
        return;
      }
      if (!interview) {
        reply({ error: { code: "interview_not_found", message: "Interview not found." } }, 404);
        return;
      }
      const active = interview.rounds.find((r: any) => r.status === "active") ?? null;
      reply({
        interview: {
          ...interview,
          state: computeState(interview),
          active_round_id: active?.id ?? null,
          active_round_number: active?.number ?? null,
          latest_submission_id: active?.latest_submission_id ?? null,
          latest_submission_version: active?.latest_submission_version ?? 0,
          url: `${origin}/?interview=${interview.id}`,
        },
        session: interview,
        rounds: [...interview.rounds].reverse(),
      });
      return;
    }

    const roundStatusMatch = /^\/api\/v1\/rounds\/([^/]+)\/status$/u.exec(path);
    if (roundStatusMatch && req.method === "GET") {
      const round = rounds.get(roundStatusMatch[1]!);
      if (!round) {
        reply({ error: { code: "round_not_found", message: "Round not found." } }, 404);
        return;
      }
      const interview = interviews.get(round.interview_id);
      const active = interview.rounds.find((r: any) => r.status === "active") ?? null;
      const state = interview.finished_at
        ? "finished"
        : round.status === "superseded"
          ? "superseded"
          : round.latest_submission_version > 0
            ? "submitted"
            : "pending";
      reply({
        interview_id: interview.id,
        round_id: round.id,
        round_number: round.number,
        round_status: round.status,
        finished: Boolean(interview.finished_at),
        state,
        submission_id: round.latest_submission_id,
        submission_version: round.latest_submission_version,
        submitted_at: round.latest_submitted_at,
        active_round_id: active?.id ?? null,
        active_round_number: active?.number ?? null,
      });
      return;
    }

    const subDetailMatch = /^\/api\/v1\/rounds\/([^/]+)\/submissions\/([^/]+)$/u.exec(path);
    if (subDetailMatch && req.method === "GET") {
      const round = rounds.get(subDetailMatch[1]!);
      if (!round) {
        reply({ error: { code: "round_not_found", message: "Round not found." } }, 404);
        return;
      }
      const selector = subDetailMatch[2]!;
      const sub =
        selector === "latest"
          ? round.submissions.at(-1)
          : round.submissions.find((s: any) => String(s.version) === selector || s.id === selector);
      if (!sub) {
        reply({ error: { code: "submission_not_found", message: "Submission not found." } }, 404);
        return;
      }
      reply({
        interview_id: round.interview_id,
        round_id: round.id,
        round_number: round.number,
        round_status: round.status,
        submission: sub,
      });
      return;
    }

    const roundMatch = /^\/api\/v1\/rounds\/([^/]+)$/u.exec(path);
    if (roundMatch && req.method === "GET") {
      const round = rounds.get(roundMatch[1]!);
      reply(round ? { round } : { error: { code: "round_not_found", message: "Round not found." } }, round ? 200 : 404);
      return;
    }

    reply({ error: { code: "not_found", message: "Endpoint not found." } }, 404);
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  origin = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;

  const submitAnswer = (
    roundId: string,
    input: {
      prompt: string;
      answers: any[];
      unanswered_question_ids?: string[];
      notes?: string | null;
      diagramPng?: { question_id: string; diagram_id: string; bytes: Buffer };
    },
  ) => {
    const round = rounds.get(roundId);
    if (!round) throw new Error(`Unknown fixture round ${roundId}`);
    const version = round.latest_submission_version + 1;
    const images: any[] = [];
    if (input.diagramPng) {
      const assetId = randomUUID();
      const sha256 = createHash("sha256").update(input.diagramPng.bytes).digest("hex");
      assets.set(assetId, { bytes: input.diagramPng.bytes, mediaType: "image/png", sha256 });
      images.push({
        asset_id: assetId,
        question_id: input.diagramPng.question_id,
        diagram_id: input.diagramPng.diagram_id,
        scene_revision: `rev-${version}`,
        sha256,
        byte_size: input.diagramPng.bytes.length,
        media_type: "image/png",
        reference: assetId,
        url: `/api/v1/assets/${assetId}`,
      });
    }
    const submission = {
      id: randomUUID(),
      round_id: round.id,
      version,
      prompt: input.prompt,
      answers: input.answers,
      unanswered_question_ids: input.unanswered_question_ids ?? [],
      notes: input.notes ?? null,
      diagram_revisions: {},
      images,
      source: "board",
      created_at: new Date().toISOString(),
    };
    round.submissions.push(submission);
    round.latest_submission_id = submission.id;
    round.latest_submission_version = version;
    round.latest_submitted_at = submission.created_at;
    return submission;
  };

  return {
    origin,
    code,
    interviews,
    rounds,
    get requestCount() {
      return requestCount;
    },
    setFailCommitOnce: (value: boolean) => {
      failCommitOnce = value;
    },
    setOffline: (value: boolean) => {
      offline = value;
    },
    submitAnswer,
    close: async () => {
      server.closeAllConnections();
      await new Promise<void>((resolve, reject) => server.close((error) => (error ? reject(error) : resolve())));
    },
  };
}
