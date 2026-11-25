@echo off
rem Example dry-run scan. Edit the folder path first.
set /p FOLDER=Folder to scan: 
python -m organizer scan "%FOLDER%" --output "plans\scan-plan.json"
pause
