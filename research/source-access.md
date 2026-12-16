# Source access research (M0)

Desk research only, 2026-12-16. No YouTube request, no API key, no download. Quotes are short excerpts from the pages named. The English YouTube Terms are a courtesy translation; local binding versions may differ. This is engineering research, not legal advice.

## Platform terms

| Source | Relevant text | Consequence |
|---|---|---|
| [YouTube Terms of Service](https://www.youtube.com/t/terms?hl=en&override_hl=1), Permissions and Restrictions, item 1 | Users may not "access, reproduce, download, … or otherwise use any part of the Service or any Content except: (a) as specifically permitted by the Service; (b) with prior written permission from YouTube and, if applicable, the respective rights holders; or (c) as permitted by applicable law" | Downloading captions or media needs one of those three grounds. Public availability or personal use is not one of them by itself |
| Same, item 3 | Users may not "access the Service using any automated means (such as robots, botnets or scrapers) except" for public search engines following robots.txt, with prior written permission, or as permitted by law | Automated fetching of YouTube pages is not a default permission |
| Same | "You may view or listen to Content for your personal, non-commercial use" | Covers watching, not automated copying |
| [API Services Terms](https://developers.google.com/youtube/terms/api-services-terms-of-service) §3.1, §16.3 | Access the API services only "by the means described in the Agreement"; "no rights or licenses are granted to reproduce or distribute audiovisual content" | The API is an authorized channel for API data, not a content licence |
| [Developer Policies](https://developers.google.com/youtube/terms/developer-policies) | Storage limits for API data (paraphrased, not verified verbatim: refresh or delete stored non-authorized data within 30 days); no downloading or storing audiovisual content without approval; no access to API data by technology other than the API services | Discovered metadata from the API needs a refresh-or-expire rule. **Verify the exact clauses before M3** |

## Discovery options

| Option | Facts | Assessment |
|---|---|---|
| **YouTube Data API v3** with an API key | [`channels.list`](https://developers.google.com/youtube/v3/docs/channels/list) accepts `forHandle`, with or without `@`, and public data needs no OAuth (1 unit). Its `contentDetails` gives the uploads playlist. [`playlistItems.list`](https://developers.google.com/youtube/v3/docs/playlistItems/list) pages through public playlists, 50 per page, 1 unit each. [Default quota](https://developers.google.com/youtube/v3/determine_quota_cost) is 10,000 units per day, reset at midnight Pacific time | The documented, authorized way to resolve handles and list uploads, with full history, so missed scans can be recovered. Costs the user a Google Cloud project and key, and brings the Developer Policies' storage rules |
| **Channel Atom feed** `https://www.youtube.com/xml/feeds/videos.xml?channel_id=…` | Documented only as the PubSubHubbub topic in the [push notifications guide](https://developers.google.com/youtube/v3/guides/push_notifications) (uploads and title or description updates; no deletion events; nothing on entry count or retention). Third-party sources report about 15 recent entries and occasional 404s for active channels | No key needed, but there's no handle resolution, only a recent window, and **polling it directly is not documented as permitted**. If a channel uploads more than the window between scans, the gap can be detected (the oldest entry is newer than the watermark) but not filled |
| Scraping channel pages for IDs or video lists | Falls under the automated-access restriction | **Not supported** |
| User-entered channel ID | No network needed to record | Always possible; IDs shown in channel "About" or share links |

## Acquisition options

| Option | Facts | Assessment |
|---|---|---|
| **Local import** | Implemented: TXT, MD, VTT, SRT, JSON with segments | Supported. The user is responsible for having the file lawfully |
| **Creator-provided transcripts** | The [publisher pilot](pilot.md) imported four publisher-hosted caption files byte-exact, under each publisher's own terms | Supported as user-supplied files. Direct fetching from named publisher sites would need a per-publisher terms check |
| **Official caption download** | [`captions.download`](https://developers.google.com/youtube/v3/docs/captions/download) "requires permission to edit the video's captions" and OAuth (`youtube.force-ssl` or `youtubepartner`), 200 units. [`captions.list`](https://developers.google.com/youtube/v3/docs/captions/list) lists public tracks with an API key (50 units) but can't download them | Only works for the user's own videos. Would need KnowQuarry to manage Google OAuth tokens, which conflicts with not managing OAuth credentials. **Not now.** `captions.list` can show *whether* captions exist |
| **yt-dlp** | Unlicense tool. Fetches YouTube captions by automated access to the Service ([earlier inventory](upstreams.md)) | **Not invoked or bundled by KnowQuarry.** Falls under the download and automated-access restrictions unless one of the three exceptions applies, and KnowQuarry can't establish that on the user's behalf. Revisit only with a documented authorization path |
| **Third-party transcript providers** | None evaluated | Open. Criteria: a written licence covering YouTube captions, terms permitting this use, and no circumvention |

## Unresolved questions

1. Whether polling the channel Atom feed outside PubSubHubbub counts as permitted use. Until answered, the feed isn't a default.
2. The exact Developer Policies storage clauses and their effect on keeping discovered titles and dates in the local queue.
3. Whether any transcript provider offers a licence that covers this use.
4. What a creator could grant to cover their own videos, and how a user would record it.
