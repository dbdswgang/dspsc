@echo off
REM Local manual / Task Scheduler entry point
REM Auto-detect a usable Python: PYTHON_BIN override > python3.11 > python3 > python
REM Note: Microsoft Store stubs print nothing for -c, so we validate by version output.
cd /d "%~dp0.."
set "PY="

if defined PYTHON_BIN (
    "%PYTHON_BIN%" -c "import sys; print(sys.version_info[0])" >nul 2>nul && set "PY=%PYTHON_BIN%"
)

for %%C in (python3.11 python3 python) do (
    if not defined PY (
        for /f "delims=" %%V in ('%%C -c "import sys; print(sys.version_info[0])" 2^>nul') do (
            if not defined PY set "PY=%%C"
        )
    )
)

if not defined PY (
    echo [ERROR] No usable Python found. Install Python 3.11 with "Add to PATH",
    echo         or set PYTHON_BIN to the full path of a python.exe
    exit /b 1
)

echo Using interpreter: %PY%
"%PY%" -c "import sys; print('Python ' + sys.version.split()[0])"
echo.
"%PY%" run_daily.py
exit /b %ERRORLEVEL%
