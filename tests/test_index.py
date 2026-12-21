from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import index
from acquire import Channel
from choose import Listed, Plan
from watch import Watched

PLAN = Plan("compare", 1, ["a"], ["b"], ["a", "b", "c"])
INFO = {"upload_date": "20250601", "view_count": 900, "like_count": 50, "comment_count": 4}


def channel(views=100, ids="abc"):
    return Channel("UC1", "shop", "Shop", [Listed(i, f"T{i}", n, views, 60, 300) for n, i in enumerate(ids)])


class StoringResults(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.path = Path(home.name) / "new folder" / "channel.db"
        self.db = index.open_db(self.path)
        self.addCleanup(self.db.close)
        index.save_scan(self.db, channel(), PLAN)

    def test_a_scan_comes_back_as_it_was_saved(self):
        self.assertEqual(index.load_scan(self.db), (channel(), PLAN))

    def test_a_folder_that_was_never_scanned_is_recognized(self):
        self.assertIsNone(index.load_scan(index.open_db(self.path.with_name("other.db"))))

    def test_scanning_again_updates_views_and_keeps_finished_labels(self):
        index.save_label(self.db, "a", "h1", "m", {"format": "list"})
        index.set_state(self.db, "a", "labeled")
        index.save_scan(self.db, channel(views=250, ids="xab"), PLAN)
        self.assertTrue(index.has_label(self.db, "a", "h1"))
        self.assertEqual(index.summary(self.db)["states"], {"labeled": 1})
        self.assertEqual([(v.id, v.views) for v in index.load_scan(self.db)[0].videos], [("x", 250), ("a", 250), ("b", 250)])

    def test_a_label_counts_only_for_the_inputs_it_was_made_from(self):
        index.save_label(self.db, "a", "h1", "m", {})
        self.assertTrue(index.has_label(self.db, "a", "h1"))
        self.assertFalse(index.has_label(self.db, "a", "h2"))
        self.assertFalse(index.has_label(self.db, "b", "h1"))

    def test_a_label_survives_a_crash_right_after_saving(self):
        index.save_label(self.db, "a", "h1", "m", {"format": "list"})
        self.assertTrue(index.has_label(index.open_db(self.path), "a", "h1"))

    def test_summary_ignores_missing_measurements(self):
        for video, shots, words, source in (("a", 6.0, 150.0, "copy"), ("b", None, None, "preview"), ("c", 10.0, 170.0, "copy")):
            index.save_measurements(self.db, video, INFO, Watched(source, shots, 3, []), words)
            index.set_state(self.db, video, "labeled")
        index.set_groups(self.db, {"a": "strong", "b": "weak"})
        got = index.summary(self.db)
        self.assertEqual((got["shots_per_minute"], got["words_per_minute"], got["preview_only"]), (8.0, 160.0, 1))
        self.assertEqual(got["groups"], {"strong": 1, "weak": 1})

    def test_summary_of_a_fresh_scan_has_no_numbers_yet(self):
        got = index.summary(self.db)
        self.assertEqual((got["views"], got["states"], got["shots_per_minute"]), (100, {}, None))

    def test_scanning_again_keeps_the_groups_of_a_finished_run(self):
        index.set_groups(self.db, {"a": "strong", "b": "weak"})
        index.save_scan(self.db, channel(views=250), PLAN)
        index.set_state(self.db, "a", "labeled")
        self.assertEqual(index.summary(self.db)["groups"], {"strong": 1})

    def test_choosing_again_replaces_the_old_groups(self):
        index.set_groups(self.db, {"a": "strong", "b": "weak"})
        index.set_groups(self.db, {"c": "recent"})
        for video in "abc":
            index.set_state(self.db, video, "labeled")
        self.assertEqual(index.summary(self.db)["groups"], {"recent": 1})

    def test_failures_keep_their_reason(self):
        index.set_state(self.db, "b", "failed", "Private video")
        self.assertEqual(index.summary(self.db)["failures"], [("Tb", "Private video")])


if __name__ == "__main__":
    unittest.main()
