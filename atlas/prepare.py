"""Inspect raw CSV headers and assemble verified master extracts."""
import argparse
import csv
import io
import json
from pathlib import Path

from atlas.importer import csv_file, mapping_for, validate_value_rules


def reader_for(path):
    name, payload = csv_file(path, path.read_bytes())
    reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    return name, next(reader, []), reader


def prepare_master(parts, *, official_exchange=None):
    nse_parts = {
        "EQUITY_L.csv": ("Mainboard", " SERIES", ["EQ", "BE", "BZ"]),
        "SME_EQUITY_L.csv": ("SME", "SERIES", ["SM", "ST", "SZ"]),
    }
    if official_exchange == "NSE" and sorted(path.name for path, _ in parts) != sorted(nse_parts):
        raise ValueError("NSE full coverage requires EQUITY_L.csv and SME_EQUITY_L.csv")
    fields = ["key", "symbol", "company", "isin", "segment"]
    prepared = io.StringIO(newline="")
    writer = csv.writer(prepared)
    writer.writerow(fields)
    for path, mapping in parts:
        config = json.loads(mapping.read_text(encoding="utf-8-sig"))
        included = config.pop("include", {})
        required_values = config.pop("require", {})
        if official_exchange == "BSE" and not (included or required_values):
            raise ValueError("BSE official parts require explicit equity eligibility rules")
        fixed_segment = config.pop("segment", None)
        if official_exchange == "NSE":
            official_segment, header, series = nse_parts[path.name]
            if fixed_segment != official_segment or included:
                raise ValueError(f"{path.name}: keep all rows in the official {official_segment} segment")
            required_values[header] = series
        if fixed_segment is not None:
            if fixed_segment not in ("Mainboard", "SME") or "segment" in config.get("columns", {}) or "segments" in config:
                raise ValueError("A fixed segment requires Mainboard or SME and no segment column or mappings")
            config["columns"]["segment"] = "__fixed_segment__"
        columns, segments = mapping_for("master", config)
        name, headers, rows = reader_for(path)
        required = {header for field, header in columns.items() if field != "segment" or fixed_segment is None}
        if not required.issubset(headers) or len(headers) != len(set(headers)):
            raise ValueError(f"{name}: expected distinct headers including {', '.join(sorted(required))}")
        inclusions = validate_value_rules(included, headers)
        checks = validate_value_rules(required_values, headers)
        positions = {field: headers.index(header) for field, header in columns.items() if header in required}
        for cells in rows:
            if not cells or not any(cell.strip() for cell in cells):
                continue
            if len(cells) != len(headers):
                raise ValueError(f"{name}, line {rows.line_num}: wrong column count")
            if any(cells[index].strip() not in allowed for index, allowed in checks.items()):
                raise ValueError(f"{name}, line {rows.line_num}: unexpected source value")
            if any(cells[index].strip() not in allowed for index, allowed in inclusions.items()):
                continue
            row = {field: cells[index].strip() for field, index in positions.items()}
            segment = fixed_segment or row["segment"]
            row["segment"] = segments.get(segment, segment if not segments else "")
            if row["segment"] not in ("Mainboard", "SME"):
                raise ValueError(f"{name}, line {rows.line_num}: unmapped equity segment")
            writer.writerow([row[field] for field in fields])
    return prepared.getvalue()


def assemble(parts, output):
    prepared = prepare_master(parts)
    with output.open("x", encoding="utf-8", newline="") as file:
        file.write(prepared)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    headers = commands.add_parser("headers")
    headers.add_argument("files", type=Path, nargs="+")
    master = commands.add_parser("master")
    master.add_argument("output", type=Path)
    master.add_argument("--part", action="append", nargs=2, type=Path, required=True,
                        metavar=("RAW_FILE", "MAPPING_JSON"))
    args = parser.parse_args()
    try:
        if args.command == "headers":
            for path in args.files:
                name, names, _ = reader_for(path)
                print(json.dumps({"source": name, "headers": names}, ensure_ascii=False))
        else:
            assemble(args.part, args.output)
    except (ValueError, OSError, KeyError, csv.Error) as error:
        parser.exit(1, f"Preparation failed: {error}\n")


if __name__ == "__main__":
    main()
