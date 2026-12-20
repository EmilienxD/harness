
import { issueProgress, type AutoRunRecord } from "./run-plan.js";
import type { RunObservations } from "./run-validation.js";

export { DISCARD_BEHAVIORS, type DiscardBehavior } from "./auto-run.js";
import type { DiscardBehavior } from "./auto-run.js";

export interface BranchDeletion {
  readonly name: string;
  readonly expectedSha: string;
}

export interface PullRequestClosure {
  readonly number: number;
  readonly head: string;
  readonly base: string;
}

export interface DiscardPlan {
  readonly behavior: DiscardBehavior;
  readonly closeTerminals: boolean;
  readonly removeWorkspace: boolean;
  readonly localBranches: readonly BranchDeletion[];
  readonly remoteBranches: readonly BranchDeletion[];
  readonly pullRequests: readonly PullRequestClosure[];
  readonly retained: readonly string[];
}

export function planDiscard(
  record: AutoRunRecord,
  behavior: DiscardBehavior,
  observations: RunObservations,
): DiscardPlan {
  const retained: string[] = [];
  if (behavior === "record-only") {
    return {
      behavior,
      closeTerminals: false,
      removeWorkspace: false,
      localBranches: [],
      remoteBranches: [],
      pullRequests: [],
      retained: ["terminals, branches, commits, pull requests, and issues are all left as they are"],
    };
  }

  const workspaceDirty = observations.workingTree.dirtyPaths.length > 0;
  const removeWorkspace = record.workspaceCreated === true && observations.workspacePresent === true && !workspaceDirty;
  if (record.workspaceCreated === true && workspaceDirty) {
    retained.push("the run's checkout has uncommitted changes and is kept");
  }

  const localBranches: BranchDeletion[] = [];
  const remoteBranches: BranchDeletion[] = [];
  for (const name of ownedBranches(record)) {
    const expectedSha = record.branchShas[name];
    if (expectedSha === undefined) continue;
    if (isLanded(record, name)) {
      retained.push(`${name} carries work that already merged and is kept`);
      continue;
    }
    const observed = observations.branches.find((branch) => branch.name === name);
    if (observed?.localSha === expectedSha) localBranches.push({ name, expectedSha });
    else if (observed?.localSha !== undefined) retained.push(`${name} has moved since the run pushed it and is kept`);
    if (behavior !== "full-cleanup") continue;
    if (observed?.remoteSha === expectedSha) remoteBranches.push({ name, expectedSha });
    else if (observed?.remoteSha !== undefined) retained.push(`origin/${name} has moved since the run pushed it and is kept`);
  }

  const pullRequests: PullRequestClosure[] = [];
  if (behavior === "full-cleanup") {
    for (const candidate of ownedPullRequests(record)) {
      const observed = observations.pullRequests.find((pullRequest) => pullRequest.number === candidate.number);
      if (observed === undefined || observed.state === "missing") continue;
      if (observed.state === "merged") { retained.push(`pull request #${candidate.number} is merged and is left alone`); continue; }
      if (observed.state === "closed") continue;
      if (observed.head !== candidate.head || observed.base !== candidate.base) {
        retained.push(`pull request #${candidate.number} was retargeted and is kept`);
        continue;
      }
      pullRequests.push(candidate);
    }
  }

  retained.push("issues the run closed stay closed, and merged commits are never reverted");
  return { behavior, closeTerminals: true, removeWorkspace, localBranches, remoteBranches, pullRequests, retained };
}

function ownedBranches(record: AutoRunRecord): readonly string[] {
  return record.settings.branchMode === "single-branch" ? [record.sessionBranch] : [record.sessionBranch, ...record.plan.map((issue) => issue.branch)];
}

function isLanded(record: AutoRunRecord, branch: string): boolean {
  if (branch === record.sessionBranch) return record.checkpoint === "complete";
  const issue = record.plan.find((entry) => entry.branch === branch);
  if (issue === undefined) return false;
  const progress = issueProgress(record, issue.number);
  return progress.state === "done" && progress.result === "landed";
}

function ownedPullRequests(record: AutoRunRecord): readonly PullRequestClosure[] {
  const closures: PullRequestClosure[] = [];
  for (const issue of record.settings.branchMode === "single-branch" ? [] : record.plan) {
    const progress = issueProgress(record, issue.number);
    if (progress.state !== "current" || progress.prNumber === undefined) continue;
    closures.push({ number: progress.prNumber, head: issue.branch, base: record.sessionBranch });
  }
  if (record.runPullRequest !== undefined && record.targetBranch !== undefined) {
    closures.push({ number: record.runPullRequest, head: record.sessionBranch, base: record.targetBranch });
  }
  return closures;
}

export interface DiscardResult {
  readonly behavior: DiscardBehavior;
  readonly deletedLocalBranches: readonly string[];
  readonly deletedRemoteBranches: readonly string[];
  readonly closedPullRequests: readonly number[];
  readonly workspaceRemoved: boolean;
  readonly leftovers: readonly string[];
}

export function describeDiscard(plan: DiscardPlan): string {
  const lines: string[] = [];
  if (plan.closeTerminals) lines.push("Close this run's terminals.");
  if (plan.removeWorkspace) lines.push("Remove the run's own checkout.");
  if (plan.localBranches.length > 0) lines.push(`Delete ${plan.localBranches.length} local branch(es): ${plan.localBranches.map((branch) => branch.name).join(", ")}.`);
  if (plan.remoteBranches.length > 0) lines.push(`Delete ${plan.remoteBranches.length} remote branch(es): ${plan.remoteBranches.map((branch) => branch.name).join(", ")}.`);
  if (plan.pullRequests.length > 0) lines.push(`Close pull request(s) ${plan.pullRequests.map((pullRequest) => `#${pullRequest.number}`).join(", ")}.`);
  if (lines.length === 0) lines.push("Forget the run record only.");
  for (const note of plan.retained) lines.push(`Kept: ${note}.`);
  return lines.join("\n");
}
