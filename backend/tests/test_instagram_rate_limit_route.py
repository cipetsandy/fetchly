import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app import routes
from app.instagram_downloader import InstagramDownloadError


class InstagramReelRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_reel_request_is_not_blocked_by_a_local_cooldown(self):
        with patch.object(
            routes,
            "run_in_threadpool",
            new=AsyncMock(side_effect=InstagramDownloadError("provider could not access this Reel")),
        ) as downloader:
            with self.assertRaises(HTTPException) as caught:
                await routes.instagram_download(
                    routes.InspectRequest(url="https://www.instagram.com/reel/AbCd12345/")
                )

        self.assertEqual(caught.exception.status_code, 422)
        self.assertNotIn("minute", caught.exception.detail)
        downloader.assert_awaited_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
