# Issue readers

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Implement a request or GitHub issue end to end (`address-this`), or review a pinned change before it lands (`review-this`). Install with `harness install issue-readers`. See [installation and scope](../../getting-started.md).

## When to use

- **`address-this`**: implement a request or GitHub issue end to end with verification and minimum clean changes.
- **`review-this`**: inspect a pinned change as a last line of defense, fix clear problems anchored to the diff, and verify the result. The target can be a commit, branch, tag, merge base, range, pull request, diff file, or bare invocation (which pins working-tree changes when dirty, otherwise `HEAD` against its parent).

Both skills are developer-invoked only; agents do not trigger them automatically.

## Invocation

| Agent | Address | Review |
| --- | --- | --- |
| Claude Code | `/address-this <issue or request>` | `/review-this <target or focus>` |
| ChatGPT | `$address-this <issue or request>` | `$review-this <target or focus>` |
| Pi | `/skill:address-this <issue or request>` | `/skill:review-this <target or focus>` |
| Antigravity | `/address-this <issue or request>` | `/review-this <target or focus>` |
| Grok Build | `/address-this <issue or request>` | `/review-this <target or focus>` |

There are no provider hooks, settings fragments, or Pi extensions required.

## What happens

1. **Gather checkout and scope context**: Before editing or judging code, each skill collects the starting branch, `HEAD`, clean/dirty worktree status, and changed files. For `review-this`, it pins the exact target once and reads the complete diff so nothing is missed.
2. **Fetch the GitHub issue graph (when given issue numbers or URLs)**: Strict issue numbers or GitHub issue URLs load descriptions, states, labels, comments, parent/sub-issues, blockers, and mentioning pull requests with cycle avoidance and configurable traversal limits. Plain-text requests stay local with zero GitHub lookups. Standalone `#123` mentions in issue bodies are followed inside the same repository, while external URLs and Markdown links stay inline and are never mistaken for local issues.
3. **Respect worktree and issue state**:
   - In interactive checkouts, `address-this` preserves pre-existing changes and proceeds when they are unrelated and safe, asking before conflicting edits.
   - For closed issues, it checks comments, mentioning PRs, and Git history (never reopening automatically) and asks if closure reflects an unresolved conflict or rejection.
4. **Work autonomously and escalate only real blockers**: Both skills investigate first, fix repairable obstacles encountered along the way (such as an unrelated failing test blocking verification or a missing dependency), and keep validation intact. They pause only for genuine blockers such as unanswered product decisions, missing access, or missing authority. `review-this` stays anchored to the supplied diff and distinguishes incidental repairs from fixes to the reviewed change.

Automated callers (such as Aboard) can also pass strict admission options for clean-worktree enforcement, open-only issues, continuations, or pinned review ranges.

## Prerequisites and limits

Requires `git` and Python 3.11+ on `PATH`; `gh` (authenticated) is required when fetching GitHub issues or pull requests. Each skill ships as a standalone directory with no hooks, global configuration fragments, or Pi extensions. If a primary issue is missing or a GitHub/Git error occurs, the skill stops with an error rather than guessing from partial context.

## Upgrading from hook-based releases (1.6.x)

If you are upgrading from an older hook-based release:

- **Unmodified starter skills** are updated automatically during `harness upgrade`, and legacy hooks and extensions are removed cleanly.
- **User-edited starter skills** are preserved untouched; Harness saves the new default alongside your customized file so you can merge in the updated context step before deleting the extra copy.
