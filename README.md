# Fetchly

**All Your Media. One Place.**

Fetchly is an open-source media utility platform with a Next.js frontend and a FastAPI backend.

## Project structure
- `frontend/` — Next.js web application
- `backend/` — Python FastAPI service
- `docs/ROADMAP.md` — development milestones and responsible-use requirements

## Current status
- Responsive landing-page foundation
- FastAPI health endpoint
- URL validation and supported-platform identification endpoint
- Instagram public Reel download endpoint (experimental; anonymous access may be rate-limited by Instagram)
- Instagram post/Reel preview endpoint using Meta's oEmbed response
- Other listed platforms are identified by the inspect endpoint only; their downloads are not enabled yet

### Instagram download limitations
- Only public Instagram Reel URLs are currently supported for downloading.
- Fetchly does not request Instagram passwords, session cookies, or account linking.
- Instagram may block or rate-limit anonymous requests, especially from cloud-hosted server IP addresses. A valid public Reel link therefore does not guarantee a successful download.
- Download output is limited to MP4 files up to 100 MB, and the backend checks for an audio track before returning the file.
- Private content, login walls, DRM, and other access controls are not bypassed.

## Run locally

### Frontend
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:3000.

### Backend
```bash
cd backend
python -m venv .venv
```

Activate the environment:
- Windows CMD: `.venv\\Scripts\\activate`
- macOS/Linux: `source .venv/bin/activate`

Then run:
```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

API docs: http://localhost:8000/docs  
Health check: http://localhost:8000/health

### Inspect endpoint
Send a POST request to `/api/v1/inspect` with JSON:
```json
{"url":"https://www.instagram.com/reel/example/"}
```
This validates and identifies a URL. For Instagram public Reels it reports that a download endpoint is available, but actual retrieval remains subject to Instagram's anonymous-access restrictions.

## Responsible use
Fetchly is intended for public or user-authorized media and tools permitted by platform terms and applicable law. It must not bypass private-account access, login walls, DRM, paywalls, or other technical restrictions. Never submit passwords or session cookies. Users are responsible for having the necessary rights to submitted content.

## License
MIT. See [LICENSE](LICENSE).
