from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Optional
import uuid


@dataclass
class LastError:
    error_type: str
    message: str
    traceback: str
    path: str
    method: str
    timestamp: str
    error_id: str = ""


_LAST_ERROR: Optional[LastError] = None


def record_error(
    *, error: Exception, traceback_text: str, path: str, method: str, error_id: str = ""
) -> str:
    """Store the error server-side and return the id shown to the caller."""
    global _LAST_ERROR
    error_id = error_id or uuid.uuid4().hex[:12]
    _LAST_ERROR = LastError(
        error_type=type(error).__name__,
        message=str(error),
        traceback=traceback_text,
        path=path,
        method=method,
        timestamp=datetime.now(timezone.utc).isoformat(),
        error_id=error_id,
    )
    return error_id


def get_last_error() -> Optional[dict]:
    if _LAST_ERROR is None:
        return None
    return asdict(_LAST_ERROR)


def clear_last_error() -> None:
    global _LAST_ERROR
    _LAST_ERROR = None
