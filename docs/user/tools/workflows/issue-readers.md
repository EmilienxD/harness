# Issue readers

Platforms: **Claude Code, ChatGPT, Pi, Antigravity**.

Install with `harness install issue-readers`. See [installation and scope](../../getting-started.md).

## When to use

Choose `address-this` to implement a request or GitHub issue end to end, or `review-this` to inspect a pinned change before it lands. The review target can be a commit, branch, tag, merge base, range, pull request, diff file, or caller-supplied pinned range. With no target, the review uses existing working-tree changes when dirty, otherwise `HEAD` against its parent (or the full root commit when `HEAD` has no parent).

## Invocation

Both `address-this` and `review-this` are developer-invoked only; agents do not trigger them automatically.

| Agent | Address | Review |
| --- | --- | --- |
| Claude Code | `/address-this <issue or request>` | `/review-this <target or focus>` |
| ChatGPT | `$address-this <issue or request>` | `$review-this <target or focus>` |
| Pi | `/skill:address-this <issue or request>` | `/skill:review-this <target or focus>` |
| Antigravity | `/address-this <issue or request>` | `/review-this <target or focus>` |

There are no provider hooks, settings fragments, Pi extensions, or Pi-only `/address-this` / `/review-this` aliases.

## What happens

1. As its first step, each skill explicitly runs the bundled `<skill-directory>/scripts/issue_context.py` script from the target checkout (`address` or `review`). Because each skill ships its own copy beside `SKILL.md`, either skill resolves the script independently with no global installation or provider environment required.
2. **Checkout and scope facts**: The script captures starting `HEAD`, branch, clean/dirty worktree status, and changed files (excluding ignored files). For `review`, it pins the resolved target once (commit, range, merge base, pull request, diff file, caller-supplied `ABOARD_REVIEW_RANGE` / `--review-range`, or local working tree / `HEAD` fallback), lists every changed path including renames, and prints the exact command for reading the complete diff.
3. **GitHub issue graph**: Strict comma-separated issue numbers or GitHub issue URLs trigger complete paginated GraphQL fetches across all three providers—descriptions, state, labels, full comments, parent/sub-issues, blockers/blocking, and mentioning PRs—with cycle avoidance, configurable relation depth (`--depth` or `HARNESS_ISSUE_CONTEXT_DEPTH`, default `1`), and explicit omission limits (`--max-related`, default `50`). Literal request text stays literal with zero GitHub lookups.
   - Body relation traversal follows standalone `#123` mentions as issues in the containing issue's repository. Markdown links (inline or reference-style) and URLs stay in the body without being traversed—for example, `[security fix #3186](https://github.com/ChromeDevTools/chrome-devtools-mcp/pull/3186)` never looks up local issue #3186.
   - Related references that GitHub reports as missing issues are skipped, while missing primary issues and authentication, access, network, or pagination failures exit non-zero so missing context never looks like an empty success.
4. **Interactive vs strict caller policy**:
   - Interactive `address-this` inspects pre-existing working-tree changes and preserves existing work, proceeding when unrelated changes are safe and asking before conflicting or destructive edits. For a closed issue, it examines comments, mentioning PRs, and Git history—continuing when intent is clear, reporting if already satisfied, asking about unresolved rejection or conflict, and never reopening automatically.
   - Automated callers can enforce strict admission (`--strict`, `--require-clean`, `--open-only`, or caller continuation via `--continuation` / `ABOARD_WORKER_CONTINUATION=1` and pinned ranges via `--review-range` / `ABOARD_REVIEW_RANGE`) directly through the script without prompt interception.
5. **Autonomy and blockers**: Both skills investigate first, fix repairable obstacles encountered along the way (such as an unrelated failing/flaky test blocking verification or a missing dependency), keep validation intact, and reserve escalation for real blockers (material unanswered product decisions, unavailable information/access, or missing authority). `review-this` stays anchored to the supplied diff and distinguishes incidental repairs from fixes to the reviewed diff. Mode labels do not change diligence.

## Files and prerequisites

Requires `git` and Python 3.11+ on `PATH`; `gh` is required when fetching GitHub issues or pull requests. The package installs standalone skill directories (`address-this/` and `review-this/`, each with `SKILL.md` and `scripts/issue_context.py`, plus `agents/openai.yaml` on ChatGPT) with no hooks, configuration fragments, Pi extensions, or `pi-issue-workflows` dependency. Callers such as Aboard can add a completion contract for each turn.

## Upgrading from hook-based releases (1.6.x)

`address-this/SKILL.md` and `review-this/SKILL.md` are user-editable starter files.

- **Unmodified starters** are automatically replaced with the new explicit-script instructions during `harness upgrade`, while old hooks, settings fragments, and the Pi extension/dependency are removed cleanly.
- **User-edited starters** are preserved untouched during `harness upgrade`, and Harness writes the new package default beside each preserved file as `SKILL.harness-new.md` with a warning on stderr/output. Review `SKILL.harness-new.md` and merge the explicit `scripts/issue_context.py` step (or replace your customized `SKILL.md` with it) so old hook-dependent instructions are not left active without a hook. Deleting `SKILL.harness-new.md` afterward leaves your customized starter in place, and uninstalling removes Harness-owned files while preserving your customized starter.

## Verification

Unit and CLI tests verify literal/offline requests, complete paginated graphs, cross-repository identity, Markdown link filtering, dangling vs primary errors, interactive dirty/closed handling, strict automated admission, exact continuations, root-commit and pinned-range reviews, upgrades from 1.6.9 (unedited and user-edited starters), and clean uninstall across Claude Code, ChatGPT, and Pi. Real-CLI E2E journeys verify native skill discovery and explicit execution of the bundled script across Claude Code, Codex, and Pi (project and user scopes).
