import { test } from "node:test";
import { runPiIssueReaders, runPiIssueWriters } from "../tools/pi-issues/run.js";

for (const scope of ["project", "user"] as const) {
  test(`Pi issue readers ${scope}: standalone skills run explicit context CLI for address, review, and strict checks`, { timeout: 120_000 }, async () => {
    await runPiIssueReaders(scope, scope === "project" ? "json" : "rpc");
  });
  test(`Pi issue writers ${scope}: draft and continue in a fresh session (${scope === "project" ? "preview, clarify, refuse stale digest, approve edits" : "explicit direct publication"})`, { timeout: 120_000 }, async () => {
    await runPiIssueWriters(scope);
  });
}
