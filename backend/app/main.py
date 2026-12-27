import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routes import router as api_router
from app.instagram_media_routes import router as instagram_media_router

app = FastAPI(
    title="Fetchly API",
    description="API foundation for Fetchly's permitted media utilities.",
    version="0.2.0",
)

origins = os.getenv("FRONTEND_ORIGINS", "http://localhost:3000")
allowed_origins = [origin.strip() for origin in origins.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

app.include_router(api_router, prefix="/api/v1")
app.include_router(instagram_media_router, prefix="/api/v1")


@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "service": "fetchly-api"}


@app.get("/", tags=["system"])
async def root():
    return {
        "name": "Fetchly API",
        "message": "API is running.",
        "docs": "/docs",
    }
