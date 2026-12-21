"""Fake yt-dlp and claude. Each takes a call and returns (exit code, output, errors).

Tests run them in-process for speed. The small programs beside this file run the same code as real
commands. Both answer from files in FAKE_DIR and log every call there.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import threading
import time
from pathlib import Path

LOCK = threading.Lock()


def yt_dlp(args: list[str], cwd: Path, env: dict, stdin: str) -> tuple[int, str, str]:
    data = Path(env["FAKE_DIR"])
    _log(data, "yt-dlp", {"args": args})
    if "--flat-playlist" in args:
        return 0, (data / "listing.json").read_text(), ""
    if "--write-info-json" in args:
        video = re.search(r"v=([\w-]+)", args[-1]).group(1)
        if video in _words(data / "fail.txt"):
            return 1, "", f"WARNING: trying again\nERROR: [youtube] {video}: Sign in to confirm you're not a bot\n"
        info = json.loads((data / "info" / f"{video}.json").read_text())
        info["epoch"] = int(time.time())
        (cwd / "info.info.json").write_text(json.dumps(info))
        return 0, "", ""
    if "--load-info-json" in args:
        info = json.loads((cwd / args[args.index("--load-info-json") + 1]).read_text())
        if "--write-thumbnail" in args:
            language = args[args.index("--sub-langs") + 1]
            shutil.copy(data / "captions.vtt", cwd / f"captions.{language}.vtt")
            (cwd / "thumbnail.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBPVP8 ")
            return 0, "", ""
        if time.time() - info["epoch"] > 6 * 3600 or info["id"] in _words(data / "no_copy.txt"):
            (cwd / "copy.mp4.part").write_bytes(b"half")
            return 1, "", "ERROR: unable to download video data: HTTP Error 403: Forbidden\n"
        shutil.copy(data / "clip.mp4", cwd / "copy.mp4")
        return 0, "", ""
    debug = data / "yt-dlp-debug.txt"
    return 2, "", (debug.read_text() if debug.exists() else "") + "yt-dlp: error: You must provide at least one URL.\n"


def _words(path: Path) -> list[str]:
    return path.read_text().split() if path.exists() else []


def _log(data: Path, program: str, entry: dict) -> None:
    with LOCK, open(data / f"{program}.log", "a") as log:
        log.write(json.dumps(entry) + "\n")


def as_program(fake) -> None:
    import os

    stdin = "" if sys.stdin.isatty() else sys.stdin.read()
    code, out, err = fake(sys.argv[1:], Path.cwd(), dict(os.environ), stdin)
    sys.stdout.write(out)
    sys.stderr.write(err)
    sys.exit(code)
