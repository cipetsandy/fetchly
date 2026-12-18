import unittest
from unittest.mock import patch

from app import instagram_rate_limit as rate_limit


class InstagramReelCooldownTests(unittest.TestCase):
    def setUp(self):
        rate_limit.reset_instagram_reel_cooldown()

    def tearDown(self):
        rate_limit.reset_instagram_reel_cooldown()

    def test_no_cooldown_on_fresh_process(self):
        rate_limit.check_instagram_reel_cooldown()

    def test_rate_limit_starts_default_ten_minute_cooldown(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(rate_limit.time, "monotonic", return_value=100.0):
            rate_limit.start_instagram_reel_cooldown()
        with patch.object(rate_limit.time, "monotonic", return_value=101.0):
            with self.assertRaises(rate_limit.InstagramRateLimitActive) as caught:
                rate_limit.check_instagram_reel_cooldown()
        self.assertIn("about 10 minute(s)", str(caught.exception))
        self.assertIn("does not require or accept", str(caught.exception))

    def test_cooldown_expires_and_requests_can_resume(self):
        with patch.dict("os.environ", {"INSTAGRAM_RATE_LIMIT_COOLDOWN_SECONDS": "60"}), patch.object(rate_limit.time, "monotonic", return_value=100.0):
            rate_limit.start_instagram_reel_cooldown()
        with patch.object(rate_limit.time, "monotonic", return_value=161.0):
            rate_limit.check_instagram_reel_cooldown()

    def test_configured_cooldown_is_clamped(self):
        with patch.dict("os.environ", {"INSTAGRAM_RATE_LIMIT_COOLDOWN_SECONDS": "5"}), patch.object(rate_limit.time, "monotonic", return_value=100.0):
            rate_limit.start_instagram_reel_cooldown()
        with patch.object(rate_limit.time, "monotonic", return_value=101.0):
            with self.assertRaises(rate_limit.InstagramRateLimitActive) as caught:
                rate_limit.check_instagram_reel_cooldown()
        self.assertIn("about 1 minute(s)", str(caught.exception))

    def test_only_recognized_instagram_limit_error_starts_cooldown(self):
        self.assertTrue(rate_limit.is_anonymous_rate_limit_error(
            RuntimeError("Instagram is temporarily limiting anonymous downloads")
        ))
        self.assertFalse(rate_limit.is_anonymous_rate_limit_error(
            RuntimeError("unsupported media format")
        ))


if __name__ == "__main__":
    unittest.main(verbosity=2)
