"""Invoke the installation-bound runtime; private input stays on stdin or in a named file."""

import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    binary = Path(
        json.loads(
            Path(__file__).with_name("runtime.json").read_text(encoding="utf-8")
        )["runtime"]
    )
    if not binary.is_absolute() or not binary.is_file():
        sys.exit(
            "The staged persistent runtime is unavailable; repair this installation."
        )
    cmd = [str(binary), "worker", *sys.argv[1:]]
    if os.name != "nt":
        os.execv(binary, cmd)
    return subprocess.run(cmd).returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError):
        sys.exit("Unable to use this local runtime installation.")
    except KeyboardInterrupt:
        sys.exit(130)
