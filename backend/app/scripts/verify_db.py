from dotenv import load_dotenv

from backend.app.core.config import get_settings
from backend.app.database import get_conn


def main() -> None:
    load_dotenv("backend/.env")
    settings = get_settings()
    with get_conn(settings) as conn:
        row = conn.execute("select now() as now").fetchone()
    print(f"Connected to Supabase. Server time: {row['now']}")


if __name__ == "__main__":
    main()
