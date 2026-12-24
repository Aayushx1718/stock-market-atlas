"""Configure only explicitly selected sources, without replacing existing settings."""
import argparse
from datetime import date, datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy.orm import Session

from atlas.auto_eod import IST, VENUES, root, engine, master_snapshot
from atlas.importer import import_file
from atlas.prepare import prepare_master

TEMPLATES = {
    "NSE": "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{yyyymmdd}_F_0000.csv.zip",
    "BSE": "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{yyyymmdd}_F_0000.CSV",
}


def bootstrap(folder, downloaded):
    if date.fromisoformat(downloaded) > datetime.now(IST).date():
        raise ValueError("The download date cannot be in the future.")
    with Session(engine("real")) as session:
        if master_snapshot(session, "NSE"):
            raise ValueError("Existing NSE master preserved. Use an effective-dated snapshot for changes.")
    parts = []
    with TemporaryDirectory() as tmp:
        for filename, segment, company, isin in [
            ("EQUITY_L.csv", "Mainboard", "NAME OF COMPANY", " ISIN NUMBER"),
            ("SME_EQUITY_L.csv", "SME", "NAME_OF_COMPANY", "ISIN_NUMBER"),
        ]:
            mapping = Path(tmp) / (filename + ".json")
            mapping.write_text(json.dumps(dict(segment=segment, columns=dict(
                key="SYMBOL", symbol="SYMBOL", company=company, isin=isin))), encoding="utf-8")
            parts.append((folder / filename, mapping))
        prepared = Path(tmp) / "nse-master.csv"
        prepared.write_bytes(prepare_master(parts, official_exchange="NSE").encode("utf-8"))
        return import_file(prepared, exchange="NSE", kind="master", day=None, downloaded_on=downloaded,
                           download_time_zone="IST", official_files=[p.name for p, _ in parts])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inbox", nargs="+", choices=VENUES, default=[])
    parser.add_argument("--authorized-https", nargs="+", choices=VENUES, default=[])
    parser.add_argument("--reviewed-inbox", action="store_true")
    parser.add_argument("--nse-originals", type=Path)
    parser.add_argument("--downloaded-on")
    args = parser.parse_args()
    if not (root() / "real.sqlite3").is_file():
        parser.error("Start Atlas once and check ATLAS_DATA_DIR before configuring.")
    if args.nse_originals:
        if not args.downloaded_on or args.inbox or args.authorized_https:
            parser.error("Supply --downloaded-on YYYY-MM-DD and run source setup separately.")
        print(bootstrap(args.nse_originals, args.downloaded_on))
        return
    if not (args.inbox or args.authorized_https) or set(args.inbox) & set(args.authorized_https):
        parser.error("Choose one mode per selected exchange.")
    config = {}
    for exchange in args.inbox + args.authorized_https:
        item = dict(authorized=True, master_inbox=True, start_from=datetime.now(IST).date().isoformat())
        if exchange in args.inbox:
            item["inbox"] = True
        else:
            item["url_template"] = TEMPLATES[exchange]
        if args.reviewed_inbox:
            item["reviewed_inbox"] = True
        config[exchange] = item
    target = root() / "auto-eod.json"
    if target.exists():
        parser.error("Existing auto-eod.json preserved. Review it manually before changing sources.")
    if args.reviewed_inbox:
        (root() / "eod-inbox" / "reviewed").mkdir(parents=True, exist_ok=True)
    for exchange in config:
        (root() / "eod-inbox" / exchange).mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as output:
        json.dump(config, output, indent=2)
    print("Created", target.resolve())


if __name__ == "__main__":
    main()
