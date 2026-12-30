import { test } from "node:test";
import { runPiAgentIssueWriters, runPiIssueReaders, runPiIssueWriters } from "../tools/pi-issues/run.js";

for (const scope of ["project", "user"] as const) {
  test(`Pi issue writers ${scope}: agent previews and publishes with automatic identity`, { timeout: 120_000 }, async () => {
    await runPiAgentIssueWriters(scope);
  });
  test(`Pi issue readers ${scope}: standalone skills run explicit context CLI for address, review, and strict checks`, { timeout: 120_000 }, async () => {
    await runPiIssueReaders(scope, scope === "project" ? "json" : "rpc");
  });
  test(`Pi issue writers ${scope}: native drafting skills and zero-inference publication`, { timeout: 120_000 }, async () => {
    await runPiIssueWriters(scope);
  });
}
