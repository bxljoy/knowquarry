"""YouTube subtitles through the user's own yt-dlp executable (ADR 0006, 2026-12-17).

KnowQuarry never imports, bundles or installs yt-dlp. It runs the executable found on
PATH with external configuration, plugins, cookies and remote components disabled, asks
only for subtitles, and reads yt-dlp's structured JSON. Human console text is read only
to classify a failure. Nothing here retries a refusal or works around an access control.
"""

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from itertools import zip_longest
from urllib.parse import parse_qs, urlsplit

from . import archive
from .archive import Failure, bounded
from .runtime import (
    ErrorCode,
    RunDiagnostics,
    RuntimeFailure,
    exclusive_run,
    run_process,
    task_directory,
)

LABEL = "yt-dlp"
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
PATH_PREFIXES = ("/shorts/", "/live/", "/embed/", "/v/")
INFO_LIMIT = 32_000_000  # -J output lists every caption language and format.
SUBTITLE_LIMIT = 2_000_000  # The archive's own input bound.
LOG_LIMIT = 1_000_000  # stdout while writing a subtitle: progress lines only.
STDERR_LIMIT = 65_536
EXTRACT_TIMEOUT = 180
DOWNLOAD_TIMEOUT = 120
PROBE_TIMEOUT = 30
STALE_DAYS = 90  # yt-dlp warns about its own updates at the same age.
DENO_MINIMUM = (2, 3, 0)
NODE_MINIMUM = (22, 0, 0)
INSTALL_HINT = (
    "Install yt-dlp yourself with its default extras, for example "
    "`uv tool install 'yt-dlp[default]'`, `pipx install 'yt-dlp[default]'`, "
    "`brew install yt-dlp` or an official release executable. KnowQuarry never installs it."
)
UPGRADE_HINT = (
    "Update yt-dlp the way you installed it, for example `uv tool upgrade yt-dlp`, "
    "`pipx upgrade yt-dlp`, `brew upgrade yt-dlp` or `yt-dlp -U`."
)
RUNTIME_HINT = (
    "Install deno 2.3 or later, or Node.js 22 or later. KnowQuarry uses a compatible "
    "Node.js automatically when deno is absent."
)
EJS_HINT = (
    "Install yt-dlp with its default extras (`yt-dlp[default]`) or use an official "
    "executable, which bundle yt-dlp-ejs. KnowQuarry doesn't let yt-dlp download it."
)
# Every invocation: no external config, plugins, cookies, remote code or cache, and paced
# requests. A failing option here means the installed yt-dlp is too old.
BASE_OPTIONS = [
    "--ignore-config",
    "--no-plugin-dirs",
    "--no-remote-components",
    "--no-cookies",
    "--no-cookies-from-browser",
    "--no-cache-dir",
    "--no-update",
    "--no-mark-watched",
    "--no-playlist",
    "--no-progress",
    "--color",
    "never",
    "--socket-timeout",
    "20",
    "--retries",
    "2",
    "--extractor-retries",
    "1",
    "--sleep-requests",
    "1",
    "--sleep-subtitles",
    "3",
    "--skip-download",
    "--ignore-no-formats-error",
]
# Collection must stop rather than let yt-dlp retry a refused request.
NO_RETRIES = ("--retries", "0", "--extractor-retries", "0", "--fragment-retries", "0")
CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")
STOP_CODES = frozenset(
    ("bot_check", "rate_limited", "access_denied", "login_required", "unavailable")
)

ENVIRONMENT = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "SSL_CERT_FILE", "SSL_CERT_DIR")


class Code(StrEnum):
    TOOL_MISSING = "tool_missing"
    TOOL_OUTDATED = "tool_outdated"
    INVALID_URL = "invalid_url"
    BUSY = "busy"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    BOT_CHECK = "bot_check"
    RATE_LIMITED = "rate_limited"
    ACCESS_DENIED = "access_denied"
    LOGIN_REQUIRED = "login_required"
    UNAVAILABLE = "unavailable"
    NOT_READY = "not_ready"
    NO_SUBTITLES = "no_subtitles"
    NETWORK = "network"
    EXTRACTION_FAILED = "extraction_failed"
    INVALID_SUBTITLE = "invalid_subtitle"


class AcquisitionError(Failure):
    def __init__(self, code: Code, message: str):
        self.code = code
        super().__init__(f"YouTube [{code}] {message}")


# Ordered: the first match wins. Patterns cover yt-dlp's English error text.
CLASSIFIERS = [
    (
        re.compile(r"no such option|unrecognized arguments", re.IGNORECASE),
        Code.TOOL_OUTDATED,
        "The installed yt-dlp doesn't support a required option. " + UPGRADE_HINT,
    ),
    (
        re.compile(r"confirm you.?re not a bot", re.IGNORECASE),
        Code.BOT_CHECK,
        (
            "YouTube asked to confirm this isn't a bot. KnowQuarry stopped and won't retry, "
            "sign in or use cookies. Try again later from your usual home connection."
        ),
    ),
    (
        re.compile(r"HTTP Error 429|Too Many Requests", re.IGNORECASE),
        Code.RATE_LIMITED,
        (
            "YouTube is rate-limiting this connection (HTTP 429). KnowQuarry stopped and won't "
            "retry. Wait before trying again."
        ),
    ),
    (
        re.compile(
            r"Sign in to confirm your age|age.restricted|inappropriate for some users|"
            r"Private video|members.only|Join this channel|requires payment|"
            r"Premium members|This video is private",
            re.IGNORECASE,
        ),
        Code.LOGIN_REQUIRED,
        (
            "This video needs a signed-in account (private, members-only or age-restricted). "
            "KnowQuarry doesn't sign in or use cookies, so it can't acquire it."
        ),
    ),
    (
        re.compile(
            r"This live event will begin|Premieres in|"
            r"is currently live|Waiting for scheduled",
            re.IGNORECASE,
        ),
        Code.NOT_READY,
        "This is an upcoming or ongoing live stream. Try again after it has ended.",
    ),
    (
        re.compile(r"HTTP Error 403|Forbidden", re.IGNORECASE),
        Code.ACCESS_DENIED,
        (
            "YouTube refused the request (HTTP 403). KnowQuarry stopped and won't work around it. "
            "Updating yt-dlp sometimes helps."
        ),
    ),
    (
        re.compile(
            r"Video unavailable|has been removed|not available in your country|"
            r"blocked it in your country|account associated with this video has been terminated",
            re.IGNORECASE,
        ),
        Code.UNAVAILABLE,
        "YouTube says this video is unavailable.",
    ),
    (
        re.compile(
            r"Unsupported URL|Incomplete YouTube ID|is not a valid URL", re.IGNORECASE
        ),
        Code.INVALID_URL,
        "yt-dlp didn't recognise this as a YouTube video.",
    ),
    (
        re.compile(
            r"Failed to resolve|getaddrinfo|Name or service not known|nodename nor servname|"
            r"Network is unreachable|Connection refused|Connection reset|timed out|"
            r"Temporary failure in name resolution|SSL",
            re.IGNORECASE,
        ),
        Code.NETWORK,
        "yt-dlp couldn't reach YouTube. Check the network connection and try again.",
    ),
]


@dataclass(frozen=True)
class Runtime:
    name: str
    path: str | None
    version: str | None
    supported: bool


@dataclass(frozen=True)
class Tooling:
    """What `doctor` and the wizard report, and what acquisition needs."""

    executable: str | None = None
    version: str | None = None
    age_days: int | None = None
    accepts_options: bool | None = None
    ejs: str | None = None  # yt-dlp-ejs version, as yt-dlp reports it
    runtimes: tuple = ()
    detected_runtimes: tuple = ()  # what yt-dlp itself enabled, from its debug header
    runtime_options: tuple = ()

    @property
    def installed(self):
        return self.executable is not None

    @property
    def runtime(self):
        return next((r for r in self.runtimes if r.supported), None)

    def as_dict(self):
        return {
            "yt_dlp": self.version if self.installed else None,
            "yt_dlp_age_days": self.age_days,
            "options_supported": self.accepts_options,
            "ejs": self.ejs,
            "js_runtime": (
                f"{self.runtime.name} {self.runtime.version}" if self.runtime else None
            ),
            "ready": self.installed and self.accepts_options is True,
            "next_step": (
                None
                if self.installed and self.accepts_options is True
                else "uv tool install 'yt-dlp[default]'"
                if not self.installed
                else UPGRADE_HINT
            ),
        }


DEFAULT_LANGUAGE = "en"


@dataclass(frozen=True)
class Request:
    url: str
    language: str | None = DEFAULT_LANGUAGE


@dataclass(frozen=True)
class Track:
    key: str  # yt-dlp's language key, e.g. en or en-orig
    language: str
    kind: str  # manual or auto
    name: str | None


def video_id(text):
    """A YouTube video ID from a watch, short, live or embed URL, or a bare ID."""
    text = (text or "").strip()
    if VIDEO_ID.fullmatch(text):
        return text
    try:
        parts = urlsplit(text if "://" in text else "https://" + text)
    except ValueError:
        parts = None
    if parts is None or parts.scheme not in ("http", "https") or parts.port:
        raise AcquisitionError(Code.INVALID_URL, "Enter a YouTube video URL or ID.")
    host = (parts.hostname or "").lower()
    candidate = None
    if host == "youtu.be":
        candidate = parts.path[1:]
    elif host in HOSTS:
        if parts.path == "/watch":
            candidate = (parse_qs(parts.query).get("v") or [None])[0]
        else:
            for prefix in PATH_PREFIXES:
                if parts.path.startswith(prefix):
                    candidate = parts.path[len(prefix) :].split("/")[0]
    if candidate is None or not VIDEO_ID.fullmatch(candidate):
        raise AcquisitionError(
            Code.INVALID_URL,
            "Enter a single YouTube video URL (watch, youtu.be, shorts or live) or its ID.",
        )
    return candidate


def channel_url(text):
    """Accept handles or YouTube channel URLs; construct the only destination we invoke."""
    value = (text or "").strip()
    if CHANNEL_ID.fullmatch(value):
        value = f"https://www.youtube.com/channel/{value}"
    elif value.startswith("@"):
        value = f"https://www.youtube.com/{value}"
    try:
        url = urlsplit(value)
        path = url.path.rstrip("/")
        parts = path.split("/")[1:]
        if (
            url.scheme in ("http", "https")
            and url.hostname in HOSTS
            and not url.port
            and url.username is None
            and not url.query
            and not url.fragment
        ):
            if (
                len(parts) == 2
                and parts[-1] in ("videos", "shorts", "streams", "featured")
                and parts[0].startswith("@")
            ):
                parts.pop()
            if len(parts) == 3 and parts[-1] in (
                "videos",
                "shorts",
                "streams",
                "featured",
            ):
                parts.pop()
            if len(parts) == 1 and re.fullmatch(r"@[\w.-]{1,60}", parts[0]):
                return f"https://www.youtube.com/{parts[0].lower()}"
            if (
                len(parts) == 2
                and parts[0] == "channel"
                and CHANNEL_ID.fullmatch(parts[1])
            ):
                return f"https://www.youtube.com/channel/{parts[1]}"
    except ValueError:
        pass
    raise AcquisitionError(
        Code.INVALID_URL, "Enter a YouTube channel URL, handle, or channel ID."
    )


def watch_url(vid):
    return f"https://www.youtube.com/watch?v={vid}"


def environment(home):
    """Only what yt-dlp needs: no proxies, credentials or yt-dlp settings from the user."""
    env = {name: os.environ[name] for name in ENVIRONMENT if name in os.environ}
    env.update(
        HOME=str(home),
        TMPDIR=str(home.parent / "tmp"),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_CACHE_HOME=str(home / ".cache"),
        PYTHONNOUSERSITE="1",
    )
    return env


def _first_line(argv, env, cwd, timeout=PROBE_TIMEOUT):
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            check=False,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    lines = result.stdout[:400].decode(errors="replace").strip().splitlines()
    return result, (lines[0].strip() if lines else None)


def _semver(text):
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(map(int, match.groups())) if match else None


def _runtimes(env, cwd):
    found = []
    for name, minimum in (("deno", DENO_MINIMUM), ("node", NODE_MINIMUM)):
        path = shutil.which(name, path=env.get("PATH"))
        if path is None:
            continue
        path = os.path.abspath(path)
        _, line = _first_line([path, "--version"], env, cwd)
        version = _semver(line)
        found.append(
            Runtime(
                name,
                path,
                ".".join(map(str, version)) if version else None,
                version is not None and version >= minimum,
            )
        )
    return tuple(found)


def runtime_options(runtimes):
    """yt-dlp enables only deno by default; enable a compatible Node.js otherwise."""
    chosen = next((r for r in runtimes if r.supported), None)
    if chosen is None or chosen.name == "deno":
        return ()
    return ("--js-runtimes", f"node:{chosen.path}")


def age_days(version, today=None):
    match = re.match(r"(\d{4})\.(\d{2})\.(\d{2})", version or "")
    if not match:
        return None
    try:
        released = date(*map(int, match.groups()))
    except ValueError:
        return None
    return ((today or datetime.now(UTC).date()) - released).days


def parse_header(text):
    """yt-dlp's offline `-v` header: EJS version and the JS runtimes it enabled."""
    ejs, runtimes = None, ()
    for line in text.splitlines():
        if line.startswith("[debug] Optional libraries:"):
            match = re.search(r"yt_dlp_ejs-([0-9][\w.]*)", line)
            ejs = match.group(1) if match else None
        elif line.startswith("[debug] JS runtimes:"):
            value = line.split(":", 1)[1].strip()
            runtimes = () if value in ("", "none") else tuple(value.split(", "))
    return ejs, runtimes


def detect():
    """Read-only facts about yt-dlp and its JavaScript runtime. Makes no network request."""
    with task_directory("knowquarry-ytdlp-") as root:
        env = environment(root / "home")
        work = root / "work"
        runtimes = _runtimes(env, work)
        options = runtime_options(runtimes)
        executable = shutil.which("yt-dlp", path=env.get("PATH"))
        if executable is None:
            return Tooling(runtimes=runtimes, runtime_options=options)
        executable = os.path.abspath(executable)
        _, version = _first_line([executable, "--version"], env, work)
        # With no URL, yt-dlp prints its debug header and exits 2 before any request.
        result, _ = _first_line(
            [executable, *BASE_OPTIONS, *options, "--verbose"], env, work
        )
        header = result.stderr.decode(errors="replace") if result else ""
        accepts = (
            None
            if result is None
            else not re.search(
                r"no such option|unrecognized arguments", header, re.IGNORECASE
            )
        )
        ejs, detected = parse_header(header)
        return Tooling(
            executable=executable,
            version=version
            if version and re.fullmatch(r"[\w.@+-]{1,40}", version)
            else None,
            age_days=age_days(version),
            accepts_options=accepts,
            ejs=ejs,
            runtimes=runtimes,
            detected_runtimes=detected,
            runtime_options=options,
        )


def checks(tooling):
    """(name, status, detail, hint) rows for doctor, the wizard and the dashboard."""
    rows = []
    if not tooling.installed:
        rows.append(("yt-dlp (optional)", "info", "Not found on PATH", INSTALL_HINT))
        return rows
    if tooling.accepts_options is False:
        rows.append(
            (
                "yt-dlp",
                "warning",
                f"{tooling.version or 'unknown version'}, too old",
                UPGRADE_HINT,
            )
        )
    elif tooling.age_days is not None and tooling.age_days > STALE_DAYS:
        rows.append(
            (
                "yt-dlp",
                "warning",
                f"{tooling.version}, {tooling.age_days} days old",
                "YouTube changes often break older releases. " + UPGRADE_HINT,
            )
        )
    else:
        rows.append(("yt-dlp", "ok", tooling.version or "installed", ""))
    runtime = tooling.runtime
    if runtime is None:
        found = ", ".join(f"{r.name} {r.version or '?'}" for r in tooling.runtimes)
        rows.append(
            (
                "JavaScript runtime",
                "warning",
                f"None compatible{f' ({found})' if found else ''}",
                RUNTIME_HINT,
            )
        )
    elif tooling.accepts_options and not tooling.detected_runtimes:
        rows.append(
            (
                "JavaScript runtime",
                "warning",
                f"{runtime.name} {runtime.version} found, but yt-dlp didn't enable it",
                RUNTIME_HINT,
            )
        )
    else:
        rows.append(
            ("JavaScript runtime", "ok", f"{runtime.name} {runtime.version}", "")
        )
    if tooling.ejs:
        rows.append(("yt-dlp EJS", "ok", tooling.ejs, ""))
    else:
        rows.append(("yt-dlp EJS", "warning", "Not reported by yt-dlp", EJS_HINT))
    return rows


def classify(stderr, fallback=Code.EXTRACTION_FAILED):
    text = stderr.decode(errors="replace") if isinstance(stderr, bytes) else stderr
    for pattern, code, message in CLASSIFIERS:
        if pattern.search(text):
            return AcquisitionError(code, message)
    detail = next((line for line in text.splitlines() if line.startswith("ERROR:")), "")
    detail = " ".join("".join(c if c.isprintable() else " " for c in detail).split())
    message = {
        Code.EXTRACTION_FAILED: "yt-dlp couldn't read this video. " + UPGRADE_HINT,
        Code.NO_SUBTITLES: "yt-dlp didn't write the requested subtitle file.",
    }[fallback]
    if detail:
        message += f" ({detail[:300]})"
    return AcquisitionError(fallback, message)


def _tracks(entries):
    return {
        key: formats
        for key, formats in (entries or {}).items()
        if isinstance(key, str) and isinstance(formats, list) and key != "live_chat"
    }


def _matches(key, wanted):
    key, wanted = key.lower(), wanted.lower()
    return key == wanted or key.startswith(wanted + "-") or wanted.startswith(key + "-")


def _native_vtt(key, formats):
    """Use only the actual native VTT rendition, not a translated sibling."""
    base = key.removesuffix("-orig")
    if not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", base):
        return []
    native = []
    for entry in formats:
        if (
            not isinstance(entry, dict)
            or entry.get("ext") != "vtt"
            or not isinstance(entry.get("url"), str)
        ):
            continue
        try:
            query = parse_qs(urlsplit(entry["url"]).query, keep_blank_values=True)
        except ValueError:
            continue
        if "tlang" in query or any(
            not _matches(lang, base) for lang in query.get("lang", [])
        ):
            continue
        native.append(entry)
    return native


def _native_tracks(info, field):
    return {
        key: native
        for key, entries in _tracks(info.get(field)).items()
        if (native := _native_vtt(key, entries))
    }


def archive_matches_language(metadata, wanted):
    language = metadata.get("language")
    if not isinstance(language, str) or not language:
        return False
    if wanted is None:
        wanted = (metadata.get("acquisition") or {}).get("original_language")
    return isinstance(wanted, str) and _matches(language, wanted)


def _original_language(info, automatic):
    marked = {
        key.removesuffix("-orig").lower() for key in automatic if key.endswith("-orig")
    }
    native = {key.removesuffix("-orig").lower() for key in automatic}
    spoken = info.get("language")
    if (
        not isinstance(spoken, str)
        or not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", spoken)
        or spoken.lower() in ("und", "mul", "zxx")
    ):
        spoken = None
    candidates = marked or native
    if len(marked) <= 1:
        if spoken and (
            not candidates or any(_matches(tag, spoken) for tag in candidates)
        ):
            return spoken
        if not spoken and len(candidates) == 1:
            return next(iter(candidates))
    raise AcquisitionError(
        Code.NO_SUBTITLES,
        "The original language is unknown or conflicts with the subtitle tracks. Choose an explicit subtitle language.",
    )


def choose_track(info, language=DEFAULT_LANGUAGE):
    """Choose native manual, then native automatic, without cross-language fallback."""
    manual = _native_tracks(info, "subtitles")
    automatic = _native_tracks(info, "automatic_captions")
    wanted = language if language is not None else _original_language(info, automatic)
    for pool, kind in ((manual, "manual"), (automatic, "auto")):
        ranked = sorted(
            pool,
            key=lambda key: (
                key.removesuffix("-orig").lower() != wanted.lower(),
                not key.endswith("-orig"),
                key,
            ),
        )
        for key in ranked:
            base = key.removesuffix("-orig")
            if _matches(base, wanted):
                name = pool[key][0].get("name")
                return Track(
                    key, base, kind, name[:200] if isinstance(name, str) else None
                )
    available = sorted(
        set(manual) | {f"{key.removesuffix('-orig')} (automatic)" for key in automatic}
    )
    raise AcquisitionError(
        Code.NO_SUBTITLES,
        f"No usable native subtitles in {wanted}. Available: {', '.join(available)[:300] or 'none'}.",
    )


def _published(info):
    value = info.get("upload_date")
    if isinstance(value, str) and re.fullmatch(r"\d{8}", value):
        try:
            return date(int(value[:4]), int(value[4:6]), int(value[6:])).isoformat()
        except ValueError:
            return None
    return None


def _text(value, limit=300):
    if not isinstance(value, str):
        return None
    value = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    return value[:limit] or None


def _run(tooling, argv, timeout, limit, cancel, work, env, *, on_start=None):
    if cancel is not None and cancel.is_set():
        raise AcquisitionError(
            Code.CANCELLED, "Canceled. Nothing was saved for this video."
        )
    if on_start:
        on_start()
    record = RunDiagnostics(stderr_limit=STDERR_LIMIT)
    try:
        output = run_process(
            LABEL,
            argv,
            b"",
            timeout,
            env,
            work,
            b"",
            record,
            limit=limit,
            cancel=cancel,
        )
    except RuntimeFailure as exc:
        code = {
            ErrorCode.TIMEOUT: (
                Code.TIMEOUT,
                "yt-dlp didn't finish in time. Nothing was saved.",
            ),
            ErrorCode.CANCELLED: (Code.CANCELLED, "Canceled. Nothing was saved."),
            ErrorCode.START_FAILED: (
                Code.TOOL_MISSING,
                "Couldn't start yt-dlp. " + INSTALL_HINT,
            ),
            ErrorCode.OUTPUT_LIMIT: (
                Code.EXTRACTION_FAILED,
                "yt-dlp's video information exceeded the local size limit.",
            ),
        }.get(exc.code, (Code.EXTRACTION_FAILED, "yt-dlp failed."))
        raise AcquisitionError(*code) from None
    return record.exit_code, output, record.stderr


def extract(tooling, url, work, env, cancel=None, *, collecting=False, on_start=None):
    """Video information as JSON. No media, no subtitle download yet."""
    exit_code, output, stderr = _run(
        tooling,
        [
            tooling.executable,
            *BASE_OPTIONS,
            *tooling.runtime_options,
            *(NO_RETRIES if collecting else ()),
            "--dump-single-json",
            "--",
            url,
        ],
        EXTRACT_TIMEOUT,
        INFO_LIMIT,
        cancel,
        work,
        env,
        on_start=on_start,
    )
    if collecting:
        check_collection_stop(stderr)
    if exit_code != 0 or not output.strip():
        raise classify(stderr)
    try:
        info = json.loads(output)
    except ValueError:
        raise AcquisitionError(
            Code.EXTRACTION_FAILED, "yt-dlp returned invalid JSON."
        ) from None
    if not isinstance(info, dict):
        raise AcquisitionError(
            Code.EXTRACTION_FAILED, "yt-dlp returned unexpected JSON."
        )
    return info, output


def download(
    tooling,
    info_path,
    track,
    work,
    env,
    cancel=None,
    *,
    collecting=False,
    on_start=None,
):
    """Write one subtitle file from the saved information. Media is never requested."""
    exit_code, _, stderr = _run(
        tooling,
        [
            tooling.executable,
            *BASE_OPTIONS,
            *tooling.runtime_options,
            *(NO_RETRIES if collecting else ()),
            "--load-info-json",
            str(info_path),
            "--write-subs" if track.kind == "manual" else "--write-auto-subs",
            "--no-write-auto-subs" if track.kind == "manual" else "--no-write-subs",
            "--sub-langs",
            re.escape(track.key),
            "--sub-format",
            "vtt",
            "--paths",
            str(work),
            "--output",
            "subtitle.%(ext)s",
        ],
        DOWNLOAD_TIMEOUT,
        LOG_LIMIT,
        cancel,
        work,
        env,
        on_start=on_start,
    )
    if collecting:
        check_collection_stop(stderr)
    files = sorted(work.glob("subtitle.*.vtt"))
    if exit_code != 0 or len(files) != 1:
        raise classify(stderr, Code.NO_SUBTITLES)
    try:
        return bounded(files[0], SUBTITLE_LIMIT)
    except Failure:
        raise AcquisitionError(
            Code.INVALID_SUBTITLE,
            "The subtitle file is missing, irregular or larger than 2 MB. Nothing was saved.",
        ) from None


def subtitle_language(language):
    language = (language or "").strip() or None
    if language and language.lower() == "original":
        return None
    if language is not None and not re.fullmatch(
        r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", language
    ):
        raise AcquisitionError(
            Code.INVALID_URL, "Enter a language tag such as en or pt-BR."
        )
    return language


def require_tooling(tooling=None):
    tooling = tooling or detect()
    if not tooling.installed:
        raise AcquisitionError(
            Code.TOOL_MISSING, "yt-dlp isn't installed. " + INSTALL_HINT
        )
    if tooling.accepts_options is False:
        raise AcquisitionError(
            Code.TOOL_OUTDATED,
            "The installed yt-dlp doesn't support a required option. " + UPGRADE_HINT,
        )
    return tooling


def check_collection_stop(stderr):
    error = classify(stderr)
    if error.code in STOP_CODES:
        raise error


def acquire(root, request: Request, tooling=None, cancel=None, now=None):
    """Fetch one video's subtitles with yt-dlp and archive the original bytes."""
    vid = video_id(request.url)
    language = subtitle_language(request.language)
    tooling = require_tooling(tooling)
    try:
        with exclusive_run(
            root,
            LABEL,
            ".acquisition.lock",
            "Another YouTube acquisition is running in this workspace.",
        ):
            return _acquire(root, vid, language, tooling, cancel, now)
    except RuntimeFailure as exc:  # Only the lock raises this; _run converts the rest.
        raise AcquisitionError(Code.BUSY, str(exc).split("] ", 1)[-1]) from None


def _acquire(
    root, vid, language, tooling, cancel, now, *, filter_video=None, on_request=None
):
    url = watch_url(vid)
    with task_directory("knowquarry-ytdlp-") as task:
        env = environment(task / "home")
        work = task / "work"
        collecting = filter_video is not None
        info, _ = extract(
            tooling,
            url,
            work,
            env,
            cancel,
            collecting=collecting,
            on_start=(lambda: on_request("checked")) if on_request else None,
        )
        if info.get("id") != vid or info.get("_type", "video") != "video":
            raise AcquisitionError(
                Code.EXTRACTION_FAILED,
                "yt-dlp returned information for a different item.",
            )
        if collecting:
            language = filter_video(info)
            if isinstance(language, tuple):
                return language
            language = subtitle_language(language)
        if info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
            raise AcquisitionError(
                Code.NOT_READY,
                "This live stream is upcoming, ongoing or still processing. Try again later.",
            )
        track = choose_track(info, language)
        try:
            original = _original_language(
                info, _native_tracks(info, "automatic_captions")
            )
        except AcquisitionError:
            original = None
        field = "subtitles" if track.kind == "manual" else "automatic_captions"
        native = _native_vtt(track.key, info[field][track.key])
        info.pop("requested_subtitles", None)
        info["subtitles"] = {}
        info["automatic_captions"] = {}
        info[field] = {track.key: native}
        info_path = task / "info.json"
        info_path.write_text(json.dumps(info), encoding="utf-8")
        raw = download(
            tooling,
            info_path,
            track,
            work,
            env,
            cancel,
            collecting=collecting,
            on_start=(lambda: on_request("subtitle_requests")) if on_request else None,
        )
    published = _published(info)
    fields = {
        "origin": url,
        "format": ".vtt",
        "title": _text(info.get("title")) or f"YouTube {vid}",
        "language": track.language,
        "caption_type": track.kind,
        "normalizer": (
            archive.YOUTUBE_VTT if track.kind == "manual" else archive.YOUTUBE_ASR_VTT
        ),
        "video": {
            "provider": "youtube",
            "id": vid,
            "url": url,
            "channel": _text(info.get("channel") or info.get("uploader")),
            "channel_id": _text(info.get("channel_id"), 64),
            "published_on": published,
            "date_provenance": "exact" if published else "unknown",
            "date_source": "yt-dlp upload_date" if published else None,
        },
        "acquisition": {
            "tool": "yt-dlp",
            "tool_version": tooling.version,
            "track": track.key,
            "original_language": original,
            "track_name": _text(track.name, 200),
            "subtitle_format": "vtt",
            "acquired_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
        },
    }
    key = archive.digest(raw)
    folder = archive.inside(root, "sources", "local", key)
    if folder.exists():
        # Same bytes as an earlier import or acquisition: keep that record unchanged.
        meta, _ = archive.load(root, "local:" + key)
        if not isinstance(meta.get("language"), str) or not _matches(
            meta["language"], track.language
        ):
            raise AcquisitionError(
                Code.INVALID_SUBTITLE,
                "These subtitle bytes already belong to an archive with a different or unknown language. The existing archive was kept unchanged.",
            )
        return _outcome(folder, meta, already=True)
    try:
        archive.artifacts(raw, {**fields, "source_id": "", "raw_sha256": key})
    except (Failure, ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise AcquisitionError(
            Code.INVALID_SUBTITLE,
            "The subtitle file couldn't be parsed. Nothing was saved.",
        ) from None
    stored = archive.store(root, raw, fields)
    meta, _ = archive.load(root, stored["source_id"])
    return _outcome(folder, meta, already=False)


def _outcome(folder, meta, already):
    return {
        "directory": str(folder),
        "source_id": meta["source_id"],
        "title": meta["title"],
        "caption_type": meta["caption_type"],
        "language": meta.get("language"),
        "already_archived": already,
    }


def list_uploads(tooling, url, limit, cancel=None, *, skip_shorts=False):
    """Flat metadata only; channel tabs may be nested. Never trust an entry as a URL to fetch.

    With skip_shorts, recognized Shorts are left out before the distinct-video limit applies.
    """
    url = channel_url(url)
    with task_directory("knowquarry-channel-") as task:
        # Unlike acquisition, enumerate the channel's uploads instead of one watch URL.
        options = [option for option in BASE_OPTIONS if option != "--no-playlist"]
        code, raw, stderr = _run(
            tooling,
            [
                tooling.executable,
                *options,
                *tooling.runtime_options,
                *NO_RETRIES,
                "--yes-playlist",
                "--flat-playlist",
                "--extractor-args",
                "youtubetab:approximate_date",
                "--abort-on-error",
                "--playlist-end",
                str(limit + 1),
                "--dump-single-json",
                "--",
                url,
            ],
            EXTRACT_TIMEOUT,
            INFO_LIMIT,
            cancel,
            task / "work",
            environment(task / "home"),
        )
    check_collection_stop(stderr)
    if code != 0 or not raw.strip():
        raise classify(stderr)
    try:
        info = json.loads(raw)
        owner = next(
            (
                value
                for value in (info.get("channel_id"), info.get("id"))
                if isinstance(value, str) and CHANNEL_ID.fullmatch(value)
            ),
            None,
        )
        if owner is None or not isinstance(info.get("entries"), list):
            raise ValueError
    except (ValueError, AttributeError):
        raise AcquisitionError(
            Code.EXTRACTION_FAILED,
            "Could not verify the uploads listing and channel identity.",
        ) from None
    entries = {}
    complete = True

    def tab_order(playlist):
        nonlocal complete
        items = playlist["entries"]
        reported = playlist.get("playlist_count")
        if len(items) > limit or (type(reported) is int and reported > len(items)):
            complete = False
        # A channel can be one playlist or a container of tab playlists. yt-dlp
        # applies --playlist-end to each child, not as a shared distinct-video cap.
        direct, tabs = [], []
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("entries"), list):
                if item.get("channel_id") not in (None, owner):
                    complete = False
                    continue
                tabs.append(tab_order(item))
            else:
                direct.append(item)
        if direct:
            if len(direct) > limit:
                # The extra entry is a truncation sentinel, never a candidate.
                direct = direct[:limit]
            tabs.insert(0, iter(direct))
        for group in zip_longest(*tabs, fillvalue=sentinel):
            yield from (item for item in group if item is not sentinel)

    sentinel = object()
    items = list(tab_order(info))
    # A Short can also appear in another tab with an ordinary watch URL.
    skipped = {
        item["id"]
        for item in items
        if skip_shorts
        and isinstance(item, dict)
        and isinstance(item.get("id"), str)
        and item.get("url") == f"https://www.youtube.com/shorts/{item['id']}"
    }
    for item in items:
        if not isinstance(item, dict):
            complete = False
            continue
        vid = item.get("id")
        if not isinstance(vid, str) or not VIDEO_ID.fullmatch(vid):
            complete = False
            continue
        if item.get("channel_id") not in (None, owner):
            complete = False
            continue
        if vid in skipped:
            continue
        hint = item.get("url")
        # Bare IDs / absent or conflicting fields are not evidence of type.
        kind = (
            "short"
            if hint == f"https://www.youtube.com/shorts/{vid}"
            else "video"
            if hint == watch_url(vid)
            else None
        )
        if len(entries) >= limit and vid not in entries:
            complete = False
            continue
        row = {
            "id": vid,
            "title": _text(item.get("title")) or vid,
            "kind": kind,
            "duration": item.get("duration"),
            "live_status": item.get("live_status"),
            # With approximate_date, timestamp is a hint, never an upload date.
            "approx_timestamp": item.get("timestamp")
            if type(item.get("timestamp")) is int
            else None,
        }
        previous = entries.get(vid, {})
        # Preserve evidence from both tabs when a video appears in more than one.
        merged = row | {
            key: value for key, value in previous.items() if value is not None
        }
        if kind == "short":
            merged["kind"] = kind
        if row.get("live_status") == "was_live":
            merged["live_status"] = "was_live"
        entries[vid] = merged
    # Warnings may indicate a quietly skipped tab/page; don't claim exhaustive coverage.
    if b"WARNING:" in stderr.upper():
        complete = False
    return owner, list(entries.values()), complete


def collect_video(root, vid, tooling, cancel, now, filter_video, *, on_request=None):
    """Validate metadata and then fetch the selected track in the same isolated task.

    The collection operation owns the acquisition lock across discovery and this call.
    """
    return _acquire(
        root,
        video_id(vid),
        None,
        tooling,
        cancel,
        now,
        filter_video=filter_video,
        on_request=on_request,
    )
