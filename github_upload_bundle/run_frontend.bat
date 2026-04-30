@echo off
setlocal

cd /d "%~dp0"
set "PORT=8000"
set "PY_CMD=py -3"

where py >nul 2>&1
if errorlevel 1 (
    set "PY_CMD=python"
)

echo Starting local server on port %PORT%...
start "SunburnFrontendServer" cmd /k "cd /d "%~dp0" && %PY_CMD% -m http.server %PORT%"

timeout /t 2 >nul
start "" "http://localhost:%PORT%/frontend/index.html"

echo Frontend opened in browser.
echo If the page does not load, check the server window for Python errors.

endlocal
