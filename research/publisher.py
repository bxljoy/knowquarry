"""Read four private publisher files offline. Emit only measurements."""
from html import unescape
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from probe import clock, sha256
from providers import compare_body


def ms(value):
    h, m, s, f = map(int, re.split("[:,.]", value))
    return ((h*60+m)*60+s)*1000+f


def prepare(path, raw):
    text = raw.decode("utf-8")
    if path.suffix == ".json":
        segments = json.loads(text)["segments"]
        rows = [(x["startMs"], x["endMs"], x["text"]) for x in segments]
        assert len(rows) == {"short": 94, "long": 565}[path.stem]
    elif path.suffix == ".html":
        cues = re.findall(r"<strong>Cue (\d+) — (.*?) --&gt; (.*?)</strong></p>\s*<p>(.*?)</p>", text)
        assert [int(c[0]) for c in cues] == [i for i in range(1,434) if not 227 <= i <= 237]
        assert all("<" not in line for _,_,_,line in cues)
        rows = [(ms(a), ms(b), unescape(line)) for _,a,b,line in cues]
    else:
        rows = []
        for block in text.strip().split("\n\n")[1:]:
            times, line = block.split("\n", 1)
            a, b = times.split(" --> ")
            rows.append((ms(a), ms(b), line))
        assert len(rows) == text.count("-->") == 1177
        return rows, text
    body = "WEBVTT\n\n" + "\n\n".join(
        f"{clock(a)} --> {clock(b)}\n{line}" for a,b,line in rows) + "\n"
    return rows, body


if __name__ == "__main__":
    envs, private = [Path(p).resolve() for p in sys.argv[1:]]
    for file in ("short.json", "long.json", "tessl.html", "mit.vtt"):
        path = private/file
        raw = path.read_bytes()
        rows, body = prepare(path, raw)
        reference = " ".join(line for _,_,line in rows)
        with TemporaryDirectory() as tmp:
            result = compare_body(envs, Path(tmp), path.stem+".en.vtt", rows,
                                  reference, body, publisher=True)
        assert path.read_bytes() == raw
        result.update(raw_sha256=sha256(raw).hexdigest(), words=len(reference.split()),
                      nonpositive=sum(b<=a for a,b,_ in rows),
                      start_ms=rows[0][0], end_ms=rows[-1][1])
        print(json.dumps(result))
