# Polished code blocks

Platforms: **Pi**.

Display numbered code blocks in rounded frames with syntax highlighting, and copy any block cleanly with one command.

## Install

```bash
harness install polished-code-blocks --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `polished-code-blocks` when you want code in assistant replies to stand out cleanly from prose and want exact, fence-free copying without manually selecting wrapped terminal lines.

## How to use it

Frames are enabled automatically on each session start or reload.

- **`/code-blocks`** (or **`/code-blocks demo`**): Opens a local preview of framed blocks with no model request. Press any key to close it. Preview blocks are not numbered.
- **`/code-blocks off`** / **`/code-blocks on`**: Temporarily switch back to Pi's default code fences or re-enable frames. This toggle resets to enabled on the next session start or reload.
- **`/copy-block [number]`**: Copy a numbered assistant code block (for example, `/copy-block 1`), or omit the number to copy the latest block. Copying works even when frames are turned off, preserves original indentation, lines, and Unicode (without frames, fences, or terminal wrapping), and makes no model request.

## Notes and caveats

- Block numbers start at `1` across assistant messages on the active session branch (including nested blocks) and update automatically on resume, reload, and branch navigation.
- Only assistant text blocks are numbered for copying, not thinking output, tool output, or previews.
- At very narrow terminal widths, the language label may truncate or the frame may be omitted, but block numbers still work with `/copy-block`.
- Does not affect Calm's tool or thinking display, raw tool output, stored messages, or model requests.
- To remove it, run `harness uninstall polished-code-blocks --platform pi` (adding `--scope user` if installed globally), then run `/reload`.

