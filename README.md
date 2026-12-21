# yt-analysis

A Claude Code plugin that studies a YouTube channel you admire. It picks the channel's strong and weak videos, watches them, and labels how each one is made: how it opens, what's said, what's on screen, and how fast it's cut.

It runs on your own Claude login. You don't need an API key.

**Status:** version 2 is being built in three steps. Step 1, below, works and has been tried on two real channels. Comparing strong with weak videos (step 2) and turning that into a playbook for your own channel (step 3) are next.

## What it does today

1. **Scans** the channel's newest 300 regular videos in one request. Shorts and livestreams aren't included.
2. **Chooses** up to 30 strong and 30 weak videos. Each one is judged against the 20 posted closest to it, so an old video doesn't win just by being old. Channels with fewer than 40 eligible videos get up to 30 recent ones instead, with no strong or weak groups.
3. **Watches** each one: counts scene changes in a small temporary copy, and makes sheets of frames.
4. **Labels** each one with 26 yes/no questions. Every yes about speech needs a quote that's really in the captions.

You see the account, the number of requests and the download notice before anything is billed. You can stop at any time and run it again to pick up where it left off.

## Before you use it

- **Downloads:** counting cuts needs a small, silent copy of each video. The plugin deletes each copy after measuring it. YouTube's terms don't allow downloads without permission, so the plugin asks first. You can choose YouTube's progress-bar images instead, without cut counts.
- **Cost:** a full run is 60 to 70 Claude requests, which count toward your plan's limits. In testing, labeling 90 videos used about 1% of a Max plan's weekly limit.
- **Captions:** videos without captions in their own language are skipped and counted.
- **Mac only** for now.

## Install and use

Install yt-dlp and ffmpeg first ([INSTALL.md](INSTALL.md) has the commands). Then, in Claude Code:

```
/plugin install yt-analysis --marketplace crichalchemist/yt-analysis
/yt-analysis:analyze @channel
```

You can also run it from a terminal:

```bash
python3 main.py check
python3 main.py scan @channel
python3 main.py run yt-analysis/channel --billing subscription --frames copies
python3 main.py status yt-analysis/channel
```

Results are saved in `yt-analysis/<channel>/`, in the folder you ran it from.

## License

MIT
