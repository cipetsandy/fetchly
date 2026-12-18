import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app import routes
from app.instagram_rate_limit import InstagramRateLimitActive


class InstagramReelCooldownRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_active_cooldown_returns_429_without_calling_downloader(self):
        with patch.object(
            routes,
            "check_instagram_reel_cooldown",
            side_effect=InstagramRateLimitActive("Please retry after cooldown."),
        ), patch.object(routes, "run_in_threadpool", new=AsyncMock()) as download:
            with self.assertRaises(HTTPException) as caught:
                await routes.instagram_download(
                    routes.InspectRequest(url="https://www.instagram.com/reel/AbCd12345/")
                )

        self.assertEqual(caught.exception.status_code, 429)
        self.assertIn("cooldown", caught.exception.detail)
        download.assert_not_awaited()


if __name__ == "__main__":
    unittest.main(verbosity=2)
