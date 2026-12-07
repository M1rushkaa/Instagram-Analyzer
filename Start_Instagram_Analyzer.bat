@echo off
setlocal
cd /d "%~dp0"
if not exist "analyzer.py" (
    echo ERROR: Put this file in the same folder as analyzer.py.
    pause
    exit /b 1
)
where py >nul 2>nul
if errorlevel 1 (
    python analyzer.py
) else (
    py -3 analyzer.py
)
if errorlevel 1 (
    echo.
    echo Could not start Instagram Analyzer. Check the error above.
    echo Install Python 3.10 or newer and see HOW_TO_START.txt.
    pause
    exit /b 1
)
exit /b 0
