# ADR 0006 · Separate source discovery from content acquisition

Proposed 2026-12-16 (M0). See the [research](../../research/source-access.md).

**Amended and accepted 2026-12-17.** The [amendment](#amendment-2026-12-17-yt-dlp-acquisition-no-data-api) below supersedes decisions 2, 3, 5 and 6. The original text is kept as a record.

## Context

Channel subscriptions and incremental discovery are core requirements. Getting transcripts from YouTube is a different question: the YouTube Terms restrict downloading and automated access except as permitted by the Service, with written permission, or as permitted by law. The only official caption download API requires edit rights on the video. Public availability, personal learning, non-commercial use, installing an external tool, or a disclaimer do not establish permission.

## Decision

1. **Two responsibilities.**
   - *Discovery* finds new videos and records minimal metadata: video ID, channel ID, title, publication time.
   - *Acquisition* attaches a transcript.
   - Discovery never fetches content, and acquisition never needs discovery.
2. **Discovery uses the YouTube Data API v3** with a user-supplied API key read from the `YOUTUBE_API_KEY` environment variable and never stored in configuration. Handles resolve through `channels.list?forHandle`. Uploads are listed through the uploads playlist with `playlistItems.list`, paginated back to the watermark minus the overlap, so missed scans are recovered. The expected cost is a few units per channel per scan, against a default quota of 10,000 per day.
3. **Without a key,** a subscription can still be recorded by channel ID, and discovery reports that it's not configured. The channel Atom feed is **not** a default discovery method until the question in the research is answered. Channel pages are never scraped.
4. **A discovered video without a transcript is `awaiting_acquisition`.** It is neither failed nor queued for analysis. It enters the analysis queue only once a transcript is attached.
5. **Supported acquisition methods:**
   - local import;
   - a creator-provided transcript file, attached by the user to a discovered video, which keeps the `youtube:<video ID>` identity and its provenance.
6. **Not supported:**
   - invoking or bundling yt-dlp or any other YouTube downloader;
   - YouTube caption download through OAuth;
   - cookie extraction, proxy rotation, or any access-control bypass.

   The setup wizard neither checks for nor suggests `yt-dlp`. `doctor` keeps its existing PATH report for backward compatibility.
7. **Storage.** Discovered metadata is minimal and is refreshed on each scan. The retention rule follows the exact Developer Policies clause, verified before M3.
8. **Onboarding and local learning never depend on discovery or acquisition.**

## Consequences

- Subscriptions work early, and they're honest: users see what's new and what each video is waiting for.
- Learning from a subscribed video still needs a transcript the user can lawfully provide. That is friction, and the UI must explain it plainly rather than hide it.
- An API key is extra setup. The wizard explains it as optional and skippable.

## Revisit when

- YouTube documents feed polling.
- A licensed transcript provider is identified.
- A creator authorization path is defined.
- The platform grants permission.

Any new acquisition method needs its own ADR amendment.

## Amendment 2026-12-17: yt-dlp acquisition, no Data API

Based on the [yt-dlp reassessment](../../research/yt-dlp-reassessment.md). Decisions 1, 4 and 8 stand. Decisions 2, 3, 5 and 6 are replaced as follows.

### Decision

1. **Discovery and acquisition stay separate,** each behind a small, focused interface. A discovered video is never treated as an acquired transcript.
2. **The YouTube Data API is not used in M3.** There's no Google Cloud project, API key, OAuth or `YOUTUBE_API_KEY`. No requirement depends on the API technically, and it can't supply transcripts. It remains a possible future discovery provider.
3. **yt-dlp is the first YouTube provider,** for both acquisition (M3.1) and channel discovery (M3.2). KnowQuarry runs the user's independently installed `yt-dlp` executable as a subprocess. It doesn't bundle, install, import or depend on yt-dlp's Python implementation, so yt-dlp can be upgraded independently.
4. **Minimal invocation.**
   - **Isolation:** external configuration files, plugins and remote components are disabled.
   - **Content:** subtitles only. Video and audio are never downloaded. A manual track is preferred. The automatic track in the video's original language is the fallback, and machine-translated tracks are never chosen.
   - **No access workarounds:** no cookies, login, proxy configuration, PO tokens or other access-control workarounds.
   - **Pacing:** requests are paced, one acquisition runs at a time per workspace, and a run stops at the first access restriction or anti-bot response without retrying.
   - **Interface:** structured JSON output is read; human console text is used only to classify errors.
5. **Manual import is unchanged** and remains the path for any transcript the user obtains another way.
6. **Provenance.** The original subtitle bytes are archived content-addressed (`local:<sha256>`) together with the video reference, track kind and language, and the yt-dlp version that produced them.
7. **Tests** use offline fixtures. A live acquisition smoke test needs permitted content and separate maintainer approval.
8. **Still not supported:** cookie extraction or reuse, login integration, proxy rotation, PO-token providers, impersonation options beyond yt-dlp's own defaults, and media download. Also deferred: publisher-specific integrations, RSS providers and a generic plugin framework.

### Considerations, kept separate

**Technical feasibility.** yt-dlp can resolve channels, list uploads and fetch manual and automatic subtitles for public videos without an account. Caveats:
- A flat channel listing has no exact publication date, so exact dates need one extraction per video.
- Full YouTube support needs yt-dlp-ejs and a JavaScript runtime: deno ≥2.3, which is on by default, or Node.js ≥22 enabled explicitly.
- YouTube changes break extraction often, so yt-dlp needs regular updates.
- Rate limits, bot checks and blocks on cloud IP addresses are expected failure modes.

**YouTube's Terms of Service.**
- **What the Terms restrict:** downloading Content and access by automated means, except as permitted by the Service, with prior written permission, or as permitted by law.
- **What yt-dlp does by default:** it presents itself as first-party YouTube clients and solves YouTube's JavaScript challenges. That may raise unresolved questions under these restrictions and under the restriction on interfering with security-related features.
- **What doesn't settle it:**
  - personal or non-commercial use;
  - KnowQuarry being open source;
  - the user starting the run, or installing yt-dlp themselves;
  - yt-dlp's licence.

  None of these establishes authorization. GitHub's 2020 reinstatement of youtube-dl was a copyright-law (DMCA §1201) conclusion, not a ruling on compliance with the Terms.

**Copyright and content authorization.** Separate from the platform Terms. Keeping a transcript locally and sending it to a model provider are distinct uses whose permissibility depends on the rights holder's grant and the user's jurisdiction. KnowQuarry doesn't determine either.

**KnowQuarry's product and engineering decisions.**
- **Supported use:** acquisition is supported for content the user has the necessary permissions to acquire and use. The interface says so before each acquisition, and the user is responsible for that judgement.
- **Our own choices:** no Google configuration, the external-executable boundary, the hardening flags, stopping without retry, and archiving the original bytes. These are engineering choices, not legal conclusions.

### Consequences

- Single-video ingestion works with one user-installed tool and no Google setup.
- Acquisition can break when YouTube changes. The doctor and wizard report the yt-dlp version, its age, EJS and the JavaScript runtime, and give upgrade instructions.
- The unresolved platform-terms question stays visible in this ADR and in the interface instead of being treated as settled.

### Revisit when

- YouTube grants permission, publishes an acquisition API, or changes its Terms.
- yt-dlp needs PO tokens or cookies for subtitles on its default clients. This provider then stops working rather than adding workarounds.
- A licensed transcript or publisher source is preferred for a channel.

## Amendment 2026-12-17 (second): installation with explicit approval

This clarifies decision 3 of the first 2026-12-17 amendment. yt-dlp remains an optional external tool that the user installs and upgrades independently. It isn't a KnowQuarry package dependency, and local-file use never needs it.

### Allowed

- **One command, after approval.** The setup wizard, Settings, the dashboard and the Library's YouTube entry share one dialog. If yt-dlp is missing from PATH and uv is available, that dialog may run exactly `uv tool install 'yt-dlp[default]'`.
  - The full command is shown first, and it runs only after the user confirms it.
  - It runs without blocking the interface, shows its output, and can be canceled.
  - It is reported as successful only if detection then finds a compatible yt-dlp.
- **Manual instructions and skipping** are always available instead. A skipped setup can be enabled later in Settings without resetting the configuration.

### Still prohibited

- bundling yt-dlp, or making it a package dependency;
- installing without the user confirming that exact command, or installing automatically;
- replacing an existing installation, or upgrading one;
- using sudo, changing PATH or shell configuration, or installing Node.js, deno or uv;
- running user-supplied commands. Only the fixed argument list above is run.

Revisit if another installer or tool is proposed: each needs its own amendment.

## Amendment 2026-12-17: subscription-level Scan & Collect

Accepted. Supersedes any requirement to select or confirm each video before M3 acquisition. The source-access, tool isolation, stop conditions, and content rights boundaries above are unchanged.

A **subscription** is a saved channel and its collection preferences. A **collection operation** is a user-started scan and subtitle acquisition for one subscription or all enabled subscriptions. Discovery identifies candidates; acquisition obtains subtitles only. Neither starts analysis.

- **Authorize the scope once per operation, not once per video.** The action makes clear which subscriptions it covers, that it fetches subtitles, and that only content the user is permitted to acquire is in scope. Confirm the scope once when permission needs to be established or the batch warrants confirmation; for a large collection, show the aggregate plan before fetching subtitles. A saved subscription or a public video is not permission. If the necessary permission does not cover the whole channel, narrow the permitted scope or leave the uncovered items uncollected. A confirmation records the user's decision; it does not grant rights.
- **Collect automatically within that scope.** Scan, filter, deduplicate, then acquire and archive eligible subtitles sequentially with the existing pacing. Preserve completed work and pending items across failures, cancellation, and operation limits. Stop the entire operation at the first access restriction, anti-bot block, or rate limit; do not retry or continue on to another subscription in that operation.
- **Keep analysis separate.** Collected transcripts appear in the Library with their provenance. The existing per-source AI consent is unchanged; model-backed batches belong to M4. Unattended collection is not part of M3 and remains subject to source-access policy in M5.

See the [M3 implementation and acceptance plan](../IMPLEMENTATION_PLAN.md#m3--subscription-collection-planned).
