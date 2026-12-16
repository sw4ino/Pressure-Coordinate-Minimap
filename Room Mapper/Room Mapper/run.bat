@echo off
title Room Mapper
cd /d "%~dp0"
if not exist main.py (
    echo Extract the whole zip first: right-click it, choose Extract All,
    echo then open run.bat in the extracted folder.
    pause
    exit /b 1
)
set "VENV=%USERPROFILE%\.venvs\room-mapper"
set PYTHONDONTWRITEBYTECODE=1
"%VENV%\Scripts\python.exe" -c "import PySide6, mss, cv2, winrt.windows.media.ocr" >nul 2>&1
if not errorlevel 1 goto start

set "CHECK=import sys; sys.exit(sys.version_info < (3, 10) or sys.maxsize < 2**32)"
set "PY=py -3"
%PY% -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto setup
set "PY=python"
%PY% -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto setup
echo Room Mapper needs 64-bit Python 3.10 or newer.
echo Install it from https://www.python.org/downloads/ then open run.bat again.
pause
exit /b 1

:setup
echo Setting up Room Mapper. This downloads a few hundred MB the first time.
%PY% -m venv "%VENV%"
"%VENV%\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Setup failed. See the message above.
    pause
    exit /b 1
)

:start
start "" "%VENV%\Scripts\pythonw.exe" main.py
