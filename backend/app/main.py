"""FastAPI application entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException, RequestValidationError
from fastapi.responses import JSONResponse

from app.api.routes.auth import router
from app.core.config import get_settings
from app.db.session import initialize, pool

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize()
    try:
        yield
    finally:
        pool.close()


app = FastAPI(
    title="Workspace authentication API",
    docs_url="/api/docs" if settings.environment == "development" else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if settings.environment == "development" else None,
    lifespan=lifespan,
)
app.include_router(router)


@app.middleware("http")
async def protect_requests(request: Request, call_next):
    if request.url.path.startswith("/api/auth") and request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("origin") != settings.public_origin:
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "invalid_origin", "message": "Request origin is not allowed."}},
            )
    response = await call_next(request)
    if request.url.path.startswith("/api/auth"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": "request_error", "message": str(exc.detail)}},
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, __: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "invalid_input", "message": "Check the submitted information."}},
    )


@app.get("/api/health")
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}
