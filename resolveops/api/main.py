"""ResolveOps API (FastAPI): health, ADO service-hook receiver, and the application API (Phase 5).

    .venv/bin/uvicorn resolveops.api.main:app --port 8000
    Interactive docs (Swagger): http://localhost:8000/docs
"""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from resolveops.api.hooks import router as hooks_router
from resolveops.api.routes import router as app_router
from resolveops.config import get_settings
from resolveops.db import apply_schema, close_pools, get_pool
from resolveops.errors import ErrorCode, ResolveOpsError
from resolveops.observability.logging import get_logger, log_event
from resolveops.observability.tracing import setup_from_settings

log = get_logger(__name__)

# Typed application errors -> HTTP status (like an ASP.NET exception filter producing ProblemDetails)
STATUS = {ErrorCode.UNAUTHORIZED: 401, ErrorCode.FORBIDDEN: 403, ErrorCode.NOT_FOUND: 404, ErrorCode.CONFLICT: 409,
          ErrorCode.INVALID_REQUEST: 422, ErrorCode.APPROVAL_REQUIRED: 403, ErrorCode.UPSTREAM_RATE_LIMIT: 503,
          ErrorCode.UPSTREAM_UNAVAILABLE: 503, ErrorCode.NOT_CONFIGURED: 503, ErrorCode.TOKEN_BUDGET_EXCEEDED: 422,
          ErrorCode.STEP_BUDGET_EXCEEDED: 422, ErrorCode.MALFORMED_MODEL_OUTPUT: 502}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    setup_from_settings()
    apply_schema()
    from resolveops.api.security import seed_demo_users
    seeded = seed_demo_users(get_pool())
    log_event(log, "api_started", demo_users=seeded)
    yield
    close_pools()


app = FastAPI(title="ResolveOps API", version="0.5.0", lifespan=lifespan)
app.include_router(hooks_router)
app.include_router(app_router)


@app.exception_handler(ResolveOpsError)
async def resolveops_error(request: Request, exc: ResolveOpsError) -> JSONResponse:
    request_id = uuid.uuid4().hex[:12]
    log_event(log, "request_failed", path=request.url.path, code=exc.code.value, request_id=request_id)
    return JSONResponse(status_code=STATUS.get(exc.code, 500), content={"detail": exc.to_dict(request_id)})


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "config": get_settings().safe_summary()}
