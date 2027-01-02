export type ProviderDisplay = {
  id: string | null;
  name: string;
  icon: string;
  known: boolean;
};

export const KNOWN_PROVIDERS = ["claude", "chatgpt", "codex", "pi", "antigravity", "grok"] as const;

const KNOWN_PROVIDER_DISPLAY: Record<string, { name: string; icon: string }> = {
  claude: { name: "Claude", icon: "/anthropic.svg" },
  anthropic: { name: "Claude", icon: "/anthropic.svg" },
  "claude-code": { name: "Claude", icon: "/anthropic.svg" },
  chatgpt: { name: "ChatGPT", icon: "/openai.svg" },
  openai: { name: "ChatGPT", icon: "/openai.svg" },
  codex: { name: "Codex", icon: "/openai.svg" },
  pi: { name: "Pi", icon: "/pi.svg" },
  antigravity: { name: "Antigravity", icon: "/antigravity.svg" },
  agy: { name: "Antigravity", icon: "/antigravity.svg" },
  grok: { name: "Grok Build", icon: "/grok.svg" },
  "grok-build": { name: "Grok Build", icon: "/grok.svg" },
  "grok build": { name: "Grok Build", icon: "/grok.svg" },
  cursor: { name: "Grok Build", icon: "/grok.svg" },
};

export const GENERIC_PROVIDER_ICON = "/provider-generic.svg";

export function normalizeProviderMetadata(value: string | null | undefined): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  return trimmed.length ? trimmed : null;
}

export function resolveProviderDisplay(provider: string | null | undefined): ProviderDisplay {
  const normalized = normalizeProviderMetadata(provider);
  if (!normalized) {
    return {
      id: null,
      name: "Portable",
      icon: GENERIC_PROVIDER_ICON,
      known: false,
    };
  }
  const known = KNOWN_PROVIDER_DISPLAY[normalized.toLowerCase()];
  if (known) {
    return {
      id: normalized,
      name: known.name,
      icon: known.icon,
      known: true,
    };
  }
  return {
    id: normalized,
    name: normalized,
    icon: GENERIC_PROVIDER_ICON,
    known: false,
  };
}
