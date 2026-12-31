# File mentions

Platforms: **Pi**.

Attach a text file's contents or a folder listing directly to your prompt by typing `@` followed by its path.

## Install

```bash
harness install file-mentions --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `file-mentions` to hand Pi specific files or folder listings right in your prompt, such as a design doc or a couple of directories to compare, so the agent does not have to search for them first.

## How to use it

Type **`@`** followed by the file or folder path:

- Relative paths resolve from Pi's current working directory; `~` expands to your home directory.
- Quote paths that contain spaces with double or single quotes, such as `@"docs/design notes.md"` or `@'docs/design notes.md'`.
- A text file attaches its contents. A folder attaches a sorted listing.
- Mentioning the same path twice in one prompt loads it only once. Later prompts read the current contents again.
- Mentions inside inline code or fenced code blocks are ignored.
- Check the notification after submitting to see which references loaded, were truncated, or were skipped.

## Privacy and limits

- Attached file contents are sent to the model and stored in the session history even though the transcript displays only your original prompt. Do not mention secret files unless you intend to share their contents.
- Limits per prompt: up to **20** mentions, **256 KiB** per file, **1 MiB** total file content, and up to **100** entries (**16 KiB**) per folder listing.
- Binary, oversized, or unavailable references are skipped and reported in the notification.

