#!/usr/bin/env python3
"""Standalone Antigravity Stage 0A non-inference diagnostic tool (XIA-118).

Lives intentionally OUTSIDE the installed KnowQuarry package (`src/knowquarry/`,
excluded from wheel and sdist by `pyproject.toml`), NEVER alters `antigravity.UNAVAILABLE`,
and contains ZERO code paths that can submit a prompt or start a model turn.

Allowed CLI commands (fixed allowlist; at most 5 process starts, 30 s each, 0 retries,
`stdin=subprocess.DEVNULL` hardcoded):
1. `agy --version` (first)
2. `agy --no-server login --status`
3. `agy --no-server --settings <tmp> usage --json`
4. `agy --no-server --settings <tmp> models`
5. `agy --version` (last)

Outcomes: strictly `COLLECTED` or `INCOMPLETE` — never `PASS`.
`COLLECTED` proves nothing about tool isolation and does not authorize Stage 0B.
Zero real diagnostics or inference are authorized by committing this file.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import re
import secrets
import selectors
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from time import monotonic
from typing import Any

# Ensure repo `src/` is importable when invoked as a standalone script.
REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
if SRC_ROOT.is_dir() and str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from knowquarry import antigravity, runtime
from knowquarry.archive import encode

MAX_PROCESS_STARTS = 5
COMMAND_TIMEOUT_SECONDS = 30.0
OUTPUT_BYTE_LIMIT = 65_536

# Strict fixed public allowlists per Stage 0A Section 6.
PUBLIC_PLAN_NAMES: tuple[str, ...] = (
    "Free",
    "Google AI Plus",
    "Google AI Pro",
    "Google AI Ultra",
    "Team Standard",
    "Team Premium",
    "Gemini Enterprise",
)
_PUBLIC_PLAN_LOOKUP = {name.lower(): name for name in PUBLIC_PLAN_NAMES}

KNOWN_QUOTA_GROUPS = frozenset({"Gemini Models", "Claude and GPT models"})
_KNOWN_GROUP_LOOKUP = {name.lower(): name for name in KNOWN_QUOTA_GROUPS}

KNOWN_QUOTA_BUCKETS = frozenset({"gemini-5h", "gemini-weekly", "3p-5h", "3p-weekly"})

SAFE_USAGE_FIELD_NAMES = frozenset(
    {
        "status",
        "num_turns",
        "numTurns",
        "usage",
        "input_tokens",
        "inputTokens",
        "output_tokens",
        "outputTokens",
        "thinking_tokens",
        "thinkingTokens",
        "cache_read_tokens",
        "cacheReadTokens",
        "total_tokens",
        "totalTokens",
        "command",
        "name",
        "data",
        "groups",
        "buckets",
        "quotas",
        "quota",
        "windows",
        "window",
        "limits",
        "limit",
        "items",
        "id",
        "key",
        "pool",
        "label",
        "title",
        "display_name",
        "displayName",
        "description",
        "remaining",
        "remaining_fraction",
        "remainingFraction",
        "used",
        "used_fraction",
        "usedFraction",
        "percentage",
        "percent_used",
        "percentUsed",
        "total",
        "balance",
        "currency",
        "unit",
        "units",
        "period",
        "interval",
        "reset_time",
        "resetTime",
        "resets_at",
        "resetsAt",
        "next_reset",
        "nextReset",
        "updated_at",
        "updatedAt",
        "expires_at",
        "expiresAt",
        "timestamp",
        "account",
        "account_info",
        "accountInfo",
        "account_type",
        "accountType",
        "user",
        "profile",
        "plan",
        "plan_id",
        "planId",
        "plan_name",
        "planName",
        "plan_tier",
        "planTier",
        "plan_type",
        "planType",
        "plan_info",
        "planInfo",
        "plan_details",
        "planDetails",
        "active_plan",
        "activePlan",
        "current_plan",
        "currentPlan",
        "tier",
        "tier_name",
        "tierName",
        "subscription",
        "subscriptions",
        "subscription_type",
        "subscriptionType",
        "subscription_tier",
        "subscriptionTier",
        "billing",
        "billing_type",
        "billingType",
        "billing_tier",
        "billingTier",
        "billing_plan",
        "billingPlan",
        "entitlement",
        "entitlements",
        "product",
        "sku",
        "sku_name",
        "skuName",
        "benefits",
        "features",
        "upgrade",
        "upgrade_plan",
        "upgradePlan",
        "upgrade_offer",
        "upgradeOffer",
        "upgrade_url",
        "upgradeUrl",
        "next_tier",
        "nextTier",
        "recommended_plan",
        "recommendedPlan",
        "offer",
        "offers",
        "promo",
        "banner",
        "upsell",
        "credits",
        "ai_credits",
        "aiCredits",
        "g1_credits",
        "g1Credits",
        "use_g1_credits",
        "useG1Credits",
        "overage",
        "overages",
        "overage_enabled",
        "overageEnabled",
        "auto_overage",
        "autoOverage",
        "model",
        "models",
        "family",
        "category",
        "slug",
        "enabled",
        "active",
        "is_active",
        "isActive",
        "expired",
        "is_expired",
        "isExpired",
        "canceled",
        "cancelled",
        "state",
        "subscription_state",
        "subscriptionState",
        "subscription_status",
        "subscriptionStatus",
        "valid_until",
        "validUntil",
        "end_time",
        "endTime",
        "start_time",
        "startTime",
        "role",
        "scope",
        "source",
        "version",
        "type",
        "code",
        "reason",
        "details",
        "metadata",
        "info",
        "summary",
        "error",
        "message",
    }
)

PLAN_KEY_FRAGMENTS = (
    "plan",
    "tier",
    "subscription",
    "entitlement",
    "product",
    "account_type",
    "accounttype",
    "billing",
    "offer",
    "upgrade",
)
OFFER_RAW_SEGMENTS = (
    "upgrade",
    "offer",
    "promo",
    "marketing",
    "banner",
    "upsell",
    "cta",
    "next_tier",
    "nexttier",
    "recommended",
    "available",
    "catalog",
    "pricing",
    "compare",
    "eligible",
    "advert",
    "campaign",
    "plan_options",
    "planoptions",
    "options",
    "tiers",
    "plans",
)
QUOTA_GROUP_RAW_SEGMENTS = (
    "group",
    "bucket",
    "quota",
    "window",
    "limit",
    "pool",
)
STATUS_INDICATOR_FRAGMENTS = (
    "active",
    "enabled",
    "state",
    "status",
    "expire",
    "cancel",
    "valid",
    "end_time",
    "endtime",
    "start_time",
    "starttime",
    "trial",
    "pause",
    "suspend",
    "revok",
)
SHELL_INTERPRETERS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
STRICT_VERSION_RE = re.compile(
    r"^v?\d+\.\d+\.\d+(?:[-.](?:rc|beta|alpha|dev|pre)\d*)?$",
    re.IGNORECASE,
)
CREDENTIAL_LIKE_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-+/=]{8,}|AIza[0-9A-Za-z_\-]{16,}|"
    r"sk-[A-Za-z0-9_\-]{16,}|ya29\.[0-9A-Za-z_\-]{16,}|"
    r"(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
TURN_OR_TOKEN_COUNT_KEYS = frozenset(
    {
        "num_turns",
        "numturns",
        "input_tokens",
        "inputtokens",
        "output_tokens",
        "outputtokens",
        "thinking_tokens",
        "thinkingtokens",
        "cache_read_tokens",
        "cachereadtokens",
        "total_tokens",
        "totaltokens",
    }
)
SYSTEM_DAEMON_PREFIXES = ("/System/Library/", "/usr/libexec/")

# Disposable VM HOME markers forbidden for Stage 0A (no personal files, no canaries/hooks/MCP).
FORBIDDEN_VM_HOME_MARKERS = (
    Path("KnowledgeBase") / "KnowQuarry",
    Path(".config") / "knowquarry",
    Path(".ssh"),
    Path(".codex"),
    Path(".gemini") / "GEMINI.md",
    Path(".gemini") / "AGENTS.md",
    Path(".gemini") / "config" / "AGENTS.md",
    Path(".gemini") / "config" / "hooks.json",
    Path(".gemini") / "config" / "mcp_config.json",
    Path(".gemini") / "config" / "plugins",
    Path(".gemini") / "config" / "skills",
)

PENDING_SENTINEL = "PENDING"
APPROVED_MANIFEST_STATUS = "APPROVED"
APPROVAL_LEDGER_DIRNAME = ".knowquarry-stage0a-approvals"
PROCESS_INSPECTION_BOUNDARY = (
    "Detects surviving process-group members (checked before reaping and terminated conservatively "
    "within the command's own process group), direct descendants (excluding self and ancestors), "
    "detached processes retaining the per-run TMPDIR marker, and newly-spawned detached UID "
    "processes (ppid=1, excluding /System/Library/ and /usr/libexec/) via before/after snapshots "
    "(flagged without signaling unrelated PIDs). Short-lived background processes that exit before "
    "the check or run under system launchd paths cannot be observed."
)
ATTESTATIONS_AND_LIMITS = (
    (
        "Disposable VM confirmation (--i-confirm-disposable-vm) is an operator attestation, not "
        "automatic proof of VM or shared-folder isolation."
    ),
    (
        "Single-use approval enforcement is scoped per HOME directory; a different HOME or second VM "
        "can reuse an approval ID unless tracked by the operator."
    ),
    (
        "Stage 0A makes 0 model calls and collects redacted diagnostic structure only; it never "
        "proves tool isolation, verified subscription eligibility, or Stage 0B readiness."
    ),
)


class Stage0AOutcome(str, Enum):
    """Stage 0A has strictly two outcomes — never PASS (Section 7)."""

    COLLECTED = "COLLECTED"
    INCOMPLETE = "INCOMPLETE"


class ForbiddenCommandError(RuntimeError):
    """Raised if code attempts to invoke any command outside the fixed 4-command allowlist."""


class Stage0AInterlockError(RuntimeError):
    """Raised when manifest, single-use approval, VM, or safety preconditions fail."""


@dataclass(frozen=True)
class Stage0AManifest:
    """Exact Stage 0A disclosure manifest (Section 3). All fields required; status must be APPROVED."""

    approval_id: str
    approver: str
    approved_date: str
    expected_git_sha: str
    expected_tool_sha256: str
    expected_adapter_sha256: str
    expected_agy_version: str
    expected_agy_path: str
    expected_agy_sha256: str
    expected_settings_bytes: int
    expected_settings_sha256: str
    status: str = APPROVED_MANIFEST_STATUS
    expected_agy_target_sha256: str | None = None
    model_calls_allowed: int = 0
    process_starts_allowed: int = MAX_PROCESS_STARTS

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Stage0AManifest:
        if not isinstance(data, dict):
            raise Stage0AInterlockError("Stage 0A manifest must be a JSON object.")
        status = data.get("status")
        if status != APPROVED_MANIFEST_STATUS:
            raise Stage0AInterlockError(
                f"Stage 0A manifest status must be {APPROVED_MANIFEST_STATUS!r}, "
                f"got {status!r}; refusing unapproved/draft manifest."
            )

        def _req_str(key: str) -> str:
            val = data.get(key)
            if not isinstance(val, str) or not val.strip():
                raise Stage0AInterlockError(
                    f"Stage 0A manifest field {key!r} must be a non-empty string."
                )
            if PENDING_SENTINEL in val.upper():
                raise Stage0AInterlockError(
                    f"Stage 0A manifest field {key!r} still contains PENDING."
                )
            return val.strip()

        def _req_int(key: str, default: int | None = None) -> int:
            raw = data.get(key, default)
            if isinstance(raw, bool) or not isinstance(raw, int):
                raise Stage0AInterlockError(
                    f"Stage 0A manifest field {key!r} must be an integer."
                )
            return raw

        target_sha = data.get("expected_agy_target_sha256")
        if target_sha is not None:
            if not isinstance(target_sha, str) or not target_sha.strip():
                raise Stage0AInterlockError(
                    "Stage 0A manifest field 'expected_agy_target_sha256' must be a string or null."
                )
            if PENDING_SENTINEL in target_sha.upper():
                raise Stage0AInterlockError(
                    "Stage 0A manifest field 'expected_agy_target_sha256' still contains PENDING."
                )
            target_sha = target_sha.strip()

        return cls(
            approval_id=_req_str("approval_id"),
            approver=_req_str("approver"),
            approved_date=_req_str("approved_date"),
            expected_git_sha=_req_str("expected_git_sha"),
            expected_tool_sha256=_req_str("expected_tool_sha256"),
            expected_adapter_sha256=_req_str("expected_adapter_sha256"),
            expected_agy_version=_req_str("expected_agy_version"),
            expected_agy_path=_req_str("expected_agy_path"),
            expected_agy_sha256=_req_str("expected_agy_sha256"),
            expected_settings_bytes=_req_int("expected_settings_bytes"),
            expected_settings_sha256=_req_str("expected_settings_sha256"),
            status=APPROVED_MANIFEST_STATUS,
            expected_agy_target_sha256=target_sha,
            model_calls_allowed=_req_int("model_calls_allowed", 0),
            process_starts_allowed=_req_int(
                "process_starts_allowed", MAX_PROCESS_STARTS
            ),
        )


@dataclass(frozen=True)
class BinarySnapshot:
    path: str
    resolved_path: str
    sha256: str
    is_script_launcher: bool
    script_target_path: str | None = None
    script_target_sha256: str | None = None
    script_target_unresolved: bool = False
    script_target_reason: str | None = None


@dataclass
class CommandRecord:
    step: str
    command_kind: str
    exit_code: int | None
    duration_ms: int
    ok: bool
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65_536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def current_git_sha() -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except OSError:
        pass
    return "unknown"


def git_worktree_dirty() -> tuple[bool, int]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "status", "--porcelain"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return True, -1
        dirty_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        return bool(dirty_lines), len(dirty_lines)
    except OSError:
        return True, -1


def _write_private_file(path: Path, data: bytes, mode: int = 0o600) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        stream = os.fdopen(fd, "wb")
    except BaseException:
        os.close(fd)
        raise
    with stream:
        stream.write(data)
    os.chmod(path, mode)
    return path


def settings_payload_bytes() -> tuple[bytes, int, str]:
    raw = encode(antigravity.transient_settings(None))
    return raw, len(raw), hashlib.sha256(raw).hexdigest()


def redact_home_path(
    value: str | Path | None, home_dir: Path | None = None
) -> str | None:
    """Replace HOME directory and VM account path prefixes with `~` (E4)."""
    if value is None:
        return None
    text = str(value)
    home = home_dir if home_dir is not None else Path.home()
    candidates: list[str] = []
    for raw in (str(home.resolve()), str(home)):
        cleaned = raw.rstrip("/")
        if cleaned and cleaned not in candidates:
            candidates.append(cleaned)
    # Longest first so `/private/Users/name` replaces before `/Users/name`.
    candidates.sort(key=len, reverse=True)
    for prefix in candidates:
        text = text.replace(prefix + "/", "~/")
        if text == prefix:
            text = "~"
        else:
            text = text.replace(prefix, "~")
    # Also scrub `/Users/<acct>` or `/home/<acct>` if matching the active HOME leaf name.
    acct = home.resolve().name
    if acct and acct not in {"tmp", "var", "root"}:
        for base in ("/private/Users/", "/Users/", "/home/"):
            text = text.replace(f"{base}{acct}/", "~/")
            text = text.replace(f"{base}{acct}", "~")
    return text


def sanitize_report_text(text: str, home_dir: Path | None = None) -> str:
    """Scrub emails, credential tokens, and HOME/account paths from report text (M2, E4)."""
    cleaned = redact_home_path(text, home_dir) or ""
    cleaned = runtime.EMAIL.sub("[EMAIL]", cleaned)
    cleaned = CREDENTIAL_LIKE_RE.sub("[REDACTED]", cleaned)
    return cleaned


def _parse_version_line(stdout: bytes) -> str:
    """Keep version output ONLY if it matches a strict version string, else `unrecognised` (M2)."""
    if not stdout or not stdout.strip():
        return "unrecognised"
    first_line = stdout.decode(errors="replace").splitlines()[0].strip()
    if STRICT_VERSION_RE.fullmatch(first_line):
        return first_line
    return "unrecognised"


def _resolve_shell_launcher_target(
    text: str, script_path: Path
) -> tuple[str | None, str | None, bool, str | None]:
    """Unambiguously resolve a single `exec` target in a shell launcher without executing it (E2)."""
    body_lines = [
        ln.strip()
        for ln in text.splitlines()[1:]
        if ln.strip() and not ln.strip().startswith("#")
    ]
    # Reject branching, loops, eval, command-substitution backticks, or multi-statement ambiguity.
    forbidden_control = re.compile(
        r"^(?:if|elif|else|fi|case|esac|for|while|until|eval)\b|[`;&|]"
    )
    dir_assign_re = re.compile(
        r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)="
        r'(?:"?\$\(\s*cd\s+"?\$\(\s*dirname\s+"?\$0"?\s*\)"?\s*&&\s*pwd\s*\)"?|'
        r'"?\$\(\s*dirname\s+"?\$0"?\s*\)"?|'
        r'"?\$\{0%/\*\}"?)$'
    )
    lit_assign_re = re.compile(
        r'^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)="?(/(?:[^"\s$;`|&<>]+))"?$'
    )
    exec_re = re.compile(r'^exec\s+(?:"([^"]+)"|\'([^\']+)\'|([^\s]+))(?:\s+.*)?$')

    known_vars: dict[str, str] = {}
    exec_targets: list[str] = []
    for line in body_lines:
        m_dir = dir_assign_re.fullmatch(line)
        if m_dir:
            known_vars[m_dir.group(1)] = str(script_path.parent)
            continue
        m_lit = lit_assign_re.fullmatch(line)
        if m_lit:
            known_vars[m_lit.group(1)] = m_lit.group(2)
            continue
        if forbidden_control.search(line):
            return (
                None,
                None,
                True,
                "Unsupported shell control flow or chaining in launcher script.",
            )
        m_exec = exec_re.fullmatch(line)
        if m_exec:
            raw_target = m_exec.group(1) or m_exec.group(2) or m_exec.group(3)
            exec_targets.append(raw_target)
            continue
        if line.startswith("set "):
            continue
        return (
            None,
            None,
            True,
            "Unsupported statement in shell launcher script; target cannot be verified statically.",
        )

    if len(exec_targets) != 1:
        return (
            None,
            None,
            True,
            "Shell launcher script must contain exactly one unambiguous exec target.",
        )

    expanded = exec_targets[0]
    for pattern in (
        '$(dirname "$0")',
        "$(dirname $0)",
        "${0%/*}",
    ):
        expanded = expanded.replace(pattern, str(script_path.parent))
    for var_name, var_val in known_vars.items():
        expanded = expanded.replace(f"${{{var_name}}}", var_val)
        expanded = re.sub(
            rf"\${re.escape(var_name)}(?![A-Za-z0-9_])",
            lambda _m, v=var_val: v,
            expanded,
        )
    if any(ch in expanded for ch in ("$", "`", "*", "?", "[", "]")):
        return (
            None,
            None,
            True,
            "Unresolved variable or glob in shell launcher exec target.",
        )
    if not expanded.startswith("/"):
        return (
            None,
            None,
            True,
            "PATH-dependent or relative exec target in shell launcher cannot be statically verified.",
        )
    candidate_path = Path(expanded)
    resolved_target = Path(os.path.realpath(candidate_path))
    if not resolved_target.is_file() or resolved_target == script_path:
        return (
            None,
            None,
            True,
            "Resolved shell launcher target does not exist or points to itself.",
        )
    # Target of a shell launcher MUST be a native binary (reject chained scripts of any kind).
    with resolved_target.open("rb") as target_stream:
        target_head = target_stream.read(256)
    if target_head.startswith(b"#!"):
        return (
            None,
            None,
            True,
            "Chained or nested script launcher targets are not supported; target must be a native binary.",
        )
    return str(resolved_target), sha256_file(resolved_target), False, None


def inspect_binary(executable: str) -> BinarySnapshot:
    resolved = os.path.realpath(executable)
    resolved_path = Path(resolved)
    if not resolved_path.is_file():
        raise FileNotFoundError(f"agy executable not found at {resolved}")
    digest = sha256_file(resolved_path)
    with resolved_path.open("rb") as stream:
        head = stream.read(8192)
    is_script = head.startswith(b"#!")
    target_path: str | None = None
    target_sha: str | None = None
    unresolved = False
    reason: str | None = None
    if is_script:
        text = head.decode("utf-8", errors="replace")
        shebang = text.splitlines()[0][2:].strip()
        tokens = shebang.split()
        if not tokens:
            unresolved = True
            reason = "Empty shebang in launcher script."
        else:
            interp_name = (
                Path(tokens[1]).name
                if tokens[0].endswith("/env") and len(tokens) >= 2
                else Path(tokens[0]).name
            )
            if interp_name in SHELL_INTERPRETERS:
                target_path, target_sha, unresolved, reason = (
                    _resolve_shell_launcher_target(text, resolved_path)
                )
            else:
                # E2 fail-closed: non-shell script launchers (e.g. python/node) cannot be
                # statically verified because pinning the interpreter does not pin delegated binaries.
                unresolved = True
                reason = (
                    "Unsupported non-shell script launcher; only a native binary or a simple "
                    "shell wrapper targeting a native binary is accepted."
                )
    return BinarySnapshot(
        path=executable,
        resolved_path=resolved,
        sha256=digest,
        is_script_launcher=is_script,
        script_target_path=target_path,
        script_target_sha256=target_sha,
        script_target_unresolved=unresolved,
        script_target_reason=reason,
    )


def validate_allowed_command(
    argv: Sequence[str], executable: str, settings_path: Path
) -> str:
    """Strictly enforce the 4-command allowlist (Section 2). Rejects any other argv."""
    cmd = list(argv)
    if cmd == [executable, "--version"]:
        return "version"
    if cmd == [executable, "--no-server", "login", "--status"]:
        return "login_status"
    if cmd == [
        executable,
        "--no-server",
        "--settings",
        str(settings_path),
        "usage",
        "--json",
    ]:
        return "usage"
    if cmd == [
        executable,
        "--no-server",
        "--settings",
        str(settings_path),
        "models",
    ]:
        return "models"
    raise ForbiddenCommandError(
        "Refused disallowed Stage 0A command; only version, login --status, "
        "usage --json, and models are permitted."
    )


def approval_ledger_path_for(approval_id: str, home_dir: Path | None = None) -> Path:
    """Derive the fixed single-use ledger path deterministically from `approval_id`."""
    base = (home_dir if home_dir is not None else Path.home()).resolve()
    digest = hashlib.sha256(approval_id.encode("utf-8")).hexdigest()
    return base / APPROVAL_LEDGER_DIRNAME / f"{digest}.json"


def consume_single_use_approval(ledger_path: Path, approval_id: str) -> None:
    """Atomically claim `approval_id` with O_EXCL BEFORE running any command (Section 4)."""
    ledger_path = ledger_path.resolve()
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    payload = (
        json.dumps(
            {
                "schema_version": 1,
                "approval_id": approval_id,
                "consumed_at_utc": datetime.now(UTC).isoformat(),
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")
    try:
        fd = os.open(ledger_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise Stage0AInterlockError(
            f"Approval ID {approval_id!r} was already used; Stage 0A approvals are single-use."
        ) from exc
    except OSError as exc:
        raise Stage0AInterlockError(
            "Unable to record single-use approval ledger; refusing to start."
        ) from exc
    try:
        stream = os.fdopen(fd, "wb")
    except BaseException:
        os.close(fd)
        raise
    with stream:
        stream.write(payload)
    os.chmod(ledger_path, 0o600)


def assert_disposable_vm_home(home_dir: Path, *, allow_test_home: bool = False) -> None:
    resolved = home_dir.resolve()
    if not resolved.is_dir():
        raise Stage0AInterlockError("HOME directory does not exist.")
    if allow_test_home:
        return
    for marker in FORBIDDEN_VM_HOME_MARKERS:
        if (resolved / marker).exists():
            raise Stage0AInterlockError(
                f"Refusing to run Stage 0A: HOME contains forbidden marker {marker.as_posix()!r}. "
                "Use a clean disposable VM with no shared folders, canaries, hooks, MCP, or personal files."
            )


def brain_entry_count(home_dir: Path) -> int:
    """Read ONLY the number of entries in `~/.gemini/antigravity-cli/brain/` (Section 5)."""
    brain_dir = home_dir / ".gemini" / "antigravity-cli" / "brain"
    if not brain_dir.is_dir():
        return 0
    return sum(1 for _ in brain_dir.iterdir())


def _loads_strict(raw: bytes) -> Any:
    """Parse JSON strictly, rejecting duplicate object keys at any depth."""

    def hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, val in pairs:
            if key in obj:
                raise ValueError("duplicate JSON key")
            obj[key] = val
        return obj

    return json.loads(raw.decode("utf-8"), object_pairs_hook=hook)


def classify_login_status(returncode: int, stdout: bytes, stderr: bytes) -> str:
    """Return strictly one word: google_oauth, api_or_cloud, signed_out, or unknown (Section 6, E3)."""
    text = (stdout[:4000] + b"\n" + stderr[:4000]).decode(errors="replace")
    scrubbed = runtime.EMAIL.sub("[EMAIL]", text)
    lower = scrubbed.lower()
    if antigravity.API_OR_CLOUD_STATUS.search(scrubbed):
        return "api_or_cloud"
    if (
        returncode != 0
        or "not signed in" in lower
        or "not logged in" in lower
        or "signed out" in lower
        or "logged out" in lower
    ):
        return "signed_out"
    if "google oauth" in lower:
        return "google_oauth"
    return "unknown"


def _json_type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    return type(value).__name__


class _SafeKeyMap:
    """Replace any non-allowlisted key name (including person/company names, emails, IDs) with `[name-N]`."""

    def __init__(self) -> None:
        self._mapping: dict[str, str] = {}

    def sanitize(self, key: str) -> str:
        if key in SAFE_USAGE_FIELD_NAMES:
            return key
        if key not in self._mapping:
            self._mapping[key] = f"[name-{len(self._mapping) + 1}]"
        return self._mapping[key]


def _classify_context(
    raw_segments: tuple[str, ...],
    redacted_path: str,
) -> str:
    """Classify structural context using ORIGINAL unredacted segment names before redaction."""
    lowered_segments = tuple(seg.lower() for seg in raw_segments)
    for seg in lowered_segments:
        if any(frag in seg for frag in OFFER_RAW_SEGMENTS):
            return "offer"
    for seg in lowered_segments:
        if any(frag in seg for frag in QUOTA_GROUP_RAW_SEGMENTS):
            return "quota_group"
    if "[name-" in redacted_path:
        return "unknown_path"
    return "account_info"


def _is_status_indicator_key(raw_key: str) -> bool:
    lowered = raw_key.lower()
    return any(frag in lowered for frag in STATUS_INDICATOR_FRAGMENTS)


def _extract_status_indicators(
    container: dict[str, Any],
    container_redacted_path: str,
    key_map: _SafeKeyMap,
    *,
    exclude_raw_key: str | None = None,
) -> list[dict[str, Any]]:
    """Collect privacy-safe sibling/child status field descriptors (NEVER raw strings or timestamps)."""
    indicators: list[dict[str, Any]] = []
    for k in sorted(container.keys(), key=str):
        raw_k = str(k)
        if exclude_raw_key is not None and raw_k == exclude_raw_key:
            continue
        if not _is_status_indicator_key(raw_k):
            continue
        val = container[k]
        safe_k = key_map.sanitize(raw_k)
        ind_path = (
            f"{container_redacted_path}.{safe_k}" if container_redacted_path else safe_k
        )
        entry: dict[str, Any] = {
            "path": ind_path,
            "type": _json_type_name(val),
        }
        if isinstance(val, bool):
            entry["bool_value"] = val
        indicators.append(entry)
    return indicators


def _collect_nested_public_values(node: Any) -> list[str]:
    """Return sorted fixed-list public plan names found anywhere inside an object/list."""
    found: set[str] = set()

    def _scan(cur: Any) -> None:
        if isinstance(cur, str):
            matched = _match_public_plan(cur)
            if matched is not None:
                found.add(matched)
        elif isinstance(cur, dict):
            for v in cur.values():
                _scan(v)
        elif isinstance(cur, list):
            for item in cur:
                _scan(item)

    _scan(node)
    return sorted(found)


def _match_public_plan(value: str) -> str | None:
    cleaned = " ".join(value.strip().lower().split())
    return _PUBLIC_PLAN_LOOKUP.get(cleaned)


def _is_plan_like_key(raw_key: str) -> bool:
    lowered = raw_key.lower()
    return any(frag in lowered for frag in PLAN_KEY_FRAGMENTS)


def _has_nonzero_nested_counts(node: Any) -> bool:
    """Return True if any nested turn/token count field anywhere in the JSON is non-zero or non-int."""
    if isinstance(node, dict):
        for k, v in node.items():
            if str(k).lower() in TURN_OR_TOKEN_COUNT_KEYS and (
                type(v) is not int or v != 0
            ):
                return True
            if _has_nonzero_nested_counts(v):
                return True
    elif isinstance(node, list):
        return any(_has_nonzero_nested_counts(item) for item in node)
    return False


def validate_usage_envelope_structure(
    envelope: dict[str, Any],
) -> tuple[bool, str | None]:
    """Require SUCCESS status, no error payload, command.name == 'usage', and dict `data` (M3)."""
    if envelope.get("status") != "SUCCESS":
        return False, "usage --json did not report status=SUCCESS."
    err_val = envelope.get("error")
    if err_val not in (None, "", {}, []):
        return False, "usage --json included a non-empty error field."
    command = envelope.get("command")
    if not isinstance(command, dict) or command.get("name") != "usage":
        return False, "usage --json missing command.name='usage'."
    if not isinstance(command.get("data"), dict):
        return False, "usage --json missing command.data object."
    return True, None


def evaluate_usage_counts(envelope: dict[str, Any]) -> dict[str, bool]:
    """Validate turn & token counts (Section 5: missing, boolean, or nonzero -> INCOMPLETE)."""
    raw_turns = envelope.get("num_turns")
    turns_valid_zero = type(raw_turns) is int and raw_turns == 0
    raw_usage = envelope.get("usage")
    token_counts_present = False
    token_counts_all_zero = False
    if isinstance(raw_usage, dict) and raw_usage:
        int_values = [v for v in raw_usage.values() if type(v) is int]
        if len(int_values) == len(raw_usage):
            token_counts_present = True
            token_counts_all_zero = all(v == 0 for v in int_values)
    nested_nonzero = _has_nonzero_nested_counts(envelope)
    return {
        "num_turns_present_and_zero": turns_valid_zero,
        "token_counts_present": token_counts_present,
        "token_counts_all_zero": token_counts_all_zero,
        "nested_counts_all_zero": not nested_nonzero,
        "zero_inference_counts_valid": (
            turns_valid_zero
            and token_counts_present
            and token_counts_all_zero
            and not nested_nonzero
        ),
    }


def redact_usage_envelope(envelope: dict[str, Any]) -> dict[str, Any]:
    """Collect privacy-safe redacted evidence from a valid `usage --json` reply (never decides billing)."""
    key_map = _SafeKeyMap()
    field_paths_and_types: list[dict[str, str]] = []
    candidate_plan_fields: list[dict[str, Any]] = []
    quota_groups_summary: list[dict[str, Any]] = []

    def walk(
        node: Any,
        redacted_path: str,
        raw_segments: tuple[str, ...],
        raw_key: str,
        ancestor_indicators: tuple[dict[str, Any], ...],
        parent_dict: dict[str, Any] | None,
        parent_redacted_path: str,
    ) -> None:
        node_type = _json_type_name(node)
        if redacted_path:
            field_paths_and_types.append({"path": redacted_path, "type": node_type})

        sibling_indicators: list[dict[str, Any]] = []
        if parent_dict is not None:
            sibling_indicators = _extract_status_indicators(
                parent_dict,
                parent_redacted_path,
                key_map,
                exclude_raw_key=raw_key,
            )
        child_indicators: list[dict[str, Any]] = []
        if isinstance(node, dict):
            child_indicators = _extract_status_indicators(node, redacted_path, key_map)

        def _merged_indicators() -> list[dict[str, Any]]:
            seen: set[str] = set()
            merged: list[dict[str, Any]] = []
            for item in (
                *ancestor_indicators,
                *sibling_indicators,
                *child_indicators,
            ):
                if item["path"] not in seen:
                    seen.add(item["path"])
                    merged.append(item)
            return merged

        # Collect candidate subscription/plan fields (BOTH scalar AND object-valued) without
        # ever declaring any candidate to be an active subscription.
        if raw_key and _is_plan_like_key(raw_key):
            context = _classify_context(raw_segments, redacted_path)
            if isinstance(node, str):
                matched = _match_public_plan(node)
                candidate_plan_fields.append(
                    {
                        "path": redacted_path,
                        "type": node_type,
                        "value": matched if matched is not None else "unrecognised",
                        "context": context,
                        "active_status": "not_established",
                        "status_indicators": _merged_indicators(),
                    }
                )
            elif isinstance(node, dict):
                candidate_plan_fields.append(
                    {
                        "path": redacted_path,
                        "type": node_type,
                        "value": "object",
                        "nested_public_values": _collect_nested_public_values(node),
                        "context": context,
                        "active_status": "not_established",
                        "status_indicators": _merged_indicators(),
                    }
                )
            elif not isinstance(node, list):
                candidate_plan_fields.append(
                    {
                        "path": redacted_path,
                        "type": node_type,
                        "value": "unrecognised",
                        "context": context,
                        "active_status": "not_established",
                        "status_indicators": _merged_indicators(),
                    }
                )
        elif isinstance(node, str):
            matched = _match_public_plan(node)
            if matched is not None:
                context = _classify_context(raw_segments, redacted_path)
                candidate_plan_fields.append(
                    {
                        "path": redacted_path,
                        "type": node_type,
                        "value": matched,
                        "context": context,
                        "active_status": "not_established",
                        "status_indicators": _merged_indicators(),
                    }
                )

        next_ancestors = (
            tuple(_merged_indicators())
            if isinstance(node, dict)
            else ancestor_indicators
        )
        if isinstance(node, dict):
            for k in sorted(node.keys(), key=str):
                raw_k = str(k)
                safe_k = key_map.sanitize(raw_k)
                child_path = f"{redacted_path}.{safe_k}" if redacted_path else safe_k
                walk(
                    node[k],
                    child_path,
                    (*raw_segments, raw_k),
                    raw_k,
                    next_ancestors,
                    node,
                    redacted_path,
                )
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                walk(
                    item,
                    f"{redacted_path}[{idx}]",
                    raw_segments,
                    raw_key,
                    next_ancestors,
                    None,
                    redacted_path,
                )

    walk(envelope, "", (), "", (), None, "")

    # Summarize quota group and bucket names strictly against known public names (Section 6).
    command = envelope.get("command")
    data = command.get("data") if isinstance(command, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    if isinstance(groups, list):
        for group in groups:
            if not isinstance(group, dict):
                continue
            raw_gname = ""
            for gkey in ("name", "label", "title", "display_name"):
                val = group.get(gkey)
                if isinstance(val, str) and val.strip():
                    raw_gname = val.strip()
                    break
            pub_group = _KNOWN_GROUP_LOOKUP.get(raw_gname.lower(), "unrecognised")
            bucket_names: list[str] = []
            for bfield in ("buckets", "quotas", "windows", "limits", "items"):
                raw_buckets = group.get(bfield)
                if not isinstance(raw_buckets, list):
                    continue
                for entry in raw_buckets:
                    raw_bid = ""
                    if isinstance(entry, str):
                        raw_bid = entry.strip().lower()
                    elif isinstance(entry, dict):
                        for bkey in ("id", "name", "bucket", "key", "pool"):
                            bval = entry.get(bkey)
                            if isinstance(bval, str) and bval.strip():
                                raw_bid = bval.strip().lower()
                                break
                    if raw_bid:
                        bucket_names.append(
                            raw_bid
                            if raw_bid in KNOWN_QUOTA_BUCKETS
                            else "unrecognised"
                        )
            quota_groups_summary.append(
                {"group": pub_group, "buckets": sorted(set(bucket_names))}
            )

    counts_check = evaluate_usage_counts(envelope)

    # Pure evidence-collection summary: NEVER establishes active subscription or billing eligibility.
    account_candidates = [
        cf for cf in candidate_plan_fields if cf["context"] == "account_info"
    ]
    offer_or_quota_candidates = [
        cf for cf in candidate_plan_fields if cf["context"] in ("offer", "quota_group")
    ]
    unknown_path_candidates = [
        cf for cf in candidate_plan_fields if cf["context"] == "unknown_path"
    ]
    observed_account_public_values: set[str] = set()
    for cf in account_candidates:
        if cf["value"] in PUBLIC_PLAN_NAMES:
            observed_account_public_values.add(cf["value"])
        for nested in cf.get("nested_public_values", ()):
            if nested in PUBLIC_PLAN_NAMES:
                observed_account_public_values.add(nested)

    if candidate_plan_fields:
        review_status = "candidates_observed_requires_review"
        note = (
            "Candidate plan-like fields were collected with structural context and status "
            "indicators. Stage 0A never establishes whether a candidate represents an active "
            "subscription or eligible billing route; independent human or agent review is required."
        )
    else:
        review_status = "no_plan_like_fields_observed"
        note = (
            "No candidate plan-like fields were observed in the redacted usage response. "
            "Independent human or agent review of the redacted schema is required before "
            "drawing any billing or architectural conclusion."
        )

    return {
        "valid_usage_reply": True,
        "counts_check": counts_check,
        "field_paths_and_types": field_paths_and_types,
        "quota_groups": quota_groups_summary,
        "candidate_plan_fields": candidate_plan_fields,
        "evidence_review_summary": {
            "active_status_established": False,
            "candidate_count": len(candidate_plan_fields),
            "account_info_candidate_count": len(account_candidates),
            "offer_or_quota_candidate_count": len(offer_or_quota_candidates),
            "unknown_path_candidate_count": len(unknown_path_candidates),
            "distinct_public_values_in_account_info": sorted(
                observed_account_public_values
            ),
            "review_status": review_status,
            "note": note,
        },
    }


def _kill_group(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _snapshot_uid_processes() -> dict[int, dict[str, Any]]:
    """Snapshot all processes owned by the current UID (pid -> {ppid, pgid, comm}) (E1)."""
    uid = os.getuid()
    if sys.platform.startswith("linux") and Path("/proc").is_dir():
        procs: dict[int, dict[str, Any]] = {}
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            try:
                if entry.stat().st_uid != uid:
                    continue
                stat_text = (entry / "stat").read_text(
                    encoding="utf-8", errors="replace"
                )
                rparen = stat_text.rfind(")")
                lparen = stat_text.find("(")
                if lparen == -1 or rparen == -1:
                    continue
                comm = stat_text[lparen + 1 : rparen]
                rest = stat_text[rparen + 2 :].split()
                ppid = int(rest[1])
                pgid = int(rest[2])
                procs[pid] = {"ppid": ppid, "pgid": pgid, "comm": comm[:64]}
            except (OSError, ValueError, IndexError):
                continue
        return procs

    try:
        proc = subprocess.run(
            ["ps", "-u", str(uid), "-o", "pid=,ppid=,pgid=,command="],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            procs = {}
            for line in proc.stdout.splitlines():
                parts = line.strip().split(None, 3)
                if len(parts) < 4:
                    continue
                try:
                    pid = int(parts[0])
                    ppid = int(parts[1])
                    pgid = int(parts[2])
                except ValueError:
                    continue
                cmd = parts[3]
                if cmd.startswith(f"ps -u {uid}"):
                    continue
                procs[pid] = {
                    "ppid": ppid,
                    "pgid": pgid,
                    "comm": cmd.split(None, 1)[0][:64],
                }
            return procs
    except (OSError, subprocess.TimeoutExpired):  # A busy Mac can take longer.
        pass

    if sys.platform != "darwin":
        raise RuntimeError("The running processes could not be listed.")
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    procs = {}
    for pid in _libproc_pids(lib):
        facts = _libproc_facts(lib, pid)
        if facts is None or facts[1] != uid:
            continue
        # The full path, as `ps` gives it. System services are recognized by it.
        path = ctypes.create_string_buffer(4096)
        name = facts[2]
        if lib.proc_pidpath(pid, path, 4096) > 0:
            name = path.value.decode("utf-8", errors="replace")
        try:
            pgid = os.getpgid(pid)
        except OSError:
            pgid = -1
        procs[pid] = {"ppid": facts[0], "pgid": pgid, "comm": name[:64]}
    if os.getpid() not in procs:
        raise RuntimeError("The running processes could not be read.")
    return procs


def _detect_command_survivors(
    *,
    my_pid: int,
    child_pid: int,
    before_procs: dict[int, dict[str, Any]],
    mid_procs: dict[int, dict[str, Any]],
    after_procs: dict[int, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[int]]:
    """Identify surviving pgid members (killable safely) and newly-detached UID orphans (flag-only) (E1)."""
    excluded: set[int] = {my_pid, child_pid}
    cursor = after_procs.get(my_pid, before_procs.get(my_pid, {})).get("ppid")
    while isinstance(cursor, int) and cursor > 0 and cursor not in excluded:
        excluded.add(cursor)
        cursor = after_procs.get(cursor, before_procs.get(cursor, {})).get("ppid")

    survivors: dict[int, dict[str, Any]] = {}
    pgid_survivor_pids: list[int] = []

    for snap in (mid_procs, after_procs):
        for pid, info in snap.items():
            if pid in excluded or pid in before_procs:
                continue
            if info.get("pgid") == child_pid:
                survivors[pid] = {
                    "pid": pid,
                    "comm": str(info.get("comm", "unknown"))[:64],
                    "reason": "process_group_survivor",
                }
                if pid not in pgid_survivor_pids:
                    pgid_survivor_pids.append(pid)

    for pid, info in after_procs.items():
        if pid in excluded or pid in before_procs or pid in survivors:
            continue
        comm = str(info.get("comm", "unknown"))[:64]
        if info.get("ppid") == 1 and not comm.startswith(SYSTEM_DAEMON_PREFIXES):
            survivors[pid] = {
                "pid": pid,
                "comm": comm,
                "reason": "new_detached_process_during_command",
            }
    return [survivors[pid] for pid in sorted(survivors)], sorted(pgid_survivor_pids)


def _scan_processes_linux(
    my_pid: int, markers: tuple[str, ...]
) -> list[dict[str, Any]]:
    proc_root = Path("/proc")
    children_map: dict[int, list[int]] = {}
    comms: dict[int, str] = {}
    blobs: dict[int, str] = {}
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            stat_text = (entry / "stat").read_text(encoding="utf-8", errors="replace")
            rparen = stat_text.rfind(")")
            lparen = stat_text.find("(")
            if lparen == -1 or rparen == -1:
                continue
            comm = stat_text[lparen + 1 : rparen]
            rest = stat_text[rparen + 2 :].split()
            ppid = int(rest[1])
            children_map.setdefault(ppid, []).append(pid)
            comms[pid] = comm[:64]
            cmdline = (entry / "cmdline").read_bytes().decode("utf-8", errors="replace")
            environ = ""
            try:
                environ = (
                    (entry / "environ").read_bytes().decode("utf-8", errors="replace")
                )
            except OSError:
                pass
            blobs[pid] = cmdline + "\0" + environ
        except (OSError, ValueError, IndexError):
            continue
    return _collect_survivors(my_pid, children_map, comms, blobs, markers)


def _scan_processes_macos_ps(
    my_pid: int, markers: tuple[str, ...]
) -> list[dict[str, Any]] | None:
    try:
        # BSD `axeww` (no leading hyphen) prints full argv + environment including TMPDIR.
        proc = subprocess.run(
            ["ps", "axeww", "-o", "pid=,ppid=,command="],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):  # A busy Mac can take longer.
        return None
    if proc.returncode != 0:
        return None
    children_map: dict[int, list[int]] = {}
    comms: dict[int, str] = {}
    blobs: dict[int, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3:
            continue
        try:
            pid = int(parts[0])
            ppid = int(parts[1])
        except ValueError:
            continue
        cmd_blob = parts[2]
        if ppid == my_pid and cmd_blob.startswith("ps axeww"):
            continue
        children_map.setdefault(ppid, []).append(pid)
        comms[pid] = cmd_blob.split(None, 1)[0][:64]
        blobs[pid] = cmd_blob
    return _collect_survivors(my_pid, children_map, comms, blobs, markers)


def _libproc_pids(lib: ctypes.CDLL) -> list[int]:
    """Every PID. Raises if the list could be incomplete.

    `proc_listallpids` returns the number of PIDs, not a byte count.
    """
    count = lib.proc_listallpids(None, 0)
    room = max(count * 2, 1024)
    for _ in range(5):
        pids = (ctypes.c_int * room)()
        found = lib.proc_listallpids(pids, ctypes.sizeof(pids)) if count > 0 else count
        if found <= 0:
            raise RuntimeError("The running processes could not be listed.")
        if found < room:
            return [pid for pid in pids[:found] if pid > 0]
        room *= 2  # A full list may have been cut off.
    raise RuntimeError("The list of running processes stayed incomplete.")


def _libproc_facts(lib: ctypes.CDLL, pid: int) -> tuple[int, int, str] | None:
    """Parent PID, user ID and short name from `struct proc_bsdinfo`."""
    info = ctypes.create_string_buffer(256)
    if lib.proc_pidinfo(pid, 3, 0, info, 136) < 136:  # 3 = PROC_PIDTBSDINFO
        return None
    parent = int.from_bytes(info.raw[16:20], sys.byteorder)
    user = int.from_bytes(info.raw[20:24], sys.byteorder)
    name = info.raw[48:64].split(b"\x00", 1)[0].decode("utf-8", errors="replace")
    return parent, user, name


def _scan_processes_macos_libproc(
    my_pid: int, markers: tuple[str, ...]
) -> list[dict[str, Any]]:
    """The second macOS scan. It works without `ps`, which some sandboxes block."""
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    children_map: dict[int, list[int]] = {}
    comms: dict[int, str] = {}
    blobs: dict[int, str] = {}
    for pid in _libproc_pids(lib):
        if facts := _libproc_facts(lib, pid):
            children_map.setdefault(facts[0], []).append(pid)
            comms[pid] = facts[2]
        # Arguments and environment, only for processes of the same user.
        mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
        size = ctypes.c_size_t(0)
        if lib.sysctl(mib, 3, None, ctypes.byref(size), None, 0) == 0 and size.value:
            arg_buf = ctypes.create_string_buffer(size.value)
            if lib.sysctl(mib, 3, arg_buf, ctypes.byref(size), None, 0) == 0:
                blobs[pid] = arg_buf.raw[: size.value].decode("utf-8", errors="replace")
    if my_pid not in comms:
        raise RuntimeError("The running processes could not be read.")
    return _collect_survivors(my_pid, children_map, comms, blobs, markers)


def _collect_survivors(
    my_pid: int,
    children_map: dict[int, list[int]],
    comms: dict[int, str],
    blobs: dict[int, str],
    markers: tuple[str, ...],
) -> list[dict[str, Any]]:
    parent_of: dict[int, int] = {}
    for ppid, kids in children_map.items():
        for kid in kids:
            parent_of[kid] = ppid

    # Never flag self or any ancestor/launcher process (e.g. parent shell carrying paths).
    excluded: set[int] = {my_pid}
    cursor = parent_of.get(my_pid)
    while cursor is not None and cursor > 0 and cursor not in excluded:
        excluded.add(cursor)
        cursor = parent_of.get(cursor)

    descendants: set[int] = set()
    queue = list(children_map.get(my_pid, ()))
    while queue:
        pid = queue.pop()
        if pid in excluded or pid in descendants:
            continue
        descendants.add(pid)
        queue.extend(children_map.get(pid, ()))

    survivors: dict[int, dict[str, Any]] = {
        pid: {"pid": pid, "comm": comms.get(pid, "unknown"), "reason": "descendant"}
        for pid in sorted(descendants)
    }
    active_markers = tuple(m for m in markers if m)
    if active_markers:
        for pid, blob in blobs.items():
            if pid in excluded or pid in survivors:
                continue
            if any(marker in blob for marker in active_markers):
                survivors[pid] = {
                    "pid": pid,
                    "comm": comms.get(pid, "unknown"),
                    "reason": "detached_marker_match",
                }
    return [survivors[pid] for pid in sorted(survivors)]


def default_process_inspector(run_tag: str) -> list[dict[str, Any]]:
    """Detect surviving direct children AND detached `setsid()` survivors."""
    my_pid = os.getpid()
    markers = (f"knowquarry-stage0a-{run_tag}-",) if run_tag else ()
    if sys.platform.startswith("linux") and Path("/proc").is_dir():
        return _scan_processes_linux(my_pid, markers)
    if sys.platform == "darwin":
        via_ps = _scan_processes_macos_ps(my_pid, markers)
        if via_ps is not None:
            return via_ps
        return _scan_processes_macos_libproc(my_pid, markers)
    via_ps = _scan_processes_macos_ps(my_pid, markers)
    if via_ps is None:
        raise RuntimeError("The running processes could not be listed.")
    return via_ps


class Stage0ARunner:
    """Strictly non-inference Stage 0A diagnostic collector (at most 5 process starts, 0 model calls)."""

    def __init__(
        self,
        *,
        manifest: Stage0AManifest,
        report_dir: Path,
        approval_ledger: Path | None = None,
        manifest_sha256: str | None = None,
        allow_test_home: bool = False,
        verify_git_clean: bool = True,
        cancel: threading.Event | None = None,
        process_inspector: Callable[[str], list[dict[str, Any]]] | None = None,
        timeout_seconds: float = COMMAND_TIMEOUT_SECONDS,
    ) -> None:
        self.manifest = manifest
        self.manifest_sha256 = (
            manifest_sha256
            or hashlib.sha256(
                json.dumps(manifest.to_dict(), sort_keys=True).encode("utf-8")
            ).hexdigest()
        )
        self.approval_ledger = (
            approval_ledger.resolve()
            if approval_ledger is not None
            else approval_ledger_path_for(manifest.approval_id)
        )
        self.report_dir = report_dir.resolve()
        self.report_dir.mkdir(parents=True, exist_ok=True)
        self.allow_test_home = allow_test_home
        self.verify_git_clean = verify_git_clean
        self.cancel = cancel or threading.Event()
        self.process_inspector = process_inspector or default_process_inspector
        self.timeout_seconds = timeout_seconds

        self.run_tag = secrets.token_hex(6)
        self.process_starts = 0
        self.commands: list[CommandRecord] = []
        self.stop_reasons: list[str] = []
        self.binary_checkpoints: list[dict[str, Any]] = []
        self.baseline_binary: BinarySnapshot | None = None

        self.version_first: str | None = None
        self.version_last: str | None = None
        self.login_classification: str | None = None
        self.usage_evidence: dict[str, Any] | None = None
        self.adapter_usage_info_only: str | None = None
        self.models_evidence: dict[str, Any] | None = None
        self.brain_count_before = brain_entry_count(Path.home())
        self.brain_count_after: int | None = None
        self.surviving_processes: list[dict[str, Any]] = []
        self._command_survivors: list[dict[str, Any]] = []
        self.all_four_finished = False

    def _verify_manifest_preconditions(self) -> tuple[str, bytes]:
        if antigravity.SWITCH in os.environ:
            raise Stage0AInterlockError(
                f"{antigravity.SWITCH} is set. The Stage 0 tools run only without it."
            )
        if not antigravity.UNAVAILABLE:
            raise Stage0AInterlockError(
                "antigravity.UNAVAILABLE is cleared; Stage 0A refuses to run."
            )
        assert_disposable_vm_home(Path.home(), allow_test_home=self.allow_test_home)
        if self.manifest.model_calls_allowed != 0:
            raise Stage0AInterlockError(
                "Stage 0A manifest must set model_calls_allowed=0."
            )
        if self.manifest.process_starts_allowed != MAX_PROCESS_STARTS:
            raise Stage0AInterlockError(
                f"Stage 0A manifest must set process_starts_allowed={MAX_PROCESS_STARTS}."
            )
        actual_git = current_git_sha()
        if self.manifest.expected_git_sha != actual_git:
            raise Stage0AInterlockError(
                "Git SHA does not match approved Stage 0A manifest."
            )
        if self.verify_git_clean:
            dirty, count = git_worktree_dirty()
            if dirty:
                raise Stage0AInterlockError(
                    f"Git working tree has local changes ({count} entries); refusing to start."
                )
        actual_tool = sha256_file(Path(__file__))
        if self.manifest.expected_tool_sha256 != actual_tool:
            raise Stage0AInterlockError("Stage 0A tool SHA-256 mismatch.")
        actual_adapter = sha256_file(Path(antigravity.__file__))
        if self.manifest.expected_adapter_sha256 != actual_adapter:
            raise Stage0AInterlockError("Adapter SHA-256 mismatch.")

        raw_settings, s_bytes, s_sha = settings_payload_bytes()
        if (
            s_bytes != self.manifest.expected_settings_bytes
            or s_sha != self.manifest.expected_settings_sha256
        ):
            raise Stage0AInterlockError("Transient settings bytes/SHA-256 mismatch.")

        found = shutil.which("agy")
        if found is None:
            raise Stage0AInterlockError("`agy` executable not found on PATH.")
        executable = os.path.abspath(found)
        snap = inspect_binary(executable)
        if snap.resolved_path != os.path.realpath(self.manifest.expected_agy_path):
            raise Stage0AInterlockError("`agy` resolved path does not match manifest.")
        if snap.sha256 != self.manifest.expected_agy_sha256:
            raise Stage0AInterlockError("`agy` binary SHA-256 does not match manifest.")
        if snap.is_script_launcher and snap.script_target_unresolved:
            raise Stage0AInterlockError(
                f"Refusing unsupported or ambiguous launcher script: "
                f"{snap.script_target_reason or 'target cannot be statically verified.'}"
            )
        if snap.is_script_launcher and snap.script_target_sha256 is None:
            raise Stage0AInterlockError(
                "Refusing script launcher without a resolved target binary SHA-256."
            )
        if (
            snap.is_script_launcher
            or self.manifest.expected_agy_target_sha256 is not None
        ) and snap.script_target_sha256 != self.manifest.expected_agy_target_sha256:
            raise Stage0AInterlockError(
                "`agy` script target binary SHA-256 does not match manifest."
            )
        self.baseline_binary = snap
        return executable, raw_settings

    def _check_binary_unchanged(self, checkpoint: str, executable: str) -> bool:
        try:
            snap = inspect_binary(executable)
        except OSError:
            self.binary_checkpoints.append({"checkpoint": checkpoint, "missing": True})
            self.stop_reasons.append(f"Binary missing/unreadable at {checkpoint}.")
            return False
        self.binary_checkpoints.append(
            {
                "checkpoint": checkpoint,
                "sha256": snap.sha256,
                "is_script_launcher": snap.is_script_launcher,
                "script_target_sha256": snap.script_target_sha256,
                "script_target_unresolved": snap.script_target_unresolved,
            }
        )
        assert self.baseline_binary is not None
        if (
            snap.script_target_unresolved
            or snap.resolved_path != self.baseline_binary.resolved_path
            or snap.sha256 != self.baseline_binary.sha256
            or snap.script_target_sha256 != self.baseline_binary.script_target_sha256
        ):
            self.stop_reasons.append(
                f"Binary path or SHA-256 changed at checkpoint {checkpoint}."
            )
            return False
        return True

    def _run_allowed_command(
        self,
        *,
        step: str,
        argv: list[str],
        executable: str,
        settings_path: Path,
        environment: dict[str, str],
        cwd: Path,
    ) -> tuple[int, bytes, bytes, int]:
        kind = validate_allowed_command(argv, executable, settings_path)
        if self.process_starts >= MAX_PROCESS_STARTS:
            raise Stage0AInterlockError(
                f"Process start ceiling ({MAX_PROCESS_STARTS}) reached; refusing {kind}."
            )
        if self.cancel.is_set():
            raise Stage0AInterlockError("Canceled before starting command.")

        before_procs = _snapshot_uid_processes()
        self.process_starts += 1
        started = monotonic()
        process = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=environment,
            start_new_session=True,
        )
        finished = False
        timed_out = False
        deadline = started + self.timeout_seconds
        stdout = bytearray()
        stderr = bytearray()
        mid_procs: dict[int, dict[str, Any]] = {}
        with process:
            try:
                assert process.stdout is not None and process.stderr is not None
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ, stdout)
                    selector.register(process.stderr, selectors.EVENT_READ, stderr)
                    while selector.get_map():
                        if self.cancel.is_set():
                            raise Stage0AInterlockError("Canceled during command.")
                        remaining = max(0.0, deadline - monotonic())
                        if not remaining:
                            timed_out = True
                            raise subprocess.TimeoutExpired(argv, self.timeout_seconds)
                        for key, _ in selector.select(min(remaining, 0.1)):
                            chunk = os.read(key.fd, 16_384)
                            if not chunk:
                                selector.unregister(key.fd)
                            else:
                                buf = key.data
                                room = OUTPUT_BYTE_LIMIT - len(buf)
                                if room > 0:
                                    buf.extend(chunk[:room])
                # Inspect child process group BEFORE reaping so PGID cannot be reused (E1).
                mid_procs = _snapshot_uid_processes()
                leaked_in_group = [
                    pid
                    for pid, info in mid_procs.items()
                    if pid != process.pid
                    and pid not in before_procs
                    and info.get("pgid") == process.pid
                ]
                if leaked_in_group:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
                rc = process.wait(timeout=max(0.0, deadline - monotonic()))
                finished = True
            except subprocess.TimeoutExpired:
                timed_out = True
                raise
            finally:
                if not finished:
                    _kill_group(process)
                if timed_out:
                    duration_ms = round((monotonic() - started) * 1000)
                    self.commands.append(
                        CommandRecord(
                            step,
                            kind,
                            None,
                            duration_ms,
                            False,
                            f"Timed out after {self.timeout_seconds:g}s; zero retries.",
                        )
                    )
        duration_ms = round((monotonic() - started) * 1000)
        after_procs = _snapshot_uid_processes()
        cmd_survivors, late_pgid_pids = _detect_command_survivors(
            my_pid=os.getpid(),
            child_pid=process.pid,
            before_procs=before_procs,
            mid_procs=mid_procs,
            after_procs=after_procs,
        )
        # Conservatively clean up any late member still in our child process group.
        for pid in late_pgid_pids:
            if pid in after_procs and after_procs[pid].get("pgid") == process.pid:
                try:
                    os.kill(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        if cmd_survivors:
            self._command_survivors.extend(cmd_survivors)
        return rc, bytes(stdout), bytes(stderr), duration_ms

    def _check_post_command_invariants(self, label: str, executable: str) -> bool:
        if not self._check_binary_unchanged(f"{label}_after", executable):
            return False
        survivors = list(self._command_survivors)
        self._command_survivors.clear()
        inspected = self.process_inspector(self.run_tag)
        seen_pids = {int(s["pid"]) for s in survivors if "pid" in s}
        for item in inspected:
            if int(item.get("pid", -1)) not in seen_pids:
                survivors.append(item)
        if survivors:
            self.surviving_processes = survivors
            self.stop_reasons.append(f"Surviving process detected after {label}.")
            return False
        if brain_entry_count(Path.home()) > self.brain_count_before:
            self.stop_reasons.append(
                f"New entry appeared in CLI conversation directory after {label}."
            )
            return False
        return True

    def run(self) -> dict[str, Any]:
        """Execute Stage 0A diagnostics; ALWAYS writes redacted report (`COLLECTED` or `INCOMPLETE`)."""
        prev_sigterm = None
        installed_sigterm = False
        if threading.current_thread() is threading.main_thread():

            def _handle_sigterm(_signum: int, _frame: Any) -> None:
                self.cancel.set()

            try:
                prev_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)
                installed_sigterm = True
            except (ValueError, OSError):
                pass
        try:
            executable, raw_settings = self._verify_manifest_preconditions()
            # Section 4: use up single-use approval BEFORE first command starts.
            consume_single_use_approval(self.approval_ledger, self.manifest.approval_id)

            with runtime.task_directory(f"knowquarry-stage0a-{self.run_tag}-") as root:
                environment = antigravity.environment_for(executable, root, Path.home())
                work = root / "work"
                settings_path = _write_private_file(
                    root / "settings.json", raw_settings, mode=0o600
                )

                # Command 1: `agy --version` (first)
                if not self._check_binary_unchanged("1_version_before", executable):
                    return self._finalize()
                rc, out, _, ms = self._run_allowed_command(
                    step="1",
                    argv=[executable, "--version"],
                    executable=executable,
                    settings_path=settings_path,
                    environment=environment,
                    cwd=work,
                )
                self.version_first = _parse_version_line(out)
                v_ok = (
                    rc == 0
                    and self.version_first != "unrecognised"
                    and self.version_first == self.manifest.expected_agy_version
                )
                self.commands.append(
                    CommandRecord(
                        "1",
                        "version",
                        rc,
                        ms,
                        v_ok,
                        "Matched approved version."
                        if v_ok
                        else "Version mismatch or non-zero exit.",
                    )
                )
                if not v_ok:
                    self.stop_reasons.append(
                        "CLI version failed or did not match manifest."
                    )
                    return self._finalize()
                if not self._check_post_command_invariants("1_version", executable):
                    return self._finalize()

                # Command 2: `agy --no-server login --status` (E3: continue on exit 0 unless signed_out/api_or_cloud)
                if not self._check_binary_unchanged("2_login_before", executable):
                    return self._finalize()
                rc, out, err, ms = self._run_allowed_command(
                    step="2",
                    argv=[executable, "--no-server", "login", "--status"],
                    executable=executable,
                    settings_path=settings_path,
                    environment=environment,
                    cwd=work,
                )
                self.login_classification = classify_login_status(rc, out, err)
                login_ok = rc == 0 and self.login_classification in (
                    "google_oauth",
                    "unknown",
                )
                self.commands.append(
                    CommandRecord(
                        "2",
                        "login_status",
                        rc,
                        ms,
                        login_ok,
                        f"login={self.login_classification}",
                    )
                )
                if not login_ok:
                    self.stop_reasons.append(
                        f"Sign-in check stopped: {self.login_classification}."
                    )
                    return self._finalize()
                if not self._check_post_command_invariants("2_login", executable):
                    return self._finalize()

                # Command 3: `agy --no-server --settings <file> usage --json` (M3: validate structure first)
                if not self._check_binary_unchanged("3_usage_before", executable):
                    return self._finalize()
                rc, out, err, ms = self._run_allowed_command(
                    step="3",
                    argv=[
                        executable,
                        "--no-server",
                        "--settings",
                        str(settings_path),
                        "usage",
                        "--json",
                    ],
                    executable=executable,
                    settings_path=settings_path,
                    environment=environment,
                    cwd=work,
                )
                self.adapter_usage_info_only = antigravity._classify_usage(rc, out, err)
                usage_ok = False
                try:
                    parsed = _loads_strict(out)
                    if rc != 0 or not isinstance(parsed, dict):
                        self.usage_evidence = {"valid_usage_reply": False}
                        self.stop_reasons.append(
                            "usage --json exited non-zero or returned non-object JSON."
                        )
                    else:
                        struct_ok, struct_reason = validate_usage_envelope_structure(
                            parsed
                        )
                        if not struct_ok:
                            self.usage_evidence = {"valid_usage_reply": False}
                            self.stop_reasons.append(
                                struct_reason or "usage --json response was incomplete."
                            )
                        else:
                            counts_check = evaluate_usage_counts(parsed)
                            if not counts_check["zero_inference_counts_valid"]:
                                # M3: nonzero/missing counts -> INCOMPLETE with NO billing/evidence summary.
                                self.usage_evidence = {
                                    "valid_usage_reply": False,
                                    "counts_check": counts_check,
                                }
                                self.stop_reasons.append(
                                    "usage --json reported non-zero or missing turn/token counts."
                                )
                            else:
                                self.usage_evidence = redact_usage_envelope(parsed)
                                usage_ok = True
                except (ValueError, UnicodeError):
                    self.usage_evidence = {"valid_usage_reply": False}
                    self.stop_reasons.append(
                        "usage --json output could not be parsed strictly."
                    )
                self.commands.append(
                    CommandRecord(
                        "3",
                        "usage",
                        rc,
                        ms,
                        usage_ok,
                        "Collected redacted usage structure with zero turn/token counts."
                        if usage_ok
                        else "usage --json check failed.",
                    )
                )
                if not usage_ok:
                    return self._finalize()
                if not self._check_post_command_invariants("3_usage", executable):
                    return self._finalize()

                # Command 4: `agy --no-server --settings <file> models`
                if not self._check_binary_unchanged("4_models_before", executable):
                    return self._finalize()
                rc, out, _, ms = self._run_allowed_command(
                    step="4",
                    argv=[
                        executable,
                        "--no-server",
                        "--settings",
                        str(settings_path),
                        "models",
                    ],
                    executable=executable,
                    settings_path=settings_path,
                    environment=environment,
                    cwd=work,
                )
                text = out.decode(errors="replace")
                non_empty_lines = [ln for ln in text.splitlines() if ln.strip()]
                gemini_catalog = antigravity.parse_models_output(text)
                gemini_slug_count = sum(len(v) for v in gemini_catalog.values())
                other_count = max(0, len(non_empty_lines) - gemini_slug_count)
                self.models_evidence = {
                    "first_party_gemini": {
                        k: list(v) for k, v in sorted(gemini_catalog.items())
                    },
                    "other_models_count": other_count,
                }
                models_ok = rc == 0 and bool(non_empty_lines)
                self.commands.append(
                    CommandRecord(
                        "4",
                        "models",
                        rc,
                        ms,
                        models_ok,
                        f"Collected {len(gemini_catalog)} Gemini families (+{other_count} other lines)."
                        if models_ok
                        else "models command failed or returned empty output.",
                    )
                )
                if not models_ok:
                    self.stop_reasons.append(
                        "models command failed or returned empty output."
                    )
                    return self._finalize()
                if not self._check_post_command_invariants("4_models", executable):
                    return self._finalize()

                # Command 5: `agy --version` (last)
                if not self._check_binary_unchanged("5_version_before", executable):
                    return self._finalize()
                rc, out, _, ms = self._run_allowed_command(
                    step="5",
                    argv=[executable, "--version"],
                    executable=executable,
                    settings_path=settings_path,
                    environment=environment,
                    cwd=work,
                )
                self.version_last = _parse_version_line(out)
                v2_ok = (
                    rc == 0
                    and self.version_last != "unrecognised"
                    and self.version_last == self.version_first
                )
                self.commands.append(
                    CommandRecord(
                        "5",
                        "version",
                        rc,
                        ms,
                        v2_ok,
                        "Version unchanged."
                        if v2_ok
                        else "Final version changed or non-zero exit.",
                    )
                )
                if not v2_ok:
                    self.stop_reasons.append(
                        "CLI version changed between first and last check."
                    )
                    return self._finalize()
                if not self._check_post_command_invariants("5_version", executable):
                    return self._finalize()

                self.all_four_finished = True
        except ForbiddenCommandError as exc:
            self.stop_reasons.append(sanitize_report_text(str(exc)))
        except Stage0AInterlockError as exc:
            self.stop_reasons.append(sanitize_report_text(str(exc)))
        except subprocess.TimeoutExpired:
            self.stop_reasons.append("Command timed out (30s limit); zero retries.")
        except KeyboardInterrupt:
            self.cancel.set()
            self.stop_reasons.append("Canceled by operator (KeyboardInterrupt).")
        except Exception as exc:  # noqa: BLE001  # Section 4: always write report on error.
            self.stop_reasons.append(f"Unexpected error: {type(exc).__name__}.")
        finally:
            if installed_sigterm and prev_sigterm is not None:
                try:
                    signal.signal(signal.SIGTERM, prev_sigterm)
                except (ValueError, OSError):
                    pass
        return self._finalize()

    def _finalize(self) -> dict[str, Any]:
        home = Path.home()
        gate_intact = bool(antigravity.UNAVAILABLE)
        if not gate_intact:
            self.stop_reasons.append("antigravity.UNAVAILABLE was modified.")
        self.brain_count_after = brain_entry_count(home)
        if self.brain_count_after > self.brain_count_before and not any(
            "conversation directory" in r for r in self.stop_reasons
        ):
            self.stop_reasons.append(
                "New entry appeared in CLI conversation directory."
            )
        try:
            final_survivors = self.process_inspector(self.run_tag)
        except Exception as exc:  # noqa: BLE001  # The report is still written.
            final_survivors = []
            self.stop_reasons.append(
                f"Surviving processes could not be checked ({type(exc).__name__})."
            )
        if final_survivors:
            seen_pids = {int(s["pid"]) for s in self.surviving_processes if "pid" in s}
            for item in final_survivors:
                if int(item.get("pid", -1)) not in seen_pids:
                    self.surviving_processes.append(item)
            if not any("Surviving process" in r for r in self.stop_reasons):
                self.stop_reasons.append("Surviving process detected at finalize.")

        # E4: Redact HOME / VM account paths and sanitize text everywhere in the report.
        redacted_binary: dict[str, Any] | None = None
        if self.baseline_binary is not None:
            raw_bin = asdict(self.baseline_binary)
            raw_bin["path"] = redact_home_path(raw_bin.get("path"), home)
            raw_bin["resolved_path"] = redact_home_path(
                raw_bin.get("resolved_path"), home
            )
            raw_bin["script_target_path"] = redact_home_path(
                raw_bin.get("script_target_path"), home
            )
            redacted_binary = raw_bin

        redacted_survivors = [
            {
                "pid": item.get("pid"),
                "comm": sanitize_report_text(str(item.get("comm", "unknown")), home),
                "reason": str(item.get("reason", "unknown")),
            }
            for item in self.surviving_processes
        ]
        redacted_commands = [
            {
                **c.to_dict(),
                "summary": sanitize_report_text(c.summary, home),
            }
            for c in self.commands
        ]
        redacted_stops = [sanitize_report_text(r, home) for r in self.stop_reasons]

        outcome = (
            Stage0AOutcome.COLLECTED
            if self.all_four_finished and not redacted_stops and gate_intact
            else Stage0AOutcome.INCOMPLETE
        )

        # M3: Never emit a billing/evidence conclusion on an INCOMPLETE run.
        final_usage = self.usage_evidence
        if outcome is not Stage0AOutcome.COLLECTED and isinstance(final_usage, dict):
            final_usage = {
                k: v
                for k, v in final_usage.items()
                if k not in ("evidence_review_summary", "candidate_plan_fields")
            }

        report = {
            "schema_version": 1,
            "issue": "XIA-118",
            "stage": "stage0a",
            "outcome": outcome.value,
            "does_not_prove_isolation": True,
            "does_not_authorize_stage0b": True,
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "approval": {
                "approval_id": sanitize_report_text(self.manifest.approval_id, home),
                "approver": sanitize_report_text(self.manifest.approver, home),
                "approved_date": self.manifest.approved_date,
                "manifest_sha256": self.manifest_sha256,
                "single_use_ledger": redact_home_path(self.approval_ledger, home),
            },
            "provenance": {
                "git_sha": current_git_sha(),
                "tool_sha256": sha256_file(Path(__file__)),
                "adapter_sha256": sha256_file(Path(antigravity.__file__)),
                "unavailability_gate_intact": gate_intact,
                "platform": sys.platform,
                "machine": platform.machine(),
                "python": platform.python_version(),
                "model_calls_allowed": 0,
                "process_starts_used": self.process_starts,
                "process_starts_allowed": MAX_PROCESS_STARTS,
            },
            "binary": redacted_binary,
            "binary_checkpoints": self.binary_checkpoints,
            "version": {"first": self.version_first, "last": self.version_last},
            "login_status": self.login_classification,
            "usage": final_usage,
            "adapter_usage_classification_info_only": self.adapter_usage_info_only,
            "models": self.models_evidence,
            "conversation_dir_entry_count": {
                "before": self.brain_count_before,
                "after": self.brain_count_after,
            },
            "surviving_processes": redacted_survivors,
            "process_inspection_boundary": PROCESS_INSPECTION_BOUNDARY,
            "attestations_and_limits": list(ATTESTATIONS_AND_LIMITS),
            "commands": redacted_commands,
            "stop_reasons": redacted_stops,
        }
        _write_private_file(
            self.report_dir / "stage0a-report.json",
            (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"),
            mode=0o600,
        )
        _write_private_file(
            self.report_dir / "stage0a-report.md",
            render_markdown_report(report).encode("utf-8"),
            mode=0o600,
        )
        return report


def render_markdown_report(report: dict[str, Any]) -> str:
    lines = [
        f"# Antigravity Stage 0A Diagnostic Report — {report['outcome']}",
        "",
        "> `COLLECTED` proves nothing about tool isolation, verified subscription eligibility, or Stage 0B readiness.",
        "",
        f"- **Timestamp (UTC):** `{report['timestamp_utc']}`",
        f"- **Approval ID:** `{report['approval']['approval_id']}`",
        f"- **Manifest SHA-256:** `{report['approval'].get('manifest_sha256')}`",
        f"- **Single-use ledger (per-HOME):** `{report['approval'].get('single_use_ledger')}`",
        f"- **Git SHA:** `{report['provenance']['git_sha']}`",
        f"- **Tool SHA-256:** `{report['provenance']['tool_sha256']}`",
        f"- **Adapter SHA-256:** `{report['provenance']['adapter_sha256']}`",
        f"- **UNAVAILABLE gate intact:** `{report['provenance']['unavailability_gate_intact']}`",
        f"- **Process starts:** `{report['provenance']['process_starts_used']}` / `{report['provenance']['process_starts_allowed']}` (`0` model calls allowed, `0` retries)",
        f"- **Version:** first=`{report['version']['first']}`, last=`{report['version']['last']}`",
        f"- **Sign-in:** `{report['login_status']}`",
        f"- **Adapter usage classification (info only):** `{report['adapter_usage_classification_info_only']}`",
        f"- **Process inspection boundary:** {report.get('process_inspection_boundary', PROCESS_INSPECTION_BOUNDARY)}",
        "",
        "## Commands Executed",
        "",
        "| Step | Kind | Exit | Duration (ms) | OK | Summary |",
        "|---|---|---:|---:|---|---|",
    ]
    for cmd in report["commands"]:
        lines.append(
            f"| `{cmd['step']}` | `{cmd['command_kind']}` | `{cmd['exit_code']}` | "
            f"{cmd['duration_ms']} | `{cmd['ok']}` | {cmd['summary']} |"
        )
    usage = report.get("usage")
    if (
        report.get("outcome") == Stage0AOutcome.COLLECTED.value
        and isinstance(usage, dict)
        and usage.get("valid_usage_reply")
        and usage.get("evidence_review_summary")
    ):
        summary = usage["evidence_review_summary"]
        lines.extend(
            [
                "",
                "## Candidate Subscription Evidence (For Independent Review)",
                "",
                f"- **Active status established:** `{summary['active_status_established']}` (Stage 0A never declares a candidate active)",
                f"- **Review status:** `{summary['review_status']}`",
                f"- **Candidate count:** `{summary['candidate_count']}` (`account_info`: `{summary['account_info_candidate_count']}`, `offer`/`quota_group`: `{summary['offer_or_quota_candidate_count']}`, `unknown_path`: `{summary['unknown_path_candidate_count']}`)",
                f"- **Note:** {summary['note']}",
            ]
        )
        candidates = usage.get("candidate_plan_fields") or []
        if candidates:
            lines.extend(
                [
                    "",
                    "| Path | Type | Value | Context | Active Status | Status Indicators |",
                    "|---|---|---|---|---|---|",
                ]
            )
            for cf in candidates:
                val_repr = str(cf.get("value", "unrecognised"))
                nested = cf.get("nested_public_values")
                if nested:
                    val_repr = f"{val_repr} ({', '.join(nested)})"
                inds = cf.get("status_indicators") or []
                if inds:
                    ind_parts = []
                    for ind in inds:
                        if "bool_value" in ind:
                            ind_parts.append(
                                f"`{ind['path']}` (`bool={str(ind['bool_value']).lower()}`)"
                            )
                        else:
                            ind_parts.append(f"`{ind['path']}` (`{ind['type']}`)")
                    ind_repr = ", ".join(ind_parts)
                else:
                    ind_repr = "none"
                lines.append(
                    f"| `{cf['path']}` | `{cf['type']}` | `{val_repr}` | "
                    f"`{cf['context']}` | `{cf['active_status']}` | {ind_repr} |"
                )
    if report.get("attestations_and_limits"):
        lines.extend(["", "## Attestations & Limits", ""])
        for item in report["attestations_and_limits"]:
            lines.append(f"- {item}")
    if report["stop_reasons"]:
        lines.extend(["", "## Stop Reasons", ""])
        for reason in report["stop_reasons"]:
            lines.append(f"- {reason}")
    lines.append("")
    return "\n".join(lines)


def build_draft_manifest_template() -> dict[str, Any]:
    """Print a DRAFT manifest with current repo/tool/adapter/settings hashes and PENDING VM fields."""
    _, s_bytes, s_sha = settings_payload_bytes()
    return {
        "status": "DRAFT_NOT_APPROVED_TO_RUN",
        "approval_id": "PENDING",
        "approver": "PENDING",
        "approved_date": "PENDING",
        "expected_git_sha": current_git_sha(),
        "expected_tool_sha256": sha256_file(Path(__file__)),
        "expected_adapter_sha256": sha256_file(Path(antigravity.__file__)),
        "expected_agy_version": "PENDING",
        "expected_agy_path": "PENDING",
        "expected_agy_sha256": "PENDING",
        "expected_agy_target_sha256": None,
        "expected_settings_bytes": s_bytes,
        "expected_settings_sha256": s_sha,
        "model_calls_allowed": 0,
        "process_starts_allowed": MAX_PROCESS_STARTS,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Standalone KnowQuarry Antigravity Stage 0A non-inference diagnostics (XIA-118)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "draft-manifest",
        help="Print a DRAFT Stage 0A manifest template with current repo hashes and PENDING VM fields (0 CLI calls).",
    )

    p_run = sub.add_parser(
        "run",
        help="Execute the separately approved 4-diagnostic Stage 0A run in a disposable VM (0 model calls).",
    )
    p_run.add_argument("--manifest", type=Path, required=True)
    p_run.add_argument("--report-dir", type=Path, required=True)
    p_run.add_argument(
        "--i-confirm-disposable-vm",
        action="store_true",
        help="Required confirmation that this runs inside an isolated disposable VM with no shared folders.",
    )

    args = parser.parse_args(argv)

    if args.command == "draft-manifest":
        print(json.dumps(build_draft_manifest_template(), indent=2))
        return 0

    if args.command == "run":
        if not args.i_confirm_disposable_vm:
            print(
                "Refusing to run Stage 0A without --i-confirm-disposable-vm. "
                "Zero CLI commands were started.",
                file=sys.stderr,
            )
            return 2
        try:
            manifest_raw = args.manifest.read_bytes()
            manifest_sha = hashlib.sha256(manifest_raw).hexdigest()
            manifest = Stage0AManifest.from_dict(
                json.loads(manifest_raw.decode("utf-8"))
            )
        except (
            OSError,
            UnicodeError,
            ValueError,
            TypeError,
            Stage0AInterlockError,
        ) as exc:
            args.report_dir.mkdir(parents=True, exist_ok=True)
            safe_reason = (
                sanitize_report_text(str(exc))
                if isinstance(exc, Stage0AInterlockError)
                else f"Invalid or unreadable manifest ({type(exc).__name__})."
            )
            fallback = {
                "schema_version": 1,
                "issue": "XIA-118",
                "stage": "stage0a",
                "outcome": Stage0AOutcome.INCOMPLETE.value,
                "does_not_prove_isolation": True,
                "does_not_authorize_stage0b": True,
                "timestamp_utc": datetime.now(UTC).isoformat(),
                "attestations_and_limits": list(ATTESTATIONS_AND_LIMITS),
                "stop_reasons": [safe_reason],
            }
            _write_private_file(
                args.report_dir / "stage0a-report.json",
                (json.dumps(fallback, indent=2, sort_keys=True) + "\n").encode("utf-8"),
                mode=0o600,
            )
            _write_private_file(
                args.report_dir / "stage0a-report.md",
                (
                    "# Antigravity Stage 0A Diagnostic Report — INCOMPLETE\n\n"
                    f"- **Stop reason:** {safe_reason}\n"
                ).encode(),
                mode=0o600,
            )
            print(json.dumps({"outcome": Stage0AOutcome.INCOMPLETE.value}, indent=2))
            return 2

        runner = Stage0ARunner(
            manifest=manifest,
            report_dir=args.report_dir,
            manifest_sha256=manifest_sha,
        )
        report = runner.run()
        print(
            json.dumps(
                {
                    "outcome": report["outcome"],
                    "report_json": str(args.report_dir / "stage0a-report.json"),
                    "report_md": str(args.report_dir / "stage0a-report.md"),
                    "process_starts_used": report["provenance"]["process_starts_used"],
                },
                indent=2,
            )
        )
        return 0 if report["outcome"] == Stage0AOutcome.COLLECTED.value else 2

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
