from __future__ import annotations

import unittest

from captions import Line, as_prompt_text, find_quote, parse_vtt, pick_captions, words_per_minute

AUTO = """WEBVTT
Kind: captions
Language: en

00:00:00.080 --> 00:00:02.000 align:start position:0%

So,<00:00:00.500><c> two</c><00:00:00.900><c> laptops</c>

00:00:02.000 --> 00:00:02.010 align:start position:0%
So, two laptops

00:00:02.010 --> 00:00:04.000 align:start position:0%
So, two laptops
cost<00:00:02.500><c> 600</c><00:00:02.900><c> bucks</c>
"""

CREATOR = """WEBVTT

1
00:01.000 --> 00:03.000
Tom &amp; Ana built this.

2
01:00:02.500 --> 01:00:04.000
- Really?
- Really!
"""


class ReadingCaptions(unittest.TestCase):
    def test_rolling_captions_are_not_repeated(self):
        self.assertEqual(parse_vtt(AUTO), [Line(0.08, "So, two laptops"), Line(2.01, "cost 600 bucks")])

    def test_creator_captions_with_cue_numbers_and_short_times_are_read(self):
        self.assertEqual(
            parse_vtt(CREATOR),
            [Line(1.0, "Tom & Ana built this."), Line(3602.5, "- Really?"), Line(3602.5, "- Really!")],
        )

    def test_times_past_an_hour_show_the_hour(self):
        self.assertEqual(as_prompt_text([Line(5, "a"), Line(3725, "b")]), "[0:05] a\n[1:02:05] b")


class ChoosingCaptions(unittest.TestCase):
    def test_translations_never_replace_the_original_language(self):
        info = {
            "language": "en",
            "subtitles": {"ja": [], "pt": []},
            "automatic_captions": {"en": [], "en-orig": [], "ja": []},
        }
        self.assertEqual(pick_captions(info), ("auto", "en-orig"))

    def test_creator_captions_win_in_the_original_language(self):
        info = {"language": "en-US", "subtitles": {"en": [], "fr": []}, "automatic_captions": {"en-orig": []}}
        self.assertEqual(pick_captions(info), ("creator", "en"))

    def test_unknown_language_uses_the_original_automatic_track(self):
        info = {"language": None, "subtitles": {}, "automatic_captions": {"de-orig": [], "en": []}}
        self.assertEqual(pick_captions(info), ("auto", "de-orig"))

    def test_chat_replay_is_not_captions(self):
        info = {"language": None, "subtitles": {"live_chat": []}, "automatic_captions": {}}
        self.assertIsNone(pick_captions(info))

    def test_no_captions_gives_none(self):
        self.assertIsNone(pick_captions({"subtitles": {}, "automatic_captions": {}}))


class CheckingQuotes(unittest.TestCase):
    L = [Line(1, "So, two laptops"), Line(3, "cost 600 bucks"), Line(70, "that’s the end")]

    def test_quote_across_lines_is_found_at_its_first_line(self):
        self.assertEqual(find_quote(self.L, "Two laptops cost 600", "first_minute", 80), 1)

    def test_quote_outside_its_window_is_rejected(self):
        self.assertIsNone(find_quote(self.L, "that's the end", "first_minute", 80))
        self.assertEqual(find_quote(self.L, "that's the end", "last_minute", 80), 70)

    def test_invented_or_tiny_quote_is_rejected(self):
        self.assertIsNone(find_quote(self.L, "buy this laptop today", "whole", 80))
        self.assertIsNone(find_quote(self.L, "So", "whole", 80))
        self.assertIsNone(find_quote(self.L, "", "whole", 80))

    def test_languages_without_spaces_match_across_lines(self):
        lines = [Line(1, "今日は新しい"), Line(2, "机を作ります")]
        self.assertEqual(find_quote(lines, "新しい机を作ります", "whole", 9), 1)


class SpeakingSpeed(unittest.TestCase):
    def test_words_are_counted_per_minute(self):
        self.assertEqual(words_per_minute([Line(0, "one two three"), Line(20, "four five six")], 30), 12.0)

    def test_languages_without_spaces_get_no_misleading_number(self):
        self.assertIsNone(words_per_minute([Line(0, "今日は新しい机を作ります")], 30))


if __name__ == "__main__":
    unittest.main()
