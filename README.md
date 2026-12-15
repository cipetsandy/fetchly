# Fetchly

**All Your Media. One Place.**

Fetchly is an open-source media utility platform. This repository contains the initial web application and API foundation.

## Structure
- `frontend/` — Next.js web app
- `backend/` — Python FastAPI service

## Development status
Initial scaffold only. No platform downloader integrations are implemented yet.

## Responsible use
Fetchly is intended for public or user-authorized media where processing or downloading is permitted by platform terms and applicable law. It must not bypass private-account access, login walls, DRM, paywalls, or other technical restrictions. Users are responsible for having the necessary rights to submitted content.

## Run locally
Frontend: `cd frontend`, `npm install`, `npm run dev` (http://localhost:3000).
Backend: `cd backend`, create and activate a Python virtual environment, `pip install -r requirements.txt`, then `uvicorn app.main:app --reload` (http://localhost:8000).

API docs: http://localhost:8000/docs

## License
MIT. See `LICENSE`.