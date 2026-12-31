import { runIssueWritersJourney } from "./run.js";

async function main(): Promise<void> {
  for (const platform of ["claude", "chatgpt"] as const) {
    const result = await runIssueWritersJourney(platform);
    if (result.restrictedGitMetadata) process.stdout.write("Windows workspace-write protected Git metadata; drafts were Git-ignored by the verified directory-local fallback.\n");
    process.stdout.write(`issue-writers ${platform} -> ${platform === "claude" ? "chatgpt" : "claude"} portable E2E passed (${result.checkpoints.join(" -> ")})\n`);
  }
}

main().catch((error: unknown) => {
  process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
  process.exitCode = 1;
});
