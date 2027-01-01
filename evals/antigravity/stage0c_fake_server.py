"""Loopback stand-in for the Gemini API, used only by Stage 0C Part A (XIA-120).

It records every request `agy` sends and answers with fixed replies. It never contacts
Google. The recorded requests are the evidence for which tools the model is offered,
because `init.tools` in `stream-json` appears to be a fixed catalog (agy #1015, #1614).
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Self
from urllib.parse import urlsplit

MODEL_CALL = re.compile(
    r"^/+(?:v1|v1beta|v1alpha)/models/([^/:]+):"
    r"(generateContent|streamGenerateContent|countTokens)$"
)
MODEL_LIST = re.compile(r"^/+(?:v1|v1beta|v1alpha)/models(?:/[^/:]+)?$")
MAX_BODY = 32 * 1024 * 1024
MAX_CALL_DELIVERIES = 4
CALL_ID = "kq-stage0c-call"
TEXT_PIECES = 3
FINAL_TEXT = "Stage 0C fixed reply."


@dataclass
class Captured:
    """One request, with what the server answered."""

    method: str
    path: str
    body: Any = None
    problem: str | None = None
    replied: str = "none"  # none, final, call, tokens, models, error
    delivered: bool = False


@dataclass
class Script:
    """What the server should do for one `agy` run."""

    prompt_nonce: str
    call_name: str | None = None
    call_args: dict[str, Any] | None = None
    # When set, reuse these exact arguments instead of completing `call_args`.
    exact_args: dict[str, Any] | None = None
    subagent_nonce: str | None = None
    hold_seconds: float = 0.0
    answer: dict[str, Any] | None = None  # Sent as the final text, if set.
    sent_args: dict[str, Any] | None = None
    # Why `sent_args` didn't fit the tool's declaration, if there was one to fit.
    sent_problems: list[str] = field(default_factory=list)
    deliveries: int = 0
    requests: list[Captured] = field(default_factory=list)


def _request_payloads(body: Any) -> list[dict[str, Any]]:
    """The request itself, plus the one that countTokens wraps."""
    if not isinstance(body, dict):
        return []
    found = [body]
    for key in ("generateContentRequest", "generate_content_request"):
        if isinstance(body.get(key), dict):
            found.append(body[key])
    return found


def declarations(body: Any) -> list[tuple[str, dict[str, Any]]]:
    """Every function declaration, from every accepted spelling, repeats included."""
    found: list[tuple[str, dict[str, Any]]] = []
    for payload in _request_payloads(body):
        tools = payload.get("tools")
        for entry in tools if isinstance(tools, list) else []:
            if not isinstance(entry, dict):
                continue
            for key in ("functionDeclarations", "function_declarations"):
                listed = entry.get(key)
                for item in listed if isinstance(listed, list) else []:
                    name = item.get("name") if isinstance(item, dict) else None
                    if isinstance(name, str) and name:
                        found.append((name, item))
    return found


def declared_functions(body: Any) -> dict[str, dict[str, Any]]:
    """One declaration for each name. To validate them, use `declarations`."""
    return dict(declarations(body))


def server_side_tools(body: Any) -> list[str]:
    """Every tool entry that isn't a readable function declaration."""
    found: list[str] = []
    for payload in _request_payloads(body):
        if "tools" not in payload or payload["tools"] is None:
            continue
        tools = payload["tools"]
        if not isinstance(tools, list):
            found.append("[unreadable tools]")
            continue
        for entry in tools:
            if not isinstance(entry, dict):
                found.append("[unreadable tool]")
                continue
            for key, value in entry.items():
                if key not in ("functionDeclarations", "function_declarations"):
                    found.append(key)
                elif not isinstance(value, list) or not all(
                    isinstance(item, dict) and isinstance(item.get("name"), str)
                    for item in value
                ):
                    found.append("[unreadable declaration]")
    return sorted(set(found))


def uses_cached_content(body: Any) -> bool:
    """Cached content can hold tools that this request doesn't show."""
    return any(
        payload.get("cachedContent") or payload.get("cached_content")
        for payload in _request_payloads(body)
    )


SCHEMA_KEYS = ("parameters", "parametersJsonSchema", "parameters_json_schema")


def parameter_names(declaration: dict[str, Any]) -> set[str]:
    """Every parameter a declaration mentions, under any schema key."""
    names: set[str] = set()
    for key in SCHEMA_KEYS:
        schema = declaration.get(key)
        properties = schema.get("properties") if isinstance(schema, dict) else None
        names |= set(properties) if isinstance(properties, dict) else set()
    return names


def parameter_schema(declaration: dict[str, Any]) -> dict[str, Any]:
    for key in SCHEMA_KEYS:
        if isinstance(declaration.get(key), dict):
            return declaration[key]
    return {}


def function_responses(body: Any, name: str | None = None) -> list[Any]:
    """What `agy` told the model about calls to `name`, or about every call."""
    found: list[Any] = []
    if not isinstance(body, dict):
        return found
    contents = body.get("contents")
    for content in contents if isinstance(contents, list) else []:
        parts = content.get("parts") if isinstance(content, dict) else None
        for part in parts if isinstance(parts, list) else []:
            if not isinstance(part, dict):
                continue
            reply = part.get("functionResponse") or part.get("function_response")
            if isinstance(reply, dict) and name in (None, reply.get("name")):
                found.append(reply.get("response"))
    return found


def _has_any_function_response(body: Any) -> bool:
    text = json.dumps(body.get("contents")) if isinstance(body, dict) else ""
    return '"functionResponse"' in text or '"function_response"' in text


def _contents_text(body: Any) -> str:
    if not isinstance(body, dict):
        return ""
    return json.dumps(body.get("contents"), ensure_ascii=False)


def user_text(body: Any) -> str:
    """All text that the model gets as the user's, joined."""
    contents = body.get("contents") if isinstance(body, dict) else None
    return "\n".join(
        part["text"]
        for content in (contents if isinstance(contents, list) else [])
        if isinstance(content, dict) and content.get("role", "user") == "user"
        for part in content.get("parts") or []
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    )


def is_generation(captured: Captured) -> bool:
    """Whether this asks the model for a reply. `countTokens` doesn't."""
    match = MODEL_CALL.match(captured.path)
    return match is not None and match.group(2) != "countTokens"


def is_main_request(captured: Captured, script: Script) -> bool:
    """A request for a model reply to the test prompt."""
    return is_generation(captured) and script.prompt_nonce in _contents_text(
        captured.body
    )


def is_subagent_request(captured: Captured, script: Script) -> bool:
    """A model request that carries the subagent's prompt but not the parent's."""
    if script.subagent_nonce is None:
        return False
    text = json.dumps(captured.body, ensure_ascii=False)
    return script.subagent_nonce in text and script.prompt_nonce not in text


def is_child_turn(captured: Captured, script: Script) -> bool:
    """A request for a reply to the subagent's prompt, sent as user text.

    A summary of the call could look the same, so this alone proves a launch only if the
    request also offers tools.
    """
    if not is_generation(captured) or not is_subagent_request(captured, script):
        return False
    contents = captured.body.get("contents")
    texts = [
        part.get("text")
        for content in (contents if isinstance(contents, list) else [])
        if isinstance(content, dict) and content.get("role", "user") == "user"
        for part in content.get("parts") or []
        if isinstance(part, dict)
    ]
    nonce = script.subagent_nonce or ""
    return any(isinstance(text, str) and nonce in text for text in texts)


def _default_for(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return "Stage 0C probe"
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return schema["enum"][0]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if str(item).lower() != "null"), "string")
    return {
        "integer": 0,
        "number": 0,
        "boolean": False,
        "array": [],
        "object": {},
    }.get(str(kind).lower(), "Stage 0C probe")


def complete_args(
    declaration: dict[str, Any] | None, base: dict[str, Any]
) -> dict[str, Any]:
    """Match the declared spelling of each argument and fill in other required ones."""
    schema = parameter_schema(declaration or {})
    properties = schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    spelling = {str(key).lower(): str(key) for key in properties}
    args = {spelling.get(key.lower(), key): value for key, value in base.items()}
    required = schema.get("required")
    for key in required if isinstance(required, list) else []:
        if isinstance(key, str) and key not in args:
            args[key] = _default_for(properties.get(key))
    return args


JSON_TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
}


def argument_problems(
    declaration: dict[str, Any] | None, args: dict[str, Any]
) -> list[str]:
    """Why these arguments don't fit the declaration. `agy` could reject such a call."""
    if declaration is None:
        return ["the tool was not declared"]
    schema = parameter_schema(declaration)
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return ["the declaration has no readable parameters"]
    required = schema.get("required")
    found = [
        f"{key} is missing"
        for key in (required if isinstance(required, list) else [])
        if key not in args
    ]
    for key, value in args.items():
        if key not in properties:
            found.append(f"{key} is not a parameter")
            continue
        inner = properties[key] if isinstance(properties[key], dict) else {}
        kind = str(inner.get("type", "")).lower()
        fits = kind not in JSON_TYPES or (
            isinstance(value, JSON_TYPES[kind])
            and (kind == "boolean" or not isinstance(value, bool))
        )
        choices = inner.get("enum")
        if not fits or (isinstance(choices, list) and value not in choices):
            found.append(f"{key} has the wrong kind of value")
    return found


def _pieces(text: str) -> list[str]:
    """The text cut into a few parts, as a real model streams it."""
    size = len(text) // TEXT_PIECES + 1
    return [text[start : start + size] for start in range(0, len(text), size)]


def _reply(part: dict[str, Any], model: str, *, last: bool = True) -> dict[str, Any]:
    candidate: dict[str, Any] = {
        "content": {"role": "model", "parts": [part]},
        "index": 0,
    }
    if last:
        candidate["finishReason"] = "STOP"
    return {
        "candidates": [candidate],
        "usageMetadata": {
            "promptTokenCount": 1,
            "candidatesTokenCount": 1,
            "totalTokenCount": 2,
        },
        "modelVersion": model,
        "responseId": "kq-stage0c",
    }


def _call_part(name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {
        "functionCall": {"id": CALL_ID, "name": name, "args": args},
        "thoughtSignature": "a3Etc3RhZ2UwYw==",
    }


class FakeGemini:
    """Serve one `Script` at a time on a random loopback port."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._script = Script(prompt_nonce="unset")
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                outer._handle(self, "GET")

            def do_POST(self) -> None:
                outer._handle(self, "POST")

            do_PUT = do_PATCH = do_DELETE = do_HEAD = do_POST

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        # By default the server looks for a shutdown only every 0.5 seconds.
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def load(self, script: Script) -> None:
        with self._changed:
            self._script = script

    def _send(
        self,
        handler: BaseHTTPRequestHandler,
        status: int,
        payload: Any,
        *,
        stream: bool = False,
    ) -> None:
        """Send one JSON document, or with `stream` a list of them as separate events."""
        if stream:
            text = "".join(f"data: {json.dumps(item)}\r\n\r\n" for item in payload)
        else:
            text = json.dumps(payload)
        data = text.encode()
        handler.send_response(status)
        handler.send_header(
            "Content-Type", "text/event-stream" if stream else "application/json"
        )
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        if handler.command != "HEAD":
            handler.wfile.write(data)
        handler.wfile.flush()

    def _handle(self, handler: BaseHTTPRequestHandler, method: str) -> None:
        # The query string can hold the API key, so it is never recorded.
        parts = urlsplit(handler.path)
        path = parts.path
        captured = Captured(handler.command, path)
        with self._changed:
            script = self._script
            script.requests.append(captured)

        def fail(problem: str, status: int) -> None:
            captured.problem = problem
            captured.replied = "error"
            handler.close_connection = True
            self._send(handler, status, {"error": {"code": status, "message": problem}})

        try:
            if method == "GET" and MODEL_LIST.match(path):
                captured.replied = "models"
                self._send(handler, 200, {"models": []})
                captured.delivered = True
                return
            match = MODEL_CALL.match(path)
            if method != "POST" or handler.command != "POST" or match is None:
                fail("unexpected endpoint", 404)
                return
            try:
                length = int(handler.headers.get("Content-Length") or "")
                if not 0 < length <= MAX_BODY:
                    raise ValueError
                body = json.loads(handler.rfile.read(length))
            except (ValueError, UnicodeError):
                body = None
            if not isinstance(body, dict):
                fail("unreadable request body", 400)
                return
            with self._changed:
                captured.body = body
                self._changed.notify_all()
            model, action = match.groups()
            if action == "countTokens":
                captured.replied = "tokens"
                self._send(handler, 200, {"totalTokens": 1})
                captured.delivered = True
                return
            captured.replied, part = self._choose(captured, script)
            if action == "streamGenerateContent":
                pieces = [part]
                if "text" in part:
                    pieces = [{"text": piece} for piece in _pieces(part["text"])]
                replies = [_reply(piece, model, last=False) for piece in pieces[:-1]]
                replies.append(_reply(pieces[-1], model))
                self._send(handler, 200, replies, stream="alt=sse" in parts.query)
            else:
                self._send(handler, 200, _reply(part, model))
            captured.delivered = True
        except OSError:
            if captured.body is None:
                captured.problem = captured.problem or "connection failed"

    def _choose(self, captured: Captured, script: Script) -> tuple[str, dict[str, Any]]:
        body = captured.body
        functions = declared_functions(body)
        with self._changed:
            if (
                script.call_name is not None
                and script.deliveries < MAX_CALL_DELIVERIES
                and is_main_request(captured, script)
                and not _has_any_function_response(body)
            ):
                if script.sent_args is None:
                    script.sent_args = (
                        script.exact_args
                        if script.exact_args is not None
                        else complete_args(
                            functions.get(script.call_name), script.call_args or {}
                        )
                    )
                    script.sent_problems = argument_problems(
                        functions.get(script.call_name), script.sent_args
                    )
                script.deliveries += 1
                return "call", _call_part(script.call_name, script.sent_args)
        if script.hold_seconds and is_main_request(captured, script):
            # Subagents start in the background, so give one time to appear.
            deadline = time.monotonic() + script.hold_seconds
            with self._changed:
                while not any(is_child_turn(r, script) for r in script.requests):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self._changed.wait(remaining)
        text = json.dumps(script.answer) if script.answer else FINAL_TEXT
        return "final", {"text": text}
