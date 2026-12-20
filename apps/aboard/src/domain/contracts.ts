export const AGENT_TYPES = [
  "interactive",
  "explore",
  "prototype",
  "websearch",
  "brainstorm",
  "general",
  "address",
  "review",
] as const;

export type AgentType = (typeof AGENT_TYPES)[number];
export type ExecutionMode = "interactive" | "auto" | "auto-run" | "loop";
export type PromptAuthority = "auto-run" | "delegation" | "user";

export const LAUNCHABLE_AGENT_TYPES = AGENT_TYPES;

export const INTERACTIVE_AGENT_TYPES = ["interactive"] as const;

export function isInteractiveAgentType(type: AgentType): boolean {
  return (INTERACTIVE_AGENT_TYPES as readonly AgentType[]).includes(type);
}

export const NAMED_BUILTIN_AGENT_TYPES = ["explore"] as const;

export function isNamedBuiltinAgentType(type: AgentType): boolean {
  return (NAMED_BUILTIN_AGENT_TYPES as readonly AgentType[]).includes(type);
}

export const AUTO_RUN_WORKER_TYPES = ["address", "review"] as const;

export function isAutoRunWorkerType(type: AgentType): boolean {
  return (AUTO_RUN_WORKER_TYPES as readonly AgentType[]).includes(type);
}

export const NON_RESTORABLE_PERSISTED_AGENT_TYPES = ["explore"] as const;

export function isNonRestorablePersistedAgentType(type: AgentType): boolean {
  return (NON_RESTORABLE_PERSISTED_AGENT_TYPES as readonly AgentType[]).includes(type);
}

export function isAutomatedAgentType(type: AgentType): boolean {
  return type === "explore" || isAutoRunWorkerType(type);
}

export function isHeadlessExecution(type: AgentType, mode: ExecutionMode | undefined): boolean {
  return mode === "auto" || (mode === "auto-run" && !isAutoRunWorkerType(type));
}

export type AgentId = string & { readonly __brand: "AgentId" };
export type SessionId = string & { readonly __brand: "SessionId" };
export type TerminalId = string & { readonly __brand: "TerminalId" };
export type IsoTimestamp = string & { readonly __brand: "IsoTimestamp" };
export const AGENT_PLATFORM_IDS = ["claude", "chatgpt", "pi"] as const;

export function agentPlatformName(platform: AgentPlatformId): string {
  return ({ claude: "Claude", chatgpt: "Codex", pi: "Pi" } as const)[platform];
}
export type AgentPlatformId = (typeof AGENT_PLATFORM_IDS)[number];

export interface AgentIdentity {
  readonly agentId: AgentId;
  readonly type: AgentType;
}

export function agentLabel(identity: AgentIdentity): string {
  return `aboard-${identity.type}-${identity.agentId}`;
}

export interface TerminalReference {
  readonly terminalId: TerminalId;
  readonly name: string;
}

export interface AgentTelemetry {
  readonly totalTokens: number;
  readonly totalDurationMs: number;
  readonly totalToolUseCount: number;
  readonly compactionCount: number;
  readonly resolvedModel?: string;
  readonly usage?: AgentTokenUsage;
}

export interface AgentTokenUsage {
  readonly inputTokens?: number;
  readonly outputTokens?: number;
  readonly cacheCreationInputTokens?: number;
  readonly cacheReadInputTokens?: number;
}


export const WORKER_FAILURE_TYPES = [
  "crashed",
  "context-exhausted",
  "permission-denied",
  "no-commit",
  "timeout",
  "killed",
] as const;

export type WorkerFailureType = (typeof WORKER_FAILURE_TYPES)[number];

interface WorkerFailureDetails {
  readonly exitCode: number | null;
  readonly lastAssistantMessage: string | null;
}

export type WorkerFailure =
  | ({ readonly type: "crashed" } & WorkerFailureDetails)
  | ({ readonly type: "context-exhausted" } & WorkerFailureDetails)
  | ({ readonly type: "permission-denied" } & WorkerFailureDetails)
  | ({ readonly type: "no-commit" } & WorkerFailureDetails)
  | ({ readonly type: "timeout" } & WorkerFailureDetails)
  | ({ readonly type: "killed" } & WorkerFailureDetails);

export type AgentLifecycle =
  | { readonly status: "starting"; readonly startedAt: IsoTimestamp }
  | { readonly status: "running"; readonly startedAt: IsoTimestamp }
  | { readonly status: "awaiting-user"; readonly startedAt: IsoTimestamp }
  | {
      readonly status: "completed";
      readonly startedAt: IsoTimestamp;
      readonly finishedAt: IsoTimestamp;
      readonly exitCode: number;
      readonly lastAssistantMessage: string | null;
    }
  | {
      readonly status: "failed";
      readonly startedAt: IsoTimestamp;
      readonly finishedAt: IsoTimestamp;
      readonly failure: WorkerFailure;
    };

export type ResultDelivery =
  | { readonly mode: "tool-result" }
  | { readonly mode: "none" };

export type WorkerResult =
  | {
      readonly outcome: "succeeded";
      readonly exitCode: number;
      readonly lastAssistantMessage: string;
      readonly telemetry: AgentTelemetry;
    }
  | {
      readonly outcome: "failed";
      readonly failure: WorkerFailure;
      readonly telemetry: AgentTelemetry;
    };

export interface AgentSession {
  readonly platform: AgentPlatformId;
  readonly identity: AgentIdentity;
  readonly sessionId: SessionId;
  readonly sessionBinding: "provisional" | "bound";
  readonly title?: string;
  readonly terminal: TerminalReference;
  readonly lifecycle: AgentLifecycle;
  readonly resultDelivery: ResultDelivery;
  readonly executionMode?: ExecutionMode;
  readonly attended?: true;
  readonly telemetry: AgentTelemetry;
  readonly chromeEnabled?: true;
  readonly issueNumbers?: readonly number[];
  readonly cwd?: string;
  readonly autoRunRestricted?: true;
  readonly compactSummaries?: readonly string[];
  readonly lastObservedAssistantMessage?: string;
  readonly lastResult?: WorkerResult;
}


export function assertNever(value: never): never {
  throw new Error(`Unhandled domain variant: ${JSON.stringify(value)}`);
}
