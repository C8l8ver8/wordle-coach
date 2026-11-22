@echo off
rem Double-click to start Wordle Coach. The first run installs what it needs (needs internet once).
rem Wordle Coach opens your web browser by itself when it is ready.
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 ( set PY=py ) else ( set PY=python )

if not exist ".venv\Scripts\python.exe" (
    %PY% -c "import sys; sys.exit(0 if sys.version_info.major * 100 + sys.version_info.minor >= 310 else 1)" >nul 2>nul
    if errorlevel 1 ( echo Wordle Coach needs Python 3.10 or newer, and it was not found. Install it from https://www.python.org/downloads/ and run this again. & pause & exit /b 1 )
    echo Setting up for the first time...
    %PY% -m venv .venv
    if errorlevel 1 ( echo Could not create the environment. Is Python installed? & pause & exit /b 1 )
)

rem Install whenever Flask or NumPy are missing. This also repairs a first run that was interrupted.
".venv\Scripts\python.exe" -c "import flask, numpy" >nul 2>nul
if errorlevel 1 (
    echo Installing what Wordle Coach needs. This needs internet and takes a minute...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Some optional packages failed, so trying just the essentials...
        ".venv\Scripts\python.exe" -m pip install flask numpy
        if errorlevel 1 ( echo Install failed. Check your internet connection and run this again. & pause & exit /b 1 )
    )
)

".venv\Scripts\python.exe" app.py
pause
