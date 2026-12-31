# Exclude Unwanted Tools

Platforms: **Pi**.

Remove `powershell`, `codemode`, `find`, `grep`, and `ls` from Pi's session tool registry, including tools registered by other extensions.

## When to use it

Use this when you want a smaller, consistent tool set in Pi, for example to keep agents on a preferred shell or search workflow. Other tools continue to follow Pi's normal selection rules.

This is a tool preference, not a security boundary.

## Install

```bash
harness install exclude-unwanted-tools --platform pi
```

To install across all projects:

```bash
harness install exclude-unwanted-tools --platform pi --scope user
```

See [Get started](../../getting-started.md) for scope options. Restart Pi or run `/reload` to activate it.

## How it works

The excluded tool list is fixed (`powershell`, `codemode`, `find`, `grep`, and `ls`). It does not edit Pi's `settings.json`.

## Limits

- This extension relies on Pi's internal tool-filtering behavior, which may change in future Pi releases. If loading reports an error after upgrading Pi, launch Pi with `--exclude-tools powershell,codemode,find,grep,ls` as a fallback.
- Exclusions stay active for the lifetime of the Pi process, and `/reload` does not undo them. Restart Pi after uninstalling.
