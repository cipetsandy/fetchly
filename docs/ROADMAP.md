# Fetchly development roadmap

## Current foundation
- Next.js frontend scaffold
- FastAPI backend scaffold
- Health endpoint
- URL validation and platform identification (no remote fetching or downloading)

## MVP milestones
1. Finish responsive landing page and accessibility checks.
2. Add clear terms, privacy, copyright and acceptable-use pages.
3. Select one platform integration only after reviewing its official API, terms and permitted use cases.
4. Add user-owned file utilities (for example image compression) that do not depend on bypassing platform restrictions.
5. Add rate limits, abuse monitoring, request logging with privacy safeguards, and file-size limits before public launch.
6. Deploy frontend and API separately; configure production CORS and HTTPS.
7. Add analytics and monetization only after policy and consent requirements are met.

## Responsible-use requirements
- Do not bypass private-account access, login walls, DRM, paywalls or technical restrictions.
- Do not download or redistribute content without the necessary rights and permissions.
- Never ask users for social-media passwords or session cookies.
- Do not fetch arbitrary user-provided URLs from the backend. If remote fetching is ever introduced, use strict host allowlists, DNS/IP protections, timeouts and response-size limits to prevent SSRF.
- Review each platform's current official terms and API policies before enabling an integration.
