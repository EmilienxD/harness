---
name: reply-to-agent
description: Send explicitly selected content, a correction, a question or the preceding answer to a paired agent at the developer's request.
license: MIT
---
# Send just this

Identify the intended peer and what the developer authorized. In a connected child, “reply to my parent” means the endpoint from connect, even when this conversation has children of its own. If a destination is genuinely ambiguous, ask; don't broadcast. When invoked alone with a clear task and parent, give a self-contained summary of the relevant result, verification and outstanding limits. If what to share is unclear, ask.

For “send your previous answer”, take the immediately preceding assistant answer available in **this conversation**, excluding unrelated turns. Send a best-effort copy without promising exact reproduction. If it is unavailable after a restart or compaction, say so and send nothing. Offer to send the developer's pasted text; manual copy/paste is the exact-fidelity option. Never extract provider transcripts, intercept future answers or share the private discussion by default.

Use **send** in [channel operations](CHANNEL.md) with only the authorized text. Check that the runtime returned its position. Confirm it was saved for that peer, not read. A send leaves the discussion open for further questions and corrections, without waiting.
