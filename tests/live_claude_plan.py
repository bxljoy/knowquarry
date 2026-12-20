"""One real analysis of a made-up transcript with your own Claude plan.

    uv run python tests/live_claude_plan.py

It shows what will be used and sends nothing until you type `send`. It makes one request
through your own Claude Code, with no retry. It uses a new temporary workspace, so your
settings and notes are not touched. Only a person in a terminal can run it.
"""

import json
import sys
import tempfile
from pathlib import Path

from knowquarry import batch, claude_plan, config, engines, services
from knowquarry.archive import Failure

TRANSCRIPT = """Today I want to explain why we water tomato plants in the morning.
Wet leaves dry slowly at night, and damp leaves help mold to grow.
In the morning the sun dries them within an hour or two.
Water the soil, not the leaves, and water deeply twice a week instead of a little every day.
Deep watering makes the roots grow down, so the plant copes better with a hot day.
This depends on your soil. Sandy soil dries faster, so check it with a finger first.
"""


def main():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("Run this yourself in a terminal. Nothing was sent.")
    engine = engines.ENGINES["claude-plan"]
    facts = claude_plan.detect()
    state = engines.readiness("claude-plan", facts)
    print(f"{state}\nVersion: {facts['version']}\n")
    if not state.ready:
        sys.exit("Nothing was sent.")
    root = Path(tempfile.mkdtemp(prefix="knowquarry-live-")).resolve()
    source = root / "tomatoes.txt"
    source.write_text(TRANSCRIPT)
    workspace = root / "workspace"
    workspace.mkdir()
    source_id = services.import_file(
        workspace, services.ImportRequest(source, "Watering tomatoes (made up)")
    )
    cfg = config.Config(
        workspace=workspace, runtime="claude-plan", model=engine.default_model
    )
    settings = services.analysis_settings(cfg, "medium")
    print(f"This made-up transcript will be sent once:\n\n{TRANSCRIPT}")
    print(f"{engines.requested(settings)}\nTime limit: {cfg.timeout_seconds} s\n")
    print(f"{engine.terms}\n")
    if input("Type send to continue, or anything else to stop: ").strip() != "send":
        sys.exit("Stopped. Nothing was sent.")
    print("\nWaiting for Claude Code. Ctrl+C stops it.")
    note = None
    try:
        note = services.analyze_source(workspace, settings.request(source_id))
    except Failure as exc:
        print(f"\nFailed, and not retried: {exc}")
    except KeyboardInterrupt:
        print("\nStopped. Usage may have been counted.")
    for path in workspace.glob(".knowquarry/claude-plan/run-*/run.json"):
        run = json.loads(path.read_text())
        told = run.get("telemetry") or {}
        print(f"\nResult: {run['state']}")
        print(f"Seconds: {run.get('local_wall_ms', 0) / 1000:.0f}")
        print(f"Models reported: {', '.join(told.get('model_usage') or {}) or 'none'}")
        print(f"Usage reported: {told.get('usage')}")
    if note is not None:
        (item,) = batch.review(workspace, [source_id], settings).items
        print(f"Coverage: {note.coverage}")
        print(
            f"Found again without sending: {'yes' if item.outcome == 'cached' else 'NO'}"
        )
        print(f"Note: {note.path}")
    print(f"Everything from this check is in {root}")
    return 0 if note is not None else 1


if __name__ == "__main__":
    sys.exit(main())
