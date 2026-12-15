import argparse
import json
import os
import platform
import shutil
import sys
import tempfile
from pathlib import Path

from .analysis import analyze
from .archive import Failure, ingest


def doctor(root, args):
    with tempfile.TemporaryFile(dir=root) as probe:
        probe.write(b"ok")
    return {
        "python": platform.python_version(),
        "workspace_writable": True,
        "default_runtime": "mock",
        "paid_calls": "disabled",
        "optional_on_path": {
            cmd: shutil.which(cmd) is not None
            for cmd in ("claude", "codex", "uv", "node", "yt-dlp")
        },
    }


def main():
    parser = argparse.ArgumentParser(prog="knowquarry")
    parser.add_argument(
        "--workspace", type=Path, default=Path.home() / "KnowledgeBase" / "KnowQuarry"
    )
    commands = parser.add_subparsers(required=True)
    commands.add_parser("doctor").set_defaults(run=doctor)
    imp = commands.add_parser("import")
    imp.add_argument("path", type=Path)
    imp.add_argument("--title")
    imp.add_argument("--origin", help="Provenance label only. Never fetched.")
    imp.add_argument("--language")
    imp.add_argument(
        "--caption-type", choices=["unknown", "manual", "auto"], default="unknown"
    )
    imp.set_defaults(run=ingest)
    note = commands.add_parser("analyze")
    note.add_argument("source_id")
    note.add_argument("--profile", default="general")
    note.add_argument("--timeout", type=float, default=10)
    runtime = note.add_mutually_exclusive_group()
    runtime.add_argument("--candidate", type=Path)
    runtime.add_argument("--provider", choices=["mock", "claude-code"], default="mock")
    note.set_defaults(run=analyze)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.workspace.is_symlink():
            raise Failure("Unsafe workspace path")
        root = args.workspace.resolve()
        root.mkdir(parents=True, exist_ok=True)
        print(json.dumps(args.run(root, args)))
    except Failure as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        print("Invalid data or inaccessible workspace", file=sys.stderr)
        return 2
