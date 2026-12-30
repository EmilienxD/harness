import test from "node:test";
import { runGrillSessionDirectoryJourney } from "../tools/grill-session-directory/run.js";

test("real Codex installs portable Grill without hooks, stays silent on unrelated turns, and publishes with project config from a child directory", { timeout: 120_000 }, runGrillSessionDirectoryJourney);
