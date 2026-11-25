@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m organizer web
if errorlevel 1 pause
