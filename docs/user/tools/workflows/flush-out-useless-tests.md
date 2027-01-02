# Flush out useless tests

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install flush-out-useless-tests`. See [installation and scope](../../getting-started.md).

## When to use

Use `flush-out-useless-tests` to prune low-value tests (tautologies, mock self-assertions, assertions that cannot fail, private-state checks, and duplicate happy-path clones) without weakening real behavioral coverage.

This skill is developer-invoked only; agents do not trigger it automatically.

## Invocation

| Agent | Invocation |
| --- | --- |
| Claude Code | `/flush-out-useless-tests [path or module]` |
| ChatGPT | `$flush-out-useless-tests [path or module]` |
| Pi | `/skill:flush-out-useless-tests [path or module]` |
| Antigravity | `/flush-out-useless-tests [path or module]` |
| Grok Build | `/flush-out-useless-tests [path or module]` |

## What happens

1. **Establishes a passing baseline**: runs the scoped tests first and excludes failing, skipped, or unexecuted tests. Inspects up to **35 distinct test files** per invocation unless you explicitly ask for more.
2. **Evaluates each passing test**: identifies the contract checked and recommends Delete, Rewrite, Keep, or Investigate with concrete evidence.
3. **Waits for your approval**: reports findings and proposed deletions or rewrites directly in chat before touching any file.
4. **Cleans up and verifies**: applies approved edits (leaving production code unchanged), reruns the remaining audited tests to catch regressions, and summarizes the results.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. The package installs only the skill and uses your project's existing test runner.

## Example

`/flush-out-useless-tests src/billing` runs the billing tests, audits the passing ones, and proposes cleanup for approval.
