@echo off
rem Run by the HubNightly service. The result is in last-check.json, not in the exit code.
cd /d "%~dp0.."
.venv\Scripts\python.exe manage.py purge
.venv\Scripts\python.exe manage.py check_hub --save
exit /b 0
