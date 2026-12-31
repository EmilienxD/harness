# Slash Command Guard

Platforms: **Pi**.

Reserve a leading `/` for Pi commands so mistyped commands fail fast instead of going to the model.

## When to use it

Use Slash Command Guard if you frequently invoke Pi commands, skills, or prompt templates and want typos caught immediately without spending a turn or polluting conversation history.

## Install

```bash
harness install slash-command-guard --platform pi
```

To install across all projects:

```bash
harness install slash-command-guard --platform pi --scope user
```

See [Get started](../../getting-started.md) for scope options. Restart Pi or run `/reload` to activate it.

## How it works

An unknown leading command such as `/typo hello` shows `Command /typo not found.` without adding a user message or making a model request.

- Native commands, extension commands (including `/clear`), resolved `/skill:name` invocations, and prompt templates keep their normal behavior.
- Skills and prompt templates can still invoke the model as usual.
- Slashes later in a normal message are unaffected.

## Limits

- If you want to discuss a file path that starts with `/`, prefix it with ordinary text so it is not treated as a command.
