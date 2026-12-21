from __future__ import annotations

import json
import time
import unittest
from unittest import mock

from acquire import (
    FetchError, channel_videos_url, download_copy, fetch_captions, fetch_info, fetch_preview_images, list_channel,
)
from tests.support import FakeWorld


class ChannelLinks(unittest.TestCase):
    def test_every_common_channel_link_reaches_the_regular_videos(self):
        for given, want in {
            "@mkbhd": "https://www.youtube.com/@mkbhd/videos",
            "mkbhd": "https://www.youtube.com/@mkbhd/videos",
            " https://www.youtube.com/@mkbhd/ ": "https://www.youtube.com/@mkbhd/videos",
            "youtube.com/@mkbhd/shorts": "https://www.youtube.com/@mkbhd/videos",
            "https://www.youtube.com/@mkbhd?si=x": "https://www.youtube.com/@mkbhd/videos",
            "https://m.youtube.com/channel/UC123/featured": "https://www.youtube.com/channel/UC123/videos",
            "https://www.youtube.com/c/name": "https://www.youtube.com/c/name/videos",
            "https://www.youtube.com/user/name": "https://www.youtube.com/user/name/videos",
            "https://www.youtube.com/name": "https://www.youtube.com/name/videos",
            "youtube.com/name/featured": "https://www.youtube.com/name/videos",
            "@YouTubeCreators": "https://www.youtube.com/@YouTubeCreators/videos",
            "MyYoutubeChannel": "https://www.youtube.com/@MyYoutubeChannel/videos",
            "UCBJycsmduvYEL83R_U4JriQ": "https://www.youtube.com/channel/UCBJycsmduvYEL83R_U4JriQ/videos",
        }.items():
            with self.subTest(given):
                self.assertEqual(channel_videos_url(given), want)

    def test_single_video_link_is_explained(self):
        for given in ("https://youtu.be/abc", "https://www.youtube.com/watch?v=abc", "https://www.youtube.com/shorts/abc"):
            with self.subTest(given), self.assertRaisesRegex(ValueError, "single video"):
                channel_videos_url(given)

    def test_other_links_are_refused(self):
        for given in ("https://example.com/@x", "youtube.com", "youtube.com/feed/subscriptions", "youtube.com/hashtag/wood",
                      "youtube.com/results?search_query=x", "https://www.youtube.com/playlist?list=PL1", "", "two words"):
            with self.subTest(given), self.assertRaises(ValueError):
                channel_videos_url(given)


class Fetching(unittest.TestCase):
    def setUp(self):
        self.world = FakeWorld().__enter__()
        self.addCleanup(self.world.__exit__)
        self.folder = self.world.root / "100% wood" / "vid1"

    def test_listing_keeps_order_views_and_age(self):
        self.world.listing([("a", 500, 3), ("b", None, 40), ("c", 700, 400)])
        channel = list_channel("@woodshop")
        self.assertEqual((channel.id, channel.handle, channel.name), ("UC123", "woodshop", "Wood Shop"))
        self.assertEqual(
            [(v.id, v.title, v.position, v.views, v.age_days, v.duration) for v in channel.videos],
            [("a", "Title a", 0, 500, 3, 600), ("b", "Title b", 1, None, 40, 600), ("c", "Title c", 2, 700, 400, 600)],
        )

    def test_browser_cookies_are_used_only_when_named(self):
        self.world.listing([])
        list_channel("@woodshop")
        list_channel("@woodshop", browser="chrome")
        without, with_browser = (call["args"] for call in self.world.calls("yt-dlp"))
        self.assertNotIn("--cookies-from-browser", without)
        self.assertEqual(with_browser[with_browser.index("--cookies-from-browser") + 1], "chrome")

    def test_personal_ytdlp_settings_are_ignored(self):
        self.world.listing([])
        self.world.info("vid1")
        list_channel("@woodshop")
        fetch_captions(fetch_info("vid1", self.folder), self.folder)
        download_copy(self.folder)
        calls = self.world.calls("yt-dlp")
        self.assertEqual(len(calls), 4)
        self.assertTrue(all("--ignore-config" in call["args"] for call in calls))

    def test_one_lookup_serves_captions_thumbnail_and_video(self):
        self.world.info("vid1")
        captions = fetch_captions(fetch_info("vid1", self.folder), self.folder)
        copy = download_copy(self.folder)
        self.assertEqual((captions.name, copy.name), ("captions.en-orig.vtt", "copy.mp4"))
        self.assertTrue((self.folder / "thumbnail.webp").exists())
        lookup, *later = self.world.calls("yt-dlp")
        self.assertIn("https://www.youtube.com/watch?v=vid1", lookup["args"])
        self.assertFalse([a for call in later for a in call["args"] if "youtube.com" in a])

    def test_creator_captions_are_requested_as_creator_captions(self):
        self.world.info("vid1", subtitles={"en": [{"ext": "vtt"}]})
        fetch_captions(fetch_info("vid1", self.folder), self.folder)
        args = self.world.calls("yt-dlp")[-1]["args"]
        self.assertIn("--write-subs", args)
        self.assertNotIn("--write-auto-subs", args)

    def test_captions_already_on_disk_are_not_fetched_again(self):
        self.world.info("vid1")
        info = fetch_info("vid1", self.folder)
        first = fetch_captions(info, self.folder)
        self.assertEqual(fetch_captions(info, self.folder), first)
        self.assertEqual(len(self.world.calls("yt-dlp")), 2)

    def test_video_without_captions_gives_none(self):
        self.world.info("vid1", automatic_captions={})
        self.assertIsNone(fetch_captions(fetch_info("vid1", self.folder), self.folder))

    def test_blocked_request_reports_youtubes_reason(self):
        self.world.write("fail.txt", "vid1")
        with self.assertRaisesRegex(FetchError, r"^\[youtube\] vid1: Sign in to confirm you're not a bot$"):
            fetch_info("vid1", self.folder)

    def test_expired_video_links_are_looked_up_again(self):
        self.world.info("vid1")
        fetch_info("vid1", self.folder)
        for hours, lookups in ((1, 1), (4, 2)):
            saved = json.loads((self.folder / "info.json").read_text())
            saved["epoch"] = time.time() - hours * 3600
            (self.folder / "info.json").write_text(json.dumps(saved))
            fetch_info("vid1", self.folder)
            self.assertEqual(len(self.world.calls("yt-dlp")), lookups)

    def test_preview_images_are_saved_and_spread_over_a_long_video(self):
        info = self.world.info("vid1")
        board = info["formats"][0]
        board["fragments"] = []
        for i in range(20):
            self.world.write(f"sheet{i}", str(i))
            board["fragments"].append({"url": (self.world.data / f"sheet{i}").as_uri()})
        images, seconds, columns, rows = fetch_preview_images(info, self.folder)
        self.assertEqual((seconds, columns, rows), (5.0, 5, 5))
        self.assertEqual([p.read_text() for p, _ in images], ["0", "2", "5", "7", "10", "12", "15", "17"])
        self.assertEqual([start for _, start in images][:3], [0.0, 250.0, 625.0])

    def test_preview_images_do_not_depend_on_pythons_web_certificates(self):
        info = self.world.info("vid1")
        with mock.patch("urllib.request.urlopen", side_effect=OSError("CERTIFICATE_VERIFY_FAILED")):
            self.assertEqual(len(fetch_preview_images(info, self.folder)[0]), 5)

    def test_upright_videos_are_copied_too(self):
        upright = {"format_id": "602", "width": 144, "height": 256, "vcodec": "vp09", "acodec": "none"}
        self.world.info("vid1", formats=[upright])
        fetch_info("vid1", self.folder)
        self.assertEqual(download_copy(self.folder).name, "copy.mp4")

    def test_a_missing_thumbnail_is_explained(self):
        self.world.info("vid1")
        self.world.write("no_thumbnail.txt", "vid1")
        with self.assertRaisesRegex(FetchError, "thumbnail"):
            fetch_captions(fetch_info("vid1", self.folder), self.folder)

    def test_video_without_preview_images_is_reported(self):
        with self.assertRaisesRegex(FetchError, "preview"):
            fetch_preview_images(self.world.info("vid1", formats=[]), self.folder)


if __name__ == "__main__":
    unittest.main()
