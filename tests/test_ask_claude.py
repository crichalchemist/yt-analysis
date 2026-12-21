from __future__ import annotations

import json
import os
import subprocess
import unittest
from unittest import mock

from ask_claude import AccountError, RequestError, ask, image_block
from tests.support import FakeWorld

SCHEMA = {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]}
CONTENT = [{"type": "text", "text": "hello"}]


class AskingClaude(unittest.TestCase):
    def setUp(self):
        self.world = FakeWorld().__enter__()
        self.addCleanup(self.world.__exit__)
        self.world.write("answers.json", json.dumps({"topic": "shelves"}))

    def ask(self, billing="subscription"):
        return ask(CONTENT, SCHEMA, "Label it.", billing)

    def fails_with(self, **result):
        self.world.write("fail_from.txt", "1")
        self.world.write("failure.json", json.dumps(result))

    def test_answers_come_back_with_the_model_that_gave_them(self):
        reply = self.ask()
        self.assertEqual((reply.answers, reply.model), ({"topic": "shelves"}, "claude-sonnet-5-5"))
        sent = self.world.calls("claude")[0]["input"]
        self.assertEqual(sent, {"type": "user", "message": {"role": "user", "content": CONTENT}})

    def test_choosing_the_subscription_hides_the_api_key(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "t"}):
            self.ask("subscription")
        self.assertEqual(self.world.calls("claude")[0]["secrets_seen"], [])

    def test_choosing_the_api_key_keeps_it(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}):
            self.ask("api-key")
        self.assertEqual(self.world.calls("claude")[0]["secrets_seen"], ["ANTHROPIC_API_KEY"])

    def test_being_billed_to_the_wrong_account_stops_the_run(self):
        self.world.write("key_source.txt", "apiKeyHelper")
        with self.assertRaisesRegex(AccountError, "apiKeyHelper"):
            self.ask("subscription")
        self.world.write("key_source.txt", "none")
        with self.assertRaises(AccountError):
            self.ask("api-key")

    def test_failed_sign_in_is_an_account_problem_even_when_subtype_says_success(self):
        self.fails_with(api_error_status=401, result="Something odd")
        with self.assertRaisesRegex(AccountError, "Something odd"):
            self.ask()

    def test_reaching_a_limit_is_an_account_problem_that_says_when_it_resets(self):
        self.fails_with(result="You've hit your session limit · resets 3:45pm")
        with self.assertRaisesRegex(AccountError, "resets 3:45pm"):
            self.ask()

    def test_other_errors_only_fail_the_one_request(self):
        self.fails_with(api_error_status=500, result="Overloaded")
        with self.assertRaisesRegex(RequestError, "Overloaded"):
            self.ask()

    def test_a_reply_without_answers_fails_the_request(self):
        (self.world.data / "answers.json").unlink()
        with self.assertRaises(RequestError):
            self.ask()

    def test_a_request_that_hangs_fails_alone(self):
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("claude", 240)):
            with self.assertRaisesRegex(RequestError, "240 seconds"):
                self.ask()

    def test_the_fullest_limit_is_reported(self):
        self.assertIsNone(self.ask().limit_used)
        self.world.write("limits.json", json.dumps({"five_hour": 0.2, "seven_day": 0.41}))
        self.assertEqual(self.ask().limit_used, 0.41)

    def test_requests_have_no_tools_and_never_use_bare(self):
        self.ask()
        args = self.world.calls("claude")[0]["args"]
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertIn("--safe-mode", args)
        self.assertNotIn("--bare", args)

    def test_picture_type_comes_from_the_picture_not_its_name(self):
        path = self.world.root / "thumb.jpg"
        for start, kind in ((b"RIFF1234WEBPVP8 ", "webp"), (b"\xff\xd8\xff\xe0", "jpeg"), (b"\x89PNG\r\n\x1a\n", "png")):
            path.write_bytes(start)
            self.assertEqual(image_block(path)["source"]["media_type"], f"image/{kind}")


if __name__ == "__main__":
    unittest.main()
