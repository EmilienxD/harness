# Test-driven development

Platforms: **Claude Code, ChatGPT, Pi, Antigravity**.

Install with `harness install tdd`. See [installation and scope](../../getting-started.md).

## When to use

Use `tdd` for features, bug fixes, or integration tests that should be built test-first through vertical red-green slices. Agents may invoke it automatically when relevant, or you can invoke it explicitly.

## Invocation

Include the observable behavior you expect.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/tdd <feature or bug>` |
| ChatGPT | `$tdd <feature or bug>` |
| Pi | `/skill:tdd <feature or bug>` |
| Antigravity | `/tdd <feature or bug>` |

## What happens

The agent tests critical paths and complex logic through public interfaces. It writes one failing test, adds only enough implementation to pass it, and repeats in vertical slices. Expected values come from an independent source of truth so tests survive internal refactors. The skill avoids implementation-coupled, tautological, and horizontal-sliced tests. Refactoring belongs to code review after the red-green loop.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, and Antigravity are supported. The package installs the skill and testing/mocking guidelines, with no test runner or project configuration. The agent uses your project's existing tests, ADRs, and repository instructions when present.

## Example

`/tdd Add validation for an empty checkout cart` begins with a failing behavior test at the public checkout boundary.
