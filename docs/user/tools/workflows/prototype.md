# Prototype

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install prototype`. See [installation and scope](../../getting-started.md).

## When to use

Use `prototype` when a small disposable implementation can answer a specific logic, state, or UI design question before committing to a production design.

This skill is developer-invoked only; agents do not trigger it automatically. Run it in an interactive conversation so you can inspect the result and give feedback.

## Invocation

Name the decision the prototype should inform, or let the agent infer it from the surrounding task.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/prototype [design question]` |
| ChatGPT | `$prototype [design question]` |
| Pi | `/skill:prototype [design question]` |
| Antigravity | `/prototype [design question]` |
| Grok Build | `/prototype [design question]` |

## What happens

The agent frames one question and chooses a logic or UI prototype. It builds the smallest runnable artifact that makes the answer visible, runs the decisive happy path and relevant edge cases, then puts it in front of you for feedback. The handoff gives the exact open or run instruction, what was observed, the limitations, and the decision the evidence supports.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. The agent follows any user or project prototype instructions first. Otherwise, it checks for uncommitted work and pauses for you to clean the working tree before creating and switching to a new `proto/<prototype-name>` branch. Available browser tooling determines UI verification depth; missing capabilities are reported.

## Example

`/prototype Would this state model handle interrupted uploads?` asks for a runnable logic experiment and a conclusion tied to that case.
