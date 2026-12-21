"""Measure how a video is edited and make picture sheets that Claude can look at."""

from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

from acquire import FetchError, download_copy, fetch_preview_images
from captions import clock

CHANGE = 0.2  # how different two frames must be to count as a new shot
SAME_CHANGE_SECONDS = 0.5  # a fade spans several samples but is one change
OPENING_SECONDS = 60
WHOLE_COLUMNS, WHOLE_ROWS, WHOLE_SHEETS = 9, 8, 3


class Sheet(NamedTuple):
    path: Path
    label: str  # what Claude is told about the sheet
    frames: int
    start: float  # when the first frame is from
    seconds: float  # between frames


class Watched(NamedTuple):
    source: str  # "copy", or "preview" when cuts couldn't be counted
    shots_per_minute: float | None
    first_minute_changes: int | None
    sheets: list[Sheet]
    copy_problem: str = ""  # why there's no copy, when one was asked for


def watch(info: dict, folder: Path, frames: str, browser: str | None = None) -> Watched:
    """Watch a temporary copy, or YouTube's preview images if the person chose them or the copy fails."""
    problem = ""
    if frames == "copies":
        try:
            return _watch_copy(download_copy(folder, browser), folder, info["duration"])
        except (FetchError, subprocess.SubprocessError) as error:
            problem = str(error)
        finally:
            delete_copies(folder)
    images, seconds, columns, rows = fetch_preview_images(info, folder)
    sheets = []
    for path, start in images:
        left = max(1, math.ceil((info["duration"] - start) / seconds))
        sheets.append(Sheet(path, _label(seconds, start, columns), min(columns * rows, left), start, seconds))
    return Watched("preview", None, None, sheets, problem)


def _watch_copy(video: Path, folder: Path, duration: float) -> Watched:
    video = video.resolve()  # ffmpeg runs inside the video's folder, where a relative path would point elsewhere
    changes = scene_changes(video)
    return Watched(
        "copy",
        round((len(changes) + 1) / (duration / 60), 1),
        sum(at < OPENING_SECONDS for at in changes),
        make_sheets(video, folder, duration),
    )


def scene_changes(video: Path) -> list[float]:
    """Return when the picture changes. Frames a quarter second apart also catch animated transitions."""
    out = _ffmpeg(
        ["-i", str(video), "-vf", f"fps=4,select='gt(scene,{CHANGE})',metadata=print:file=-", "-an", "-f", "null", "-"],
    )
    kept: list[float] = []
    for at in map(float, re.findall(r"pts_time:([\d.]+)", out)):
        if not kept or at - kept[-1] > SAME_CHANGE_SECONDS:
            kept.append(at)
    return kept


def make_sheets(video: Path, folder: Path, duration: float) -> list[Sheet]:
    """Tile the first minute, then the whole video, into pictures."""
    _ffmpeg(
        ["-y", "-t", str(OPENING_SECONDS), "-i", str(video), "-vf", "fps=1:round=up,tile=8x8:padding=4",
         "-frames:v", "1", "-q:v", "3", "opening.jpg"], cwd=folder,
    )
    sheets = [Sheet(folder / "opening.jpg", _label(1, 0, 8), min(OPENING_SECONDS, math.ceil(duration)), 0, 1)]
    plan = whole_video_sheets(duration)
    _ffmpeg(
        ["-y", "-i", str(video),
         "-vf", f"fps=1/{plan[0][0]}:round=up,tile={WHOLE_COLUMNS}x{WHOLE_ROWS}:padding=4",
         "-frames:v", str(len(plan)), "-q:v", "3", "whole%d.jpg"], cwd=folder,
    )
    for number, (step, start, frames) in enumerate(plan, 1):
        sheets.append(Sheet(folder / f"whole{number}.jpg", _label(step, start, WHOLE_COLUMNS), frames, start, step))
    return sheets


def whole_video_sheets(duration: float) -> list[tuple[int, int, int]]:
    """Return (seconds between frames, start second, frames) per sheet. Long videos get sparser frames, not more sheets."""
    per_sheet = WHOLE_COLUMNS * WHOLE_ROWS
    step = max(10, math.ceil(duration / (per_sheet * WHOLE_SHEETS)))
    frames = math.ceil(duration / step)
    return [(step, first * step, min(per_sheet, frames - first)) for first in range(0, frames, per_sheet)]


def delete_copies(folder: Path) -> int:
    """Delete video copies in this folder and below, including half-finished ones."""
    found = list(folder.rglob("copy.*"))
    for path in found:
        path.unlink()
    return len(found)


def _label(seconds: float, start: float, columns: int) -> str:
    every = f"{seconds:.1f}".rstrip("0").rstrip(".")
    unit = "second" if every == "1" else "seconds"
    return f"one frame every {every} {unit} from {clock(start)}, {columns} per row"


def _ffmpeg(args: list[str], cwd: Path | None = None) -> str:
    done = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error"] + args, cwd=cwd, timeout=300,
        capture_output=True, encoding="utf-8", errors="replace", start_new_session=True,
    )
    if done.returncode:
        reason = (done.stderr.strip().splitlines() or [f"code {done.returncode}"])[-1]
        raise FetchError(f"ffmpeg couldn't read the copy: {reason}")
    return done.stdout
