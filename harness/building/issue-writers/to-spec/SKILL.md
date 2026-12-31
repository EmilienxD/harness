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

Synthesize the current conversation and codebase understanding into a clear specification. Work from what is already known instead of starting a new interview.

**Default behavior: answer directly in chat with zero file or draft side effects.** Create a Markdown draft file only when the developer explicitly asks to save or draft a specification issue. Never call `gh issue create` directly.

## 1. Gather context

Work from the conversation context. If the developer supplies a reference (a file path, issue number, or issue URL), read its full body and relevant linked references. Explore the codebase or contract documents as needed to understand current state, domain vocabulary, and pre-factoring opportunities.

Done when: the scope, existing contracts, and domain vocabulary are clear enough to write a grounded specification.

## 2. Pin down testing seams

Identify the highest practical seams at which the feature will be tested. Prefer existing seams over new ones and keep the seam count minimal (ideally one). If key requirements are too unclear to specify accurately, report the exact gaps rather than inventing behavior.

Done when: the testing seams are concrete, or missing requirements have been called out clearly.

## 3. Output in chat or save an editable draft

Use the specification template below.

<spec-template>

## Problem Statement

The user-facing problem from the user's perspective.

## Solution

The user-facing solution from the user's perspective.

## User Stories

An extensive numbered list covering all aspects of the feature:

1. As an `<actor>`, I want `<feature>`, so that `<benefit>`

## Implementation Decisions

Architectural, interface, module, schema, API contract, and interaction decisions. Omit volatile file paths and code snippets unless a prototype produced a trimmed, decision-rich snippet (state machine, schema, or type shape), noting briefly that it came from a prototype.

## Testing Decisions

- What makes a strong test (external behavior over implementation details)
- Which modules and seams are tested
- Prior art in the codebase

## Out of Scope

Explicit exclusions for this specification.

## Further Notes

Additional context, trade-offs, or constraints.

</spec-template>

### Chat response (default)

Return the specification directly in your reply and stop without creating `.harness/issue-drafts/` or writing any file.

### Editable draft (only when explicitly requested)

When the developer asks for an editable draft specification:

1. Allocate a Git-ignored batch directory with the bundled script beside this `SKILL.md` (use `python` on Windows when `python3` is unavailable), or run `list` first if the developer asked to add to an existing batch—never guess between ambiguous batches:

   ```bash
   python3 "<skill-directory>/scripts/issue_drafts.py" start --name "<short-readable-name>"
   ```

2. Write a readable Markdown file inside that batch directory (for example `01-spec.md`) with `# {Spec title}` on the first line, followed by the label line and the template body:

   ```markdown
   # {Spec title}

   > [AI]-spec
   ```

   Keep `[AI]-spec` mandatory on specification drafts. Labels on the `>` line are published to GitHub verbatim—append any custom labels the developer explicitly requested (for example `> [AI]-spec, security`).

3. Hand back the batch ID and relative file path so the developer can review and edit the Markdown directly, and mention `publish-issues` for offline preview (`--dry`) or publication. Publish in the same turn only if the developer explicitly requested publication (requesting a draft is not publication consent), using:

   ```bash
   python3 "<skill-directory>/scripts/issue_drafts.py" publish --batch "<batch-id>"
   ```

Done when: either the specification is delivered in chat with zero file writes, or the editable spec draft is saved in its batch directory and handed back (or published on explicit consent).
