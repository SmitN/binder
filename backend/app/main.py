from collections.abc import Awaitable, Callable

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import check_db_connection
from app.redis_client import check_redis_connection
from app.routers import (
    auth,
    clients,
    documents,
    engagements,
    expected_documents,
    exports,
    fields,
    flags,
    pages,
    uploads,
    users,
)

_dev = get_settings().is_development
# The schema maps every route and payload: only serve it in development.
app = FastAPI(
    title="Binder Machine API",
    docs_url="/docs" if _dev else None,
    redoc_url="/redoc" if _dev else None,
    openapi_url="/openapi.json" if _dev else None,
)


@app.exception_handler(RequestValidationError)
async def validation_error_without_input(request: Request, exc: RequestValidationError) -> Response:
    """FastAPI's default 422 echoes each rejected value back ("input"), which for
    auth payloads is a password and elsewhere may be PII. Keep where/what, drop the
    value (security review L5)."""
    errors = [
        {key: err[key] for key in ("type", "loc", "msg") if key in err} for err in exc.errors()
    ]
    return JSONResponse({"detail": jsonable_encoder(errors)}, status_code=422)


@app.middleware("http")
async def reject_nul_in_json(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Postgres text columns can't hold NUL, so a JSON body carrying "\u0000" would
    only surface as a 500 from the DB driver. Reject it up front as a 422."""
    if request.headers.get("content-type", "").startswith("application/json"):
        body = await request.body()
        if b"\\u0000" in body or b"\x00" in body:
            return JSONResponse({"detail": "text may not contain NUL characters"}, 422)
    return await call_next(request)


# Every application route lives under /api. The Next.js frontend proxies /api/* to
# this service, so the browser sees one origin: no CORS, and the path-scoped
# refresh cookie (/api/auth/refresh) is sent by the browser as-is.
api = APIRouter(prefix="/api")
api.include_router(auth.router, prefix="/auth", tags=["auth"])
api.include_router(users.router, prefix="/users", tags=["users"])
# These routers declare their full paths themselves (e.g. /clients/{id}/engagements),
# so they're mounted without an extra prefix.
for module in (
    clients,
    engagements,
    uploads,
    pages,
    documents,
    fields,
    flags,
    expected_documents,
    exports,
):
    api.include_router(module.router)
app.include_router(api)


@app.get("/healthz")
async def healthz() -> Response:
    db_ok = await check_db_connection()
    redis_ok = await check_redis_connection()
    body = {
        "status": "ok" if db_ok and redis_ok else "error",
        "db": "ok" if db_ok else "unreachable",
        "redis": "ok" if redis_ok else "unreachable",
    }
    return JSONResponse(content=body, status_code=200 if db_ok and redis_ok else 503)
