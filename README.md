# Fetchly

**All Your Media. One Place.**

Fetchly is an open-source media utility platform. This repository contains the web application and API foundation.

## Project structure
- `frontend/` — Next.js web application
- `backend/` — Python FastAPI service
- `docs/ROADMAP.md` — development milestones and responsible-use requirements

## Current status
- Responsive landing-page foundation
- FastAPI health endpoint
- URL validation and supported-platform identification endpoint
- No social-media downloading integrations are enabled yet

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
{"url":"https://www.youtube.com/watch?v=example"}
```
This only validates and identifies the URL. It does not retrieve or download media.

## Responsible use
Fetchly is intended for public or user-authorized media and tools permitted by platform terms and applicable law. It must not bypass private-account access, login walls, DRM, paywalls, or other technical restrictions. Never submit passwords or session cookies. Users are responsible for having the necessary rights to submitted content.

## License
MIT. See [LICENSE](LICENSE).
