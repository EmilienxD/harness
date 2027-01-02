# Grill me in cloud

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.
Portable skill payload: works in any coding agent runtime that loads `SKILL.md` and can run Python 3.11+.

Turn a plan or design into a visual interview on your own private board. Compare options, explore explanations, and answer questions from your computer or phone. Each round builds on your answers until you and the agent agree on what to build.

## When to use it

Use Grill me in cloud before building a feature with several connected decisions, especially when a visual comparison will make the choices easier to judge. The board can show images, diagrams, code excerpts, short video previews, and interactive explanations. Earlier rounds stay available as you work through the design.

If you prefer to keep the interview entirely in your conversation, use [grill-me](grill-me.md) instead.

## Install and connect

You need your own private board, a Vercel account, and a Supabase project. Follow the [private deployment setup](https://github.com/EmilienxD/harness/tree/main/apps/grill#personal-deployment) before connecting the tool. There is no shared public instance. Keep your deployment address and access code private.

Install for the supported Harness target you use. Run the matching command below, not all five. See [Get started](../../getting-started.md) for the full installer command and user-wide installation.

```bash
harness install grill-me-in-cloud --platform claude
harness install grill-me-in-cloud --platform chatgpt
harness install grill-me-in-cloud --platform pi
harness install grill-me-in-cloud --platform antigravity
harness install grill-me-in-cloud --platform grok
```

The package installs only the shared skill and its helper CLI (plus provider discovery metadata for ChatGPT). It installs no hooks, no Pi extension, no background daemon, and requires neither Aboard nor Paseo. Restart Claude Code or ChatGPT after installation if needed; in Pi, restart or run `/reload`.

### Using the portable payload in other runtimes

Harness officially installs and tracks receipts for Claude Code, ChatGPT, Pi, Antigravity (`.agents/skills/grill-me-in-cloud/` at project scope, `~/.gemini/config/skills/grill-me-in-cloud/` at user scope), and Grok Build (`.agents/skills/grill-me-in-cloud/` at project scope, `~/.agents/skills/grill-me-in-cloud/` at user scope). Because `grill-me-in-cloud` is a self-contained skill plus Python CLI, the exact same directory also works directly in other runtimes that support skills, without installing hooks or depending on Paseo:

- **Other runtimes:** copy the installed `grill-me-in-cloud` skill directory into the runtime's skill folder and configure `HARNESS_GRILL_URL` and `HARNESS_GRILL_CODE`.

### Configure your private board

Set `HARNESS_GRILL_URL` to your deployment address and `HARNESS_GRILL_CODE` to its four-digit access code in the environment that launches your agent. Keep the code out of version control. You can also save private connection settings through [Configuration](../../configuration.md#hosted-grill-board) (`.harness/config.local.json`, `.harness/config.json` for URL only, or `~/.harness/config.json`).

## Start an interview

Invoke the skill manually and give the agent your proposal and the constraints you already know. For example:

- **Claude Code:** `/grill-me-in-cloud Review the checkout redesign`
- **ChatGPT:** `$grill-me-in-cloud Review the checkout redesign`
- **Pi:** `/skill:grill-me-in-cloud Review the checkout redesign`
- **Antigravity:** `/grill-me-in-cloud Review the checkout redesign`
- **Grok Build:** `/grill-me-in-cloud Review the checkout redesign`

The agent starts an interview, prepares round files and any media outside your project checkout, publishes the round, and shows you the round number, question count, and clickable board link before waiting for your answers. Open the link and enter your access code.

![Grill-Me board showing a checkout comparison, recommended answer, and four example project sessions across Pi, Antigravity, ChatGPT, and Claude](../../assets/grill-interview.png)

Here, the fictional Northstar Shop project compares a one-page checkout with guided steps. The explanation shows both layouts side by side, with answer choices and a recommendation underneath. The sidebar keeps interviews for different projects separate across all four providers, so you can return to another session at any time.

All screenshots on this page show the locally running app with fictional projects and sample rounds. No personal deployment or private project data is shown.

## Diagrams and interactive canvases

When architecture or flow matters, the agent can embed Mermaid diagrams that render automatically inside an integrated **Excalidraw** canvas. Instead of describing a layout change purely in text, you can mark it up directly on the diagram:

- Pan, zoom, or open **Fullscreen** to inspect larger flows without leaving the question.
- Click **Edit diagram** to unlock the Excalidraw drawing toolbar, rearrange nodes, sketch alternatives, draw arrows, or add visual notes right on top of the agent's diagram.
- Edits save automatically as you draw, and **Reset to original** restores the agent's starting diagram at any time.
- When you submit the round, the board pins a rendered PNG of your edited canvas so the agent retrieves your exact visual modifications automatically for the next round.

![Grill-Me board showing an interactive Excalidraw canvas with a color-coded webhook delivery diagram in Edit diagram mode and a user-drawn retry queue annotation](../../assets/grill-canvas.png)

In this example, the fictional Pulse Events project shows a Mermaid webhook delivery flow inside Excalidraw. With **Edit diagram** active, the user adds an annotation requesting a retry queue with backoff directly below the worker node before submitting the round.

## Answer a round

1. Read the question, explanation, and recommendation. Explore any visual comparisons, interactive explanations, or embedded diagrams.
2. Select an option or write a custom answer. Add a note when your reasoning matters. Your edits save automatically.
3. Continue through the questions. Use **Add Additional Notes** after the final question for context that applies to the whole round.
4. Choose **Review prompt** and check the combined answers before submitting them.

![Prompt review dialog showing selected answers, notes, edited diagram feedback, copy icon, and active Submit answers button](../../assets/grill-rounds.png)

The review shows the exact prompt that will be released to your agent, including selected answers, additional notes, and any edited diagram summaries.

## Submit answers, waiting, and continuation

Choose **Submit answers** inside the prompt review dialog when your answers are ready:

- **Submit answers** works whether your agent is currently waiting or completely offline. Draft edits stay private on the board until you explicitly submit them.
- Each submission creates an immutable version (including pinned revisions of any edited diagrams). While the round is still active, you can revise your answers and confirm a new submission; earlier rounds remain read-only.
- **Copy** remains available if you prefer to paste the reviewed prompt into any conversation yourself.

While an agent is active, it waits for your submission through a single ordinary CLI command (`grill.py wait`). When you submit answers on the board, the waiting process returns your reviewed prompt (and downloads any pinned edited diagram PNGs automatically) so the agent continues directly to the next round.

If you stop the agent, close your laptop, or switch to a different provider while answering on your phone, you can still submit your answers on the board. Submitting will not wake up a stopped agent automatically. When you come back, open any agent session (even a different provider), ask it to continue the interview (or pass the board link), and it discovers the interview, reads prior rounds and your latest submission through `list` / `history` / `wait`, and continues cleanly.

## Answer from your phone

Open your own board on your phone to continue an interview away from your desk. You can read explanations, choose answers, add context, and submit the round just as you would on a computer. Use the question buttons to move through the round. Your answers save automatically.

![Mobile Grill-Me board showing an offline editing status comparison and selected recommended answer for the fictional Field Notes project](../../assets/grill-mobile.png)

In this example, Field Notes compares offline and synced states while choosing how offline editing should work. The recommendation, selected choice, and custom-answer field remain available on the smaller screen.

## Images, videos, and private sessions

Ask the agent for media when it helps explain a decision. Images need no additional video software. Video publication requires FFmpeg on your computer. Keep clips short, with each video under 20 MiB. A round supports up to 30 assets totaling 50 MiB.

Edited diagrams save automatically and pin their rendered PNGs to each submission version. When the agent receives your submission through the CLI, it retrieves the pinned PNG files into a temporary directory outside your checkout so it can inspect them directly.

Keep session links and your access code private. Each user hosts their own instance. Older `provider:session` board links continue to resolve to their historical interviews and assets.

## Upgrading from older releases and recovering interrupted work

Older releases (`2.x`) used provider hooks, a Pi extension, and optional Aboard/Pi terminal relays. When upgrading:

1. **Database first:** run `supabase db push` in `apps/grill` so the forward migrations create immutable submissions, migrate historical terminal-submitted answers, and retire the old relay tables while keeping historical interviews, rounds, assets, and old `provider:session` links intact.
2. **Board app second:** deploy the updated `apps/grill` build to Vercel and reload open board tabs.
3. **Agent package last:** run `harness upgrade` (or `harness install grill-me-in-cloud --platform <target>`) to switch to `3.1.0`. Harness removes only its own legacy Grill hook fragments, scripts, and Pi extension while preserving unrelated hooks, shared dependencies needed by other packages, and your private board config.

If an older `2.x` session had unfinished local drafts or outbox files staged before upgrading, Harness leaves them untouched outside the repository under your local state directory (`~/.local/state/harness/grill/` on Linux/macOS, `%LOCALAPPDATA%\harness\grill\` on Windows, or `$HARNESS_STATE_DIR/grill/`). Inspect `inboxes/` and `outbox/` there to recover any unpublished round JSON before clearing old directories manually.

## Support limits and troubleshooting

- **No automatic wake-up:** submitting answers while the agent is stopped stores them safely on the board; restart or message an agent to resume.
- **No external relay or daemon:** Aboard and Pi relays are retired. You do not need VS Code, Aboard, Paseo, or background hooks to use Grill me in cloud.
- **Connection errors:** check `HARNESS_GRILL_URL`, `HARNESS_GRILL_CODE`, `.harness/config.local.json`, and your network connection.
- **Forked conversations:** start a new interview explicitly if you want a separate board thread rather than continuing the previous interview ID.
- **Keep versions aligned:** upgrade your database, private board deployment, and installed Harness package together.
