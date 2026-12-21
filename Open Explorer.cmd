@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  echo Set up the project environment first. See README.md.
  pause
  exit /b 1
)
if not exist "data\analytics.sqlite" (
  echo Build the catalog first. See API.md.
  pause
  exit /b 1
)
echo Keep this window open while using Cricket Explorer. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -m cricsheet_lakehouse.api --open --port 0
if errorlevel 1 pause
