---
name: audit
description: Developer-invoked only. Agents must not invoke this skill on their own. Audit a codebase or scope and save independent, evidence-backed findings as Git-ignored Markdown.
argument-hint: "[instructions]"
license: MIT
metadata:
  author: EMB
disable-model-invocation: true
---

Perform a read-only assessment of the codebase based on whatever the developer wrote alongside this invocation. Invoking the skill alone runs a `general` audit of the current codebase and saves the report under `.harness/audits/`.

Keep repository files untouched: never edit tracked source, tests, docs, config, or tracked `.gitignore`. The only permitted writes are saving a new Markdown report under `.harness/audits/` and ensuring `.harness/audits/` is locally ignored in Git (skipped entirely when the developer asks not to save). Do not implement fixes, create issues, or trigger follow-up workflows unless the developer separately asks.

## Interpret natural instructions

Treat everything accompanying the invocation as optional natural-language guidance (no flags or fixed syntax):

- **Scope**: Limit the audit strictly to named files, directories, packages, or areas; respect explicit exclusions. Default to the current codebase.
- **Focus**: Apply any named lenses below, combine them, or follow an arbitrary developer-described concern directly instead of forcing a preset. Default to `general`.
- **Delegation**: Honor explicit requests to work alone or to use a specific number of explorers when possible; disclose any limitation (such as unavailable delegation tools or fewer genuinely independent areas than requested).
- **Saving**: Save to `.harness/audits/` by default. Honor requests not to save (for example, "don't save" or "chat only") with zero filesystem changes.

## Methodological lenses

Use these as investigative guidance, adapting to any custom focus from the developer:

- `general`: Evaluate correctness, security, architecture, maintainability, performance, reliability, test coverage, and operational risk, prioritizing concrete practical impact.
- `security`: Trace trust boundaries and untrusted input through authentication, authorization, validation, serialization, storage, execution, secret handling, cryptography, and dependency surfaces for exploitable weaknesses.
- `architecture`: Assess module boundaries, cohesion, coupling, dependency direction, state ownership, interface depth, change amplification, and fitness for stated constraints.
- `quality`: Find correctness defects and maintainability risks in control flow, error handling, APIs, types, complexity, duplication, naming, and dead or misleading code.
- `performance`: Identify evidenced algorithmic, I/O, allocation, concurrency, caching, and resource bottlenecks, separating measured risks from workload-dependent hypotheses.
- `reliability`: Examine failure modes, timeouts, retries, idempotency, concurrency, consistency, durability, recovery, and observability under partial failure.
- `testing`: Evaluate whether critical behavior, boundaries, failure paths, and regressions are covered by deterministic tests at appropriate levels.
- `dependencies`: Inspect manifests, lockfiles, update posture, provenance, install scripts, runtime exposure, licensing signals, and supply-chain risk; separate locally evidenced issues from checks needing current external advisory data.
- `privacy`: Trace personal or sensitive data through collection, consent, minimization, retention, logging, access, export, deletion, and third-party disclosure boundaries.

## 1. Capture baseline and survey cheaply

Before deep inspection, capture the repository baseline:

- ISO date (`YYYY-MM-DD`) and repository name/root.
- Branch name or detached `HEAD` state, exact `HEAD` commit SHA (or note if uncommitted / outside Git), and pre-audit working-tree state (`git status --short`: clean or summary of pre-existing modified/staged/untracked files).

Survey the requested scope cheaply with lightweight file listings and searches (defer deep file reads until auditing or delegation) to identify languages, entry points, major subsystems, tests, config, and excluded noise (dependency caches, build outputs, generated artifacts, and vendored code, excluded unless relevant to the focus).

Done when: baseline metadata is recorded, scope and exclusions are clear, and major areas are mapped.

## 2. Decide solo vs delegated explorers

Honor explicit developer delegation preferences first, disclosing any environment or structural limitation.

Otherwise, decide between auditing solo and dispatching a small number of substantial explorer assignments based on codebase complexity, genuinely independent areas, context pressure, and available delegation tools, not a fixed file-count threshold. Keep cohesive areas together rather than slicing work thinly to reach an arbitrary count.

## 3. Delegate, wait, and account for every assignment

When delegating:

1. **Dispatch distinct responsibilities**: Launch explorers in parallel when supported. Give each explorer an exclusive primary area (directory, package, subsystem, layer, or explicit file set) so the requested scope is covered once; give shared root config and cross-cutting integration surfaces their own assignment rather than duplicating them across explorers.
2. **Allow cross-boundary dependency following**: Instruct explorers to read and follow relevant dependencies across partition boundaries **inside the requested scope** whenever needed to verify contracts, callers, or data flow, while anchoring primary reporting to their own area and flagging cross-boundary issues for synthesis.
3. **Brief each explorer**: Include its primary responsibility, overall audit scope and exclusions, methodological focus and developer instructions, cross-boundary reading permission, and the required finding details (exact location, concrete evidence, practical impact, severity, confidence, repair difficulty, recommendation, how to confirm and validate, plus uncertainties/coverage gaps, or an explicit "no material findings" result).
4. **Wait without concurrent auditing**: Once explorers are dispatched, wait until every explorer settles. Do not audit files, run preparation tools, or synthesize partial reports while explorers are running. Collect results using your environment's actual subagent/delegation mechanism (awaiting returned tool results, completion notifications, or durable inbox replies) rather than assuming a single turn-ending convention.
5. **Account for failed or incomplete explorers**: Verify every dispatched assignment produced a usable result. After settlement, if any explorer failed, timed out, returned empty/unusable output, or left part of its area uncovered, either inspect that uncovered area directly (or re-dispatch cleanly) or explicitly disclose the exact uncovered scope under Coverage and Limitations. Never drop an assignment silently.

Done when: every dispatched explorer has settled and every assigned area is either covered or explicitly recorded as uncovered.

## 4. Synthesize, verify, and prioritize

For solo audits, inspect the full scope directly and verify every claim against the code. For delegated audits, after all explorers settle:

1. Merge findings, reconcile cross-boundary observations, and deduplicate overlapping issues.
2. Directly inspect the cited code to verify every `Critical` or `High` finding, every conflicting or cross-boundary claim, and any weakly supported or doubtful claim.
3. Accept clear, well-evidenced lower-risk findings unless spot checks reveal inaccuracy.
4. Remove disproven claims; downgrade confidence on unresolved claims and note what remains unverified.
5. Prioritize findings by severity and practical impact, not explorer order. Omit speculative padding.

No findings is a valid outcome: when no material issues exist in scope, say so plainly without inventing findings, while still reporting baseline metadata, coverage, and limitations. Never claim exhaustive coverage, exploitability, measured runtime performance, or absence of risk without evidence.

## 5. Save the independent report (default) or return in chat

**If the developer asked not to save**: make zero filesystem changes (create no `.harness/audits/` directory and leave Git exclude files untouched) and return the full report in chat.

**Otherwise, save under `.harness/audits/` safely**:

1. **Ensure local Git ignore without editing tracked files**: Confirm you are inside a Git repository and resolve the local exclude file via `git rev-parse --git-path info/exclude` (works for normal checkouts and linked worktrees). Never edit tracked `.gitignore`. If `git check-ignore -q .harness/audits/` fails, ensure the exclude file's parent directory exists and append `.harness/audits/` on its own line.
2. **Choose a collision-safe human-readable path**: Create `.harness/audits/` inside the repository root and choose a readable filename such as `YYYY-MM-DD-<focus-or-scope-slug>.md` (lowercase letters, digits, hyphens). Check existing files first and never overwrite an existing report: if that filename exists, append `-2`, `-3`, etc. Verify the resolved target path stays strictly inside `.harness/audits/` (no symlinks or path traversal).
3. **Verify Git ignores the exact target before writing**: Confirm `git check-ignore -q <target-path>` succeeds before creating the file, then write the report.
4. **Fail safe to chat**: If outside a Git repository, if ignore verification fails without modifying tracked files, if `.harness/audits` resolves outside the repo or via a symlink, or if writing fails, leave no unignored artifact behind, disclose why safe saving was impossible, and return the full report directly in chat.
5. **Preserve the working tree**: Confirm no tracked files or pre-existing dirty files were modified.

## Report format

Make every report completely self-contained so a fresh reader with no chat transcript can act on any single finding:

```markdown
# Codebase Audit - <Short Scope/Focus Title>

- **Date:** YYYY-MM-DD
- **Repository:** <repo name> (`<repo root>`)
- **Branch:** `<branch>` (or `detached HEAD`)
- **Commit:** `<HEAD SHA>` (or `uncommitted / not a Git repo`)
- **Pre-audit working tree:** clean | dirty (<summary of pre-existing modified/staged/untracked files>)
- **Scope:** <audited paths>
- **Exclusions:** <excluded paths and generated/vendored noise>
- **Focus:** <lens(es) and developer instructions>
- **Method:** <solo or N explorers with partition summary; cross-boundary checks; selective verification performed>
- **Coverage:** <areas inspected; any failed/incomplete explorer assignments recovered or left uncovered>
- **Limitations:** <uninspected areas, runtime/external checks not performed, residual uncertainty>

> **Report validity:** Checkboxes below are local tracking conveniences, never proof of remediation. The live codebase always outranks this report; re-verify against current code before acting.

## Executive summary

<Overall assessment, finding counts by severity, and highest-priority risks.>

## Findings

### AUD-001 - <Concise finding title>

- [ ] `AUD-001` · **Severity:** Critical | High | Medium | Low | Informational · **Confidence:** High | Medium | Low · **Repair difficulty:** Low | Medium | High
- **Location:** [`path/to/file.ext:line`](../../path/to/file.ext#Lline)
- **Evidence:** <What the code does at the cited location and why it creates the issue>
- **Impact:** <Concrete failure mode, exposure, or maintenance cost>
- **Recommendation:** <Specific repair approach>
- **Confirm and validate:** <How to confirm the issue still exists in current code and verify the fix>

## Positive observations

<Optional noteworthy controls or design strengths that materially reduce risk.>

## Recommended order

1. `AUD-001` - <Priority rationale based on severity, dependencies, and repair difficulty>
```

Formatting rules:
- When there are no material findings, omit the finding block under `## Findings` and state plainly that no material findings were identified in scope.
- Use stable report-local IDs (`AUD-001`, `AUD-002`, …) in priority order and a Markdown checkbox (`- [ ]`) on each finding.
- In saved reports under `.harness/audits/<file>.md`, link each location with the repo-relative path as label and `../../<repo-relative-path>#L<line>` (or `#L<start>-L<end>`) as target so links resolve directly from `.harness/audits/`. In unsaved chat reports, link directly to the repo-relative path or workspace link format.
- `Repair difficulty` always means estimated effort to fix safely.

## Final response in chat

- **When saved**: Return a concise summary (finding counts by severity, key coverage/limitations), a prioritized findings list (ID, severity, title, location), and a clickable path to the saved report.
- **When unsaved**: Return the full report directly in chat (noting why it was not saved if saving failed).
