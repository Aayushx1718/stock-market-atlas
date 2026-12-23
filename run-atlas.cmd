@echo off
setlocal
cd /d "%~dp0"
py -3.12 --version >nul 2>&1
if errorlevel 1 (
  echo Install Python 3.12 with the Windows Python launcher.
  exit /b 1
)
node -e "process.exit(Number(process.versions.node.split('.')[0]) >= 22 ? 0 : 1)" >nul 2>&1
if errorlevel 1 (
  echo Install Node.js 22 or newer, then reopen Command Prompt.
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 exit /b 1
)
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
call npm.cmd --prefix frontend ci
if errorlevel 1 exit /b 1
call npm.cmd --prefix frontend run build
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -m atlas.demo
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -m uvicorn atlas.api:app --host 127.0.0.1 --port 3000
exit /b %errorlevel%
