from __future__ import annotations

import json
import re
import unittest

from captions import Line
from extract import RepeatBudget, input_hash, label, load_checklist
from tests.support import FakeWorld, answers
from watch import Sheet

LINES = [Line(1, "Today I am building a small shelf"), Line(3, "and it cost me forty dollars"), Line(70, "sand it first")]


class Labeling(unittest.TestCase):
    def setUp(self):
        self.world = FakeWorld().__enter__()
        self.addCleanup(self.world.__exit__)
        self.picture = self.world.root / "p.webp"
        self.picture.write_bytes(b"RIFF1234WEBPVP8 ")
        self.sheets = [Sheet(self.picture, "one frame every 1 second from 0:00, 8 per row", 60, 0, 1),
                       Sheet(self.picture, "one frame every 10 seconds from 0:00, 9 per row", 12, 0, 10)]
        self.checklist = load_checklist()

    def label(self, repeats=None, **changes):
        self.world.write("answers.json", answers(**changes))
        return label("My shelf", self.picture, self.sheets, LINES, 120, self.checklist, "subscription",
                     repeats or RepeatBudget(10))[0]

    def requests(self):
        return self.world.calls("claude")

    def test_every_question_and_description_is_answered(self):
        got = self.label(thumbnail_has_face=True)
        self.assertEqual(set(got), {q["id"] for q in self.checklist["questions"]}
                         | {"core_message", "topic", "intended_viewer", "format"})
        self.assertEqual((got["format"], got["thumbnail_has_face"]["answer"], got["shows_host"]["answer"]),
                         ("tutorial", True, False))
        self.assertEqual(len(self.requests()), 1)

    def test_the_request_shows_everything_but_never_mentions_performance(self):
        self.label()
        content = self.requests()[0]["input"]["message"]["content"]
        text = "\n".join(block["text"] for block in content if block["type"] == "text")
        self.assertEqual([b["type"] for b in content], ["text", "image", "text", "image", "text", "image", "text"])
        for expected in ("My shelf", "Sheet 2: one frame every 10 seconds from 0:00, 9 per row", "[1:10] sand it first",
                         "- asks_to_subscribe [whole]: Does the speaker ask viewers to subscribe or follow?"):
            self.assertIn(expected, text)
        self.assertIsNone(re.search(r"\b(views?|likes|popular|strong|weak)\b", text, re.IGNORECASE))

    def test_a_real_quote_gets_its_time_from_the_transcript(self):
        got = self.label(says_specific_number={"answer": True, "quote": "it cost me forty dollars"})
        self.assertEqual(got["says_specific_number"], {"answer": True, "at": 3, "quote": "it cost me forty dollars"})

    def test_an_invented_quote_is_asked_again_once_then_unknown(self):
        got = self.label(says_specific_number={"answer": True, "quote": "only nine ninety nine"})
        self.assertIsNone(got["says_specific_number"]["answer"])
        self.assertEqual([len(r["fields"]) for r in self.requests()], [30, 1])
        self.assertEqual(self.requests()[1]["fields"], ["says_specific_number"])

    def test_a_corrected_answer_replaces_the_invented_one(self):
        self.world.write("answers.2.json", answers(says_specific_number={"answer": True, "quote": "forty dollars"}))
        got = self.label(says_specific_number={"answer": True, "quote": "only nine ninety nine"})
        self.assertEqual(got["says_specific_number"]["at"], 3)

    def test_a_quote_from_the_wrong_part_of_the_video_does_not_count(self):
        got = self.label(states_main_claim={"answer": True, "quote": "sand it first"})  # said at 1:10
        self.assertIsNone(got["states_main_claim"]["answer"])

    def test_a_frame_that_does_not_exist_is_rejected(self):
        got = self.label(shows_host={"answer": True, "sheet": 2, "cell": 12},
                         shows_charts={"answer": True, "sheet": 2, "cell": 13},
                         shows_closeups={"answer": True, "sheet": 3, "cell": 1})
        self.assertEqual((got["shows_host"]["answer"], got["shows_charts"]["answer"], got["shows_closeups"]["answer"]),
                         (True, None, None))

    def test_a_frame_from_the_wrong_moment_does_not_count(self):
        def opens_on_camera(sheet, cell):
            return self.label(host_opens_on_camera={"answer": True, "sheet": sheet, "cell": cell})["host_opens_on_camera"]["answer"]
        self.assertEqual(opens_on_camera(1, 10), True)  # 0:09
        self.assertIsNone(opens_on_camera(1, 11))  # 0:10, too late for "within the first 10 seconds"
        self.assertIsNone(opens_on_camera(2, 5))  # 0:40
        self.assertIsNone(self.label(text_added_early={"answer": True, "sheet": 2, "cell": 7})["text_added_early"]["answer"])  # 1:00

    def test_repeats_stop_when_the_run_has_used_them_up(self):
        budget = RepeatBudget(1)
        invented = {"says_specific_number": {"answer": True, "quote": "only nine ninety nine"}}
        self.label(budget, **invented)
        got = self.label(budget, **invented)
        self.assertIsNone(got["says_specific_number"]["answer"])
        self.assertEqual([len(r["fields"]) for r in self.requests()], [30, 1, 30])

    def test_a_paid_label_is_kept_when_the_repeat_question_fails(self):
        self.world.write("fail_from.txt", "2")
        self.world.write("failure.json", json.dumps({"result": "You've hit your session limit"}))
        got = self.label(thumbnail_has_face=True, says_specific_number={"answer": True, "quote": "only nine ninety nine"})
        self.assertEqual((got["thumbnail_has_face"]["answer"], got["says_specific_number"]["answer"]), (True, None))

    def test_changed_questions_or_captions_need_a_new_label(self):
        same = input_hash(self.checklist, "My shelf", LINES, "copy")
        self.assertEqual(input_hash(load_checklist(), "My shelf", list(LINES), "copy"), same)
        reworded = load_checklist()
        reworded["questions"][0]["ask"] += " Really?"
        changed = [input_hash(reworded, "My shelf", LINES, "copy"), input_hash(self.checklist, "My shelf", LINES[:2], "copy"),
                   input_hash(self.checklist, "My shelf", LINES, "preview"), input_hash(self.checklist, "New", LINES, "copy")]
        self.assertEqual(len({same, *changed}), 5)


if __name__ == "__main__":
    unittest.main()
