from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / "backend" / ".env")

# Without CBC_ADMIN_USER_IDS, only the development-only "localadmin" is an admin
# by configuration; everyone else is admin by their app_users row.
DEFAULT_ADMIN_USER_IDS = ("localadmin",)


@dataclass(frozen=True)
class Settings:
    app_name: str
    environment: str
    database_url: str
    upload_dir: Path
    extraction_dir: Path
    cbc_rules_db_path: Path
    gemini_key: str
    cors_origins: tuple[str, ...]
    debug_token: str
    local_jwt_secret: str
    allow_local_auth: bool
    admin_user_ids: tuple[str, ...]
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    mail_from: str
    public_url: str
    daily_process_quota: int
    storage_quota_bytes: int
    processing_workers: int
    # AI checks (services/ai_checks.py): Gemini advises the admin and never
    # changes a value.
    ai_checks_enabled: bool = True
    ai_daily_call_budget: int = 40
    ai_spotcheck_docs: int = 3
    ai_spotcheck_hour: int = 6
    ai_min_params_per_sample: int = 5
    ai_report_emails: tuple[str, ...] = ()


def _split_origins(raw_value: str) -> tuple[str, ...]:
    # Only what CBC_CORS_ORIGINS lists; with none, backend/app/main.py allows any
    # site in development and none in production.
    origins: list[str] = []
    for origin in (item.strip() for item in raw_value.split(",")):
        if origin and origin not in origins:
            origins.append(origin)
    return tuple(origins)


def _split_csv(raw_value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in raw_value.split(",") if item.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    upload_dir = Path(os.environ.get("CBC_UPLOAD_DIR", PROJECT_ROOT / "uploads"))
    extraction_dir = Path(os.environ.get("CBC_EXTRACTION_DIR", PROJECT_ROOT / "extractions"))
    database_url = os.environ.get("CBC_DATABASE_URL") or os.environ.get("SUPABASE_DB_URL", "")

    if not database_url:
        raise RuntimeError(
            "Missing Supabase connection string. Set CBC_DATABASE_URL or SUPABASE_DB_URL."
        )

    # Older deployments kept the login secret in SUPABASE_JWT_SECRET; it is still
    # read as a fallback so their sessions survive. Supabase login itself is gone.
    legacy_jwt_secret = os.environ.get("SUPABASE_JWT_SECRET", "")

    # Defaults to "production" so an environment that forgets to set CBC_ENV fails
    # closed: no header-based auth bypass, no tracebacks in API responses.
    environment = os.environ.get("CBC_ENV", "production").strip().lower()

    # CBC_ALLOW_LOCAL_AUTH turns every unauthenticated request into "localadmin".
    # It is a local development convenience and is refused outside development,
    # however the environment variable is set.
    local_auth_requested = os.environ.get("CBC_ALLOW_LOCAL_AUTH", "").lower() in {"1", "true", "yes"}
    allow_local_auth = local_auth_requested and environment == "development"
    if local_auth_requested and not allow_local_auth:
        print(
            f"CBC_ALLOW_LOCAL_AUTH is set but ignored: CBC_ENV is '{environment}', "
            "not 'development'. All requests require a valid token."
        )

    return Settings(
        app_name=os.environ.get("CBC_APP_NAME", "CBC Bagger Classification API"),
        environment=environment,
        database_url=database_url,
        upload_dir=upload_dir,
        extraction_dir=extraction_dir,
        cbc_rules_db_path=Path(
            os.environ.get("CBC_RULES_DB_PATH", PROJECT_ROOT / "data" / "CBO_rules.db")
        ),
        gemini_key=os.environ.get("GEMINI_KEY") or os.environ.get("GEMINI_API_KEY", ""),
        cors_origins=_split_origins(os.environ.get("CBC_CORS_ORIGINS", "")),
        debug_token=os.environ.get("CBC_DEBUG_TOKEN", ""),
        local_jwt_secret=os.environ.get("CBC_LOCAL_JWT_SECRET")
        or legacy_jwt_secret
        or ("local-development-secret" if allow_local_auth else ""),
        allow_local_auth=allow_local_auth,
        admin_user_ids=_split_csv(os.environ.get("CBC_ADMIN_USER_IDS", ""))
        or DEFAULT_ADMIN_USER_IDS,
        # Outgoing mail (verification and password reset links) goes through any
        # SMTP relay, in production Resend: smtp.resend.com:587 with STARTTLS. Unset,
        # development prints each message to the log and production sends nothing.
        smtp_host=os.environ.get("CBC_SMTP_HOST", "").strip(),
        smtp_port=int(os.environ.get("CBC_SMTP_PORT", "587") or 587),
        smtp_user=os.environ.get("CBC_SMTP_USER", "").strip(),
        smtp_password=os.environ.get("CBC_SMTP_PASSWORD", ""),
        mail_from=os.environ.get("CBC_MAIL_FROM", "").strip(),
        # Base of the links in those emails, e.g. https://demo.example.com
        public_url=os.environ.get("CBC_PUBLIC_URL", "http://localhost:5173").strip().rstrip("/"),
        # /process calls per account per 24 hours. 0 turns it off.
        daily_process_quota=int(os.environ.get("CBC_DAILY_PROCESS_QUOTA", "200") or 0),
        # Upload storage per account, in MB; admins are exempt and 0 turns it off.
        # 2048 is about 11 times the largest real client's reports so far (176 MB).
        storage_quota_bytes=int(os.environ.get("CBC_STORAGE_QUOTA_MB", "2048") or 0) * 1024 * 1024,
        # Documents processed at the same time (services/job_queue.py); the
        # rest wait their turn. Parsing a large PDF takes a lot of memory.
        processing_workers=max(1, int(os.environ.get("CBC_PROCESSING_WORKERS", "2") or 2)),
        ai_checks_enabled=os.environ.get("CBC_AI_CHECKS", "1").lower() not in {"0", "false", "no"},
        # Gemini calls per rolling 24 hours, to stay inside the free tier.
        ai_daily_call_budget=int(os.environ.get("CBC_AI_DAILY_CALL_BUDGET", "40") or 0),
        ai_spotcheck_docs=int(os.environ.get("CBC_AI_SPOTCHECK_DOCS", "3") or 0),
        # Hour of the day (Europe/Amsterdam) the daily spot check runs.
        ai_spotcheck_hour=int(os.environ.get("CBC_AI_SPOTCHECK_HOUR", "6") or 6) % 24,
        ai_min_params_per_sample=int(os.environ.get("CBC_AI_MIN_PARAMS_PER_SAMPLE", "5") or 5),
        # Unset: the admin ids that are email addresses.
        ai_report_emails=_split_csv(os.environ.get("CBC_AI_REPORT_EMAILS", "")),
    )
