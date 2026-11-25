@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m organizer gui
if errorlevel 1 pause
