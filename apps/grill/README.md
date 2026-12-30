# Grill-Me board

A private board for visual design interviews with Claude Code, ChatGPT, Pi, and other skill-capable coding agents (including Antigravity). Your agent publishes questions through the portable `grill.py` CLI. You explore the options, answer them, review the combined prompt, and submit your answers on the board—whether the agent is currently waiting or offline. Each user deploys their own instance. There is no shared public board intended for users. See the [Grill me in cloud guide](../../docs/user/tools/workflows/grill-me-in-cloud.md) for installation and everyday use.

## What you can do

Compare designs with images, diagrams, short video previews, and interactive explanations. Select an option, write a custom answer, or add a note. Add context for the whole round with **Add Additional Notes**. Review the combined prompt before submitting it. Choose **Submit answers** to publish an immutable reviewed submission for your waiting or returning agent, or **Copy** to paste it into any conversation yourself. Return to earlier rounds as read-only history.

Continue from your computer or phone. Answers save automatically, and submitting works even while no agent is connected.

## Personal deployment

You need a Supabase project, a Vercel account, Node.js with npm, and access to this repository. Keep your deployment URL, access code, and server credentials private.

### Prepare Supabase

Create an empty Supabase project. Install the Supabase CLI and open a terminal in the board application's directory. Connect the project and initialize its database and private media storage.

```bash
cd apps/grill
supabase login
supabase link --project-ref <your-project-ref>
supabase db push
```

### Deploy with Vercel

Import this repository into Vercel. Set the project root directory to `apps/grill`. Add the following server environment variables before deploying.

| Variable | What to enter |
| --- | --- |
| `HARNESS_GRILL_URL` | Your private deployment origin with no trailing slash |
| `HARNESS_GRILL_CODE` | Your chosen four-digit access code |
| `HARNESS_GRILL_SESSION_SECRET` | A long random secret for browser sessions |
| `CRON_SECRET` | A different random secret of at least 16 characters for cleanup |
| `SUPABASE_URL` | Your Supabase project URL |
| `SUPABASE_SECRET_KEY` | Your server-only Supabase secret key |

Keep the Supabase secret key server-side. Never expose it in browser settings or commit it. Deploy the application and open your own deployment URL. Enter your chosen access code to check that the board opens.

### Connect your agent

Install `grill-me-in-cloud` for your provider using the [tool guide](../../docs/user/tools/workflows/grill-me-in-cloud.md) (or copy the portable skill directory directly into `.agents/skills/grill-me-in-cloud/` for runtimes such as Antigravity). Set the following values in the environment that launches the agent (or in `.harness/config.local.json` / `~/.harness/config.json`):

```text
HARNESS_GRILL_URL=https://your-board.example
HARNESS_GRILL_CODE=1234
```

Replace both example values with your own deployment settings. No Aboard relay, Pi extension, or provider hook is required. Start an interview and confirm that its private board link opens your deployment.

## Keep your board up to date

Follow this upgrade order when moving from older `2.x` relay-based releases to the portable `3.0.0` board and package:

1. **Apply database migrations first:** from `apps/grill`, run `supabase db push` for your linked project. The forward migrations add immutable `grill_round_submissions`, backfill historical terminal-submitted deliveries, preserve existing rounds, assets, and legacy `provider:session` aliases, and retire the obsolete relay tables (`grill_deliveries`, `grill_aboard_presence`).
2. **Deploy the board application second:** redeploy `apps/grill` through Vercel and reload open board tabs.
3. **Upgrade the installed Harness package last:** run `harness upgrade` (or reinstall `grill-me-in-cloud` `3.0.0`) after finishing or recovering any in-flight `2.x` rounds.

Check that you can open a round (including any older `provider:session` link), save answers, and submit a reviewed prompt for the CLI to retrieve.

## Images, videos, and diagrams

Ask the agent for media when it helps explain a decision. Images work without FFmpeg. Video publication requires FFmpeg on the agent's computer. Keep videos short. Each source and prepared video is limited to 20 MiB. A round supports up to 30 assets totaling 50 MiB. Edited diagrams save automatically and pin their rendered PNGs into each submission version. Use **Reset to original** to discard a diagram's changes.

Review waits for changed diagrams and their images to save. Retry if a save fails.

## Privacy and limits

The board is a personal tool, not a multi-user service. The four-digit code is a lightweight gate, not strong public-facing authentication. Only connect agents whose generated interactive content you trust to run in your browser.

Keep session links and your access code private. Concurrent edits from two devices use the last saved value. Drafts stay private until you choose **Submit answers**; each submission is immutable, and you can confirm a newer submission while the round remains active. Submitting answers does not automatically wake up a stopped agent—reopen or message an agent to continue. Unfinished interviews remain available, and historical `provider:session` links continue to resolve. Finishing an interview archives it for 30 days before cleanup.

Restore a finished interview during that period if you need it again. Publishing a new round restores its interview automatically.
