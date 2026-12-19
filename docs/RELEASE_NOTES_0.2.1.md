KnowQuarry 0.2.1 makes **Scan & Collect** find recent uploads first instead of working through a channel's whole backlog.

- **Bounded scans:** Each scan takes a fresh listing of up to 100 entries per channel, checks likely recent uploads first, and stops at a fixed budget. Excluded Shorts don't take places in that listing.
- **Continue recent:** If a scan reaches its limit or you cancel it, resume the saved recent videos without listing the channel again.
- **Verify more history:** Older saved candidates are checked only when you ask. From the command line, `knowquarry collect --allow-collection --catch-up` lists more history first.
- **Late subtitles:** A recent upload without usable subtitles is checked again by later scans, at most once a day, for 7 days after publication.
- **Interrupted work:** A video interrupted by a rate limit, bot check, or yt-dlp problem can be retried on your next scan. Any access restriction still stops the whole operation.
- **Version flag:** `knowquarry --version` and `-V` show the installed version.

**Upgrade:** `uv tool upgrade knowquarry` or `python -m pip install --upgrade knowquarry`. Workspaces from v0.2.0 need no migration, and saved candidates are kept. Back up your workspace first.

**Limits:** A bounded scan does not prove complete channel coverage. Only a complete catch-up listing advances the coverage checkpoint, and that covers the listing, not exact dates or subtitle availability. Catch-up is available only from the command line. Automatic captions may contain errors. Batch AI analysis and scheduled collection are not included.

**Known issue:** The Library's language selector can show an outdated total, such as "All languages (0)", while closed. The transcript list, the menu's counts, and filtering are correct.
