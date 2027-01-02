import { execFile, spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { delimiter, join, resolve } from "node:path";
import readline from "node:readline";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

const ALLOWED_OS_ENV_KEYS = new Set([
  "path",
  "pathext",
  "systemroot",
  "systemdrive",
  "windir",
  "comspec",
  "programfiles",
  "programfiles(x86)",
  "lang",
  "lc_all",
  "term",
]);

export interface GrokHomeOptions {
  readonly root: string;
  readonly baseUrl: string;
  readonly model?: string;
  readonly envKey?: string;
  readonly trustedProjects?: readonly string[];
  readonly cursorHookEntries?: boolean;
  readonly compatCursorHooks?: boolean;
  readonly compatCursorSkills?: boolean;
  readonly extraConfig?: readonly string[];
}

export interface GrokProcessResult {
  readonly code: number | null;
  readonly stdout: string;
  readonly stderr: string;
  readonly timedOut: boolean;
}

export interface GrokPromptOptions {
  readonly cwd: string;
  readonly env: NodeJS.ProcessEnv;
  readonly prompt: string;
  readonly leaderSocket: string;
  readonly trust?: boolean;
  readonly resumeSessionId?: string;
  readonly sessionId?: string;
  readonly model?: string;
  readonly timeoutMs?: number;
  readonly extraArgs?: readonly string[];
}

export interface GrokPromptResult {
  readonly code: number | null;
  readonly stderr: string;
  readonly timedOut: boolean;
  readonly events: readonly Record<string, unknown>[];
  readonly endEvent: Record<string, unknown> | undefined;
  readonly text: string;
  readonly sessionId: string | null;
}

export function locateGrokCli(): string {
  const pathKey = Object.keys(process.env).find((key) => key.toLowerCase() === "path") ?? "PATH";
  const entries = (process.env[pathKey] ?? "").split(delimiter).filter(Boolean);
  const candidates = process.platform === "win32"
    ? ["grok.exe", "grok.cmd", "grok"]
    : ["grok"];
  for (const dir of entries) {
    const cleanDir = dir.replace(/^"|"$/gu, "");
    for (const name of candidates) {
      const candidate = join(cleanDir, name);
      if (existsSync(candidate)) return resolve(candidate);
    }
  }
  const fallback = process.platform === "win32"
    ? join(homedir(), ".grok", "bin", "grok.exe")
    : join(homedir(), ".grok", "bin", "grok");
  if (existsSync(fallback)) return resolve(fallback);
  throw new Error("Could not locate grok CLI on PATH or under ~/.grok/bin");
}

export async function validateGrokCli(): Promise<{ readonly executable: string; readonly version: string }> {
  const executable = locateGrokCli();
  const version = (await execFileAsync(executable, ["--version"], { windowsHide: true, encoding: "utf8", timeout: 15_000 })).stdout.trim();
  if (!/^grok\s+2\./u.test(version)) {
    throw new Error(`Grok CLI >= 2.0 is required; found ${JSON.stringify(version)}`);
  }
  return { executable, version };
}

export function isolatedGrokEnvironment(options: {
  readonly home: string;
  readonly grokHome: string;
  readonly tempDir: string;
  readonly stateDir: string;
  readonly apiKey?: string;
  readonly envKey?: string;
  readonly extra?: Record<string, string | undefined>;
}): NodeJS.ProcessEnv {
  const base: NodeJS.ProcessEnv = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (value !== undefined && ALLOWED_OS_ENV_KEYS.has(key.toLowerCase())) {
      base[key] = value;
    }
  }
  const xdgConfig = join(options.home, ".config");
  const xdgData = join(options.home, ".local", "share");
  const xdgCache = join(options.home, ".cache");
  const env: NodeJS.ProcessEnv = {
    ...base,
    HOME: options.home,
    USERPROFILE: options.home,
    APPDATA: join(options.home, "AppData", "Roaming"),
    LOCALAPPDATA: join(options.home, "AppData", "Local"),
    XDG_CONFIG_HOME: xdgConfig,
    XDG_DATA_HOME: xdgData,
    XDG_CACHE_HOME: xdgCache,
    TEMP: options.tempDir,
    TMP: options.tempDir,
    TMPDIR: options.tempDir,
    GROK_HOME: options.grokHome,
    HARNESS_STATE_DIR: options.stateDir,
    GROK_DISABLE_AUTOUPDATER: "1",
    HTTP_PROXY: "http://127.0.0.1:1",
    HTTPS_PROXY: "http://127.0.0.1:1",
    ALL_PROXY: "http://127.0.0.1:1",
    NO_PROXY: "127.0.0.1,localhost",
    ...(options.apiKey !== undefined ? { [options.envKey ?? "HARNESS_E2E_GROK_KEY"]: options.apiKey } : {}),
  };
  if (options.extra) {
    for (const [key, value] of Object.entries(options.extra)) {
      if (value === undefined) {
        delete env[key];
      } else {
        env[key] = value;
      }
    }
  }
  return env;
}

export async function prepareGrokHome(options: GrokHomeOptions): Promise<{ readonly home: string; readonly grokHome: string; readonly tempDir: string; readonly stateDir: string }> {
  const home = join(options.root, "home");
  const grokHome = join(home, ".grok");
  const tempDir = join(options.root, "temp");
  const stateDir = join(options.root, "harness-state");
  await Promise.all([
    mkdir(grokHome, { recursive: true }),
    mkdir(tempDir, { recursive: true }),
    mkdir(stateDir, { recursive: true }),
    mkdir(join(home, "AppData", "Roaming"), { recursive: true }),
    mkdir(join(home, "AppData", "Local"), { recursive: true }),
  ]);
  const model = options.model ?? "grok-e2e";
  const envKey = options.envKey ?? "HARNESS_E2E_GROK_KEY";
  const lines = [
    "[cli]",
    "auto_update = false",
    "show_tips = false",
    "[models]",
    `default = ${JSON.stringify(model)}`,
    "max_retries = 0",
    `[model.${JSON.stringify(model)}]`,
    `model = ${JSON.stringify(model)}`,
    `base_url = ${JSON.stringify(options.baseUrl)}`,
    `env_key = ${JSON.stringify(envKey)}`,
    'api_backend = "responses"',
    "max_retries = 0",
  ];
  if (options.cursorHookEntries !== undefined) {
    lines.push("[features]", `cursor_hook_entries = ${options.cursorHookEntries ? "true" : "false"}`);
  }
  if (options.compatCursorHooks !== undefined || options.compatCursorSkills !== undefined) {
    lines.push("[compat.cursor]");
    if (options.compatCursorHooks !== undefined) {
      lines.push(`hooks = ${options.compatCursorHooks ? "true" : "false"}`);
    }
    if (options.compatCursorSkills !== undefined) {
      lines.push(`skills = ${options.compatCursorSkills ? "true" : "false"}`);
    }
  }
  if (options.extraConfig?.length) {
    lines.push(...options.extraConfig);
  }
  lines.push("");
  await writeFile(join(grokHome, "config.toml"), lines.join("\n"), "utf8");
  if (options.trustedProjects?.length) {
    const trustedLines = options.trustedProjects.flatMap((project) => [
      `[folders.'${resolve(project)}']`,
      "trusted = true",
      "decided_at = 1798880000",
      "",
    ]);
    await writeFile(join(grokHome, "trusted_folders.toml"), trustedLines.join("\n"), "utf8");
  }
  return { home, grokHome, tempDir, stateDir };
}

export function runGrok(args: readonly string[], cwd: string, env: NodeJS.ProcessEnv, timeoutMs = 120_000): Promise<GrokProcessResult> {
  const executable = locateGrokCli();
  return new Promise((resolvePromise, reject) => {
    const child = spawn(executable, [...args], { cwd, env, shell: false, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
    const stdout: Buffer[] = [];
    const stderr: Buffer[] = [];
    let timedOut = false;
    child.stdout.on("data", (chunk: Buffer) => stdout.push(chunk));
    child.stderr.on("data", (chunk: Buffer) => stderr.push(chunk));
    const timeout = setTimeout(() => { timedOut = true; child.kill(); }, timeoutMs);
    child.once("error", (error) => { clearTimeout(timeout); reject(error); });
    child.once("close", (code) => {
      clearTimeout(timeout);
      resolvePromise({ code, stdout: Buffer.concat(stdout).toString("utf8"), stderr: Buffer.concat(stderr).toString("utf8"), timedOut });
    });
  });
}

export async function runGrokInspect(options: {
  readonly cwd: string;
  readonly env: NodeJS.ProcessEnv;
  readonly trust?: boolean;
  readonly timeoutMs?: number;
}): Promise<Record<string, unknown>> {
  const args = [
    ...(options.trust ? ["--trust"] : []),
    "--cwd",
    options.cwd,
    "inspect",
    "--json",
  ];
  const result = await runGrok(args, options.cwd, options.env, options.timeoutMs ?? 30_000);
  if (result.timedOut || result.code !== 0) {
    throw new Error(`grok inspect failed (code=${String(result.code)}, timedOut=${String(result.timedOut)}): ${redactGrokProcessError(result.stderr)}`);
  }
  return JSON.parse(result.stdout) as Record<string, unknown>;
}

export async function runGrokPrompt(options: GrokPromptOptions): Promise<GrokPromptResult> {
  const args = [
    ...(options.trust ? ["--trust"] : []),
    "--no-leader",
    "--leader-socket",
    options.leaderSocket,
    "--no-memory",
    "--no-subagents",
    "--disable-web-search",
    "--always-approve",
    "--output-format",
    "streaming-json",
    "--cwd",
    options.cwd,
    ...(options.model ? ["-m", options.model] : []),
    ...(options.sessionId ? ["-s", options.sessionId] : []),
    ...(options.resumeSessionId ? ["-r", options.resumeSessionId] : []),
    ...(options.extraArgs ?? []),
    "-p",
    options.prompt,
  ];
  const result = await runGrok(args, options.cwd, options.env, options.timeoutMs ?? 90_000);
  const events: Record<string, unknown>[] = [];
  for (const line of result.stdout.split(/\r?\n/u)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const parsed = JSON.parse(trimmed) as unknown;
      if (typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)) {
        events.push(parsed as Record<string, unknown>);
      }
    } catch { }
  }
  const endEvent = [...events].reverse().find((event) => event.type === "end");
  const text = events
    .filter((event) => event.type === "text" && typeof event.data === "string")
    .map((event) => event.data as string)
    .join("");
  const sessionId = typeof endEvent?.sessionId === "string" ? endEvent.sessionId : null;
  return { code: result.code, stderr: result.stderr, timedOut: result.timedOut, events, endEvent, text, sessionId };
}

export async function runGrokAcpInitialize(options: {
  readonly cwd: string;
  readonly env: NodeJS.ProcessEnv;
  readonly leaderSocket: string;
  readonly timeoutMs?: number;
}): Promise<{ readonly code: number | null; readonly protocolVersion: unknown; readonly result: Record<string, unknown> }> {
  const executable = locateGrokCli();
  const child = spawn(
    executable,
    ["agent", "--no-leader", "--leader-socket", options.leaderSocket, "stdio"],
    { cwd: options.cwd, env: options.env, shell: false, windowsHide: true, stdio: ["pipe", "pipe", "pipe"] },
  );
  const stderrChunks: Buffer[] = [];
  child.stderr.on("data", (chunk: Buffer) => stderrChunks.push(chunk));
  const rl = readline.createInterface({ input: child.stdout });
  const timeoutMs = options.timeoutMs ?? 30_000;
  try {
    const initResponse = await new Promise<Record<string, unknown>>((resolvePromise, reject) => {
      const timer = setTimeout(() => reject(new Error("grok agent stdio initialize timed out")), timeoutMs);
      rl.on("line", (line) => {
        const trimmed = line.trim();
        if (!trimmed) return;
        let parsed: Record<string, unknown>;
        try {
          parsed = JSON.parse(trimmed) as Record<string, unknown>;
        } catch {
          return;
        }
        if (parsed.id === 1) {
          clearTimeout(timer);
          if (parsed.error) {
            reject(new Error(`grok agent initialize error: ${JSON.stringify(parsed.error)}`));
          } else {
            resolvePromise((parsed.result ?? {}) as Record<string, unknown>);
          }
        }
      });
      child.once("error", (error) => { clearTimeout(timer); reject(error); });
      child.once("exit", (code) => {
        clearTimeout(timer);
        reject(new Error(`grok agent stdio exited early with code ${String(code)}: ${redactGrokProcessError(Buffer.concat(stderrChunks).toString("utf8"))}`));
      });
      child.stdin.write(`${JSON.stringify({
        jsonrpc: "2.0",
        id: 1,
        method: "initialize",
        params: {
          protocolVersion: 1,
          clientCapabilities: { fs: { readTextFile: true, writeTextFile: true }, terminal: true },
        },
      })}\n`);
    });
    child.stdin.end();
    const code = await new Promise<number | null>((resolvePromise, reject) => {
      const timer = setTimeout(() => {
        child.kill();
        reject(new Error("grok agent stdio did not exit after stdin closed"));
      }, 15_000);
      child.once("close", (exitCode) => {
        clearTimeout(timer);
        resolvePromise(exitCode);
      });
    });
    return { code, protocolVersion: initResponse.protocolVersion, result: initResponse };
  } finally {
    rl.close();
    if (child.exitCode === null && !child.killed) {
      child.kill();
    }
  }
}

export function redactGrokProcessError(stderr: string): string {
  return stderr
    .replace(/Bearer\s+\S+/giu, "Bearer [redacted]")
    .replace(/(?:aboard|harness)-e2e-[a-f0-9]+/giu, "[redacted]")
    .slice(0, 1000)
    .trim() || "no stderr";
}
