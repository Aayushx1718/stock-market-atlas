# Atlas Unified • private research, 1 January – 24 December 2026

Use Windows **PowerShell** in your existing account. Save AtlasUnified.zip in Downloads. Stop Atlas and let import jobs finish. Use the same ATLAS_DATA_DIR as your normal launcher. The default is the project's data directory. Leave existing accounts and files in place.

```powershell
Set-Location "$HOME\stock-market-atlas"
$py = ".\.venv\Scripts\python.exe"
$zip = "$HOME\Downloads\AtlasUnified.zip"
& $py $zip
```

Check the printed data path and proposed changes. Stop on any error or unexpected local changes. If correct, run the following commands individually. The installer supports AtlasCompact, AtlasSettings, AtlasHistory and both AtlasBoard releases, backs up affected code and SQLite databases under %LOCALAPPDATA%\AtlasBackups, and leaves existing imports in place. Keep backups private. To roll back, stop Atlas, restore the matching code backup, remove only files recorded in added.txt and keep the current databases unless a deliberate database restore is needed.

```powershell
& $py $zip --apply
```

## Existing AtlasHistory or AtlasBoard installation

The local owner now sees screened research in the normal Imported Home calendar, listings, quote tape, Stock Detail, Market View and Stock Time Travel. Existing applied data works immediately. To add the new NSE date, use these commands in the same window before starting Atlas. The verified 28-file cache needs only the new 358,787-byte CSV. If you originally used --folder, supply that same path to both commands. No BSE download is needed.

```powershell
& $py -m atlas.private_history NSE --fetch
```

Check the directory and the preview. For the updated cache the expected latest date is 2026-12-24. If correct, run the following. If access fails you can still start Atlas with the previous data.

```powershell
& $py -m atlas.private_history NSE --apply
.\start-atlas-existing.cmd
```

If BSE was only previewed, run `& $py -m atlas.private_history BSE --apply` once while Atlas is stopped. Do not run parallel import jobs. Open http://127.0.0.1:3000 as the owner, refresh with Ctrl+F5 and leave Official only unchecked. On first load Atlas builds a read-only view in memory. Allow extra time and memory for that first request. YTD starts January 1. Use the session slider or pick a date. Daily controls show one session at a time. The Market View period chart uses observed closes. The dedicated Private archive browser remains under Stock Time Travel.

A missing quote stays missing. Latest uses the last available date in the selected exchange scope. In both-exchange mode one venue can have no data on that date. The listing directory uses the latest known labels, not historical index membership. The same ISIN may appear separately on two exchanges. Official only restores the previous official views for this browser tab. Reload after importing.

## Optional single-date private snapshot

[TejHQ documentation](https://tejhq.dev/docs) describes a free keyless snapshot per venue and session. This cloud could not reach the service. Only the adapter and synthetic responses were tested. If permitted for your private personal use, try a single missing date locally. The preview makes one HTTPS request, caches its body and checks any date or exchange metadata against the requested snapshot. Where the provider omits those fields the request URL supplies the date. Missing ISINs, unresolved keys and conflicts cannot establish a match. No credentials required. Stop if access is denied. Observe the shared free limits of 5 calls per 10 seconds and 500 per day.

```powershell
& $py -m atlas.private_history BSE --snapshot 2026-12-24
```

Only after a successful preview, repeat with --apply. For the special February 1 session use --snapshot 2026-02-01 separately for each exchange. This stores research, never exchange originals.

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

* NSE uses [floyds1995](https://github.com/floyds1995/Auto-Index-Constituents-Tracker/tree/main/NSE/RawDataOHLCV), 29 hash-checked files. BSE uses [Aswin V](https://github.com/aswinv90/indian-market-historical-data) at c9df03b57263497ff7125e2aa8f61a7a27e457fb. Keep the license. Private educational research only. Observe source and exchange restrictions. No redistribution.
* These third-party ticker histories lack dependable historical ISINs. At least five matching original sessions, an unambiguous equity reference and matching overlapping OHLCV are required. Price tolerance is 0.02 for rounding, volume must match. Missing observations are omitted. Mismatches, possible splits and unresolved identities limit coverage. Symbols can be reused and vendor prices may reflect adjustments. Never treat the reference identity as proof of continuity or these returns as total returns.
* In the isolated check, 22 original dates per venue were available. The normal combined views returned 606,012 NSE observations on 242 of 243 dates, and 224,569 BSE observations on 241 dates. Both lacked February 1. BSE also lacked December 24, and had only five screened listings on December 23. NSE had 2,842 on December 24. The 2,930 new archive rows include ambiguous series and records needing further identity review that do not enter the combined view. Your counts depend on original evidence and may differ.
* The read model keeps one exchange/listing/date, preferring originals over TejHQ over screened ticker history. It excludes ambiguous series, conflicts and tickers with known identity or capital changes. Vendor ticker matching is not proof of historical ownership or continuous identity. NSE float32 prices are displayed at paise precision. A daily research comparison requires positive volume and the immediately preceding scheduled session from the same provider. Original rows use the verified exchange previous close. Missing endpoints cannot rank as full-period returns. Portfolio, alerts, official coverage and daily tasks remain separate. No live or automatic feed is activated.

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
