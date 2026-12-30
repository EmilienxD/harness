import { createFileRoute } from "@tanstack/react-router";
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Check,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  Folder,
  LoaderCircle,
  Lock,
  PanelLeft,
  RefreshCw,
  Send,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import type { HLJSApi } from "highlight.js";
import { AuthoredDiagrams } from "@/components/authored-diagrams";
import { discoverDiagrams, type DiagramTarget } from "@/lib/diagram-discovery";
import { extractAuthoredDiagrams } from "@/lib/grill-diagrams";
import { DiagramSceneStore } from "@/lib/diagram-scene";
import { NOTES_ID, type AnswerDraft, type GrillQuestion } from "@/lib/grill-contract";
import { resolveProviderDisplay } from "@/lib/grill-providers";
import {
  ignoresShortcuts,
  leaveTextEntry,
  shortcutLetter,
  matchesShortcut,
  shortcutLabel,
  SHORTCUTS,
  useShortcuts,
} from "@/lib/keyboard-shortcuts";

export const Route = createFileRoute("/")({ component: GrillBoard });

type SessionSummary = {
  id: string;
  provider: string | null;
  provider_session_id: string | null;
  display_provider?: string | null;
  display_title: string | null;
  project_name: string | null;
  project_path: string | null;
  last_activity_at: string;
  finished_at: string | null;
  expires_at: string | null;
  active_round_id: string | null;
  active_round_number: number | null;
  answered_count: number;
  question_count: number;
  active_submission_id?: string | null;
  active_submission_version?: number;
  active_submitted_at?: string | null;
  aboard: { workspace_name: string | null; workspace_path: string | null } | null;
};
type RoundSummary = {
  id: string;
  number: number;
  status: "active" | "superseded";
  created_at: string;
  latest_submission_id?: string | null;
  latest_submission_version?: number;
  latest_submitted_at?: string | null;
};
type Answer = AnswerDraft & { updated_at: string; queued_at: string | null };
type AnswerBody = { selected_option: string | null; note: string | null };
type SaveAnswer = (roundId: string, questionId: string, body: AnswerBody, keepalive: boolean) => Promise<void>;
type SaveState = "saving" | "saved";
type ReportSave = (key: string, state: SaveState | null) => void;
type Round = {
  id: string;
  session_id: string;
  number: number;
  status: "active" | "superseded";
  payload: { questions: GrillQuestion[] };
  answers: Answer[];
  prompt_snapshots: Array<{ reason: "copy" | "aboard"; grill_deliveries: Array<{ status: string }> }>;
  latest_submission_id?: string | null;
  latest_submission_version?: number;
  latest_submitted_at?: string | null;
};
type SessionDetail = {
  session: SessionSummary;
  rounds: RoundSummary[];
  aboard: {
    workspace_name: string | null;
    workspace_path: string | null;
    last_heartbeat_at: string;
  } | null;
};
type BoardSelection =
  | { kind: "interview"; id: string; key: string; url: string }
  | { kind: "legacy"; provider: string; sessionId: string; key: string; url: string };

type BoardRevision = { content: string; presence: string };

class ApiError extends Error {
  public constructor(
    message: string,
    public readonly code: string,
    public readonly status = 0,
  ) {
    super(message);
  }
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1/${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  let body = {} as { error?: { message?: string; code?: string } } & T;
  try {
    body = (await response.json()) as { error?: { message?: string; code?: string } } & T;
  } catch {
    if (!response.ok) throw new ApiError("Request failed", "request_failed", response.status);
  }
  if (!response.ok)
    throw new ApiError(body.error?.message ?? "Request failed", body.error?.code ?? "request_failed", response.status);
  return body;
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/iu;

function selectionForSummary(session: SessionSummary): BoardSelection {
  if (session.provider && session.provider_session_id) {
    const legacyKey = `${session.provider}:${session.provider_session_id}`;
    return {
      kind: "legacy",
      provider: session.provider,
      sessionId: session.provider_session_id,
      key: legacyKey,
      url: `/?session=${encodeURIComponent(legacyKey)}`,
    };
  }
  return {
    kind: "interview",
    id: session.id,
    key: `interview:${session.id}`,
    url: `/?interview=${encodeURIComponent(session.id)}`,
  };
}

function requestedSelection(): BoardSelection | null {
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(window.location.search);
  const interview = params.get("interview")?.trim();
  if (interview) {
    return {
      kind: "interview",
      id: interview,
      key: `interview:${interview}`,
      url: `/?interview=${encodeURIComponent(interview)}`,
    };
  }
  const session = params.get("session")?.trim();
  if (!session) return null;
  if (UUID_RE.test(session)) {
    return {
      kind: "interview",
      id: session,
      key: `interview:${session}`,
      url: `/?interview=${encodeURIComponent(session)}`,
    };
  }
  const separator = session.indexOf(":");
  if (separator < 1) return null;
  return {
    kind: "legacy",
    provider: session.slice(0, separator),
    sessionId: session.slice(separator + 1),
    key: session,
    url: `/?session=${encodeURIComponent(session)}`,
  };
}

function selectionMatchesSummary(selected: BoardSelection | null, session: SessionSummary): boolean {
  if (!selected) return false;
  if (selected.kind === "interview") return selected.id === session.id;
  return selected.provider === session.provider && selected.sessionId === session.provider_session_id;
}

/** A two-second in-place checkmark, shared by every action that confirms without a message. */
function useConfirmation(): [boolean, () => void] {
  const [confirmed, setConfirmed] = useState(false);
  const timer = useRef<number>(undefined);
  // The timer has to outlive re-renders, so only unmounting cancels it.
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const confirm = useCallback(() => {
    setConfirmed(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setConfirmed(false), 2_000);
  }, []);
  return [confirmed, confirm];
}

/** Start the clipboard write during the user gesture, including on Safari. */
function copyText(text: string): Promise<void> {
  const copy = navigator.clipboard.writeText(text);
  // Browser clipboard errors are long and technical, such as Safari's NotAllowedError.
  return copy.catch(() => {
    throw new Error("Copy failed. Try again.");
  });
}

function sessionProvider(session: Pick<SessionSummary, "provider" | "display_provider">): string | null {
  return session.display_provider ?? session.provider ?? null;
}

function ProviderTag({ provider }: { provider: string | null | undefined }) {
  const display = resolveProviderDisplay(provider);
  return (
    <span className="provider-tag">
      <img src={display.icon} alt="" />
      {display.name}
    </span>
  );
}

function SessionIdBadge({ sessionId, onError }: { sessionId: string; onError: (message: string) => void }) {
  const [copied, confirmCopy] = useConfirmation();
  return (
    <button
      type="button"
      className="session-id-badge"
      title={`Copy session ID: ${sessionId}`}
      aria-label={`Copy session ID: ${sessionId}`}
      onClick={() => {
        void copyText(sessionId)
          .then(confirmCopy)
          .catch((cause: Error) => onError(cause.message));
      }}
    >
      {copied ? <Check size={13} aria-hidden="true" /> : <CopyIcon size={13} />}
      <span className="session-id-badge__value">{sessionId}</span>
      <span className="visually-hidden" role="status">
        {copied ? "Session ID copied" : ""}
      </span>
    </button>
  );
}

/** A labelled icon stands alone for its provider; an unlabelled one decorates a title that already names it. */
function ProviderIcon({ provider, labelled = false }: { provider: string | null | undefined; labelled?: boolean }) {
  const display = resolveProviderDisplay(provider);
  return <img src={display.icon} alt={labelled ? display.name : ""} title={labelled ? display.name : undefined} />;
}

function sessionTitle(session: SessionSummary): string {
  if (session.display_title) return session.display_title;
  const display = resolveProviderDisplay(sessionProvider(session));
  return display.id ? `${display.name} session` : "Grill interview";
}

function preferredSession(sessions: SessionSummary[]): SessionSummary | undefined {
  return sessions.find((session) => !session.finished_at) ?? sessions[0];
}

function daysUntilPurge(session: SessionSummary): number {
  return session.expires_at ? Math.max(0, Math.ceil((Date.parse(session.expires_at) - Date.now()) / 86_400_000)) : 0;
}

function SessionRailSection({
  title,
  sessions,
  selected,
  onChoose,
  onFinish,
  onRestore,
  onDelete,
}: {
  title: string;
  sessions: SessionSummary[];
  selected: BoardSelection | null;
  onChoose: (session: SessionSummary) => void;
  onFinish: (session: SessionSummary) => void;
  onRestore: (session: SessionSummary) => void;
  onDelete: (session: SessionSummary) => void;
}) {
  return (
    <section className="rail__section" aria-label={`${title} sessions`}>
      <h2 className="rail__title">
        {title} <span>{sessions.length}</span>
      </h2>
      {sessions.map((session) => (
        <div
          key={session.id}
          className={`session-row ${selectionMatchesSummary(selected, session) ? "is-selected" : ""} ${session.finished_at ? "is-finished" : ""}`}
        >
          <button className="session-row__select" onClick={() => onChoose(session)}>
            <span className="session-row__title">
              <ProviderIcon provider={sessionProvider(session)} />
              <b title={sessionTitle(session)}>{sessionTitle(session)}</b>
            </span>
            <span
              className={`session-row__project ${session.project_name ? "" : "is-unknown"}`}
              title={session.project_path ?? session.project_name ?? "Unknown project"}
            >
              <Folder size={13} aria-hidden="true" />
              <strong>{session.project_name ?? "Unknown project"}</strong>
              {session.project_path ? (
                <span className="session-row__path" dir="rtl">
                  <bdi dir="ltr">{session.project_path}</bdi>
                </span>
              ) : null}
            </span>
            <span className="session-row__summary">
              <span>Round {session.active_round_number ?? "—"}</span>
              <span aria-hidden="true">•</span>
              <span>
                {session.answered_count}/{session.question_count} answered
              </span>
              {(session.active_submission_version ?? 0) > 0 && (
                <>
                  <span aria-hidden="true">•</span>
                  <em>Submitted v{session.active_submission_version}</em>
                </>
              )}
            </span>
            {session.finished_at && (
              <span className="session-row__retention">Deletes in {daysUntilPurge(session)} days</span>
            )}
          </button>
          <div className="session-row__actions">
            {session.finished_at ? (
              <button
                type="button"
                aria-label={`Restore ${sessionTitle(session)}`}
                title="Restore session"
                onClick={() => onRestore(session)}
              >
                <Undo2 size={15} />
              </button>
            ) : (
              <button
                type="button"
                aria-label={`Finish ${sessionTitle(session)}`}
                title="Finish session"
                onClick={() => onFinish(session)}
              >
                <CheckCheck size={15} />
              </button>
            )}
            <button
              type="button"
              className="is-danger"
              aria-label={`Delete ${sessionTitle(session)}`}
              title="Delete session"
              onClick={() => onDelete(session)}
            >
              <Trash2 size={15} />
            </button>
          </div>
        </div>
      ))}
    </section>
  );
}

function CopyIcon({ size = 17 }: { size?: number }) {
  return (
    <svg viewBox="0 0 460 460" width={size} height={size} fill="currentColor" aria-hidden="true" focusable="false">
      <path d="M425.934,0H171.662c-18.122,0-32.864,14.743-32.864,32.864v77.134h30V32.864c0-1.579,1.285-2.864,2.864-2.864h254.272c1.579,0,2.864,1.285,2.864,2.864v254.272c0,1.58-1.285,2.865-2.864,2.865h-74.729v30h74.729c18.121,0,32.864-14.743,32.864-32.865V32.864C458.797,14.743,444.055,0,425.934,0z" />
      <path d="M288.339,139.998H34.068c-18.122,0-32.865,14.743-32.865,32.865v254.272C1.204,445.257,15.946,460,34.068,460h254.272c18.122,0,32.865-14.743,32.865-32.864V172.863C321.206,154.741,306.461,139.998,288.339,139.998z M288.341,430H34.068c-1.58,0-2.865-1.285-2.865-2.864V172.863c0-1.58,1.285-2.865,2.865-2.865h254.272c1.58,0,2.865,1.285,2.865,2.865v254.273h0.001C291.206,428.715,289.92,430,288.341,430z" />
    </svg>
  );
}

function GrillBoard() {
  const [authorized, setAuthorized] = useState<boolean | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [selected, setSelected] = useState<BoardSelection | null>(requestedSelection);
  const [detail, setDetail] = useState<SessionDetail | null>(null);
  const [rounds, setRounds] = useState<Round[]>([]);
  const [review, setReview] = useState<{
    roundId: string;
    snapshotId: string;
    prompt: string;
    diagramRevisions: Record<string, string>;
  } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SessionSummary | null>(null);
  const [finishTarget, setFinishTarget] = useState<SessionSummary | null>(null);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [displayedRoundId, setDisplayedRoundId] = useState<string | null>(null);
  const [railOpen, setRailOpen] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [error, setError] = useState("");
  // Each question card reports its own save progress; the page shows them as one badge.
  const [saveStates, setSaveStates] = useState<ReadonlyMap<string, SaveState>>(new Map());
  const shortcuts = useShortcuts();
  const cache = useRef(new Map<string, Round>());
  const page = useRef<HTMLElement>(null);
  const activeRound = useRef<HTMLDivElement>(null);
  const roundElements = useRef(new Map<string, HTMLDivElement>());
  const scrolledActiveRound = useRef<{ session: string; roundId: string | null } | null>(null);
  // Answer saves bump the generation when they start and finish, so polls can detect answers read before them.
  const writes = useRef({ pending: 0, generation: 0 });
  // Identity changes immediately on navigation, before an old request can publish its result.
  const selection = useRef<{ target: BoardSelection | null }>({ target: selected });
  const loadingSelection = useRef<typeof selection.current | null>(null);
  const loadedSelection = useRef<typeof selection.current | null>(null);
  const sessionListRequest = useRef(0);
  const sessionList = useRef(sessions);
  const deleting = useRef(new Set<string>());
  const revision = useRef<BoardRevision | null>(null);

  useEffect(() => {
    setRailOpen(window.matchMedia("(min-width: 901px)").matches);
  }, []);

  const selectSession = useCallback((target: BoardSelection | null) => {
    if (selection.current.target?.key === target?.key) return;
    selection.current = { target };
    setSelected(target);
    setDetail(null);
    setRounds([]);
    setDisplayedRoundId(null);
    setReview(null);
    setError("");
    setSwitching(Boolean(target));
    window.history.replaceState(null, "", target ? target.url : "/");
  }, []);

  const loadSessions = useCallback(async () => {
    const request = ++sessionListRequest.current;
    try {
      const result = await api<{ sessions: SessionSummary[] }>("sessions");
      if (request !== sessionListRequest.current) return false;
      setAuthorized(true);
      sessionList.current = result.sessions;
      setSessions(result.sessions);
      setError("");
      const first = preferredSession(result.sessions);
      if (!selection.current.target && first) selectSession(selectionForSummary(first));
      return true;
    } catch (cause) {
      if (request !== sessionListRequest.current) return false;
      if ((cause as ApiError).code === "unauthorized") setAuthorized(false);
      else setError((cause as Error).message);
      return false;
    }
  }, [selectSession]);

  const loadSelected = useCallback(async () => {
    const current = selection.current;
    const target = current.target;
    if (!target || deleting.current.has(target.key)) return true;
    if (loadingSelection.current === current) return false;
    loadingSelection.current = current;
    const isCurrent = () => selection.current === current && !deleting.current.has(target.key);
    try {
      const endpoint =
        target.kind === "interview"
          ? `interviews/${encodeURIComponent(target.id)}`
          : `sessions/${encodeURIComponent(target.provider)}/${encodeURIComponent(target.sessionId)}`;
      const next = await api<SessionDetail>(endpoint);
      if (!isCurrent()) return false;
      const generation = writes.current.generation;
      const loaded: Round[] = [];
      // Superseded rounds are frozen, so only refetch the round that can still change.
      for (const summary of next.rounds) {
        const cached = cache.current.get(summary.id);
        if (cached && summary.status === "superseded" && cached.status === "superseded") {
          loaded.push(cached);
          continue;
        }
        // Authored content is immutable even while answers and submission state change.
        const { round } = await api<{ round: Round }>(`rounds/${summary.id}`, {
          headers: cached ? { "X-Grill-Content": "cached" } : {},
        });
        if (!isCurrent()) return false;
        const merged = cached ? { ...cached, ...round } : round;
        cache.current.set(summary.id, merged);
        loaded.push(merged);
      }
      if (!isCurrent()) return false;
      // Publish the detail and its questions together, only for the current selection.
      setDetail(next);
      const overlapped = writes.current.pending > 0 || writes.current.generation !== generation;
      setRounds((rounds) =>
        overlapped ? loaded.map((round) => rounds.find((item) => item.id === round.id) ?? round) : loaded,
      );
      if (!overlapped) loadedSelection.current = current;
      return !overlapped;
    } catch (cause) {
      if (isCurrent()) setError((cause as Error).message);
      return false;
    } finally {
      if (loadingSelection.current === current) loadingSelection.current = null;
      if (isCurrent()) setSwitching(false);
    }
  }, []);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);
  useEffect(() => {
    if (authorized) void loadSelected();
  }, [authorized, loadSelected, selected]);
  useEffect(() => {
    if (!authorized) return;
    let live = true;
    let timer: number | undefined;
    let checking = false;
    let failures = 0;
    const poll = async () => {
      if (!live || document.hidden || checking) return;
      checking = true;
      try {
        const next = await api<BoardRevision>("changes");
        if (!live || document.hidden) return;
        const previous = revision.current;
        const changed = !previous || next.content !== previous.content || next.presence !== previous.presence;
        // A failed navigation must retry even when the database has not changed.
        if (changed || (selection.current.target && loadedSelection.current !== selection.current)) {
          const listed = !changed || (await loadSessions());
          if (!live || document.hidden) return;
          const loaded = listed && (await loadSelected());
          if (loaded) {
            revision.current = next;
            failures = 0;
          } else failures += 1;
        } else {
          setError("");
          failures = 0;
        }
      } catch (cause) {
        if (!live) return;
        if ((cause as ApiError).code === "unauthorized") setAuthorized(false);
        else setError((cause as Error).message);
        failures += 1;
      } finally {
        checking = false;
        // One constant-size database response per two seconds; no reads while hidden.
        if (live && !document.hidden)
          timer = window.setTimeout(() => void poll(), Math.min(30_000, 2_000 * 2 ** failures));
      }
    };
    const wake = () => {
      window.clearTimeout(timer);
      if (!document.hidden) void poll();
    };
    timer = window.setTimeout(() => void poll(), 2_000);
    document.addEventListener("visibilitychange", wake);
    return () => {
      live = false;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [authorized, loadSessions, loadSelected]);

  useLayoutEffect(() => {
    if (!selected || rounds.length === 0) return;
    const scroller = page.current;
    if (!scroller) return;
    const active = rounds.find((round) => round.status === "active") ?? rounds.at(-1);
    const previous = scrolledActiveRound.current;
    if (previous?.session === selected.key && previous.roundId === (active?.id ?? null)) return;
    const target = activeRound.current;
    if (target) {
      const targetTop = target.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop;
      scroller.scrollTop = Math.max(0, targetTop - 24);
    } else {
      scroller.scrollTop = scroller.scrollHeight;
    }
    setDisplayedRoundId(active?.id ?? null);
    scrolledActiveRound.current = { session: selected.key, roundId: active?.id ?? null };
  }, [rounds, selected]);

  useEffect(() => {
    const scroller = page.current;
    if (!scroller || rounds.length === 0) return;
    let frame = 0;
    const updateDisplayedRound = () => {
      window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(() => {
        const anchor = scroller.getBoundingClientRect().top + 24;
        let closest: { id: string; distance: number } | null = null;
        for (const round of rounds) {
          const element = roundElements.current.get(round.id);
          if (!element) continue;
          const distance = Math.abs(element.getBoundingClientRect().top - anchor);
          if (!closest || distance < closest.distance) closest = { id: round.id, distance };
        }
        if (closest) setDisplayedRoundId(closest.id);
      });
    };
    updateDisplayedRound();
    scroller.addEventListener("scroll", updateDisplayedRound, { passive: true });
    return () => {
      window.cancelAnimationFrame(frame);
      scroller.removeEventListener("scroll", updateDisplayedRound);
    };
  }, [rounds]);

  const scrollToRound = useCallback((id: string) => {
    const scroller = page.current;
    const target = roundElements.current.get(id);
    if (!scroller || !target) return;
    setDisplayedRoundId(id);
    const targetTop = target.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop;
    scroller.scrollTo({ top: Math.max(0, targetTop - 24), behavior: "auto" });
  }, []);

  const chooseSession = useCallback(
    (session: SessionSummary) => {
      if (!window.matchMedia("(min-width: 901px)").matches) setRailOpen(false);
      selectSession(selectionForSummary(session));
    },
    [selectSession],
  );

  useEffect(() => {
    window.addEventListener("keydown", leaveTextEntry, true);
    return () => window.removeEventListener("keydown", leaveTextEntry, true);
  }, []);

  useEffect(() => {
    if (!shortcuts.enabled) return;
    const handleShortcut = (event: KeyboardEvent) => {
      if (ignoresShortcuts(event) || deleteTarget || finishTarget || review || shortcutsOpen) return;
      if (matchesShortcut(event, "help")) {
        event.preventDefault();
        setShortcutsOpen(true);
        return;
      }
      if (matchesShortcut(event, "toggleSessions")) {
        event.preventDefault();
        setRailOpen((current) => !current);
        return;
      }
      const scroll = matchesShortcut(event, "scrollUp") ? -1 : matchesShortcut(event, "scrollDown") ? 1 : 0;
      if (scroll) {
        // The board scrolls inside the page element, so native arrow keys either miss it or
        // move a focused radio group; the page scrolls whatever holds focus instead.
        event.preventDefault();
        page.current?.scrollBy({ top: scroll * ARROW_SCROLL_STEP, behavior: "instant" });
        return;
      }
      if (matchesShortcut(event, "closeOverlay") && railOpen && !window.matchMedia("(min-width: 901px)").matches) {
        event.preventDefault();
        setRailOpen(false);
        return;
      }
      const direction = matchesShortcut(event, "previousRound") ? -1 : matchesShortcut(event, "nextRound") ? 1 : 0;
      if (!direction || rounds.length === 0) return;
      event.preventDefault();
      const ordered = [...rounds].sort((left, right) => left.number - right.number);
      const fallback = ordered.findIndex((round) => round.status === "active");
      const current = ordered.findIndex((round) => round.id === displayedRoundId);
      const origin = current >= 0 ? current : fallback >= 0 ? fallback : ordered.length - 1;
      const target = Math.min(ordered.length - 1, Math.max(0, origin + direction));
      const round = ordered[target];
      if (round) scrollToRound(round.id);
    };
    window.addEventListener("keydown", handleShortcut, true);
    return () => window.removeEventListener("keydown", handleShortcut, true);
  }, [
    deleteTarget,
    displayedRoundId,
    finishTarget,
    railOpen,
    review,
    rounds,
    scrollToRound,
    shortcuts.enabled,
    shortcutsOpen,
  ]);

  const closeReview = useCallback(() => setReview(null), []);

  const setFinished = useCallback(
    async (session: SessionSummary, finished: boolean) => {
      const endpoint =
        session.provider && session.provider_session_id
          ? `sessions/${encodeURIComponent(session.provider)}/${encodeURIComponent(session.provider_session_id)}/${finished ? "finish" : "restore"}`
          : `interviews/${encodeURIComponent(session.id)}/${finished ? "finish" : "restore"}`;
      await api(endpoint, {
        method: "POST",
        body: "{}",
      });
      await Promise.all([loadSessions(), loadSelected()]);
    },
    [loadSelected, loadSessions],
  );

  const restoreSession = useCallback(
    (session: SessionSummary) => void setFinished(session, false).catch((cause) => setError((cause as Error).message)),
    [setFinished],
  );

  const deleteSession = useCallback(
    async (session: SessionSummary) => {
      const targetSelection = selectionForSummary(session);
      const deletingKeys = [targetSelection.key, `interview:${session.id}`];
      for (const k of deletingKeys) deleting.current.add(k);
      try {
        const endpoint =
          session.provider && session.provider_session_id
            ? `sessions/${encodeURIComponent(session.provider)}/${encodeURIComponent(session.provider_session_id)}`
            : `interviews/${encodeURIComponent(session.id)}`;
        await api(endpoint, {
          method: "DELETE",
        });
        // A list fetched before the delete must not restore the deleted session afterward.
        sessionListRequest.current += 1;
        const remaining = sessionList.current.filter((item) => item.id !== session.id);
        sessionList.current = remaining;
        setSessions(remaining);
        cache.current.clear();
        setError("");
        if (selectionMatchesSummary(selection.current.target, session)) {
          const next = preferredSession(remaining);
          selectSession(next ? selectionForSummary(next) : null);
        }
      } finally {
        for (const k of deletingKeys) deleting.current.delete(k);
      }
    },
    [selectSession],
  );

  const reloadRound = useCallback(async (id: string) => {
    const cached = cache.current.get(id);
    const { round } = await api<{ round: Round }>(`rounds/${id}`, {
      headers: cached ? { "X-Grill-Content": "cached" } : {},
    });
    const merged = cached ? { ...cached, ...round } : round;
    cache.current.set(id, merged);
    setRounds((current) => current.map((item) => (item.id === id ? merged : item)));
  }, []);

  const saveAnswer = useCallback<SaveAnswer>(async (roundId, questionId, body, keepalive) => {
    writes.current.pending += 1;
    writes.current.generation += 1;
    try {
      const { answer } = await api<{ answer: Answer | null }>(`rounds/${roundId}/answers/${questionId}`, {
        method: "PUT",
        body: JSON.stringify({ ...body, state: "queued" }),
        keepalive,
      });
      const merge = (round: Round): Round => ({
        ...round,
        answers: [...round.answers.filter((item) => item.question_id !== questionId), ...(answer ? [answer] : [])],
      });
      const cached = cache.current.get(roundId);
      if (cached) cache.current.set(roundId, merge(cached));
      setRounds((current) => current.map((item) => (item.id === roundId ? merge(item) : item)));
    } finally {
      writes.current.pending -= 1;
      writes.current.generation += 1;
    }
  }, []);

  const reportSave = useCallback<ReportSave>((key, state) => {
    setSaveStates((current) => {
      if ((current.get(key) ?? null) === state) return current;
      const next = new Map(current);
      if (state) next.set(key, state);
      else next.delete(key);
      return next;
    });
  }, []);

  // The board's error banner is not on screen yet, so a failed first load reports here instead.
  if (authorized === null)
    return (
      <div className="center" role={error ? "alert" : undefined}>
        {error || (
          <>
            <LoaderCircle className="spin" size={18} /> Loading board…
          </>
        )}
      </div>
    );
  if (!authorized)
    return (
      <CodeGate
        failure={error}
        onSuccess={async () => {
          await loadSessions();
        }}
      />
    );

  const saveState = [...saveStates.values()].includes("saving") ? "saving" : saveStates.size ? "saved" : null;
  const reviewed = review && rounds.find((item) => item.id === review.roundId);
  const activeSessions = sessions.filter((session) => !session.finished_at);
  const finishedSessions = sessions.filter((session) => Boolean(session.finished_at));
  const orderedRounds = [...rounds].sort((left, right) => left.number - right.number);
  // One divider marks where frozen history ends and the current round begins.
  const currentRoundStart = orderedRounds.findIndex((item) => item.status === "active");
  return (
    <>
      <div
        className={`shell ${railOpen ? "is-open" : ""}`}
        inert={deleteTarget || finishTarget || shortcutsOpen ? true : undefined}
      >
        <aside className="rail">
          <div className="rail__brand">
            <button
              className="icon-button rail-toggle"
              aria-label="Hide sessions"
              aria-keyshortcuts={shortcuts.aria("toggleSessions")}
              aria-expanded={true}
              title={shortcuts.title("Hide sessions", "toggleSessions")}
              onClick={() => setRailOpen(false)}
            >
              <PanelLeft size={17} />
            </button>
            <span className="brand">
              <span className="brand__mark" aria-hidden="true">
                <img src="/logo.svg" alt="" />
              </span>
              <span className="brand__name">Grill-Me</span>
            </span>
          </div>
          <nav className="rail__list" aria-label="Sessions">
            <SessionRailSection
              title="Active"
              sessions={activeSessions}
              selected={selected}
              onChoose={chooseSession}
              onFinish={setFinishTarget}
              onRestore={restoreSession}
              onDelete={setDeleteTarget}
            />
            {finishedSessions.length > 0 && (
              <SessionRailSection
                title="Finished"
                sessions={finishedSessions}
                selected={selected}
                onChoose={chooseSession}
                onFinish={setFinishTarget}
                onRestore={restoreSession}
                onDelete={setDeleteTarget}
              />
            )}
          </nav>
          {shortcuts.enabled && (
            <button
              type="button"
              className="rail__shortcuts"
              aria-keyshortcuts={shortcuts.aria("help")}
              onClick={() => setShortcutsOpen(true)}
            >
              <CircleHelp size={15} /> Keyboard shortcuts <kbd>{shortcutLabel("help")}</kbd>
            </button>
          )}
        </aside>
        <button className="scrim" aria-label="Close sessions" onClick={() => setRailOpen(false)} />
        <div className="content">
          <div className="content__badges">
            {!railOpen && (
              <button
                className="icon-button rail-toggle"
                aria-label="Show sessions"
                aria-keyshortcuts={shortcuts.aria("toggleSessions")}
                aria-expanded={false}
                title={shortcuts.title("Show sessions", "toggleSessions")}
                onClick={() => setRailOpen(true)}
              >
                <PanelLeft size={17} />
              </button>
            )}
            {detail && !switching && (
              <SessionIdBadge
                key={detail.session.provider_session_id ?? detail.session.id}
                sessionId={detail.session.provider_session_id ?? detail.session.id}
                onError={setError}
              />
            )}
            <div className="save-badge" role="status">
              {saveState && (
                <span key={saveState} className={`save-badge__pill is-${saveState}`}>
                  {saveState === "saving" ? (
                    <>
                      <LoaderCircle className="spin" size={13} /> Saving…
                    </>
                  ) : (
                    <>
                      <Check size={13} /> Saved
                    </>
                  )}
                </span>
              )}
            </div>
          </div>
          <main ref={page} className={railOpen ? "page" : "page is-rail-closed"}>
            <div className="page__inner">
              {error && (
                <div className="banner">
                  {error}
                  <button aria-label="Dismiss" onClick={() => setError("")}>
                    <X size={16} />
                  </button>
                </div>
              )}
              {switching || (selected && !detail) ? (
                <div className="loading">
                  <LoaderCircle className="spin" size={22} />
                </div>
              ) : !detail || rounds.length === 0 ? (
                <div className="empty">
                  <h2>No grill session selected</h2>
                </div>
              ) : (
                <>
                  <div className={reviewed ? "rounds is-behind" : "rounds"} inert={reviewed ? true : undefined}>
                    {orderedRounds.map((item, index) => (
                      <div key={item.id}>
                        {index > 0 && index === currentRoundStart && (
                          <div className="round-split">
                            <span className="round-split__label">
                              <Lock size={13} aria-hidden="true" /> Read only
                            </span>
                            <span className="round-split__line" />
                          </div>
                        )}
                        <div
                          ref={(element) => {
                            if (element) roundElements.current.set(item.id, element);
                            else roundElements.current.delete(item.id);
                            if (item.status === "active") activeRound.current = element;
                          }}
                          className={item.status === "active" ? "round-card is-active" : "round-card"}
                        >
                          <Questionnaire
                            round={item}
                            shortcutActive={
                              shortcuts.enabled &&
                              item.id === displayedRoundId &&
                              !reviewed &&
                              !shortcutsOpen &&
                              !deleteTarget &&
                              !finishTarget
                            }
                            onSave={saveAnswer}
                            onSaveState={reportSave}
                            onRevealRound={() => scrollToRound(item.id)}
                            onReview={async () => {
                              const result = await api<{
                                snapshot_id: string;
                                prompt: string;
                                diagram_revisions: Record<string, string>;
                              }>(`rounds/${item.id}/prompt-preview`, {
                                method: "POST",
                                body: "{}",
                              });
                              setReview({
                                roundId: item.id,
                                snapshotId: result.snapshot_id,
                                prompt: result.prompt,
                                diagramRevisions: result.diagram_revisions ?? {},
                              });
                            }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                  {reviewed && review && (
                    <PromptModal
                      round={reviewed}
                      session={detail.session}
                      prompt={review.prompt}
                      snapshotId={review.snapshotId}
                      diagramRevisions={review.diagramRevisions}
                      onClose={closeReview}
                      onRefresh={async () => {
                        const result = await api<{
                          snapshot_id: string;
                          prompt: string;
                          diagram_revisions: Record<string, string>;
                        }>(`rounds/${reviewed.id}/prompt-preview`, {
                          method: "POST",
                          body: "{}",
                        });
                        setReview({
                          roundId: reviewed.id,
                          snapshotId: result.snapshot_id,
                          prompt: result.prompt,
                          diagramRevisions: result.diagram_revisions ?? {},
                        });
                        await reloadRound(reviewed.id);
                      }}
                      onReload={async () => {
                        await Promise.all([reloadRound(reviewed.id), loadSessions()]);
                      }}
                    />
                  )}
                </>
              )}
            </div>
          </main>
        </div>
      </div>
      {deleteTarget && (
        <DeleteSessionModal
          session={deleteTarget}
          onCancel={() => setDeleteTarget(null)}
          onConfirm={async () => {
            await deleteSession(deleteTarget);
            setDeleteTarget(null);
          }}
        />
      )}
      {finishTarget && (
        <ConfirmModal
          title="Finish this session?"
          cancelLabel="Cancel finishing session"
          confirmLabel="Finish session"
          tone="neutral"
          onCancel={() => setFinishTarget(null)}
          onConfirm={async () => {
            await setFinished(finishTarget, true);
            setFinishTarget(null);
          }}
        >
          <p className="delete-modal__note">
            {sessionTitle(finishTarget)} will move to Finished and be deleted after 30 days. You can restore it before
            then.
          </p>
        </ConfirmModal>
      )}
      {shortcutsOpen && <ShortcutHelpModal onClose={() => setShortcutsOpen(false)} />}
    </>
  );
}

function ShortcutHelpModal({ onClose }: { onClose: () => void }) {
  const closeButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    closeButton.current?.focus();
    const close = (event: KeyboardEvent) => {
      if (matchesShortcut(event, "closeOverlay")) {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", close, true);
    return () => window.removeEventListener("keydown", close, true);
  }, [onClose]);

  return (
    <div className="shortcut-modal" role="dialog" aria-modal="true" aria-labelledby="shortcut-title">
      <button type="button" className="shortcut-modal__scrim" aria-label="Close keyboard shortcuts" onClick={onClose} />
      <div className="shortcut-modal__card">
        <div className="shortcut-modal__top">
          <div>
            <h2 id="shortcut-title">Keyboard shortcuts</h2>
          </div>
          <button
            ref={closeButton}
            type="button"
            className="icon-button"
            aria-label="Close keyboard shortcuts"
            onClick={onClose}
          >
            <X size={17} />
          </button>
        </div>
        <div className="shortcut-modal__list">
          {Object.entries(SHORTCUTS).map(([id, shortcut]) => (
            <div key={id} className="shortcut-modal__row">
              <span>
                <b>{shortcut.description}</b>
                <small>{shortcut.scope}</small>
              </span>
              <kbd>{shortcutLabel(id as keyof typeof SHORTCUTS)}</kbd>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function DeleteSessionModal({
  session,
  onCancel,
  onConfirm,
}: {
  session: SessionSummary;
  onCancel: () => void;
  onConfirm: () => Promise<void>;
}) {
  return (
    <ConfirmModal
      title="Delete this session?"
      cancelLabel="Cancel session deletion"
      confirmLabel="Delete session"
      onCancel={onCancel}
      onConfirm={onConfirm}
    >
      <dl className="delete-modal__facts">
        <div>
          <dt>Session</dt>
          <dd>{sessionTitle(session)}</dd>
        </div>
        <div>
          <dt>Provider</dt>
          <dd>
            <ProviderTag provider={sessionProvider(session)} />
          </dd>
        </div>
        <div>
          <dt>Progress</dt>
          <dd>
            Round {session.active_round_number ?? "—"}
            <span aria-hidden="true"> · </span>
            {session.answered_count}/{session.question_count} answered
          </dd>
        </div>
        {session.finished_at && (
          <div>
            <dt>Auto-purge</dt>
            <dd>In {daysUntilPurge(session)} days</dd>
          </div>
        )}
      </dl>
    </ConfirmModal>
  );
}

/** A confirmation card: Cancel takes focus, Escape cancels, and a failed confirm keeps the card open with its error. */
function ConfirmModal({
  title,
  cancelLabel,
  confirmLabel = "Confirm",
  tone = "danger",
  onCancel,
  onConfirm,
  children,
}: {
  title: string;
  /** Names what the scrim cancels, for assistive technology. */
  cancelLabel: string;
  confirmLabel?: string;
  tone?: "danger" | "neutral";
  onCancel: () => void;
  onConfirm: () => Promise<void>;
  children: ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const cancelButton = useRef<HTMLButtonElement>(null);
  const titleId = useId();

  useEffect(() => {
    cancelButton.current?.focus();
    const close = (event: KeyboardEvent) => {
      if (matchesShortcut(event, "closeOverlay") && !busy) {
        event.preventDefault();
        onCancel();
      }
    };
    window.addEventListener("keydown", close, true);
    return () => window.removeEventListener("keydown", close, true);
  }, [busy, onCancel]);

  const confirm = async () => {
    setBusy(true);
    setMessage("");
    try {
      await onConfirm();
    } catch (cause) {
      setMessage((cause as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="delete-modal" role="alertdialog" aria-modal="true" aria-labelledby={titleId}>
      <button
        type="button"
        className="delete-modal__scrim"
        aria-label={cancelLabel}
        disabled={busy}
        onClick={onCancel}
      />
      <div className="delete-modal__card">
        <h2 id={titleId}>{title}</h2>
        {children}
        {message && <span className="delete-modal__error">{message}</span>}
        <div className="delete-modal__actions">
          <button ref={cancelButton} type="button" className="delete-modal__cancel" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
          <button
            type="button"
            className={tone === "neutral" ? "delete-modal__confirm is-neutral" : "delete-modal__confirm"}
            disabled={busy}
            onClick={() => void confirm()}
          >
            {busy ? <LoaderCircle className="spin" size={16} /> : null}
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

function CodeGate({ failure, onSuccess }: { failure: string; onSuccess: () => Promise<void> }) {
  const [digits, setDigits] = useState(["", "", "", ""]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [message, setMessage] = useState("");
  const inputs = useRef<Array<HTMLInputElement | null>>([]);
  const code = digits.join("");

  useEffect(() => {
    inputs.current[0]?.focus();
  }, []);

  const open = async (event: React.FormEvent) => {
    event.preventDefault();
    if (code.length !== 4 || busy) return;
    setBusy(true);
    setMessage("");
    try {
      await api("access", { method: "POST", body: JSON.stringify({ code }) });
      // The code was right even if the board then fails to load, so the digits stay for another try.
      await onSuccess();
    } catch (cause) {
      const failure = cause as ApiError;
      if (failure.code === "too_many_attempts") setMessage(failure.message);
      setFailed(true);
      window.setTimeout(() => {
        setDigits(["", "", "", ""]);
        setFailed(false);
        inputs.current[0]?.focus();
      }, 500);
    } finally {
      setBusy(false);
    }
  };

  const change = (index: number, value: string) => {
    const digit = value.replace(/\D/gu, "").slice(-1);
    setDigits((current) => current.map((item, position) => (position === index ? digit : item)));
    if (digit && index < 3) inputs.current[index + 1]?.focus();
  };

  const keyDown = (index: number, event: React.KeyboardEvent) => {
    if (event.key === "Backspace" && !digits[index] && index > 0) inputs.current[index - 1]?.focus();
  };

  const paste = (event: React.ClipboardEvent) => {
    event.preventDefault();
    const pasted = event.clipboardData.getData("text").replace(/\D/gu, "").slice(0, 4);
    if (!pasted) return;
    setDigits(["", "", "", ""].map((_item, index) => pasted[index] ?? ""));
    inputs.current[Math.min(pasted.length, 3)]?.focus();
  };

  return (
    <main className="gate">
      <form className="gate__inner" onSubmit={open}>
        <span className="gate__mark">
          <img src="/logo.svg" alt="" />
        </span>
        <h1>Enter access code</h1>
        <div className="gate__code">
          <div className={`gate__digits ${failed ? "is-error" : ""}`} onPaste={paste}>
            {digits.map((digit, index) => (
              <input
                // The four fields are positional, so their index is their identity.
                key={index}
                ref={(element) => {
                  inputs.current[index] = element;
                }}
                type="password"
                inputMode="numeric"
                autoComplete="off"
                maxLength={1}
                value={digit}
                aria-label={`Digit ${index + 1}`}
                onChange={(event) => change(index, event.target.value)}
                onKeyDown={(event) => keyDown(index, event)}
              />
            ))}
          </div>
          {message || failure ? (
            <div className="gate__message" role="alert">
              {message || failure}
            </div>
          ) : null}
          <button className="submit" disabled={busy || code.length !== 4}>
            {busy ? <LoaderCircle className="spin" size={17} /> : "Open"}
          </button>
        </div>
      </form>
    </main>
  );
}

/** Idle time after the last keystroke before a note saves, and how long continuous typing may defer it. */
const NOTE_SAVE_DELAY = 800;
// Matches the browser's own arrow-key scroll distance.
const ARROW_SCROLL_STEP = 40;
const NOTE_SAVE_MAX_WAIT = 4_000;

type Draft = { selection: string; note: string };

/** The draft as the server stores it, so local edits and server echoes compare equal. */
function storedDraft(draft: Draft, noneLetter: string): Draft {
  const note = draft.note.trim() ? draft.note : "";
  const option = draft.selection !== noneLetter ? draft.selection : "";
  // An empty answer is deleted, and a note without an option is stored as "None of these".
  if (!option && !note) return { selection: "", note: "" };
  return { selection: option || noneLetter, note };
}

const draftKey = (draft: Draft) => JSON.stringify([draft.selection, draft.note]);

function Questionnaire({
  round,
  shortcutActive,
  onSave,
  onSaveState,
  onRevealRound,
  onReview,
}: {
  round: Round;
  shortcutActive: boolean;
  onSave: SaveAnswer;
  onSaveState: ReportSave;
  onRevealRound: () => void;
  onReview: () => Promise<void>;
}) {
  const readOnly = round.status !== "active";
  const [active, setActive] = useState(0);
  const deck = useRef<HTMLDivElement>(null);
  const [reviewing, setReviewing] = useState(false);
  const [diagramFailure, setDiagramFailure] = useState("");
  const flushers = useRef(new Map<string, () => Promise<boolean>>());
  const diagramStore = useMemo(() => new DiagramSceneStore(round.id, api), [round.id]);
  // Notes shares the same draft lifecycle, but stays outside the published questions.
  const questions = useMemo(
    () => [
      ...round.payload.questions,
      { id: NOTES_ID, question: "Notes", explanation_html: "", recommendation: "", options: [] },
    ],
    [round.payload.questions],
  );

  useEffect(() => {
    setActive(0);
  }, [round.id]);

  const answerFor = (id: string) => round.answers.find((answer) => answer.question_id === id);
  const answeredCount = round.answers.filter((answer) => answer.state === "queued").length;
  // An active round's newest edit may still be saving, so its review stays available and saves first.
  const canReview = !readOnly || answeredCount > 0 || (round.latest_submission_version ?? 0) > 0;

  const registerFlush = useCallback((id: string, flush: () => Promise<boolean>) => {
    flushers.current.set(id, flush);
    return () => {
      flushers.current.delete(id);
    };
  }, []);

  const reviewPrompt = useCallback(async () => {
    setReviewing(true);
    try {
      // The server compiles the preview, so every pending edit must land before it is requested.
      const saved = await Promise.all(questions.map((question) => flushers.current.get(question.id)?.() ?? true));
      const failed = saved.indexOf(false);
      if (failed >= 0) {
        setActive(failed);
        return;
      }
      if (!readOnly) {
        for (const question of round.payload.questions) {
          for (const diagram of extractAuthoredDiagrams(question.explanation_html)) {
            try {
              await diagramStore.prepare(question.id, diagram.id, diagram.source);
            } catch (cause) {
              throw new Error(
                `Diagram ${question.id}/${diagram.id} could not be prepared. ${(cause as Error).message}`,
              );
            }
          }
        }
        await diagramStore.flush(true);
      }
      setDiagramFailure("");
      await onReview();
    } catch (cause) {
      setDiagramFailure((cause as Error).message);
    } finally {
      setReviewing(false);
    }
  }, [onReview, questions, diagramStore, readOnly, round.payload.questions]);

  // A new question starts reading from the top of the round, as on page load.
  const showQuestion = useCallback(
    (index: number) => {
      setActive(index);
      onRevealRound();
    },
    [onRevealRound],
  );

  useEffect(() => {
    if (!shortcutActive) return;
    const handleShortcut = (event: KeyboardEvent) => {
      if (ignoresShortcuts(event)) return;
      if (matchesShortcut(event, "previousQuestion")) {
        event.preventDefault();
        showQuestion(Math.max(0, active - 1));
        return;
      }
      if (matchesShortcut(event, "nextQuestion")) {
        event.preventDefault();
        showQuestion(Math.min(questions.length - 1, active + 1));
        return;
      }
      if (matchesShortcut(event, "reviewPrompt") && canReview && !reviewing) {
        event.preventDefault();
        deck.current?.querySelector(".question:not([hidden]) .round-submit")?.scrollIntoView({ block: "nearest" });
        void reviewPrompt();
      }
    };
    window.addEventListener("keydown", handleShortcut, true);
    return () => window.removeEventListener("keydown", handleShortcut, true);
  }, [active, canReview, questions.length, reviewPrompt, reviewing, shortcutActive, showQuestion]);

  const map = useMemo(() => {
    const size = Math.min(7, questions.length);
    const start = Math.min(Math.max(0, active - Math.floor(size / 2)), questions.length - size);
    return questions.slice(start, start + size).map((question, offset) => ({ question, index: start + offset }));
  }, [active, questions]);

  return (
    <div className="deck-wrap">
      {diagramFailure && (
        <div role="alert">
          Diagram changes are still in your draft. {diagramFailure}{" "}
          <button type="button" onClick={() => void reviewPrompt()}>
            Retry review
          </button>
        </div>
      )}
      <div
        ref={deck}
        className={`deck ${active === questions.length - 2 ? "is-penult" : ""} ${active === questions.length - 1 ? "is-last" : ""}`}
      >
        {questions.map((question, index) => (
          <QuestionCard
            key={question.id}
            round={round}
            diagramStore={diagramStore}
            question={question}
            answer={answerFor(question.id)}
            readOnly={readOnly}
            hidden={index !== active}
            canReview={canReview}
            reviewing={reviewing}
            shortcutsEnabled={shortcutActive && index === active}
            map={
              <div className="question-map" role="navigation" aria-label="Question navigation">
                {map.map((entry) => (
                  <button
                    key={entry.question.id}
                    className={`map-btn ${entry.index === active ? "is-active" : ""} ${answerFor(entry.question.id)?.state === "queued" ? "is-queued" : ""}`}
                    aria-current={entry.index === active}
                    onClick={() => showQuestion(entry.index)}
                  >
                    {entry.question.id}
                  </button>
                ))}
              </div>
            }
            onSave={onSave}
            onSaveState={onSaveState}
            registerFlush={registerFlush}
            onNext={index < questions.length - 1 ? () => showQuestion(index + 1) : undefined}
            nextLabel={index === questions.length - 2 ? "Add Additional Notes" : "Next question"}
            onReview={reviewPrompt}
          />
        ))}
      </div>
    </div>
  );
}

function QuestionCard({
  round,
  diagramStore,
  question,
  answer,
  readOnly,
  hidden,
  canReview,
  reviewing,
  shortcutsEnabled,
  map,
  onSave,
  onSaveState,
  registerFlush,
  onNext,
  nextLabel,
  onReview,
}: {
  round: Round;
  diagramStore: DiagramSceneStore;
  question: GrillQuestion;
  answer: Answer | undefined;
  readOnly: boolean;
  hidden: boolean;
  canReview: boolean;
  reviewing: boolean;
  shortcutsEnabled: boolean;
  map: React.ReactNode;
  onSave: SaveAnswer;
  onSaveState: ReportSave;
  registerFlush: (id: string, flush: () => Promise<boolean>) => () => void;
  onNext: (() => void) | undefined;
  nextLabel: string;
  onReview: () => Promise<void>;
}) {
  const isNotes = question.id === NOTES_ID;
  // "None of these" takes the letter after the last option; it is stored as no selected option.
  const noneLetter = String.fromCharCode(
    Math.max(64, ...question.options.map((option) => option.letter.toUpperCase().charCodeAt(0))) + 1,
  );
  const { selection: serverSelection, note: serverNote } = storedDraft(
    answer ? { selection: answer.selected_option ?? noneLetter, note: answer.note ?? "" } : { selection: "", note: "" },
    noneLetter,
  );
  const [selection, setSelection] = useState(serverSelection);
  const [note, setNote] = useState(serverNote);
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState("");
  const [saved, confirmSaved] = useConfirmation();
  const shortcuts = useShortcuts();
  const noteField = useRef<HTMLTextAreaElement>(null);
  const options = useRef<HTMLDivElement>(null);
  // Timers, page-hide listeners, and unmounting read these refs so they always save the newest edit.
  const latest = useRef<Draft>({ selection: serverSelection, note: serverNote });
  const synced = useRef(draftKey(latest.current));
  const inFlight = useRef(false);
  const queue = useRef(Promise.resolve(true));
  const timer = useRef<number>(undefined);
  const typingTimer = useRef<number>(undefined);
  // A save made mid-typing stays silent, so the pause after it still owes a confirmation.
  const unconfirmed = useRef(false);

  // A note without an option is answered as "None of these", so that radio shows it.
  const shownSelection = storedDraft({ selection, note }, noneLetter).selection || selection;
  const saveState = readOnly || failure ? null : saving ? "saving" : saved ? "saved" : null;
  const saveKey = `${round.id}:${question.id}`;

  useEffect(() => {
    onSaveState(saveKey, saveState);
    return () => onSaveState(saveKey, null);
  }, [onSaveState, saveKey, saveState]);

  // Another device's change replaces the fields only when this card has nothing unsaved of its own.
  useEffect(() => {
    const key = draftKey({ selection: serverSelection, note: serverNote });
    if (key === synced.current || inFlight.current || draftKey(latest.current) !== synced.current) return;
    latest.current = { selection: serverSelection, note: serverNote };
    synced.current = key;
    setSelection(serverSelection);
    setNote(serverNote);
  }, [serverSelection, serverNote]);

  const sendLatest = useCallback(
    async (keepalive: boolean, quiet: boolean): Promise<boolean> => {
      const target = latest.current;
      const key = draftKey(target);
      if (key === synced.current) {
        setFailure("");
        if (!quiet && unconfirmed.current) {
          unconfirmed.current = false;
          confirmSaved();
        }
        return true;
      }
      inFlight.current = true;
      if (!quiet) setSaving(true);
      try {
        await onSave(
          round.id,
          question.id,
          {
            selected_option: target.selection && target.selection !== noneLetter ? target.selection : null,
            note: target.note || null,
          },
          keepalive,
        );
        synced.current = key;
        setFailure("");
        if (quiet) unconfirmed.current = true;
        else if (draftKey(latest.current) === key) {
          unconfirmed.current = false;
          confirmSaved();
        }
        return true;
      } catch (cause) {
        setFailure((cause as Error).message);
        return false;
      } finally {
        inFlight.current = false;
        setSaving(false);
      }
    },
    [confirmSaved, noneLetter, onSave, question.id, round.id],
  );

  const flush = useCallback(
    (keepalive = false, quiet = false) => {
      // A quiet save leaves the pending pause in place, so its confirmation still arrives.
      if (!quiet) window.clearTimeout(timer.current);
      window.clearTimeout(typingTimer.current);
      typingTimer.current = undefined;
      // Saves run one at a time, so a slow response can never land after a newer edit.
      const run = queue.current.then(() => sendLatest(keepalive, quiet));
      queue.current = run;
      return run;
    },
    [sendLatest],
  );

  const edit = useCallback(
    (next: Draft, delay: number) => {
      setSelection(next.selection);
      setNote(next.note);
      latest.current = storedDraft(next, noneLetter);
      if (!delay) {
        void flush();
        return;
      }
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => void flush(), delay);
      // Continuous typing still saves every few seconds, silently, instead of waiting for a pause.
      typingTimer.current ??= window.setTimeout(() => void flush(false, true), NOTE_SAVE_MAX_WAIT);
    },
    [flush, noneLetter],
  );

  const chooseNone = useCallback(() => {
    edit({ selection: noneLetter, note }, 0);
    noteField.current?.focus();
  }, [edit, noneLetter, note]);

  useEffect(() => registerFlush(question.id, flush), [flush, question.id, registerFlush]);

  // Leaving the question saves at once instead of waiting out the typing delay.
  useEffect(() => {
    if (hidden) void flush();
  }, [flush, hidden]);

  useEffect(() => {
    if (readOnly) return;
    // keepalive lets the final save outlive a closing tab or a switch to another session.
    const hide = () => {
      if (document.visibilityState === "hidden") void flush(true);
    };
    const leave = () => void flush(true);
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", leave);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", leave);
      void flush(true);
    };
  }, [flush, readOnly]);

  useEffect(() => {
    if (!shortcutsEnabled || readOnly) return;
    const handleShortcut = (event: KeyboardEvent) => {
      if (ignoresShortcuts(event)) return;
      if (matchesShortcut(event, "focusNote")) {
        event.preventDefault();
        noteField.current?.focus();
        return;
      }
      if (isNotes || !matchesShortcut(event, "selectOption")) return;
      const letter = shortcutLetter(event);
      const reveal = (target: string) =>
        options.current?.querySelector(`[data-option="${target}"]`)?.scrollIntoView({ block: "nearest" });
      if (letter === noneLetter.toLocaleLowerCase()) {
        event.preventDefault();
        chooseNone();
        reveal(noneLetter);
        return;
      }
      const option = question.options.find((item) => item.letter.toLocaleLowerCase() === letter);
      if (!option) return;
      event.preventDefault();
      edit({ selection: option.letter, note }, 0);
      reveal(option.letter);
    };
    window.addEventListener("keydown", handleShortcut, true);
    return () => window.removeEventListener("keydown", handleShortcut, true);
  }, [chooseNone, edit, isNotes, noneLetter, note, question.options, readOnly, shortcutsEnabled]);

  return (
    <article className="question" hidden={hidden} inert={hidden}>
      <div className="question__pad">
        <div className="question__top">
          <div className="qid-slot">{hidden ? null : map}</div>
          <div className="question__meta">
            {(round.latest_submission_version ?? 0) > 0 && (
              <span
                className="round-submitted-badge"
                role="status"
                title={`Answers saved on board (version ${round.latest_submission_version}).`}
              >
                <Check size={12} aria-hidden="true" /> Submitted v{round.latest_submission_version}
              </span>
            )}
            <span className="round-label">Round {round.number}</span>
          </div>
        </div>
        <h2>{question.question}</h2>
        {!isNotes && (
          <Explanation key={round.id} question={question} hidden={hidden} readOnly={readOnly} store={diagramStore} />
        )}
        <div className="answer-form">
          {!isNotes && (
            <div ref={options} className="options">
              {question.options.map((option) => (
                <label key={option.letter} className="option" data-option={option.letter}>
                  <input
                    type="radio"
                    name={`${round.id}-${question.id}`}
                    checked={shownSelection === option.letter}
                    disabled={readOnly}
                    aria-keyshortcuts={shortcuts.aria("selectOption", option.letter)}
                    onChange={() => edit({ selection: option.letter, note }, 0)}
                  />
                  <span className="option__copy">
                    <span className="option__label">
                      {option.letter}. {option.label}
                    </span>
                    <span className="option__detail">{option.detail}</span>
                  </span>
                  <span className="option__badges">
                    {option.letter === question.recommendation && <span className="rec-badge">Recommended</span>}
                  </span>
                </label>
              ))}
              <label className="option" data-option={noneLetter}>
                <input
                  type="radio"
                  name={`${round.id}-${question.id}`}
                  checked={shownSelection === noneLetter}
                  disabled={readOnly}
                  aria-keyshortcuts={shortcuts.aria("selectOption", noneLetter)}
                  onChange={chooseNone}
                />
                <span className="option__copy">
                  <span className="option__label">{noneLetter}. None of these</span>
                  <span className="option__detail">Write your own answer below.</span>
                </span>
              </label>
            </div>
          )}
          <div className={isNotes ? "freeform freeform--notes" : "freeform"}>
            <textarea
              ref={noteField}
              disabled={readOnly}
              maxLength={isNotes ? 10_000 : 2000}
              value={note}
              aria-label={isNotes ? "Additional notes" : "Add context or write your own answer"}
              aria-keyshortcuts={shortcuts.aria("focusNote")}
              title={shortcuts.title("Additional context", "focusNote")}
              onChange={(event) => edit({ selection, note: event.target.value }, NOTE_SAVE_DELAY)}
              onBlur={() => void flush()}
              placeholder={
                isNotes ? "Add any additional information for this round..." : "Add context or write your own answer..."
              }
            />
          </div>
          <div className="question__foot">
            {/* Progress shows in the page's save badge; only a failure, which needs this card's Retry, stays here. */}
            {!readOnly && failure ? (
              <span className="save-status is-error" role="alert">
                {failure}
                <button type="button" onClick={() => void flush()}>
                  Retry
                </button>
              </span>
            ) : null}
            <button
              type="button"
              className="submit round-submit"
              disabled={!canReview || reviewing}
              aria-keyshortcuts={shortcuts.aria("reviewPrompt")}
              title={shortcuts.title("Review prompt", "reviewPrompt")}
              onClick={() => void onReview()}
            >
              {reviewing ? <LoaderCircle className="spin" size={16} /> : null} Review prompt
            </button>
            {onNext ? (
              <button
                type="button"
                className="submit is-ghost"
                aria-keyshortcuts={shortcuts.aria("nextQuestion")}
                title={shortcuts.title(nextLabel, "nextQuestion")}
                onClick={onNext}
              >
                {nextLabel} <ChevronRight size={16} aria-hidden="true" />
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </article>
  );
}

let highlighter: Promise<HLJSApi> | undefined;

/** highlight.js loads only once an explanation shows code, with shells the common bundle lacks. */
function loadHighlighter(): Promise<HLJSApi> {
  highlighter ??= Promise.all([
    import("highlight.js/lib/common"),
    import("highlight.js/lib/languages/powershell"),
    import("highlight.js/lib/languages/dockerfile"),
  ]).then(([{ default: hljs }, powershell, dockerfile]) => {
    hljs.registerLanguage("powershell", powershell.default);
    hljs.registerLanguage("dockerfile", dockerfile.default);
    return hljs;
  });
  return highlighter;
}

// Below this relevance, a guessed language is usually wrong, such as an ASCII tree read as CSS.
const MIN_AUTO_RELEVANCE = 3;
const highlightedText = new WeakMap<Element, string>();

function highlightCode(hljs: HLJSApi, root: HTMLElement) {
  for (const block of root.querySelectorAll<HTMLElement>("pre > code")) {
    const text = block.textContent ?? "";
    // Unchanged output is skipped, and markup the agent wrote itself is kept.
    if (highlightedText.get(block) === text || block.children.length) continue;
    const classes = `${block.className} ${block.parentElement?.className ?? ""}`;
    if (/\bnohighlight\b/u.test(classes)) continue;
    const language = /\blang(?:uage)?-([\w+#-]+)/u.exec(classes)?.[1];
    let html: string;
    if (language) {
      // A named language highlight.js does not know, such as "text", stays plain.
      if (!hljs.getLanguage(language)) continue;
      html = hljs.highlight(text, { language, ignoreIllegals: true }).value;
    } else {
      const guess = hljs.highlightAuto(text);
      if (guess.relevance < MIN_AUTO_RELEVANCE) continue;
      html = guess.value;
    }
    block.innerHTML = html;
    block.classList.add("hljs");
    highlightedText.set(block, text);
  }
}

// Agents often omit .table-wrap, so every table gets its own horizontal scroller on narrow screens.
function wrapTables(root: HTMLElement) {
  for (const table of root.querySelectorAll("table")) {
    if (table.parentElement?.classList.contains("table-wrap")) continue;
    const wrap = document.createElement("div");
    wrap.className = "table-wrap";
    table.replaceWith(wrap);
    wrap.append(table);
  }
}

function Explanation({
  question,
  hidden,
  readOnly,
  store,
}: {
  question: GrillQuestion;
  hidden: boolean;
  readOnly: boolean;
  store: DiagramSceneStore;
}) {
  const [targets, setTargets] = useState<DiagramTarget[]>([]);
  const root = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);
  // React 19 rewrites innerHTML whenever this object's identity changes, which would reset open
  // <details>, dropdowns, and init_js listeners on every poll; only new HTML may replace the DOM.
  const html = useMemo(() => ({ __html: question.explanation_html }), [question.explanation_html]);
  useEffect(() => {
    const element = root.current;
    if (!element) return;
    let live = true;
    const videos = new Map<HTMLVideoElement, () => void>();
    const refresh = () => {
      wrapTables(element);
      for (const [video, cleanup] of videos) {
        if (element.contains(video)) continue;
        cleanup();
        videos.delete(video);
      }
      for (const video of element.querySelectorAll("video")) {
        if (videos.has(video)) continue;
        video.controls = true;
        video.playsInline = true;
        video.preload = "none";
        video.autoplay = false;
        let lastRetry = 0;
        let restore: (() => void) | undefined;
        const retry = () => {
          const sources = [
            video.getAttribute("src"),
            ...Array.from(video.querySelectorAll("source"), (source) => source.getAttribute("src")),
          ];
          if (!sources.some((source) => source?.startsWith("/api/v1/assets/")) || Date.now() - lastRetry < 30_000)
            return;
          // An old tab may hold an expired Storage redirect. Reload the stable authenticated asset URL.
          lastRetry = Date.now();
          const position = video.currentTime;
          const resume = !video.paused;
          if (restore) video.removeEventListener("loadedmetadata", restore);
          restore = () => {
            if (Number.isFinite(position)) video.currentTime = position;
          };
          video.addEventListener("loadedmetadata", restore, { once: true });
          video.load();
          if (resume && !element.closest("[hidden]")) void video.play().catch(() => {});
        };
        video.addEventListener("error", retry, true);
        videos.set(video, () => {
          video.pause();
          video.removeEventListener("error", retry, true);
          if (restore) video.removeEventListener("loadedmetadata", restore);
        });
      }
      if (element.querySelector("pre > code"))
        void loadHighlighter().then((hljs) => live && highlightCode(hljs, element));
    };
    refresh();
    // New HTML and init_js can replace or add tables and code samples later, so those are handled too.
    const observer = new MutationObserver(refresh);
    observer.observe(element, { childList: true, subtree: true, characterData: true });
    return () => {
      live = false;
      observer.disconnect();
      for (const cleanup of videos.values()) cleanup();
    };
  }, []);
  useEffect(() => {
    if (hidden) for (const video of root.current?.querySelectorAll("video") ?? []) video.pause();
  }, [hidden]);
  useEffect(() => {
    setFailed(false);
    if (!question.init_js || !root.current) return;
    try {
      new Function("root", `"use strict";\n${question.init_js}`)(root.current);
    } catch {
      setFailed(true);
    }
  }, [question.id, question.init_js, question.explanation_html]);
  useLayoutEffect(() => {
    if (!root.current) return;
    const found = discoverDiagrams(root.current);
    setTargets(found);
    return () => {
      for (const target of found) target.host.remove();
    };
  }, [question.id, question.explanation_html]);
  return (
    <>
      <AuthoredDiagrams targets={targets} questionId={question.id} store={store} hidden={hidden} readOnly={readOnly} />
      <div ref={root} id={`explanation-${question.id}`} className="explanation" dangerouslySetInnerHTML={html} />
      {failed && <div className="explanation-error">This question's interactive explanation could not initialize.</div>}
    </>
  );
}

function PromptModal({
  snapshotId,
  diagramRevisions,
  round,
  session,
  prompt,
  onClose,
  onRefresh,
  onReload,
}: {
  snapshotId: string;
  diagramRevisions: Record<string, string>;
  round: Round;
  session: SessionSummary;
  prompt: string;
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onReload: () => Promise<void>;
}) {
  const [busy, setBusy] = useState<"" | "copy" | "submit" | "refresh">("");
  const [copied, confirmCopy] = useConfirmation();
  const [justSubmitted, confirmSubmit] = useConfirmation();
  const [confirmingResubmit, setConfirmingResubmit] = useState(false);
  const [errorState, setErrorState] = useState<{ kind: "stale" | "transient" | "readonly"; message: string } | null>(
    null,
  );
  const [submittedVersion, setSubmittedVersion] = useState<number>(round.latest_submission_version ?? 0);
  // One intent key per reviewed submission attempt: transient retries reuse it so no extra versions are created.
  const intentKey = useRef<string>(crypto.randomUUID());
  const submitLock = useRef(false);
  const shortcuts = useShortcuts();
  const readOnly = round.status !== "active";

  useEffect(() => {
    const serverVersion = round.latest_submission_version ?? 0;
    if (serverVersion > submittedVersion) setSubmittedVersion(serverVersion);
  }, [round.latest_submission_version, submittedVersion]);

  const alreadySubmitted = submittedVersion > 0;

  const copyPrompt = useCallback(async () => {
    setBusy("copy");
    setErrorState(null);
    const recordCopySnapshot = () =>
      api<{ snapshot: { id: string; prompt: string } }>(`rounds/${round.id}/prompt-snapshots`, {
        method: "POST",
        body: JSON.stringify({
          reason: "copy",
          snapshot_id: snapshotId,
          expected_prompt: prompt,
          expected_diagram_revisions: diagramRevisions,
        }),
      }).then((result) => result.snapshot);
    try {
      const recorded = readOnly ? Promise.resolve({ prompt }) : recordCopySnapshot();
      // Start clipboard permission within the gesture; Safari awaits the snapshot Blob.
      if (typeof ClipboardItem !== "undefined" && navigator.clipboard.write) {
        await navigator.clipboard.write([
          new ClipboardItem({
            "text/plain": recorded.then((value) => new Blob([value.prompt], { type: "text/plain" })),
          }),
        ]);
      } else {
        await recorded;
        await copyText(prompt);
      }
      confirmCopy();
    } catch (cause) {
      const code = cause instanceof ApiError ? cause.code : "";
      if (code === "stale_prompt" || code === "stale_diagrams" || code === "diagram_export_required") {
        setErrorState({ kind: "stale", message: (cause as Error).message });
      } else {
        setErrorState({ kind: "transient", message: (cause as Error).message });
      }
    } finally {
      setBusy("");
    }
  }, [confirmCopy, diagramRevisions, prompt, readOnly, round.id, snapshotId]);

  const refreshReview = useCallback(async () => {
    setBusy("refresh");
    setErrorState(null);
    try {
      await onRefresh();
      intentKey.current = crypto.randomUUID();
    } catch (cause) {
      setErrorState({ kind: "transient", message: (cause as Error).message });
    } finally {
      setBusy("");
    }
  }, [onRefresh]);

  const submitAnswers = useCallback(async () => {
    if (submitLock.current) return;
    submitLock.current = true;
    setBusy("submit");
    setErrorState(null);
    try {
      const result = await api<{ submission: { id: string; version: number }; created: boolean }>(
        `rounds/${round.id}/submissions`,
        {
          method: "POST",
          headers: { "Idempotency-Key": intentKey.current },
          body: JSON.stringify({
            expected_prompt: prompt,
            expected_diagram_revisions: diagramRevisions,
          }),
        },
      );
      setSubmittedVersion(result.submission.version);
      intentKey.current = crypto.randomUUID();
      confirmSubmit();
      await onReload();
    } catch (cause) {
      const code = cause instanceof ApiError ? cause.code : "";
      if (code === "stale_prompt" || code === "stale_diagrams" || code === "diagram_export_required") {
        setErrorState({ kind: "stale", message: (cause as Error).message });
      } else if (code === "stale_round") {
        setErrorState({ kind: "readonly", message: (cause as Error).message });
        void onReload();
      } else {
        // Keep intentKey.current intact on transient/network failures so retrying cannot create extra versions.
        setErrorState({
          kind: "transient",
          message: cause instanceof Error && cause.message ? cause.message : "Could not save submission. Retry.",
        });
      }
    } finally {
      submitLock.current = false;
      setBusy("");
    }
  }, [confirmSubmit, diagramRevisions, onReload, prompt, round.id]);

  useEffect(() => {
    const handleShortcut = (event: KeyboardEvent) => {
      // This listener registers before the warning's, so it must stand down or Escape would close both.
      if (ignoresShortcuts(event) || confirmingResubmit) return;
      if (matchesShortcut(event, "closeOverlay")) {
        event.preventDefault();
        onClose();
        return;
      }
      if (shortcuts.enabled && matchesShortcut(event, "copyPrompt") && prompt && !busy) {
        event.preventDefault();
        void copyPrompt();
        return;
      }
    };
    window.addEventListener("keydown", handleShortcut, true);
    return () => window.removeEventListener("keydown", handleShortcut, true);
  }, [busy, confirmingResubmit, copyPrompt, onClose, prompt, shortcuts.enabled]);

  return (
    <div className="modal" role="dialog" aria-modal="true" aria-label="Prompt review">
      <button
        type="button"
        className="modal__scrim"
        aria-label="Back to questions"
        inert={confirmingResubmit ? true : undefined}
        onClick={onClose}
      />
      <div className="modal__card" inert={confirmingResubmit ? true : undefined}>
        <div className="modal__top">
          <button type="button" className="icon-button" aria-label="Back to questions" onClick={onClose}>
            <ChevronLeft size={17} />
          </button>
          <span className="modal__label">
            <ProviderIcon provider={sessionProvider(session)} labelled />
            <span className="modal__title" title={session.display_title ?? undefined}>
              {session.display_title || "Grill review"}
            </span>
            <span className="modal__round" title={`Round ${round.number}`}>
              <span aria-hidden="true">R{round.number}</span>
              <span className="visually-hidden">Round {round.number}</span>
            </span>
          </span>
          <button
            type="button"
            className="icon-button"
            aria-label={copied ? "Prompt copied" : "Copy prompt"}
            aria-keyshortcuts={shortcuts.aria("copyPrompt")}
            disabled={!prompt || Boolean(busy)}
            title={shortcuts.title(copied ? "Prompt copied" : "Copy prompt", "copyPrompt")}
            onClick={() => void copyPrompt()}
          >
            {busy === "copy" ? (
              <LoaderCircle className="spin" size={16} />
            ) : copied ? (
              <Check size={17} />
            ) : (
              <CopyIcon size={16} />
            )}
          </button>
        </div>
        <pre>{prompt || "Nothing is answered yet."}</pre>
        <div className="modal__foot">
          {errorState ? (
            <span className={`modal__message ${errorState.kind === "stale" ? "is-stale" : ""}`} role="alert">
              {errorState.message}
            </span>
          ) : alreadySubmitted ? (
            <span className="modal__status" role="status">
              <Check size={14} aria-hidden="true" />
              Saved on board (v{submittedVersion})
            </span>
          ) : null}
          <div className="modal__actions">
            {errorState?.kind === "stale" && (
              <button
                type="button"
                className="submit is-ghost modal__send"
                disabled={Boolean(busy)}
                onClick={() => void refreshReview()}
              >
                {busy === "refresh" ? <LoaderCircle className="spin" size={14} /> : <RefreshCw size={14} />} Refresh
                review
              </button>
            )}
            <button
              type="button"
              className="submit modal__send"
              disabled={!prompt || readOnly || Boolean(busy) || errorState?.kind === "stale"}
              title={
                readOnly
                  ? "Historical rounds are read-only"
                  : errorState?.kind === "stale"
                    ? "Refresh review before submitting"
                    : alreadySubmitted
                      ? "Submit revised answers to the board"
                      : "Save reviewed answers on the board"
              }
              onClick={() => (alreadySubmitted ? setConfirmingResubmit(true) : void submitAnswers())}
            >
              {busy === "submit" ? (
                <LoaderCircle className="spin" size={14} />
              ) : justSubmitted ? (
                <Check size={14} />
              ) : (
                <Send size={14} />
              )}{" "}
              {alreadySubmitted ? "Resubmit answers" : "Submit answers"}
            </button>
          </div>
        </div>
      </div>
      {confirmingResubmit && (
        <ConfirmModal
          title="Resubmit answers for this round?"
          cancelLabel="Cancel resubmission"
          confirmLabel="Submit revision"
          tone="neutral"
          onCancel={() => setConfirmingResubmit(false)}
          onConfirm={async () => {
            setConfirmingResubmit(false);
            await submitAnswers();
          }}
        >
          <p className="delete-modal__note">
            Round {round.number} already has submitted answers (v{submittedVersion}) saved on the board. Resubmitting
            saves a new version (v{submittedVersion + 1}) while preserving earlier versions.
          </p>
        </ConfirmModal>
      )}
    </div>
  );
}
