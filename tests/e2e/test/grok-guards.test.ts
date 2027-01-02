import test from "node:test";
import {
  runGrokCoexistenceDedupUninstallJourney,
  runGrokCommandGuardJourney,
  runGrokDesktopNotificationJourney,
  runGrokNoNewDocumentsJourney,
  runGrokPreferFewerCommentsJourney,
} from "../tools/grok-guards/run.js";

test("real Grok Build command-guard allows safe commands, denies dangerous commands, and fails closed on malformed policy and hook crash", { timeout: 120_000 }, async () => {
  await runGrokCommandGuardJourney();
});

test("real Grok Build no-new-documents blocks Write and Shell creations, handles zero-inference draft commands, and flushes PostToolUse notices", { timeout: 120_000 }, async () => {
  await runGrokNoNewDocumentsJourney();
});

test("real Grok Build prefer-fewer-comments preserves bytes, injects advisories for Write, StrReplace, and Shell, and honors cooldown", { timeout: 120_000 }, async () => {
  await runGrokPreferFewerCommentsJourney();
});

test("real Grok Build enable-desktop-notification toggles with zero inference and fires Stop exactly once", { timeout: 120_000 }, async () => {
  await runGrokDesktopNotificationJourney();
});

test("real Grok Build coexisting guards deduplicate across surfaces in space paths, require folder trust, and uninstall cleanly", { timeout: 150_000 }, async () => {
  await runGrokCoexistenceDedupUninstallJourney();
});
