"""ResolveOps API (FastAPI). Phase 1a: health + ADO service-hook receiver. Phase 5 adds auth, RBAC, agents.

    .venv/bin/uvicorn resolveops.api.main:app --port 8000
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from resolveops.api.hooks import router as hooks_router
from resolveops.config import get_settings
from resolveops.db import apply_schema, close_pools
from resolveops.observability.tracing import setup_from_settings


@asynccontextmanager
async def lifespan(_app: FastAPI):
    setup_from_settings()
    apply_schema()
    yield
    close_pools()


app = FastAPI(title="ResolveOps API", version="0.1.0", lifespan=lifespan)
app.include_router(hooks_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "config": get_settings().safe_summary()}
