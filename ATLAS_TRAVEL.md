# Stock Time Travel and automatic updates

Use the same Windows account, project directory and persistent ATLAS_DATA_DIR as the server. The default data folder is data under the project root. Back up the actual data directory before importing. Keep credentials, private databases, raw files and backups out of Git.

## Existing installation

Run these checks in PowerShell from the project root. The timeline and catch-up reports read the existing Imported database without writing to it. Replace the example dates as needed.

```powershell
$py = '.\.venv\Scripts\python.exe'
$d = if ($env:ATLAS_DATA_DIR) { $env:ATLAS_DATA_DIR } else { Join-Path $PWD 'data' }
if (!(Test-Path (Join-Path $d 'real.sqlite3'))) { throw 'Check ATLAS_DATA_DIR' }
& $py -m atlas.timeline
& $py -m atlas.auto_eod --status
& $py -m atlas.catch_up --start 2026-12-08 --end 2026-12-24
```

The bundled NSE and BSE trading calendars extend through 31 December 2027. Local calendars take precedence. The special session on 29 October 2027 stays unknown pending verified hours. Calendars do not supply prices.

## Data sources and catch-up

Preserve an existing auto-eod.json. For a new configuration only, choose one command below. HTTPS requires the right to automate downloads and access historical final files. Confirm exchange templates and limits with the provider. Inbox mode requires authorized file delivery by the operator or another service.

```powershell
& $py -m atlas.setup_eod --inbox NSE BSE
# Alternative for authorized automated HTTPS access
& $py -m atlas.setup_eod --authorized-https NSE BSE
```

Use original final cash-equity UDiFF CSV or single-member CSV ZIP files in eod-inbox/NSE and eod-inbox/BSE beneath the active data folder. Preserve original BhavCopy filenames. Publish completed transfers by renaming temporary files. NSE requires an applicable listing master. For initial setup with verified EQUITY_L.csv and SME_EQUITY_L.csv use atlas.setup_eod --nse-originals FOLDER --downloaded-on YYYY-MM-DD with the actual download date. Effective dates remain unknown until supplied. With master_inbox enabled, put complete dated master-YYYY-MM-DD.csv snapshots in the exchange inbox. Include key,symbol,company,isin,segment with both Mainboard and SME. BSE can store observed quotes without claiming complete listing coverage.

Stop concurrent imports before applying a catch-up. This command creates a SQLite backup, skips priced dates and known closures and limits each run to 31 calendar days. Inspect rejected rows and partial coverage separately. Retry after correcting missing files or access problems. Respect provider rate limits. A scheduled session is eligible only after its close plus 30 minutes. Only a validated published final supplies prices.

```powershell
& $py -m atlas.catch_up --start 2026-12-08 --end 2026-12-24 --apply
& $py -m atlas.timeline
& $py -m atlas.catch_up --start 2026-12-08 --end 2026-12-24
```

For older authorized local files use python -m atlas.timeline --archive NSE --start YYYY-MM-DD --end YYYY-MM-DD --folder FOLDER, then repeat with --apply after checking the candidates. Process BSE separately. Extract outer archives first. This accepts up to 1,830 days. Check listing identity changes and calendar gaps. Historical eligibility cannot be established from an undated master.

## Daily checks on Windows

```powershell
& $py -m atlas.auto_eod
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\register-daily.ps1
Get-ScheduledTask -TaskName 'Stock Market Atlas EOD' | Select-Object -ExpandProperty Actions
Get-ScheduledTaskInfo -TaskName 'Stock Market Atlas EOD'
Get-Content (Join-Path $d 'auto-eod.log') -Tail 15
```

The registration script preserves an existing task. Verify its action, user, data path and last result. New tasks run every 30 minutes and at logon while signed in. The browser and web server may be closed. A new source starts today. Daily jobs check one eligible day per exchange per run within a rolling 31-day window. Review the status and log for publication delays and permission failures. The news task is separate.

## Research and optional intraday bars

Start the existing server with start-atlas-existing.cmd. Open /stock-time-travel or select Stock Time Travel in the sidebar. Market View also offers From and To dates. Each exchange listing has separate raw, unadjusted prices. Period returns compare first and last observed closes. Daily changes reference the previous stored close. Confirm dates and gaps before interpreting returns. News needs verified listing associations and HTTPS links. Dated company reports require reviewed disclosure bundles. Event timing does not establish causality.

The optional Kite Connect worker collects completed 1-minute or 5-minute candles for up to 30 configured listings. Review [provider access](https://kite.trade/docs/connect/v3/historical/) and [rate limits](https://kite.trade/docs/connect/v3/exceptions/). Provide ATLAS_KITE_API_KEY and ATLAS_KITE_ACCESS_TOKEN privately to the task account, following provider renewal requirements. Never put tokens in source files or logs. Create live-bars.json under the active data directory only with authorization. Replace the example with verified listing identities.

```json
{"provider":"kite","authorized":true,"interval":5,"listings":[{"exchange":"NSE","key":"RELIANCE","isin":"INE002A01018"}]}
```

Run python -m atlas.live_bars and verify live-bars-status.json. Use scripts/register-intraday.ps1 for a separate one-minute scheduled check. Verify Stock Market Atlas Intraday in Task Scheduler. Default display begins at 09:30 IST with the first completed bar after that time. Full session begins at 09:15 on regular days. The close baseline uses the previous stored daily close. Special sessions follow the calendar. No tick stream, token renewal or subscription is included.

Run python -m pytest -q with the project virtual environment and an isolated data folder for regression testing.

## Original waterfall and full-year inventory

Use start-atlas-existing.cmd with the packaged UI. The server integrates the range component into the versioned AtlasTravel JavaScript module. The older frontend/src build differs. Do not rebuild it over the installed UI. When changing the packaged asset, update atlas/market_ui.py and rerun browser tests.

In Market View choose Full history, Single day, Custom range or a preset. Apply single and custom dates. Reset follows the latest available history. Presets end at the latest import. Calendar colours mark actual imported dates, known missing sessions, closures and unverified days. Missing endpoints use the first and last observations within the interval. Exchange coverage counts a day with any accepted prices. Stocks may have fewer observations. Selecting All exchanges keeps the original linked ISIN groups. Filter by exchange for separate rankings.

The 2026 NSE exceptions include the February 1 budget session (CMTR72349) and November 8 Muhurat session (CMTR76941). Compare local calendar overrides before importing. The bundled calendars yield 243 scheduled sessions per exchange through December 24. That day requires published finals. A calendar alone cannot establish publication.

~~~powershell
Set-Location "$HOME\stock-market-atlas"
$py = '.\.venv\Scripts\python.exe'
$period = @('--start','2026-01-01','--end','2026-12-24')
& $py -m atlas.year_report @period --csv "$env:TEMP\Atlas-$(Get-Date -Format yyyyMMdd-HHmmss).csv"
# Only after checking the audit, backups, authorized source and applicable historical masters
& $py -m atlas.year_report @period --apply --batch 10
& $py -m atlas.year_report @period
~~~

The first and last commands read the existing database. Repeat the middle command for the next batch after reviewing the output. Up to 25 final files per exchange per run. Existing priced dates, unknown sessions and closures are skipped. Pending files can be retried. The first apply saves a private SQLite snapshot under history-checkpoints in the active data directory. Per-exchange JSON records the cursor, retry time, original filename, source mode, digest and check time. Verify the provenance of inbox files independently. A digest checks content consistency only. Review partial imports in Data Coverage before drawing conclusions. Stop on access or identity errors. Correct the source before retrying.

Use one historical importer at a time outside the daily job window. It commits one file at a time, never holds a transaction over a network request and leaves the daily job cursor alone. Windows tasks require an available, signed-in computer. Logon triggers restart the checks. EOD looks back up to 31 days from the configured start, prioritizing a newly eligible current session. Use the year report for longer outages. Intraday checks recover only the current session through 15 minutes after its close. Review actual timestamps and provider access after any outage.

~~~powershell
$d = if ($env:ATLAS_DATA_DIR) { $env:ATLAS_DATA_DIR } else { Join-Path $PWD 'data' }
Get-ScheduledTask -TaskName 'Stock Market Atlas*' | ForEach-Object {
    $_ | Select-Object TaskName,State,Actions,Triggers
    $_ | Get-ScheduledTaskInfo | Select-Object LastRunTime,LastTaskResult,NextRunTime
}
& $py -m atlas.auto_eod --status
Get-Content (Join-Path $d 'live-bars-status.json') -ErrorAction SilentlyContinue
~~~

## AtlasPeriods update for AtlasRange 1883b6e

The waterfall, Price history and Market range share the same buttons. Use 1D for one session, All for imported history or Custom to apply date boundaries. Market presets end at the latest imported price date. Price history uses the chosen as-of date. Month ends clamp to the last valid day, including leap years. A partial window means the requested endpoints extend beyond the observed prices, including when a boundary is a closed day. Returns, rankings, volume and extremes use only the observations shown. Known gaps use verified calendars. Dates before the available calendar years are unverified. Stock-specific gaps can also be suspensions or periods before listing. No annualization or synthetic history is added.

### Existing Windows installation, Command Prompt

Stop the server and wait for imports to finish. Keep the existing ATLAS_DATA_DIR. Use the supplied checksum command for the downloaded AtlasPeriods.zip. The offline installer verifies known code, backs up changed files and snapshots active top-level SQLite databases into the local user's private AtlasBackups directory. Keep this backup private. Browser profiles and data folders stay in place. Use the same Chrome profile and http://127.0.0.1:3000/ origin. To undo the code update, stop the app and restore the backup's code folder over the same checkout. Database restoration is unnecessary.

~~~cmd
cd /d "%USERPROFILE%\stock-market-atlas"
.venv\Scripts\python.exe "%USERPROFILE%\Downloads\AtlasPeriods.zip"
.venv\Scripts\python.exe "%USERPROFILE%\Downloads\AtlasPeriods.zip" --apply
start-atlas-existing.cmd
~~~

### Automatic updates, only when a source is ready

Check these in another Command Prompt from the project directory. A missing task, manual mode or disabled provider means there is no confirmed automatic delivery.

~~~cmd
.venv\Scripts\python.exe -m atlas.auto_eod --status
schtasks /query /tn "Stock Market Atlas EOD" /v /fo LIST
schtasks /query /tn "Stock Market Atlas Intraday" /v /fo LIST
~~~

Preserve existing configuration. For a new authorized file inbox run the following only when genuine exchange finals can be delivered. Inbox registration alone cannot obtain prices.

~~~cmd
.venv\Scripts\python.exe -m atlas.setup_eod --inbox NSE BSE
.venv\Scripts\python.exe -m atlas.auto_eod
powershell.exe -NoProfile -File ".\scripts\register-daily.ps1"
~~~

For intraday, follow the Kite configuration above first. Keep tokens private. Run these only after confirming the provider, symbol mapping, entitlement and task-account environment. Check live-bars-status.json in the active data folder, recorded bar times and both scheduled task reports after logon. A successful task exit alone does not prove delivery.

~~~cmd
.venv\Scripts\python.exe -m atlas.live_bars
powershell.exe -NoProfile -File ".\scripts\register-intraday.ps1"
~~~

### Historical source compatibility

[NSE Data & Analytics](https://www.nseindia.com/static/market-data/eod-historical-data-subscription) offers licensed Capital Market EOD and historical data. Ask for a sample, date coverage and permitted local use before considering a subscription. [BSE Historical Bhav Copy](https://www.bseindia.com/markets/marketinfo/bhavcopy) separates Equity UDiFF and discontinued earlier formats. Use only entitled cash-equity final files with original filenames, trade dates, series, ISIN, listing identifiers and OHLCV. Extract outer bulk containers into the appropriate exchange inbox. Verify one day per exchange first and compare source totals and rejections. Process a year at a time with year_report for verified calendars. Older vendor or legacy files need a separately validated mapping and dated masters. Never rename an incompatible file to pass validation. Neither source was purchased or authenticated, and five years of compatible prices were not verified.
