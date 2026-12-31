# No New Documents

Platforms: **Claude Code, ChatGPT, Pi**.

Route new documents in protected directories through a draft review before adding them to your project.

## When to use it

Use No New Documents when you want agents to edit existing documentation freely while asking before creating new documentation files.

This is a guardrail for supported agent tool calls, not a security sandbox.

## Install

```bash
harness install no-new-documents
```

Add `--platform pi` for Pi, or choose another provider with the options in [Get started](../../getting-started.md). Restart your agent after installation (in Pi, run `/reload` and approve project resources when prompted).

## Configure the policy

Edit the starter policy at `.harness/guards/no-new-documents.toml` (project scope) or `~/.harness/guards/no-new-documents.toml` (user scope; Pi user scope keeps its editable starter in its support directory):

```toml
version = 1

# Gitignore-style patterns where existing files may be edited but new files
# are routed to drafts. The starter matches the root docs directory.
protected = ["docs/**"]

# Exclusions override protected paths from every scope.
unprotected = []
```

Existing files in protected paths remain editable. Use recursive patterns if you want deeper directories covered. Exclusions in `unprotected` override `protected` rules from any scope. See [Configuration](../../configuration.md#guard-policies) for scope precedence.

## Review drafts

When an agent tries to create a new file in a protected path, the file is saved as a draft under `.harness/doc-drafts/`. Review the draft, ask the agent to revise it if needed, and then approve or reject it:

- **Claude Code and Pi:** `/approve-doc-draft <path>` or `/reject-doc-draft <path>`
- **ChatGPT:** `$approve-doc-draft <path>` or `$reject-doc-draft <path>`

Omit `<path>` to list pending drafts. Quote paths containing spaces. Approval refuses to overwrite an existing target file, and rejection deletes the draft.

## Limits

- Start your session in the project whose policy you want to use.
- Invalid policies can leave paths unprotected. Review policy edits carefully.
- Covers supported agent tool calls only; it is not a security sandbox.
