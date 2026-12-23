"""Run the shared GDELT refresh from Windows Task Scheduler."""
import sys
from datetime import datetime

from atlas.auto_eod import root
from atlas.market_calendar import IST
from atlas.notifications import refresh_gdelt


def main():
    database = root().resolve() / "real.sqlite3"
    print(f"{datetime.now(IST).isoformat()} · Daily News check · SQLite {database}", flush=True)
    if not database.is_file():
        sys.exit("Existing Imported database missing. Set ATLAS_DATA_DIR to the app’s data directory.")
    result = refresh_gdelt()
    print(f"{datetime.now(IST).isoformat()} · {result}")


if __name__ == "__main__":
    main()
