"""User configuration in ~/.config/knowquarry/config.toml, separate from the workspace.

The schema is closed. Unknown keys are rejected, so credentials cannot be stored here.
Saved preferences are defaults only: they never authorize sending data or paid runs.
"""

import json
import os
import re
import tempfile
import tomllib
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .archive import Failure
from .runtime import EFFORT_LEVELS

VERSION = 1
RUNTIMES = ("codex", "claude-plan", "antigravity", "claude-code")
NOTE_EDITORS = ("system", "cursor", "vscode")
PROFILES = ("general", "ai-engineering")
DEFAULT_TIMEOUT = 600
MAX_TIMEOUT = 1800
LANGUAGE = re.compile(r"source|[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8}){0,3}")
MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}")


class ConfigError(Failure):
    pass


def default_workspace():
    return Path.home() / "KnowledgeBase" / "KnowQuarry"


def path():
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base and Path(base).is_absolute() else Path.home() / ".config"
    return root / "knowquarry" / "config.toml"


@dataclass(frozen=True)
class Config:
    workspace: Path
    runtime: str | None = None  # None: no AI engine is set up.
    model: str | None = None
    profile: str = "general"
    output_language: str = "source"
    timeout_seconds: int = DEFAULT_TIMEOUT
    # A preference only: whether to offer and check YouTube support. Never installs.
    youtube: bool = False
    note_editor: str = "system"
    # None: Medium wherever the model supports it. "default": the provider's own effort.
    reasoning_effort: str | None = None

    def __post_init__(self):
        if not isinstance(self.workspace, Path) or not self.workspace.is_absolute():
            raise ConfigError("Workspace must be an absolute path")
        if self.runtime not in (None, *RUNTIMES):
            raise ConfigError("Unknown runtime in configuration")
        if self.model is not None and not (
            isinstance(self.model, str) and MODEL.fullmatch(self.model)
        ):
            raise ConfigError("Invalid model name in configuration")
        if self.profile not in PROFILES:
            raise ConfigError("Unknown profile in configuration")
        if not (
            isinstance(self.output_language, str)
            and LANGUAGE.fullmatch(self.output_language)
        ):
            raise ConfigError("Invalid output language in configuration")
        if (
            type(self.timeout_seconds) is not int
            or not 0 < self.timeout_seconds <= MAX_TIMEOUT
        ):
            raise ConfigError("Timeout must be 1 to 1800 seconds")
        if self.reasoning_effort not in (None, "default", *EFFORT_LEVELS):
            raise ConfigError("Unknown reasoning effort in configuration")
        if type(self.youtube) is not bool:
            raise ConfigError("YouTube setting must be true or false")
        if self.note_editor not in NOTE_EDITORS:
            raise ConfigError("Unknown note editor in configuration")

    def with_(self, **changes):
        return replace(self, **changes)


def _string(value):
    # JSON string escapes are valid TOML basic-string escapes.
    return json.dumps(value, ensure_ascii=False)


def dumps(config):
    data = asdict(config)
    lines = [
        "# KnowQuarry configuration. Managed by `knowquarry setup`.",
        "# Preferences only: they never authorize sending transcripts or paid runs.",
        f"version = {VERSION}",
        f"workspace = {_string(str(data['workspace']))}",
        "",
        "[analysis]",
    ]
    if data["runtime"] is not None:
        lines.append(f"runtime = {_string(data['runtime'])}")
    if data["model"] is not None:
        lines.append(f"model = {_string(data['model'])}")
    if data["reasoning_effort"] is not None:
        # Version 0.3.0 and older reject this key, so it is written only when used.
        lines.append(f"reasoning_effort = {_string(data['reasoning_effort'])}")
    lines += [
        f"profile = {_string(data['profile'])}",
        f"output_language = {_string(data['output_language'])}",
        f"timeout_seconds = {data['timeout_seconds']}",
        "",
        "[youtube]",
        f"enabled = {'true' if data['youtube'] else 'false'}",
        "",
        "[notes]",
        f"editor = {_string(data['note_editor'])}",
    ]
    return "\n".join(lines) + "\n"


def parse(text):
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise ConfigError("Configuration is not valid TOML") from None
    analysis = data.get("analysis", {})
    youtube = data.get("youtube", {})  # Absent in configurations saved before M3.1.
    notes = data.get("notes", {})
    if (
        data.get("version") != VERSION
        or data.keys() - {"version", "workspace", "analysis", "youtube", "notes"}
        or not isinstance(analysis, dict)
        or not isinstance(youtube, dict)
        or youtube.keys() - {"enabled"}
        or not isinstance(notes, dict)
        or notes.keys() - {"editor"}
        or analysis.keys()
        - {
            "runtime",
            "model",
            "reasoning_effort",
            "profile",
            "output_language",
            "timeout_seconds",
        }
        or not isinstance(data.get("workspace"), str)
    ):
        raise ConfigError("Unsupported or unknown configuration fields")
    if analysis.get("runtime") == "mock":
        # The removed offline preview. It never sent anything, and neither does None.
        analysis = {key: analysis[key] for key in analysis if key != "runtime"}
    try:
        return Config(
            workspace=Path(data["workspace"]).expanduser(),
            youtube=youtube.get("enabled", False),
            note_editor=notes.get("editor", "system"),
            **analysis,
        )
    except TypeError:
        raise ConfigError("Invalid configuration values") from None


def load(location=None):
    """The saved configuration, or None when there is none yet."""
    location = location or path()
    if location.is_symlink():
        raise ConfigError("Configuration path must not be a symlink")
    try:
        text = location.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        raise ConfigError("Configuration file is unreadable") from None
    return parse(text)


def save(config, location=None, replace_existing=False):
    """Atomically write the configuration. Refuses to replace one unless asked."""
    location = location or path()
    if location.is_symlink() or location.parent.is_symlink():
        raise ConfigError("Configuration path must not be a symlink")
    location.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    body = dumps(config)
    with tempfile.NamedTemporaryFile(
        "w", dir=location.parent, prefix=".config-", delete=False, encoding="utf-8"
    ) as pending:
        pending.write(body)
    staged = Path(pending.name)
    try:
        staged.chmod(0o600)
        if replace_existing:
            os.replace(staged, location)
        else:
            # A hard link fails if the target exists, so a concurrent writer can't be clobbered.
            try:
                os.link(staged, location)
            except FileExistsError:
                raise ConfigError(
                    "Configuration already exists. Confirm before replacing it."
                ) from None
    finally:
        staged.unlink(missing_ok=True)
    return location
