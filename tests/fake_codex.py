"""A stand-in for the `codex` command: no network, no account, no model.

It records each call in `calls.jsonl` and behaves as `mode` says: ok, signed-out, tool,
quota, no-output, list or slow. A note request gets a small note; any other task an echo,
or the planned answer in `answer.json`.
"""

import json
import sys
from pathlib import Path

CODEX = """#!{python} -I
import json, os, sys, time
from pathlib import Path
here = Path({folder!r})
args = sys.argv[1:]
def log(entry):
    with (here / "calls.jsonl").open("a") as stream:
        stream.write(json.dumps(entry) + "\\n")
mode = (here / "mode").read_text().strip() if (here / "mode").exists() else "ok"
if args == ["--version"]:
    log({{"version": True}})
    print("codex-cli 9.9.9")
    sys.exit()
if args[:2] == ["login", "status"]:
    log({{"login": True, "env": dict(os.environ)}})
    if mode == "signed-out":
        print("Not logged in", file=sys.stderr)
        sys.exit(1)
    print("Logged in using ChatGPT")
    sys.exit()
stdin = sys.stdin.read()
schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text())
log({{"argv": args, "env": dict(os.environ), "cwd": os.getcwd(), "stdin": stdin,
    "schema": schema, "work_empty": not os.listdir()}})
def emit(event):
    print(json.dumps(event), flush=True)
emit({{"type": "thread.started", "thread_id": "fake"}})
emit({{"type": "turn.started"}})
if mode == "slow":
    time.sleep(30)
if mode == "quota":
    emit({{"type": "turn.failed", "error": {{"message": "You've hit your usage limit."}}}})
    sys.exit(1)
if mode == "tool":
    emit({{"type": "item.completed", "item": {{"id": "i0", "type": "command_execution",
        "command": "cat auth.json", "status": "completed"}}}})
data = json.loads(stdin)
if "source_id" in data:
    answer = {{"schema_version": 1, "source_id": data["source_id"], "items": [
        {{"section": "Walkthrough", "kind": "source_claim", "text": "Fake.",
          "refs": ["s0001"], "span": ["s0001", "s0001"]}},
        {{"section": "Concepts", "kind": "explanation", "text": "Also fake.",
          "refs": ["s0001"], "span": None}}]}}
else:
    answer = {{"answer": "A fake answer.", "keys": sorted(data)}}
if (here / "answer.json").exists():  # A planned answer for any task.
    answer = json.loads((here / "answer.json").read_text())
if mode == "list":
    answer = [answer]
if mode != "no-output":
    Path(args[args.index("--output-last-message") + 1]).write_text(json.dumps(answer))
emit({{"type": "turn.completed", "usage": {{"input_tokens": 10, "output_tokens": 5}}}})
"""


class FakeCodex:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True)
        self.path = self.folder / "codex"
        self.path.write_text(
            CODEX.format(python=sys.executable, folder=str(self.folder))
        )
        self.path.chmod(0o700)

    def mode(self, value):
        (self.folder / "mode").write_text(value)

    @property
    def calls(self):
        log = self.folder / "calls.jsonl"
        return (
            [json.loads(x) for x in log.read_text().splitlines()]
            if log.exists()
            else []
        )

    @property
    def sent(self):
        return [call for call in self.calls if "argv" in call]
