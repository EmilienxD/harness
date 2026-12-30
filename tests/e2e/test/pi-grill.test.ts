import test from "node:test";
import { runPiGrill } from "../tools/pi-grill/run.js";

test("Pi portable grill installs skills-only, ignores unrelated turns, publishes assets, waits for answers, handles stale submissions and uninstalls cleanly", { timeout: 150_000 }, async () => {
  await runPiGrill({ scope: "project", faults: true });
});

test("Pi portable grill supports user installation and JSON mode", { timeout: 150_000 }, async () => {
  await runPiGrill({ scope: "user", mode: "json", faults: true });
});
