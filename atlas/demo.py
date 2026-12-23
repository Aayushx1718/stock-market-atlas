import csv
import tempfile
from collections import defaultdict
from pathlib import Path

from atlas.importer import import_file


def seed():
    root = Path(__file__).resolve().parents[1] / "fixtures" / "demo"
    history = defaultdict(list)
    with (root / "history.csv").open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        for row in reader:
            history[(row.pop("exchange"), row["date"])].append(row)
    first_date = min(day for _, day in history)
    with tempfile.TemporaryDirectory() as temp:
        for exchange in ("NSE", "BSE"):
            master = root / f"{exchange.lower()}-master.csv"
            # Keep the original demo master import idempotent for earlier environments.
            import_file(master, exchange=exchange, kind="master", day="2026-12-03", dataset="demo")
            import_file(master, exchange=exchange, kind="master", day=first_date, dataset="demo")
            for (venue, day), rows in history.items():
                if venue != exchange:
                    continue
                daily = Path(temp) / f"demo-{venue.lower()}-{day}.csv"
                with daily.open("w", newline="", encoding="utf-8") as stream:
                    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
                import_file(daily, exchange=venue, kind="daily", day=day, dataset="demo")
            report = import_file(root / f"{exchange.lower()}-daily.csv", exchange=exchange,
                                 kind="daily", day="2026-12-03", dataset="demo")
            print(exchange, "daily", report)


if __name__ == "__main__":
    seed()
