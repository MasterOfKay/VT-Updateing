@echo off
cd /d "%~dp0"

rem Poetry is called through Python ("python -m poetry"), because the folder with the
rem "poetry" command is often not on PATH (for example with Python's install manager).

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.11 or newer from python.org and tick
    echo "Add python.exe to PATH", then run install.bat again.
    pause
    exit /b 1
)

python -m pip install --upgrade poetry
if errorlevel 1 goto :failed
python -m poetry config virtualenvs.in-project true
if errorlevel 1 goto :failed
python -m poetry install
if errorlevel 1 goto :failed

echo.
echo Done. Start the web UI with run_webui.bat
pause
exit /b 0

:failed
echo.
echo Installing failed - see the messages above.
pause
exit /b 1
