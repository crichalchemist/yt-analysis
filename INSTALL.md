# Install

You need a Mac, [Claude Code](https://code.claude.com/docs) signed in to your account, and Python 3.9 or later. Apple's developer tools include Python; `xcode-select --install` adds them.

## 1. Install yt-dlp and ffmpeg

With Homebrew:

```bash
brew install yt-dlp ffmpeg
```

With MacPorts:

```bash
sudo port install yt-dlp-ejs +python315 yt-dlp ffmpeg
```

The `+python315` matters. yt-dlp needs a helper to download some videos, and MacPorts may otherwise install it for a different Python than the one yt-dlp uses. If MacPorts has moved on to a newer Python, step 3 prints the right command.

## 2. Install the plugin

```bash
claude plugin marketplace add crichalchemist/yt-analysis
claude plugin install yt-analysis@yt-analysis
```

## 3. Try it

In Claude Code, type `/yt-analysis:analyze @channel`. It starts by checking your setup, and tells you how to fix anything that's missing.

## Good to know

- **Who pays:** Claude Code uses an API key instead of your subscription whenever `ANTHROPIC_API_KEY` is set. The plugin shows both choices and uses the one you pick.
- **Downloads:** YouTube's terms don't allow downloading videos without permission. The plugin asks before it downloads its small temporary copies, and offers an option that doesn't.
- **Stopping:** press Ctrl-C, close the terminal, or ask Claude to stop the run. Videos in progress are finished and saved first, which can take a few minutes. If the program is force-quit instead, up to three videos in progress are lost, and running it again pays for those again.
- **One run per channel:** a second run on the same channel is refused while the first is going.
- **If downloads are blocked:** the run stops before billing you for those videos. Try again later, or choose the progress-bar images.
- **Starting over:** delete the channel's folder in `yt-analysis/`.
- **"Sign in to confirm you're not a bot":** YouTube is limiting requests. Waiting an hour often helps. `--browser chrome` lets yt-dlp use your browser's YouTube sign-in, and is never used unless you ask for it.
