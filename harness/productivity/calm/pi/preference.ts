
import { randomUUID } from "node:crypto";
import {
  mkdirSync,
  readFileSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import * as PiCodingAgent from "@earendil-works/pi-coding-agent";

export const CALM_PREFERENCE_FILE_NAME = "calm";

export function calmAgentDir(): string {
  if (typeof PiCodingAgent.getAgentDir === "function") return PiCodingAgent.getAgentDir();
  const envDir = process.env.PI_CODING_AGENT_DIR?.trim();
  if (envDir) return envDir;
  return join(homedir(), ".pi", "agent");
}

export function calmPreferencePath(): string {
  return join(calmAgentDir(), CALM_PREFERENCE_FILE_NAME);
}

export function loadCalmPreference(): boolean {
  try {
    return readFileSync(calmPreferencePath(), "utf8").trim() === "on";
  } catch {
    return false;
  }
}

export function persistCalmPreference(active: boolean): void {
  const path = calmPreferencePath();
  try {
    mkdirSync(dirname(path), { recursive: true });
    const temporaryPath = `${path}.${process.pid}.${randomUUID()}.tmp`;
    try {
      writeFileSync(temporaryPath, active ? "on\n" : "off\n", {
        encoding: "utf8",
        flag: "wx",
        mode: 0o600,
      });
      renameSync(temporaryPath, path);
    } finally {
      rmSync(temporaryPath, { force: true });
    }
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    throw new Error(`Pi Calm could not persist its preference to ${path}: ${reason}`);
  }
}
