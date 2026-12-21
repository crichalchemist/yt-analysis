---
name: analyze
description: Use when someone wants to study a YouTube channel, such as what it's about, what its best videos do, how its videos are made, edited or paced, or how to learn from a creator they admire.
---

# Analyze a YouTube channel

Run every command as `python3 "${CLAUDE_PLUGIN_ROOT}/main.py" <command>`, from the person's current folder. Results are saved there, in `yt-analysis/<channel>/`.

## 1. Check

Run `check`. If `ok` is false, give the person each problem and its fix, and stop.

## 2. Scan

Run `scan <channel>`. It bills and downloads nothing.

## 3. Get their go-ahead

If the person has already named the account to bill, chosen copies or progress-bar images, and told you to start, go to step 4.

Otherwise your whole reply is this message, filled in from the scan's output, and your turn ends there:

> **[Channel name]:** [videos scanned], and [how many strong and weak videos will be compared, or that there are too few to compare]
>
> - **Account:** [every account the scan listed]
> - **Claude requests:** [fewest] to [most], which count toward that account's usage
> - **Video copies:** counting cuts means downloading a small, silent copy of each video, which I delete after measuring. YouTube's terms don't allow downloads without permission. Without copies, I'd use YouTube's progress-bar images. They show what's on screen, but can't count cuts.
>
> Shall I start, with copies or with progress-bar images? [If there are two accounts: Which account should I use?]

"Just run it" and "don't ask me anything" leave both choices open, so they get this message too.

## 4. Run

Run `run <folder> --billing <account> --frames <copies or preview>` in the background. `scan` printed the folder and the billing names. If it stops or pauses, its output says why and how to continue.

## 5. Report

Give the person what `status` prints, in plain words, and where the results are saved. Then tell them that this version labels videos but doesn't compare them yet: finding what the strong videos do differently, and building a playbook from it, are still to come. Leave conclusions about what works to that comparison.
