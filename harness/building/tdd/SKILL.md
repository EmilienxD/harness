---
name: tdd
description: Developer-invoked only. Agents must not invoke this skill on their own. Test-first development in red-green vertical slices, for features or bug regressions.
argument-hint: "[feature or bug]"
license: MIT
metadata:
  author: EMB
disable-model-invocation: true
---

# Test-Driven Development

TDD is the red → green loop. This skill is the reference that makes that loop produce tests worth keeping: what a good test is, where tests go, the anti-patterns, the rules of the loop, and what to do when a red test is impractical. Consult it before and during the loop, not after.

When exploring the codebase, read `CONTEXT.md` (if it exists) so test names and interface vocabulary match the project's domain language, and respect ADRs in the area you're touching.

## When to use

Run the loop when the developer invoked this skill or explicitly asked for TDD, test-first, red-green, or a regression test. Write routine tests the ordinary way: an obvious test, a test for code that already exists, or a test added alongside a small change gains nothing from the loop.

## What a good test is

Tests verify behavior through public interfaces, not implementation details. Code can change entirely; tests shouldn't. A good test reads like a specification: "user can checkout with valid cart" tells you exactly what capability exists, and it survives refactors because it doesn't care about internal structure.

See [tests.md](tests.md) for examples and [mocking.md](mocking.md) for mocking guidelines.

## Seams: where tests go

A **seam** is the public boundary you test at: the interface where you observe behavior without reaching inside. Tests live at seams, never against internals.

Focus testing effort on critical paths and complex logic exposed through those interfaces.

## Anti-patterns

- **Implementation-coupled**: mocks internal collaborators, tests private methods, or verifies through a side channel (querying the database instead of using the interface). The tell: the test breaks when you refactor but behavior hasn't changed.
- **Tautological**: the assertion recomputes the expected value the way the code does (`expect(add(a, b)).toBe(a + b)`, a snapshot derived by hand the same way, a constant asserted equal to itself), so it passes by construction and can never disagree with the code. Expected values must come from an independent source of truth: a known-good literal, a worked example, the spec.
- **Horizontal slicing**: writing all tests first, then all implementation. Bulk tests verify _imagined_ behavior: you test the _shape_ of things rather than user-facing behavior, the tests go insensitive to real changes, and you commit to test structure before understanding the implementation. Work in **vertical slices** instead: one test → one implementation → repeat, each test a **tracer bullet** that responds to what the last cycle taught you.

## Rules of the loop

- **Red before green.** Write the failing test first, then only enough code to pass it. Don't anticipate future tests or add speculative features.
- **Confirm the red.** Run the new test and check it fails for the intended reason: the missing behavior, not an import error, a typo, or a broken fixture. If it passes or fails for another reason, fix the test before touching production code.
- **One slice at a time.** One seam, one test, one minimal implementation per cycle.
- **Refactoring is not part of the loop.** It belongs to the review stage (see the `code-review` skill), not the red → green implementation cycle.

## Guardrails

- **The test is the spec.** When a test and the implementation disagree, fix the implementation. Edit or loosen an existing assertion only when the intended behavior genuinely changed, and state why.
- **Stay focused.** Cover the behavior at hand without fixture churn or unrelated coverage. Land the focused test first, then propose sibling coverage if the slice exposed a broader class of failures.
- **Pin flaky behavior.** Control time, randomness, and ordering so the test is deterministic, and name the signal it locks down.

## When a red test is impractical

Sometimes the seam can't be reached cheaply: the test would need broad harness setup, slow end-to-end infrastructure, production-only state, or mocks of internals. Prefer no new test over a bad one (see [Anti-patterns](#anti-patterns)). Use the closest executable check instead (a targeted script, a reproduction command, browser automation, a log assertion) and still observe it red before the change and green after.

## Final response

Report the evidence, not just the outcome:

- **Red**: the test or check that failed before the change, and the failure it produced.
- **Green**: the passing run, plus any nearby validation.
- If no red could be demonstrated, say why and name the closest check used instead.
