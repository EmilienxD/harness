# Test-driven development

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install tdd`. See [installation and scope](../../getting-started.md).

## When to use

Use `tdd` when you want a feature or a bug regression built test-first through vertical red-green slices. Routine tests don't need it; agents write those directly.

This skill is developer-invoked only; agents do not trigger it automatically.

## Invocation

Include the observable behavior you expect.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/tdd <feature or bug>` |
| ChatGPT | `$tdd <feature or bug>` |
| Pi | `/skill:tdd <feature or bug>` |
| Antigravity | `/tdd <feature or bug>` |
| Grok Build | `/tdd <feature or bug>` |

## What happens

The agent tests critical paths and complex logic through public interfaces. It writes one failing test, confirms it fails for the intended reason, adds only enough implementation to pass it, and repeats in vertical slices. Expected values come from an independent source of truth so tests survive internal refactors. The skill avoids implementation-coupled, tautological, and horizontal-sliced tests, and never loosens a test to fit the implementation. Refactoring belongs to code review after the red-green loop.

When a failing test would need expensive or brittle setup, the agent uses the closest executable check instead (a script, reproduction command, or log assertion) rather than forcing a bad test. The final response reports the red-before and green-after evidence.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. The package installs the skill and testing/mocking guidelines, with no test runner or project configuration. The agent uses your project's existing tests, ADRs, and repository instructions when present.

## Example

`/tdd Add validation for an empty checkout cart` begins with a failing behavior test at the public checkout boundary.
