"""Receipt-aware adapter for the installed harness channel CLI; no independent transport."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys


def arguments():
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            self.exit(2, "Invalid partner arguments; see --help.\n")

    parser = Parser()
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("invite", "connect", "read", "send", "wait", "recover"):
        p = commands.add_parser(name)
        if name in {"read", "send", "wait"}:
            p.add_argument("channel")
        if name not in {"invite", "connect"}:
            p.add_argument("receipt", type=Path)
        if name in {"invite", "connect", "send"}:
            p.add_argument("--file", type=Path)
        if name in {"read", "wait"}:
            p.add_argument("--after", type=int, default=0)
        if name == "wait":
            p.add_argument("--timeout", type=float, default=15)
        if name == "recover":
            p.add_argument("--invitation", action="store_true")
    return parser.parse_args()


def main():
    args = arguments()
    root = Path(os.environ.get("HARNESS_STATE_DIR") or Path.home() / ".harness").expanduser()
    if not root.is_absolute():
        sys.exit("Use an absolute local state directory.")
    receipts = (root / "channels" / "receipts").resolve()
    binary = Path(json.loads(Path(__file__).with_name("runtime.json").read_text("utf-8"))["runtime"])
    if not binary.is_absolute() or not binary.is_file():
        sys.exit("The staged persistent runtime is unavailable; repair this installation.")
    cli = [str(binary), "channel"]
    env = os.environ.copy()
    env.pop("HARNESS_CHANNEL_PARTICIPANT", None)
    if args.action in {"invite", "connect"}:
        # Remember this path even if the process is interrupted after the transaction.
        label = ("parent-" if args.action == "invite" else "child-") + secrets.token_hex(16)
        path = receipts / f"channel-{label}.json"
        print(f"Private local recovery receipt: {path}", file=sys.stderr, flush=True)
        cmd = [*cli, args.action, "--save-as", label]
        if args.action == "invite" and args.file:
            cmd += ["--file", str(args.file)]
        if args.action == "connect" and args.file:
            # Native file input keeps invitation bytes out of shell/child argv.
            with args.file.open("rb") as source:
                boot = subprocess.run(cmd, env=env, stdin=source, stdout=subprocess.PIPE)
        else:
            boot = subprocess.run(cmd, env=env, stdout=subprocess.PIPE)
        if boot.returncode:
            return boot.returncode
        data = json.loads(boot.stdout)
        if args.action == "invite":
            print(json.dumps({k: data[k] for k in ("channel", "invitation", "receipt")}))
            return 0
        args.channel, args.receipt = data["channel"], Path(data["receipt"])

    path = args.receipt
    if (not path.is_absolute() or path.resolve().parent != receipts or path.is_symlink()
            or not re.fullmatch(r"channel-(parent|child)-[0-9a-f]{32}\.json", path.name)):
        sys.exit("Not a retained pairing receipt for this local state.")
    receipt = json.loads(path.read_text(encoding="utf-8"))
    channel = receipt["channel"]
    if not re.fullmatch("[0-9a-f]{32}", channel) or getattr(args, "channel", channel) != channel:
        sys.exit("The receipt is not for the selected channel.")
    env["HARNESS_CHANNEL_PARTICIPANT"] = receipt["participant"]
    action = "read" if args.action in {"connect", "recover"} else args.action
    cmd = [*cli, action, channel]
    if action in {"read", "wait"}:
        cmd += ["--after", str(getattr(args, "after", 0))]
    if action == "wait":
        cmd += ["--timeout", str(args.timeout)]
    if action == "send" and args.file:
        cmd += ["--file", str(args.file)]
    if args.action in {"connect", "recover"}:
        snapshot = subprocess.run(cmd, env=env, stdout=subprocess.PIPE)
        if snapshot.returncode:
            return snapshot.returncode
        result = {**json.loads(snapshot.stdout), "receipt": str(path)}
        if getattr(args, "invitation", False):
            if "invitation" not in receipt:
                sys.exit("Only the inviting endpoint retains its original invitation.")
            result["invitation"] = receipt["invitation"]
        print(json.dumps(result, ensure_ascii=True))
        return 0
    # POSIX wait is the runtime process itself, so cancelling it never strands a wrapper.
    if os.name != "nt":
        os.execve(binary, cmd, env)
    return subprocess.run(cmd, env=env).returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError):
        sys.exit("Unable to use this local receipt or installation; check its path and permissions.")
    except KeyboardInterrupt:
        sys.exit(130)
