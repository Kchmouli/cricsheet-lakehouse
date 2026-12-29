@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist "data\fixture-week.json" (
  ".venv\Scripts\python.exe" -m cricsheet_lakehouse.review --check --ideas "data\fixture-week.json"
) else (
  ".venv\Scripts\python.exe" -m cricsheet_lakehouse.review --check
)
if errorlevel 1 (
  pause
  exit /b 1
)
start "" "data\social\review.html"
