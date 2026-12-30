import { createFileRoute } from "@tanstack/react-router";
import { createHash, randomUUID } from "node:crypto";
import { z } from "zod";
import {
  authenticateBearer,
  authenticateBrowser,
  clearAccessCookie,
  makeAccessCookie,
  resetAccessAttempts,
  takeAccessAttempt,
  validCode,
} from "@/lib/grill-auth.server";
import {
  BUCKET,
  canonicalInterviewUrl,
  canonicalSessionUrl,
  computeInterviewState,
  enrichSubmission,
  fingerprint,
  getRound,
  json,
  problem,
  promptForRound,
  readJson,
  resolveInterviewRef,
  touchSession,
  validatePortablePublication,
  validatePublication,
  type SessionRow,
  type SubmissionRow,
} from "@/lib/grill-api.server";
import { supabaseAdmin } from "@/integrations/supabase/client.server";
import { createInterviewSchema, NOTES_ID, PROVIDERS, submitRoundSchema, type RoundPayload } from "@/lib/grill-contract";
import { KNOWN_PROVIDERS } from "@/lib/grill-providers";
import { diagramOperation } from "@/lib/diagram-api.server";
import { assetResponse, mediaMatches } from "@/lib/grill-assets.server";
import { localAssetReferences } from "@/lib/grill-media";

export const Route = createFileRoute("/api/v1/$")({
  server: {
    handlers: {
      GET: ({ request, params }) => handle(request, params._splat ?? "", "GET"),
      HEAD: ({ request, params }) => handle(request, params._splat ?? "", "HEAD"),
      POST: ({ request, params }) => handle(request, params._splat ?? "", "POST"),
      PUT: ({ request, params }) => handle(request, params._splat ?? "", "PUT"),
      DELETE: ({ request, params }) => handle(request, params._splat ?? "", "DELETE"),
    },
  },
});

const answerBody = z.object({
  selected_option: z
    .string()
    .regex(/^[A-D]$/)
    .nullable(),
  note: z.string().max(10_000).nullable(),
  state: z.enum(["draft", "queued"]),
});
const syncBody = z.object({
  instance_id: z.string().min(1).max(200),
  workspace: z.object({ name: z.string().min(1).max(200), path: z.string().min(1).max(1000) }).optional(),
  sessions: z
    .array(
      z.object({
        provider: z.enum(PROVIDERS),
        session_id: z.string().min(1).max(512),
        active_round_id: z.string().uuid().optional(),
        accepting: z.boolean().optional(),
      }),
    )
    .max(200),
  acknowledgements: z
    .array(
      z.object({
        delivery_id: z.string().uuid(),
        status: z.enum(["submitted-to-terminal", "failed"]),
        failure_message: z.string().max(500).optional(),
      }),
    )
    .max(200),
});

function isMachineOnly(path: string, method: string): boolean {
  if (
    path.startsWith("publications/") ||
    path === "publications/prepare" ||
    path === "aboard/sync" ||
    path === "pi/sync"
  )
    return true;
  if (path === "interviews" && method === "POST") return true;
  if (/^interviews\/[^/]+\/publications\/prepare$/u.test(path) && method === "POST") return true;
  return false;
}

async function handle(request: Request, path: string, method: string): Promise<Response> {
  if (path === "access" && method === "POST") {
    const parsed = z.object({ code: z.string() }).safeParse(await readJson(request));
    if (!(await takeAccessAttempt())) return problem(429, "too_many_attempts", "Too many attempts. Retry later");
    if (!parsed.success || !validCode(parsed.data.code))
      return problem(401, "invalid_access_code", "That access code is not valid.");
    await resetAccessAttempts();
    return json({ ok: true }, 200, { "Set-Cookie": makeAccessCookie(request) });
  }
  if (path === "logout" && method === "POST") return json({ ok: true }, 200, { "Set-Cookie": clearAccessCookie() });

  const machineOnly = isMachineOnly(path, method);
  const bearer = await authenticateBearer(request);
  if (bearer === "limited") return problem(429, "too_many_attempts", "Too many attempts. Retry later");
  const machine = bearer === "authorized";
  if ((machineOnly && !machine) || (!machineOnly && !machine && !authenticateBrowser(request))) {
    return problem(401, "unauthorized", "Access is required.");
  }

  if (path === "sessions" && method === "GET") return listSessions();
  if (path === "changes" && method === "GET") {
    const { data, error } = await supabaseAdmin.rpc("grill_board_changes");
    return error
      ? problem(503, "changes_unavailable", "Board updates could not be checked. Retrying shortly.")
      : json(data);
  }
  if (path === "capabilities" && method === "GET")
    return json({
      schema_version: 1,
      providers: PROVIDERS,
      known_providers: KNOWN_PROVIDERS,
      pi_relay: 1,
      video_assets: 1,
      portable_interviews: 1,
      durable_submissions: 1,
    });

  // Portable interview routes
  if (path === "interviews" && method === "POST") return createInterview(request);
  if (path === "interviews" && method === "GET") return listInterviews(request);

  const interviewPrepareMatch = /^interviews\/([^/]+)\/publications\/prepare$/u.exec(path);
  if (interviewPrepareMatch && method === "POST")
    return preparePortablePublication(request, decodeURIComponent(interviewPrepareMatch[1] ?? ""));

  const interviewHistoryMatch = /^interviews\/([^/]+)\/history$/u.exec(path);
  if (interviewHistoryMatch && method === "GET")
    return readInterviewHistory(request, decodeURIComponent(interviewHistoryMatch[1] ?? ""));

  const interviewFinishMatch = /^interviews\/([^/]+)\/(finish|restore)$/u.exec(path);
  if (interviewFinishMatch && method === "POST")
    return setInterviewFinished(
      decodeURIComponent(interviewFinishMatch[1] ?? ""),
      interviewFinishMatch[2] === "finish",
    );

  const interviewMatch = /^interviews\/([^/]+)$/u.exec(path);
  if (interviewMatch && method === "GET") return readInterview(request, decodeURIComponent(interviewMatch[1] ?? ""));
  if (interviewMatch && method === "DELETE") return deleteInterviewByRef(decodeURIComponent(interviewMatch[1] ?? ""));

  // Legacy session routes (preserved until cutover gate)
  const finishMatch = /^sessions\/([^/]+)\/(.+)\/(finish|restore)$/u.exec(path);
  if (finishMatch && method === "POST")
    return setSessionFinished(
      decodeURIComponent(finishMatch[1] ?? ""),
      decodeURIComponent(finishMatch[2] ?? ""),
      finishMatch[3] === "finish",
    );
  const sessionMatch = /^sessions\/([^/]+)\/(.+)$/u.exec(path);
  if (sessionMatch && method === "GET")
    return readSession(decodeURIComponent(sessionMatch[1] ?? ""), decodeURIComponent(sessionMatch[2] ?? ""));
  if (sessionMatch && method === "DELETE")
    return deleteSession(decodeURIComponent(sessionMatch[1] ?? ""), decodeURIComponent(sessionMatch[2] ?? ""));

  // Round status & durable submissions
  const roundStatusMatch = /^rounds\/([0-9a-f-]+)\/status$/u.exec(path);
  if (roundStatusMatch && method === "GET") return roundStatus(roundStatusMatch[1] ?? "");

  const roundSubmissionsMatch = /^rounds\/([0-9a-f-]+)\/submissions$/u.exec(path);
  if (roundSubmissionsMatch && method === "GET") return listRoundSubmissions(request, roundSubmissionsMatch[1] ?? "");
  if (roundSubmissionsMatch && method === "POST") return submitRound(request, roundSubmissionsMatch[1] ?? "");

  const roundSubmissionDetailMatch = /^rounds\/([0-9a-f-]+)\/submissions\/([^/]+)$/u.exec(path);
  if (roundSubmissionDetailMatch && method === "GET")
    return readRoundSubmission(
      roundSubmissionDetailMatch[1] ?? "",
      decodeURIComponent(roundSubmissionDetailMatch[2] ?? ""),
    );

  const roundMatch = /^rounds\/([0-9a-f-]+)$/u.exec(path);
  if (roundMatch && method === "GET") {
    const round = await getRound(roundMatch[1] ?? "", request.headers.get("X-Grill-Content") === "cached");
    return round ? json({ round }) : problem(404, "round_not_found", "Round not found.");
  }

  const sceneMatch =
    /^rounds\/([0-9a-f-]+)\/scenes(?:\/(Q[1-9][0-9]*)\/([A-Za-z][A-Za-z0-9_-]{0,63})(\/image)?)?$/u.exec(path);
  if (
    sceneMatch &&
    ((method === "GET" && !sceneMatch[2]) ||
      (method === "PUT" && !!sceneMatch[2] && !sceneMatch[4]) ||
      (method === "POST" && !!sceneMatch[4]))
  )
    return diagramOperation(request, sceneMatch[1]!, sceneMatch[2], sceneMatch[3], !!sceneMatch[4]);
  const snapshotMatch = /^prompt-snapshots\/([0-9a-f-]+)$/u.exec(path);
  if (snapshotMatch && method === "GET") {
    const { data, error } = await supabaseAdmin
      .from("grill_prompt_snapshots")
      .select("id,round_id,prompt,reason,created_at,images,diagram_revisions")
      .eq("id", snapshotMatch[1]!)
      .maybeSingle();
    return !error && data ? json({ snapshot: data }) : problem(404, "snapshot_not_found", "Prompt snapshot not found.");
  }

  const assetMatch = /^assets\/([0-9a-f-]+)$/u.exec(path);
  if (assetMatch && (method === "GET" || method === "HEAD")) return serveAsset(assetMatch[1] ?? "", method);

  if (path === "publications/prepare" && method === "POST") return preparePublication(request);
  const publicationMatch = /^publications\/([0-9a-f-]+)(?:\/(commit))?$/u.exec(path);
  if (publicationMatch && method === "GET" && !publicationMatch[2]) return publicationStatus(publicationMatch[1] ?? "");
  if (publicationMatch && method === "POST" && publicationMatch[2] === "commit")
    return commitPublication(request, publicationMatch[1] ?? "");

  const answerMatch = /^rounds\/([0-9a-f-]+)\/answers\/(Q[1-9][0-9]*|Notes)$/u.exec(path);
  if (answerMatch && method === "PUT") return saveAnswer(request, answerMatch[1] ?? "", answerMatch[2] ?? "");

  const promptMatch = /^rounds\/([0-9a-f-]+)\/(prompt-preview|prompt-snapshots)$/u.exec(path);
  if (promptMatch && method === "POST") return promptOperation(request, promptMatch[1] ?? "", promptMatch[2] ?? "");

  const deliveryMatch = /^prompt-snapshots\/([0-9a-f-]+)\/deliveries$/u.exec(path);
  if (deliveryMatch && method === "POST") return createDelivery(deliveryMatch[1] ?? "", request);
  const deliveryStatusMatch = /^deliveries\/([0-9a-f-]+)$/u.exec(path);
  if (deliveryStatusMatch && method === "GET") return deliveryStatus(deliveryStatusMatch[1] ?? "");

  if (path === "aboard/sync" && method === "POST") return syncAboard(request);
  if (path === "pi/sync" && method === "POST") return syncAboard(request, true);
  return problem(404, "not_found", "Endpoint not found.");
}

function formatLegacyAlias(session: { provider: string | null; provider_session_id: string | null }): string | null {
  return session.provider && session.provider_session_id ? `${session.provider}:${session.provider_session_id}` : null;
}

function formatInterviewRecord(session: SessionRow, requestOrigin: string) {
  return {
    id: session.id,
    title: session.display_title ?? "",
    provider: session.display_provider ?? session.provider ?? null,
    project_name: session.project_name,
    project_path: session.project_path,
    legacy_alias: formatLegacyAlias(session),
    created_at: session.created_at,
    last_activity_at: session.last_activity_at,
    finished_at: session.finished_at,
    expires_at: session.expires_at,
    url: canonicalInterviewUrl(session.id, requestOrigin),
  };
}

async function createInterview(request: Request): Promise<Response> {
  const checked = createInterviewSchema.safeParse(await readJson(request));
  if (!checked.success)
    return problem(422, "invalid_payload", "The interview metadata is invalid.", checked.error.flatten());
  const input = checked.data;
  const { data, error } = await supabaseAdmin
    .from("grill_sessions")
    .insert({
      provider: null,
      provider_session_id: null,
      display_provider: input.provider ?? null,
      display_title: input.title || null,
      project_name: input.project?.name ?? null,
      project_path: input.project?.path ?? null,
    })
    .select("*")
    .single();
  if (error || !data) return problem(500, "create_failed", "The interview could not be created.");
  const requestOrigin = new URL(request.url).origin;
  const interview = formatInterviewRecord(data as SessionRow, requestOrigin);
  return json({ interview, url: interview.url }, 201);
}

async function listInterviews(request: Request): Promise<Response> {
  const url = new URL(request.url);
  const projectFilter = url.searchParams.get("project")?.trim() || null;
  const includeFinished = url.searchParams.get("include_finished") !== "false";

  let query = supabaseAdmin
    .from("grill_session_summaries")
    .select(
      "id,provider,provider_session_id,display_provider,display_title,project_name,project_path,last_activity_at,finished_at,expires_at,active_round_id,active_round_number,answered_count,question_count,active_submission_id,active_submission_version,active_submitted_at",
    )
    .order("last_activity_at", { ascending: false });
  if (!includeFinished) query = query.is("finished_at", null);

  const { data, error } = await query;
  if (error) return problem(500, "database_error", "Interviews could not be loaded.");
  const requestOrigin = url.origin;
  const rows = (data ?? []).filter((row) => {
    if (!projectFilter) return true;
    const lowered = projectFilter.toLowerCase();
    return (
      row.project_path === projectFilter || (row.project_name ? row.project_name.toLowerCase() === lowered : false)
    );
  });
  const interviews = rows.map((row) => ({
    id: row.id,
    title: row.display_title ?? "",
    provider: row.display_provider ?? row.provider ?? null,
    project_name: row.project_name,
    project_path: row.project_path,
    legacy_alias: formatLegacyAlias(row),
    state: computeInterviewState({
      finished_at: row.finished_at,
      active_round_id: row.active_round_id,
      active_submission_version: row.active_submission_version ?? 0,
    }),
    last_activity_at: row.last_activity_at,
    finished_at: row.finished_at,
    expires_at: row.expires_at,
    active_round_id: row.active_round_id,
    active_round_number: row.active_round_number,
    question_count: row.question_count,
    answered_count: row.answered_count,
    latest_submission_id: row.active_submission_id ?? null,
    latest_submission_version: row.active_submission_version ?? 0,
    latest_submitted_at: row.active_submitted_at ?? null,
    url: canonicalInterviewUrl(row.id, requestOrigin),
  }));
  return json({ interviews });
}

async function readInterview(request: Request, ref: string): Promise<Response> {
  const session = await resolveInterviewRef(ref);
  if (!session) return problem(404, "interview_not_found", "Interview not found.");
  const { data: rounds, error: roundsError } = await supabaseAdmin
    .from("grill_rounds")
    .select("id,number,status,created_at,latest_submission_id,latest_submission_version,latest_submitted_at")
    .eq("session_id", session.id)
    .order("number", { ascending: false });
  if (roundsError) return problem(500, "database_error", "Interview rounds could not be loaded.");
  const active = (rounds ?? []).find((round) => round.status === "active") ?? null;
  let presence = null;
  if (session.provider && session.provider_session_id) {
    const cutoff = new Date(Date.now() - 15_000).toISOString();
    const { data } = await supabaseAdmin
      .from("grill_aboard_presence")
      .select("instance_id,workspace_name,workspace_path,last_heartbeat_at")
      .eq("provider", session.provider)
      .eq("provider_session_id", session.provider_session_id)
      .gte("last_heartbeat_at", cutoff)
      .order("last_heartbeat_at", { ascending: false })
      .limit(1)
      .maybeSingle();
    presence = data ?? null;
  }
  const requestOrigin = new URL(request.url).origin;
  const interview = {
    ...formatInterviewRecord(session, requestOrigin),
    state: computeInterviewState({
      finished_at: session.finished_at,
      active_round_id: active?.id ?? null,
      active_submission_version: active?.latest_submission_version ?? 0,
    }),
    active_round_id: active?.id ?? null,
    active_round_number: active?.number ?? null,
    latest_submission_id: active?.latest_submission_id ?? null,
    latest_submission_version: active?.latest_submission_version ?? 0,
    latest_submitted_at: active?.latest_submitted_at ?? null,
  };
  return json({
    interview,
    session: {
      ...session,
      display_provider: session.display_provider ?? session.provider ?? null,
    },
    rounds: rounds ?? [],
    aboard: presence,
  });
}

async function readInterviewHistory(request: Request, ref: string): Promise<Response> {
  const session = await resolveInterviewRef(ref);
  if (!session) return problem(404, "interview_not_found", "Interview not found.");
  const url = new URL(request.url);
  const includeHtml = url.searchParams.get("include_html") === "true";

  const { data: rounds, error: roundsError } = await supabaseAdmin
    .from("grill_rounds")
    .select("id,number,status,payload,created_at,latest_submission_id,latest_submission_version,latest_submitted_at")
    .eq("session_id", session.id)
    .order("number", { ascending: true });
  if (roundsError) return problem(500, "database_error", "Interview history could not be loaded.");

  const roundIds = (rounds ?? []).map((round) => round.id);
  const { data: submissions, error: subError } = roundIds.length
    ? await supabaseAdmin
        .from("grill_round_submissions")
        .select("id,round_id,version,prompt,answers,notes,diagram_revisions,images,source,created_at")
        .in("round_id", roundIds)
        .order("version", { ascending: true })
    : { data: [], error: null };
  if (subError) return problem(500, "database_error", "Interview submissions could not be loaded.");

  const subsByRound = new Map<string, SubmissionRow[]>();
  for (const sub of (submissions ?? []) as SubmissionRow[]) {
    const list = subsByRound.get(sub.round_id) ?? [];
    list.push(sub);
    subsByRound.set(sub.round_id, list);
  }

  const active = (rounds ?? []).find((round) => round.status === "active") ?? null;
  const formattedRounds = (rounds ?? []).map((round) => {
    const payload = round.payload as RoundPayload;
    const roundSubs = (subsByRound.get(round.id) ?? []).map((sub) => enrichSubmission(sub, payload));
    return {
      id: round.id,
      number: round.number,
      status: round.status,
      created_at: round.created_at,
      questions: payload.questions.map((question) => ({
        id: question.id,
        question: question.question,
        recommendation: question.recommendation,
        options: question.options,
        ...(includeHtml ? { explanation_html: question.explanation_html } : {}),
      })),
      latest_submission_id: round.latest_submission_id,
      latest_submission_version: round.latest_submission_version ?? 0,
      latest_submitted_at: round.latest_submitted_at,
      latest_submission: roundSubs.at(-1) ?? null,
      submissions: roundSubs,
    };
  });

  return json({
    interview: {
      ...formatInterviewRecord(session, url.origin),
      state: computeInterviewState({
        finished_at: session.finished_at,
        active_round_id: active?.id ?? null,
        active_submission_version: active?.latest_submission_version ?? 0,
      }),
    },
    rounds: formattedRounds,
  });
}

async function setInterviewFinished(ref: string, finished: boolean): Promise<Response> {
  const session = await resolveInterviewRef(ref);
  if (!session) return problem(404, "interview_not_found", "Interview not found.");
  if (Boolean(session.finished_at) === finished) return json({ ok: true });
  const { error } = await supabaseAdmin.rpc("grill_set_session_finished", {
    target_session: session.id,
    is_finished: finished,
  });
  if (error) return problem(500, "session_update_failed", "The interview could not be updated.");
  return json({ ok: true });
}

async function deleteSessionRecord(session: {
  id: string;
  provider: string | null;
  provider_session_id: string | null;
}): Promise<Response> {
  const pubQueries = [
    supabaseAdmin.from("grill_publications").select("id,asset_manifest").eq("interview_id", session.id),
  ];
  if (session.provider && session.provider_session_id) {
    pubQueries.push(
      supabaseAdmin
        .from("grill_publications")
        .select("id,asset_manifest")
        .eq("provider", session.provider)
        .eq("provider_session_id", session.provider_session_id),
    );
  }
  const [{ data: rounds, error: roundsError }, ...pubResults] = await Promise.all([
    supabaseAdmin.from("grill_rounds").select("id,grill_round_assets(object_path)").eq("session_id", session.id),
    ...pubQueries,
  ]);
  if (roundsError || pubResults.some((result) => result.error))
    return problem(500, "delete_failed", "The session could not be deleted.");

  const publicationsById = new Map<string, { id: string; asset_manifest: Array<{ object_path?: string }> }>();
  for (const result of pubResults) {
    for (const pub of result.data ?? []) {
      publicationsById.set(pub.id as string, {
        id: pub.id as string,
        asset_manifest: (pub.asset_manifest as Array<{ object_path?: string }>) ?? [],
      });
    }
  }
  const publicationIds = [...publicationsById.keys()];

  const objectPaths = new Set<string>();
  for (const round of rounds ?? []) {
    for (const asset of round.grill_round_assets as Array<{ object_path: string }>) objectPaths.add(asset.object_path);
  }
  for (const publication of publicationsById.values()) {
    for (const asset of publication.asset_manifest) {
      if (asset.object_path) objectPaths.add(asset.object_path);
    }
  }
  // Keep all database metadata intact when Storage fails so cleanup can be retried safely.
  if (objectPaths.size) {
    const { error: storageError } = await supabaseAdmin.storage.from(BUCKET).remove([...objectPaths]);
    if (storageError) return problem(500, "delete_failed", "The session's stored assets could not be deleted.");
  }

  // Delete in strict topological order to satisfy all foreign keys between sessions, rounds, and publications.
  if (publicationIds.length) {
    const { error: unlinkError } = await supabaseAdmin
      .from("grill_publications")
      .update({ committed_round_id: null })
      .in("id", publicationIds);
    if (unlinkError) return problem(500, "delete_failed", "The session could not be deleted.");
  }

  const { error: roundsDeleteError } = await supabaseAdmin.from("grill_rounds").delete().eq("session_id", session.id);
  if (roundsDeleteError) return problem(500, "delete_failed", "The session could not be deleted.");

  if (publicationIds.length) {
    const { error: pubDeleteError } = await supabaseAdmin.from("grill_publications").delete().in("id", publicationIds);
    if (pubDeleteError) return problem(500, "delete_failed", "The session could not be fully deleted.");
  }

  if (session.provider && session.provider_session_id) {
    const { error: presenceError } = await supabaseAdmin
      .from("grill_aboard_presence")
      .delete()
      .eq("provider", session.provider)
      .eq("provider_session_id", session.provider_session_id);
    if (presenceError) return problem(500, "delete_failed", "The session could not be deleted.");
  }

  const { error: sessionDeleteError } = await supabaseAdmin.from("grill_sessions").delete().eq("id", session.id);
  if (sessionDeleteError) return problem(500, "delete_failed", "The session could not be deleted.");

  return json({ ok: true });
}

async function deleteInterviewByRef(ref: string): Promise<Response> {
  const session = await resolveInterviewRef(ref);
  if (!session) return problem(404, "interview_not_found", "Interview not found.");
  return deleteSessionRecord(session);
}

async function roundStatus(roundId: string): Promise<Response> {
  const { data: round, error } = await supabaseAdmin
    .from("grill_rounds")
    .select(
      "id,session_id,number,status,latest_submission_id,latest_submission_version,latest_submitted_at,grill_sessions!inner(id,finished_at,expires_at)",
    )
    .eq("id", roundId)
    .maybeSingle();
  if (error || !round) return problem(404, "round_not_found", "Round not found.");
  const session = round.grill_sessions as unknown as {
    id: string;
    finished_at: string | null;
    expires_at: string | null;
  };
  let activeRoundId: string | null = round.status === "active" ? round.id : null;
  let activeRoundNumber: number | null = round.status === "active" ? round.number : null;
  if (round.status !== "active") {
    const { data: active } = await supabaseAdmin
      .from("grill_rounds")
      .select("id,number")
      .eq("session_id", round.session_id)
      .eq("status", "active")
      .maybeSingle();
    activeRoundId = active?.id ?? null;
    activeRoundNumber = active?.number ?? null;
  }
  const submissionVersion = round.latest_submission_version ?? 0;
  const state = session.finished_at
    ? "finished"
    : round.status === "superseded"
      ? "superseded"
      : submissionVersion > 0
        ? "submitted"
        : "pending";
  return json({
    interview_id: session.id,
    round_id: round.id,
    round_number: round.number,
    round_status: round.status,
    finished: Boolean(session.finished_at),
    finished_at: session.finished_at,
    state,
    submission_id: round.latest_submission_id ?? null,
    submission_version: submissionVersion,
    submitted_at: round.latest_submitted_at ?? null,
    active_round_id: activeRoundId,
    active_round_number: activeRoundNumber,
  });
}

async function listRoundSubmissions(request: Request, roundId: string): Promise<Response> {
  const { data: round, error } = await supabaseAdmin
    .from("grill_rounds")
    .select("id,session_id,number,status,payload,latest_submission_id,latest_submission_version,latest_submitted_at")
    .eq("id", roundId)
    .maybeSingle();
  if (error || !round) return problem(404, "round_not_found", "Round not found.");
  const versionParam = new URL(request.url).searchParams.get("version");
  if (versionParam) return readRoundSubmission(roundId, versionParam);
  const { data: rows, error: subError } = await supabaseAdmin
    .from("grill_round_submissions")
    .select("id,round_id,version,prompt,answers,notes,diagram_revisions,images,source,created_at")
    .eq("round_id", roundId)
    .order("version", { ascending: false });
  if (subError) return problem(500, "database_error", "Submissions could not be loaded.");
  const payload = round.payload as RoundPayload;
  return json({
    interview_id: round.session_id,
    round_id: round.id,
    round_number: round.number,
    round_status: round.status,
    latest_submission_id: round.latest_submission_id ?? null,
    latest_submission_version: round.latest_submission_version ?? 0,
    latest_submitted_at: round.latest_submitted_at ?? null,
    submissions: ((rows ?? []) as SubmissionRow[]).map((row) => enrichSubmission(row, payload)),
  });
}

async function readRoundSubmission(roundId: string, versionOrId: string): Promise<Response> {
  const { data: round, error } = await supabaseAdmin
    .from("grill_rounds")
    .select("id,session_id,number,status,payload,latest_submission_id,latest_submission_version")
    .eq("id", roundId)
    .maybeSingle();
  if (error || !round) return problem(404, "round_not_found", "Round not found.");

  let query = supabaseAdmin
    .from("grill_round_submissions")
    .select("id,round_id,version,prompt,answers,notes,diagram_revisions,images,source,created_at")
    .eq("round_id", roundId);

  if (versionOrId === "latest") {
    query = query.order("version", { ascending: false }).limit(1);
  } else if (/^[1-9][0-9]*$/u.test(versionOrId)) {
    query = query.eq("version", Number(versionOrId));
  } else if (z.string().uuid().safeParse(versionOrId).success) {
    query = query.eq("id", versionOrId);
  } else {
    return problem(404, "submission_not_found", "Submission not found.");
  }

  const { data: submission, error: subError } = await query.maybeSingle();
  if (subError || !submission) return problem(404, "submission_not_found", "Submission not found.");

  return json({
    interview_id: round.session_id,
    round_id: round.id,
    round_number: round.number,
    round_status: round.status,
    submission: enrichSubmission(submission as SubmissionRow, round.payload as RoundPayload),
  });
}

async function submitRound(request: Request, roundId: string): Promise<Response> {
  const raw = await readJson(request);
  const parsed = submitRoundSchema.safeParse(raw);
  if (!parsed.success)
    return problem(422, "invalid_submission", "The submission payload is invalid.", parsed.error.flatten());
  const idempotencyKey = request.headers.get("idempotency-key")?.trim() || parsed.data.submission_key;
  if (!idempotencyKey || idempotencyKey.length > 200)
    return problem(400, "missing_idempotency_key", "A valid Idempotency-Key header or submission_key is required.");

  const expectedRevisions = parsed.data.expected_diagram_revisions ?? {};
  // Check idempotent replay first so retries of a lost successful response always return the original submission.
  const { data: existing, error: existingError } = await supabaseAdmin
    .from("grill_round_submissions")
    .select("id,round_id,version,prompt,answers,notes,diagram_revisions,images,source,created_at")
    .eq("round_id", roundId)
    .eq("idempotency_key", idempotencyKey)
    .maybeSingle();
  if (existingError)
    return problem(
      503,
      "submission_unavailable",
      "Submission could not be saved right now. Your answers are preserved; retry submitting.",
    );
  if (existing) {
    const samePrompt = existing.prompt === parsed.data.expected_prompt;
    const sameRevisions =
      fingerprint(Object.entries((existing.diagram_revisions as Record<string, string>) ?? {}).sort()) ===
      fingerprint(Object.entries(expectedRevisions).sort());
    if (!samePrompt || !sameRevisions)
      return problem(
        409,
        "idempotency_conflict",
        "This submission key was already used for different reviewed answers.",
      );
    return json({ submission: existing, created: false }, 200);
  }

  let result: Awaited<ReturnType<typeof promptForRound>>;
  try {
    result = await promptForRound(roundId);
  } catch (cause) {
    return problem(
      503,
      "submission_unavailable",
      cause instanceof Error
        ? cause.message
        : "Submission could not be checked right now. Your answers are preserved; retry submitting.",
    );
  }
  if (!result) return problem(404, "round_not_found", "Round not found.");
  if (result.round.status !== "active") return problem(409, "stale_round", "Historical rounds are read-only.");
  if (result.missingImages)
    return problem(
      409,
      "diagram_export_required",
      "A changed diagram needs its saved image. Refresh review and retry.",
    );
  if (!result.prompt) return problem(422, "empty_prompt", "Answer a question or add notes first.");
  if (parsed.data.expected_prompt !== result.prompt)
    return problem(
      409,
      "stale_prompt",
      "Answers changed since you opened review. Refresh review to check the latest answers before submitting.",
    );
  if (
    fingerprint(Object.entries(expectedRevisions).sort()) !==
    fingerprint(Object.entries(result.diagramRevisions).sort())
  )
    return problem(
      409,
      "stale_diagrams",
      "Diagrams changed since you opened review. Refresh review to check the latest drawing before submitting.",
    );

  const { data, error } = await supabaseAdmin.rpc("grill_submit_round", {
    target_round: roundId,
    target_idempotency_key: idempotencyKey,
    target_prompt: result.prompt,
    expected_drafts: result.rawDrafts,
    expected_diagram_revisions: result.diagramRevisions,
    target_answers: result.structuredAnswers,
    target_notes: result.notes,
    target_images: result.submissionImages,
  });
  if (error || !data?.[0]) {
    const code = error?.message ?? "";
    if (code.includes("round_not_found")) return problem(404, "round_not_found", "Round not found.");
    if (code.includes("stale_round")) return problem(409, "stale_round", "Historical rounds are read-only.");
    if (code.includes("stale_prompt"))
      return problem(
        409,
        "stale_prompt",
        "Answers changed since you opened review. Refresh review to check the latest answers before submitting.",
      );
    if (code.includes("stale_diagrams"))
      return problem(
        409,
        "stale_diagrams",
        "Diagrams changed since you opened review. Refresh review to check the latest drawing before submitting.",
      );
    if (code.includes("missing_diagram_asset"))
      return problem(
        409,
        "diagram_export_required",
        "A changed diagram needs its saved image. Refresh review and retry.",
      );
    if (code.includes("idempotency_conflict"))
      return problem(
        409,
        "idempotency_conflict",
        "This submission key was already used for different reviewed answers.",
      );
    return problem(
      503,
      "submission_unavailable",
      "Submission could not be saved right now. Your answers are preserved; retry submitting.",
    );
  }

  const row = data[0] as SubmissionRow & { created: boolean };
  const { created, ...submission } = row;
  return json({ submission, created }, created ? 201 : 200);
}

async function listSessions(): Promise<Response> {
  const { data, error } = await supabaseAdmin
    .from("grill_session_summaries")
    .select(
      "id,provider,provider_session_id,display_provider,display_title,project_name,project_path,last_activity_at,finished_at,expires_at,active_round_id,active_round_number,answered_count,question_count,active_submission_id,active_submission_version,active_submitted_at",
    )
    .order("last_activity_at", { ascending: false });
  if (error) return problem(500, "database_error", "Sessions could not be loaded.");
  const cutoff = new Date(Date.now() - 15_000).toISOString();
  const { data: presence } = await supabaseAdmin
    .from("grill_aboard_presence")
    .select("provider,provider_session_id,workspace_name,workspace_path,last_heartbeat_at")
    .gte("last_heartbeat_at", cutoff)
    .order("last_heartbeat_at", { ascending: true });
  const presenceMap = new Map((presence ?? []).map((item) => [`${item.provider}:${item.provider_session_id}`, item]));
  const sessions = (data ?? []).map((session) => {
    const legacyKey =
      session.provider && session.provider_session_id ? `${session.provider}:${session.provider_session_id}` : null;
    return {
      id: session.id,
      provider: session.provider,
      provider_session_id: session.provider_session_id,
      display_provider: session.display_provider ?? session.provider ?? null,
      display_title: session.display_title,
      project_name: session.project_name,
      project_path: session.project_path,
      last_activity_at: session.last_activity_at,
      finished_at: session.finished_at,
      expires_at: session.expires_at,
      active_round_id: session.active_round_id,
      active_round_number: session.active_round_number,
      answered_count: session.answered_count,
      question_count: session.question_count,
      active_submission_id: session.active_submission_id ?? null,
      active_submission_version: session.active_submission_version ?? 0,
      active_submitted_at: session.active_submitted_at ?? null,
      aboard: legacyKey ? (presenceMap.get(legacyKey) ?? null) : null,
    };
  });
  return json({ sessions });
}

async function readSession(provider: string, sessionId: string): Promise<Response> {
  if (!(PROVIDERS as readonly string[]).includes(provider))
    return problem(404, "session_not_found", "Session not found.");
  const { data: session, error } = await supabaseAdmin
    .from("grill_sessions")
    .select("*")
    .eq("provider", provider)
    .eq("provider_session_id", sessionId)
    .maybeSingle();
  if (error || !session) return problem(404, "session_not_found", "Session not found.");
  const { data: rounds } = await supabaseAdmin
    .from("grill_rounds")
    .select("id,number,status,created_at,latest_submission_id,latest_submission_version,latest_submitted_at")
    .eq("session_id", session.id)
    .order("number", { ascending: false });
  const cutoff = new Date(Date.now() - 15_000).toISOString();
  const { data: presence } = await supabaseAdmin
    .from("grill_aboard_presence")
    .select("instance_id,workspace_name,workspace_path,last_heartbeat_at")
    .eq("provider", provider)
    .eq("provider_session_id", sessionId)
    .gte("last_heartbeat_at", cutoff)
    .order("last_heartbeat_at", { ascending: false })
    .limit(1)
    .maybeSingle();
  return json({
    session: { ...session, display_provider: session.display_provider ?? session.provider ?? null },
    rounds: rounds ?? [],
    aboard: presence ?? null,
  });
}

async function setSessionFinished(provider: string, sessionId: string, finished: boolean): Promise<Response> {
  if (!(PROVIDERS as readonly string[]).includes(provider))
    return problem(404, "session_not_found", "Session not found.");
  const { data: session, error } = await supabaseAdmin
    .from("grill_sessions")
    .select("id,finished_at")
    .eq("provider", provider)
    .eq("provider_session_id", sessionId)
    .maybeSingle();
  if (error || !session) return problem(404, "session_not_found", "Session not found.");
  if (Boolean(session.finished_at) === finished) return json({ ok: true });
  const { error: updateError } = await supabaseAdmin.rpc("grill_set_session_finished", {
    target_session: session.id,
    is_finished: finished,
  });
  if (updateError) return problem(500, "session_update_failed", "The session could not be updated.");
  return json({ ok: true });
}

async function deleteSession(provider: string, sessionId: string): Promise<Response> {
  if (!(PROVIDERS as readonly string[]).includes(provider))
    return problem(404, "session_not_found", "Session not found.");
  const { data: session, error: sessionError } = await supabaseAdmin
    .from("grill_sessions")
    .select("id,provider,provider_session_id")
    .eq("provider", provider)
    .eq("provider_session_id", sessionId)
    .maybeSingle();
  if (sessionError || !session) return problem(404, "session_not_found", "Session not found.");
  return deleteSessionRecord(session);
}

async function serveAsset(assetId: string, method: string): Promise<Response> {
  const { data: asset } = await supabaseAdmin
    .from("grill_round_assets")
    .select("object_path,media_type,sha256")
    .eq("id", assetId)
    .maybeSingle();
  if (!asset) return problem(404, "asset_not_found", "Asset not found.");
  return assetResponse(asset, supabaseAdmin.storage.from(BUCKET), method);
}

async function preparePortablePublication(request: Request, ref: string): Promise<Response> {
  const key = request.headers.get("idempotency-key")?.trim();
  if (!key || key.length > 200)
    return problem(400, "missing_idempotency_key", "A valid Idempotency-Key header is required.");
  const session = await resolveInterviewRef(ref);
  if (!session) return problem(404, "interview_not_found", "Interview not found.");
  const checked = validatePortablePublication(await readJson(request));
  if (!checked.success)
    return problem(422, "invalid_payload", "The publication payload is invalid.", checked.error.flatten());
  const input = checked.data;
  const contentFingerprint = fingerprint({ interview_id: session.id, ...input });

  const { data: existing } = await supabaseAdmin
    .from("grill_publications")
    .select("*")
    .eq("interview_id", session.id)
    .eq("idempotency_key", key)
    .maybeSingle();
  if (existing) {
    if (existing.content_fingerprint !== contentFingerprint)
      return problem(409, "idempotency_conflict", "This key was already used for different content.");
    return publicationResponse(existing);
  }

  const publicationId = randomUUID();
  const sessionHash = createHash("sha256").update(`interview:${session.id}`).digest("hex").slice(0, 24);
  const manifest = input.assets.map((asset) => {
    const id = randomUUID();
    return {
      ...asset,
      id,
      object_path: `${sessionHash}/${publicationId}/${id}/${asset.sha256}`,
    };
  });

  const { data: publication, error } = await supabaseAdmin
    .from("grill_publications")
    .insert({
      id: publicationId,
      interview_id: session.id,
      provider: null,
      provider_session_id: null,
      expected_round_id: input.expected_round_id,
      expected_submission_version: input.expected_submission_version,
      idempotency_key: key,
      content_fingerprint: contentFingerprint,
      schema_version: input.schema_version,
      original_payload: {
        title: input.title,
        provider: input.provider ?? null,
        project: input.project,
        payload: input.payload,
      },
      asset_manifest: manifest,
      status: manifest.length ? "uploading" : "prepared",
    })
    .select("*")
    .single();
  if (error) {
    const { data: raced } = await supabaseAdmin
      .from("grill_publications")
      .select("*")
      .eq("interview_id", session.id)
      .eq("idempotency_key", key)
      .maybeSingle();
    if (!raced) return problem(500, "prepare_failed", "The publication could not be prepared.");
    if (raced.content_fingerprint !== contentFingerprint)
      return problem(409, "idempotency_conflict", "This key was already used for different content.");
    return publicationResponse(raced);
  }
  return publicationResponse(publication);
}

async function preparePublication(request: Request): Promise<Response> {
  const key = request.headers.get("idempotency-key")?.trim();
  if (!key || key.length > 200)
    return problem(400, "missing_idempotency_key", "A valid Idempotency-Key header is required.");
  const checked = validatePublication(await readJson(request));
  if (!checked.success)
    return problem(422, "invalid_payload", "The publication payload is invalid.", checked.error.flatten());
  const input = checked.data;
  const contentFingerprint = fingerprint(input);
  const { data: existing } = await supabaseAdmin
    .from("grill_publications")
    .select("*")
    .eq("provider", input.provider)
    .eq("provider_session_id", input.session_id)
    .eq("idempotency_key", key)
    .maybeSingle();
  if (existing) {
    if (existing.content_fingerprint !== contentFingerprint)
      return problem(409, "idempotency_conflict", "This key was already used for different content.");
    return publicationResponse(existing);
  }
  const publicationId = randomUUID();
  const sessionHash = createHash("sha256").update(`${input.provider}:${input.session_id}`).digest("hex").slice(0, 24);
  const manifest = input.assets.map((asset) => {
    const id = randomUUID();
    return {
      ...asset,
      id,
      // References with identical bytes still need distinct immutable objects and asset rows.
      object_path: `${sessionHash}/${publicationId}/${id}/${asset.sha256}`,
    };
  });
  const { data: publication, error } = await supabaseAdmin
    .from("grill_publications")
    .insert({
      id: publicationId,
      provider: input.provider,
      provider_session_id: input.session_id,
      idempotency_key: key,
      content_fingerprint: contentFingerprint,
      schema_version: input.schema_version,
      original_payload: { title: input.title, project: input.project, payload: input.payload },
      asset_manifest: manifest,
      status: manifest.length ? "uploading" : "prepared",
    })
    .select("*")
    .single();
  if (error) {
    const { data: raced } = await supabaseAdmin
      .from("grill_publications")
      .select("*")
      .eq("provider", input.provider)
      .eq("provider_session_id", input.session_id)
      .eq("idempotency_key", key)
      .maybeSingle();
    if (!raced) return problem(500, "prepare_failed", "The publication could not be prepared.");
    if (raced.content_fingerprint !== contentFingerprint)
      return problem(409, "idempotency_conflict", "This key was already used for different content.");
    return publicationResponse(raced);
  }
  return publicationResponse(publication);
}

/** The hook decodes HTML entities while discovering assets, so the stored markup may still encode them. */
function referenceVariants(reference: string): string[] {
  if (!reference.includes("&")) return [reference];
  return [reference, ...["&amp;", "&#38;", "&#x26;"].map((entity) => reference.split("&").join(entity))];
}

function isDuplicateObject(error: unknown): boolean {
  const detail = error as {
    statusCode?: string | number;
    status?: number;
    code?: string;
    error?: string;
    message?: string;
  };
  return (
    String(detail.statusCode ?? detail.status ?? "") === "409" ||
    detail.code === "KeyAlreadyExists" ||
    detail.code === "ResourceAlreadyExists" ||
    detail.error === "Duplicate" ||
    /already exists/iu.test(detail.message ?? "")
  );
}

async function publicationResponse(publication: Record<string, unknown>): Promise<Response> {
  const targets = [];
  if (publication["status"] !== "committed") {
    for (const item of publication["asset_manifest"] as Array<{ reference: string; object_path: string }>) {
      const { data, error } = await supabaseAdmin.storage
        .from(BUCKET)
        .createSignedUploadUrl(item.object_path, { upsert: false });
      // A retry re-signs immutable object names; an existing object is already durable, so omit its target.
      if (error && isDuplicateObject(error)) continue;
      if (error || !data) return problem(500, "upload_target_failed", "Upload targets could not be created.");
      targets.push({
        reference: item.reference,
        path: item.object_path,
        token: data.token,
        signed_url: data.signedUrl,
      });
    }
  }
  return json({
    publication: {
      id: publication["id"],
      ...(publication["interview_id"] ? { interview_id: publication["interview_id"] } : {}),
      status: publication["status"],
    },
    upload_targets: targets,
  });
}

async function publicationStatus(id: string): Promise<Response> {
  const { data } = await supabaseAdmin
    .from("grill_publications")
    .select(
      "id,status,interview_id,provider,provider_session_id,expected_round_id,expected_submission_version,committed_round_id,created_at,updated_at",
    )
    .eq("id", id)
    .maybeSingle();
  return data ? json({ publication: data }) : problem(404, "publication_not_found", "Publication not found.");
}

function parsePgDetails(raw: string | undefined): unknown {
  if (!raw) return undefined;
  try {
    return JSON.parse(raw);
  } catch {
    return undefined;
  }
}

async function verifyAndRewriteAssets(
  manifest: Array<{
    id: string;
    reference: string;
    object_path: string;
    media_type: string;
    byte_size: number;
    sha256: string;
  }>,
  payload: { questions: Array<{ explanation_html: string }> },
) {
  const verified = [];
  for (const item of manifest) {
    const { data: blob, error } = await supabaseAdmin.storage.from(BUCKET).download(item.object_path);
    if (error || !blob) return { failure: problem(422, "missing_asset", `Missing upload for ${item.reference}.`) };
    if (blob.size !== item.byte_size)
      return { failure: problem(422, "asset_size_mismatch", `Size mismatch for ${item.reference}.`) };
    const bytes = Buffer.from(await blob.arrayBuffer());
    if (!mediaMatches(bytes, item.media_type))
      return { failure: problem(422, "unsupported_asset", `Media type mismatch for ${item.reference}.`) };
    const digest = createHash("sha256").update(bytes).digest("hex");
    if (digest.toLowerCase() !== item.sha256.toLowerCase())
      return { failure: problem(422, "asset_hash_mismatch", `Checksum mismatch for ${item.reference}.`) };
    verified.push({
      id: item.id,
      original_reference: item.reference,
      object_path: item.object_path,
      media_type: item.media_type,
      byte_size: item.byte_size,
      sha256: digest,
    });
  }
  const rewritten = structuredClone(payload);
  const rewrites = [...manifest]
    .sort((left, right) => right.reference.length - left.reference.length)
    .flatMap((item) =>
      referenceVariants(item.reference).map((variant) => ({ variant, target: `/api/v1/assets/${item.id}` })),
    );
  for (const question of rewritten.questions) {
    for (const rewrite of rewrites)
      question.explanation_html = question.explanation_html.split(rewrite.variant).join(rewrite.target);
    if (localAssetReferences(question.explanation_html).length)
      return {
        failure: problem(
          422,
          "unresolved_asset",
          "Local media URLs could not be rewritten. Use literal asset paths in HTML attributes.",
        ),
      };
  }
  return { verified, rewritten };
}

async function commitPublication(request: Request, id: string): Promise<Response> {
  const key = request.headers.get("idempotency-key")?.trim();
  const { data: publication } = await supabaseAdmin.from("grill_publications").select("*").eq("id", id).maybeSingle();
  if (!publication) return problem(404, "publication_not_found", "Publication not found.");
  if (!key || key !== publication.idempotency_key)
    return problem(409, "idempotency_conflict", "The publication key does not match.");
  const requestOrigin = new URL(request.url).origin;

  if (publication.interview_id) {
    return commitPortablePublication(publication, requestOrigin);
  }

  if (publication.status === "committed") return committedResponse(publication, requestOrigin);
  if (!(["prepared", "uploading"] as string[]).includes(publication.status))
    return problem(409, "publication_not_committable", "The publication cannot be committed.");
  const manifest = publication.asset_manifest as Array<{
    id: string;
    reference: string;
    object_path: string;
    media_type: string;
    byte_size: number;
    sha256: string;
  }>;
  const original = publication.original_payload as {
    title?: string;
    project?: { name: string; path: string };
    payload: { questions: Array<{ explanation_html: string }> };
  };
  // Prepared publications from older publishers must pass the same completeness check.
  const checked = validatePublication({
    provider: publication.provider,
    session_id: publication.provider_session_id,
    schema_version: publication.schema_version,
    ...original,
    assets: manifest,
  });
  if (!checked.success)
    return problem(422, "invalid_payload", "The publication payload is invalid.", checked.error.flatten());
  const assetsResult = await verifyAndRewriteAssets(manifest, original.payload);
  if ("failure" in assetsResult) return assetsResult.failure;
  const { data, error } = await supabaseAdmin.rpc("grill_commit_publication", {
    target_publication: publication.id,
    target_title: original.title ?? "",
    rewritten_payload: assetsResult.rewritten,
    assets: assetsResult.verified,
  });
  if (error || !data?.[0]) return problem(500, "commit_failed", "The round could not be committed.");
  return json({
    provider: publication.provider,
    session_id: publication.provider_session_id,
    round_id: data[0].round_id,
    round_number: data[0].round_number,
    url: canonicalSessionUrl(publication.provider, publication.provider_session_id, requestOrigin),
  });
}

async function commitPortablePublication(
  publication: Record<string, unknown>,
  requestOrigin: string,
): Promise<Response> {
  const interviewId = publication["interview_id"] as string;
  if (publication["status"] === "committed") {
    return committedPortableResponse(
      {
        interview_id: interviewId,
        committed_round_id: (publication["committed_round_id"] as string | null) ?? null,
      },
      requestOrigin,
    );
  }
  if (!(["prepared", "uploading"] as string[]).includes(publication["status"] as string))
    return problem(409, "publication_not_committable", "The publication cannot be committed.");

  const manifest = publication["asset_manifest"] as Array<{
    id: string;
    reference: string;
    object_path: string;
    media_type: string;
    byte_size: number;
    sha256: string;
  }>;
  const original = publication["original_payload"] as {
    title?: string;
    provider?: string | null;
    project?: { name: string; path?: string };
    payload: { questions: Array<{ explanation_html: string }> };
  };
  const checked = validatePortablePublication({
    schema_version: publication["schema_version"],
    expected_round_id: publication["expected_round_id"] ?? null,
    expected_submission_version: publication["expected_submission_version"] ?? null,
    ...original,
    assets: manifest,
  });
  if (!checked.success)
    return problem(422, "invalid_payload", "The publication payload is invalid.", checked.error.flatten());
  const assetsResult = await verifyAndRewriteAssets(manifest, original.payload);
  if ("failure" in assetsResult) return assetsResult.failure;

  const { data, error } = await supabaseAdmin.rpc("grill_commit_portable_publication", {
    target_publication: publication["id"],
    target_title: original.title ?? "",
    target_provider: original.provider ?? null,
    rewritten_payload: assetsResult.rewritten,
    assets: assetsResult.verified,
  });
  if (error || !data?.[0]) {
    const message = error?.message ?? "";
    const details = parsePgDetails(error?.details);
    if (message.includes("stale_submission_version"))
      return problem(
        409,
        "stale_submission_version",
        "Newer answers were submitted for this round. Read the latest submission before publishing.",
        details,
      );
    if (message.includes("stale_predecessor"))
      return problem(
        409,
        "stale_predecessor",
        "The interview has already advanced to another round. Inspect the latest round before publishing.",
        details,
      );
    if (message.includes("interview_not_found")) return problem(404, "interview_not_found", "Interview not found.");
    if (message.includes("publication_not_committable"))
      return problem(409, "publication_not_committable", "The publication cannot be committed.");
    return problem(500, "commit_failed", "The round could not be committed.");
  }

  const { data: session } = await supabaseAdmin
    .from("grill_sessions")
    .select("display_provider,provider")
    .eq("id", interviewId)
    .maybeSingle();

  return json({
    interview_id: data[0].interview_id,
    round_id: data[0].round_id,
    round_number: data[0].round_number,
    provider: session?.display_provider ?? session?.provider ?? null,
    url: canonicalInterviewUrl(interviewId, requestOrigin),
  });
}

async function committedPortableResponse(
  publication: { interview_id: string; committed_round_id: string | null },
  requestOrigin: string,
): Promise<Response> {
  const [{ data: round }, { data: session }] = await Promise.all([
    supabaseAdmin
      .from("grill_rounds")
      .select("id,number")
      .eq("id", publication.committed_round_id ?? "")
      .maybeSingle(),
    supabaseAdmin
      .from("grill_sessions")
      .select("display_provider,provider")
      .eq("id", publication.interview_id)
      .maybeSingle(),
  ]);
  return json({
    interview_id: publication.interview_id,
    round_id: round?.id,
    round_number: round?.number,
    provider: session?.display_provider ?? session?.provider ?? null,
    url: canonicalInterviewUrl(publication.interview_id, requestOrigin),
  });
}

async function committedResponse(
  publication: {
    provider: string;
    provider_session_id: string;
    committed_round_id: string | null;
  },
  requestOrigin: string,
): Promise<Response> {
  const { data: round } = await supabaseAdmin
    .from("grill_rounds")
    .select("id,number")
    .eq("id", publication.committed_round_id ?? "")
    .maybeSingle();
  return json({
    provider: publication.provider,
    session_id: publication.provider_session_id,
    round_id: round?.id,
    round_number: round?.number,
    url: canonicalSessionUrl(publication.provider, publication.provider_session_id, requestOrigin),
  });
}

async function saveAnswer(request: Request, roundId: string, questionId: string): Promise<Response> {
  const parsed = answerBody.safeParse(await readJson(request));
  if (!parsed.success) return problem(422, "invalid_answer", "The answer is invalid.");
  // The board autosaves every edit, so this reads only what validation needs rather than the whole round.
  const { data: round } = await supabaseAdmin
    .from("grill_round_answer_options")
    .select("status,payload,session_id")
    .eq("id", roundId)
    .maybeSingle();
  if (!round) return problem(404, "round_not_found", "Round not found.");
  if (round.status !== "active") return problem(409, "stale_round", "Historical rounds are read-only.");
  const question = (
    round.payload as { questions: Array<{ id: string; options: Array<{ letter: string }> }> }
  ).questions.find((item) => item.id === questionId);
  if (questionId !== NOTES_ID && !question) return problem(404, "question_not_found", "Question not found.");
  if (questionId === NOTES_ID && parsed.data.selected_option !== null)
    return problem(422, "invalid_answer", "Round notes cannot select an option.");
  if (parsed.data.selected_option && !question?.options.some((option) => option.letter === parsed.data.selected_option))
    return problem(422, "invalid_answer", "The selected option is unavailable.");
  const empty = !parsed.data.selected_option && !parsed.data.note?.trim();
  let answer = null;
  if (parsed.data.state === "queued" && empty) {
    await supabaseAdmin.from("grill_answer_drafts").delete().eq("round_id", roundId).eq("question_id", questionId);
  } else {
    const { data, error } = await supabaseAdmin
      .from("grill_answer_drafts")
      .upsert(
        {
          round_id: roundId,
          question_id: questionId,
          ...parsed.data,
          // Stored as typed so an echo never trims text mid-edit; the prompt compiler trims instead.
          note: parsed.data.note?.trim() ? parsed.data.note : null,
          queued_at: parsed.data.state === "queued" ? new Date().toISOString() : null,
          updated_at: new Date().toISOString(),
        },
        { onConflict: "round_id,question_id" },
      )
      .select("question_id,selected_option,note,state,updated_at,queued_at")
      .single();
    if (error) return problem(500, "save_failed", "The answer could not be saved.");
    answer = data;
  }
  await touchSession(round.session_id as string);
  return json({ ok: true, state: empty ? "unanswered" : parsed.data.state, answer });
}

async function promptOperation(request: Request, roundId: string, operation: string): Promise<Response> {
  const input = operation === "prompt-preview" ? {} : await readJson(request);
  const proposed = (input as { snapshot_id?: unknown } | undefined)?.snapshot_id;
  if (proposed !== undefined && !z.string().uuid().safeParse(proposed).success)
    return problem(422, "invalid_snapshot", "Snapshot identity must be a UUID.");
  const snapshotId = typeof proposed === "string" ? proposed : randomUUID();
  let result: Awaited<ReturnType<typeof promptForRound>>;
  try {
    result = await promptForRound(roundId);
  } catch (cause) {
    return problem(
      409,
      "diagram_review_unavailable",
      cause instanceof Error ? cause.message : "Diagram review is unavailable. Retry review.",
    );
  }
  if (!result) return problem(404, "round_not_found", "Round not found.");
  if (result.missingImages)
    return problem(409, "diagram_export_required", "A changed diagram needs its saved image. Retry review.");
  if (operation === "prompt-preview") {
    // Freeze reviewed image references before displaying the prompt, including history copies.
    // Note: this copy snapshot is NEVER evidence of submission.
    if (result.images.length) {
      const { data, error } = await supabaseAdmin.rpc("grill_snapshot_diagrams", {
        target_round: roundId,
        target_prompt: result.prompt,
        target_reason: "copy",
        expected_revisions: result.diagramRevisions,
        target_images: result.images,
        target_snapshot: snapshotId,
      });
      if (error || !data?.[0])
        return problem(409, "snapshot_failed", "The diagram changed during review. Retry review.");
    }
    return json({ snapshot_id: snapshotId, prompt: result.prompt, diagram_revisions: result.diagramRevisions });
  }
  if (result.round.status !== "active") return problem(409, "stale_round", "Historical rounds are read-only.");
  const parsed = z
    .object({
      reason: z.enum(["copy", "aboard"]),
      expected_prompt: z.string().max(100_000),
      expected_diagram_revisions: z.record(z.string()).optional(),
    })
    .safeParse(input);
  if (!parsed.success) return problem(422, "invalid_snapshot_reason", "Snapshot reason must be copy or aboard.");
  if (!result.prompt) return problem(422, "empty_prompt", "Answer a question or add notes first.");
  if (parsed.data.expected_prompt !== result.prompt)
    return problem(409, "stale_prompt", "The answers changed. Review the regenerated prompt before continuing.");
  if (
    Object.keys(result.diagramRevisions).length &&
    fingerprint(Object.entries(parsed.data.expected_diagram_revisions ?? {}).sort()) !==
      fingerprint(Object.entries(result.diagramRevisions).sort())
  )
    return problem(409, "stale_diagrams", "The drawings changed. Review them again before continuing.");
  const { data, error } = await supabaseAdmin.rpc("grill_snapshot_diagrams", {
    target_round: roundId,
    target_prompt: result.prompt,
    target_reason: parsed.data.reason,
    expected_revisions: result.diagramRevisions,
    target_images: result.images,
    target_snapshot: snapshotId,
  });
  if (error || !data?.[0])
    return problem(
      409,
      "snapshot_failed",
      "The diagram changed or the prompt snapshot could not be created. Review again and retry.",
    );
  await touchSession(result.round.session_id as string);
  return json({ snapshot: data[0] });
}

async function createDelivery(snapshotId: string, request: Request): Promise<Response> {
  const parsed = z.object({ delivery_id: z.string().uuid().optional() }).safeParse(await readJson(request));
  if (!parsed.success) return problem(422, "invalid_delivery", "Invalid delivery identity.");
  const deliveryId = parsed.data.delivery_id ?? randomUUID();
  const { data: snapshot } = await supabaseAdmin
    .from("grill_prompt_snapshots")
    .select(
      "id,reason,round_id,grill_rounds!inner(session_id,status,grill_sessions!inner(provider,provider_session_id))",
    )
    .eq("id", snapshotId)
    .maybeSingle();
  if (!snapshot) return problem(404, "snapshot_not_found", "Prompt snapshot not found.");
  const round = snapshot.grill_rounds as unknown as {
    session_id: string;
    status: string;
    grill_sessions: { provider: string | null; provider_session_id: string | null };
  };
  if (round.status !== "active") return problem(409, "stale_round", "Historical rounds cannot create deliveries.");
  if (!round.grill_sessions.provider || !round.grill_sessions.provider_session_id)
    return problem(409, "aboard_unavailable", "Portable interviews do not use the legacy terminal relay.");
  const cutoff = new Date(Date.now() - 15_000).toISOString();
  const { data: presence } = await supabaseAdmin
    .from("grill_aboard_presence")
    .select("instance_id")
    .eq("provider", round.grill_sessions.provider)
    .eq("provider_session_id", round.grill_sessions.provider_session_id)
    .gte("last_heartbeat_at", cutoff)
    .limit(1)
    .maybeSingle();
  if (!presence) return problem(409, "aboard_unavailable", "The answer relay is not connected to this exact session.");
  // A gesture owns a delivery identity; retries reuse it, deliberate resends get a new identity.
  const { data: existing } = await supabaseAdmin
    .from("grill_deliveries")
    .select("*")
    .eq("id", deliveryId)
    .eq("prompt_snapshot_id", snapshotId)
    .maybeSingle();
  if (existing) return json({ delivery: existing });
  const { data, error } = await supabaseAdmin
    .from("grill_deliveries")
    .insert({
      id: deliveryId,
      prompt_snapshot_id: snapshotId,
      provider: round.grill_sessions.provider,
      provider_session_id: round.grill_sessions.provider_session_id,
    })
    .select("*")
    .single();
  if (error) {
    const { data: raced } = await supabaseAdmin
      .from("grill_deliveries")
      .select("*")
      .eq("id", deliveryId)
      .eq("prompt_snapshot_id", snapshotId)
      .maybeSingle();
    if (raced) return json({ delivery: raced });
    const { data: active } = await supabaseAdmin
      .from("grill_deliveries")
      .select("*")
      .eq("prompt_snapshot_id", snapshotId)
      .in("status", ["pending", "claimed"])
      .maybeSingle();
    return active ? json({ delivery: active }) : problem(500, "delivery_failed", "The delivery could not be created.");
  }
  await touchSession(round.session_id);
  return json({ delivery: data }, 201);
}

async function deliveryStatus(id: string): Promise<Response> {
  const { data } = await supabaseAdmin
    .from("grill_deliveries")
    .select("id,status,failure_message")
    .eq("id", id)
    .maybeSingle();
  return data ? json({ delivery: data }) : problem(404, "delivery_not_found", "Delivery not found.");
}

async function syncAboard(request: Request, piRelay = false): Promise<Response> {
  const parsed = syncBody.safeParse(await readJson(request));
  if (!parsed.success)
    return problem(422, "invalid_sync", "The Aboard sync payload is invalid.", parsed.error.flatten());
  const input = parsed.data;
  if (
    piRelay &&
    input.sessions.some(
      (session) => session.provider !== "pi" || !session.active_round_id || session.accepting === undefined,
    )
  )
    return problem(422, "invalid_sync", "Pi presence requires the exact active round and acceptance state.");
  const { data, error } = await supabaseAdmin.rpc("grill_sync", {
    target_input: input,
    target_native_pi: piRelay,
  });
  if (error) return problem(503, "relay_unavailable", "Cloud answers could not be synchronized. Retrying shortly.");
  return json(data);
}
