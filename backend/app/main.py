from fastapi import APIRouter, FastAPI, Response
from fastapi.responses import JSONResponse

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

app = FastAPI(title="Binder Machine API")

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
