@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not defined ATLAS_DATA_DIR set "ATLAS_DATA_DIR=%CD%\data"
if not exist "%ATLAS_DATA_DIR%\real.sqlite3" (
  echo Check ATLAS_DATA_DIR. Existing Imported database not found.
  exit /b 2
)
".venv\Scripts\python.exe" -m uvicorn atlas.api:app --host 127.0.0.1 --port 3000
exit /b %errorlevel%
