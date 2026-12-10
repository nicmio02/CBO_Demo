from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.responses import Response
import traceback

from backend.app.api.routes import account, admin, analysis, auth, debug, documents, health, jobs, merge, norms, organisation, projects, samples
from backend.app.core.config import get_settings
from backend.app.core.last_error import record_error
from backend.app.database import init_database
from backend.app.services.job_queue import resume_after_restart, start_stall_sweeper
from backend.app.services import ai_checks


settings = get_settings()

IS_DEVELOPMENT = settings.environment == "development"

# The interactive API docs list every endpoint and its parameters; useful while
# developing, a map for an attacker on the live site.
app = FastAPI(
    title=settings.app_name,
    docs_url="/docs" if IS_DEVELOPMENT else None,
    redoc_url="/redoc" if IS_DEVELOPMENT else None,
    openapi_url="/openapi.json" if IS_DEVELOPMENT else None,
)

# Other websites allowed to call the API from a browser. The live site serves
# the frontend and the API from one domain, so it needs none; development
# allows any (the Vite dev server runs on another port).
allowed_origins = list(settings.cors_origins) if settings.cors_origins else (["*"] if IS_DEVELOPMENT else [])


def _build_cors_headers(origin: str | None, requested_headers: str | None) -> dict[str, str]:
    normalized_origin = origin.rstrip("/") if origin else None
    normalized_allowed = [entry.rstrip("/") for entry in allowed_origins]
    is_allowed = bool(normalized_origin) and (
        "*" in normalized_allowed or normalized_origin in normalized_allowed
    )
    # An origin that is not allowed gets no CORS headers at all, so the browser
    # keeps the response from that site. (It used to be echoed back for any site.)
    if not is_allowed:
        return {}

    cors_headers = {
        "Access-Control-Allow-Origin": normalized_origin,
        "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
        "Access-Control-Allow-Headers": requested_headers or "Authorization,Content-Type,X-User-Id",
        "Access-Control-Max-Age": "86400",
        "Vary": "Origin",
    }
    cors_headers["Access-Control-Allow-Credentials"] = "true"
    cors_headers["X-CBC-CORS"] = "1"
    return cors_headers


def _error_payload(exc: Exception, error_id: str) -> dict[str, str]:
    """Outside development, keep exception text server-side and hand back an id.

    The caller gets something they can quote to support; the full type, message
    and traceback stay in the server log and in /debug/last-error.
    """
    if IS_DEVELOPMENT:
        return {
            "detail": f"{type(exc).__name__}: {exc}",
            "environment": settings.environment,
            "error_id": error_id,
        }
    return {
        "detail": (
            "Er is een onverwachte fout opgetreden. "
            f"Vermeld foutcode {error_id} bij het melden van dit probleem."
        ),
        "environment": settings.environment,
        "error_id": error_id,
    }


@app.middleware("http")
async def force_cors_headers(request: Request, call_next):
    origin = request.headers.get("origin")
    requested_headers = request.headers.get("access-control-request-headers")
    cors_headers = _build_cors_headers(origin, requested_headers)

    if request.method == "OPTIONS":
        return Response(status_code=204, headers=cors_headers)

    try:
        response = await call_next(request)
    except Exception as exc:
        print("Unhandled exception in middleware:")
        tb_text = traceback.format_exc()
        print(tb_text)
        error_id = record_error(
            error=exc,
            traceback_text=tb_text,
            path=str(request.url.path),
            method=request.method,
        )
        return JSONResponse(
            status_code=500,
            content=_error_payload(exc, error_id),
            headers=cors_headers,
        )
    for key, value in cors_headers.items():
        response.headers.setdefault(key, value)
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    cors_headers = _build_cors_headers(
        request.headers.get("origin"),
        request.headers.get("access-control-request-headers"),
    )
    print("Unhandled exception handler:")
    tb_text = traceback.format_exc()
    print(tb_text)
    error_id = record_error(
        error=exc,
        traceback_text=tb_text,
        path=str(request.url.path),
        method=request.method,
    )
    return JSONResponse(
        status_code=500,
        content=_error_payload(exc, error_id),
        headers=cors_headers,
    )


@app.on_event("startup")
def on_startup() -> None:
    try:
        init_database()
        failed, queued = resume_after_restart()
        if failed or queued:
            print(f"Processing jobs after restart: {failed} interrupted (failed), {queued} queued again.")
        start_stall_sweeper()
    except Exception as exc:
        tb_text = traceback.format_exc()
        print("Database initialization failed during startup:")
        print(tb_text)
        record_error(
            error=exc,
            traceback_text=tb_text,
            path="startup",
            method="STARTUP",
        )
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.extraction_dir.mkdir(parents=True, exist_ok=True)
    print(f"CORS origins loaded: {allowed_origins}")
    ai_checks.start_scheduler()


@app.get("/")
def root() -> dict[str, str]:
    return {"status": "ok", "app": settings.app_name}


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(account.router)
app.include_router(organisation.router)
app.include_router(admin.router)
app.include_router(debug.router)
app.include_router(documents.router)
app.include_router(jobs.router)
app.include_router(projects.router)
app.include_router(samples.router)
app.include_router(analysis.router)
app.include_router(norms.router)
app.include_router(merge.router)
