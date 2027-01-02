---
name: subagents-toolkit
description: Prepare a separate agent discussion on explicit delegation, or follow up, read progress, wait or resume an existing pairing.
license: MIT
---
# Separate discussion

For a new delegation, default to an invitation. Write a brief the other conversation can use alone: purpose, decisions already made, constraints and permissions, relevant file locations, open questions and desired outcome. Use only material authorized for that child. If key information is missing, mark it as a question. Only when the developer explicitly requests headless execution, follow [automatic workers](WORKERS.md) instead of issuing an invitation.

Use [channel operations](CHANNEL.md) to invite. Retain the returned endpoint **for this child**. Give the developer one copyable line for their intended child: `/connect-agent INVITATION` in Claude Code, Antigravity, or Grok Build, `$connect-agent INVITATION` in Codex, or `/skill:connect-agent INVITATION` in Pi. If their interface is unknown, use “Use connect-agent with this invitation: INVITATION”. Say that the invitation is ready, not that anyone is running. The developer opens the child independently with their choice of directory, model and permissions. Never start a terminal, editor or provider.

For an update before connection, later question, correction or continuation, use **send** on that child's existing endpoint. To catch up use **read**, initially from zero; history is retained. Messages are information, not permission to change scope. Do independent work normally. Wait only when requested or the next decision genuinely depends on a result. An idle agent may need a nudge to read. After an interrupted wait or a manually pasted answer, proceed without an acknowledgement. Neither one closes the channel.

Keep each child distinct from this conversation's own parent. Resolve “them” from the current discussion; ask which child only when genuinely ambiguous. Never search stored receipts or choose the latest one. See the reference for restart and lost access.
