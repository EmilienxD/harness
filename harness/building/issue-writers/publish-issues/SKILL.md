---
name: publish-issues
description: Developer-invoked only. Preview or publish a reviewed Markdown issue draft batch to GitHub.
argument-hint: "[batch, preview/dry-run, or publish]"
license: MIT
metadata:
  author: EMB
disable-model-invocation: true
---

# Publish Issues

Validate, preview offline, or publish a reviewed Markdown issue draft batch to GitHub using the bundled publisher CLI. Never call `gh issue create` directly.

**Consent boundary**: breakdown or draft approval alone is **not** publication consent. Run live publication only when the developer explicitly asks to publish (including invoking `publish-issues` to publish). When the developer asks for a preview or dry run (for example `--dry` or "preview"), run `--dry` only and make zero GitHub mutations.

## 1. Identify the target batch

Run the bundled script beside this `SKILL.md` from the target checkout (use `python` on Windows when `python3` is unavailable):

```bash
python3 "<skill-directory>/scripts/issue_drafts.py" list
```

- If no draft batches exist, report that clearly and stop.
- If multiple batches exist and the developer did not specify which one, show the listed batches (ID, path, target repository, draft count, and files) and ask which batch to use. Never guess between ambiguous batches or repositories.

Done when: one exact batch ID is selected without ambiguity.

## 2. Preview offline or publish

- **Offline preview / dry run** (no network calls, no file edits):
  ```bash
  python3 "<skill-directory>/scripts/issue_drafts.py" publish --batch "<batch-id>" --dry
  ```
  Present the target repository, labels, parent/blocker graph, publication order, continuation splits, and any validation errors.

- **Live publication** (explicit publish request):
  ```bash
  python3 "<skill-directory>/scripts/issue_drafts.py" publish --batch "<batch-id>"
  ```
  If the developer previewed first, pass `--digest "<batch-digest>"` to guard against concurrent edits between preview and publish. If the script reports a repository mismatch, missing repository, escaping path, cycle, or malformed metadata, stop and report the exact error rather than guessing or overriding silently.

Done when: the offline preview or live publication command has completed and returned its full report.

## 3. Report results and recovery actions

- On offline preview: summarize the graph, order, target repository, and any errors to fix before publishing.
- On live publication: report every published issue link, verified native sub-issue and blocking relationships, and any exact failures or skipped drafts.
- If publication was interrupted or failed partway through, tell the developer that unpublished drafts and progress state remain preserved in the batch directory and that rerunning `publish-issues` on the same batch recovers safely without creating duplicate issues.

Done when: all links, verified relations, failures, and next steps are reported accurately.
