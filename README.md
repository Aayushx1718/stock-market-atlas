# Stock Market Atlas

See [Stock Time Travel and automatic updates](ATLAS_TRAVEL.md) for the current calendar, range controls, data sources and Windows tasks. Existing installations can use `start-atlas-existing.cmd` to preserve the packaged UI.

Milestone 1 is a file-based equity research app built with FastAPI, SQLAlchemy, SQLite, and React with TypeScript. Equity Explorer searches exchange listings, Listing Compare shows same-date NSE and BSE quotes side by side, and Data Coverage audits the daily imports. Demo fixtures and imported exchange files use separate databases.

## Windows PowerShell

Run from the project directory with Python 3.12 and Node.js 22 or newer installed. These commands call the virtual environment directly and work without changing the PowerShell execution policy.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m atlas.demo
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn atlas.api:app --host 127.0.0.1 --port 3000
```

Open http://127.0.0.1:3000/ in your browser. **Home** opens in **Official EOD**. Use **Browse All Stocks** for the searchable listing table, or **Market View** for the waterfall. Choose **Demo dataset** for the linked intraday replay. Search for **Asha** in Equity Explorer and open Listing Compare to compare the two Demo closes on **3 December 2026**. For frontend development with hot reload, run the following in separate PowerShell terminals from the project directory. Open http://localhost:5173/.

```powershell
.\.venv\Scripts\python.exe -m uvicorn atlas.api:app --host 127.0.0.1 --port 8000 --reload
```

```powershell
npm.cmd --prefix frontend run dev
```

## Import an official trading date

1. Save the equity and SME master exports from NSE Securities Available for Trading and the CM-UDiFF Final ZIP from NSE All Reports in `data/raw/nse`. [NSE security masters](https://betanseapi.nseindia.com/static/market-data/securities-available-for-trading) · [NSE All Reports](https://betanseapi.nseindia.com/all-reports)
2. Save the BSE equity security master and Equity UDiFF ZIP in `data/raw/bse`. Preserve the security code and ISIN. Use the same trade date as NSE and record each master's effective date from the source. [BSE security master](https://www.bseindia.com/corporates/List_Scrips.html) · [BSE Bhav Copy](https://www.bseindia.com/markets/MarketInfo/BhavCopy.aspx) · [BSE Market Data](https://marketdata.bseindia.com/)
3. Inspect the exact headers and verify their meaning against the actual exports before writing mapping files. Place mappings and derived extracts under `data` as well. Keep raw exchange files out of Git and check each exchange's redistribution terms before sharing an extract.

```powershell
New-Item -ItemType Directory -Force data/raw/nse, data/raw/bse, data/mappings, data/prepared | Out-Null
$files = Get-ChildItem -File -Recurse data/raw | Where-Object { $_.Extension -in '.csv', '.zip' }
foreach ($file in $files) {
    .\.venv\Scripts\python.exe -m atlas.prepare headers $file.FullName
}
```

A ZIP must contain exactly one CSV. The importer accepts UTF-8 CSV with an optional BOM, rejects ambiguous headers, and checks every row. Extra columns are allowed. Without a mapping, the CSV must use these Atlas headers:

| File | Required fields |
| --- | --- |
| Master | `key,symbol,company,isin,segment` |
| Daily | `key,date,open,high,low,close,volume` |

In mapping JSON, `columns` maps each Atlas field to its exact inspected CSV header. Use the same stable exchange listing identifier in both files. Keep BSE security codes as text so formatting is preserved. Daily trade dates must be ISO `YYYY-MM-DD`; every row is checked against the command's trade date. Prices must be positive decimals, OHLC must be consistent, and volume must be a nonnegative integer. For a master using raw segment labels, add a `segments` dictionary mapping the observed labels to `Mainboard` or `SME`. When an entire master extract is a verified single segment, supply a top-level `segment` of `Mainboard` or `SME` to the preparation command and omit the segment column mapping for that extract. If a real schema needs additional transformation, preserve the raw files and prepare a derived CSV using verified source fields. Exclude instruments outside the requested equity universe from the master. Use a stable disambiguated identifier if a symbol alone is ambiguous. An ISIN cell may be blank.

After writing the verified mapping JSON files with the names below, run these commands. Enter paths to the raw files and the effective/trade dates when prompted. A direct canonical import can omit `--mapping`.

```powershell
$NseEquity = Read-Host 'NSE mainboard master file path'
$NseSme = Read-Host 'NSE SME master file path'
$BseMaster = Read-Host 'BSE equity master file path'
$NseDaily = Read-Host 'NSE equity bhavcopy file path'
$BseDaily = Read-Host 'BSE equity bhavcopy file path'
$NseMasterDate = Read-Host 'NSE master effective date (YYYY-MM-DD)'
$BseMasterDate = Read-Host 'BSE master effective date (YYYY-MM-DD)'
$TradeDate = Read-Host 'Shared trade date (YYYY-MM-DD)'

.\.venv\Scripts\python.exe -m atlas.prepare master data/prepared/nse-master.csv --part "$NseEquity" data/mappings/nse-mainboard.json --part "$NseSme" data/mappings/nse-sme.json
if ($LASTEXITCODE -ne 0) { throw 'NSE master preparation failed' }
.\.venv\Scripts\python.exe -m atlas.prepare master data/prepared/bse-master.csv --part "$BseMaster" data/mappings/bse-master.json
if ($LASTEXITCODE -ne 0) { throw 'BSE master preparation failed' }
.\.venv\Scripts\python.exe -m atlas.importer master NSE $NseMasterDate data/prepared/nse-master.csv --official-part "$NseEquity" data/mappings/nse-mainboard.json --official-part "$NseSme" data/mappings/nse-sme.json
if ($LASTEXITCODE -ne 0) { throw 'NSE master import failed' }
.\.venv\Scripts\python.exe -m atlas.importer master BSE $BseMasterDate data/prepared/bse-master.csv --official-part "$BseMaster" data/mappings/bse-master.json
if ($LASTEXITCODE -ne 0) { throw 'BSE master import failed' }
.\.venv\Scripts\python.exe -m atlas.importer daily NSE $TradeDate "$NseDaily" --mapping data/mappings/nse-daily.json
if ($LASTEXITCODE -ne 0) { throw 'NSE daily import failed' }
.\.venv\Scripts\python.exe -m atlas.importer daily BSE $TradeDate "$BseDaily" --mapping data/mappings/bse-daily.json
if ($LASTEXITCODE -ne 0) { throw 'BSE daily import failed' }
```

In **Imported data**, search for Reliance or its ISIN as listed in the verified master. Choose the shared trade date in Listing Compare. Locate the two displayed listing keys in their respective raw CSVs and check both closes and volumes, the displayed source filename, and the date. This is the sign-off for the first real import.

## Import and coverage rules

- A master is a complete exchange snapshot. An invalid, duplicate, or empty master is rejected as a unit. The first daily import for an exchange/date fixes the effective master used for its coverage counts.
- Listing identity stays exchange-specific. Only an available ISIN links a listing across exchanges. An existing listing key cannot be reassigned to a different known ISIN.
- Exact CSV payload reimports in the same context are no-ops, including re-zipped copies. Additional files can fill missing records. Conflicting quotes and repeated rows within a file are rejected. The first accepted quote retains its source file and UTC timestamp.
- Expected counts come from the applicable master snapshot. Matched counts are distinct listings with an accepted quote on that date. Missing is expected minus matched. Rejected rows count invalid inputs and can include unknown listing keys, so rejected and missing are independent counts.
- All supplied listings can be imported. Explorer paginates results in the database. SQLite data defaults to `data/`. Set `ATLAS_DATA_DIR` to override that location.

## Verification

The public fixtures are **synthetic Demo data** for 3 December 2026.

| Exchange | Expected | Matched | Missing | Rejected rows |
| --- | ---: | ---: | ---: | ---: |
| NSE | 6 | 6 | 0 | 0 |
| BSE | 6 | 4 | 2 | 2 |

Asha Consumer Products (synthetic ISIN `INX000000014`) matches both Demo source rows. NSE close **₹1,425.60**, volume **12,84,500**. BSE close **₹1,424.85**, volume **96,420**. Automated tests also cover ZIP and explicit mapping, exact reimports, invalid rows, missing dates, dataset isolation, and BSE-only/SME listings. The three views were checked in Chromium.

**Official EOD coverage verified for 4 December 2026:** NSE matched 3,082 of 3,224 supplied listings (95.6%), with 142 unmatched master listings. Of 650 rejected source rows, 366 had no match in the supplied master and 284 used series outside the configured equity scope. Re-import was a no-op. BSE contains 5,025 staged source rows. The BSE equity master is pending, so BSE coverage is unavailable. Reliance matched by ISIN `INE002A01018`: NSE ₹1,341.60 and 16,641,669 shares imported, BSE ₹1,341.00 and 474,098 shares verified from its original source row.

## NSE master with unknown effective date

The two inspected NSE files were downloaded on **2026-12-05 IST**. They contained 2,641 mainboard and 583 SME rows after preparation. Their effective dates are unknown. Import the prepared file with the download date recorded in separate metadata.

```powershell
.\.venv\Scripts\python.exe -m atlas.importer master NSE unknown data/prepared/nse-master.csv --downloaded-on 2026-12-05 --download-time-zone IST --official-part data/raw/nse/EQUITY_L.csv data/mappings/nse-mainboard.json --official-part data/raw/nse/SME_EQUITY_L.csv data/mappings/nse-sme.json
```

A master with an unknown effective date still populates Equity Explorer. It can resolve listing identifiers for a daily import when a dated master is unavailable. Coverage then labels its denominator **Master date unknown**. That denominator measures the supplied universe and does not establish historical listing eligibility.

For mixed exchange exports, add `require` to a mapping as an object whose keys are inspected source headers and whose values are arrays of accepted cell values. For example, a verified venue or instrument column can be checked on every incoming row. In a master preparation mapping, `include` uses the same shape and explicitly selects rows from a mixed export. Use a verified equity instrument classification to exclude ETFs, bonds and derivatives. Atlas does not infer instrument type from security names. Canonical CSVs should already represent a verified equity universe.

## Research inputs and Demo workflow

**Imported data** is the default dataset. Switch to **Demo dataset** for synthetic prices, classification, benchmark, and intraday bars. After running `atlas.demo`, use **Asha Consumer Products (NSE)** for Stock Detail and Swing Lab. In Session Replay, select a date, play or pause the clock, or use the time slider. The Demo data spans 39 daily sessions for the Asha NSE listing and two partial intraday sessions. Demo benchmark values and Nifty 50 flags are synthetic.

For official research, place local, verified CSVs under `data/research/`. If you set `ATLAS_DATA_DIR`, put them in its `research` subfolder.

| File | Required headers | Meaning |
| --- | --- | --- |
| `classification.csv` | `exchange,key,sector,nifty50` | One row per exchange listing. `nifty50` is `1` or `0`. Use classifications applicable to the analysis dates. |
| `nifty.csv` | `date,close` | One positive Nifty 50 index close per ISO date. |
| `sector_indices.csv` | `name,date,close` | Verified official sector index closes by ISO date. Shown separately from calculated baskets. |
| `intraday.csv` | `timestamp,exchange,key,open,high,low,close,volume` | Completed bar timestamp in ISO 8601 with offset `+05:30`, verified exchange and listing key, positive OHLC, and nonnegative integer volume. |

Overview compares closes on the same two imported dates. Movers and breadth count listings with nonzero volume at both ends. Sector Map shows equal-weight calculated baskets, keeping one listing per ISIN and preferring NSE when both qualify. The Nifty return uses the same start and end dates. A missing benchmark or classification stays unavailable. Official sector index series use the separately supplied file and require both endpoints of the matched period.

Replay never uses daily bars as intraday data. It only reveals completed bars at or before the selected IST clock. Rankings measure return from each listing's first visible session open, using the latest completed close. Breadth counts those rankings, which can differ from exchange breadth measured against the previous close. Stock Detail leaves VWAP unavailable because the daily files lack trade-level turnover or observations.

### Swing rule and limits

The 20-session high excludes the signal bar. A signal is made after a close above that high and is eligible for entry only at the following imported session's open. If the next bar has no volume, the order expires. Confirm the input has a complete session calendar before interpreting “following” as the next actual exchange session.

Risk sizing uses the next open including adverse slippage, the fixed percentage stop, and a cash cap. Costs apply on both sides. A stop can trigger on the entry bar after the open fill. On a gap through the stop, the exit uses the open with adverse slippage. There is no profit target, so the same-bar stop is the only intrabar exit. Open positions are marked at the final close, with any exit cost still unrealized. Max drawdown uses daily close-marked equity from starting capital. The Nifty benchmark uses matching first and last dates and leaves missing intermediate observations blank. Exported trades contain actual simulated closures.

Prices from the daily files are used as provided. Splits, dividends, and other corporate actions can distort signals and returns unless the supplied history is appropriately adjusted. Testing current constituents or today's listing universe can introduce survivorship bias. The optional ML phase needs a sufficiently long point-in-time history of adjusted listing and benchmark closes, along with chronological training and test windows. There are no model results in this build.

### Reproduce the verified NSE daily import in PowerShell

For a fresh local workspace, first prepare the two supplied NSE security masters. These mappings preserve the actual header whitespace. If the prepared master already exists, skip preparation and use the unknown-effective-date import above.

```powershell
New-Item -ItemType Directory -Force data/mappings, data/prepared | Out-Null
@'
{"columns":{"key":"SYMBOL","symbol":"SYMBOL","company":"NAME OF COMPANY","isin":" ISIN NUMBER"},"segment":"Mainboard"}
'@ | Set-Content -Encoding UTF8 data/mappings/nse-mainboard.json
@'
{"columns":{"key":"SYMBOL","symbol":"SYMBOL","company":"NAME_OF_COMPANY","isin":"ISIN_NUMBER"},"segment":"SME"}
'@ | Set-Content -Encoding UTF8 data/mappings/nse-sme.json
.\.venv\Scripts\python.exe -m atlas.prepare master data/prepared/nse-master.csv --part data/raw/nse/EQUITY_L.csv data/mappings/nse-mainboard.json --part data/raw/nse/SME_EQUITY_L.csv data/mappings/nse-sme.json
.\.venv\Scripts\python.exe -m atlas.importer master NSE unknown data/prepared/nse-master.csv --downloaded-on 2026-12-05 --download-time-zone IST --official-part data/raw/nse/EQUITY_L.csv data/mappings/nse-mainboard.json --official-part data/raw/nse/SME_EQUITY_L.csv data/mappings/nse-sme.json
```

The verified daily mapping below retains the same settings for idempotent re-imports.

```powershell
New-Item -ItemType Directory -Force data/mappings | Out-Null
@'
{"columns":{"key":"TckrSymb","date":"TradDt","open":"OpnPric","high":"HghPric","low":"LwPric","close":"ClsPric","volume":"TtlTradgVol"},"require":{"Src":["NSE"],"Sgmt":["CM"],"FinInstrmTp":["STK"],"BizDt":["2026-12-04"],"SctySrs":["EQ","BE","BZ","SM","ST","SZ"]}}
'@ | Set-Content -Encoding UTF8 data/mappings/nse-daily-2026-12-04.json
.\.venv\Scripts\python.exe -m atlas.prepare headers data/raw/nse/BhavCopy_NSE_CM_0_0_0_20261204_F_0000.csv.zip data/raw/bse/BhavCopy_BSE_CM_0_0_0_20261204_F_0000.csv
.\.venv\Scripts\python.exe -m atlas.importer daily NSE 2026-12-04 data/raw/nse/BhavCopy_NSE_CM_0_0_0_20261204_F_0000.csv.zip --mapping data/mappings/nse-daily-2026-12-04.json
```

Keep the BSE CSV where it is for the source comparison. Once the BSE equity master is prepared and imported, use this exact BSE daily command and mapping.

```powershell
@'
{"columns":{"key":"FinInstrmId","date":"TradDt","open":"OpnPric","high":"HghPric","low":"LwPric","close":"ClsPric","volume":"TtlTradgVol"},"require":{"Src":["BSE"],"Sgmt":["CM"],"FinInstrmTp":["STK"],"BizDt":["2026-12-04"]}}
'@ | Set-Content -Encoding UTF8 data/mappings/bse-daily-2026-12-04.json
.\.venv\Scripts\python.exe -m atlas.importer daily BSE 2026-12-04 data/raw/bse/BhavCopy_BSE_CM_0_0_0_20261204_F_0000.csv --mapping data/mappings/bse-daily-2026-12-04.json
```

### Interview guide

Explain the flow from original CSV or ZIP through exact header mappings, venue/date/series guards and master matching, to SQLAlchemy records in SQLite. Each exchange listing retains its own identifier, quotes and provenance. Matching by ISIN connects the listings in the comparison view. Quote uniqueness and file fingerprints make a repeated import idempotent. Rejections retain reasons. Pandas calculates the dashboard's market breadth and rankings over eligible quotes, then applies table sorting and pagination. React reads the corresponding FastAPI endpoints.

| Panel | Endpoint | Explain |
| --- | --- | --- |
| Market Overview | `GET /api/research/waterfall` | EOD ranks only imported returns. Demo uses a single server-side replay cutoff for traces, bars, tiles, selected candles, benchmark and the All Stocks table. |
| Equity Dashboard | `GET /api/dashboard` | SQL supplies the scoped listings and quotes. Real daily change joins the retained raw source's previous close on symbol/code and ISIN and confirms its OHLCV matches the imported quote. If that source is unavailable, affected daily changes stay blank. Search changes table results while the date and exchange selections define the KPI universe. |
| Listing Compare | `GET /api/compare/{listing_id}` | Verify the same trade date and ISIN. BSE source evidence has a source filename and no database import timestamp. |
| Data Coverage | `GET /api/coverage`, `GET /api/imports` | Expected counts use the supplied master, matches count accepted listing/day records, and rejection reasons count source rows. A missing master match alone says nothing about trading activity. |
| Stock Detail | `GET /api/research/history/{listing_id}` | Show the actual daily bars available for the selected exchange. |
| Sector Map | `GET /api/research/overview` | Compare two matched session dates and show calculated baskets separately from supplied index series. |
| Replay and Swing Lab | `GET /api/research/replay`, `GET /api/research/swing/{listing_id}` | Replay uses completed intraday bars on a single clock. Swing signals use closing information and cannot fill before the following imported open. |

Cite the one verified official date and the NSE counts above. On that date the comparable imported NSE universe had **1,261 advances, 1,748 declines, 73 unchanged listings**, and **4,921,981,067 shares** of total volume. The aggregate is for the supplied and matched NSE listing universe. The BSE source row establishes Reliance's reported BSE quote for that session. A full BSE coverage denominator, multi-day official returns, an official backtest result and ML results still require their respective inputs.


### Chart-first Market Overview

Official EOD uses the selected date's imported equity close and the prior close carried in the same verified source record. The hero displays up to five gainers and five losers, with all supplied listings available underneath. Daily imports do not produce intraday traces or sparklines. The BSE bhavcopy remains staged; its verified Reliance row appears only as source-file evidence in Listing Compare.

Demo Replay displays synthetic intraday bars from `fixtures/demo/intraday.csv`. Each return uses the listing's first session open as its denominator. The optional **Demo Nifty** line uses synthetic closes from `fixtures/demo/intraday_nifty.csv`, normalized to the first matching completed timestamp. Every response uses a single IST time cutoff, including sector-filtered rankings and selected-stock candles. On page entry the Demo view shows the final fixture frame. Play restarts the session, and the arrows and scrubber can move in either direction. Hover or focus a trace, bar or tile to track the same symbol across the panel, and click for in-place candles and volume.

Sector Map ranks equal-weight calculated baskets by percentage-point return versus the matched Nifty period. Bubble area represents the number of unique matched equities. Click a bubble or ranked row to see its listings. Supplied official sector index series have their own section, and missing dates or benchmark closes leave relative returns unavailable.

Swing Lab saves the last submitted capital, risk, stop, costs and slippage settings in the current browser. Demo curves and trades use synthetic daily prices. The official database currently has one trading date and cannot support the 20-session strategy or a chronological ML evaluation.

## Personal research and portfolio

Home summarizes the selected trading date and exchange. All Stocks searches the complete imported listing universe. The table can show an earlier imported quote when the selected date has no quote for a listing. It displays that quote's date and uses the previous close from that quote's matching source row when available. Earlier quotes do not count toward market breadth for the selected day. Staged BSE quotes remain source evidence in Listing Compare. Market View maintains the separate waterfall workspace.

### Portfolio and watchlist

Use the loopback address in the setup commands for personal financial data. The transaction ledger, watchlist, shortlist and IPO list are saved in browser local storage for the current origin. Valuation and CSV validation use the Atlas API without saving the payload on the server. Official and Demo portfolios and watchlists have separate storage keys. Browser data can be cleared by browser settings. Keep a private copy of original transaction CSVs outside Git.

A transaction CSV uses the following UTF-8 header and one row per trade. Use ISO dates, integer quantities, positive decimal prices and nonnegative charges. Use the exchange symbol or its listing code. When dates tie, original entry order breaks the tie. Import appends all rows only after the entire combined ledger passes validation. Import a given file once. Example numbers are for checking the accounting, not market quotes.

```csv
date,exchange,symbol,side,quantity,price,charges
2026-12-04,NSE,RELIANCE,BUY,10,1000,10
2026-12-04,NSE,RELIANCE,SELL,4,1200,4
```

Weighted-average cost includes buy charges. A partial sell removes quantity sold × average cost per share. Net proceeds equal quantity × execution price less sell charges. Realized P&L is net proceeds less removed cost. In the example, the buy costs ₹10,010, average cost is ₹1,001, and the sale removes ₹4,004 in basis and produces ₹4,796 in net proceeds. Six shares remain with ₹6,006 invested and ₹792 realized profit. Realized return divides profit by the removed cost. Unrealized P&L compares the latest imported market value against remaining basis and divides by that basis for its percentage.

Every holding quote shows its date. Quotes that predate the last ledger trade are labeled. An unpriced holding has no market value, allocation, or unrealized P&L. Portfolio value, allocation and unrealized totals are explicitly for priced holdings. The invested basis and realized totals include all applicable ledger positions. This weighted-average research view is not a tax-lot ledger.

### Screener, IPO calendar and forecast data

- **Investment Research** uses available verified sector classifications, latest traded close, latest turnover (close × traded volume), and percentage return over 20 traded observations. Historical return and daily volatility require 21 closes. Low liquidity is flagged when the median turnover of the latest 20 traded observations is below ₹1 lakh. High volatility is flagged when the standard deviation of 20 observed close-to-close percentage changes is at least 3%. Missing measurements remain unavailable and fail any filter that requires them. Verified fundamentals are unavailable in the supplied data.
- **IPO Tracker** starts empty. Import a UTF-8 CSV with `name,open_date,close_date,listing_date,price_low,price_high,lot_size,source_url`. Use YYYY-MM-DD dates. Listing date and source can be blank. Source links must be HTTPS on NSE, BSE or SEBI domains. The URL check validates the domain, while the actual issue record remains user supplied. Status uses the date in India. Later imports update records with the same issue name and opening date.
- **Stock Forecast** requires 120 imported, nonzero-volume daily observations. Simple exponential smoothing with fixed `alpha=0.35` is evaluated at 5 and 20 observations ahead using a chronological 70/30 split and rolling origins. The comparison baseline carries forward the last close at each origin. Test error is mean absolute error in rupees. Ranges use the empirical 10th and 90th percentiles of the corresponding holdout residuals and do not guarantee future coverage. Supply quality history with corporate-action adjustments where appropriate. The one-day official dataset currently reports **Not enough historical data**.

Run `.\.venv\Scripts\python.exe -m pytest -q` for the transaction arithmetic, CSV validation, price coverage, research filters and forecast baseline checks.


## Full listing coverage release requirement

Data Coverage must report **Complete** for Official EOD before a full-universe release. Both exchanges need a complete official listing snapshot containing Mainboard and SME equities. The import operator confirms the original files are full official exports and checks the mapping against each exchange's definitions. The `--official-part` option reproduces the canonical CSV from the original files and mappings, validates both segments, and records their filenames against the imported snapshot. Re-running it on an identical legacy master adds provenance without creating duplicate listings. Plain canonical imports and Demo data cannot satisfy the release check.

For BSE, obtain the official **List of Securities equity listing-master export** covering active Mainboard and SME shares, or obtain official exports for each segment. Provide the security code, company name, trading symbol, ISIN, and enough official classification to identify equity shares and the segment. For a mixed export, map verified eligibility fields using `include` to retain equity shares and exclude ETFs, debt and derivatives. For an equity-only export, use `require` to validate the official eligibility fields. Repeat both the preparation command's `--part` and the import command's `--official-part` if BSE supplies separate files. Inspect the actual headers before creating the BSE mapping.

All Stocks uses the latest imported listing snapshots. It pages by ISIN and shows each exchange on a separate row, even when that row has no quote for the selected day. Any earlier close is marked with its actual date. Data Coverage counts listings with stored quotes on the selected date, including accepted zero-volume rows, separately from the size of the listing master. An unknown effective date stays unknown and the download date is shown separately.

**Current release status is Partial.** The official BSE Mainboard and SME equity listing master is missing. The staged BSE bhavcopy has no listing-master coverage. For 2026-12-04, NSE Mainboard had 2,629 of 2,641 listings with quotes and NSE SME had 453 of 583. The two supplied NSE master exports were downloaded 2026-12-05 IST and provide no verified effective date.

### Imported intraday traces

Use an authorized historical 1-minute or 5-minute regular-session OHLCV export. Atlas reads completed bar timestamps, for example `2026-12-04T09:20:00+05:30` or its UTC equivalent. Convert start-labeled timestamps to their completion times before importing. The CSV requires `exchange,timestamp,open,high,low,close,volume` and at least one of `symbol`, `instrument_id`, or `key`. Symbol and key must match the imported listing master for the date. Instrument IDs use BSE security codes or official NSE instrument IDs from the matching dated bhavcopy. If you supply multiple identifiers, they must agree.

From the Windows CMD project folder, run the importer and start Atlas after stopping the old server:

```cmd
.venv\Scripts\python.exe -m atlas.intraday_import "C:\path\to\NSE-intraday-2026-12-04.csv" --interval 5
.venv\Scripts\python.exe -m uvicorn atlas.api:app --host 127.0.0.1 --port 3000
```

Use `--interval 1` for a one-minute file. The importer adds a table to the existing real SQLite database as needed. A repeat import skips identical bars. An unknown listing, invalid row, conflicting duplicate, or mixed interval for the same listing and date rolls back that file. Keep the original bhavcopy under `data/raw/nse` or `data/raw/bse` and keep its daily quotes imported. Imported market returns use the official previous close matched to the original daily row. Listings with bars and an unavailable baseline are counted in bar coverage and can show their candles, while return traces and rankings require a verified baseline.

Market View offers **Daily stocks** and **Intraday** for imported data. The clock uses observed completion timestamps, and gaps break the trace and sparkline. All Stocks keeps its official daily quotes and editable pagination. A daily bhavcopy alone yields **No intraday data**.

### Daily history and the scheduled market clock

Save authorized final cash-equity UDiFF files in `data/raw/nse` or `data/raw/bse`, using their original filenames. The corresponding listing master must already be imported. The backfill uses the existing idempotent daily importer and reports missing local files for known scheduled days. It never downloads or synthesizes prices.

```cmd
.venv\Scripts\python.exe -m atlas.backfill NSE --through 2026-12-04
```

In Stock Detail, **Past 1 month** ends on the selected imported session and shows observed daily closes. Missing known sessions break the chart. Forecast projections remain in their own section.

The top-right badge reports scheduled cash-market hours in Asia/Kolkata. The bundled NSE 2026 holiday dates come from the NSE cash-market calendar. The 8 November special-session hours are unverified and marked Unknown. BSE is Unknown until its official schedule is supplied. To add a verified exchange schedule, use `data/calendars/NSE-2026.json` or `data/calendars/BSE-2026.json` with `source` (official HTTPS URL), `holidays` (date-to-name object), and `overrides` (date-to-window object). A window is `["HH:MM","HH:MM","HH:MM"]` for pre-open, open, and close, all in IST. Use `[]` for an announced closure and `null` for a date whose hours remain unverified. A local calendar takes precedence over the bundled schedule. [Official NSE trading holidays](https://betanseapi.nseindia.com/api/holiday-master?type=trading)

Imported Intraday provides **Full session** and **From 9:30 AM IST**. The 09:30 option changes the chart window. It displays the first completed observed price at or after 09:30 with its recorded completion timestamp, even when that timestamp is later. The marker, tooltip, and visible-window high and low use the same replay cutoff.

### Daily News and price alerts

The Atlas server checks imported quotes and the configured news file every 30 seconds,
including when the browser is closed. Keep the server running for background checks.
The notification bell and inbox provide in-app delivery. Atlas has no push provider
in this release. Alert targets, inbox settings, read receipts and a listing-ID copy
of the Imported watchlist are private to the browser profile identified by an
HTTP-only cookie. Keep using the same browser profile and URL. Clearing site
cookies loses access to that profile; portfolios and watchlists retain their
existing browser storage.

Use **Daily News** for the article list, and the bell to choose **All News**,
**My Watchlist only**, or **Off**. The optional digest releases the day's eligible
headlines into the inbox at 18:00 IST. News preferences leave price alerts enabled.

To connect authorized news, set `ATLAS_AUTHORIZED_NEWS_FILE` to a local UTF-8 JSON
file before starting Atlas. This is an operator-managed file input. Update it
with headlines from an exchange disclosure export or other source whose terms
permit this use. Write a complete JSON array and replace the file after writing.
Each row requires `title`, `source`, `url` (HTTPS original), and `published`
(ISO 8601 timestamp with offset). Optional `verified_listing_ids` must contain
verified Imported listing IDs from `/api/listings?dataset=real&q=...`.
Atlas ignores future items, deduplicates the original URL and repeated same-day
headlines, and retains the ingested metadata. Keep the feed file private to the
operator. Use only verified stock tags and permitted headline metadata.

In Windows CMD, for a configured file:

```cmd
set "ATLAS_AUTHORIZED_NEWS_FILE=C:\path\to\authorized-headlines.json"
.venv\Scripts\python.exe -m uvicorn atlas.api:app --host 127.0.0.1 --port 3000
```

With Official EOD alone, alerts are **Checked at close**, using the latest
published scheduled close and its imported quote. Missing quotes are never
filled from earlier sessions. Authorize and import completed intraday bars using
the existing intraday CSV importer. Intraday checks use completed bars from
the current exchange session, at most 15 minutes old. **Today only** additionally
requires fresh bars during a scheduled session and expires at that exchange's
IST close. Keep published exchange calendars current. A file importer alone
does not supply streaming prices. Alert creation shows the quote and requires an
acknowledgment if it already satisfies the target.

Daily News also checks the public [GDELT DOC ArticleList API](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/)
about every 30 minutes. The backend needs HTTPS access to
`api.gdeltproject.org`. Set `ATLAS_GDELT_ENABLED=0` to disable this connection;
the optional authorized local file remains available. Atlas shows GDELT's
index timestamp as **Indexed**, keeps the last successful headlines if the
provider is unreachable, and does not add the first GDELT batch to the inbox.
Company matching uses imported listing names and a small set of verified
aliases. Watchlist information stays on the Atlas server.

### Stock Detail research data

Stock Detail reads the existing reviewed disclosure catalog. For a repeatable
import, transcribe only data permitted by the issuer, exchange or provider and
run `python -m atlas.disclosures path/to/reviewed-bundle.json`. The existing
`companies` bundle accepts an optional `industry` from the reviewed profile,
and `shareholding` entries with `end`, `source` and `categories` (each with the
original `label` and a `percent`). Use exclusive categories as reported, without
stacking a category and its subtotal. Confirm the issuer's NSE/BSE listing key
and ISIN against the imported master.

Each statement is keyed by `end`, `period` and `basis`. Supply **period-only**
figures, including a true quarter for Quarterly, rather than cumulative YTD.
Use ₹ crore for monetary statement figures and ₹ per share for `eps` (reported
basic EPS). Supported additional fields include `assets`, `liabilities`,
`equity`, `ebit`, `capital_employed`, `investing_cash_flow`, and
`financing_cash_flow`. Use equity and profit on the same attribution basis for
ROE. Use a consistent reported definition of capital employed for ROCE. For
reported `roe_pct` and `roce_pct`, include the corresponding `roe_formula`
or `roce_formula` and the source page. Leave unsupported figures absent.
Additional document types include investor presentation, shareholding filing,
and exchange announcement. Each record requires a reviewed direct HTTPS
source, date, and reuse basis. Set a later verification date and include the
full issuer record when appending new periods to a previously imported issuer.

In Windows CMD:

```cmd
cd /d "%USERPROFILE%\stock-market-atlas"
.venv\Scripts\python.exe -m atlas.disclosures "C:\path\to\reviewed-company-bundle.json"
.venv\Scripts\python.exe -m uvicorn atlas.api:app --host 127.0.0.1 --port 3000
```

The catalog import writes a content-addressed JSON file under `data/disclosures`.
It keeps SQLite and browser-held portfolio and watchlist records in place.

### Automatic NSE and BSE EOD imports

Atlas's scheduled job is opt-in per exchange. It uses the same local SQLite
and the existing bhavcopy import paths. No credentials, calendar clocks,
provider permissions, or provider availability are inferred.

1. Create `data/auto-eod.json` in the same Atlas data directory that holds
   `real.sqlite3`. Add the entries for providers you are authorized to use.
   The values below are templates for the exchange final file names. Set
   `authorized` to `true` only after you have confirmed that your access
   permits automated downloads. Leave a venue out to keep it manual.

   ```json
   {
     "NSE": {
       "authorized": false,
       "url_template": "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{yyyymmdd}_F_0000.csv.zip",
       "start_from": "2026-12-07"
     },
     "BSE": {
       "authorized": false,
       "url_template": "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{yyyymmdd}_F_0000.CSV",
       "start_from": "2026-12-07"
     }
   }
   ```

   `start_from` is optional. Atlas remembers the initial start and checks
   up to the last 31 calendar days on subsequent runs. Older gaps can be
   filled manually. Confirm the URL with your provider before enabling it.

2. The packaged NSE calendar is in `atlas/calendars/NSE-2026.json`. For BSE,
   place a reviewed official cash-equity schedule at
   `data/calendars/BSE-2026.json`. Use the same `source` URL, `holidays`
   date-to-name object and `overrides` object structure used by NSE.
   A special-session override is `["pre-open","open","close"]` in IST.
   Explicit closed dates use `[]`. A `null` entry leaves a session unknown
   and Atlas safely skips it. Supply new calendar files as years change.
   NSE needs a listing master effective on the date. BSE can record observed
   quote coverage until an active listing master is available.

3. In Windows CMD from the Atlas folder:

   ```cmd
   powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File scripts\install-eod-task.ps1
   schtasks /Run /TN "Stock Market Atlas EOD"
   ```

   The task runs every 30 minutes under the current Windows user and at sign-in.
   The browser and Uvicorn may be closed. To run while signed out, open Task
   Scheduler → **Stock Market Atlas EOD** → **Properties** → **General**, choose
   **Run whether user is logged on or not**, and authenticate in Windows.
   Leave password storage enabled for network access. Atlas does not receive
   those credentials. The PC must be on and awake. Check
   `data/auto-eod.log` or the exchange status in Atlas. To test from CMD without
   registering a task, run `.venv\Scripts\python.exe -m atlas.auto_eod`.

Each invocation checks at most one due file per venue, starting 30 minutes after
the official session close. Each log entry records its IST timestamp, and each
run identifies the SQLite path. An unpublished file is
retried at the next eligible interval, up to eight attempts per date. HTTP
429/503 pauses that venue for at least the provider's Retry-After delay.
Importing the same published date again does not add quotes. For missed or
blocked files, use the existing `atlas.backfill` and `atlas.bse_archive`
manual workflows.

**Hosted operation while the PC is off.** Run the same
`python -m atlas.auto_eod` command every 30 minutes on an always-on host with
approved provider access and calendars. Give the worker and hosted Atlas API
the same persistent data volume and `ATLAS_DATA_DIR`. A Windows-only copy
needs a separate explicit data transfer or manual import to see hosted results.
Never have a remote worker write directly to the Windows SQLite over a network
drive.

### Windows Daily News background task

Run from the Atlas folder after updating:

```cmd
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File scripts\install-eod-task.ps1 -Job "Daily News"
schtasks /Query /TN "Stock Market Atlas Daily News" /V /FO LIST
```

The task checks every 15 minutes aligned to 09:30 IST, and on sign-in. The
database allows one successful GDELT refresh per IST schedule window and shares
cooldowns with the running app. A missed window catches up at the next check
with internet access. Fetch failures leave cached headlines in place. The same
signed-out settings described for EOD apply if your PC is awake but signed out.
Keep the existing GDELT configuration and use the same persistent
`ATLAS_DATA_DIR` for the app and both jobs. For a custom location, make
`ATLAS_DATA_DIR` persistent for the task's Windows account, not just in one CMD
window. Both logs identify the resolved Imported database path.

Check actual Task Scheduler execution and logs in CMD:

```cmd
schtasks /Query /TN "Stock Market Atlas EOD" /V /FO LIST
schtasks /Query /TN "Stock Market Atlas Daily News" /V /FO LIST
type data\auto-eod.log
type data\daily-news.log
```

Use the configured data directory for the log paths if it differs from
`data`. A successful scheduler exit or a check line alone does not establish
that the provider delivered new data. Look for the exchange/date import
result or successful refresh entry in the respective log.

### Combined workspace update

The combined Windows archive overlays application code, frontend assets and
task definitions. Keep the existing project and `ATLAS_DATA_DIR`. The archive
does not contain a database, credentials, or provider configuration. Existing
Windows tasks continue to call their existing runners. If the tasks are absent,
register them from this project folder:

```cmd
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File scripts\install-eod-task.ps1 -Job EOD
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File scripts\install-eod-task.ps1 -Job "Daily News"
```

EOD runs after the configured exchange's official close and evaluation now
also checks alerts after each background EOD run. The Daily News task checks
every 15 minutes, with a shared minimum GDELT interval of 30 minutes during
known exchange sessions and provider backoff. The PC must be awake, online,
and able to run its scheduled tasks. A closed browser does not prevent a run.

For unattended official downloads, supply the authorized final-file URLs and
reviewed calendars described above. Live intraday requires a separate authorized
provider with timestamped cash-equity data and permitted automated access.
The local intraday CSV importer can ingest authorized completed bars. This
release does not connect a live intraday provider or a new IPO source. Reviewed
IPO records are periodically reread and follow the current date in India.

The Terms & Risk and Privacy copy is for legal review before public launch.
