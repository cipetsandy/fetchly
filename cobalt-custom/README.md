# Fetchly custom Cobalt build

This folder contains a reproducible Dockerfile for a self-hosted Cobalt API with the upstream Instagram extractor fix for Reels returning cover images instead of video.

## Pinned upstream source

- Cobalt base: `imputnet/cobalt@a636575b09de1fc55d9b8cd98cac88f5f2f16b42`
- Instagram fix commit: `d86e505f06fa964cfaa1aac203570a05ee7478a6`
- The fix skips stale Instagram embed responses when a video has no `video_url`, and switches the web GraphQL lookup to `PolarisPostRootQuery` so the extractor can continue to the newer media response format.
- The Dockerfile fetches the exact public commit; it does not track a moving `latest` tag.

## Render deployment (create a separate service first)

Do not replace or delete the existing `fetchly-cobalt-test` service yet. Keep it available as rollback.

1. In Render, create a new **Web Service** and connect the public repository `cipetsandy/fetchly`.
2. Select the branch containing this change (after it is merged, use `main`).
3. Choose **Docker** runtime.
4. Set Dockerfile Path to `cobalt-custom/Dockerfile`. Keep the build context/root directory at the repository root.
5. Add the same non-secret Cobalt environment settings used by the existing service:
   - `API_PORT=10000`
   - `API_AUTH_REQUIRED=1`
   - `API_KEY_URL=file:///etc/secrets/keys.json`
6. Add the existing `keys.json` Secret File to the new service using the same private key configuration. Never paste the key into GitHub or chat.
7. Deploy and confirm the service starts and reports Cobalt version/API health.
8. Test the same public Reel against the new Cobalt service directly. Confirm the response is a video tunnel/redirect or a picker containing a video, not a JPEG preview.
9. Only after a successful direct test, update `COBALT_API_URL` on the Fetchly backend to the new service URL. Keep `COBALT_API_KEY` unchanged if the same key file is used, then redeploy the backend.

## Important limitations

- This improves Cobalt's Instagram metadata lookup; it does not bypass Instagram login walls, private posts, or anonymous rate limits. Instagram may still deny a cloud-server request.
- Do not enable `INSTAGRAM_DEBUG=1` in production by default. Debug output can include snippets of upstream responses.
- The existing Fetchly Carousel endpoint is not modified by this change. Keep the old Cobalt service until Reel and Carousel regression tests pass.
- Cobalt is licensed under AGPL-3.0. Keep the source and this deployment configuration publicly available when offering the modified network service.
