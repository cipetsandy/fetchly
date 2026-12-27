import json
import unittest

from app.instagram_public_probe import (
    PublicInstagramProbeError,
    canonical_public_url,
    parse_public_page,
)


class PublicInstagramProbeTests(unittest.TestCase):
    def test_canonicalizes_public_reel_and_post(self):
        self.assertEqual(
            canonical_public_url("https://instagram.com/reel/AbCd12345/?utm=x"),
            "https://www.instagram.com/reel/AbCd12345/",
        )
        self.assertEqual(
            canonical_public_url("https://www.instagram.com/p/AbCd12345/"),
            "https://www.instagram.com/p/AbCd12345/",
        )

    def test_rejects_non_instagram_and_private_routes(self):
        for url in (
            "https://example.com/p/AbCd12345/",
            "https://www.instagram.com/stories/name/123/",
            "https://name:pass@www.instagram.com/p/AbCd12345/",
        ):
            with self.subTest(url=url), self.assertRaises(PublicInstagramProbeError):
                canonical_public_url(url)

    def test_extracts_single_video_from_public_page_json(self):
        video_url = "https://scontent.cdninstagram.com/video.mp4"
        html = '<script type="application/json">' + json.dumps({
            "graphql": {"shortcode_media": {"is_video": True, "video_url": video_url}}
        }) + "</script>"
        items = parse_public_page(html, "https://www.instagram.com/reel/AbCd12345/")
        self.assertEqual([(item.kind, item.url) for item in items], [("video", video_url)])

    def test_extracts_mixed_carousel_in_original_order(self):
        photo_url = "https://scontent.cdninstagram.com/photo.jpg"
        video_url = "https://scontent-abc.fbcdn.net/video.mp4"
        html = '<script type="application/json">' + json.dumps({
            "data": {"shortcode_media": {"edge_sidecar_to_children": {"edges": [
                {"node": {"is_video": False, "display_url": photo_url}},
                {"node": {"is_video": True, "video_versions": [{"url": video_url}]}},
            ]}}}
        }) + "</script>"
        items = parse_public_page(html, "https://www.instagram.com/p/AbCd12345/")
        self.assertEqual(
            [(item.kind, item.url) for item in items],
            [("photo", photo_url), ("video", video_url)],
        )

    def test_extracts_nested_image_versions_candidates(self):
        image_url = "https://scontent.cdninstagram.com/photo-versions.jpg"
        html = '<script type="application/json">' + json.dumps({
            "media": {"is_video": False, "image_versions2": {
                "candidates": [{"url": image_url}]
            }}
        }) + "</script>"
        items = parse_public_page(html, "https://www.instagram.com/p/AbCd12345/")
        self.assertEqual([(item.kind, item.url) for item in items], [("photo", image_url)])

    def test_uses_open_graph_fallback(self):
        image_url = "https://scontent.cdninstagram.com/cover.jpg"
        html = f'<meta property="og:image" content="{image_url}">'
        items = parse_public_page(html, "https://www.instagram.com/p/AbCd12345/")
        self.assertEqual(items[0].kind, "photo")
        self.assertEqual(items[0].url, image_url)

    def test_rejects_non_cdn_media_urls(self):
        html = '<meta property="og:image" content="https://evil.example/image.jpg">'
        with self.assertRaises(PublicInstagramProbeError):
            parse_public_page(html, "https://www.instagram.com/p/AbCd12345/")

    def test_reel_cover_image_is_not_reported_as_video(self):
        html = '<meta property="og:image" content="https://scontent.cdninstagram.com/reel-cover.jpg">'
        with self.assertRaisesRegex(
            PublicInstagramProbeError,
            "no playable Reel video URL",
        ):
            parse_public_page(html, "https://www.instagram.com/reel/AbCd12345/")

    def test_reel_embedded_photo_only_is_not_reported_as_video(self):
        image_url = "https://scontent.cdninstagram.com/reel-cover.jpg"
        html = '<script type="application/json">' + json.dumps({
            "media": {"is_video": False, "display_url": image_url}
        }) + "</script>"
        with self.assertRaisesRegex(
            PublicInstagramProbeError,
            "no playable Reel video URL",
        ):
            parse_public_page(html, "https://www.instagram.com/reel/AbCd12345/")


if __name__ == "__main__":
    unittest.main(verbosity=2)
