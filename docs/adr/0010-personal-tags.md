# ADR 0010 · Keep personal tags in their own file

Accepted by the maintainer: the design on 2026-12-21, its details on 2026-12-22

## Context

Tags are personal and change often. Archives are immutable, and `weekly.sqlite3` accepts only the versions it knows: raising its version would make 0.4.0 and older refuse to collect or delete in that workspace.

## Decision

1. **A separate file**, `.knowquarry/library.sqlite3`, private to the user, with its own version. Older versions ignore it. Reading progress may use it later.
2. **A tag belongs to a video** when its ID is known, so all its languages share it. Otherwise it belongs to the source.
3. **Its own short transactions, no workspace lock.** Tagging works during an analysis, a batch or a collection, and from two windows.
4. **Names** are plain text of up to 40 characters. Case and character width don't make a different tag; the first spelling is kept until it is renamed. A tag that nothing uses no longer exists.
5. **Counts are transcripts**, like the Library's other filters. A tagged video in two languages counts as 2.
6. **Deleting** a transcript drops a video's tags only with its last language. If any archive can't be read, they are kept, because it could be another language of the same video. Tags left behind by an older version match nothing and are never counted. They are removed at the next change, under the same condition. Until then they affect no name and no merge.
7. **A missing file means no tags yet.** It can't be told apart from a lost one. A file that is damaged, unreadable, foreign or from a newer version is reported and never overwritten; the Library works without tags.

## Alternatives

- **A new version of `weekly.sqlite3`** would lock 0.4.0 and older out of collecting and deleting.
- **A JSON file** would need its own locking to keep changes from two windows.
- **Tags inside the archive** would change immutable files and their checksums.
- **Tags on each transcript only** would have to be repeated for every language of a video.

## Evidence

All with synthetic libraries:

- The published 0.4.0 opened a tagged workspace, added and deleted transcripts, and left the tag file unchanged.
- With 3,000 transcripts, saving a tag took 3 ms, redrawing 70 ms, and deleting a transcript about 0.4 s, because the remaining ones are checked.
- Two processes tagging at once lost nothing.

## Consequences

- Restoring a transcript from Library Trash by hand doesn't bring back its tags.
- While an archive can't be read, the tags of a deleted video stay in the file. They come back if the video is fetched again.
- Search, Find evidence and Ask don't use tags. Using the Library's filters as their scope is a separate decision.
- There is no hierarchy, no automatic tagging and no tag command.

## Revisit when

Deleting a transcript takes more than a second on a real library, or something other than tags, such as reading progress, needs the file.
