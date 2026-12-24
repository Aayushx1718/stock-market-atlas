@echo off
setlocal
cd /d "%~dp0.."
if not "%~1"=="" set "ATLAS_DATA_DIR=%~1"
if not defined ATLAS_DATA_DIR set "ATLAS_DATA_DIR=%CD%\data"
if not exist "%ATLAS_DATA_DIR%\real.sqlite3" exit /b 2
if not exist "%ATLAS_DATA_DIR%\live-bars.json" exit /b 2
"%CD%\.venv\Scripts\python.exe" -m atlas.live_bars
exit /b %ERRORLEVEL%
