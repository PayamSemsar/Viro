@echo off
rem Viro launcher for Windows. Creates a local virtual environment on first run.
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto run

echo Creating virtual environment and installing dependencies (first run only)...
py -3 -m venv .venv 2>nul
if not exist ".venv\Scripts\python.exe" python -m venv .venv
if not exist ".venv\Scripts\python.exe" goto nopython

".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed

:run
".venv\Scripts\python.exe" run.py %*
exit /b %errorlevel%

:nopython
echo Python 3.11+ was not found.
echo Install Python from https://www.python.org/downloads/ and enable "Add python.exe to PATH".
pause
exit /b 1

:failed
echo Installing dependencies failed. Check your internet connection and try again.
pause
exit /b 1
