---
name: to-spec
description: Developer-invoked only. Synthesize conversation and codebase context into a specification in chat or as an editable draft.
argument-hint: "[reference, focus, or draft request]"
license: MIT
metadata:
  author: EMB
disable-model-invocation: true
---

# To Spec

Ground the specification in the current conversation, codebase and supplied references. Read relevant linked sources. Identify existing contracts, domain vocabulary and the highest practical testing seam; name unresolved requirements rather than inventing them.

Use these sections: **Problem Statement**, **Solution** (both from the user's perspective), **User Stories** (number the stories covering the feature; give each an actor, a desired capability and a benefit), **Implementation Decisions** (stable architecture, interfaces, schemas and contracts), **Testing Decisions** (observable behavior, seams/modules and existing test examples), **Out of Scope**, and **Further Notes** (trade-offs or constraints). Omit volatile paths and snippets except a decision-rich excerpt from an actual prototype.

**Default: deliver the specification in chat and stop.** No files, batch or publication question.

When asked to save or publish a specification draft, run `python3 "<installed-skill>/scripts/issue_drafts.py" start --name "<name>"` in the target checkout (use `python` on Windows if needed). Use `list` instead when adding to an existing batch; clarify multiple matches. Before writing, run `python3 "<installed-skill>/scripts/check_draft_storage.py" "<batch-id>" 01-spec.md` with the intended filename. On failure keep the spec in chat and report the reason; never publish an unprotected draft. On success write e.g. `01-spec.md` beginning with `# <title>`, then `> [AI]-spec` and any requested custom labels, then the specification.

Hand back the batch ID, target repository and editable file path. Offer publication, an offline preview or further edits unless the developer asked for draft only. If publication was requested explicitly, continue without asking again. For preview, publication or recovery use [publishing](references/publishing.md) beside this installed skill; reuse it while in context and reload it when needed.
