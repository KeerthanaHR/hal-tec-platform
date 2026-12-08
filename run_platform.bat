@echo off
cd /d "%~dp0"
echo Starting HAL TEC Unified Platform on http://127.0.0.1:8000 ...
".venv-local\Scripts\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
