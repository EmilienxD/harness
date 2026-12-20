
import {

  isNonRestorablePersistedAgentType,
  type AgentId,
  type AgentPlatformId,
  type AgentSession,
  type AgentType,
  type IsoTimestamp,
  type SessionId,
  type TerminalId,
} from "./contracts.js";

export const ACTIVITY_LIMIT = 20;

const TERMINAL_NAME_PREFIX = "aboard: ";

export type AgentOutcome =
  | "succeeded"
  | "failed"
  | "cancelled"
  | "ended"
  | "killed"
  | "launch-failed"
  | "interrupted";

export type RunOutcome =
  | "started"
  | "resumed"
  | "succeeded"
  | "cancelled"
  | "interrupted"
  | "failed"
  | "discarded";

export interface ReopenableSession {
  readonly executionMode?: import("./contracts.js").ExecutionMode;
  readonly platform: AgentPlatformId;
  readonly sessionId: SessionId;
  readonly issueNumbers?: readonly number[];
  readonly chromeEnabled?: true;
  readonly cwd?: string;
  readonly autoRunRestricted?: true;
}

export interface AgentActivityEntry {
  readonly kind: "agent";
  readonly id: string;
  readonly at: IsoTimestamp;
  readonly agentId: AgentId;
  readonly type: AgentType;
  readonly description: string;
  readonly title?: string;
  readonly outcome: AgentOutcome;
  readonly durationMs?: number;
  readonly reason?: string;
  readonly issueNumbers?: readonly number[];
  readonly pullRequest?: number;
  readonly terminalId?: TerminalId;
  readonly reopen?: ReopenableSession;

}

export interface RunActivityEntry {
  readonly kind: "run";
  readonly id: string;
  readonly at: IsoTimestamp;
  readonly runId: string;
  readonly attempt: number;
  readonly outcome: RunOutcome;
  readonly durationMs?: number;
  readonly completedIssues?: number;
  readonly totalIssues?: number;
  readonly currentIssue?: number;
  readonly reason?: string;
  readonly issueNumbers?: readonly number[];
  readonly pullRequest?: number;
}

export type ActivityEntry = AgentActivityEntry | RunActivityEntry;

export interface ActivityDto {
  readonly version: 1;
  readonly entries: readonly ActivityEntry[];
}

export const EMPTY_ACTIVITY: ActivityDto = { version: 1, entries: [] };

export function isReopenableType(type: AgentType): boolean {
  return !isNonRestorablePersistedAgentType(type);
}

export function isInteractiveLaunch(session: AgentSession): boolean {
  return session.attended === true && isReopenableType(session.identity.type);
}

export function canReopenSession(session: AgentSession): boolean {
  return isReopenableType(session.identity.type);
}

export function shouldRecordEndedSession(session: AgentSession, conversationStarted: boolean): boolean {
  return !isInteractiveLaunch(session) || conversationStarted;
}

export function describeTerminalName(name: string): string {
  return name.startsWith(TERMINAL_NAME_PREFIX) ? name.slice(TERMINAL_NAME_PREFIX.length) : name;
}

export function agentEntryId(agentId: AgentId, outcome: AgentOutcome): string {
  return `agent:${agentId}:${outcome}`;
}

export function runEntryId(runId: string, attempt: number, outcome: RunOutcome): string {
  return `run:${runId}:${attempt}:${outcome}`;
}

export function agentActivity(
  session: AgentSession,
  outcome: AgentOutcome,
  at: IsoTimestamp,
  options: { readonly reason?: string; readonly terminalId?: TerminalId; readonly conversationStarted?: boolean } = {},
): AgentActivityEntry {
  const reopenable = canReopenSession(session) && options.conversationStarted !== false;

  const durationMs = elapsedMs(session.lifecycle.startedAt, at);
  const launchFacts: ReopenableSession = {
    ...(session.executionMode === undefined ? {} : { executionMode: session.executionMode }),
    platform: session.platform,
    sessionId: session.sessionId,
    ...(session.issueNumbers === undefined ? {} : { issueNumbers: session.issueNumbers }),
    ...(session.chromeEnabled === true ? { chromeEnabled: true as const } : {}),
    ...(session.cwd === undefined ? {} : { cwd: session.cwd }),
    ...(session.autoRunRestricted === true ? { autoRunRestricted: true as const } : {}),
  };
  return {
    kind: "agent",
    id: agentEntryId(session.identity.agentId, outcome),
    at,
    agentId: session.identity.agentId,
    type: session.identity.type,
    description: describeTerminalName(session.terminal.name),
    ...(session.title === undefined ? {} : { title: session.title }),
    outcome,
    ...(durationMs === undefined ? {} : { durationMs }),
    ...(options.reason === undefined ? {} : { reason: options.reason }),
    ...(session.issueNumbers === undefined ? {} : { issueNumbers: session.issueNumbers }),
    ...(options.terminalId === undefined ? {} : { terminalId: options.terminalId }),
    ...(reopenable ? { reopen: launchFacts } : {}),
  };
}

export function runActivity(
  input: {
    readonly runId: string;
    readonly attempt: number;
    readonly outcome: RunOutcome;
    readonly at: IsoTimestamp;
    readonly reason?: string;
    readonly issueNumbers?: readonly number[];
    readonly pullRequest?: number;
    readonly durationMs?: number;
    readonly completedIssues?: number;
    readonly totalIssues?: number;
    readonly currentIssue?: number;
  },
): RunActivityEntry {
  return {
    kind: "run",
    id: runEntryId(input.runId, input.attempt, input.outcome),
    at: input.at,
    runId: input.runId,
    attempt: input.attempt,
    outcome: input.outcome,
    ...(input.durationMs === undefined ? {} : { durationMs: input.durationMs }),
    ...(input.completedIssues === undefined ? {} : { completedIssues: input.completedIssues }),
    ...(input.totalIssues === undefined ? {} : { totalIssues: input.totalIssues }),
    ...(input.currentIssue === undefined ? {} : { currentIssue: input.currentIssue }),
    ...(input.reason === undefined ? {} : { reason: input.reason }),
    ...(input.issueNumbers === undefined ? {} : { issueNumbers: input.issueNumbers }),
    ...(input.pullRequest === undefined ? {} : { pullRequest: input.pullRequest }),
  };
}

export function appendActivity(
  store: ActivityDto | undefined,
  entry: ActivityEntry,
  limit: number = ACTIVITY_LIMIT,
): ActivityDto {
  const previous = (store ?? EMPTY_ACTIVITY).entries.filter((existing) => {
    if (existing.id === entry.id) return false;
    if (
      entry.kind === "run" && existing.kind === "run"
      && entry.runId === existing.runId && entry.attempt === existing.attempt
      && entry.outcome !== "started" && entry.outcome !== "resumed"
      && (existing.outcome === "started" || existing.outcome === "resumed")
    ) return false;
    return true;
  });
  return { version: 1, entries: [entry, ...previous].slice(0, Math.max(limit, 0)) };
}

function elapsedMs(startedAt: IsoTimestamp, endedAt: IsoTimestamp): number | undefined {
  const elapsed = Date.parse(endedAt) - Date.parse(startedAt);
  return Number.isFinite(elapsed) && elapsed >= 0 ? elapsed : undefined;
}

export function hasReopenableEntries(store: ActivityDto | undefined): boolean {
  return (store ?? EMPTY_ACTIVITY).entries.some((entry) => entry.kind === "agent" && entry.reopen !== undefined);
}


export type ReopenOrigin =
  | "live"
  | "ended"
  | "native";

export interface ReopenCandidate {
  readonly executionMode?: import("./contracts.js").ExecutionMode;
  readonly platform: AgentPlatformId;
  readonly agentId: AgentId;
  readonly type: AgentType;
  readonly sessionId: SessionId;
  readonly description: string;
  readonly title?: string;
  readonly origin: ReopenOrigin;
  readonly at: IsoTimestamp;
  readonly terminalId?: TerminalId;
  readonly issueNumbers?: readonly number[];
  readonly chromeEnabled?: boolean;
  readonly cwd?: string;
  readonly autoRunRestricted?: true;
}

export function reopenCandidates(
  store: ActivityDto | undefined,
  fleetSessions: readonly AgentSession[],
  isTerminalOpen: (terminalId: TerminalId) => boolean,
): readonly ReopenCandidate[] {
  const candidates = new Map<AgentId, ReopenCandidate>();
  for (const session of fleetSessions) {
    const type = session.identity.type;
    if (!canReopenSession(session) || !isReopenableType(type)) continue;
    if (!isTerminalOpen(session.terminal.terminalId)) continue;
    candidates.set(session.identity.agentId, {
      ...(session.executionMode === undefined ? {} : { executionMode: session.executionMode }),
      platform: session.platform,
      agentId: session.identity.agentId,
      type,
      sessionId: session.sessionId,
      description: describeTerminalName(session.terminal.name),
      ...(session.title === undefined ? {} : { title: session.title }),
      origin: "live",
      at: session.lifecycle.startedAt,
      terminalId: session.terminal.terminalId,
      ...(session.issueNumbers === undefined ? {} : { issueNumbers: session.issueNumbers }),
      ...(session.chromeEnabled === true ? { chromeEnabled: true } : {}),
      ...(session.cwd === undefined ? {} : { cwd: session.cwd }),
      ...(session.autoRunRestricted === true ? { autoRunRestricted: true as const } : {}),
    });
  }
  for (const entry of (store ?? EMPTY_ACTIVITY).entries) {
    if (entry.kind !== "agent" || entry.reopen === undefined) continue;
    if (!isReopenableType(entry.type) || candidates.has(entry.agentId)) continue;
    candidates.set(entry.agentId, {
      ...(entry.reopen.executionMode === undefined ? {} : { executionMode: entry.reopen.executionMode }),
      platform: entry.reopen.platform,
      agentId: entry.agentId,
      type: entry.type,
      sessionId: entry.reopen.sessionId,
      description: entry.description,
      ...(entry.title === undefined ? {} : { title: entry.title }),
      origin: "ended",
      at: entry.at,
      ...(entry.reopen.issueNumbers === undefined ? {} : { issueNumbers: entry.reopen.issueNumbers }),
      ...(entry.reopen.chromeEnabled === true ? { chromeEnabled: true } : {}),
      ...(entry.reopen.cwd === undefined ? {} : { cwd: entry.reopen.cwd }),
      ...(entry.reopen.autoRunRestricted === true ? { autoRunRestricted: true as const } : {}),
    });
  }
  return [...candidates.values()].sort((left, right) => right.at.localeCompare(left.at));
}

export function describeActivity(entry: ActivityEntry): string {
  if (entry.kind === "run") {
    switch (entry.outcome) {
      case "started": return "auto-run started";
      case "resumed": return `auto-run resumed (attempt ${entry.attempt})`;
      case "succeeded": return "auto-run finished";
      case "cancelled": return "auto-run stopped by you";
      case "interrupted": return "auto-run interrupted";
      case "failed": return "auto-run failed";
      case "discarded": return "auto-run discarded";
    }
  }
  switch (entry.outcome) {
    case "succeeded": return `${entry.type} finished`;
    case "failed": return `${entry.type} failed`;
    case "cancelled": return `${entry.type} cancelled`;
    case "ended": return `${entry.type} conversation ended`;
    case "killed": return `${entry.type} terminal closed`;
    case "launch-failed": return `${entry.type} could not start`;
    case "interrupted": return `${entry.type} interrupted`;
  }
}
