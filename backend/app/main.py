"""FastAPI application entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException, RequestValidationError
from fastapi.responses import JSONResponse

from app.api.routes.auth import router as auth_router
from app.api.routes.llm import router as llm_router
from app.api.routes.run_events import router as run_events_router
from app.api.routes.runs import router as runs_router
from app.api.routes.threads import router as threads_router
from app.core.config import get_settings
from app.db.session import initialize, pool
from app.services.stream_tasks import StreamTasks

settings = get_settings()


@asynccontextmanager
async def lifespan(application: FastAPI):
    initialize()
    application.state.stream_tasks = StreamTasks()
    try:
        yield
    finally:
        await application.state.stream_tasks.shutdown()
        pool.close()


app = FastAPI(
    title="Workspace authentication API",
    docs_url="/api/docs" if settings.environment == "development" else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if settings.environment == "development" else None,
    lifespan=lifespan,
)
app.include_router(auth_router)
app.include_router(llm_router)
app.include_router(threads_router)
app.include_router(runs_router)
app.include_router(run_events_router)


@app.middleware("http")
async def protect_requests(request: Request, call_next):
    protected = request.url.path.startswith(("/api/auth", "/api/llm", "/api/chat"))
    if protected and request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("origin") != settings.public_origin:
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "invalid_origin", "message": "Request origin is not allowed."}},
            )
    response = await call_next(request)
    if protected:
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
