# Revisiting ADR 0006: yt-dlp, publisher sources and the Data API

> **Outcome 2026-12-17:** the maintainer chose yt-dlp as the first YouTube provider, dropped the Data API, and deferred publisher providers. See the [ADR 0006 amendment](../docs/adr/0006-source-access.md#amendment-2026-12-17-yt-dlp-acquisition-no-data-api). Section 8 below is the recommendation as written before that decision.

**For review, 2026-12-17, main `7eb3c15`.** Desk research plus offline inspection of the released yt-dlp package. yt-dlp 2026.12.12 and yt-dlp-ejs 0.9.0 were installed from PyPI into a throwaway environment, then `--help` and the YouTube extractor source were read. **No request was made to YouTube, Google APIs or any publisher.** Nothing was acquired, no key was created and no model was called. This is engineering research, not legal advice.

Each finding is tagged **[T]** technical, **[P]** platform terms or policy, **[C]** copyright or authorization, or **[D]** our own design choice.

## 1. Short answers

| Question | Answer |
|---|---|
| Can yt-dlp meet the discovery and transcript requirements? | **[T] Yes, with two technical caveats.** A flat channel listing has no exact publication date: you need one full extraction per candidate video. And YouTube extraction breaks often, so yt-dlp has to be kept current. |
| What needs authentication? | **[T]** Nothing for ordinary public videos. Login is needed only for private, members-only and age-restricted content, and the only login method is browser cookies, with a documented risk of an account ban. |
| JS runtime | **[T]** yt-dlp-ejs plus a JS runtime are "required for full YouTube support". Only deno (≥2.3) is enabled by default. Node ≥22 needs `--js-runtimes node`. With no runtime, yt-dlp falls back to a deprecated JS-less client. |
| Does KnowQuarry need the Data API? | **[T] No.** No requirement depends on it technically. It is one *authorized discovery channel*, which is a policy property. It does nothing for transcripts, which are the real bottleneck. |
| Why yt-dlp is excluded today | **[P]** The YouTube Terms restrict downloading and automated access. That restriction is the reason, and it is policy, not technology. The decision to exclude even a *user-installed, user-initiated* invocation is **[D]**, and stricter than most open-source peers. |

## 2. Technical feasibility [T]

### Discovery

The help text and source of yt-dlp 2026.12.12 show:

- **Channel listing.** `--flat-playlist` enumerates a channel's uploads tab without extracting each video ("some entry metadata may be missing"). Flat entries carry the ID, title, channel and duration. **They carry no publication date.** `timestamp` is filled only with the `youtubetab:approximate_date` extractor arg, and then it is parsed from relative text such as "3 days ago" (`extractor/youtube/_tab.py`).
- **Date filtering.** `--dateafter`, `--date` and `--match-filters "upload_date>=…"` need `upload_date`, which requires full per-video extraction. `--break-match-filters` stops at the first rejected entry. That is efficient, but it relies on the uploads tab being newest-first, which nobody guarantees. The Data API's uploads playlist doesn't guarantee that ordering either.
- **Incremental processing.** `--download-archive FILE` records processed IDs. `--break-on-existing` stops at the first known ID, and `--break-per-input` makes that per channel. These map directly onto watermark, overlap and dedupe.
- **Metadata only.** `--skip-download`, `-J`/`-j` and `--print`. The README's embedding section says not to parse normal stdout, to use `-J`/`--print`, and to wrap library output in `sanitize_info`. Extractor args "may be changed/removed … without concern for backward compatibility".
- **Live and upcoming items.** `live_status` and `is_live` are available as filter fields.

**Cost per weekly scan** for a channel with about 10 new uploads: one or two tab pages plus about 10 player extractions. The Extractors wiki gives the guest limit as "~300 videos/hour (~1000 webpage/player requests per hour)". KnowQuarry's volume is two orders of magnitude below that.

### Transcripts

- `--skip-download --write-subs --write-auto-subs --sub-langs 'en.*' --sub-format 'vtt/best'`. `--list-subs` shows manual and automatic tracks separately, so provenance (manual, ASR or translated) is visible. Exclude translated auto tracks explicitly.
- **Default clients** (`_video.py:144-146`):

  | Situation | Clients |
  |---|---|
  | With a JS runtime | `tv_samsung`, `visionos` |
  | Without one | `visionos` |
  | Logged in | `tv_downgraded`, `web` |

  These are **first-party YouTube device clients**: yt-dlp sends their client names and user agents.
- **PO tokens.** The PO Token Guide lists a *Subs* token as needed only for the `web` client. The source sets `SUBS_PO_TOKEN_POLICY` to not required for the default clients, with the comment "Premium users DO require a PO Token for subtitles". So **a logged-out, default-client subtitle fetch needs no PO token or plugin.**

### JS runtime and EJS

| Item | Fact | Source |
|---|---|---|
| Purpose | "yt-dlp needs to solve JavaScript challenges presented by YouTube using an external JavaScript runtime." EJS replaces the old JSInterp and PhantomJS approach. | EJS wiki, July 2026 |
| Runtimes | deno ≥2.3.0, the only one on by default. node ≥22.0.0, quickjs ≥2023-12-9 or QuickJS-NG, and bun ≥1.2.11 (deprecated) each need `--js-runtimes`. | EJS wiki, `--help` |
| How to get EJS | Bundled in the official executables. `pip install "yt-dlp[default]"` includes it. The pinned version "MUST match" yt-dlp's, or it can be fetched at runtime via `--remote-components`. | EJS wiki |
| Without a runtime | yt-dlp warns that "YouTube extraction without a JS runtime has been deprecated, and some formats may be missing" and falls back to the `visionos` client. | `_video.py:3095` |
| This machine | node v26.15.0 is present (needs the flag). deno, bun and qjs are absent. | `command -v` |

### Reliability and failure modes

| Failure | Mechanism | Handling |
|---|---|---|
| Extractor breakage | YouTube changes its clients and challenges. yt-dlp recommends the nightly channel and warns when a version is 90 days old. Stable releases are mostly monthly. | Report the yt-dlp version; treat breakage as a "tool outdated" state, not a missing transcript. |
| 429 and "Sign in to confirm you're not a bot" | Overuse and IP reputation. youtube-transcript-api says "YouTube has started blocking most IPs that are known to belong to cloud providers." | Stop and don't retry. Home connections only. **No proxy or cookie fallback.** |
| No captions | No manual track, and no ASR track (music, some languages, not yet generated). | `no_transcript_available`, distinct from `awaiting_acquisition`. Whether ASR appears late after upload is **unverified**: recheck later. |
| ASR quality | No punctuation or speakers. YouTube's auto VTT uses rolling duplicate cues (the earlier synthetic controls). | Prefer a manual track; label ASR; dedupe rolling cues on import. Never invent timecodes. |
| Restricted video | Age-restricted, members-only or private. | `requires_login`, terminal. We don't use cookies. |
| PO-token enforcement creep | The guide says enforcement is "rolling out" for playback. Subtitles are exempt for default clients today. | Possible future breakage. Monitor, don't work around it. |

None of this was measured live. Live reliability is unknown.

### How open-source tools integrate it

| Tool | Transcripts | Discovery | Blocking |
|---|---|---|---|
| fabric | `yt-dlp` subprocess, `--write-auto-subs --skip-download --sub-format vtt` | Data API key "only needed for comments, metadata, duration, and playlists" | Maps the bot check and 429 to friendly errors; cookies via passthrough args |
| youtube-transcript-notes (MIT) | yt-dlp; "Channel and search URLs are refused" | None | Bot check and 429 are classified. "There is no cookie or sign-in option … deliberately." Waits 1 s between videos and stops after two refusals |
| youtube-transcript-api (MIT) | Its own client of an "undocumented part of the YouTube API" | None | Recommends rotating residential proxies |
| LangChain YoutubeLoader (repo archived) | youtube-transcript-api | Data API, OAuth | — |
| Open WebUI | youtube-transcript-api | None | Proxy setting |

**Pattern:** every tool that gets transcripts uses an unofficial path. None uses the Data API for transcripts, because it can't. The Data API appears only as optional discovery. youtube-transcript-notes is the closest to our posture: yt-dlp only, no cookies and no proxies, stopping on refusal.

## 3. Platform terms [P]

| Source | Text | Bearing on us |
|---|---|---|
| YouTube Terms (dated 5 Jan 2022), Permissions and Restrictions, item 1 | No "access, reproduce, download …" except as permitted by the Service, with written permission, or as permitted by law | Fetching caption files is downloading Content. |
| Same, item 2 | No "circumvent, disable, fraudulently engage, or otherwise interfere with … security-related features" | **Clearly in scope:** PO-token minting (BotGuard attestation), cookie reuse to pass bot checks, proxy rotation. **Contested:** client impersonation and EJS challenge solving, which are part of yt-dlp's *default* operation and can't be switched off except through the deprecated JS-less path. |
| Same, item 3 | No access "using any automated means … except" search engines, written permission, or law | Any yt-dlp run, and also undocumented Atom polling. |
| Developer Policies III.D.1 (verbatim) | Exactly one API Project per API Client; don't embed credentials in open-source projects | For a public open-source CLI, every user has to create their own Google Cloud project, and how that fits "one project per API Client" is still unsettled. |
| Developer Policies III.E.6 and III.I.14 (*summary; full page truncated, verify verbatim*) | API Clients must not scrape YouTube or use "any technology other than YouTube API Services to access or retrieve API Data" | **Once KnowQuarry is an API Client, adding yt-dlp is a policy breach on top of the ToS issue.** The two approaches can't coexist in one product. |
| Developer Policies III.E.4 | Non-Authorized Data: delete or refresh after 30 days | Only binds us if we use the API. |

A tool's licence (Unlicense), a public video and personal study are not among the three exceptions. GitHub's 2020 reinstatement of youtube-dl concluded the project "was not circumventing a technical protection measure". That is a **copyright-law (DMCA §1201)** conclusion. It is not a finding that use complies with YouTube's Terms.

## 4. Copyright and authorization [C]

Separate from the platform terms. A creator's manual captions are part of their work. Auto-captions are derived from it. Keeping a local copy for study, and sending it to a model provider, are two separate uses, and whether each is allowed depends on jurisdiction (fair use, TDM exceptions and opt-outs). We don't decide that. Complying with YouTube's Terms doesn't clear copyright, and a creator's licence doesn't satisfy YouTube's Terms for fetching from YouTube. A **publisher-hosted file under published terms**, such as MIT OCW or AI Engineer's data guide, is the only route where both questions have a documented answer.

## 5. What blocks what

| Limitation | Type |
|---|---|
| No exact dates in flat listings; one extraction per video | [T] |
| Rate limits, bot checks, cloud-IP blocks | [T], enforced by the platform |
| JS runtime and EJS dependency, frequent updates | [T] |
| Private, members-only and age-restricted content needs a login | [T] |
| Downloading and automated access need permission | [P] |
| PO tokens, cookies and proxies to defeat blocking | [P] item 2, and the maintainer's own hard line |
| Data API: one project per client, storage limits, no scraping alongside it | [P], only if we adopt the API |
| Retaining transcripts and sending them to a model | [C] |
| No yt-dlp invocation even when the user installs it and starts the run | [D] |
| Data API chosen as *the* discovery method | [D]; the requirement is discovery, not the API |
| Session-only API metadata (stricter than the 30-day refresh) | [D] |
| No Atom polling: not *documented*, and no prohibition found beyond ToS item 3 | [D] / [P] |
| Wizard never mentions yt-dlp | [D] |

## 6. Three providers compared

| | Minimal yt-dlp provider | Official publisher provider | YouTube Data API provider |
|---|---|---|---|
| Discovery | [T] Yes: handle, uploads, IDs; exact date per extraction | [T] For that publisher's catalogue only, e.g. AI Engineer's talk index with YouTube IDs. Coverage and lag unverified | [T] Yes: exact `videoPublishedAt`, documented pagination |
| Transcripts | [T] Yes: manual and ASR, timed | [T] Yes, where published (byte-exact in the [pilot](pilot.md)) | **None.** `captions.download` needs edit rights |
| Setup | User-installed yt-dlp, deno or node ≥22 | None | Google Cloud project, key, `YOUTUBE_API_KEY` |
| Authentication | None for public videos | None | API key, no OAuth |
| Maintenance | High: tracks YouTube changes | Low per publisher, but per-publisher code | Low, a stable contract |
| Platform terms | [P] Restricted (items 1 and 3); default operation touches item 2's contested zone | No YouTube access at all | [P] Authorized for metadata, with Developer Policies obligations |
| Copyright | [C] Unresolved, the user's own judgement | [C] Documented by publisher terms (scope still to check: retention, model use) | n/a (metadata) |
| Coverage | Any public channel | One publisher at a time | Any public channel, but discovery only |

## 7. Does KnowQuarry need the Data API?

**No, not for M3.** Its value is policy legitimacy for *discovery*. In return it adds Google Cloud setup, the III.D.1 open-source question, storage rules, and a ban on mixing in yt-dlp. Discovery alone also produces a list of videos that are all `awaiting_acquisition`, with no way to fill them. The user's stated constraint is no Google Cloud configuration without a concrete technical requirement, and none was found. Keep the API as a possible future discovery provider behind the same interface, not as M3's foundation.

## 8. Revised M3 recommendation

1. **Provider interface first [D].** `DiscoveryProvider` returns video references (provider, video ID, channel, date plus a date-quality flag: exact, approximate or unknown). `TranscriptProvider` returns a file plus its provenance (origin, track kind, permission basis). Attaching a transcript stays as already designed: a `local:<sha256>` artifact plus a `youtube:<id>` reference.
2. **Manual provider (no network).** Paste a video URL or ID into a subscription or the Library, then attach a file. This makes `awaiting_acquisition` work end to end.
3. **AI Engineer publisher provider.** Discovery *and* transcripts from the publisher's documented data index, keyed by YouTube ID. It covers the actual target channel with no Google configuration and no YouTube access. Before enabling it, confirm the scope of the [AI Engineer terms](https://ai.engineer/tos) for local retention and model use. The live check needs separate approval.
4. **Data API: dropped from M3.** No key, no wizard step.
5. **yt-dlp provider: your call, recorded as an ADR 0006 amendment.** Technically it is the simplest general solution. The obstacle is [P] item 1 and item 3, and no pilot can resolve that. If you accept it as a user-initiated, user-installed tool for public videos, the minimal form is:
   - **Invocation:** run the user's own `yt-dlp` as a subprocess; don't bundle or depend on it. Use `--ignore-config --no-plugin-dirs`, which blocks PO-token plugins and any cookie config, and pass `--no-cookies`. No `--cookies-from-browser`, `--proxy` or `po_token` args. Results come back as `-J` / `--print` output.
   - **Content:** subtitles only (`--skip-download`). Request a manual track first, then ASR, in the original language; exclude translated tracks.
   - **Pacing:** started per video or as a small batch by the user. Use `-t sleep`, and stop the batch on the first 429 or bot check with no retry.
   - **Updates and tests:** report the yt-dlp version and staleness. CI uses fixtures only, and no live YouTube run happens without separate approval.
   - **Lines that remain:** these rules keep us out of PO tokens, cookies and proxies. They do **not** remove yt-dlp's default client impersonation and challenge solving.

   If you don't accept it, ADR 0006 stays as it is for acquisition, and items 1 to 3 still deliver M3.

## Not verified

- No live behaviour: success rates, ASR availability lag, ban thresholds.
- Developer Policies III.E.6 and III.I.14 come from a truncated fetch; quote them verbatim before relying on them.
- AI Engineer catalogue coverage of new uploads, and its terms' scope for model use.
- The yt-dlp README option reference was read from `--help`, not the full README.
