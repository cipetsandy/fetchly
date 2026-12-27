# Anonymous Instagram extractor prototype

This branch contains an isolated, read-only proof of concept inspired by the
public-page extraction approach evaluated in OmniGet. It is an independent
implementation; it does not copy OmniGet source code.

## Scope

- Accepts only public Instagram \`/p/{shortcode}/\` and \`/reel/{shortcode}/\` links.
- Makes one anonymous HTML page request; no login, cookies, account sessions,
  GraphQL calls, Cobalt, or yt-dlp.
- Parses JSON embedded in the returned page and falls back to Open Graph tags.
- Preserves carousel child order and distinguishes photos from videos.
- Allows only HTTPS Instagram CDN media hosts.
- Is not connected to FastAPI routes or the production frontend.

Instagram can change page markup or restrict automated requests. A parser test
passing does not prove Instagram will return media to a live anonymous request.
Use only public content that you own or have permission to use and comply with
Instagram's terms.

## Local tests

From the \`backend\` directory:

\`\`\`bash
python -m unittest tests.test_instagram_public_probe -v
\`\`\`

## Next validation gate

Before any integration, run a controlled live check against a public post/Reel
the operator is authorized to use. Record HTTP status, whether media candidates
were exposed, item count, media types, and response time. Do not store cookies,
private content, or downloaded media in test logs.
