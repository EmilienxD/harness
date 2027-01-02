import assert from "node:assert/strict";
import test from "node:test";
import {
  GENERIC_PROVIDER_ICON,
  KNOWN_PROVIDERS,
  normalizeProviderMetadata,
  resolveProviderDisplay,
} from "../src/lib/grill-providers.ts";

test("known providers resolve to their branded names and icons, including Antigravity and Grok Build", () => {
  assert.ok(KNOWN_PROVIDERS.includes("antigravity"));
  assert.ok(KNOWN_PROVIDERS.includes("grok"));
  assert.deepEqual(resolveProviderDisplay("claude"), {
    id: "claude",
    name: "Claude",
    icon: "/anthropic.svg",
    known: true,
  });
  assert.deepEqual(resolveProviderDisplay("Anthropic"), {
    id: "Anthropic",
    name: "Claude",
    icon: "/anthropic.svg",
    known: true,
  });
  assert.deepEqual(resolveProviderDisplay("chatgpt"), {
    id: "chatgpt",
    name: "ChatGPT",
    icon: "/openai.svg",
    known: true,
  });
  assert.deepEqual(resolveProviderDisplay("codex"), {
    id: "codex",
    name: "Codex",
    icon: "/openai.svg",
    known: true,
  });
  assert.deepEqual(resolveProviderDisplay("pi"), {
    id: "pi",
    name: "Pi",
    icon: "/pi.svg",
    known: true,
  });
  assert.deepEqual(resolveProviderDisplay("antigravity"), {
    id: "antigravity",
    name: "Antigravity",
    icon: "/antigravity.svg",
    known: true,
  });
  for (const alias of ["grok", "grok-build", "Grok Build", "cursor"]) {
    assert.deepEqual(resolveProviderDisplay(alias), {
      id: alias,
      name: "Grok Build",
      icon: "/grok.svg",
      known: true,
    });
  }
});

test("unknown or missing provider metadata falls back cleanly without gating access", () => {
  assert.deepEqual(resolveProviderDisplay("opencode"), {
    id: "opencode",
    name: "opencode",
    icon: GENERIC_PROVIDER_ICON,
    known: false,
  });
  assert.deepEqual(resolveProviderDisplay("  future-agent-v2  "), {
    id: "future-agent-v2",
    name: "future-agent-v2",
    icon: GENERIC_PROVIDER_ICON,
    known: false,
  });
  for (const missing of [null, undefined, "", "   "]) {
    assert.equal(normalizeProviderMetadata(missing), null);
    assert.deepEqual(resolveProviderDisplay(missing), {
      id: null,
      name: "Portable",
      icon: GENERIC_PROVIDER_ICON,
      known: false,
    });
  }
});
