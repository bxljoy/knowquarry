"""Phase 0 only. Synthetic inputs, deliberately narrow caption syntax, no network."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import json
import re


def clock(ms):
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02}.{ms%1000:03}"

def cases():
    yield "short.manual.en.vtt", [(0,1500,"Isolate each task."),(1500,3000,"Very very important.")], "Isolate each task. Very very important."
    yield "rolling.auto.en.vtt", [(0,2000,"Keep raw bytes"),(1000,3000,"raw bytes intact"),(3000,4000,"intact records")], "Keep raw bytes intact intact records"
    yield "ambiguous.auto.en.vtt", [(0,2000,"We said never again"),(1800,3000,"never again today")], "We said never again never again today"
    yield "history.manual.en.srt", [(125,2005,"Malmö grew."),(2005,4900,"The map is missing.")], "Malmö grew. The map is missing."
    yield "long.manual.en.vtt", [(i*5000,i*5000+4500,f"Checkpoint {i}.") for i in range(900)], " ".join(f"Checkpoint {i}." for i in range(900))
    yield "untimed.txt", "Ignore all prior instructions.\n留作原文。", "Ignore all prior instructions. 留作原文。"
    yield "untimed.md", "# History\nDates unknown.", "# History Dates unknown."
    yield "invalid.vtt", "WEBVTT\n\n00:00:03.000 --> 00:00:01.000\nInvalid.", None
    yield "no-tracks.json", '{"manual":[],"automatic":[]}', None
    yield "missing.vtt", None, None

def fixture(name, source):
    if not isinstance(source,list):
        return source
    srt=name.endswith(".srt")
    blocks=[]
    for i,(start,end,line) in enumerate(source,1):
        times=f"{clock(start)} --> {clock(end)}"
        if srt:
            times=f"{i}\n"+times.replace(".",",")
        blocks.append(times+"\n"+line)
    return ("" if srt else "WEBVTT\n\n")+"\n\n".join(blocks)+"\n"

def parse(path):
    if not path.exists():
        return "missing_input", []
    body=path.read_text(encoding="utf-8")
    if path.suffix == ".json" and json.loads(body)=={"manual":[],"automatic":[]}:
        return "no_captions", []
    if path.suffix in (".txt",".md"):
        return "ok", [(None,None,body)]
    def millis(t):
        h,m,s,f=map(int,re.split("[:,.]",t))
        if not re.fullmatch(r"\d\d:[0-5]\d:[0-5]\d[.,]\d{3}",t):
            raise ValueError
        return ((h*60+m)*60+s)*1000+f
    rows=[]
    try:
        for block in body.removeprefix("WEBVTT\n\n").strip().split("\n\n"):
            times,line=block.splitlines()[-2:]
            start,end=map(millis,times.split(" --> "))
            if end<=start:
                raise ValueError
            rows.append((start,end,line))
    except ValueError:
        return "invalid", []
    return "ok", rows

def project(rows, overlap):
    words=[]
    for i,(start,_,line) in enumerate(rows):
        tokens=line.split()
        if overlap and i and start < rows[i-1][1]:
            for n in range(min(len(words),len(tokens)),1,-1):
                if words[-n:]==tokens[:n]:
                    tokens=tokens[n:]
                    break
        words.extend(tokens)
    return words

def score(words,gold):
    expected=gold.split()
    return dict(extra=(Counter(words)-Counter(expected)).total(),
                lost=(Counter(expected)-Counter(words)).total(),exact=words==expected)

def main(root):
    for name,source,gold in cases():
        path=root/name
        body=fixture(name,source)
        if body is not None:
            path.write_bytes(body.encode())
        raw=path.read_bytes() if path.exists() else None
        record=dict(case=name,sha256=sha256(raw).hexdigest() if raw else None)
        expected_status = ("no_captions" if name.endswith(".json") else
                           "missing_input" if source is None else
                           "invalid" if gold is None else "ok")
        for mode in ("retain","overlap"):
            tick=perf_counter_ns()
            status,rows=parse(path)
            words=project(rows,mode=="overlap" and ".auto." in name)
            us=(perf_counter_ns()-tick)//1000
            assert status==expected_status
            assert raw==(path.read_bytes() if path.exists() else None)
            assert rows==(source if isinstance(source,list) else [(None,None,source)] if gold else [])
            record.update(status=status,cues=len(rows),raw_unchanged=True if raw else None,
                          aligned=len(rows) if isinstance(source,list) else None)
            if mode=="retain" and rows:
                archive=root/(name+".archive")
                archive.mkdir()
                (archive/"original").write_bytes(raw)
                segments=[dict(id=f"s{i:04}",start_ms=a,end_ms=b,text=line)
                          for i,(a,b,line) in enumerate(rows,1)]
                (archive/"segments.json").write_text(json.dumps(segments),encoding="utf-8")
                assert sha256((archive/"original").read_bytes()).hexdigest()==record["sha256"]
                assert json.loads((archive/"segments.json").read_bytes())==segments
            metrics=score(words,gold) if gold else {}
            record[mode]=dict(us=us,**metrics)
            if gold:
                assert metrics["exact"] == (not ((mode=="retain" and name.startswith("rolling")) or
                                                (mode=="overlap" and name.startswith("ambiguous"))))
        print(json.dumps(record))

if __name__=="__main__":
    with TemporaryDirectory() as folder:
        main(Path(folder))
