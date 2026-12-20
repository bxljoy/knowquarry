import argparse
import json
import os
import platform
import shutil
import signal
import sqlite3
import sys
import tempfile
import threading
from contextlib import closing
from dataclasses import asdict
from datetime import date
from importlib import metadata
from pathlib import Path

from . import collection, config, engines, search, weekly, youtube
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
        "analysis_engines": {
            key: asdict(engines.detect(key))
            for key, engine in engines.ENGINES.items()
            if not engine.retired
        },
        "youtube": youtube.detect().as_dict(),
        "search": search.available(),
    }


def acquire(root, args):
    return youtube.acquire(root, youtube.Request(args.url, args.language))


def subscribe(root, args):
    return collection.subscribe(
        root,
        args.url,
        collection.Preferences(
            lookback_days=args.lookback,
            language=youtube.DEFAULT_LANGUAGE
            if args.language is None
            else args.language,
            min_duration=args.min_duration,
            max_duration=args.max_duration,
            exclude_shorts=not args.include_shorts,
            exclude_live=not args.include_live,
        ),
        enabled=not args.disabled,
        preserve_language=args.language is None,
    )


def scan_collect(root, args):
    cancel = threading.Event()
    previous = signal.signal(signal.SIGINT, lambda _sig, _frame: cancel.set())
    try:
        return collection.collect(
            root,
            url=args.url,
            authorized=args.allow_collection,
            discovery_only=args.discovery_only,
            mode=args.mode,
            allowed_videos=args.video,
            limit=args.limit,
            cancel=cancel,
        )
    finally:
        signal.signal(signal.SIGINT, previous)


def find(root, args):
    scope = search.Scope(args.scope)
    with closing(search.Index(root)) as index:
        results = index.search(
            scope,
            " ".join(args.query),
            channel=args.channel,
            since=args.since,
            until=args.until,
            limit=args.limit,
        )
    return search_json(results) if args.json else search_text(scope, results)


def search_json(results):
    return {
        "hint": results.hint or None,
        "words_together": results.together,
        "words_apart": results.apart,
        "unknown_date": results.undated,
        "unavailable": results.unavailable,
        "results": [
            {
                "source_id": hit.source_id,
                "title": hit.title,
                "channel": hit.channel,
                "published_on": hit.published_on and hit.published_on.isoformat(),
                "note": hit.note and str(hit.note),
                "words_together": hit.together,
                "matches": [
                    {
                        "text": "".join(text for text, _ in match.snippet),
                        "segments": match.segments,
                        "start_ms": match.start_ms,
                        "section": match.section,
                        "kind": match.kind,
                    }
                    for match in hit.matches
                ],
            }
            for hit in results.hits
        ],
    }


def search_text(scope, results):
    lines = [search.summary(scope, results)]
    apart = False
    for number, hit in enumerate(results.hits, 1):
        if not hit.together and not apart:
            lines.extend(("", search.APART))
            apart = True
        lines.extend(("", f"{number}. {hit.title}", f"   {search.details(scope, hit)}"))
        for match in hit.matches:
            text = "".join(piece for piece, _ in match.snippet)
            lines.append(f"   [{search.place(match)}] {text}")
        lines.append(f"   {hit.source_id}")
    for notice in search.notices(scope, results):
        lines.extend(("", notice))
    if scope is search.Scope.NOTES and not results.hits and not results.hint:
        lines.append("Add `--in transcripts` to search all archived transcripts.")
    return "\n".join(lines)


def interactive():
    """True only for a real terminal session. Pipes, CI and dumb terminals never get a UI."""
    return (
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and os.environ.get("TERM", "") not in ("", "dumb")
        and not os.environ.get("CI")
        and not os.environ.get("KNOWQUARRY_NO_UI")
    )


def launch(start, workspace=None):
    if not interactive():
        print(
            "The interactive UI needs a terminal. Use the subcommands, for example "
            "`knowquarry doctor`, or see `knowquarry --help`.",
            file=sys.stderr,
        )
        return 2
    from . import ui  # Textual loads only here.

    return ui.run(start, workspace)


class _PrintVersion(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        print(f"{parser.prog} {metadata.version('knowquarry')}")
        parser.exit()


def provider(value):
    if value in engines.ENGINES and (reason := engines.ENGINES[value].unavailable):
        raise argparse.ArgumentTypeError(
            f"{reason} Nothing was sent. Use codex, or mock for an offline preview."
        )
    return value


def main():
    parser = argparse.ArgumentParser(
        prog="knowquarry",
        description="Run without arguments in a terminal for the setup wizard and dashboard.",
    )
    parser.add_argument(
        "-V",
        "--version",
        action=_PrintVersion,
        nargs=0,
        help="Show the installed version and exit.",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        help="Use this workspace for this run only. Defaults to the configured workspace, else ~/KnowledgeBase/KnowQuarry",
    )
    if len(sys.argv) == 1:
        if interactive():
            return launch("auto")
        parser.print_help(sys.stderr)
        return 2
    parser.set_defaults(run=None)
    commands = parser.add_subparsers()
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
        "--language",
        default=youtube.DEFAULT_LANGUAGE,
        help="Subtitle language tag or original (default: en)",
    )
    fetch.set_defaults(run=acquire)
    channel = commands.add_parser(
        "subscribe", help="Save or update a YouTube channel subscription"
    )
    channel.add_argument("url")
    channel.add_argument("--lookback", type=int, choices=[7, 14, 30], default=30)
    channel.add_argument(
        "--language",
        help="Subtitle language tag or original (default for new subscriptions: en)",
    )
    channel.add_argument("--min-duration", type=int, help="Minimum duration in seconds")
    channel.add_argument("--max-duration", type=int, help="Maximum duration in seconds")
    channel.add_argument("--include-shorts", action="store_true")
    channel.add_argument("--include-live", action="store_true")
    channel.add_argument(
        "--disabled",
        action="store_true",
        help="Save without including it in all-enabled collection",
    )
    channel.set_defaults(run=subscribe)
    commands.add_parser("subscriptions", help="List saved subscriptions").set_defaults(
        run=lambda root, _args: {"subscriptions": collection.subscriptions(root)}
    )
    remove = commands.add_parser(
        "unsubscribe",
        help="Remove a subscription without deleting its archived transcripts",
    )
    remove.add_argument("url")
    remove.set_defaults(run=lambda root, args: collection.unsubscribe(root, args.url))
    collect = commands.add_parser(
        "collect",
        help="Scan and collect permitted YouTube subtitles, without model analysis",
    )
    collect.add_argument(
        "url", nargs="?", help="One subscription (default: all enabled subscriptions)"
    )
    collect.add_argument(
        "--allow-collection",
        action="store_true",
        help="Confirm permission to scan and acquire subtitles in the selected scope (ADR 0006)",
    )
    collect.add_argument(
        "--video",
        action="append",
        help="Restrict acquisition to a permitted video URL or ID (repeatable)",
    )
    discovery = collect.add_mutually_exclusive_group()
    discovery.add_argument(
        "--discovery-only",
        action="store_true",
        help="List recent entries without checking or acquiring subtitles",
    )
    discovery.add_argument(
        "--continue-recent",
        dest="mode",
        action="store_const",
        const=collection.Mode.CONTINUE,
        help="Resume the latest saved recent scope without re-listing",
    )
    discovery.add_argument(
        "--verify-more-history",
        dest="mode",
        action="store_const",
        const=collection.Mode.HISTORY,
        help="Check saved historical candidates without re-listing",
    )
    discovery.add_argument(
        "--catch-up",
        dest="mode",
        action="store_const",
        const=collection.Mode.CATCH_UP,
        help="Enumerate more history without checking videos or fetching subtitles",
    )
    collect.add_argument(
        "--limit",
        type=int,
        help="Optional lower cap on full video metadata checks",
    )
    collect.set_defaults(run=scan_collect, mode=collection.Mode.SCAN)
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
        "--provider",
        type=provider,
        choices=["mock", "codex", "claude-plan"],
        default="mock",
        help="codex uses your ChatGPT login, claude-plan your Claude Pro or Max plan"
        + (
            " (not available yet)" if engines.ENGINES["claude-plan"].unavailable else ""
        ),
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
        help=argparse.SUPPRESS,  # Still parsed, so that old commands get an explanation.
    )
    note.set_defaults(run=analyze)
    finder = commands.add_parser(
        "search",
        help="Search learning notes or transcripts on this computer",
        description=(
            "Finds sources containing every word, most relevant first. Put a phrase in "
            "double quotes inside the query. Offline: no model calls and no changes to "
            "the workspace."
        ),
    )
    finder.add_argument("query", nargs="+")
    finder.add_argument(
        "--in",
        dest="scope",
        choices=[scope.value for scope in search.Scope],
        default=search.Scope.NOTES.value,
        help="What to search (default: notes)",
    )
    finder.add_argument("--channel", help="Only this channel name")
    for flag, name, text in (
        ("--from", "since", "Published on or after YYYY-MM-DD"),
        ("--to", "until", "Published on or before YYYY-MM-DD"),
    ):
        finder.add_argument(flag, dest=name, type=date.fromisoformat, help=text)
    finder.add_argument(
        "--limit", type=int, choices=range(1, 101), default=20, metavar="1-100"
    )
    finder.add_argument("--json", action="store_true", help="Print structured results")
    finder.set_defaults(run=find)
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
    if args.run is None and not interactive():
        parser.print_help(sys.stderr)
        return 2
    if args.run in (None, "setup", "auto"):
        return launch(args.run or "auto", args.workspace)
    if args.run is analyze:
        remote = args.provider != "mock" and args.candidate is None
        if not remote and (
            args.allow_remote
            or args.model is not None
            or args.max_budget_usd is not None
            or args.auth is not None
            or args.allow_paid_api
        ):
            parser.error("Remote options require --provider codex or claude-plan")
    os.umask(0o077)
    try:
        if args.workspace is None:
            # Only the workspace comes from configuration. Runtime, model and consent stay explicit flags.
            saved = config.load()
            args.workspace = saved.workspace if saved else config.default_workspace()
        if args.workspace.is_symlink():
            raise Failure("Unsafe workspace path")
        root = args.workspace.resolve()
        if args.run is not find:  # Searching never changes the workspace.
            root.mkdir(parents=True, exist_ok=True)
        result = args.run(root, args)
        print(result if isinstance(result, str) else json.dumps(result))
    except Failure as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except sqlite3.Error:
        print("Weekly database operation failed", file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        print("Invalid data or inaccessible workspace", file=sys.stderr)
        return 2
