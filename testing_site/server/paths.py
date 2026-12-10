"""Locations and environment for the testing site.

Settings come from the same variables the backend reads (GEMINI_KEY,
CBC_MATCH_MIN_CONFIDENCE, CBC_RULES_DB_PATH), loaded from backend/.env, then
testing_site/.env, then the process environment. The backend's config module
is not imported: it requires a database URL.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

SITE_ROOT = PROJECT_ROOT / "testing_site"
DATA_DIR = SITE_ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
SESSION_DIR = DATA_DIR / "sessions"
GROUND_TRUTH_DIR = SITE_ROOT / "ground_truth"

for env_file in (PROJECT_ROOT / "backend" / ".env", SITE_ROOT / ".env"):
    if env_file.exists():
        load_dotenv(env_file, override=False)

for directory in (UPLOAD_DIR, SESSION_DIR, GROUND_TRUTH_DIR):
    directory.mkdir(parents=True, exist_ok=True)


def gemini_key() -> str | None:
    return os.environ.get("GEMINI_KEY") or os.environ.get("GEMINI_API_KEY") or None


def rules_db_path() -> Path:
    configured = os.environ.get("CBC_RULES_DB_PATH")
    path = Path(configured) if configured else PROJECT_ROOT / "data" / "CBO_rules.db"
    return path if path.is_absolute() else PROJECT_ROOT / path


def code_version() -> dict:
    """The commit the pipeline code came from, and whether it was edited since."""
    def git(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=10,
            ).stdout.rstrip()
        except Exception:
            return ""

    changed = git("status", "--porcelain", "--", "pipeline", "backend", "data/CBO_rules.db", "data/rules")
    return {
        "commit": git("rev-parse", "--short", "HEAD") or None,
        "branch": git("rev-parse", "--abbrev-ref", "HEAD") or None,
        "uncommitted_changes": [line[3:] for line in changed.splitlines() if line.strip()],
    }
