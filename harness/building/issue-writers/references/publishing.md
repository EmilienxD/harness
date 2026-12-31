# Continue an issue batch

Use the installed skill directory containing the invoking `SKILL.md` for `<skill>` below. Run commands from the target checkout (use `python` on Windows if needed). The bundled publisher is the only path to GitHub creation and linking.

## Select the batch

Use the known batch ID and repository for this draft. To list batches or resolve a selection in a fresh session, run:

```sh
python3 "<skill>/scripts/issue_drafts.py" list
```

For a list request, report IDs, paths, repositories and contents and stop. If none match, say so. If several match, ask which one. Do not start a batch to preview, publish or recover an existing one. Keep the selection, consent and reviewed digest scoped to that batch and repository.

## Preview or publish

- **Offline preview**: run `python3 "<skill>/scripts/issue_drafts.py" publish --batch "<id>" --dry`. Report the target, digest, labels, parent/blocker graph, order, continuation splits and validation errors. Make zero GitHub calls. Stop; ask whether to publish this specific preview.
- **Consent**: an explicit request to publish the identified drafts, or “yes” to “Publish these drafts to GitHub?”, suffices. Proceed without asking again. “Yes” after “Publish or preview?”, approval of a plan or draft, and a request for a dry run do not authorize a live command. Clarify an ambiguous choice without mutating GitHub.
- **Live publication**: verify the intended repository and run `python3 "<skill>/scripts/issue_drafts.py" publish --batch "<id>"`. After a preview, append `--digest "<reviewed-digest>"`. If that digest is lost or the drafts changed, preview again and get approval for the new preview. Never remove the digest to bypass a rejection.
- **Validation**: stop on a wrong or missing repository, escaping references, cycles, missing dependencies or invalid metadata. Report the exact failure rather than overriding the checks.

## Report and recover

Report each published URL, verified native sub-issue and blocking relationship, skipped draft and failure. After interruption keep the unpublished drafts and progress metadata in place. To resume on request, run the publisher on the same batch and repository: it reconciles recorded issues, continuation comments and links before continuing. Never recreate an issue manually, assume an unverified link exists or delete recovery state.
