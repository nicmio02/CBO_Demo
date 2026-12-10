from __future__ import annotations

from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

# Moved to pipeline/ so the testing site applies the same page selection.
from pipeline.page_selection import (  # noqa: E402,F401
    default_selected_pages,
    extract_page_metadata,
)
