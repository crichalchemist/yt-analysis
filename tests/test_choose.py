from __future__ import annotations

import unittest

from choose import Listed, eligible, make_plan, request_range, score


def channel(views, age=100):
    return [Listed(f"v{i}", f"t{i}", i, v, age, 600) for i, v in enumerate(views)]


class ChoosingVideos(unittest.TestCase):
    def test_a_growing_channels_old_hit_still_counts_as_strong(self):
        views = [10_000 - 100 * i for i in range(90)]  # newest first, so the channel is growing
        views[80] = 9_000  # below today's normal, about 4 times its neighbors
        self.assertEqual(make_plan(channel(views)).strong[0], "v80")

    def test_score_is_relative_to_twenty_neighbors(self):
        self.assertEqual(score(channel([100] * 20 + [1000] + [100] * 20))["v20"], 10.0)

    def test_the_newest_video_is_judged_by_the_next_twenty(self):
        self.assertEqual(score(channel([300] + [100] * 20 + [900] * 40))["v0"], 3.0)

    def test_videos_nobody_watched_do_not_break_the_score(self):
        self.assertEqual(score(channel([5] + [0] * 30))["v0"], 5.0)

    def test_new_and_unviewable_videos_are_left_out(self):
        vids = [
            Listed("new", "", 0, 5, 29, 9),
            Listed("members", "", 1, None, 90, 9),
            Listed("undated", "", 2, 5, None, 9),
            Listed("ok", "", 3, 5, 30, 9),
        ]
        self.assertEqual([v.id for v in eligible(vids)], ["ok"])

    def test_only_the_200_newest_eligible_videos_count(self):
        chosen = eligible(channel([5] * 250))
        self.assertEqual((len(chosen), chosen[0].id, chosen[-1].id), (200, "v0", "v199"))

    def test_groups_are_a_quarter_with_spares_to_a_third_and_never_overlap(self):
        p = make_plan(channel(range(1, 41)))
        self.assertEqual((p.mode, p.target, len(p.strong), len(p.weak)), ("compare", 10, 13, 13))
        self.assertFalse(set(p.strong) & set(p.weak))

    def test_weakest_video_is_tried_first_in_the_weak_group(self):
        views = [100] * 60
        views[30] = 1
        self.assertEqual(make_plan(channel(views)).weak[0], "v30")

    def test_groups_stop_at_thirty(self):
        p = make_plan(channel(range(1, 201)))
        self.assertEqual((p.target, len(p.strong)), (30, 66))

    def test_small_channel_gets_no_strong_or_weak_claim(self):
        p = make_plan(channel(range(1, 40)))
        self.assertEqual((p.mode, p.strong, p.weak, p.recent[0], p.target), ("habits", [], [], "v0", 30))

    def test_estimate_covers_repeat_questions_and_skips_finished_labels(self):
        self.assertEqual(request_range(make_plan(channel(range(1, 201))), 25), (35, 45))

    def test_estimate_for_a_tiny_channel_counts_only_the_videos_it_has(self):
        self.assertEqual(request_range(make_plan(channel([5] * 7)), 0), (7, 17))

    def test_nothing_left_to_label_costs_nothing(self):
        self.assertEqual(request_range(make_plan(channel([5] * 7)), 7), (0, 0))


if __name__ == "__main__":
    unittest.main()
