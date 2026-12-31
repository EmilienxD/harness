import type { IconName, ToolMeta } from "@/components/docs/content";

export const siteConfig = {
  name: "Harness",
  title: "Harness documentation",
  description: "Install and configure Harness skills, hooks, CLI tools, guards, and extensions for Claude Code, ChatGPT, Pi, and Antigravity.",
  repositoryUrl: "https://github.com/EmilienxD/harness",
  repositoryLabel: "Repository",
  editBaseUrl: "https://github.com/EmilienxD/harness/blob/main/docs/user/",
};

export type NavItem = string | { path: string; label: string } | { dir: string };

export interface NavGroupConfig {
  title: string;
  items: NavItem[];
}

export interface NavTabConfig {
  label: string;
  groups: NavGroupConfig[];
}

export const navigation: NavTabConfig[] = [
  {
    label: "Guides",
    groups: [
      { title: "Get started", items: [{ path: "index", label: "Introduction" }, "getting-started", "configuration"] },
      { title: "Scripted installation", items: ["ci-usage"] },
    ],
  },
  {
    label: "Workflows",
    groups: [
      { title: "Workflows", items: [{ path: "tools/workflows", label: "Overview" }] },
      {
        title: "Planning",
        items: [
          "tools/workflows/audit",
          "tools/workflows/breakdown-help-wanted-issue",
          "tools/workflows/grill-me",
          "tools/workflows/grill-me-in-cloud",
          "tools/workflows/lavish",
          "tools/workflows/prototype",
          "tools/workflows/read-all-adrs",
          "tools/workflows/websearch",
          "tools/workflows/writing-adrs",
        ],
      },
      {
        title: "Building",
        items: [
          "tools/workflows/flush-out-useless-tests",
          "tools/workflows/issue-readers",
          "tools/workflows/issue-writers",
          "tools/workflows/tdd",
        ],
      },
      {
        title: "Engineering",
        items: [
          "tools/workflows/resolving-merge-conflicts",
          "tools/workflows/setup-git-worktree-maker",
        ],
      },
      { title: "Shipping", items: ["tools/workflows/setup-help"] },
    ],
  },
  {
    label: "Productivity",
    groups: [
      { title: "Productivity", items: [{ path: "tools/productivity", label: "Overview" }] },
      {
        title: "Skills",
        items: [
          "tools/productivity/caveman",
          "tools/productivity/cleanup-git",
          "tools/productivity/decisions",
          "tools/productivity/handoff",
          "tools/productivity/handoff-grilling",
          "tools/productivity/next-decision",
          "tools/productivity/setup-command-aliases",
          "tools/productivity/setup-text-replacements",
          "tools/productivity/stop-overthinking",
          "tools/productivity/todo-hitl",
          "tools/productivity/writing-for-agents",
          "tools/productivity/zoom-out",
        ],
      },
      {
        title: "CLI tools, hooks & multi-agent",
        items: [
          "tools/productivity/agent-launcher",
          "tools/productivity/chrome-devtools",
          "tools/productivity/enable-desktop-notification",
          "tools/productivity/mid-prompt-skills",
          "tools/productivity/subagents",
          "tools/productivity/web-toolkit",
        ],
      },
    ],
  },
  {
    label: "Guards",
    groups: [
      { title: "Guards", items: [{ path: "tools/guards", label: "Overview" }] },
      {
        title: "Cross-provider guards",
        items: [
          "tools/guards/command-guard",
          "tools/guards/no-new-documents",
          "tools/guards/prefer-fewer-comments",
          "tools/guards/redirect-subagents",
          "tools/guards/usage-limit-wait",
        ],
      },
      {
        title: "Pi guard extensions",
        items: [
          "tools/guards/exclude-unwanted-tools",
          "tools/guards/slash-command-guard",
        ],
      },
    ],
  },
  {
    label: "Extensions",
    groups: [
      { title: "Extensions", items: [{ path: "tools/extensions", label: "Overview" }] },
      {
        title: "VS Code extensions",
        items: [
          "tools/extensions/aboard",
          "tools/extensions/auto",
        ],
      },
      {
        title: "Pi extensions",
        items: [
          "tools/productivity/background-shell",
          "tools/productivity/calm",
          "tools/productivity/clear-alias",
          "tools/productivity/copy-all",
          "tools/productivity/effort-alias",
          "tools/productivity/environment-context",
          "tools/productivity/file-mentions",
          "tools/productivity/polished-code-blocks",
          "tools/productivity/statusline",
          "tools/productivity/tool-inspector",
          "tools/productivity/turn-timer",
        ],
      },
    ],
  },
];

export const unlistedPages: Record<string, { tab: string; group: string }> = {
  "tools/workflows/ship": { tab: "Workflows", group: "Unavailable" },
  "tools/guards-and-extensions": { tab: "Guards", group: "Guards" },
};

export const toolMeta: Record<string, ToolMeta> = {
  // Workflows
  "tools/workflows/audit": { kind: "Skill" },
  "tools/workflows/breakdown-help-wanted-issue": { kind: "Skill" },
  "tools/workflows/flush-out-useless-tests": { kind: "Skill" },
  "tools/workflows/grill-me": { kind: "Skill" },
  "tools/workflows/grill-me-in-cloud": { kind: "Skill + CLI", detail: "Skill + portable CLI" },
  "tools/workflows/issue-readers": { kind: "Skill set", detail: "2 skills + CLI" },
  "tools/workflows/issue-writers": { kind: "Skill set", detail: "2 skills + CLI" },
  "tools/workflows/lavish": {
    kind: "Skill",
    external: { creator: "Kun Chen", url: "https://github.com/kunchenguid/lavish-axi" },
  },
  "tools/workflows/prototype": { kind: "Skill" },
  "tools/workflows/read-all-adrs": { kind: "Skill" },
  "tools/workflows/resolving-merge-conflicts": { kind: "Skill" },
  "tools/workflows/setup-git-worktree-maker": { kind: "Skill" },
  "tools/workflows/setup-help": { kind: "Skill" },
  "tools/workflows/tdd": { kind: "Skill" },
  "tools/workflows/websearch": { kind: "Skill" },
  "tools/workflows/writing-adrs": { kind: "Skill" },

  // Productivity
  "tools/productivity/agent-launcher": { kind: "CLI + Skill", detail: "CLI launchers + Claude skill" },
  "tools/productivity/caveman": { kind: "Skill" },
  "tools/productivity/chrome-devtools": {
    kind: "CLI + Skill",
    detail: "Upstream npm CLI + skill",
    external: { creator: "Google (Chrome DevTools)", url: "https://github.com/ChromeDevTools/chrome-devtools-mcp" },
  },
  "tools/productivity/cleanup-git": { kind: "Skill", detail: "Skill + read-only script" },
  "tools/productivity/decisions": { kind: "Skill" },
  "tools/productivity/enable-desktop-notification": { kind: "Hook + Skill", detail: "Hooks, Pi extension + command" },
  "tools/productivity/handoff": { kind: "Skill" },
  "tools/productivity/handoff-grilling": { kind: "Skill" },
  "tools/productivity/mid-prompt-skills": { kind: "Hook", detail: "Hooks + Pi extension" },
  "tools/productivity/next-decision": { kind: "Skill" },
  "tools/productivity/setup-command-aliases": { kind: "Skill" },
  "tools/productivity/setup-text-replacements": { kind: "Skill" },
  "tools/productivity/stop-overthinking": { kind: "Skill" },
  "tools/productivity/subagents": { kind: "Package", detail: "3 skills + CLI runtime" },
  "tools/productivity/todo-hitl": { kind: "Skill set", detail: "2 skills" },
  "tools/productivity/web-toolkit": { kind: "CLI + Skill", detail: "CLI + skill (+ Pi native tools)" },
  "tools/productivity/writing-for-agents": { kind: "Skill" },
  "tools/productivity/zoom-out": { kind: "Skill" },

  // Guards
  "tools/guards/command-guard": { kind: "Hook", detail: "Hooks + Pi extension" },
  "tools/guards/exclude-unwanted-tools": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/guards/no-new-documents": { kind: "Hook + Skill", detail: "Hooks, Pi extension + 2 skills" },
  "tools/guards/prefer-fewer-comments": { kind: "Hook", detail: "Hooks + Pi extension" },
  "tools/guards/redirect-subagents": { kind: "Hook" },
  "tools/guards/slash-command-guard": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/guards/usage-limit-wait": { kind: "Hook" },

  // Extensions (VS Code + Pi)
  "tools/extensions/aboard": { kind: "VS Code extension", sidebarLabel: "VS Code", detail: "VS Code extension + worker skills" },
  "tools/extensions/auto": { kind: "Hook + Skill", sidebarLabel: "VS Code", detail: "Aboard VS Code companion" },
  "tools/productivity/background-shell": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/productivity/calm": {
    kind: "Pi extension",
    sidebarLabel: "Pi ext",
    external: {
      creator: "Kun Chen",
      url: "https://github.com/kunchenguid/dotfiles/tree/9a4a6387d0dd6f4bf9b8a5a732b406916bbbf95d/home/.pi/agent/extensions/calm",
      fork: true,
    },
  },
  "tools/productivity/clear-alias": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/productivity/copy-all": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/productivity/effort-alias": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/productivity/environment-context": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/productivity/file-mentions": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/productivity/polished-code-blocks": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/productivity/statusline": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/productivity/tool-inspector": { kind: "Pi extension", sidebarLabel: "Pi ext" },
  "tools/productivity/turn-timer": { kind: "Pi extension", sidebarLabel: "Pi ext" },
};

export const homeCards: { title: string; path: string; icon: IconName; description: string }[] = [
  { title: "Get started", path: "getting-started", icon: "rocket", description: "Launch the catalogue, choose providers and scope, and script installs." },
  { title: "Configuration", path: "configuration", icon: "settings", description: "Choose installation scope, connect your private board, and customize tools." },
  { title: "Workflows", path: "tools/workflows", icon: "workflow", description: "Planning, building, and engineering skills such as grill-me and issue-writers." },
  { title: "Productivity", path: "tools/productivity", icon: "zap", description: "Everyday skills, subagents, launchers, notifications, and CLI tools." },
  { title: "Guards", path: "tools/guards", icon: "shield", description: "Lifecycle hooks and Pi guard extensions that check commands, files, and comments." },
  { title: "Extensions", path: "tools/extensions", icon: "puzzle", description: "The Aboard VS Code extension and Pi quality-of-life extensions." },
];
