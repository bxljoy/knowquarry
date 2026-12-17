"""Offline tests for YouTube subtitle acquisition through a fake yt-dlp executable.

No test contacts YouTube. Subtitle bodies are synthetic.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from hashlib import sha256
from pathlib import Path

import pytest

from knowquarry import archive, services, youtube
from knowquarry.youtube import Code

VID = "AbCdEfGhI_0"
# Resolved before tests narrow PATH to the fake tools.
KNOWQUARRY = shutil.which("knowquarry")
MANUAL = (
    "WEBVTT\nKind: captions\nLanguage: en\n\n"
    "00:00:01.000 --> 00:00:03.500\nManual captions keep <i>their</i> text.\n\n"
    "00:00:03.500 --> 00:00:06.000 align:start\nSecond line\n \nwith a blank line inside.\n"
)
# YouTube's rolling automatic captions: each cue repeats the previous line, and 10 ms
# transitional cues repeat it once more. Inline tags carry word timings.
ASR = (
    "WEBVTT\nKind: captions\nLanguage: en\n\n"
    "00:00:00.000 --> 00:00:02.869 align:start position:0%\n \n"
    "welcome<00:00:00.480><c> to</c><00:00:00.960><c> the</c><00:00:01.200><c> workshop</c>\n\n"
    "00:00:02.869 --> 00:00:02.879 align:start position:0%\nwelcome to the workshop\n \n\n"
    "00:00:02.879 --> 00:00:05.120 align:start position:0%\nwelcome to the workshop\n"
    "today<00:00:03.360><c> we</c><00:00:03.600><c> build</c><00:00:03.900><c> very</c>"
    "<00:00:04.100><c> very</c><00:00:04.400><c> small</c>\n\n"
    "00:00:05.120 --> 00:00:05.130 align:start position:0%\n"
    "today we build very very small\n \n\n"
    "00:00:05.130 --> 00:00:07.000 align:start position:0%\n"
    "today we build very very small\ntools<00:00:05.600><c> &amp;</c><00:00:05.900><c> tests</c>\n"
)
HEADER = (
    "[debug] Command-line config: [...]\n"
    "[debug] yt-dlp version stable@2026.12.12 from yt-dlp/yt-dlp (pip)\n"
    "[debug] Optional libraries: certifi-2026.11.20, yt_dlp_ejs-0.9.0\n"
    "[debug] JS runtimes: {runtimes}\n"
    "Usage: yt-dlp [OPTIONS] URL [URL...]\n\n"
    "yt-dlp: error: You must provide at least one URL.\n"
)
FAKE = r"""#!{python}
import json, re, sys, time
from pathlib import Path

here = Path(__file__).parent
scenario = json.loads((here / "scenario.json").read_text())
argv = sys.argv[1:]
with (here / "calls.jsonl").open("a") as log:
    log.write(json.dumps(argv) + "\n")
if argv == ["--version"]:
    print(scenario.get("version", "2026.12.12"))
    sys.exit(0)
if scenario.get("outdated") and "--no-plugin-dirs" in argv:
    sys.stderr.write("yt-dlp: error: no such option: --no-plugin-dirs\n")
    sys.exit(2)
if "--verbose" in argv:
    sys.stderr.write(scenario["header"])
    sys.exit(2)
time.sleep(scenario.get("sleep", 0))
if "--dump-single-json" in argv:
    if "extract_error" in scenario:
        sys.stderr.write(scenario["extract_error"])
        sys.exit(1)
    print(json.dumps(scenario["info"]))
    sys.exit(0)
if "--load-info-json" in argv:
    if "download_error" in scenario:
        sys.stderr.write(scenario["download_error"])
        sys.exit(1)
    info = json.loads(Path(argv[argv.index("--load-info-json") + 1]).read_text())
    pattern = re.compile(argv[argv.index("--sub-langs") + 1], re.I)
    source = info["subtitles"] if "--write-subs" in argv else info["automatic_captions"]
    out = Path(argv[argv.index("--paths") + 1])
    for key in source:
        if pattern.fullmatch(key):
            (out / f"subtitle.{key}.vtt").write_text(scenario["files"][key], newline="")
    sys.exit(0)
sys.exit(3)
"""


def script(path, body):
    path.write_text(body)
    path.chmod(0o755)


def info(subtitles=None, automatic=None, **extra):
    def tracks(keys, query=""):
        return {
            key: [
                {"ext": "json3", "url": f"https://example.invalid/t?lang={key}{query}"},
                {
                    "ext": "vtt",
                    "url": f"https://example.invalid/t?lang={key}&fmt=vtt{query}",
                    "name": f"{key} name",
                },
            ]
            for key in keys
        }

    auto = tracks(automatic or [])
    # Machine translations carry tlang in their URLs, as YouTube's do.
    auto.update(tracks(["fr", "de"], "&tlang=x"))
    return {
        "id": VID,
        "title": "Synthetic\nlecture",
        "channel": "Example Channel",
        "channel_id": "UC1234567890123456789012",
        "upload_date": "20261210",
        "live_status": "not_live",
        "language": "en",
        "subtitles": {**tracks(subtitles or []), "live_chat": [{"ext": "json"}]},
        "automatic_captions": auto,
        **extra,
    }


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A PATH holding only the fake yt-dlp, a compatible node and a too-old deno."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script(bin_dir / "yt-dlp", FAKE.replace("{python}", sys.executable))
    script(bin_dir / "node", "#!/bin/sh\necho v22.11.0\n")
    script(bin_dir / "deno", "#!/bin/sh\necho 'deno 2.1.0 (stable, release, x86_64)'\n")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:1")

    def configure(**scenario):
        scenario.setdefault("header", HEADER.format(runtimes="node-22.11.0"))
        scenario.setdefault("files", {"en": MANUAL, "en-orig": ASR})
        (bin_dir / "scenario.json").write_text(json.dumps(scenario))
        return bin_dir

    configure(info=info(["en"], ["en-orig", "en"]))
    return configure


def calls(bin_dir):
    path = bin_dir / "calls.jsonl"
    return (
        [json.loads(line) for line in path.read_text().splitlines()]
        if path.exists()
        else []
    )


def workspace(tmp_path):
    root = tmp_path / "ws"
    root.mkdir(exist_ok=True)
    return root.resolve()


@pytest.mark.parametrize(
    "text",
    [
        VID,
        f"https://www.youtube.com/watch?v={VID}&list=PL123&t=30",
        f"youtube.com/watch?v={VID}",
        f"https://m.youtube.com/watch?feature=share&v={VID}",
        f"https://youtu.be/{VID}?si=abc",
        f"https://www.youtube.com/shorts/{VID}",
        f"https://www.youtube.com/live/{VID}?feature=shared",
        f"https://www.youtube.com/embed/{VID}",
    ],
)
def test_video_id_accepts_single_video_forms(text):
    assert youtube.video_id(text) == VID


@pytest.mark.parametrize(
    "text",
    [
        "",
        "https://www.youtube.com/playlist?list=PL123",
        "https://www.youtube.com/@channel/videos",
        f"https://example.com/watch?v={VID}",
        f"https://www.youtube.com.evil.example/watch?v={VID}",
        f"https://www.youtube.com:8080/watch?v={VID}",
        f"ftp://www.youtube.com/watch?v={VID}",
        "https://youtu.be/short",
        "--exec=touch_pwned",
        f"file:///watch?v={VID}",
    ],
)
def test_video_id_rejects_everything_else(text):
    with pytest.raises(youtube.AcquisitionError) as error:
        youtube.video_id(text)
    assert error.value.code == Code.INVALID_URL


def test_track_choice_prefers_manual_then_original_automatic_never_translation():
    pick = youtube.choose_track
    assert pick(info(["en", "es"], ["en-orig", "en"])) == youtube.Track(
        "en", "en", "manual", "en name"
    )
    assert pick(info([], ["en-orig", "en"])).key == "en-orig"
    assert pick(info([], ["en-orig", "en"])).kind == "auto"
    # A regional manual track matches its base language, and vice versa.
    assert pick(info(["en-GB"], []), "en").key == "en-GB"
    assert pick(info(["es"], ["en-orig"]), "es-419").key == "es"
    # Without -orig keys, an automatic track is original only if it isn't translated.
    assert pick(info([], ["ja"], language=None)).key == "ja"
    # The video's own language comes before English.
    assert pick(info(["en", "pt-BR"], [], language="pt")).key == "pt-BR"
    with pytest.raises(youtube.AcquisitionError) as error:
        pick(info([], ["en-orig"]), "fr")  # fr exists only as a translation
    assert error.value.code == Code.NO_SUBTITLES
    assert "en (automatic)" in str(error.value) and "fr," not in str(error.value)
    with pytest.raises(youtube.AcquisitionError, match="no manual or original"):
        pick(info([], []))


def test_youtube_normalizers_keep_words_and_point_to_original_cues():
    rows = archive.segments(ASR.encode(), ".vtt", archive.YOUTUBE_ASR_VTT)
    assert [
        (r["start_ms"], r["end_ms"], r["text"], r["raw_cue_ids"]) for r in rows
    ] == [
        (0, 2869, "welcome to the workshop", ["1"]),
        (2879, 5120, "today we build very very small", ["3"]),
        (5130, 7000, "tools & tests", ["5"]),
    ]
    rows = archive.segments(MANUAL.encode(), ".vtt", archive.YOUTUBE_VTT)
    assert [r["text"] for r in rows] == [
        "Manual captions keep <i>their</i> text.",
        "Second line\nwith a blank line inside.",
    ]
    # The general parser is unchanged and still rejects YouTube's whitespace lines.
    with pytest.raises(archive.Failure):
        archive.segments(ASR.encode(), ".vtt")
    with pytest.raises(archive.Failure, match="normalizer"):
        archive.segments(b"text", ".txt", archive.YOUTUBE_VTT)


def test_acquire_archives_original_subtitles_with_provenance(fake, tmp_path):
    root = workspace(tmp_path)
    moment = youtube.datetime(2026, 12, 17, 9, 30, tzinfo=youtube.UTC)
    result = youtube.acquire(
        root, youtube.Request(f"https://youtu.be/{VID}"), now=moment
    )
    key = sha256(MANUAL.encode()).hexdigest()
    assert result == {
        "directory": str(root / "sources" / "local" / key),
        "source_id": f"local:{key}",
        "title": "Synthetic lecture",
        "caption_type": "manual",
        "language": "en",
        "already_archived": False,
    }
    folder = Path(result["directory"])
    assert (folder / "original.vtt").read_bytes() == MANUAL.encode()
    meta = json.loads((folder / "metadata.json").read_text())
    assert meta["origin"] == f"https://www.youtube.com/watch?v={VID}"
    assert meta["normalizer"] == archive.YOUTUBE_VTT
    assert meta["video"] == {
        "provider": "youtube",
        "id": VID,
        "url": f"https://www.youtube.com/watch?v={VID}",
        "channel": "Example Channel",
        "channel_id": "UC1234567890123456789012",
        "published_on": "2026-12-10",
        "date_provenance": "exact",
        "date_source": "yt-dlp upload_date",
    }
    assert meta["acquisition"] == {
        "tool": "yt-dlp",
        "tool_version": "2026.12.12",
        "track": "en",
        "track_name": "en name",
        "subtitle_format": "vtt",
        "acquired_at": "2026-12-17T09:30:00+00:00",
    }
    # It loads like any archived source and shows up in the Library.
    loaded, rows = archive.load(root, result["source_id"])
    assert loaded == meta and len(rows) == 2
    (source,) = services.list_sources(root)
    assert source.caption_type == "manual" and source.language == "en"
    # A repeat keeps the first record and creates nothing new.
    again = youtube.acquire(root, youtube.Request(VID))
    assert again["already_archived"] and again["source_id"] == result["source_id"]
    assert len(list((root / "sources" / "local").iterdir())) == 1
    assert json.loads((folder / "metadata.json").read_text()) == meta


def test_every_call_is_hardened_and_subtitle_only(fake, tmp_path):
    bin_dir = fake(info=info([], ["en-orig", "en"]))
    result = youtube.acquire(workspace(tmp_path), youtube.Request(VID))
    assert result["caption_type"] == "auto" and result["language"] == "en"
    meta, rows = archive.load(workspace(tmp_path), result["source_id"])
    assert meta["normalizer"] == archive.YOUTUBE_ASR_VTT
    assert meta["acquisition"]["track"] == "en-orig"
    assert [r["text"] for r in rows][-1] == "tools & tests"
    invoked = [argv for argv in calls(bin_dir) if argv != ["--version"]]
    probe, extract, download = invoked
    assert "--verbose" in probe
    assert extract[-2:] == ["--", f"https://www.youtube.com/watch?v={VID}"]
    assert "--write-auto-subs" in download and "--no-write-subs" in download
    assert download[download.index("--sub-langs") + 1] == "en\\-orig"
    for argv in invoked:
        for option in youtube.BASE_OPTIONS:
            assert option in argv
        joined = " ".join(argv)
        for forbidden in (
            "--cookies ",
            "--cookies-from-browser ",
            "--proxy",
            "--username",
            "--password",
            "po_token",
            "--extractor-args",
            "--format",
            "--remote-components ",
            "--plugin-dirs ",
        ):
            assert forbidden not in joined + " "
        assert argv[argv.index("--js-runtimes") + 1].startswith("node:")


def test_environment_drops_proxies_and_user_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:1")
    monkeypatch.setenv("YTDLP_SECRET", "x")
    env = youtube.environment(tmp_path / "home")
    assert "HTTPS_PROXY" not in env and "YTDLP_SECRET" not in env
    assert env["HOME"] == str(tmp_path / "home")


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        (
            {
                "extract_error": "ERROR: [youtube] x: Sign in to confirm you’re not a bot.\n"
            },
            Code.BOT_CHECK,
        ),
        (
            {
                "extract_error": "ERROR: Unable to download: HTTP Error 429: Too Many Requests\n"
            },
            Code.RATE_LIMITED,
        ),
        (
            {"extract_error": "ERROR: [youtube] x: Private video. Sign in\n"},
            Code.LOGIN_REQUIRED,
        ),
        (
            {"extract_error": "ERROR: [youtube] x: Sign in to confirm your age.\n"},
            Code.LOGIN_REQUIRED,
        ),
        (
            {"extract_error": "ERROR: [youtube] x: Video unavailable\n"},
            Code.UNAVAILABLE,
        ),
        (
            {
                "extract_error": "ERROR: [youtube] x: This live event will begin in 3 hours.\n"
            },
            Code.NOT_READY,
        ),
        (
            {
                "extract_error": "ERROR: <urlopen error [Errno 8] nodename nor servname provided>\n"
            },
            Code.NETWORK,
        ),
        (
            {"extract_error": "ERROR: something new went wrong\n"},
            Code.EXTRACTION_FAILED,
        ),
        (
            {
                "download_error": "ERROR: Unable to download video subtitles for 'en': HTTP Error 403: Forbidden\n"
            },
            Code.ACCESS_DENIED,
        ),
        ({"download_error": "WARNING: nothing written\n"}, Code.NO_SUBTITLES),
        ({"info": info([], [])}, Code.NO_SUBTITLES),
        ({"info": info(["en"], [], live_status="is_upcoming")}, Code.NOT_READY),
        ({"info": {**info(["en"], []), "id": "ZZZZZZZZZZZ"}}, Code.EXTRACTION_FAILED),
        (
            {"files": {"en": "WEBVTT\n\n00:00:03.000 --> 00:00:01.000\nbackwards\n"}},
            Code.INVALID_SUBTITLE,
        ),
        ({"files": {"en": "not a subtitle"}}, Code.INVALID_SUBTITLE),
    ],
)
def test_failures_are_classified_and_save_nothing(fake, tmp_path, scenario, code):
    scenario = {"info": info(["en"], ["en-orig"]), **scenario}
    bin_dir = fake(**scenario)
    root = workspace(tmp_path)
    with pytest.raises(youtube.AcquisitionError) as error:
        youtube.acquire(root, youtube.Request(VID))
    assert error.value.code == code, error.value
    assert str(error.value).startswith(f"YouTube [{code}]")
    assert not (root / "sources").exists()
    # A refusal ends the run: nothing is retried.
    assert sum("--dump-single-json" in argv for argv in calls(bin_dir)) <= 1


def test_missing_or_outdated_tool_makes_no_request(fake, tmp_path, monkeypatch):
    bin_dir = fake(info=info(["en"]), outdated=True)
    with pytest.raises(youtube.AcquisitionError) as error:
        youtube.acquire(workspace(tmp_path), youtube.Request(VID))
    assert error.value.code == Code.TOOL_OUTDATED
    assert not any("--dump-single-json" in argv for argv in calls(bin_dir))
    (bin_dir / "yt-dlp").unlink()
    with pytest.raises(youtube.AcquisitionError) as error:
        youtube.acquire(workspace(tmp_path), youtube.Request(VID))
    assert error.value.code == Code.TOOL_MISSING and "never installs" in str(
        error.value
    )


def test_invalid_language_and_concurrent_acquisition(fake, tmp_path):
    root = workspace(tmp_path)
    with pytest.raises(youtube.AcquisitionError, match="language tag"):
        youtube.acquire(root, youtube.Request(VID, "en; rm -rf"))
    with archive.inside(root, ".acquisition.lock").open("a") as lock:
        import fcntl

        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(youtube.AcquisitionError) as error:
            youtube.acquire(root, youtube.Request(VID))
    assert error.value.code == Code.BUSY


def test_timeout_and_cancel_stop_the_process(fake, tmp_path, monkeypatch):
    fake(info=info(["en"]), sleep=30)
    root = workspace(tmp_path)
    monkeypatch.setattr(youtube, "EXTRACT_TIMEOUT", 0.5)
    started = time.monotonic()
    with pytest.raises(youtube.AcquisitionError) as error:
        youtube.acquire(root, youtube.Request(VID))
    assert error.value.code == Code.TIMEOUT and time.monotonic() - started < 10
    monkeypatch.setattr(youtube, "EXTRACT_TIMEOUT", 60)
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    started = time.monotonic()
    with pytest.raises(youtube.AcquisitionError) as error:
        youtube.acquire(root, youtube.Request(VID), cancel=cancel)
    assert error.value.code == Code.CANCELLED and time.monotonic() - started < 10
    assert not (root / "sources").exists()


def test_detection_reports_runtime_ejs_and_age(fake, monkeypatch):
    tooling = youtube.detect()
    assert tooling.version == "2026.12.12" and tooling.ejs == "0.9.0"
    assert tooling.accepts_options is True
    # deno 2.1 is too old, so the compatible Node.js is enabled explicitly.
    assert [r.name for r in tooling.runtimes if r.supported] == ["node"]
    assert tooling.runtime_options[0] == "--js-runtimes"
    assert tooling.runtime_options[1].startswith("node:")
    assert youtube.age_days("2026.12.12", youtube.date(2027, 4, 1)) == 110
    assert youtube.age_days("nightly") is None
    rows = {name: status for name, status, _, _ in youtube.checks(tooling)}
    assert rows == {"yt-dlp": "ok", "JavaScript runtime": "ok", "yt-dlp EJS": "ok"}

    stale = youtube.Tooling(**{**tooling.__dict__, "age_days": 120, "ejs": None})
    rows = {name: (status, hint) for name, status, _, hint in youtube.checks(stale)}
    assert rows["yt-dlp"][0] == "warning" and "upgrade" in rows["yt-dlp"][1]
    assert (
        rows["yt-dlp EJS"][0] == "warning"
        and "yt-dlp[default]" in rows["yt-dlp EJS"][1]
    )

    bare = youtube.Tooling(executable="/x", version="2026.12.12", accepts_options=True)
    (_, (_, status, _detail, hint), _) = youtube.checks(bare)
    assert status == "warning" and "Node.js 22" in hint
    (row,) = youtube.checks(youtube.Tooling())
    assert row[:2] == ("yt-dlp (optional)", "info") and "uv tool install" in row[3]


def test_deno_is_used_by_default_when_compatible(fake, tmp_path):
    bin_dir = fake(info=info(["en"]), header=HEADER.format(runtimes="deno-2.5.0"))
    script(bin_dir / "deno", "#!/bin/sh\necho 'deno 2.5.0 (stable, release, x86_64)'\n")
    tooling = youtube.detect()
    assert tooling.runtime.name == "deno" and tooling.runtime_options == ()


def test_cli_acquire_and_doctor(fake, tmp_path):
    def run(*args):
        return subprocess.run(
            [KNOWQUARRY, "--workspace", str(tmp_path / "ws"), *args],
            capture_output=True,
            text=True,
            check=False,
            env=os.environ | {"KNOWQUARRY_NO_UI": "1"},
        )

    done = run("acquire", f"https://www.youtube.com/watch?v={VID}")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["caption_type"] == "manual"
    failed = run("acquire", "https://www.youtube.com/playlist?list=PL1")
    assert failed.returncode == 2 and "YouTube [invalid_url]" in failed.stderr
    doctor = json.loads(run("doctor").stdout)
    assert doctor["youtube"] == {
        "yt_dlp": "2026.12.12",
        "yt_dlp_age_days": doctor["youtube"]["yt_dlp_age_days"],
        "options_supported": True,
        "ejs": "0.9.0",
        "js_runtime": "node 22.11.0",
        "ready": True,
        "next_step": None,
    }


@pytest.mark.skipif(
    not os.environ.get("KNOWQUARRY_REAL_YTDLP"),
    reason="Set KNOWQUARRY_REAL_YTDLP=1 to check the installed yt-dlp offline",
)
def test_real_ytdlp_writes_embedded_subtitles_offline(tmp_path):
    """The installed yt-dlp accepts our options and writes subtitles from local data.

    --load-info-json with embedded `data` makes no network request.
    """
    tooling = youtube.detect()
    assert tooling.installed and tooling.accepts_options
    local = {
        "id": VID,
        "title": "Synthetic",
        "extractor": "youtube",
        "extractor_key": "Youtube",
        "webpage_url": youtube.watch_url(VID),
        "ext": "mp4",
        "formats": [],
        "subtitles": {"en": [{"ext": "vtt", "data": MANUAL}]},
        "automatic_captions": {"en-orig": [{"ext": "vtt", "data": ASR}]},
    }
    for track, body in (
        (youtube.Track("en", "en", "manual", None), MANUAL),
        (youtube.Track("en-orig", "en", "auto", None), ASR),
    ):
        task = tmp_path / track.key
        for name in ("work", "home", "tmp"):
            (task / name).mkdir(parents=True)
        (task / "info.json").write_text(json.dumps(local))
        raw = youtube.download(
            tooling,
            task / "info.json",
            track,
            task / "work",
            youtube.environment(task / "home"),
        )
        assert raw == body.encode()
