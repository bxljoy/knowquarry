# Release review · 0.1.0 local-first preview

## Candidate scope

The initial distribution provides local transcript import, preservation and inspection, deterministic validation of a structured note, a mock preview, and a manual weekly reading index. The wheel includes the CLI, two profiles, the standalone learning skill and the MIT license. It has no third-party runtime dependencies. The maintainer approved the release title and scope on 2026-12-15.

```mermaid
flowchart LR
  A[Authorized local transcript] --> B[Original bytes and canonical segments]
  B --> C[Mock preview or local note draft]
  C --> D[Citations and coverage validation]
  D --> E[Local Markdown note]
  F[Local catalog] --> G[SQLite weekly queue]
  G --> C
  G --> H[Weekly reading index]
  E --> H
```

The synthetic weekly demo, since removed with the queue, exercised discovery, mock analysis, Markdown output and a repeat run. The [standalone skill guide](SKILL_SETUP.md) covers installation and removal. The CLI works on trusted local workspaces. Use a single writer. SHA-256 checks detect accidental changes to archived files. For installation from source, see the [README](../README.md). To remove the installed command from its virtual environment, run `python -m pip uninstall knowquarry`. User-created workspaces are separate from the installed package.

## Compatibility and release verification

| Environment | Check |
|---|---|
| macOS arm64, CPython 3.12.16 | Built wheel and source archive, rebuilt the wheel from the archive, installed, ran the public demo, and uninstalled in an isolated environment. |
| Ubuntu, CPython 3.12 | Required offline repository CI runs lint, tests and the synthetic demo. |
| Ubuntu, CPython 3.11 and macOS, CPython 3.12 | Additional CI jobs run the installed CLI test suite. The Ubuntu job runs on every push and PR. The macOS job runs on PRs and tags, and also builds the sdist and wheel, installs the wheel into a clean environment, replays the synthetic demo and uninstalls. |
| Windows | The weekly lock uses POSIX flock. Windows compatibility is outside this preview. |

Hatchling 1.33.0 produced a source archive with 17 members and a wheel with 15 members. Archive inspection checked package metadata, MIT license, skill and profiles. The wheel reconstructed from the source archive was byte-identical to the checkout build. The fresh install required no dependency downloads. The second synthetic run processed zero jobs and kept the same digest revision. Uninstall removed both the executable and package import.

To repeat the build with Hatchling installed in an isolated build environment, use the commands below from this checkout.

```sh
out=$(mktemp -d)
python -m hatchling build -t sdist -t wheel -d "$out"
tar -tzf "$out"/knowquarry-0.1.0.tar.gz
python -m zipfile -l "$out"/knowquarry-0.1.0-py3-none-any.whl
uv --offline venv --python 3.12 "$out/venv"
uv --offline pip install --python "$out/venv/bin/python" --no-deps "$out"/knowquarry-0.1.0-py3-none-any.whl
PATH="$out/venv/bin:$PATH" sh examples/local-week.sh
uv --offline pip uninstall --python "$out/venv/bin/python" knowquarry
```

Keep any user data, private catalog and logs outside the source tree. The sdist uses an explicit inclusion list. The [source policy](../THIRD_PARTY_NOTICES.md) explains content rights and the status of dependencies studied in Phase 0. Those research dependencies are outside the installed CLI. The PyPI metadata lookup for knowquarry returned HTTP 404 on December 15, 2026. Package name eligibility and ownership remain unconfirmed until a future publication step.

## Evaluation evidence

| Check | Result | Interpretation |
|---|---|---|
| [Phase 0 synthetic provider replay](../research/README.md#isolated-provider-comparison) | yt-dlp preserved 5/5 valid caption bodies. The notes normalizer lost three intended words across two automatic-caption fixtures. | The provider test does not measure live YouTube ingestion. |
| [Phase 0 publisher transcript pilot](../research/pilot.md) | 2/4 strict text matches, 4/4 after a post-hoc notation rule. | Differences include speaker labels and nonverbal markers. |
| [Phase 2 local note comparison](../evals/phase2/report.md) | Guides covered 16/16 concepts, summaries 12/16. All 200 guide links resolved. | The guides were longer and the author scored both variants. Reference resolution does not establish entailment or learning gains. |
| [Phase 3 weekly recovery](PHASE_3.md) | The recovery test reused a published artifact after a failed state update. Repeat runs left the note and unchanged digest intact. | Local fault-injection and mock evidence. |

The publicly reproducible exercises use synthetic material. Run `python research/probe.py` for the original offline synthetic comparison. The [provider replay](../research/README.md#isolated-provider-comparison) uses pinned external wheels and requires installation. Real-publisher and private note reproduction require the approved source files or saved drafts. They are kept outside the published project.

## Maintainer gate

- [x] Package, license, skill, profiles and source archive inspected.
- [x] Clean install, public synthetic replay and uninstall verified.
- [x] Documented limitations, synthetic replay and private-data exclusions.
- [x] Review and merge the draft PR ([#6](https://github.com/bxljoy/knowquarry/pull/6), merged 2026-12-15).
- [x] Approve a preview release scope (approved by the maintainer, 2026-12-15).
- [x] Choose GitHub Releases and PyPI for the preview and prepare the [publishing workflow](PUBLISHING.md).
- [ ] Merge the release preparation and configure the pending PyPI publisher.
- [ ] Authorize tagging and separately approve the PyPI deployment.

The full [V1 release acceptance](SPEC.md#release-acceptance) remains open. Permitted live acquisition, Claude Code and Codex adapter runs, the opt-in scheduler, and held-out human evaluation were deferred. Weekly mock previews are partial extracts, and the approved real-source study guides came from local candidates. This preview uses manual catalogs and explicit publication dates. There is no scheduler installation to document for this build.
