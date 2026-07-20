from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse

from app.db import check_db_connection
from app.redis_client import check_redis_connection
from app.routers import auth, users

app = FastAPI(title="Binder Machine API")
app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(users.router, prefix="/users", tags=["users"])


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
