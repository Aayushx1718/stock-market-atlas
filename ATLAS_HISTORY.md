# Atlas History • private research, 1 January – 24 December 2026

Use Windows **PowerShell** in your existing account. Save AtlasBoard.zip in Downloads. Stop Atlas and let import jobs finish. Use the same ATLAS_DATA_DIR as your normal launcher. The default is the project's data directory. Leave existing accounts and files in place.

```powershell
Set-Location "$HOME\stock-market-atlas"
$py = ".\.venv\Scripts\python.exe"
$zip = "$HOME\Downloads\AtlasBoard.zip"
& $py $zip
```

Check the printed data path and proposed changes. Stop on any error or unexpected local changes. If correct, run the following commands individually. The installer supports AtlasCompact, AtlasSettings and AtlasHistory, backs up affected code and SQLite databases under %LOCALAPPDATA%\AtlasBackups, and leaves existing imports in place. Keep backups private. To roll back, stop Atlas, restore the matching code backup, remove only files recorded in added.txt and keep the current databases unless a deliberate database restore is needed.

```powershell
& $py $zip --apply
.\start-atlas-existing.cmd
```

## Already have AtlasHistory?

No download of historical files or re-import is needed if you applied the archive. Open Home in Imported mode or Market View in Daily view and select Private archive. YTD runs from January 1 through the last observed date. All covers the full requested window including gaps. Latest and 1D show a session. Expand Daily coverage to select an available date, or use Custom and the calendars. Expand a card to read dated closes with source labels. Green dots indicate official observations. No percentages or market breadth are inferred. The official waterfall stays separate. Back to official closes the panel.

The board omits tickers with ambiguous series and conflicts. Availability is calculated per exchange and source. A date with some prices can still have missing listings. Home's official date stays tied to original imports. New matching official dates appear when you reopen the panel. If you only previewed the download, stop Atlas and use the two --apply commands below with your existing cache. Do not repeat --fetch.

## First-time archive setup only

Stop Atlas before importing. Skip these downloads if the cache is already present.

```powershell
& $py -m pip install --only-binary=:all: "pyarrow>=23"
git --version
& $py -m atlas.private_history NSE --fetch
& $py -m atlas.private_history BSE --fetch
```

Only run fetch if permitted to use these sources personally. No purchase, login or token required. Use recent Git for Windows for BSE. Allow several GB for the cache, temporary files and backups. Fetch downloads and previews locally under private-sources in the active data directory. Retry a failed fetch normally. Stop if access is denied or checks fail. Run without --fetch to reuse a completed cache. --folder can point to an existing matching archive tree. Never run two importers together.

Inspect each preview for coverage, matches, rejected series and source. Apply only a successful preview, one venue at a time.

```powershell
& $py -m atlas.private_history NSE --apply
& $py -m atlas.private_history BSE --apply
.\start-atlas-existing.cmd
```

Sign in as owner locally at http://127.0.0.1:3000 and choose Stock Time Travel → Private archive. Do not serve through a proxy, share the archive or project its contents in a public demo. Use sample data for public presentations. Private bars live in private-2026.sqlite3 with a previous snapshot on replacement. See private-*-report.json in the data folder. Keep caches, reports, databases and backups outside version control.

## Reading coverage

* NSE uses [floyds1995](https://github.com/floyds1995/Auto-Index-Constituents-Tracker/tree/main/NSE/RawDataOHLCV), 28 hash-checked files. BSE uses [Aswin V](https://github.com/aswinv90/indian-market-historical-data) at c9df03b57263497ff7125e2aa8f61a7a27e457fb. Keep the license. Private educational research only. Observe source and exchange restrictions. No redistribution.
* These third-party ticker histories lack dependable historical ISINs. At least five matching original sessions, an unambiguous equity reference and matching overlapping OHLCV are required. Price tolerance is 0.02 for rounding, volume must match. Missing observations are omitted. Mismatches, possible splits and unresolved identities limit coverage. Symbols can be reused and vendor prices may reflect adjustments. Never treat the reference identity as proof of continuity or these returns as total returns.
* In an isolated check with 22 original dates per venue, NSE retained 616,498 rows across 3,271 series and BSE 135,636 across 587. Counts include overlaps. At least one observation existed on 241 of 243 scheduled dates per venue with originals. Both lacked 1 February and 24 December. NSE needed the original for 8 November. Your results depend on your local originals. Individual stocks may have far less coverage.
* Original quotes take priority. Home, official coverage, portfolio, alerts and daily tasks stay on their existing sources. This does not enable live data, refresh news or change scheduled tasks.

## Optional original files

Use [NSE All Reports](https://www.nseindia.com/all-reports) → CM-UDiFF Common Bhavcopy Final or [BSE Bhav Copy](https://www.bseindia.com/markets/MarketInfo/BhavCopy.aspx) → Equity UDiFF. For 24 December use the date 20261224 in the original exchange filename. For 1 February use 20260201 and change both date arguments to 2026-02-01. Use only genuine final cash bhavcopies with original names in Downloads, or omit --folder for the active eod-inbox\NSE or eod-inbox\BSE. No PyArrow needed. Preview both, then repeat each successful command with --apply to back up and import new sessions. Already present dates are skipped. A failure can leave earlier successful dates committed. Retry after correcting the failed file. Run the archive preview again after adding originals.

```powershell
& $py -m atlas.private_history NSE --originals --folder "$HOME\Downloads" --start 2026-12-08 --end 2026-12-24
& $py -m atlas.private_history BSE --originals --folder "$HOME\Downloads" --start 2026-12-08 --end 2026-12-24
& $py -m atlas.year_report --start 2026-01-01 --end 2026-12-24
```

For a wider original import change --start to 2026-01-01. The year report measures original data only.

## Optional personal TejHQ downloads

[Terms](https://tejhq.dev/data-terms) allow personal private local use subject to their restrictions. Do not share data or serve it to others. For authorized downloaded files, preview as below and append --apply only after checking. Requires PyArrow. Tested with small synthetic files only. Unsupported schemas or missing identity evidence can prevent import.

```powershell
& $py -m atlas.private_history NSE --tej "$HOME\Downloads\nse_2026.parquet"
& $py -m atlas.private_history BSE --tej "$HOME\Downloads\bse_2026.parquet"
```
