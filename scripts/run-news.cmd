@echo off
setlocal
cd /d "%~dp0.."
if not defined ATLAS_DATA_DIR set "ATLAS_DATA_DIR=%CD%\data"
if not exist "%ATLAS_DATA_DIR%" mkdir "%ATLAS_DATA_DIR%"
"%CD%\.venv\Scripts\python.exe" -m atlas.news_job >> "%ATLAS_DATA_DIR%\daily-news.log" 2>&1
exit /b %ERRORLEVEL%
