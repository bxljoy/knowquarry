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
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import legacy
import pytest

from knowquarry import archive, collection, services, weekly, youtube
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
if "--flat-playlist" in argv:
    listing = scenario["listings"][argv[-1]]
    if "error" in listing:
        sys.stderr.write(listing["error"])
        sys.exit(1)
    print(json.dumps(listing))
    sys.exit(0)
if "--dump-single-json" in argv:
    vid = argv[-1].split("v=")[-1]
    if vid in scenario.get("video_errors", {}):
        sys.stderr.write(scenario["video_errors"][vid])
        sys.exit(1)
    if "extract_error" in scenario:
        sys.stderr.write(scenario["extract_error"])
        sys.exit(1)
    print(json.dumps(scenario.get("videos", {}).get(vid, scenario.get("info"))))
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
            body = scenario["files"][key]
            if scenario.get("unique_subtitles"):
                body = body.rstrip() + " " + info["id"] + "\n"
            (out / f"subtitle.{key}.vtt").write_text(body, newline="")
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
                {
                    "ext": "json3",
                    "url": f"https://example.invalid/t?lang={key.removesuffix('-orig')}{query}",
                },
                {
                    "ext": "vtt",
                    "url": f"https://example.invalid/t?lang={key.removesuffix('-orig')}&fmt=vtt{query}",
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
    assert pick(info([], ["ja"], language=None), None).key == "ja"
    # The video's own language comes before English.
    assert pick(info(["en", "pt-BR"], [], language="pt"), "pt").key == "pt-BR"
    with pytest.raises(youtube.AcquisitionError) as error:
        pick(info([], ["en-orig"]), "fr")  # fr exists only as a translation
    assert error.value.code == Code.NO_SUBTITLES
    assert "en (automatic)" in str(error.value) and "fr," not in str(error.value)
    with pytest.raises(youtube.AcquisitionError, match="No usable native subtitles"):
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
        "original_language": "en",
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


OWNER = "UC" + "Z" * 22
CHANNEL = "https://www.youtube.com/@example"
OWNER_URL = f"https://www.youtube.com/channel/{OWNER}"
TODAY = datetime(2026, 12, 17, tzinfo=UTC)


def flat(vid, **extra):
    return {
        "id": vid,
        "title": vid,
        "url": youtube.watch_url(vid),
        "channel_id": OWNER,
    } | extra


def full(vid, **extra):
    return (
        info(
            ["en"],
            ["en-orig"],
            id=vid,
            upload_date="20261212",
            channel_id=OWNER,
            duration=120,
            live_status="not_live",
        )
        | extra
    )


def discovery(fake, entries, videos=None, **extra):
    listing = {"_type": "playlist", "id": OWNER, "entries": entries}
    extra.setdefault("unique_subtitles", True)
    return fake(
        listings={CHANNEL: listing, OWNER_URL: listing}, videos=videos or {}, **extra
    )


def test_channel_collection_filters_and_never_uses_analyzed_queue(tmp_path, fake):
    root = workspace(tmp_path)
    normal, short, online, finished, unclear, date_missing, lengthy = [
        f"video{i:06}" for i in range(7)
    ]
    collection.subscribe(
        root, CHANNEL + "/videos", collection.Preferences(max_duration=300)
    )
    collection.subscribe(root, "@disabled", collection.Preferences(), enabled=False)
    tool = discovery(
        fake,
        [
            flat(normal),
            flat(short, url=f"https://www.youtube.com/shorts/{short}"),
            flat(online, live_status="is_upcoming"),
            flat(finished),
            flat(unclear, url=None),
            flat(date_missing),
            flat(lengthy, duration=400),
        ],
        {
            normal: full(normal),
            finished: full(finished, live_status="was_live"),
            unclear: full(unclear),
            date_missing: full(date_missing, upload_date=None),
        },
    )
    previews = []
    result = collection.collect(
        root,
        authorized=True,
        now=TODAY,
        confirm=lambda counts: previews.append(counts) or True,
    )
    assert len(previews) == 1 and previews[0]["completed"] == 0
    # The excluded Short is left out of the recent listing altogether.
    assert result["discovered"] == 6 and result["subscriptions"] == 1
    assert result["completed"] == result["eligible"] == 2
    assert result["excluded"] == 2 and result["review"] == 2
    assert result["reasons"]["shorts_status_unknown"] == 1
    assert result["reasons"]["publication_date_unknown"] == 1
    assert result["remaining"] == 2
    assert legacy.jobs(root) == [] and not (root / "analyses").exists()
    saved = next((root / "sources" / "local").iterdir())
    assert (saved / "original.vtt").read_text().startswith(MANUAL.rstrip())
    requests = [
        argv
        for argv in calls(tool)
        if "--dump-single-json" in argv or "--load-info-json" in argv
    ]
    assert len([argv for argv in requests if "--load-info-json" in argv]) == 2
    for argv in requests:
        assert (
            "--skip-download" in argv
            and "--no-remote-components" in argv
            and "--no-cookies" in argv
        )
        assert argv[argv.index("--fragment-retries") + 1] == "0"
        assert "--sleep-requests" in argv
    assert collection.subscriptions(root)[0]["enabled"] is False
    assert result["listing_complete"] == 1
    assert (
        next(row for row in collection.subscriptions(root) if row["enabled"])[
            "checkpoint"
        ]
        is None
    )


def test_collection_cap_persists_backlog_and_scope_without_downloading_on_decline(
    tmp_path, fake
):
    root = workspace(tmp_path)
    vids = [f"video{i:06}" for i in range(130)]
    collection.subscribe(root, CHANNEL, collection.Preferences())
    tool = discovery(
        fake, [flat(vid) for vid in vids], {vid: full(vid) for vid in vids[:5]}
    )
    with pytest.raises(archive.Failure, match="Confirm permission"):
        collection.collect(root, now=TODAY)
    assert calls(tool) == []
    dry = collection.collect(
        root, authorized=True, now=TODAY, confirm=lambda _plan: False
    )
    assert (
        dry["candidates"] == dry["remaining"] == 100
        and dry["stop_reason"] == "declined"
    )
    assert not any("--load-info-json" in a for a in calls(tool))
    first = collection.collect(root, authorized=True, now=TODAY, limit=2)
    assert first["completed"] == 2 and first["remaining"] == 98
    second = collection.collect(
        root, authorized=True, now=TODAY, allowed_videos=[vids[3]]
    )
    # Requested videos get the deeper listing: all 130 entries, less three collected.
    assert second["completed"] == 1 and second["outside_authorized_scope"] == 127
    assert second["already_acquired"] == 0
    assert len([a for a in calls(tool) if "--load-info-json" in a]) == 3


def test_collection_stops_on_block_and_does_not_repeat_archived_video(tmp_path, fake):
    root = workspace(tmp_path)
    first, blocked, last = "video000001", "video000002", "video000003"
    collection.subscribe(root, CHANNEL, collection.Preferences())
    # Simulate publication by the standalone acquisition before collection has any state.
    fake(info=full(first))
    youtube.acquire(root, youtube.Request(first))
    tool = discovery(
        fake,
        [flat(vid) for vid in (first, blocked, last)],
        {last: full(last)},
        video_errors={blocked: "ERROR: HTTP Error 429: Too Many Requests"},
    )
    result = collection.collect(root, authorized=True, now=TODAY)
    assert result["already_acquired"] == 1 and result["stop_reason"] == "rate_limited"
    assert result["failed"] == 1 and result["remaining"] == 2
    assert not any(youtube.watch_url(last) in argv for argv in calls(tool))
    assert sum(youtube.watch_url(first) in argv for argv in calls(tool)) == 1


def test_only_complete_catch_up_advances_checkpoint(tmp_path, fake, monkeypatch):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences(lookback_days=7))
    discovery(fake, [])
    collection.collect(root, authorized=True, mode=collection.Mode.CATCH_UP, now=TODAY)
    future = TODAY.replace(day=29)
    a, b = "video000001", "video000002"
    tool = discovery(fake, [flat(a), flat(b)], {a: full(a), b: full(b)})
    monkeypatch.setattr(collection, "SCAN_LIMIT", 1)
    incomplete = collection.collect(
        root, authorized=True, mode=collection.Mode.CATCH_UP, now=future
    )
    assert incomplete["incomplete_scans"] == 1 and incomplete["checked"] == 0
    assert collection.subscriptions(root)[0]["checkpoint"] == "2026-12-17"
    assert collection.subscriptions(root)[0]["scan_from"] == "2026-12-15"
    monkeypatch.setattr(collection, "SCAN_LIMIT", 10)
    scanned = collection.collect(
        root, authorized=True, mode=collection.Mode.CATCH_UP, now=future
    )
    assert scanned["discovered"] == 2 and scanned["checked"] == 0
    assert collection.subscriptions(root)[0]["checkpoint"] == "2026-12-29"
    assert collection.subscriptions(root)[0]["scan_from"] is None
    assert not any("--load-info-json" in a for a in calls(tool))


def test_collection_cancel_keeps_completed_archives(tmp_path, fake):
    root = workspace(tmp_path)
    a, b, c = "video000001", "video000002", "video000003"
    collection.subscribe(root, CHANNEL, collection.Preferences())
    tool = discovery(
        fake, [flat(vid) for vid in (a, b, c)], {vid: full(vid) for vid in (a, b, c)}
    )
    cancel = threading.Event()

    def progress(stage, counts):
        if counts["completed"] == 1:
            assert stage == "collecting"
            cancel.set()

    result = collection.collect(
        root, authorized=True, now=TODAY, cancel=cancel, progress=progress
    )
    assert (
        result["completed"] == 1
        and result["remaining"] == 2
        and result["stop_reason"] == "cancelled"
    )
    assert not any(youtube.watch_url(c) in argv for argv in calls(tool))
    resumed = collection.collect(root, authorized=True, now=TODAY)
    assert resumed["already_acquired"] == 1 and resumed["completed"] == 2


def test_collection_cli_subscription_migration_leaves_existing_queue(tmp_path, fake):
    root = workspace(tmp_path)
    discovery(fake, [])
    with weekly.workspace_state(root) as db, db:
        db.execute(
            "INSERT INTO jobs(source_id, profile, title) VALUES ('source', 'general', 'Keep me')"
        )

    def command(*args):
        return subprocess.run(
            [KNOWQUARRY, "--workspace", str(root), *args],
            text=True,
            capture_output=True,
            check=False,
        )

    added = command("subscribe", "@Example", "--lookback", "14")
    assert added.returncode == 0 and json.loads(added.stdout)["lookback_days"] == 14
    denied = command("collect")
    assert denied.returncode == 2 and "Confirm permission" in denied.stderr
    result = command("collect", "--allow-collection", "--discovery-only")
    assert result.returncode == 0 and json.loads(result.stdout)["subscriptions"] == 1
    assert legacy.jobs(root)[0]["title"] == "Keep me"
    assert command("unsubscribe", "@example").returncode == 0
    assert json.loads(command("subscriptions").stdout) == {"subscriptions": []}


@pytest.mark.parametrize(
    "value",
    [
        "https://example.test/@creator",
        "https://youtube.com/watch?v=video000001",
        "https://user@youtube.com/@creator",
        "https://youtube.com/@creator/../../playlist",
        "https://youtube.com:bad/@creator",
    ],
)
def test_collection_rejects_non_channel_urls(value):
    with pytest.raises(youtube.AcquisitionError, match="Enter a YouTube channel"):
        youtube.channel_url(value)


def test_collection_deduplicates_channels_with_the_same_video_and_reports_unavailable(
    tmp_path, fake
):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences())
    collection.subscribe(root, OWNER_URL, collection.Preferences())
    a, b = "video000001", "video000002"
    listing = [flat(a), flat(a), flat(b)]
    tool = discovery(
        fake, listing, {a: full(a), b: full(b, subtitles={}, automatic_captions={})}
    )
    result = collection.collect(root, authorized=True, now=TODAY)
    assert (
        result["discovered"] == 2
        and result["completed"] == 1
        and result["unavailable"] == 1
    )
    assert sum(youtube.watch_url(a) in argv for argv in calls(tool)) == 1
    assert sum(youtube.watch_url(b) in argv for argv in calls(tool)) == 1
    assert sum("--load-info-json" in argv for argv in calls(tool)) == 1


def test_collection_processes_unseen_backlog_before_retrying_uncertain_earlier_video(
    tmp_path, fake
):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences())
    a, b = "video000001", "video000002"
    discovery(fake, [flat(a, url=None), flat(b)], {a: full(a), b: full(b)})
    first = collection.collect(root, authorized=True, now=TODAY, limit=1)
    assert first["review"] == 1 and first["remaining"] == 2
    second = collection.collect(root, authorized=True, now=TODAY, limit=1)
    assert second["completed"] == 1 and second["recent_deferred"] == 0
    assert second["checked"] == second["needs_attention"] == 1


def test_discovery_block_leaves_checkpoint_and_does_not_contact_remaining_channels(
    tmp_path, fake
):
    root = workspace(tmp_path)
    collection.subscribe(root, "@a-blocked", collection.Preferences())
    collection.subscribe(root, "@z-unvisited", collection.Preferences())
    tool = fake(
        listings={
            "https://www.youtube.com/@a-blocked": {
                "error": "Sign in to confirm you’re not a bot."
            }
        }
    )
    result = collection.collect(root, authorized=True, now=TODAY)
    assert result["stop_reason"] == "bot_check"
    assert all(sub["checkpoint"] is None for sub in collection.subscriptions(root))
    assert len([argv for argv in calls(tool) if "--flat-playlist" in argv]) == 1


def test_explicit_original_collection_does_not_fall_back(tmp_path, fake):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences(language=None))
    vid = "video000001"
    original_ar = info(
        ["en"],
        ["ar-orig"],
        id=vid,
        language="ar",
        channel_id=OWNER,
        upload_date="20261212",
        live_status="not_live",
    )
    tool = discovery(
        fake, [flat(vid)], {vid: original_ar}, files={"ar-orig": ASR, "en": MANUAL}
    )
    result = collection.collect(root, authorized=True, now=TODAY)
    assert result["completed"] == 1
    (download,) = [argv for argv in calls(tool) if "--load-info-json" in argv]
    assert download[download.index("--sub-langs") + 1] == r"ar\-orig"


def test_english_default_ignores_arabic_original_and_translated_native_labels(
    fake, tmp_path
):
    sample = info(["en"], ["en-orig", "ar-orig", "ar"], language="ar")
    sample["subtitles"]["en"][1]["url"] += "&tlang=en"
    sample["automatic_captions"]["ar"][1]["url"] = (
        "https://example.invalid/t?lang=en&tlang=ar"
    )
    tool = fake(info=sample, files={"en-orig": ASR, "en": MANUAL, "ar-orig": MANUAL})
    root = workspace(tmp_path)
    result = youtube.acquire(root, youtube.Request(VID))
    assert result["language"] == "en" and result["caption_type"] == "auto"
    (download,) = [argv for argv in calls(tool) if "--load-info-json" in argv]
    assert download[download.index("--sub-langs") + 1] == r"en\-orig"
    with pytest.raises(youtube.AcquisitionError, match="conflicts"):
        youtube.choose_track(sample, None)
    del sample["automatic_captions"]["en-orig"]
    with pytest.raises(
        youtube.AcquisitionError, match="No usable native subtitles in en"
    ):
        youtube.choose_track(sample)
    assert youtube.choose_track(sample, None).key == "ar-orig"


def test_conflicting_track_key_and_url_cannot_supply_requested_language():
    sample = info(["en"], ["ar-orig"], language="en")
    sample["subtitles"]["en"][1]["url"] = "https://example.invalid/t?lang=ar"
    with pytest.raises(
        youtube.AcquisitionError, match="No usable native subtitles in en"
    ):
        youtube.choose_track(sample)
    with pytest.raises(youtube.AcquisitionError, match="conflicts"):
        youtube.choose_track(sample, None)


def test_collection_reacquires_requested_language_and_recovers_after_deletion(
    tmp_path, fake
):
    root = workspace(tmp_path)
    vid = "video000001"
    prefs = collection.Preferences(language=None)
    collection.subscribe(root, CHANNEL, prefs)
    metadata = full(
        vid,
        language="ar",
        subtitles=info(["en"])["subtitles"],
        automatic_captions=info([], ["ar-orig"])["automatic_captions"],
    )
    discovery(fake, [flat(vid)], {vid: metadata}, files={"ar-orig": ASR, "en": MANUAL})
    assert collection.collect(root, authorized=True, now=TODAY)["completed"] == 1
    [arabic] = services.list_sources(root)
    assert arabic.language == "ar"
    collection.subscribe(root, CHANNEL, collection.Preferences())
    result = collection.collect(root, authorized=True, now=TODAY)
    assert result["already_acquired"] == 0 and result["completed"] == 1
    english = next(
        source for source in services.list_sources(root) if source.language == "en"
    )
    trash = services.remove_sources(root, [english.source_id])
    assert (
        trash / "sources" / "local" / english.source_id[6:] / "original.vtt"
    ).is_file()
    assert [source.source_id for source in services.list_sources(root)] == [
        arabic.source_id
    ]
    result = collection.collect(root, authorized=True, now=TODAY)
    assert result["completed"] == 1 and result["already_acquired"] == 0
    assert {s.language for s in services.list_sources(root)} == {"ar", "en"}


def test_collection_runs_multiple_batches_after_one_confirmation(
    tmp_path, fake, monkeypatch
):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences())
    monkeypatch.setattr(collection, "BATCH_PAUSE", 0)
    vids = [f"video{i:06}" for i in range(34)]
    tool = discovery(
        fake, [flat(vid) for vid in vids], {vid: full(vid) for vid in vids}
    )
    approvals, pauses = [], []

    def progress(stage, counts):
        if stage == "between_batches":
            pauses.append((counts["checked"], counts["remaining"]))

    result = collection.collect(
        root,
        authorized=True,
        now=TODAY,
        progress=progress,
        confirm=lambda counts: approvals.append(counts["checks_planned"]) or True,
    )
    assert approvals == [34] and pauses == [(30, 4)]
    assert result["completed"] == result["in_window"] == 34
    assert result["remaining"] == result["unverified"] == 0
    assert sum("--flat-playlist" in argv for argv in calls(tool)) == 1


def test_old_hint_not_an_exclusion_and_listing_order_not_a_cutoff(tmp_path, fake):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences(lookback_days=7))
    old_hint, new_hint, no_hint = "video000001", "video000002", "video000003"
    tool = discovery(
        fake,
        [
            flat(old_hint, timestamp=1),
            flat(new_hint, timestamp=int(TODAY.timestamp())),
            flat(no_hint),
        ],
        {vid: full(vid) for vid in (old_hint, new_hint, no_hint)},
    )
    fast = collection.collect(root, authorized=True, now=TODAY)
    assert fast["checked"] == fast["completed"] == 2
    assert fast["excluded"] == 0 and fast["historical_pending"] == 1
    assert collection.subscriptions(root)[0]["checkpoint"] is None
    assert not any(youtube.watch_url(old_hint) in argv for argv in calls(tool))
    with weekly.workspace_state(root) as db:
        row = db.execute(
            "SELECT state, reason, facts FROM collection_items WHERE video_id=?",
            (old_hint,),
        ).fetchone()
        assert row["state"] == "pending" and row["reason"] is None
        assert not json.loads(row["facts"]).get("published_on")
    history = collection.collect(
        root, authorized=True, now=TODAY, mode=collection.Mode.HISTORY
    )
    assert (
        history["checked"] == history["completed"] == history["subtitle_requests"] == 1
    )
    assert history["listing_requests"] == history["historical_pending"] == 0
    assert sum("--flat-playlist" in argv for argv in calls(tool)) == 1
    assert collection.subscriptions(root)[0]["checkpoint"] is None


def test_known_video_recovery_never_lists_channel_or_checks_unrelated_candidates(
    tmp_path, fake
):
    root = workspace(tmp_path)
    a, b = "video000001", "video000002"
    collection.subscribe(root, CHANNEL, collection.Preferences(language=None))
    discovery(fake, [flat(a), flat(b)])
    collection.collect(root, authorized=True, discovery_only=True, now=TODAY)
    collection.subscribe(root, CHANNEL, collection.Preferences())
    # No listing is available on purpose. The date anchor and verified channel are persisted.
    tool = fake(videos={a: full(a)})
    before = len(calls(tool))
    result = collection.collect(
        root, url=CHANNEL, authorized=True, allowed_videos=[a], now=TODAY
    )
    requests = calls(tool)[before:]
    assert result["targeted_scans"] == 1 and result["completed"] == 1
    assert result["outside_authorized_scope"] == 1
    assert not any(
        "--flat-playlist" in argv or youtube.watch_url(b) in argv for argv in requests
    )


def test_recent_continuation_retains_original_window_across_missed_days(tmp_path, fake):
    root = workspace(tmp_path)
    a, b = "video000001", "video000002"
    collection.subscribe(root, CHANNEL, collection.Preferences(lookback_days=7))
    tool = discovery(fake, [flat(a), flat(b)], {vid: full(vid) for vid in (a, b)})
    result = collection.collect(root, authorized=True, limit=1, now=TODAY)
    row = collection.subscriptions(root)[0]
    assert result["recent_deferred"] == 1 and result["stop_reason"] == "work_budget"
    assert row["checkpoint"] is None and row["scan_from"] == "2026-12-11"
    outcome = collection.collect(
        root,
        authorized=True,
        mode=collection.Mode.CONTINUE,
        expected_scopes=result["recent_scopes"],
        now=TODAY.replace(day=29),
    )
    assert outcome["completed"] == 1 and outcome["already_acquired"] == 1
    assert outcome["in_window"] == 2  # Scoped to Dec 11–17, not the continuation date.
    assert collection.subscriptions(root)[0]["scan_from"] == "2026-12-11"
    assert sum("--flat-playlist" in argv for argv in calls(tool)) == 1
    # A new normal scan uses the current window rather than historical cutoffs.
    fresh = collection.collect(root, authorized=True, now=TODAY.replace(day=29))
    assert fresh["checked"] == fresh["in_window"] == fresh["already_acquired"] == 0
    with pytest.raises(archive.Failure, match="scope changed"):
        collection.collect(
            root,
            authorized=True,
            mode=collection.Mode.CONTINUE,
            expected_scopes=result["recent_scopes"],
        )


def test_library_keeps_shared_bytes_on_delete(tmp_path, fake):
    root = workspace(tmp_path)
    a, b = "video000001", "video000002"
    collection.subscribe(root, CHANNEL, collection.Preferences())
    discovery(
        fake,
        [flat(a), flat(b)],
        {vid: full(vid) for vid in (a, b)},
        unique_subtitles=False,
    )
    outcome = collection.collect(root, authorized=True, now=TODAY)
    assert outcome["completed"] == outcome["already_acquired"] == 1
    [shared] = services.list_sources(root)
    with pytest.raises(archive.Failure, match="shared with another video"):
        services.remove_sources(root, [shared.source_id])
    assert services.list_sources(root) == [shared]
    assert collection.collect(root, authorized=True, now=TODAY)["already_acquired"] == 2


def test_cli_preserves_saved_original_preference_when_no_language_option(tmp_path):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences(language=None))
    result = subprocess.run(
        [KNOWQUARRY, "--workspace", str(root), "subscribe", CHANNEL, "--lookback", "7"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["language"] is None
    assert collection.subscriptions(root)[0]["preferences"]["lookback_days"] == 7


def test_original_verification_is_remembered_without_rewriting_legacy_archive(
    tmp_path, fake
):
    root = workspace(tmp_path)
    vid = "video000001"
    legacy = archive.store(
        root,
        MANUAL.encode(),
        {
            "format": ".vtt",
            "normalizer": archive.YOUTUBE_VTT,
            "title": vid,
            "language": "en",
            "caption_type": "manual",
            "video": {"provider": "youtube", "id": vid},
            "acquisition": {"track": "en"},
        },
    )
    collection.subscribe(root, CHANNEL, collection.Preferences(language=None))
    tool = discovery(fake, [flat(vid)], {vid: full(vid)}, unique_subtitles=False)
    first = collection.collect(root, authorized=True, now=TODAY)
    assert first["already_acquired"] == 1 and first["checked"] == 1
    assert (
        "original_language"
        not in json.loads((Path(legacy["directory"]) / "metadata.json").read_bytes())[
            "acquisition"
        ]
    )
    second = collection.collect(root, authorized=True, now=TODAY)
    assert second["already_acquired"] == 1 and second["checked"] == 0
    assert sum("--load-info-json" in argv for argv in calls(tool)) == 1
