# Step 1 live runs, 2026-12-21

Two real channels, run from a clean Claude Code setup with only this plugin installed, on a Max plan, with temporary video copies.

## Results

| | Small channel | Larger channel |
|---|---|---|
| Channel | @crichalchemist | @hnbmedia |
| Usable videos | 36 | 200 |
| Mode | habits, 30 videos | 30 strong and 30 weak |
| Quoted requests | 30 to 40 | 60 to 70 |
| Requests made | 33 to 41 (see below) | 70 |
| Labeled | 30 | 60 |
| Skipped, no captions | 3 | 3 |
| Copies that failed | 0 | 5, from a bug that is now fixed |
| Copies left on disk | 0 | 0 |
| Time | first part not timed; the resumed 22 videos took 172 s | 828 s, with the first label after 213 s |

- **Plan use:** the weekly limit went from 43% to 44% across both channels. The figure is rounded, and includes any other use of the plan at the time.
- **YouTube never slowed or blocked anything,** at about 63 lookups and 60 copies in 14 minutes. This was the design's biggest untested question. It's one run from one home connection.
- **All live labeling requests so far:** 110 to 118 of the 400 allowed, counting 4 before the build and 3 for the diagnosis below.

## Checks

- **Nothing was billed before the yes.** Claude ran `check` and `scan`, gave the account, request range and download notice, and stopped. There were 0 labels at that point.
- **Interrupting:** a stop signal at 5 labels. The 3 videos in progress were saved in 16 s, making 8. Claude reported partial results and asked before resuming.
- **Resuming:** 25 requests for the 22 videos left, 3 of them repeat questions. No video was paid for twice. The first part's repeat questions weren't counted, because Claude's shell skipped the counter. That's why the total is a range.
- **Cut counts against the opening sheets, 6 videos:** 5 looked right (0, 0, 1, 11 and 35 in the first minute) and 1 was wrong (`LwrpYqQQxY8`, below).
- **The channel owner's own check:** the counts for `uQlf3F3oKh8` (35) and `PbmwAUuX1EY` (23) look right.

## Found and fixed

- Links such as `youtube.com/name`, with no @, were refused.
- Upright videos had no cut counts, because the copy was chosen by height only. Rerunning filled in all 5 with 0 requests.

## For step 2

1. **Soft picture changes are missed.** `LwrpYqQQxY8` fades between about 12 drawings on a white background, and only 1 or 2 were counted. Use it when setting the threshold. Until then, cut counts for illustrated videos are too low.
2. **The checklist assumes someone is talking.** On the music channel, 29 of 30 videos were songs. Thirteen of 26 questions never got a yes, and 9 songs were marked as personal stories because of their lyrics. "Speech" counted lyrics too. The owner wants the plugin to cover both music and talking videos.
3. **Quotes from just after the first minute.** The larger channel had 15 unknown answers, 10 of them on "states the main claim". In the one case reproduced, the quotes were real but came from 1:02 and 1:14, so they were rightly refused. Marking the end of the first minute in the transcript might prevent this.
4. **Repeat questions ran out** on the larger channel: all 10 were used.
5. **Nothing is printed while videos are looked up,** which was the first 3.5 minutes of the larger run.
