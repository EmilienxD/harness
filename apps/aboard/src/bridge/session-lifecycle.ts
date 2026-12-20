import type { AgentId, SessionId } from "../domain/contracts.js";
import type { FleetRegistry } from "../domain/fleet.js";
import type { LifecycleObservation, SessionEndReason } from "../platform/lifecycle.js";

export { SESSION_END_REASONS } from "../platform/lifecycle.js";
export type { SessionEndReason } from "../platform/lifecycle.js";

export type LockMarkerProbe = (lockFile: string) => boolean;

export interface SessionRegistration {
  readonly agentId: AgentId;
  readonly sessionId: SessionId;
  readonly lockFile: string;
}

export type SessionStartObservation = Omit<Extract<LifecycleObservation, { readonly type: "start" }>, "type">;
export type SessionEndObservation = Omit<Extract<LifecycleObservation, { readonly type: "end" }>, "type">;

export type SessionEndPhase = "launching" | "live";

export interface ProcessEndedObservation {
  readonly agentId: AgentId;
  readonly sessionId: SessionId;
  readonly lockFile: string;
  readonly phase: SessionEndPhase;
}

export interface SessionProcessMonitorOptions {
  readonly probe: LockMarkerProbe;
  readonly setInterval?: (callback: () => void, intervalMs: number) => unknown;
  readonly clearInterval?: (handle: unknown) => void;
  readonly setTimeout?: (callback: () => void, delayMs: number) => unknown;
  readonly onProcessEnded?: (observation: ProcessEndedObservation) => void;
  readonly debug?: (message: string) => void;
}

const EXIT_CONFIRMATION_DELAYS_MS = [50, 150, 400, 1_000, 2_500] as const;

interface WatchedSession {
  readonly registration: SessionRegistration;
  proven: boolean;
  appeared: boolean;
}

export class SessionProcessMonitor {
  readonly #options: SessionProcessMonitorOptions;
  readonly #watched = new Map<AgentId, WatchedSession>();
  #timer: unknown;

  public constructor(options: SessionProcessMonitorOptions) {
    this.#options = options;
  }

  public start(intervalMs: number): void {
    this.stop();
    const set = this.#options.setInterval ?? ((callback: () => void, ms: number) => setInterval(callback, ms));
    this.#timer = set(() => this.poll(), intervalMs);
    if (typeof this.#timer === "object" && this.#timer !== null && "unref" in this.#timer) {
      (this.#timer as { unref(): void }).unref();
    }
  }

  public stop(): void {
    if (this.#timer === undefined) return;
    const clear = this.#options.clearInterval ?? ((handle: unknown) => clearInterval(handle as NodeJS.Timeout));
    clear(this.#timer);
    this.#timer = undefined;
  }

  public trackLaunch(registration: SessionRegistration): void {
    this.#options.debug?.(`launch agent=${registration.agentId} lock=${registration.lockFile}`);
    this.#watched.set(registration.agentId, { registration, proven: false, appeared: false });
  }

  public track(registration: SessionRegistration): void {
    this.#options.debug?.(`track agent=${registration.agentId} lock=${registration.lockFile}`);
    const existing = this.#watched.get(registration.agentId);
    this.#watched.set(registration.agentId, {
      registration,
      proven: true,
      appeared: existing?.appeared ?? false,
    });
  }

  public untrack(agentId: AgentId): void {
    this.#watched.delete(agentId);
  }

  public registration(agentId: AgentId): SessionRegistration | undefined {
    return this.#watched.get(agentId)?.registration;
  }

  public isTracked(agentId: AgentId): boolean {
    return this.#watched.has(agentId);
  }

  public observe(agentId: AgentId): "live" | "ended" | "missing" {
    const watched = this.#watched.get(agentId);
    if (watched === undefined || !watched.proven) return "missing";
    return this.#options.probe(watched.registration.lockFile) ? "live" : "missing";
  }

  public poll(): void {
    for (const watched of [...this.#watched.values()]) {
      const { registration } = watched;
      if (this.#options.probe(registration.lockFile)) {
        watched.appeared = true;
        continue;
      }
      if (!watched.proven && !watched.appeared) continue;
      const phase: SessionEndPhase = watched.proven ? "live" : "launching";
      this.#options.debug?.(`marker gone agent=${registration.agentId} phase=${phase} lock=${registration.lockFile}`);
      this.#watched.delete(registration.agentId);
      this.#options.onProcessEnded?.({ ...registration, phase });
    }
  }

  public pollSoon(): void {
    const schedule = this.#options.setTimeout ?? ((callback: () => void, ms: number) => setTimeout(callback, ms));
    for (const delay of EXIT_CONFIRMATION_DELAYS_MS) {
      const handle = schedule(() => this.poll(), delay);
      if (typeof handle === "object" && handle !== null && "unref" in handle) {
        (handle as { unref(): void }).unref();
      }
    }
  }
}

export interface SessionEndSettlement {
  settleConversationEnded(agentId: AgentId, reason: SessionEndReason): void;
}

export interface SessionLifecycleServiceOptions {
  readonly fleet: FleetRegistry;
  readonly monitor: SessionProcessMonitor;
  readonly settlement: SessionEndSettlement;
  readonly lockPathFor: (agentId: AgentId) => string;
  readonly onSessionStarted?: (observation: SessionStartObservation) => void;
  readonly setTimeout?: (callback: () => void, delayMs: number) => unknown;
  readonly clearTimeout?: (handle: unknown) => void;
  readonly resumeGraceMs?: number;
}

const RESUME_GRACE_MS = 3_000;

export class SessionLifecycleService {
  readonly #pendingResume = new Map<AgentId, { readonly sessionId: SessionId; readonly timer: unknown }>();

  public constructor(private readonly options: SessionLifecycleServiceOptions) {}

  public sessionStarted(observation: SessionStartObservation): boolean {
    const pending = this.#pendingResume.get(observation.agentId);
    if (pending !== undefined) {
      this.#cancelPendingResume(observation.agentId);
      if (pending.sessionId !== observation.sessionId) this.#settle(observation.agentId, pending.sessionId, "resume");
    }
    const session = this.options.fleet.get(observation.agentId);
    if (session === undefined || session.sessionId !== observation.sessionId) return false;
    this.options.monitor.track({
      agentId: observation.agentId,
      sessionId: observation.sessionId,
      lockFile: this.options.lockPathFor(observation.agentId),
    });
    this.options.onSessionStarted?.(observation);
    return true;
  }

  public sessionEnded(observation: SessionEndObservation): boolean {
    if (observation.reason === "resume") return this.#scheduleResumeSettlement(observation);
    if (observation.reason !== "clear") {
      if (this.options.monitor.isTracked(observation.agentId)) this.options.monitor.pollSoon();
      return false;
    }
    return this.#settle(observation.agentId, observation.sessionId, "clear");
  }

  public dispose(): void {
    for (const agentId of [...this.#pendingResume.keys()]) this.#cancelPendingResume(agentId);
  }

  #scheduleResumeSettlement(observation: SessionEndObservation): boolean {
    if (!this.#settleable(observation.agentId, observation.sessionId)) return false;
    this.#cancelPendingResume(observation.agentId);
    const schedule = this.options.setTimeout ?? ((callback: () => void, ms: number) => setTimeout(callback, ms));
    let timer: unknown;
    timer = schedule(() => {
      if (this.#pendingResume.get(observation.agentId)?.timer !== timer) return;
      this.#pendingResume.delete(observation.agentId);
      this.#settle(observation.agentId, observation.sessionId, "resume");
    }, this.options.resumeGraceMs ?? RESUME_GRACE_MS);
    if (typeof timer === "object" && timer !== null && "unref" in timer) {
      (timer as { unref(): void }).unref();
    }
    this.#pendingResume.set(observation.agentId, { sessionId: observation.sessionId, timer });
    return true;
  }

  #cancelPendingResume(agentId: AgentId): void {
    const pending = this.#pendingResume.get(agentId);
    if (pending === undefined) return;
    this.#pendingResume.delete(agentId);
    const clear = this.options.clearTimeout ?? ((handle: unknown) => clearTimeout(handle as NodeJS.Timeout));
    clear(pending.timer);
  }

  #settleable(agentId: AgentId, sessionId: SessionId): boolean {
    const session = this.options.fleet.get(agentId);
    if (session === undefined || session.sessionId !== sessionId) return false;
    return session.lifecycle.status !== "completed" && session.lifecycle.status !== "failed";
  }

  #settle(agentId: AgentId, sessionId: SessionId, reason: SessionEndReason): boolean {
    if (!this.#settleable(agentId, sessionId)) return false;
    this.options.monitor.untrack(agentId);
    this.options.settlement.settleConversationEnded(agentId, reason);
    return true;
  }
}

export interface SessionStartupProof {
  awaitStarted(agentId: AgentId, sessionId: SessionId, timeoutMs: number): Promise<SessionStartObservation>;
  cancel(agentId: AgentId): void;
  discharge(observation: SessionStartObservation, expectedSessionId?: SessionId): boolean;
}

interface PendingProof {
  readonly agentId: AgentId;
  readonly sessionId: SessionId;
  resolve(registration: SessionStartObservation): void;
  reject(error: Error): void;
  timer: unknown;
}

export class SessionStartupProofs implements SessionStartupProof {
  readonly #pending = new Map<AgentId, PendingProof>();
  readonly #setTimeout: (callback: () => void, ms: number) => unknown;
  readonly #clearTimeout: (handle: unknown) => void;

  public constructor(options?: {
    readonly setTimeout?: (callback: () => void, ms: number) => unknown;
    readonly clearTimeout?: (handle: unknown) => void;
  }) {
    this.#setTimeout = options?.setTimeout ?? ((callback, ms) => setTimeout(callback, ms));
    this.#clearTimeout = options?.clearTimeout ?? ((handle) => clearTimeout(handle as NodeJS.Timeout));
  }

  public awaitStarted(agentId: AgentId, sessionId: SessionId, timeoutMs: number): Promise<SessionStartObservation> {
    this.cancel(agentId);
    return new Promise<SessionStartObservation>((resolve, reject) => {
      const pending: PendingProof = {
        agentId,
        sessionId,
        resolve: (registration) => {
          this.#clear(pending);
          resolve(registration);
        },
        reject: (error) => {
          this.#clear(pending);
          reject(error);
        },
        timer: undefined,
      };
      pending.timer = this.#setTimeout(() => {
        pending.reject(new SessionStartTimeoutError(agentId, timeoutMs));
      }, timeoutMs);
      this.#pending.set(agentId, pending);
    });
  }

  public discharge(observation: SessionStartObservation, expectedSessionId: SessionId = observation.sessionId): boolean {
    const pending = this.#pending.get(observation.agentId);
    if (pending === undefined || pending.sessionId !== expectedSessionId) return false;
    pending.resolve(observation);
    return true;
  }

  public cancel(agentId: AgentId): void {
    const pending = this.#pending.get(agentId);
    if (pending === undefined) return;
    this.#clear(pending);
    pending.reject(new SessionStartCancelledError(agentId));
  }

  #clear(pending: PendingProof): void {
    this.#clearTimeout(pending.timer);
    if (this.#pending.get(pending.agentId) === pending) this.#pending.delete(pending.agentId);
  }
}

export class SessionStartTimeoutError extends Error {
  public constructor(
    public readonly agentId: AgentId,
    public readonly timeoutMs: number,
  ) {
    super(`Agent session did not start within ${Math.round(timeoutMs / 1000)}s; no lifecycle start observation arrived. Check the terminal for a CLI error.`);
    this.name = "SessionStartTimeoutError";
  }
}

export class SessionStartCancelledError extends Error {
  public constructor(public readonly agentId: AgentId) {
    super(`Startup wait for agent ${agentId} was cancelled`);
    this.name = "SessionStartCancelledError";
  }
}
