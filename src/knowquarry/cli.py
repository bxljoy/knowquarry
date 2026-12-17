import argparse
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

from . import config, weekly, youtube
from .analysis import DEFAULT_TIMEOUT, analyze
from .archive import Failure, ingest


def doctor(root, args):
    with tempfile.TemporaryFile(dir=root) as probe:
        probe.write(b"ok")
    return {
        "python": platform.python_version(),
        "workspace_writable": True,
        "default_runtime": "mock",
        "paid_calls": "explicit_opt_in",
        "optional_on_path": {
            cmd: shutil.which(cmd) is not None
            for cmd in ("claude", "codex", "uv", "node", "yt-dlp")
        },
        "youtube": youtube.detect().as_dict(),
    }


def acquire(root, args):
    return youtube.acquire(root, youtube.Request(args.url, args.language))


def interactive():
    """True only for a real terminal session. Pipes, CI and dumb terminals never get a UI."""
    return (
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and os.environ.get("TERM", "") not in ("", "dumb")
        and not os.environ.get("CI")
        and not os.environ.get("KNOWQUARRY_NO_UI")
    )


def launch(start):
    if not interactive():
        print(
            "The interactive UI needs a terminal. Use the subcommands, for example "
            "`knowquarry doctor`, or see `knowquarry --help`.",
            file=sys.stderr,
        )
        return 2
    from . import ui  # Textual loads only here.

    return ui.run(start)


def main():
    parser = argparse.ArgumentParser(
        prog="knowquarry",
        description="Run without arguments in a terminal for the setup wizard and dashboard.",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        help="Defaults to the configured workspace, else ~/KnowledgeBase/KnowQuarry",
    )
    if len(sys.argv) == 1:
        if interactive():
            return launch("auto")
        parser.print_help(sys.stderr)
        return 2
    commands = parser.add_subparsers(required=True)
    commands.add_parser("setup", help="Open the setup wizard").set_defaults(run="setup")
    commands.add_parser("ui", help="Open the dashboard").set_defaults(run="auto")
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
    fetch = commands.add_parser(
        "acquire",
        help="Fetch one YouTube video's subtitles with your own yt-dlp",
        description=(
            "Runs the yt-dlp on your PATH for subtitles only: no video or audio, cookies, "
            "login or proxies. Use it only for content you have permission to acquire and "
            "use; see ADR 0006. Never starts an analysis."
        ),
    )
    fetch.add_argument("url", help="YouTube video URL or ID")
    fetch.add_argument(
        "--language", help="Subtitle language, e.g. en. Default: the video's own"
    )
    fetch.set_defaults(run=acquire)
    note = commands.add_parser("analyze")
    note.add_argument("source_id")
    note.add_argument("--profile", default="general")
    note.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="Seconds, at most 1800",
    )
    runtime = note.add_mutually_exclusive_group()
    runtime.add_argument("--candidate", type=Path)
    runtime.add_argument(
        "--provider", choices=["mock", "codex", "claude-code"], default="mock"
    )
    note.add_argument(
        "--allow-remote",
        action="store_true",
        help="Consent to send this transcript to the provider",
    )
    note.add_argument("--model", help="Explicit model for the authorized request")
    note.add_argument(
        "--auth",
        choices=["chatgpt", "api-key"],
        help="Codex login mode. Default chatgpt: your own `codex login`",
    )
    note.add_argument(
        "--allow-paid-api",
        action="store_true",
        help="Confirm a Codex API-key run billed at API rates",
    )
    note.add_argument(
        "--max-budget-usd",
        type=float,
        help="Claude Code only: positive API budget passed to the CLI",
    )
    note.set_defaults(run=analyze)
    catalog = commands.add_parser(
        "discover", help="Queue sources from a local JSON catalog"
    )
    catalog.add_argument("catalog", type=Path)
    catalog.set_defaults(run=weekly.discover)
    commands.add_parser("status", help="Show the local weekly queue").set_defaults(
        run=weekly.status
    )
    retry = commands.add_parser("retry", help="Requeue failed or waiting jobs")
    retry.add_argument("source_id", nargs="?")
    retry.set_defaults(run=weekly.retry)
    run = commands.add_parser(
        "run", help="Process dated local jobs with the mock runtime"
    )
    run.add_argument("--limit", type=int, default=30)
    run.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT, help="Seconds, at most 1800"
    )
    run.set_defaults(run=weekly.run)
    digest = commands.add_parser("digest", help="Render one local publication week")
    digest.set_defaults(run=weekly.digest_week)
    for command in (run, digest):
        command.add_argument("--week", help="Publication week as YYYY-Www")
        command.add_argument(
            "--timezone", default="UTC", help="Timezone for the current date"
        )
    args = parser.parse_args()
    if args.run in ("setup", "auto"):
        return launch(args.run)
    if args.run is analyze:
        remote = args.provider in ("codex", "claude-code") and args.candidate is None
        if not remote and (
            args.allow_remote
            or args.model is not None
            or args.max_budget_usd is not None
            or args.auth is not None
            or args.allow_paid_api
        ):
            parser.error("Remote options require --provider codex or claude-code")
        if args.provider != "codex" and (args.auth is not None or args.allow_paid_api):
            parser.error("--auth and --allow-paid-api apply only to --provider codex")
    os.umask(0o077)
    try:
        if args.workspace is None:
            # Only the workspace comes from configuration. Runtime, model and consent stay explicit flags.
            saved = config.load()
            args.workspace = saved.workspace if saved else config.default_workspace()
        if args.workspace.is_symlink():
            raise Failure("Unsafe workspace path")
        root = args.workspace.resolve()
        root.mkdir(parents=True, exist_ok=True)
        print(json.dumps(args.run(root, args)))
    except Failure as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except sqlite3.Error:
        print("Weekly database operation failed", file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        print("Invalid data or inaccessible workspace", file=sys.stderr)
        return 2
