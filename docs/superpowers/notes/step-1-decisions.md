# Decisions made while building step 1

Each line says what was decided, why, and what it costs if the choice was wrong. They were made during the build without asking, so any of them can be reopened.

1. Work in this checkout on branch channel-coach-design, no separate worktree — the user approved committing each task to that branch here — cost if wrong: the user's uncommitted .gitignore edit shares the working tree, so stage named files only.
2. T6 tests the request text; T9 adds an end-to-end check with real view counts in info.json — the promise is about what is sent — cost if wrong: none, coverage is wider.
3. Fetch_preview_images returns [(path, start second)], not bare paths — sheets are skipped on long videos, so each needs its own start time for a truthful label — cost if wrong: none, internal.
4. Per-video yt-dlp calls run inside the video's folder with plain file names instead of full paths — yt-dlp treats % in an output path as a template — cost if wrong: none.
5. The fakes run in-process by patching subprocess.run for the outside programs only, with thin executables for tests that need real commands (Tasks 9, 10) — stock Python takes 0.3-1 s to start here and the run tests make hundreds of calls — cost if wrong: argument-passing bugs a real subprocess would show; Task 9 keeps real-subprocess tests for that.
6. Ffmpeg's fps filter uses round=up — its default showed each whole-video frame about half a step late (5 s, or 17 s on long videos), so labels would have been wrong — cost if wrong: none, tested.
7. The sheet layout is a function, whole_video_sheets(duration) — the plan's two-hour test would otherwise need a two-hour clip — cost if wrong: none.
8. A cleaned answer carries only the evidence fields its kind has (at+quote, or sheet+cell) instead of every field with blanks — nothing reads the blanks — cost if wrong: none.
9. If the repeat request fails, keep the first label with those answers unknown — it's already paid for, and an account problem still stops the run on the next video — cost if wrong: a few unknowns.
10. Run tests call main() in-process with fake ffmpeg; three tests start it as a real program with real ffmpeg — speed — cost if wrong: covered by those three.
11. Run also refuses an account the person doesn't have, before anything starts — the plan only had argparse checks — cost if wrong: none.
12. A video labeled from preview images is redone when the person later chooses copies, which costs one more request each — they asked for cut counts, and the label's inputs changed — cost if wrong: up to 60 requests on a deliberate switch. *(Replaced later: see "Adding copies after a preview run".)*
13. Videos found without captions are not checked again on later runs — saves lookups — cost if wrong: captions added later are missed until the folder is deleted.
14. Outside programs run in their own session with no input, so Ctrl-C can't kill a request that's being billed and nothing can wait for typing — two hangs/losses found by tests — cost if wrong: after a hard kill, up to three helpers finish on their own.
15. "just run it" still gets the go-ahead message, and the agent waits — the plan let it carry on in the same turn, but agents then skipped the message 5 times out of 5 — cost if wrong: one extra question for someone in a hurry.
16. Added a marketplace description and the one-step install line, both suggested by `claude plugin validate` — cost if wrong: none. Not done: an icon (a warning only).
17. The whole-branch review happens before Task 11, not after — Task 11 needs the user's time and plan, so it should test the reviewed code — cost if wrong: Task 11's notes file isn't reviewed.
18. Adding copies after a preview run adds cut counts without buying new labels (replaces the Task 9 ruling) — cuts are counted by code — cost if wrong: those labels keep answers made from progress-bar images, which show less.
19. Too few captions now pauses and asks, instead of switching to habits by itself — habits can need more requests than the person approved — cost if wrong: one extra question.
20. Three failed copies in a row stop the run, and one or two are labeled from progress-bar images at the end — cost if wrong: a run stops that could have limped on.
21. Preview images are fetched with curl, not yt-dlp as the spec says — yt-dlp doesn't fetch single storyboard pieces, and every Mac has curl — cost if wrong: one more outside program to depend on.
22. Checklist wording, answer accuracy and the cut threshold stay as they are — step 2 measures them — cost if wrong: labels are redone in step 2.
23. Repeat questions reset to 10 on each resumed run — the spec says "per run", and scan prints the new range — cost if wrong: up to 10 extra requests per resume.
24. Failed or timed-out requests may be billed and are retried — the spec asks for one retry — cost if wrong: a few extra requests.
25. Captions added to a video later are missed until its folder is deleted — accepted in an earlier ruling — cost if wrong: one video left out.
26. Very long transcripts aren't shortened — Task 11 shows real sizes — cost if wrong: a multi-hour video fails with a reason.
27. YouTube's and Anthropic's terms — the user has decided; re-read before publishing — cost if wrong: the plugin can't be published as is.
28. Real tools matching the fakes, and how Claude Code ends a background run — checked in Task 11 — cost if wrong: found there.
29. No plugin icon; `yt-analysis/` not in `.gitignore` — a warning only, and the plan says leave that file alone — cost if wrong: none / results could be committed by accident.
30. The small channel is the user's own (@crichalchemist, 36 eligible, habits mode, 30–40 requests), not 40–80 as planned — @hnbmedia covers comparison, so both modes get tested — cost if wrong: comparison isn't tried on a small channel.

## Small issues left for later

- Caption lines such as `[Music]` count as speech, so a music-only video can be labeled, and words per minute reads slightly wrong.
- The opening sheet can hold 61 frames instead of 60 for some videos (seen on `uQlf3F3oKh8`). The extra frame is never accepted as evidence.
