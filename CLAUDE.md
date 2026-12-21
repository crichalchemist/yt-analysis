# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# All tests (about a minute; needs ffmpeg). Use the stock Python: it's the oldest one supported.
/usr/bin/python3 -m unittest discover -s tests -t .

# One file, one test
/usr/bin/python3 -m unittest tests.test_choose
/usr/bin/python3 -m unittest tests.test_run.Running.test_one_bad_video_does_not_stop_the_run

# Check the plugin files
claude plugin validate .

# Try the skill on fresh agents with fake tools. Uses your Claude plan; read the output yourself.
/usr/bin/python3 tests/skill_scenarios.py --with-skill --times 1 plain
```

There is no linter and nothing to install: the code uses only Python's standard library (3.9 or later).

## How it fits together

`main.py` runs each stage. Outside programs (`yt-dlp`, `ffmpeg`, `claude`) run as subprocesses.

```
scan:  acquire.list_channel → choose.make_plan → index.save_scan
run:   acquire.fetch_info, fetch_captions → watch.watch → extract.label → index.save_label
                                                               └ ask_claude.ask → `claude -p`
```

- `check.py` reports missing tools and which accounts could be billed.
- `checklist.json` holds the 26 questions. Changing any wording makes every saved label out of date.
- `skills/analyze/SKILL.md` tells Claude how to drive the commands.
- Results go in `yt-analysis/<handle>/`: `channel.db` (SQLite), `videos/<id>/`, and `in-use.lock`, which keeps two runs apart.

The design is in `docs/superpowers/specs/`. It has three steps; only step 1 is built.

## Rules that aren't obvious from the code

- **Never send performance to Claude.** Labeling requests must not include views, likes, or whether a video is strong or weak. That would sway the answers the comparison depends on.
- **Billing is always a choice.** An API key in the environment outranks the subscription login without saying so. That's why `--billing` has no default and `ask_claude.py` strips the key.
- **Go by `is_error`, not `subtype`.** `claude -p` says `"subtype": "success"` even when the sign-in failed.
- **Don't use `claude --bare`.** It ignores the subscription login.
- **`claude auth status` prints the person's email and organization.** Read only the fields `check.py` already reads.
- **Links inside `info.json` expire after about 6 hours.** Call `fetch_info` again before downloading.
- **Listing dates are rounded, to the year for older videos.** Compare videos by position, not date.
- **ffmpeg's `fps` filter needs `round=up`.** Its default shows each frame up to half a step later than its label says.
- **Video copies are always deleted**, in a `finally` block and again when a run starts.
- **Stop signals only set a flag.** Raising from a signal handler can lose a label that's already paid for. `work_through` checks the flag, starts nothing new, and saves what's in progress.
- **A failed copy is never billed straight away.** The video is set aside, and labeled from preview images only if other copies worked. Three failures in a row stop the run.
- **`scan` and `run` must agree on what's already labeled.** Both use `saved_label`, because people approve the number `scan` prints.
- **ffmpeg runs inside the video's folder**, so give it absolute input paths.
- **Only the main thread uses the database.**
- **Skill changes need a failing try first.** Run `tests/skill_scenarios.py` without the change, then with it.

## Tests

`tests/support.py` replaces `yt-dlp` and `claude` with fakes that answer from files and log every call. `tests/fakes/` holds the fakes, both as functions (fast) and as real programs. `.gitignore` ignores `*.vtt`, `*.jpg` and `*.webp`, so tests create those files as they run.
