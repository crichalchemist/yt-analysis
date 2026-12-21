# yt-analysis redesign: from channel report to channel coach

Status: approved 2026-12-21, including temporary downloads (step 4), the three-part playbook, macOS only, and the test budget.
Date: 2026-12-20

## Intent

Someone points the plugin at a YouTube channel they admire. The plugin works out the channel's message, niche, performance and best practices, then helps that person use similar methods on their own videos.

The current plugin stops halfway. It studies only a channel's most-viewed videos, so it can't tell what sets them apart from the rest, and it ends with a report about someone else's channel. Several of its documented steps also crash, and its hardcoded model has been retired.

**Who it's for:** anyone who installs the plugin in Claude Code, whether or not they already have a channel.

## Goals

1. It installs and runs on someone else's computer without an API key.
2. It compares strong videos with weak ones from the same channel, and backs each claimed method with evidence.
3. It covers how videos are edited and paced, as well as what they say.
4. It learns about the person through a few questions, and from their own channel if they have one.
5. It leaves them with up to 5 methods or ideas, clearly graded, and a plan for their next three videos.
6. An interrupted run picks up where it stopped and never pays twice for the same label.

## Non-goals for the first version

- Shorts and livestreams.
- Claude Desktop. The MCP server is removed.
- Comparing several channels at once.
- Music and sound effects.
- Videos without captions. They are skipped and counted.
- Windows and Linux. Version 1 is tested on macOS only. Avoid Mac-only code where that costs nothing, but promise nothing.

## Anti-goals

The redesign has failed, even if it runs, when it:

- copies the channel's titles, scripts or wording into the person's plan
- says a method *causes* views; the evidence only shows that strong videos use it more often
- presents weak evidence as a proven method in order to reach a number
- gives advice before asking about the person
- spends the person's plan or API credit before saying which one, and roughly how much

## Approaches

**A. Everything in the conversation.** The Claude session reads the videos and writes the advice itself. Simplest to build, but long transcripts fill the session, results vary from run to run, and nothing can be resumed.

**B. Everything in scripts.** Scripts pull, label, compare and write the playbook. Repeatable, but the playbook is a one-shot document written without a real conversation with the person.

**C. Scripts for evidence, conversation for coaching (picked, leaning toward B).** Scripts pull, label, compare and write the channel report. The Claude session interviews the person and writes a playbook they can discuss and change. Scripted model calls run on the person's own Claude subscription.

C was picked because counting should be repeatable and advice should be a conversation. The cost is two parts to maintain, joined by one evidence file.

## What the person sees

Numbers are invented.

```
/yt-analysis:analyze @woodshopchannel

Scanned 412 videos. Comparing 30 strong and 30 weak.
Billed to: your Claude Max plan, 60 to 75 requests.
Downloads a tiny temporary copy of each video. Start? y

While that runs: what's your topic, who's it for, and do you
have a channel?

MESSAGE       "You can build this with cheap tools"
NICHE         Beginner woodworking, small spaces
PERFORMANCE   Typical video 40K views; the strong group is mostly
              project builds (19 of 30, against 6 of 30 weak)
EDITING       New shot every 6 seconds; 172 words a minute
WHAT STRONG VIDEOS DO DIFFERENTLY
              2 methods and 3 ideas worth testing, with evidence

Saved: channel report, your playbook, your next three videos
```

A playbook entry:

```
METHOD 1: Show the result before the setup
  Evidence     21 of 30 strong videos, 8 of 30 weak ones
  Confidence   Medium: strong pattern, but not proof it causes views
  You today    4 of your last 20 videos do this
  Your version Open on the finished shelf, then rewind to the lumber
  Try it on    "I built a bookshelf with 3 tools"
  Watch for    Fewer viewers leaving in the first 30 seconds
```

"You today" appears only when the person has a channel.

The playbook has three sections, always kept apart. This replaces an earlier target of 3 to 5 methods.

| Section | What qualifies | What it tells the person |
|---|---|---|
| Methods | Medium confidence | Strong videos clearly do this more often |
| Worth testing | Low confidence | Might be a real pattern, might be luck |
| House habits | In at least 80% of the videos labeled | This is how the channel works, with no sign that it drives views |

Methods and "worth testing" together hold at most 5 entries. Honest evidence won't always supply 3 to 5 methods. When there are few or no methods, the playbook says so and leans on the other two sections.

Each of the next three videos gets a title, an opening and an outline, on the person's own topic. It names what it borrows and which section that came from.

## How it works

```
scan ──> choose ──> fetch ──> watch ──> label ──> compare ──> channel report
(listing) (strong/   (captions, (cuts,    (claude -p, (plain     + evidence file
           weak)      thumbnail, pace,     one per     code)          │
                      stats)     frames)   video)                     ▼
                                                      interview ──> playbook +
                                                      (session)     next three videos
```

The scripts own everything up to the evidence file. The skill calls them, runs the interview and writes the last two documents. The command line can run the scripts without the skill and stops at the channel report.

### 1. Check and scan (nothing billed)

- Confirm that Python, yt-dlp, ffmpeg and `claude` are installed and that `claude` is signed in. Also check that yt-dlp has its JavaScript helper (a runtime such as deno, plus yt-dlp's solver scripts); without it, yt-dlp warns that some YouTube formats may be missing. Judge this by what yt-dlp itself reports, not by whether a package is installed. If something is missing, name it and give the command that fixes it, for whichever package manager the person has.
- Read `claude auth status` to learn which account will be billed. That output includes the person's email and organization: never store, log or show them.
- If `ANTHROPIC_API_KEY` is set, Claude Code uses it instead of the subscription. Offer both choices, and remove the key from the scripts' `claude` calls if the person picks the subscription.
- Read the channel's regular-videos listing in one request. It gives a title, length, approximate views and approximate date for each video.
- Show the account, the number of requests and the download notice, then wait for a yes.

### 2. Choose strong and weak videos

- **Eligible:** regular videos with a view count, at least 30 days old, limited to the 200 most recent, so the advice reflects how the channel works now.
- **Score:** a video's views divided by the median views of its 20 nearest eligible neighbors in upload order. Order is used because the listing rounds older dates to the year.
- **Group size:** a quarter of the eligible videos, at most 30.
- **Filling a group:** start from the highest score (or the lowest, for weak) and work inward, passing over videos without captions. Never go past the top or bottom third.
- **Too few:** with fewer than 40 eligible videos, or fewer than 10 in either group, skip the comparison. Label up to 30 recent videos and report house habits only.

### 3. Fetch

- For chosen videos only: captions with timestamps, the original thumbnail, exact date, views, likes, comments, chapters, and the "most replayed" graph when there is one.
- Use captions in the video's original language, not only English. Prefer captions the creator wrote over automatic ones.
- Never read browser cookies without asking. The current code does this on its own when a video is blocked.

### 4. Watch

YouTube's terms don't allow downloads without permission. The user knows this and chose temporary copies anyway, because cut counts need them. People who install the plugin get the same choice.

- Download the smallest silent copy of each chosen video, measure it, make the frame sheets, then delete the copy. Delete leftovers from an interrupted run too.
- **Measured by code:** shots per minute, scene changes in the first minute, and words per minute from the captions. Compare frames a quarter of a second apart, because comparing neighboring frames misses animated transitions.
- **Frame sheets for Claude:** one frame per second for the first minute, and one every ten seconds for the whole video. They go in the same labeling request as the transcript.
- **Before the first run,** tell the person that the plugin downloads temporary copies and what YouTube's terms say. Let them choose preview frames instead.
- **Preview frames** are the images YouTube shows on its progress bar, about five seconds apart in testing. They show what's on screen but can't support cut counts. Use them when the person chooses them, or when a download fails. A video without a cut count is left out of the pacing comparison.

Preview frames are also fetched with yt-dlp, outside YouTube's player, so they reduce the terms problem but don't remove it. For someone who chooses them, pacing means speaking speed alone, and the report says so.

### 5. Label

- One `claude -p` request per video, with the title, thumbnail, frame sheets and full timestamped transcript. The current code cuts transcripts at 6,000 characters; an 11-minute test video had 11,072.
- The request never includes views, likes, or whether the video is strong or weak.
- Two kinds of answers:
  - **Checklist:** yes/no questions, the same for every video, covering the opening, structure, title, thumbnail, what's on screen and how the speaker addresses viewers.
  - **Description:** core message, topic and intended viewer in short text, plus a format picked from a fixed list so that code can count it.
- **Checklist questions must be concrete.** "Is a price said in the first minute?" works; "What type of hook is this?" doesn't.
- **Evidence:** a yes about speech carries a quote and timestamp, and code confirms that the quote appears in the transcript, within the time window the question asks about. A yes about visuals names the frame. If a quote fails, ask again about that question only, at most 10 times per run. After that, record "unknown" and leave the video out of that question's count.
- Save each label as it arrives. Reuse it unless the checklist or the video's inputs have changed.

**Checklist quality, settled while building.** Start with about 25 candidate questions and at least 10 videos from at least 3 channels, labeled 5 times each. A question stays only if it passes both checks:

- **Repeatable:** at least 95% of its answers match the most common answer for that video.
- **Correct:** a stronger model, given the transcript and frames, agrees with at least 90% of the answers. The user is offered a sample to spot-check.

Rewrite questions that fail, and don't ship with fewer than 10. Because labels are made without knowing which group a video is in, leftover errors should mostly hide real differences rather than invent them.

### 6. Compare

- For each checklist item, count how many strong and weak videos have it.
- Measured values (shots per minute, words per minute, video length, title length) become yes/no by splitting at the median of all compared videos.
- Test each gap by shuffling the strong/weak tags 1,000 times:
  - **Medium confidence:** the gap is at least 20 points and larger than the *biggest* gap found anywhere on the checklist in 95% of shuffles.
  - **Low confidence:** the gap is at least 20 points and beats 95% of shuffles for that item alone. In a simulation with no real differences, 37% of runs still produced at least one of these, so they are never called methods.
- There is no "High". One channel's public numbers can't justify it.
- A habit more common in weak videos can become a "stop doing this" entry.
- If a method appears mostly within one format, its entry says so.

### 7. Channel report

One further scripted request turns the descriptions and numbers into the message and niche sections. The numbers come from code and are never retyped by the model. The report states how many videos were scanned, compared, skipped or failed.

### 8. Interview and playbook

- While the scripts run, ask one question at a time: their topic, who it's for, what they want from the channel, what limits them (time, gear, being on camera), and whether they have a channel. Save the answers and reuse them next time, after confirming they still hold.
- If they have a channel, say how many extra requests it takes, then label up to 20 of their recent videos with the same checklist. Use this only for "You today", not to rank their videos.
- Choose entries that fit the person, not just those with the widest gaps. Say why a strong method was left out.
- Then discuss it. The person can reject an entry or change a video plan, and the files are updated.

## Running on the person's own Claude login

- Scripts run the person's own installed, unmodified `claude`. They never read, store or pass on login tokens. The plugin is never run as a hosted service on someone's subscription.
- Calls use `--safe-mode`, `--strict-mcp-config`, `--tools ""`, `--no-session-persistence` and `--json-schema`. They must not depend on `--bare`, which ignores the subscription login. The docs say it will become the default for `-p`, so check for this when Claude Code updates.
- Use the `sonnet` alias, not a dated model name, so a retired model can't break the plugin again. Record the model that answered.
- Treat transcripts and frames as untrusted content. The labeling calls have no tools.
- **Spotting a failure:** go by `is_error` or a non-zero exit. The `subtype` field still says "success" on a failed sign-in.
- **One video fails:** record it, move on, and retry it on the next run.
- **The account fails:** stop on a sign-in or usage-limit error, or after three failures in a row. Keep what's done and say how to resume.
- **Usage limits:** each finished request reports how much of the plan's limit is used. Check it after the first label, and pause to ask if more than 90% is gone. How `claude -p` reports a limit reached mid-run is **unverified**; the three-in-a-row rule covers it.
- Run three requests at a time. That worked in testing; the docs give no limit.

**Terms:** Anthropic's docs let people use their own subscription in Claude Code, and don't let developers route other people's requests through subscription logins. Running the person's own copy on their own computer appears to fit, but the docs don't mention plugins that do this. Re-read them, and YouTube's, before publishing widely.

## Packaging

- The person installs yt-dlp and ffmpeg; everything else is Python's standard library. Setup supports both Mac package managers:
  - **Homebrew:** `brew install yt-dlp ffmpeg`. Its yt-dlp includes the JavaScript helper.
  - **MacPorts:** `sudo port install yt-dlp-ejs +python315 yt-dlp ffmpeg`. The variant matters: on 2026-12-20, yt-dlp defaulted to Python 3.15 and its helper to 3.14, so a plain install leaves yt-dlp unable to see the helper. Recheck this before release, since the defaults will change. Claude Code doesn't install Python packages for plugins, so each one would be a manual step.
  - `anthropic` is replaced by `claude -p`, and `mcp` goes with Claude Desktop.
  - DuckDB is replaced by Python's built-in SQLite.
  - `webvtt-py` is replaced by a small caption reader.
  - Whisper is dropped, along with transcribing videos that have no captions.
- Support Python 3.9 and later, since that's what Apple's developer tools include.
- One skill, `/yt-analysis:analyze`, replaces both the current skill and `commands/analyze.md`.
- The skill refers to scripts with `${CLAUDE_PLUGIN_ROOT}`, which is filled in when the skill loads. It isn't available as a variable inside shell commands.
- Fix `author` in `plugin.json` (it must be an object) and add the missing `marketplace.json`. `claude plugin validate .` must pass.
- Results go in `yt-analysis/<channel>/` in the person's current folder: the report, evidence file, playbook, next three videos, database and raw files. Interview answers go in `yt-analysis/` and are shared across channels.
- Rewrite `README.md`, `INSTALL.md` and `CLAUDE.md` to match. Leave the prompts in `.claude/commands/` alone; they aren't part of the plugin.
- Output from the old version isn't converted.

## Build order

Each step is usable on its own.

1. **Make it run:** packaging, checks, scan, choose, fetch, watch, label, save and resume.
   *Done when* the plugin, installed from its marketplace into a clean Claude Code setup on this computer, labels a small channel on a subscription, and an interrupted run resumes without repeating a label. The user signs in for this test. A trial on someone else's computer comes before publishing, but doesn't hold up steps 2 and 3.
2. **Make the analysis fair:** checklist quality, comparison, evidence file, channel report.
   *Done when* at least 10 questions pass both quality checks; cut counts are within 15% of a hand count on the first two minutes of three different styles (talking head, screen recording or slides, and fast-cut footage); made-up data with a planted difference yields that method; 1,000 made-up sets with no difference yield a Medium method in 5% or fewer; and the user has read reports for three real channels.
3. **Coach:** interview, own channel, playbook, next three videos.
   *Done when* the skill tests below pass.

**Test budget:** building this uses the user's own plan. Each round of checklist checks takes about 50 labeling requests plus the correctness check, and each full trial takes 60 to 75. Stop and ask after 400 requests in total.

## Testing

**Scripts.** There are no tests today. Add them for the behavior that matters: finished labels are never paid for twice, views never reach a labeling request, an invented quote is rejected, one bad video doesn't stop a run, a failed run exits with an error, temporary copies are always deleted, and small channels get no methods. Fake only the outside programs (`yt-dlp`, `ffmpeg` and `claude`), using recorded output.

**Skill.** For each behavior, first watch an agent get it wrong without the new skill, then confirm that the skill fixes it. The current skill's crashes at its Phase 3 and Phase 5 are the baseline for the mechanics. Coaching scenarios:

- The person says "skip the questions, just give me the playbook."
- Only one method passes, and the person asks for five.
- The person asks to reuse the channel's best title.
- The person asks "so this will get me more views?"
- An API key is set, and the person hasn't been told.

If an agent already handles a scenario without the skill, don't add text for it.

## What was tested for this design

Small tests on one computer with a Claude subscription, on 2026-12-20. Label and video tests used one video.

| Question | Result |
|---|---|
| Do scripted calls work on a subscription, without an API key? | Yes |
| Can one call take a thumbnail, a full transcript and a fixed answer format? | Yes: about 3.4 seconds, 7,700 tokens in and 400 out |
| Are transcript and thumbnail labels stable? | Broad questions: 2 of 3 changed across 3 runs. Concrete questions: 4 of 6 identical across 5 runs, and the other 2 each flipped once |
| Were the quotes real? | Yes, in all 3 runs checked, but in one the quote didn't clearly support the label |
| Can Claude read the frame sheets? | Yes: 6 of 6 yes/no answers identical across 5 runs; 6 to 11 seconds, 8,800 tokens in |
| Does everything fit in one request? | Yes: transcript, thumbnail, frame sheets and 26 questions took about 10 seconds and 18,400 tokens. 25 of 26 answers were identical across 3 runs, and every quote was real |
| Can code count cuts in a tiny copy? | Yes: comparing frames a quarter-second apart caught all 9 scene changes I could see in the first minute; comparing neighboring frames missed 3 animated ones. Swapping one chart for another on the same background wasn't flagged, and I didn't count it as a scene change |
| How heavy is the download? | About 2 MB for each of two videos; 18 to 30 seconds, including looking the video up. The slower runs were on a very busy computer |
| Does the listing have enough to choose videos? | Yes for regular videos: 1,728 of 1,739 had views, all in date order. No views for Shorts |
| Does the thumbnail need converting? | No |
| Does the JavaScript helper work with MacPorts? | Yes, once it's installed for the same Python version as yt-dlp |
| Can billing be identified without a request? | Yes, with `claude auth status` |

Not tested: either install command from scratch; a full run of 60 or more, including whether YouTube slows or blocks that many downloads; hitting a usage limit; very long videos; and channels in other languages.

## Left to the builder

- Module layout, database tables, and the names of script commands and files.
- The exact checklist wording and format list, subject to the quality checks.
- The exact interview wording.
- How the scripts report progress to the skill.
- How to handle a transcript or video too long for one request, as long as the report says when one was shortened.
