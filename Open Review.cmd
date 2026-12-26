@echo off
setlocal
cd /d "%~dp0" || exit /b 1
".venv\Scripts\python.exe" -m cricsheet_lakehouse.review
if errorlevel 1 (
  pause
  exit /b 1
)
start "" "data\social\review.html"
