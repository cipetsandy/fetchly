from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(
    title="Fetchly API",
    description="API foundation for Fetchly's permitted media utilities.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "fetchly-api"}


@app.get("/")
async def root():
    return {
        "name": "Fetchly API",
        "message": "API is running.",
        "docs": "/docs",
    }
