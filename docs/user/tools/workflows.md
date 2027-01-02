# Planning, building, and shipping workflows

Install any package below from the Harness catalogue, or run `harness install <package-name>` from your project. Invoke skills as `/skill-name` in Claude Code, Antigravity, or Grok Build, `$skill-name` in ChatGPT, or `/skill:skill-name` in Pi.

| Package | Type | Platforms | Purpose |
| --- | --- | --- | --- |
| [`audit`](workflows/audit.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Audits a codebase and saves evidence-backed findings as Git-ignored Markdown |
| [`breakdown-help-wanted-issue`](workflows/breakdown-help-wanted-issue.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Explores a request and agrees with you on what to build |
| [`flush-out-useless-tests`](workflows/flush-out-useless-tests.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Audits passing tests in up to 35 test files and proposes cleanup for approval |
| [`grill-me`](workflows/grill-me.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Interviews you to stress-test a plan or design |
| [`grill-me-in-cloud`](workflows/grill-me-in-cloud.md) | Skill + CLI | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Publishes visual design interviews and editable Excalidraw diagrams to a private hosted board |
| [`issue-readers`](workflows/issue-readers.md) | Skill set (2 skills + CLI) | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Prepares GitHub issue graphs and commit context for `address-this` and `review-this` |
| [`issue-writers`](workflows/issue-writers.md) | Skill set (2 skills + CLI) | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Drafts specifications and GitHub issues as portable Markdown batches and publishes them safely |
| [`lavish`](workflows/lavish.md) | Skill (External, Kun Chen) | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Creates reviewable HTML artifacts with the Lavish Editor |
| [`prototype`](workflows/prototype.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Builds throwaway design prototypes to answer a design question |
| [`read-all-adrs`](workflows/read-all-adrs.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Reads every project ADR for complete architectural context |
| [`resolving-merge-conflicts`](workflows/resolving-merge-conflicts.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Resolves in-progress Git merge and rebase conflicts |
| [`setup-git-worktree-maker`](workflows/setup-git-worktree-maker.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Creates a project-native command for fully initialized Git worktrees |
| [`setup-help`](workflows/setup-help.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Guides users through setup one step at a time |
| [`tdd`](workflows/tdd.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Developer-invoked test-driven development through behavior-focused red-green vertical slices |
| [`websearch`](workflows/websearch.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Web research with concise answers and a Markdown source index |
| [`writing-adrs`](workflows/writing-adrs.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Writes architectural decision records as durable decision contracts |

`harness install` defaults to the current project, Claude Code, and ChatGPT. Add `--platform claude`, `--platform chatgpt`, `--platform pi`, `--platform antigravity`, or `--platform grok` (alias `cursor`) to target a provider, `--scope user` for a user installation, and `--dry-run` to inspect the installer plan.
