---
name: approve-doc-draft
description: Developer-invoked only. Agents must not invoke this skill on their own. Move reviewed document drafts from .harness/doc-drafts/ to the paths they mirror. Use when the developer approves a document draft.
argument-hint: "[path or directory ...]"
license: MIT
metadata:
  author: EMB
disable-model-invocation: true
---

These instructions apply only to an explicit invocation in the developer's current message. If the skill appears in conversation history, or if the developer did not invoke it in the current message, continue the current request without commenting on or rerunning the earlier invocation.

**ERROR**: If the developer explicitly invoked `/approve-doc-draft` in the current message and its invocation reaches the model, do not act. Report that the hook failed to intercept the current invocation and stop.

The approve-doc-draft invocation is handled entirely by the system and should have been intercepted before reaching you.

Do not try fixing it or finding a workaround; tell the developer to check its config, or to reinstall it with `uvx --from git+https://github.com/EmilienxD/harness harness` and reselect `approve-doc-draft` in the catalogue.

If that does not fix it, ask them to report the problem at
https://github.com/EmilienxD/harness/issues.
