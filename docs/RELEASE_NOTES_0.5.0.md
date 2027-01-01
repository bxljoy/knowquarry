KnowQuarry 0.5.0 helps you use what you have collected: ask your library a question, find evidence for it without AI, and filter and tag your transcripts.

- **Ask your library:** press **a** and ask in your own words. KnowQuarry finds evidence on your computer first. If you choose **Answer with AI…**, you see the question, the selected passages and exactly what will be sent, and nothing leaves your computer until you confirm. One confirmation sends one request to Codex or Claude Code. Each statement in the answer cites its passages, and **Enter** on a citation opens the note or transcript there. Statements whose citations don't hold are listed apart under **Unverified**. Answers are saved in your workspace, and you can reopen or delete them.
- **Find evidence without AI:** press **e** to list the passages that contain the key words of your question. Learning notes come first, then transcripts without a note. Words found nowhere are named, and weak results are marked. Nothing is sent.
- **Filter and sort the Library:** press **f** to filter by channel, learning note, publication date and tag, and to sort by title or date. The Library shows how many transcripts match.
- **Tag your transcripts:** press **t** to add or remove tags, and mark several rows with **Space** to tag them together. You can rename and merge tags. All languages of a video share its tags.

**Fixed**

- If macOS or Linux refuses access to part of a workspace, KnowQuarry says so and stops. Before, it could show an empty Library, hide a paused batch, or, with Python 3.14, analyze a transcript again that already had a note, or delete a transcript and leave its notes behind.
- Control characters in transcripts and AI answers, such as terminal escape sequences, no longer reach the screen. New notes are saved without them. Your existing files don't change.
- A transcript that fits on one line no longer opens as an empty page.
- When an AI answer is rejected, the message names the check that failed.

**Upgrade:** `uv tool upgrade knowquarry` or `python -m pip install --upgrade knowquarry`. Back up your workspace first. No migration runs, and upgrading changes no file in the workspace. Notes made with the same settings are still reused. A batch paused in 0.4.0 can be continued. Tags and saved answers go into new files in the workspace's `.knowquarry` folder.

**Going back to 0.4.0** works: it reads the same transcripts and notes, including ones made with 0.5.0, and ignores tags and saved answers. Its time estimate for a batch may count Ask requests too.

**Limits**

- A citation in an answer means that the passage was sent, not that it proves the statement. Open it to check.
- Find evidence and Ask match words and English word stems, not meaning. They use at most 24 passages from 12 sources for a question.
- Tags don't narrow Search, Find evidence or Ask. Filters are forgotten when you quit.
- Ask needs the terminal app. There is no command for it.

**Claude plan terms:** as in 0.4.0, Anthropic has not reviewed or endorsed using Claude Code with your plan through KnowQuarry, and whether its [terms](https://code.claude.com/docs/en/legal-and-compliance) cover a local tool like this is unresolved. This now also applies to Ask. Read the terms and decide for yourself. See [ADR 0005](https://github.com/bxljoy/knowquarry/blob/main/docs/adr/0005-runtime-authentication.md).

**Antigravity is not available yet.** The package contains code for Google's Antigravity CLI, but it is turned off and meant only for the maintainer's tests. You don't need to do anything.
