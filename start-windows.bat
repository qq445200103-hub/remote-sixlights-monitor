@echo off
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
  python -X utf8 server.py
) else (
  py -3 -X utf8 server.py
)
if errorlevel 1 pause
