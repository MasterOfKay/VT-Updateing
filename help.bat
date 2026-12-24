@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m vinetrimmer.vinetrimmer dl -h
) else (
    python -m poetry run vt dl -h
)
pause
