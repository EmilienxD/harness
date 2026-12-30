import { test } from "node:test";
import { runPiIssueReaders, runPiIssueWriters } from "../tools/pi-issues/run.js";

for (const scope of ["project", "user"] as const) {
  test(`Pi issue readers ${scope}: standalone skills run explicit context CLI for address, review, and strict checks`, { timeout: 120_000 }, async () => {
    await runPiIssueReaders(scope, scope === "project" ? "json" : "rpc");
  });
  test(`Pi issue writers ${scope}: standalone skills draft, dry-run offline, and publish verified native graph across fresh sessions`, { timeout: 120_000 }, async () => {
    await runPiIssueWriters(scope);
  });
}
