from __future__ import annotations

import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import watch
from tests.support import FakeWorld
from watch import delete_copies, make_sheets, scene_changes


def make_clip(path: Path) -> None:
    """3 s black, a hard cut to white, then a half-second fade to black starting at 5.5 s."""
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y",
         "-f", "lavfi", "-i", "color=black:s=256x128:r=15:d=3",
         "-f", "lavfi", "-i", "color=white:s=256x128:r=15:d=3",
         "-f", "lavfi", "-i", "color=black:s=256x128:r=15:d=3",
         "-filter_complex",
         "[0][1]concat=n=2:v=1,settb=1/15,fps=15[a];[2]settb=1/15,fps=15[b];"
         "[a][b]xfade=transition=fade:duration=0.5:offset=5.5", str(path)],
        check=True,
    )


class Watching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory(prefix="clip folder ")
        cls.addClassCleanup(cls.home.cleanup)
        cls.clip = Path(cls.home.name) / "clip.mp4"
        make_clip(cls.clip)

    def setUp(self):
        self.world = FakeWorld().__enter__()
        self.addCleanup(self.world.__exit__)
        (self.world.data / "clip.mp4").write_bytes(self.clip.read_bytes())
        self.folder = self.world.root / "videos" / "vid1"
        self.folder.mkdir(parents=True)
        self.info = self.world.info("vid1", duration=8.533)
        self.info["epoch"] = time.time()
        (self.folder / "info.json").write_text(json.dumps(self.info))

    def copies_left(self):
        return list(self.world.root.glob("videos/**/copy.*"))

    def test_a_fade_counts_once_like_a_cut(self):
        self.assertEqual(scene_changes(self.clip), [3.0, 5.5])

    def test_pace_is_measured_from_the_copy(self):
        seen = watch.watch(self.info, self.folder, "copies")
        self.assertEqual((seen.source, seen.first_minute_changes), ("copy", 2))
        self.assertAlmostEqual(seen.shots_per_minute, 21.1, places=1)  # 3 shots in 8.533 s
        self.assertEqual(self.copies_left(), [])

    def test_the_copy_is_deleted_even_when_measuring_fails(self):
        (self.world.data / "clip.mp4").write_bytes(b"not a video")
        seen = watch.watch(self.info, self.folder, "copies")
        self.assertEqual((seen.source, self.copies_left()), ("preview", []))
        self.assertRegex(seen.copy_problem, r"^ffmpeg couldn't read the copy: .*[Ii]nvalid data")

    def test_a_failed_download_falls_back_to_preview_without_a_cut_count(self):
        self.world.write("no_copy.txt", "vid1")
        seen = watch.watch(self.info, self.folder, "copies")
        self.assertEqual((seen.source, seen.shots_per_minute, seen.first_minute_changes), ("preview", None, None))
        self.assertIn("403", seen.copy_problem)
        self.assertEqual(len(seen.sheets), 5)
        self.assertEqual(self.copies_left(), [])

    def test_preview_choice_never_downloads_video(self):
        seen = watch.watch(self.info, self.folder, "preview")
        self.assertEqual((seen.source, self.world.calls("yt-dlp")), ("preview", []))
        self.assertEqual(seen.sheets[1].label, "one frame every 5 seconds from 2:05, 5 per row")

    def test_sheets_hold_real_pictures_and_say_how_many_frames_they_have(self):
        opening, whole = make_sheets(self.clip, self.folder, 8.533)
        self.assertEqual((opening.label, opening.frames), ("one frame every 1 second from 0:00, 8 per row", 9))
        self.assertEqual((whole.label, whole.frames), ("one frame every 10 seconds from 0:00, 9 per row", 1))
        self.assertTrue(all(s.path.read_bytes().startswith(b"\xff\xd8") for s in (opening, whole)))

    def brightness(self, picture, width, cells):
        return list(subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(picture), "-vf",
             f"crop={width}:128:0:0,scale={cells}:1:flags=area", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
            check=True, capture_output=True).stdout)

    def test_each_cell_shows_the_moment_its_label_says(self):
        opening, whole = make_sheets(self.clip, self.folder, 8.533)
        white = [value > 128 for value in self.brightness(opening.path, 2076, 8)]
        self.assertEqual(white, [False, False, False, True, True, True, False, False])
        self.assertLess(self.brightness(whole.path, 256, 1)[0], 50)  # black at 0:00; the clip is white by 0:05

    def test_long_videos_stay_within_three_whole_video_sheets(self):
        plan = watch.whole_video_sheets(7200)
        self.assertEqual(plan, [(34, 0, 72), (34, 2448, 72), (34, 4896, 68)])

    def test_leftovers_from_a_killed_run_are_removed(self):
        other = self.world.root / "videos" / "vid2"
        other.mkdir()
        (self.folder / "copy.mp4").write_bytes(b"x")
        (other / "copy.mp4.part").write_bytes(b"x")
        self.assertEqual(delete_copies(self.world.root), 2)
        self.assertEqual(self.copies_left(), [])
        self.assertTrue((self.folder / "info.json").exists())


if __name__ == "__main__":
    unittest.main()
