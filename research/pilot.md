# Four publisher transcripts · 2026-12-15

The maintainer authorized up to five recordings from AI Engineer, Tessl and a nontechnical channel of our choice. Public search identified [AI Engineer](https://www.youtube.com/@aiDotEngineer) and [AI Native Dev](https://www.youtube.com/@tessl-ai). We chose MIT OpenCourseWare for a classroom dialogue in economics. Four selected recordings have publisher-supplied timed text. No private source content is in Git.

## Inputs and provenance

| Local key | Recording and publisher | Input | Intervals → passages | Strict text match |
|---|---|---|---:|---|
| short.json | [Improving Agents Is a Data Mining Problem](https://ai.engineer/talks/CvRngaQZQ3Y-improving-agents-is-data-mining-problem), AI Engineer, 20:02 | [JSON](https://assets.ai.engineer/sites/aiecode2025/knowledge-corpus/objects/sha256/53/53b4edc2855a224c807e6e2cdff85aef316919ad5e99a481b3aef7257d958789.json) | 94 → 33 | Yes |
| long.json | [Mastering AI Evaluation](https://ai.engineer/talks/9iN-cPnp7xg-evals-workshop-mastering-ai-evaluation), AI Engineer, 1:25:08 | [JSON](https://assets.ai.engineer/sites/aiecode2025/knowledge-corpus/objects/sha256/62/62155c44c5c2e18db55bbbe0e3d191b6cbd833b25d525bdcc048ffba09c92e16.json) | 565 → 144 | No |
| tessl.html | [Nick Carmont on evolving agent harnesses](https://www.youtube.com/watch?v=IiAvs9hiQZ0), AI Native DevCon via Tessl | [Corrected transcript, registry 0.3.1](https://tessl.io/registry/ainativedev/aidevcon-2026-nyc/0.3.1/files/skills/talk-carmont-evolving-agent-harnesses/references/transcript.md) | 422 → 47 | Yes |
| mit.vtt | [Applying Supply and Demand](https://ocw.mit.edu/courses/14-01sc-principles-of-microeconomics-fall-2011/resources/lecture-2-applying-supply-and-demand/), Jonathan Gruber, MIT OCW, 14.01SC Fall 2011, video zFIB8-30YhA | [English VTT](https://ocw.mit.edu/courses/14-01sc-principles-of-microeconomics-fall-2011/ed154f425f475ab1b936f068787e1eee_zFIB8-30YhA.vtt), [OCW terms](https://ocw.mit.edu/pages/privacy-and-terms-of-use/) | 1,177 → 123 | No |

[AI Engineer data](https://ai.engineer/data) describes automated transcripts. Both JSON resources matched publisher SHA-256 values and carried needs_review. Workshop ordinals 154 and 541 have zero duration at 1,498,708 and 4,853,458 ms. Keep them flagged and retain text. The Tessl resource links to the recording and explicitly omits promotional cues 227–237. Channel membership for that recording was inferred from the publisher association, not independently verified. MIT provides the native VTT. No YouTube track type inferred from any of these.

The [YouTube terms](https://www.youtube.com/t/terms) restrict automated access and downloading. No applicable platform authorization for direct CLI extraction was established. The [official download API](https://developers.google.com/youtube/v3/docs/captions/download) requires caption edit permission. No credentials accessed, no YouTube downloader request, no platform rejection observed. Public publisher files supplied the inputs. No audio, video, model call or external publication. This pilot does not measure live caption selection, access reliability or agreement with speech. Missing tracks and rolling ASR remain synthetic controls.

## Results and interpretation

[Raw measurements without content](publisher.jsonl) cover 2,258 intervals and 32,470 whitespace tokens. All eight CLI invocations exited 0. Input files stayed byte-identical. Direct yt-dlp reproduced all four supplied VTTs exactly via embedded subtitle data. Three were experimental conversions, so only MIT tested original VTT bytes. The notes CLI received identical VTT inputs with language en and origin unmarked. All outputs retained first and last time bounds. The 347 grouped passages do not preserve one-to-one cue identity.

The strict sequence check passed 2/4. Token counts labeled lost/extra are text-field differences. Review found two omitted coughing markers in the workshop. MIT had 27 professor labels and 26 audience labels absent from text, with speaker metadata present on 122/123 passages. Six inaudibility markers changed notation. Speaker attribution correctness was not independently scored.

A **post-hoc** check ignored those two speaker labels and coughing markers and standardized inaudibility notation. All four word sequences then matched exactly. This is diagnostic evidence on development data, not a held-out score. Keep the strict metric, score speaker attribution separately, and freeze any future equivalence rules before evaluation. No semantic judgments or claims of learning quality.

## Reproduction

Use the [isolated setup](README.md#isolated-provider-comparison). In a private directory outside the repository save the four linked inputs with the local keys above, using curl -qfsS --max-time 25 URL -o FILE. The Tessl input is the full public HTML page. Never execute embedded content. Compare raw_sha256 before interpreting differences. HTML can change independently of cue content.

```sh
"$d/direct/bin/python" -B research/publisher.py "$d" "$private" > "$private/replay.jsonl"
```

[Publisher probe](publisher.py) extracts ordered timed text, preserves the MIT file and serializes JSON and corrected cues as temporary VTT without timing repair. It uses the [same two CLI commands](providers.py) as the synthetic experiment. sha256 identifies the VTT tested. raw_sha256 identifies the downloaded resource. Two independent installed environment pairs matched excluding ms. The seven synthetic provider cases also reproduced after the shared harness change. Only hashes, aggregate metrics, provenance and code belong in the repository.
