from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
import traceback

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from backend.app.core.config import Settings, get_settings
from backend.app.database import _connect
from backend.app.services.ai_checks import last_health
from backend.app.services.files import MIN_FREE_DISK_BYTES
from pipeline.cbc_rules import run_cbc
from pipeline.orchestration import build_cbc_input


router = APIRouter(tags=["health"])

CHECK_TIMEOUT_SECONDS = 5
# The full check is public, so a recent result is reused instead of hitting
# the database on every request.
FULL_CHECK_CACHE_SECONDS = 30

_full_check_lock = threading.Lock()
_full_check_cache: tuple[float, dict] | None = None


# HEAD too: uptime monitors (UptimeRobot) check with HEAD by default.
@router.api_route("/health", methods=["GET", "HEAD"])
def health_check() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
        # The commit the image was built from (deploy.sh compares it).
        "version": os.environ.get("GIT_SHA", "unknown"),
        # Never makes a Gemini call; shows the last admin health check, if any.
        "ai": {
            "enabled": settings.ai_checks_enabled,
            "key_present": bool(settings.gemini_key),
            "reachable": (last_health() or {}).get("reachable"),
        },
    }


def _check_database(settings: Settings) -> str:
    conn = _connect(settings, connect_timeout=CHECK_TIMEOUT_SECONDS)
    try:
        conn.execute("SELECT 1 FROM documents LIMIT 1").fetchall()
    finally:
        conn.close()
    return "ok"


def _check_rules(settings: Settings) -> str:
    # Scores an empty sample against the CBC rules database: proves the file is
    # there and the classification engine runs, without touching user data.
    results, *_ = run_cbc(build_cbc_input({}, "healthcheck"), str(settings.cbc_rules_db_path))
    if not results:
        raise ValueError("CBC rules database has no targets.")
    return "ok"


def _check_storage(settings: Settings) -> str:
    with tempfile.NamedTemporaryFile(dir=settings.upload_dir):
        pass
    free = shutil.disk_usage(settings.upload_dir).free
    if free < MIN_FREE_DISK_BYTES:
        raise OSError(f"Only {free // 1024**2} MB free in {settings.upload_dir}.")
    return "ok"


def _run_full_check() -> dict:
    settings = get_settings()
    checks = {
        "database": _check_database,
        "rules": _check_rules,
        "storage": _check_storage,
    }
    results = {}
    for name, check in checks.items():
        try:
            results[name] = check(settings)
        except Exception:
            # A failing check is the result being reported, not an error to
            # hide: the details go to the log only, as this endpoint is public.
            print(f"Health check '{name}' failed:")
            print(traceback.format_exc())
            results[name] = "fail"
    return {
        "status": "fail" if "fail" in results.values() else "ok",
        "version": os.environ.get("GIT_SHA", "unknown"),
        "checks": results,
    }


# Unlike /health, this answers 503 when the database, the rules database or
# the upload disk is broken, so an uptime monitor pointed here sees "down".
# Ported from the live code (company/main c01b311); its Supabase Auth check is
# left out because this code no longer uses Supabase logins.
@router.api_route("/health/full", methods=["GET", "HEAD"])
def full_health_check() -> JSONResponse:
    global _full_check_cache
    with _full_check_lock:
        if _full_check_cache and time.monotonic() - _full_check_cache[0] < FULL_CHECK_CACHE_SECONDS:
            body = _full_check_cache[1]
        else:
            body = _run_full_check()
            _full_check_cache = (time.monotonic(), body)
    return JSONResponse(body, status_code=503 if body["status"] == "fail" else 200)
