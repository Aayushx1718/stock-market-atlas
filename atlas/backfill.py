"""Import local official cash-market UDiFF files for a rolling month."""
import argparse
import csv
import os
import re
from datetime import date
from pathlib import Path
from zipfile import BadZipFile

from atlas.importer import import_file
from atlas.market_calendar import month_before, read_calendar, schedule_days, scheduled_session

FILE = re.compile(r"BhavCopy_(NSE|BSE)_CM_0_0_0_(\d{8})_F_0000\.csv(?:\.zip)?$")


def daily_mapping(exchange, day):
    require = {"Src": [exchange], "Sgmt": ["CM"], "FinInstrmTp": ["STK"], "BizDt": [day]}
    if exchange == "NSE":
        require["SctySrs"] = ["EQ", "BE", "BZ", "SM", "ST", "SZ"]
    return {"columns": {"key": "TckrSymb" if exchange == "NSE" else "FinInstrmId", "date": "TradDt",
                        "open": "OpnPric", "high": "HghPric", "low": "LwPric", "close": "ClsPric",
                        "volume": "TtlTradgVol"}, "require": require}


def backfill(exchange, through, folder):
    start = month_before(through)
    inputs = {}
    for path in sorted(folder.glob("BhavCopy_*")):
        match = FILE.fullmatch(path.name)
        if not match or match[1] != exchange:
            continue
        day = date.fromisoformat(match[2])
        if start <= day <= through:
            if day in inputs:
                raise ValueError(f"Supply one official file for {exchange} {day}")
            inputs[day] = path
    for day, path in sorted(inputs.items()):
        stamp = day.isoformat()
        summary = import_file(path, exchange=exchange, kind="daily", day=stamp, config=daily_mapping(exchange, stamp))
        print(f"{exchange} {stamp}: {summary}")
    calendars = {year: read_calendar(exchange, year) for year in {start.year, through.year}}
    missing = [day.isoformat() for day in schedule_days(start, through)
               if day not in inputs and scheduled_session(day, calendars[day.year])]
    print(f"Missing files for scheduled {exchange} sessions: {', '.join(missing) or 'none in the known schedule'}")
    if any(calendar is None for calendar in calendars.values()):
        print("Calendar coverage is incomplete. Other missing sessions could not be determined.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exchange", choices=("NSE", "BSE"))
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    folder = Path(os.environ.get("ATLAS_DATA_DIR", "data")) / "raw" / args.exchange.lower()
    try:
        backfill(args.exchange, args.through, folder)
    except (OSError, ValueError, csv.Error, BadZipFile) as error:
        parser.exit(1, f"Backfill stopped: {error}\n")


if __name__ == "__main__":
    main()
