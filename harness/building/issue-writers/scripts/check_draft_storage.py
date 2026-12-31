"""Before writing draft contents, verify local Git exclusion without changing tracked files."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
script_dir = Path(__file__).resolve().parent
if not (script_dir / "issues_core.py").is_file():  # source checkout; installed copies sit together
    sys.path.insert(0, str(script_dir.parent))
from issues_core import BATCH_ID_PATTERN, BATCH_META_FILE, DRAFT_FILENAME_PATTERN, DRAFTS_DIR


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", check=False)


def prepare(cwd: Path, batch_id: str, names: list[str]) -> str:
    top = git(cwd, "rev-parse", "--show-toplevel")
    if top.returncode or not top.stdout.strip():
        raise ValueError("No target Git checkout")
    root = Path(top.stdout.strip()).resolve()
    drafts = root / DRAFTS_DIR
    if not BATCH_ID_PATTERN.fullmatch(batch_id):
        raise ValueError("Expected the ID of an existing batch")
    batch = drafts / batch_id
    if batch.resolve() != batch or not (batch / BATCH_META_FILE).is_file():
        raise ValueError("Not a local batch directory")
    if not names or not all(DRAFT_FILENAME_PATTERN.fullmatch(n) for n in names):
        raise ValueError("Expected Markdown filenames inside the selected batch")
    paths = [batch / n for n in names]
    ignore = drafts / ".gitignore"
    if any(p.resolve() != p for p in [*paths, ignore]):
        raise ValueError("Refusing a redirected draft or ignore path")

    def relative(p: Path) -> str:
        return p.relative_to(root).as_posix()

    def tracked(p: Path) -> bool:
        result = git(root, "--literal-pathspecs", "ls-files", "--", relative(p))
        if result.returncode:
            raise ValueError("Could not check the Git index")
        return bool(result.stdout)

    def ignored(p: Path) -> bool:
        result = git(root, "check-ignore", "-q", "--", relative(p))
        if result.returncode not in (0, 1):
            raise ValueError("Could not verify Git exclusion")
        return result.returncode == 0

    if any(tracked(p) for p in paths):
        raise ValueError("A proposed Markdown file is tracked")
    if all(ignored(p) for p in paths):
        return "already-ignored"
    # The publisher removes empty batches. Keep this optional local rule outside each batch.
    if not ignore.exists() and not tracked(ignore):
        try:
            with ignore.open("xb") as out:
                out.write(b"*\n")
        except FileExistsError:
            pass  # A concurrent drafter may have installed a rule. Verify it below.
    if not all(ignored(p) for p in paths):
        raise ValueError("Draft paths are not Git-ignored; keep contents in chat")
    return "drafts-directory"


if __name__ == "__main__":
    try:
        if len(sys.argv) < 3:
            raise ValueError("Usage: check_draft_storage.py BATCH_ID FILENAME.md [FILENAME.md ...]")
        result = prepare(Path.cwd(), sys.argv[1], sys.argv[2:])
        print(json.dumps({"ok": True, "storage": result}))
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        sys.exit(2)
