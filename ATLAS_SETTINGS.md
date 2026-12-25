# Atlas Settings • Windows update from AtlasCompact

Stop the web server with Ctrl+C and wait for imports to finish. Use the same Windows account and ATLAS_DATA_DIR as usual. Leave the ZIP intact. In Command Prompt run

```cmd
cd /d "%USERPROFILE%\stock-market-atlas"
.venv\Scripts\python.exe "%USERPROFILE%\Downloads\AtlasSettings.zip"
```

Check the data path. On an unfamiliar file the installer stops. Review the included patch instead of forcing the update. Then run

```cmd
.venv\Scripts\python.exe "%USERPROFILE%\Downloads\AtlasSettings.zip" --apply && start-atlas-existing.cmd
```

Code and private SQLite snapshots are saved under %LOCALAPPDATA%\AtlasBackups. Keep these private. For a code rollback stop Atlas, restore the saved code and remove only newly added files listed in added.txt. Retain the live database. No automatic rollback of subsequent account or trading activity. Use the usual browser profile and same address for browser holdings. Refresh with Ctrl+F5. Use the existing shipped web build. Rebuilding the older frontend sources would discard the integrated release.

## Personal settings

Settings is in the sidebar and Time Travel. Save to persist per local account. The last theme also styles sign-in in this browser. Account email stays read-only. A password change verifies the current password and signs out that account's sessions. Export contains preferences only. Exchange calendars and session labels use India time. Default range and exchange apply to Time Travel price research. Chart style applies to Stock Detail. Use the in-app alerts and inbox links for delivery preferences.

## Prices and history

Keep an existing source configuration. The following inventory and status checks require no new provider or task registration.

```cmd
.venv\Scripts\python.exe -m atlas.year_report --start 2026-01-01 --end 2026-12-24
.venv\Scripts\python.exe -m atlas.auto_eod --status
schtasks /query /fo LIST | findstr /i Atlas
```

For an unconfigured workspace with authorized original final cash-equity files, run once

```cmd
.venv\Scripts\python.exe -m atlas.setup_eod --inbox NSE BSE
```

Use the active data directory's eod-inbox\NSE and eod-inbox\BSE directories. Put the original dated final UDiFF bhavcopies there. NSE needs an applicable master. With approved sources, repeat the following batch until the inventory stops changing.

```cmd
.venv\Scripts\python.exe -m atlas.year_report --start 2026-01-01 --end 2026-12-24 --batch 10 --apply
```

The job skips populated sessions and records checkpoints. Review rejected rows separately. No paid or vendor feeds, data archives or intraday credentials are supplied. Never rename vendor bars to exchange filenames. The free TejHQ Parquet schema, rights and coverage could not be validated for this release. The updater preserves existing live and EOD tasks.

## Daily News

Use Check sources and expand Search news, filings and corporate actions. Search dates use IST and include weekends. The total counts matching dates only. GDELT times are indexed. RSS records use publication time. Exchange actions use their effective dates. Source checks respect existing cooldowns. A successful check can return older records. The archive is partial and RSS alone cannot rebuild past months.

GDELT uses the existing schedule. Set ATLAS_NSE_RSS_LOCAL_READER=1 only for permitted local use under the current NSE RSS terms. Restart the app and ensure the scheduled account sees the same environment. Mint Markets and Companies are opt-in for the local owner on localhost after review of https://www.livemint.com/rss. Only use on a personal noncommercial installation. The last valid reader snapshots stay in the owner account database, outside shared headlines. Disable in Settings to stop checks and hide those items. No Economic Times content is enabled. No email delivery is claimed.

Check the scheduled task before registering. If missing and your sources permit automatic checks, use the second command. The existing registration script can replace an existing task. It uses the signed-in account, logon trigger, 15-minute checks, StartWhenAvailable and IgnoreNew. The PC must be awake and signed in. No task changes occur on installation.

```cmd
schtasks /query /tn "Stock Market Atlas Daily News" /v /fo LIST
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File scripts\install-eod-task.ps1 -Job "Daily News"
scripts\run-news.cmd
```

Inspect daily-news.log under the active data directory. Check actual latest item times in Daily News. Provider access, exchange publication and Windows scheduling require local verification.

For licensed historical metadata shared with all local users, supply a UTF-8 JSON list up to 8 MB per file. Each item needs source, title, direct https url, published with timezone and listings (a list of exchange, key and isin objects, empty for general news). No full text. Check operator rights and listing identities before importing. Back up first.

```cmd
.venv\Scripts\python.exe -m atlas.news_archive headlines.json
.venv\Scripts\python.exe -m atlas.news_archive headlines.json --apply-authorized
```

## Reviewed actions

Store only manually checked official metadata. An exchange URL alone cannot establish authenticity. Supply a UTF-8 JSON array with exchange, key, isin, kind, published (ISO date or timestamp with offset), title, url, optional summary, ex, record, new_isin and factor. Kinds include split, bonus, dividend, rights, merger, symbol, isin, filing and news. For splits and bonuses use the new total shares divided by the original total. Other kinds have factor 1. Run one import at a time.

```cmd
.venv\Scripts\python.exe -m atlas.actions actions.json
.venv\Scripts\python.exe -m atlas.actions actions.json --apply-reviewed
```

Only reviewed matching events effective by the chosen end date are applied. Earlier OHLC is divided and historical volume multiplied by cumulative factors. Prices and portfolio lots remain raw. Review holdings against broker statements after a corporate action. No dividend reinvestment or total returns. Arbitrary ISIN changes do not authorize automatic listing merges. The verified Bosch exception keeps the internal ID stable for NSE BOSCHLTD and BSE 500530. The stored master ISIN may still show the prior identifier. On 23 December 2026 INE323A01026 changed to INE323A01034. Split 5 times bonus 4 gives 20. No daily prices are inferred.

- https://nsearchives.nseindia.in/content/circulars/CML78054.pdf
- https://nsearchives.nseindia.in/content/circulars/FAOP78078.pdf
- https://nsearchives.nseindia.com/content/circulars/CML78084.pdf
- https://www.bseindia.com/downloads/UploadDocs/Notices/20261217-57/20261217-57.pdf
