from __future__ import annotations

import json
import os
import subprocess
import unittest
from unittest import mock

import check
from tests.support import FakeWorld

HELPER = "[debug] Optional libraries: pycrypto-4.2.0, yt_dlp_ejs-0.9.0\n[debug] JS runtimes: deno-2.9.9\n"
NO_HELPER = "[debug] Optional libraries: pycrypto-4.2.0\n[debug] JS runtimes: deno-2.9.9\n"
NO_RUNTIME = "[debug] Optional libraries: yt_dlp_ejs-0.9.0\n[debug] JS runtimes: none\n"
LOGIN = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max", "apiKeySource": None,
         "email": "someone@example.com", "orgName": "Secret Org"}
NO_LOGIN = {"loggedIn": False, "authMethod": "none", "subscriptionType": None, "apiKeySource": None}
MACPORTS = {name: f"/opt/local/bin/{name}" for name in ("yt-dlp", "ffmpeg", "port")}
HOMEBREW = {name: f"/opt/homebrew/bin/{name}" for name in ("yt-dlp", "ffmpeg", "brew")}


class Checking(unittest.TestCase):
    def setUp(self):
        self.world = FakeWorld().__enter__()
        self.addCleanup(self.world.__exit__)
        self.world.write("yt-dlp-debug.txt", HELPER)
        self.world.write("auth.json", json.dumps(LOGIN))

    def check(self, tools=HOMEBREW, missing=()):
        found = {"claude": "/bin/claude", **tools}
        for name in missing:
            del found[name]
        with mock.patch("shutil.which", found.get), \
                mock.patch("check._first_line", return_value="#!/opt/local/Versions/3.15/bin/python3.15"):
            return check.check()

    def fixes(self, **options):
        return [problem["fix"] for problem in self.check(**options)["problems"]]

    def test_everything_ready(self):
        got = self.check()
        self.assertEqual((got["ok"], got["problems"]), (True, []))
        self.assertEqual(got["accounts"], [{"billing": "subscription", "name": "your Claude Max plan"}])

    def test_email_and_organization_never_appear(self):
        shown = json.dumps(self.check())
        self.assertNotIn("someone@example.com", shown)
        self.assertNotIn("Secret Org", shown)

    def test_an_api_key_and_a_login_offer_both_choices_key_first(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-secret"}):
            got = self.check()
        self.assertEqual([a["billing"] for a in got["accounts"]], ["api-key", "subscription"])
        self.assertNotIn("sk-secret", json.dumps(got))

    def test_an_api_key_alone_is_enough(self):
        self.world.write("auth.json", json.dumps(NO_LOGIN))
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-secret"}):
            got = self.check()
        self.assertEqual((got["ok"], [a["billing"] for a in got["accounts"]]), (True, ["api-key"]))

    def test_no_way_to_pay_is_a_problem(self):
        self.world.write("auth.json", json.dumps(NO_LOGIN))
        self.assertEqual(self.fixes(), ["claude auth login"])

    def test_a_missing_tool_gives_the_command_for_the_manager_they_have(self):
        self.assertEqual(self.fixes(tools=MACPORTS, missing=["ffmpeg"]), ["sudo port install ffmpeg"])
        self.assertEqual(self.fixes(tools=HOMEBREW, missing=["ffmpeg"]), ["brew install ffmpeg"])

    def test_with_both_managers_the_one_already_in_use_wins(self):
        self.assertEqual(self.fixes(tools={**MACPORTS, "brew": "/usr/local/bin/brew"}, missing=["ffmpeg"]),
                         ["sudo port install ffmpeg"])

    def test_with_both_managers_and_nothing_installed_both_commands_are_given(self):
        both = {"port": "/opt/local/bin/port", "brew": "/opt/homebrew/bin/brew"}
        self.assertEqual(self.fixes(tools=both),
                         ["brew install yt-dlp, or sudo port install yt-dlp", "brew install ffmpeg, or sudo port install ffmpeg"])

    def test_without_a_manager_the_fix_starts_with_getting_one(self):
        fixes = self.fixes(tools={"yt-dlp": "/usr/local/bin/yt-dlp"})
        self.assertEqual(fixes, ["Install Homebrew from https://brew.sh, then run: brew install ffmpeg"])

    def test_missing_claude_is_reported_without_crashing(self):
        got = self.check(missing=["claude"])
        self.assertEqual((got["ok"], got["accounts"], len(got["problems"])), (False, [], 1))
        self.assertIn("Claude Code", got["problems"][0]["what"])

    def test_a_tool_that_hangs_is_reported_without_crashing(self):
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("claude", 60)):
            got = self.check()
        self.assertEqual((got["ok"], got["accounts"]), (False, []))
        self.assertIn("too long", got["problems"][0]["what"])

    def test_the_macports_helper_fix_matches_ytdlps_own_python(self):
        self.world.write("yt-dlp-debug.txt", NO_HELPER)
        self.assertEqual(self.fixes(tools=MACPORTS), ["sudo port install yt-dlp-ejs +python315"])

    def test_the_helper_is_judged_by_what_ytdlp_reports(self):
        self.world.write("yt-dlp-debug.txt", NO_RUNTIME)
        self.assertEqual(self.fixes(tools=HOMEBREW), ["brew reinstall yt-dlp"])
        self.assertIn("https://github.com/yt-dlp/yt-dlp/wiki/EJS",
                      self.fixes(tools={**HOMEBREW, "yt-dlp": "/Users/x/bin/yt-dlp"})[0])


if __name__ == "__main__":
    unittest.main()
