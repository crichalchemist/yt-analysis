from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

import index
import main
from tests.support import REAL_RUN, FakeWorld, answers
from tests.test_check import HELPER, LOGIN
from tests.test_watch import make_clip

MAIN = Path(main.__file__).resolve()


class RunCase(unittest.TestCase):
    fake_ffmpeg = True

    def setUp(self):
        self.world = FakeWorld(self.fake_ffmpeg).__enter__()
        self.addCleanup(self.world.__exit__)
        self.world.write("yt-dlp-debug.txt", HELPER)
        self.world.write("auth.json", json.dumps(LOGIN))
        self.world.write("answers.json", answers())
        self.out = self.world.root / "my results"
        self.folder = self.out / "woodshop"

    def channel(self, count, age=100):
        self.world.listing([(f"v{i}", 1000 + 37 * (i * 7 % count), age) for i in range(count)])
        for i in range(count):
            self.world.info(f"v{i}")

    def main(self, *args):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = main.main([str(a) for a in args])
        return code, printed.getvalue()

    def scan(self, count=40):
        self.channel(count)
        return self.main("scan", "@woodshop", "--out", self.out)

    def run_(self, *extra, frames="copies"):
        return self.main("run", self.folder, "--billing", "subscription", "--frames", frames, *extra)

    def db(self):
        conn = index.open_db(self.folder / "channel.db")
        self.addCleanup(conn.close)
        return conn

    def plan(self):
        return index.load_scan(self.db())[1]

    def labels(self):
        return [row[0] for row in self.db().execute("SELECT video_id FROM labels")]

    def requests(self):
        return self.world.calls("claude")


class Scanning(RunCase):
    def test_scan_bills_nothing_and_downloads_no_video(self):
        code, printed = self.scan()
        self.assertEqual((code, self.requests()), (0, []))
        self.assertFalse([c for c in self.world.calls("yt-dlp") if "wv[height<=144]" in c["args"]])
        for told in ("your Claude Max plan", "20 to 30", "10 strong and 10 weak", "terms", str(self.folder)):
            self.assertIn(told, printed)

    def test_small_channel_is_told_there_will_be_no_comparison(self):
        code, printed = self.scan(12)
        self.assertEqual(code, 0)
        self.assertIn("Too few", printed)
        self.assertIn("12 to 22", printed)

    def test_channel_with_nothing_to_analyze_is_explained(self):
        self.channel(3, age=5)
        code, printed = self.main("scan", "@woodshop", "--out", self.out)
        self.assertEqual((code, self.folder.exists()), (1, False))
        self.assertIn("30 days", printed)

    def test_a_bad_link_is_explained_without_a_traceback(self):
        code, printed = self.main("scan", "https://youtu.be/abc", "--out", self.out)
        self.assertEqual(code, 1)
        self.assertIn("single video", printed)

    def test_scanning_after_a_run_counts_only_what_is_left(self):
        self.scan()
        self.run_()
        code, printed = self.main("scan", "@woodshop", "--out", self.out)
        self.assertEqual(code, 0)
        self.assertIn("Nothing left to label", printed)


class Running(RunCase):
    def test_run_refuses_to_start_without_explicit_choices(self):
        self.scan()
        for missing in (["--billing", "subscription"], ["--frames", "copies"]):
            with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
                self.main("run", self.folder, *missing)
            self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(self.requests(), [])

    def test_run_refuses_an_account_the_person_does_not_have(self):
        self.scan()
        code, printed = self.main("run", self.folder, "--billing", "api-key", "--frames", "copies")
        self.assertEqual((code, self.requests()), (1, []))
        self.assertIn("ANTHROPIC_API_KEY", printed)

    def test_running_before_scanning_is_explained(self):
        code, printed = self.run_()
        self.assertEqual((code, self.folder.exists()), (1, False))
        self.assertIn("scan", printed)

    def test_every_chosen_video_is_labeled_and_grouped(self):
        self.scan()
        code, printed = self.run_()
        self.assertEqual((code, len(self.requests())), (0, 20))
        self.assertEqual(index.summary(self.db())["groups"], {"strong": 10, "weak": 10})
        self.assertIn("20 labeled", printed)

    def test_requests_never_carry_performance_numbers(self):
        self.scan()
        self.run_()
        sent = json.dumps([r["input"] for r in self.requests()])
        for secret in ("987654", "54321", "4321", "222333"):
            self.assertNotIn(secret, sent)

    def test_finished_labels_are_never_paid_for_twice(self):
        self.scan()
        self.run_()
        before = len(self.world.calls("yt-dlp"))
        code, _ = self.run_()
        self.assertEqual((code, len(self.requests())), (0, 20))
        self.assertEqual(len(self.world.calls("yt-dlp")), before)

    def test_interrupted_run_finishes_only_the_rest(self):
        self.scan()
        self.world.write("fail_from.txt", "8")
        self.world.write("failure.json", json.dumps({"result": "You've hit your weekly limit · resets Dec 24"}))
        code, printed = self.run_()
        self.assertEqual(code, 1)
        self.assertIn("resets Dec 24", printed)
        self.assertEqual(len(self.labels()), 7)
        self.assertLessEqual(len(self.requests()), 10)
        (self.world.data / "fail_from.txt").unlink()
        before = len(self.requests())
        resume = shlex.split(re.search(r"^\s*(python3 .*)$", printed, re.MULTILINE)[1])
        self.assertEqual(Path(resume[1]), MAIN)
        self.assertEqual(self.main(*resume[2:])[0], 0)
        self.assertEqual(len(self.requests()) - before, 13)
        self.assertEqual((len(self.labels()), len(set(self.labels()))), (20, 20))

    def test_run_resumed_days_later_still_gets_cut_counts(self):
        self.scan()
        self.world.write("fail_from.txt", "4")
        self.world.write("failure.json", json.dumps({"api_error_status": 429, "result": "limit"}))
        self.run_()
        (self.world.data / "fail_from.txt").unlink()
        for saved in self.folder.glob("videos/*/info.json"):
            info = json.loads(saved.read_text())
            info["epoch"] -= 2 * 86400
            saved.write_text(json.dumps(info))
        self.assertEqual(self.run_()[0], 0)
        sources = self.db().execute("SELECT frames_source, COUNT(*) FROM videos WHERE state = 'labeled' GROUP BY 1")
        self.assertEqual(sources.fetchall(), [("copy", 20)])

    def test_choosing_copies_after_preview_adds_the_cut_counts(self):
        self.scan(4)
        self.run_(frames="preview")
        self.assertIsNone(index.summary(self.db())["shots_per_minute"])
        self.run_(frames="copies")
        self.assertEqual(index.summary(self.db())["preview_only"], 0)

    def test_a_download_that_keeps_failing_is_not_paid_for_again(self):
        self.scan(4)
        self.world.write("no_copy.txt", "v0 v1 v2 v3")
        self.run_()
        code, printed = self.run_()
        self.assertEqual((code, len(self.requests())), (0, 4))
        self.assertIn("4 without cut counts", printed)

    def test_one_bad_video_does_not_stop_the_run(self):
        self.scan()
        bad = self.plan().strong[0]
        self.world.write("fail.txt", bad)
        code, printed = self.run_()
        got = index.summary(self.db())
        self.assertEqual((code, got["states"], got["groups"]),
                         (0, {"labeled": 20, "failed": 1}, {"strong": 10, "weak": 10}))
        self.assertIn(f"Title {bad}: [youtube] {bad}: Sign in", printed)

    def test_three_failures_in_a_row_stop_with_youtubes_reason(self):
        self.scan()
        self.world.write("fail.txt", " ".join(f"v{i}" for i in range(40)))
        code, printed = self.run_()
        self.assertEqual((code, self.requests()), (1, []))
        self.assertLessEqual(len([c for c in self.world.calls("yt-dlp") if "--write-info-json" in c["args"]]), 5)
        for told in ("not a bot", "--browser", "python3"):
            self.assertIn(told, printed)

    def test_three_failed_requests_in_a_row_stop_the_run(self):
        self.scan()
        self.world.write("fail_from.txt", "5")
        self.world.write("failure.json", json.dumps({"api_error_status": 500, "result": "Server trouble"}))
        code, printed = self.run_()
        self.assertEqual((code, len(self.labels())), (1, 4))
        self.assertLessEqual(len(self.requests()), 9)
        self.assertIn("Server trouble", printed)

    def test_videos_without_captions_are_replaced_and_counted(self):
        self.scan()
        silent = self.plan().weak[1]
        self.world.info(silent, automatic_captions={})
        code, printed = self.run_()
        got = index.summary(self.db())
        self.assertEqual((code, got["groups"], got["states"]["no_captions"]), (0, {"strong": 10, "weak": 10}, 1))
        self.assertIn("1 without captions", printed)

    def test_a_video_that_turns_out_too_new_is_replaced(self):
        self.scan()
        fresh = self.plan().strong[2]
        self.world.info(fresh, upload_date=time.strftime("%Y%m%d", time.gmtime(time.time() - 10 * 86400)))
        self.run_()
        self.assertEqual(index.summary(self.db())["states"], {"labeled": 20, "too_new": 1})
        self.assertNotIn(fresh, self.labels())

    def test_too_few_captions_switches_to_habits(self):
        self.scan()
        for silent in self.plan().strong[:5]:
            self.world.info(silent, automatic_captions={})
        code, printed = self.run_()
        self.assertEqual((code, self.plan().mode), (0, "habits"))
        self.assertEqual(index.summary(self.db())["groups"], {"recent": 30})
        self.assertIn("compare", printed)

    def test_channel_without_any_captions_is_explained(self):
        self.scan(3)
        for i in range(3):
            self.world.info(f"v{i}", automatic_captions={})
        code, printed = self.run_()
        self.assertEqual((code, self.requests()), (1, []))
        self.assertIn("captions", printed)

    def test_nearly_used_up_plan_pauses_after_one_label(self):
        self.scan()
        self.world.write("limits.json", json.dumps({"seven_day": 0.93}))
        code, printed = self.run_()
        self.assertEqual((code, len(self.requests())), (3, 1))
        self.assertIn("93%", printed)
        self.assertEqual(self.run_("--past-limit-warning")[0], 0)
        self.assertEqual(len(self.requests()), 20)

    def test_no_video_copies_remain_after_success_or_failure(self):
        self.scan()
        self.world.write("no_copy.txt", self.plan().strong[0])
        leftover = self.folder / "videos" / "old"
        leftover.mkdir(parents=True)
        (leftover / "copy.mp4").write_bytes(b"x")
        self.run_()
        self.assertEqual(list(self.folder.rglob("copy.*")), [])

    def test_status_reports_in_words(self):
        self.scan()
        self.run_()
        code, printed = self.main("status", self.folder)
        self.assertEqual(code, 0)
        for told in ("20 labeled", "10 strong", "0.3 shots a minute", "words a minute"):
            self.assertIn(told, printed)


class RunningAsAProgram(RunCase):
    """Real processes and the real ffmpeg, started from somewhere else."""

    fake_ffmpeg = False

    def command(self, *args):
        return [sys.executable, str(MAIN), *map(str, args)]

    def test_works_from_another_folder_with_spaces(self):
        self.channel(2)
        make_clip(self.world.data / "clip.mp4")
        elsewhere = self.world.root / "some where"
        elsewhere.mkdir()
        done = REAL_RUN(self.command("scan", "@woodshop"), cwd=elsewhere, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        done = REAL_RUN(self.command("run", "yt-analysis/woodshop", "--billing", "subscription", "--frames", "copies"),
                        cwd=elsewhere, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.folder = elsewhere / "yt-analysis" / "woodshop"
        self.assertEqual(sorted(self.labels()), ["v0", "v1"])

    def interrupt_after(self, requests, videos=9):
        self.channel(videos)
        self.world.write("claude_seconds.txt", "2")
        REAL_RUN(self.command("scan", "@woodshop", "--out", self.out), check=True, capture_output=True)
        running = subprocess.Popen(
            self.command("run", self.folder, "--billing", "subscription", "--frames", "preview"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
        )
        while len(self.requests()) < requests and running.poll() is None:
            time.sleep(0.05)
        os.killpg(running.pid, signal.SIGINT)
        printed, errors = running.communicate(timeout=40)
        self.assertEqual((running.returncode, errors), (1, ""))
        self.assertIn("python3", printed)
        self.assertEqual(len(self.labels()), len(self.requests()))
        self.assertLess(len(self.labels()), videos)

    def test_ctrl_c_saves_the_requests_already_in_progress(self):
        self.interrupt_after(requests=4)

    def test_ctrl_c_during_the_first_video_still_saves_it(self):
        self.interrupt_after(requests=1)


if __name__ == "__main__":
    unittest.main()
