# Upstream evidence · 2026-12-15

All eight repository landing pages resolved in the public web reader. Links below are the sources. Counts are visible commits at crawl time, a weak signal of history, not activity guarantees. The table summarizes documentation. See [pinned revisions](revisions.md) and [measured provider behavior](README.md#isolated-provider-comparison) for subsequent verification. OS entries describe documented routes, not a compatibility matrix.

| Repository | License evidence | History | Setup and access | Relevance and open checks |
|---|---|---:|---|---|
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | [Unlicense text](https://github.com/yt-dlp/yt-dlp/blob/master/LICENSE), see bundled components below | 24,155 | Python 3.11+, pip install 'yt-dlp[default]' in venv on macOS/Linux. YouTube network and JS for full support. No authenticated tests. | Candidate to fetch original caption sidecars. No normalized segment contract assumed. |
| [youtube-transcript-notes](https://github.com/ekelly95/youtube-transcript-notes) | MIT, API verified | 47 | Python venv on macOS/Linux/Windows, pip install 'youtube-transcript-notes' for local captions, extra [youtube] adds yt-dlp. Installed wheel requires Python ≥3.11. | JSONL passages, JSON failures, cache and tier-aware cleanup documented. Auto tier requires naming such as file.auto.en.vtt. Verify exact bytes, cue IDs, end times and metadata before reuse. |
| [source-to-skill](https://github.com/michalstrnadel/source-to-skill) | [MIT text](https://github.com/michalstrnadel/source-to-skill/blob/main/LICENSE) | 73 | uvx source-to-skill install or agent plugin. Local files or network sources, authoring needs agent access. OS minimum unverified. | Source-linked questions useful for eval design. Generated questions need independent review. |
| [youtube-notes-fetcher](https://github.com/lidejun1987/youtube-notes-fetcher) | MIT, API verified | 2 | Desktop Obsidian plugin plus Python backend, pip install yt-dlp youtube-transcript-api. YouTube, authorized Claude CLI or API key. | Subscription reference. Pagination completeness, date boundaries and truncation unverified. |
| [youtube-digest](https://github.com/projectbetterclass/youtube-digest) | No license identified in visible root or README. Exclude from reuse. | 530 | Clone/template, Python requirements, GitHub Actions, Claude API key, GitHub write access. | Remote commits and issues conflict with private default. History may include generated digests. |
| [LearnCache](https://github.com/paolodit/learncache) | [MIT text](https://github.com/paolodit/learncache/blob/main/LICENSE) | 19 | macOS/Windows Node app, npm install and npm run dev, yt-dlp and ffmpeg. Optional hosted capture and provider keys. | Archive UX reference. Web application outside scope. |
| [Fabric](https://github.com/danielmiessler/Fabric) | [MIT text](https://github.com/danielmiessler/Fabric/blob/main/LICENSE) | 4,770 | macOS brew install fabric-ai or Go build, configure provider, local stdin or network. | Reusable prompts. Simple summary baseline possible without importing framework. |
| [youtube-knowledge-extractor](https://github.com/erikbuild/youtube-knowledge-extractor) | [MIT text](https://github.com/erikbuild/youtube-knowledge-extractor/blob/main/LICENSE) | 1 | Copy folder into Claude Code skills, Python 3 and yt-dlp for fetch, agent authorization for synthesis. OS minimum unverified. | Closest note baseline. Timestamp lookup plus separate claim review. |

## Revision confidence

Initial public web history was stale or inaccessible. Sandbox DNS failed for api.github.com (curl 6) and pypi.org (uv connect error). Approved network access resolved both. The [GitHub snapshot](revisions.md) supersedes preliminary observations. All nine HEADs resolved, eight licenses were retrieved at those revisions. The digest license endpoint returned HTTP 404 and the full Git tree showed no license file. Keep it reference-only.

Repeat the following for each repository in a fresh temporary directory. Replace HEAD with the recorded SHA for historical replay.

```sh
repo=ekelly95/youtube-transcript-notes
api="https://api.github.com/repos/$repo"
sha=$(curl -qfsS "$api/commits/HEAD" | python3.14 -c 'import json,sys; print(json.load(sys.stdin)["sha"])') &&
printf '%s %s\n' "$repo" "$sha" &&
curl -qfsS -H 'Accept: application/vnd.github.raw+json' "$api/license?ref=$sha" -o "${sha}.license" &&
shasum -a 256 "${sha}.license"
```

## Local prerequisite inventory

From repository root, macOS 27.2.1 arm64. Version probes succeeded for Git 2.54.0, system python3 3.9.6 (below proposed floor), python3.14 3.14.10, uv 0.13.9, Node 26.13.1, Claude Code 2.1.347 and codex-cli 0.178.0-alpha.5. Codex warned that PATH alias creation was denied with OS error 1 but returned help and version. uv initially could not create a lock under ~/.cache/uv (OS error 1, exit 2). The no-cache offline inventory succeeded and found managed Python 3.12.16 with SQLite 3.53.1.

```sh
sw_vers
uname -m
for x in git python3 python3.14 uv node claude codex; do "$x" --version; done
for x in yt-dlp youtube-transcript-notes deno bun qjs ffmpeg pytest ruff; do command -v "$x" || echo "$x absent"; done
uv --no-cache python list --only-installed --offline
p=$(uv --no-cache python find 3.12 --offline)
"$p" -c 'import sqlite3,sys; print(sys.version,sqlite3.sqlite_version)'
claude --help
codex exec --help
```

All names in the second loop absent from PATH. Python 3.9 and 3.14 importlib.metadata inventories found no yt-dlp, yt-dlp-ejs, youtube-transcript-notes, Typer, Pydantic, pytest or Ruff distributions. No inference about other environments. [EJS guidance](https://github.com/yt-dlp/yt-dlp/wiki/EJS) requires Node ≥22 and explicit --js-runtimes node, stricter than the notes README's 20+. Node alone does not demonstrate working EJS. [EJS](https://github.com/yt-dlp/ejs) reports Unlicense, with MIT and ISC components per yt-dlp. Review [third-party notices](https://github.com/yt-dlp/yt-dlp/blob/master/THIRD_PARTY_LICENSES.txt) and exact wheel or executable separately. Documented optional dependencies include certifi (MPL-2.0), requests (Apache-2.0) and websockets (BSD-3-Clause). See [installed wheel metadata and hashes](wheels.txt) for resolved distributions. This is a package metadata inventory, not an audit of every bundled file.

| Runtime | Local help confirmed | Documented skill roots |
|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/headless) | -p, --bare, --tools "", --no-session-persistence, --output-format json, --json-schema | [Project .claude/skills and personal ~/.claude/skills](https://code.claude.com/docs/en/skills) |
| [Codex](https://developers.openai.com/codex/noninteractive/) | exec, --sandbox read-only, --ephemeral, --ignore-user-config, --output-schema, --json, --output-last-message | [Repository .agents/skills and personal ~/.agents/skills](https://developers.openai.com/codex/skills/) |

Each root takes a name directory with [SKILL.md and name/description frontmatter](https://agentskills.io/specification). No install performed. Supply trusted instructions explicitly in isolated runs. Claude bare mode has managed exceptions. Codex read-only still permits reads. Help establishes syntax only. Test permissions, tool denial, inherited settings, network and auth boundaries before unattended use.
