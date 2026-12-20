"""Try the Claude plan flow with a fake `claude`: no account, no network, no model.

    uv run python tests/demo_claude_plan.py

It opens KnowQuarry with temporary settings and two sample transcripts, and opens the
execution gate only inside this process, only after putting the fake first on PATH. Your
settings, workspace and Claude Code are not used. Everything is deleted when you quit.
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

from fake_claude import SIGNED_OUT, FakeClaude, on_path

from knowquarry import claude_plan, config, services
from knowquarry.ui import KnowQuarryApp

LIMIT = {"api_error_status": 429, "result": "You've hit your session limit"}


def main():
    with tempfile.TemporaryDirectory(prefix="knowquarry-demo-") as folder:
        root = Path(folder).resolve()
        fake = FakeClaude(root / "bin")
        # Signed out at first. The second transcript reaches a usage limit once.
        fake.set(auth=SIGNED_OUT, problems=[None, LIMIT], seconds=2)
        os.environ["PATH"] = on_path(fake)
        if shutil.which("claude") != str(fake.path):
            sys.exit("The fake Claude Code is not first on PATH. Nothing was started.")
        claude_plan.UNAVAILABLE = None
        workspace = root / "workspace"
        workspace.mkdir()
        for name in ("First sample", "Second sample"):
            source = root / f"{name}.txt"
            source.write_text(f"{name}: a short made-up transcript.")
            services.import_file(workspace, services.ImportRequest(source, name))
        location = root / "config.toml"
        config.save(config.Config(workspace=workspace), location)
        KnowQuarryApp("setup", config_path=location).run()
        print(f"Demo finished. Fake analyses: {len(fake.sent)}. Nothing was sent.")


if __name__ == "__main__":
    main()
