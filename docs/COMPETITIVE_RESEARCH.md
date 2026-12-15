# Competitive research and build-versus-reuse decision

Status: desktop research, 2026-12-15. No repository was cloned, executed or benchmarked for this package. Feature observations are based on public documentation; absence of a documented feature is not proof of absence. Recheck current licenses and pin upstream revisions before adoption.

## Decision
Build an independent local-first CLI and portable analysis skills, not a fork. Reuse mature ingestion and model runtimes. Optimize for personal learning, open-source usefulness and demonstrable engineering, not commercialization or feature count. Revisit this decision if Phase 0 shows an existing tool satisfies the workflow with a small extension.

| Project | Documented capabilities | Decision / verification needed |
|---|---|---|
| [youtube-transcript-notes](https://github.com/ekelly95/youtube-transcript-notes) | Caption selection, timestamped readable text, provenance, CLI, skills, restartable bulk output | First candidate for normalization; verify raw caption preservation, segment IDs, machine-readable metadata, dependency footprint and license. |
| [source-to-skill](https://github.com/michalstrnadel/source-to-skill) | Multiple inputs, portable skills, source-linked segments and source-derived evaluations | Learn from evaluation and segmentation patterns; do not generate a skill per video by default. |
| [youtube-notes-fetcher](https://github.com/lidejun1987/youtube-notes-fetcher) | Obsidian integration, subscriptions, scheduled updates, Claude Code and other providers | Reference subscription workflow; avoid binding core to Obsidian. Verify pagination, date filtering and long transcript coverage. |
| [youtube-digest](https://github.com/projectbetterclass/youtube-digest) | Automated collection, digests, linked materials | Reference archive and batch workflow; avoid cloud ingestion and visual extraction initially. |
| [LearnCache](https://github.com/paolodit/learncache) | Local-first searchable learning archive, multiple media sources, structured notes | Reference human learning UX; avoid web app dependency. |
| [Fabric](https://github.com/danielmiessler/Fabric) | Reusable analysis patterns and transcript input | Reference separation of source and analysis; no framework dependency needed. |
| [youtube-knowledge-extractor](https://github.com/erikbuild/youtube-knowledge-extractor) | Timestamp-linked notes, raw transcript, citation verification | Additional close baseline for grounding. Inspect before inventing a verification algorithm. |

## Phase 0 protocol
1. Record each candidate's commit SHA, license, install instructions, OS/runtime requirements, active maintenance signals and any network/credential dependencies in `research/upstreams.md`.
2. Use 3–5 lawfully accessible or permissioned talks: short, long, automatic captions, manual captions, and a missing-caption case. Include one non-AI talk. Local fixtures should cover the same cases without YouTube access. Do not circumvent access restrictions.
3. Run direct yt-dlp and youtube-transcript-notes in separate environments with the same inputs. Measure success, raw preservation, timestamp alignment, duplicated words, lost text, time, dependency count, and failure classification. Save commands, versions, exit status, and redacted observations.
4. Compare at least one existing note workflow (LearnCache, Fabric, or another close candidate) against our initial prompt using the same allowed transcript and model where possible. Record differences in model/settings; do not call comparisons controlled if they are not.
5. Choose the simplest provider that preserves required provenance and does not impose unrelated product architecture. If none meets the requirements, implement a small deterministic VTT/SRT normalization layer on top of yt-dlp. No custom video downloader.
6. Document licenses at pinned revisions, attribution, transitive dependencies, and separate rights for test content. Never copy code without verifying permission. Add THIRD_PARTY_NOTICES when applicable.

## Decision gates
- If an upstream tool meets all P0 requirements with a small maintained integration, reuse it; if it meets the whole product goal, reconsider independent development.
- If automated YouTube acquisition is blocked or not permitted, ship local transcript import and manually supplied metadata first. Do not use proxies, browser cookies, or anti-bot circumvention as default fallbacks.
- Do not claim competitive superiority until a reproducible benchmark supports it. A simpler pipeline with good outcomes is an acceptable research result.

## Reference links for implementation
- yt-dlp: https://github.com/yt-dlp/yt-dlp ; EJS setup: https://github.com/yt-dlp/yt-dlp/wiki/EJS
- Agent Skills specification: https://agentskills.io/specification
- Claude Code headless usage: https://code.claude.com/docs/en/headless
- Codex docs: https://developers.openai.com/codex/
- YouTube terms: https://www.youtube.com/t/terms

These are upstream entry points; confirm exact current flags, permissions, installation paths and terms at implementation time.
