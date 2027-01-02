---
name: grill-me-in-cloud
description: Developer-invoked only. Stress-test a plan through branching interview rounds on a persistent hosted board.
argument-hint: "[plan or design]"
license: MIT
metadata:
  author: EMB
disable-model-invocation: true
---

Interview the developer relentlessly until you reach a shared understanding. Map this as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled: the questions you can ask _now_ without guessing at answers you haven't heard yet. Ask the whole frontier in one round: number each question, give 1–4 options, and provide your recommended answer. Prefer giving your recommendation as **the first option** (A) for readability. Then publish the round to the hosted board, show the developer the link, and wait for submitted answers before the next round.

Each round the developer answers reshapes the tree: settled decisions push the frontier outward and unblock questions that **depend** on them. Recompute the frontier and ask the next round. A question whose answer depends on another question still open in this round belongs to a _later_ round, not this one.

Finding _facts_ is your job, never the developer's. When a frontier question needs a fact from the environment (filesystem, tools, etc.), explore to find it; leave fact lookups out of your questions. When working with sub-agents, ask the unblocked part of the frontier now and hold only questions downstream of unfinished exploration. The _decisions_ are the developer's: present each to them and wait.

Prioritize high-impact decisions (UI/UX changes, failure behavior, scope boundaries, interaction with existing rules, architecture changes, dependency changes, migrations, security concerns) over low-impact implementation details.

When a question cannot be answered solely from the code or judgment, propose researching real-world examples, open-source reuse, benchmarks, or a small prototype before assuming your recommendation is right.

Every question requires an explicit answer from the developer. Silence, omission, an ambiguous response, or answering other questions never approves your recommendation. Keep every unanswered question open with the same question ID in a later round; settle only questions explicitly answered.

The session is done when the frontier is empty: every branch of the design tree has been visited and nothing is silently assumed. Stop using the board workflow once done. Tell the developer you have reached a shared understanding, summarize the core solution in 1–3 sentences, and wait for confirmation before starting implementation.

## Board CLI workflow

Resolve `scripts/grill.py` relative to this `SKILL.md` directory and quote the full script path so paths with spaces work on every OS. Run it with `python` on Windows or `python3` on macOS/Linux (`python "<skill-dir>/scripts/grill.py" <command>`). Every `grill.py` command talks to the hosted board over the network and stores private state outside the project checkout, so invoke it with network/unsandboxed access when your shell tool supports sandbox bypass. Run `--help` on any command for flags.

1. **Start or recover an interview**
   - **New interview**: run `start --title "<concise human title>"` (optionally pass `--provider <name>` such as `antigravity`, `claude`, `codex`, `grok`, `pi`). This returns the interview ID, board URL, and stable private paths outside the checkout (`Round JSON`, `Assets directory`, `Assets URL prefix: assets/`).
   - **Resume or continue an existing interview**: when given an interview ID or board URL, run `history <id-or-url>` to recover prior questions, choices, notes, and edited diagrams, and `wait <id-or-url>` to retrieve the latest submitted answers (or wait if still pending). When no ID or URL was given, run `list` to identify interviews by project, title, ID, round, and state without guessing.

2. **Draft and publish a round**
   - Write any supporting media into the interview's `Assets directory` first, then write the complete round JSON to the interview's `Round JSON` path with native file tools. Writing files alone has no effect on the board.
   - Run `publish <interview-id>` for Round 1, or `publish <interview-id> --after-round <round-id> --after-version <version>` for Round 2+ using the exact round ID and submission version you actually read.
   - On a validation error, edit the same `Round JSON` in place and re-run `publish`.
   - On `stale_submission_version` or `stale_predecessor` (exit 15), refresh before advancing: run `wait` or `history` to read the newer submission or active round, reconsider your frontier, update `Round JSON`, and publish against the new version.

3. **Show the link and wait**
   - Immediately after `publish` succeeds, **in the same assistant turn**, output the concise link line (`Round <round-number> with <questions-count> questions available at <url>`) **and** invoke `wait <interview-id> --round <round-id>` as a single shell command (with a short foreground wait if your shell tool supports backgrounding, so the link is visible immediately while waiting). Never stop after printing the link without starting `wait`.
   - **Waiting and background handoff**: when your shell tool moves the running `wait` command to a background task, it is still running. End your response cleanly without calling more tools so the runtime notifies and wakes you automatically when `wait` finishes. Keep a single `wait` process; never kill it, poll its status, or launch a second `wait` while one is active.
   - Re-run `wait <interview-id> --round <round-id>` only after the previous `wait` process has exited with **timeout** (exit 10) or **download error** (exit 16), or when resuming in a later turn/session.
   - Treat non-zero outcomes strictly as control states, never as answers:
     - `10` timeout: still pending; re-run `wait` or check with the developer.
     - `11` superseded: another round is active; inspect with `history` or `wait --round <active-round-id>`.
     - `12` finished, `13` missing, `14` auth error, `130` interrupted: report clearly to the developer and stop.
     - `16` image download failed: retry `wait` so edited diagram feedback is never dropped.

4. **Review answers and continue**
   - Read every submitted choice, note, unanswered question ID (keep open), and every local `Diagram image` path returned by `wait` or `history` using your file/image reading tool before drafting the next round.
   - Repeat from step 2 until the frontier is empty.

Nothing persists visually between rounds or between questions: give every question all the context, styles, scripts, and media it needs. The developer answers from the board alone, with no access to the codebase: quote relevant code lines as a captioned code block with path and line range, inside `<details>` when long.

## Round JSON

```json
{
  "questions": [{
    "id": "Q1",
    "question": "When should a round become visible?",
    "explanation_html": "<p>Rounds may reference images, so the order of writes matters.</p>",
    "recommendation": "A",
    "options": [
      {"letter": "A", "label": "Publish explicitly", "detail": "Invoke publication after drafting so work stays private until ready."},
      {"letter": "B", "label": "Publish on write", "detail": "Writing the file publishes immediately with one fewer command."}
    ],
    "init_js": "root.querySelector('select').addEventListener('change', (e) => { root.querySelector('output').textContent = e.target.value; });"
  }]
}
```

- `init_js` is optional, and the board numbers each round.
- IDs are unique `Q1`, `Q2`, …; an unanswered question keeps its ID in later rounds.
- `question` is the plain-text heading. `explanation_html` gives the minimum context needed to choose: a short lead and, when useful, a compact visual of the consequences or uncertainty.
- Options are lettered consecutively from A. Give each `label` a short, descriptive title that identifies the choice on its own. Each plain-text `detail` gives the behavior and tradeoff in one concise sentence; the recommended option's `detail` carries your rationale.
- The board adds a "None of these" choice and a free-text note to every question, so skip catch-all options.

## Explanation HTML

Write semantic HTML; the board styles paragraphs, headings, tables, figures, code, and `<details>`. Custom styling uses the board's variables (`--paper`, `--surface`, `--ink`, `--ink-2`, `--ink-soft`, `--accent`, `--accent-soft`, `--font-head`, `--font-body`), never another theme or CDN design system; only a preview of a product's UI reproduces that product's real look. Helpers: `.grid` (two columns, stacked when narrow), `.panel` (inset card), and `.note` (accent callout). Label code blocks as `<pre><code class="language-python">`; `language-text` keeps diagrams and output plain.

Prefer visuals over long prose. Every visual explains the decision rather than decorating it:

- **Comparisons** align the same criteria and show costs as plainly as benefits.
- **Tables** hold rows that share fields; state what the table shows before it. The board scrolls wide tables horizontally, so avoid forcing cell widths or wrapping.
- **Static diagrams** use inline SVG (`viewBox`, `width="100%"`, `<title>`) with page variables, short labels, and prose outside. SVGs loaded through `<img>` need literal fallbacks such as `var(--surface, #fbfaf6)`.
- **Dynamic & editable diagrams** use a Mermaid figure; give meaningful node groups explicit Mermaid `style` or `classDef` fill, stroke, and text colors using literal hex values so colors survive Excalidraw conversion:

```html
<figure data-grill-diagram="publication-flow">
  <pre class="mermaid">flowchart LR
    A[Write assets] --&gt; B[Publish round]
    B --&gt; C[Developer reviews]</pre>
  <figcaption>Assets are ready before the developer sees the round.</figcaption>
</figure>
```

Give each figure a stable, descriptive `data-grill-diagram` ID unique within its question: start with a letter, then use letters, digits, `_` or `-`, up to 64 characters. Keep the same ID when retaining a diagram's meaning in a later round. Each figure needs one direct `<pre class="mermaid">` with HTML-escaped source (`&amp;`, `&lt;`, `&gt;`) and one direct nonempty `<figcaption>`. Omit Mermaid scripts; the board converts it to an editable Excalidraw canvas and `wait`/`history` download edited PNGs automatically.

- **Images**, such as real project screenshots for UI decisions, use the `assets/` URL prefix and useful alt text. Declare every local media URL in an HTML attribute (`src`, `srcset`, `poster`, dropdown `value`, link `href`, or `data-*`). For interactive previews, read those attributes from `root` in `init_js`; publication uploads the files and rewrites the URLs. Keep each image within 6 MiB and each round within 30 local media references / 50 MiB.
- **Videos** use the same `assets/` directory and URL prefix: `<video src="assets/demo.mp4" controls playsinline preload="none" aria-label="Checkout interaction preview"></video>`. Keep each source and prepared video within 20 MiB; `publish` prepares browser-ready clips with `ffmpeg` on PATH when needed.
- **Demos** use native controls wired in `init_js`, which runs once after mounting with `root` as the question's explanation element (`<script>` tags never run). Query within `root`, prefix IDs with the question ID (`Q1-preview`), keep the explanation clear without interaction, and leave answering to the board's form.
- **Custom CSS** is scoped under `#explanation-Q1`; custom grids use `minmax(0, 1fr)` and `min-width: 0`. Check narrow widths and that SVG labels fit their shapes.
