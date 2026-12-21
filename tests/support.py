"""Shared test setup: a temporary world where yt-dlp and claude are fakes."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from unittest import mock

from tests.fakes import fakes

FAKES = Path(__file__).parent / "fakes"
REAL_RUN = subprocess.run
IN_PROCESS = {"yt-dlp": fakes.yt_dlp, "claude": fakes.claude}
CAPTIONS = """WEBVTT
Kind: captions
Language: en

00:00:01.000 --> 00:00:03.000
Today I am building a small shelf

00:00:03.000 --> 00:00:06.000
and it cost me forty dollars

00:09:30.000 --> 00:09:33.000
so that is the whole build
"""


def _run(command, **options):
    """subprocess.run, except that yt-dlp and claude are answered in this process."""
    fake = IN_PROCESS.get(command[0])
    if fake is None:
        return REAL_RUN(command, **options)
    code, out, err = fake(
        list(command[1:]), Path(options.get("cwd") or Path.cwd()), options.get("env") or dict(os.environ),
        options.get("input") or "",
    )
    return subprocess.CompletedProcess(command, code, out, err)


def answers(**changes) -> str:
    """A full reply that says no to every question, except for the changes."""
    checklist = json.loads((Path(__file__).parent.parent / "checklist.json").read_text())
    no = {"speech": {"answer": False, "quote": ""}, "frame": {"answer": False, "sheet": 0, "cell": 0}, "thumbnail": False}
    reply = {q["id"]: no[q["kind"]] for q in checklist["questions"]}
    reply.update(core_message="Cheap shelves work", topic="woodworking", intended_viewer="beginners", format="tutorial")
    reply.update(changes)
    return json.dumps(reply)


class FakeWorld:
    """Puts the fakes first on PATH and gives them files to answer from."""

    def __init__(self, fake_ffmpeg: bool = False) -> None:
        self.fake_ffmpeg = fake_ffmpeg

    def __enter__(self) -> FakeWorld:
        self.root = Path(tempfile.mkdtemp(prefix="fake world "))
        self.data = self.root / "data"
        (self.data / "info").mkdir(parents=True)
        (self.data / "captions.vtt").write_text(CAPTIONS)
        (self.data / "clip.mp4").write_bytes(b"not a real video")
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
        env.update(PATH=f"{FAKES}{os.pathsep}{os.environ['PATH']}", FAKE_DIR=str(self.data))
        self._env = mock.patch.dict(os.environ, env, clear=True)
        self._env.start()
        self._run = mock.patch("subprocess.run", _run)
        self._run.start()
        if self.fake_ffmpeg:
            IN_PROCESS["ffmpeg"] = fakes.ffmpeg
        return self

    def __exit__(self, *_) -> None:
        IN_PROCESS.pop("ffmpeg", None)
        self._run.stop()
        self._env.stop()
        shutil.rmtree(self.root)

    def write(self, name: str, text: str) -> None:
        (self.data / name).write_text(text)

    def calls(self, program: str) -> list[dict]:
        log = self.data / f"{program}.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def listing(self, videos: list[tuple[str, int | None, int]]) -> None:
        """Each video is (id, views, age in days), newest first."""
        now = time.time()
        self.write("listing.json", json.dumps({
            "id": "UC123", "channel_id": "UC123", "channel": "Wood Shop", "uploader_id": "@woodshop",
            "channel_url": "https://www.youtube.com/channel/UC123", "channel_follower_count": None,
            "entries": [
                {"id": i, "title": f"Title {i}", "duration": 600, "view_count": views,
                 "timestamp": int(now - age * 86400 - 60), "upload_date": None, "live_status": None}
                for i, views, age in videos
            ],
        }))

    def info(self, video_id: str, **changes) -> dict:
        """Describe one video the way YouTube does. Pass changes to override fields."""
        picture = self.data / "storyboard.webp"
        picture.write_bytes(b"RIFF\x00\x00\x00\x00WEBPVP8 ")
        info = {
            "id": video_id, "title": f"Title {video_id}", "duration": 600, "language": "en",
            "upload_date": "20250601", "view_count": 987654, "like_count": 54321, "comment_count": 4321,
            "channel_follower_count": 222333, "chapters": None, "heatmap": None,
            "subtitles": {}, "automatic_captions": {"en-orig": [{"ext": "vtt"}]},
            "formats": [
                {"format_id": "sb1", "format_note": "storyboard", "fps": 0.2, "columns": 5, "rows": 5,
                 "fragments": [{"url": picture.as_uri()}] * 5},
                {"format_id": "602", "width": 256, "height": 144, "vcodec": "vp09", "acodec": "none"},
            ],
        }
        info.update(changes)
        self.write(f"info/{video_id}.json", json.dumps(info))
        return info
