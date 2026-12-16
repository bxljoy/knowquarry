# ADR 0006 · Separate source discovery from content acquisition

Proposed 2026-12-16 (M0). See the [research](../../research/source-access.md).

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
