"""Everything that talks to YouTube, through yt-dlp."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlparse

from captions import pick_captions
from choose import Listed

LISTING_LIMIT = 300  # only the newest 200 eligible videos are used
INFO_GOOD_FOR = 3 * 3600  # links inside info.json expire after about 6 hours
MOST_PREVIEW_IMAGES = 8
NOT_CHANNELS = {"c", "channel", "clip", "embed", "feed", "gaming", "hashtag", "playlist", "post", "premium", "results", "user"}


class FetchError(Exception):
    """YouTube or yt-dlp refused. The message is the reason to show the person."""


class Channel(NamedTuple):
    id: str
    handle: str
    name: str
    videos: list[Listed]


def channel_videos_url(text: str) -> str:
    """Turn any common way of naming a channel into the address of its regular videos."""
    text = text.strip()
    if re.fullmatch(r"UC[\w-]{22}", text):
        return f"https://www.youtube.com/channel/{text}/videos"
    is_site = re.search(r"(^|\.)(youtube\.com|youtu\.be)$", text.lower())
    if re.fullmatch(r"@?[\w.\-·]+", text) and not is_site:
        return f"https://www.youtube.com/@{text.lstrip('@')}/videos"
    parts = urlparse(text if "://" in text else f"https://{text}")
    host = (parts.hostname or "").lower()
    path = [p for p in parts.path.split("/") if p]
    if host == "youtu.be" or (host.endswith("youtube.com") and path[:1] in (["watch"], ["shorts"], ["live"])):
        raise ValueError("That link is to a single video. Give a link to the channel, such as youtube.com/@name.")
    if host == "youtube.com" or host.endswith(".youtube.com"):
        if path and path[0].startswith("@"):
            return f"https://www.youtube.com/{path[0]}/videos"
        if len(path) >= 2 and path[0] in ("channel", "c", "user"):
            return f"https://www.youtube.com/{path[0]}/{path[1]}/videos"
        if path and path[0] not in NOT_CHANNELS:  # an older kind of link, such as youtube.com/name
            return f"https://www.youtube.com/{path[0]}/videos"
    raise ValueError(f"I couldn't find a YouTube channel in {text!r}. Try its handle, such as @name.")


def list_channel(text: str, browser: str | None = None) -> Channel:
    """Read the channel's newest regular videos in one request."""
    out = _yt_dlp(
        ["-J", "--flat-playlist", "--playlist-end", str(LISTING_LIMIT),
         "--extractor-args", "youtubetab:approximate_date", channel_videos_url(text)],
        timeout=300, browser=browser,
    )
    page = json.loads(out)
    now = time.time()
    videos = []
    for position, entry in enumerate(e for e in page.get("entries") or [] if e):
        posted = entry.get("timestamp")
        videos.append(Listed(
            entry["id"], entry.get("title") or "", position, entry.get("view_count"),
            None if posted is None else int((now - posted) // 86400), entry.get("duration"),
        ))
    channel_id = page.get("channel_id") or page["id"]
    handle = (page.get("uploader_id") or channel_id).lstrip("@")
    return Channel(channel_id, handle, page.get("channel") or handle, videos)


def fetch_info(video_id: str, folder: Path, browser: str | None = None) -> dict:
    """Look a video up, unless a recent lookup is already saved."""
    saved = folder / "info.json"
    if saved.exists():
        info = json.loads(saved.read_text())
        if time.time() - info.get("epoch", 0) < INFO_GOOD_FOR:
            return info
    folder.mkdir(parents=True, exist_ok=True)
    _yt_dlp(
        ["--skip-download", "--write-info-json", "-o", "info.%(ext)s", f"https://www.youtube.com/watch?v={video_id}"],
        timeout=120, browser=browser, cwd=folder,
    )
    (folder / "info.info.json").replace(saved)
    return json.loads(saved.read_text())


def fetch_captions(info: dict, folder: Path, browser: str | None = None) -> Path | None:
    """Save the captions and thumbnail. Return None if the video has no captions in its own language."""
    track = pick_captions(info)
    if track is None:
        return None
    source, language = track
    captions = folder / f"captions.{language}.vtt"
    if captions.exists() and list(folder.glob("thumbnail.*")):
        return captions
    _yt_dlp(
        ["--load-info-json", "info.json", "--skip-download", "--write-thumbnail", "--sub-format", "vtt",
         "--sub-langs", language, "--write-subs" if source == "creator" else "--write-auto-subs",
         "-o", "subtitle:captions.%(ext)s", "-o", "thumbnail:thumbnail.%(ext)s"],
        timeout=120, browser=browser, cwd=folder,
    )
    if not captions.exists():
        raise FetchError("YouTube listed captions for this video but didn't return them")
    if not list(folder.glob("thumbnail.*")):
        raise FetchError("YouTube didn't return this video's thumbnail")
    return captions


def download_copy(folder: Path, browser: str | None = None) -> Path:
    """Download the smallest silent copy. The caller must delete it."""
    _yt_dlp(
        ["-q", "--load-info-json", "info.json", "-f", "wv[height<=144]/wv[width<=144]", "-o", "copy.%(ext)s"],
        timeout=240, browser=browser, cwd=folder,
    )
    found = [p for p in folder.glob("copy.*") if p.suffix != ".part"]
    if not found:
        raise FetchError("yt-dlp finished without saving the video copy")
    return found[0]


def fetch_preview_images(info: dict, folder: Path) -> tuple[list[tuple[Path, float]], float, int, int]:
    """Save YouTube's progress-bar images. Return (path, start second) pairs, seconds per frame, columns and rows."""
    boards = [f for f in info.get("formats") or [] if f.get("format_note") == "storyboard" and f.get("fragments")]
    if not boards:
        raise FetchError("YouTube has no preview images for this video")
    board = next((b for b in boards if b["format_id"] == "sb1"), boards[0])
    seconds, columns, rows = 1 / board["fps"], board["columns"], board["rows"]
    fragments = board["fragments"]
    count = min(len(fragments), MOST_PREVIEW_IMAGES)
    images = []
    folder.mkdir(parents=True, exist_ok=True)
    for i in (k * len(fragments) // count for k in range(count)):
        path = folder / f"preview{i}.webp"
        # curl, because some Python installs can't check web certificates.
        done = subprocess.run(
            ["curl", "--fail", "--silent", "--show-error", "--location", "--max-time", "60",
             "--output", str(path), fragments[i]["url"]],
            stdin=subprocess.DEVNULL, start_new_session=True, capture_output=True, encoding="utf-8", errors="replace",
        )
        if done.returncode:
            raise FetchError(f"YouTube didn't return the preview images: {done.stderr.strip()}")
        images.append((path, i * columns * rows * seconds))
    return images, seconds, columns, rows


def _yt_dlp(args: list[str], timeout: int, browser: str | None = None, cwd: Path | None = None) -> str:
    command = ["yt-dlp", "--ignore-config"]
    if browser:
        command += ["--cookies-from-browser", browser]
    try:
        done = subprocess.run(
            command + args, cwd=cwd, timeout=timeout, capture_output=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL,  # never wait for someone to type
            start_new_session=True,  # let a video in progress finish after Ctrl-C
        )
    except subprocess.TimeoutExpired as error:
        raise FetchError(f"YouTube took longer than {timeout} seconds to answer") from error
    except FileNotFoundError as error:
        raise FetchError("yt-dlp isn't installed") from error
    if done.returncode:
        reasons = [line[7:] for line in done.stderr.splitlines() if line.startswith("ERROR: ")]
        raise FetchError(reasons[-1] if reasons else f"yt-dlp stopped with code {done.returncode}")
    return done.stdout
