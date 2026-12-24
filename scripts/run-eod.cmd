@echo off
setlocal
cd /d "%~dp0.."
if not "%~1"=="" set "ATLAS_DATA_DIR=%~1"
set "PYTHONUTF8=1"
if not defined ATLAS_DATA_DIR set "ATLAS_DATA_DIR=%CD%\data"
if not exist "%ATLAS_DATA_DIR%\real.sqlite3" exit /b 2
"%CD%\.venv\Scripts\python.exe" -m atlas.auto_eod >> "%ATLAS_DATA_DIR%\auto-eod.log" 2>&1
exit /b %ERRORLEVEL%
