from __future__ import annotations

import pathlib
import re

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCS_USER = REPO_ROOT / "docs" / "user"
PROVIDERS_DIR = REPO_ROOT / "apps" / "docs" / "public" / "providers"
SITE_TS = REPO_ROOT / "apps" / "docs" / "src" / "content" / "site.ts"

CANONICAL_PROVIDERS = {
    "Claude Code": "claude.svg",
    "ChatGPT": "chatgpt.svg",
    "Pi": "pi.svg",
    "Antigravity": "antigravity.svg",
    "Grok Build": "grok.svg",
}


def _public_doc_files() -> list[pathlib.Path]:
    files = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "apps" / "aboard" / "README.md",
        REPO_ROOT / "apps" / "grill" / "README.md",
        SITE_TS,
    ]
    files.extend(sorted(DOCS_USER.rglob("*.md")))
    return files


def test_no_em_dashes_in_public_docs() -> None:
    offenders: list[str] = []
    for path in _public_doc_files():
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            if "\u2014" in line:
                rel = path.relative_to(REPO_ROOT).as_posix()
                offenders.append(f"{rel}:{line_no}: {line.strip()}")
    assert not offenders, "Em dashes (\u2014) are banned in public docs:\n" + "\n".join(offenders)


def test_provider_logos_exist_and_platforms_are_canonical() -> None:
    for provider, filename in CANONICAL_PROVIDERS.items():
        assert (PROVIDERS_DIR / filename).is_file(), f"Missing logo {filename} for {provider}"

    bad_platforms: list[str] = []
    for path in sorted(DOCS_USER.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"^Platforms?: \*\*(.+?)\*\*", text, flags=re.MULTILINE):
            for raw in [part.strip() for part in match.group(1).split(",") if part.strip()]:
                if raw not in CANONICAL_PROVIDERS:
                    rel = path.relative_to(REPO_ROOT).as_posix()
                    bad_platforms.append(f"{rel}: non-canonical provider '{raw}'")
    assert not bad_platforms, "Non-canonical Platforms entries:\n" + "\n".join(bad_platforms)


def test_all_active_tool_guides_have_tool_meta() -> None:
    site_text = SITE_TS.read_text(encoding="utf-8")
    missing: list[str] = []
    for folder in ("workflows", "productivity", "guards", "extensions"):
        for path in sorted((DOCS_USER / "tools" / folder).glob("*.md")):
            slug = path.relative_to(DOCS_USER).with_suffix("").as_posix()
            if slug == "tools/workflows/ship":
                continue
            if f'"{slug}"' not in site_text:
                missing.append(slug)
    assert not missing, "Tool guides missing from toolMeta in site.ts:\n" + "\n".join(missing)
