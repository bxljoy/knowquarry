"""A stand-in for the `claude` command: no network, no account, no model.

`install` writes it to a folder for PATH. It records how it was called, reports the sign-in
in `state.json`, and answers with a small valid note or the next planned problem.
"""

import json
import os
import sys
from pathlib import Path

SCRIPT = """#!{python} -I
import json, os, sys, time
from pathlib import Path
here = Path({folder!r})
state = json.loads((here / "state.json").read_text())
args = sys.argv[1:]
with (here / "calls.jsonl").open("a") as log:
    log.write(json.dumps({{"args": args, "env": dict(os.environ), "cwd": os.getcwd(),
        "files": os.listdir()}}) + "\\n")
if args == ["--version"]:
    print(state["version"])
elif args[:2] == ["auth", "login"]:
    state["auth"] = state["after_login"]
    (here / "state.json").write_text(json.dumps(state))
    print("Demo sign-in. No real account is used.")
elif args[:2] == ["auth", "status"]:
    auth = dict(state["auth"])
    if "ANTHROPIC_API_KEY" in os.environ:  # As the real CLI does.
        auth["authMethod"] = "api_key"
    print(state["raw_status"] or json.dumps(auth))
    sys.exit(0 if auth.get("loggedIn") else 1)
elif "--print" in args:
    received = sys.stdin.read()
    (here / "stdin.txt").write_text(received)  # The last request, as sent.
    context = json.loads(received)
    problem = state["problems"].pop(0) if state["problems"] else None
    (here / "state.json").write_text(json.dumps(state))
    time.sleep(state["seconds"])
    model = args[args.index("--model") + 1]
    result = {{"type": "result", "subtype": "success", "is_error": False,
        "total_cost_usd": 0.5, "duration_ms": 1000,
        "usage": {{"input_tokens": 100, "output_tokens": 20}},
        "modelUsage": {{model: {{"inputTokens": 100, "outputTokens": 20, "costUSD": 0.5}}}}}}
    if problem:
        print(json.dumps(result | {{"is_error": True}} | problem))
        sys.stderr.write("failed for person@example.com\\n")
        sys.exit(1)
    if state["answer"] is not None:  # Planned output for any task.
        print(json.dumps(result | {{"structured_output": state["answer"]}}))
        sys.exit()
    if "segments" not in context:  # Another task than a note.
        print(json.dumps(result | {{"structured_output": {{"answer": "A fake answer.",
            "keys": sorted(context)}}}}))
        sys.exit()
    rows = [row["id"] for row in context["segments"]]
    item = {{"section": "Walkthrough", "kind": "source_claim", "refs": rows[:1],
        "text": "A demo note made by the fake Claude Code.", "span": [rows[0], rows[-1]]}}
    print(json.dumps(result | {{"structured_output": {{"schema_version": 1,
        "source_id": context["source_id"], "items": [item]}}}}))
else:
    sys.exit(9)
"""
SIGNED_OUT = {"loggedIn": False, "authMethod": "none", "apiProvider": "firstParty"}


def signed_in(plan="pro", **changes):
    return {
        "loggedIn": True,
        "authMethod": "claude.ai",
        "apiProvider": "firstParty",
        "subscriptionType": plan,
        "email": "person@example.com",
        "orgName": "Private Organization",
    } | changes


class FakeClaude:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True)
        self.path = self.folder / "claude"
        self.path.write_text(
            SCRIPT.format(python=sys.executable, folder=str(self.folder))
        )
        self.path.chmod(0o700)
        self.state = {
            "version": "2.1.353 (Claude Code)",
            "auth": signed_in(),
            "after_login": signed_in(),
            "raw_status": "",
            "problems": [],
            "seconds": 0,
            "answer": None,
        }
        self.set()

    def set(self, **changes):
        self.state |= changes
        (self.folder / "state.json").write_text(json.dumps(self.state))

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
        """Only the calls that would have used a model."""
        return [call for call in self.calls if "--print" in call["args"]]


def on_path(fake):
    return os.pathsep.join([str(fake.folder), "/usr/bin", "/bin"])
