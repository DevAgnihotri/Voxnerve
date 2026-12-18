@echo off
setlocal EnableExtensions

cd /d "%~dp0"

echo.
echo   VoxNerve - starting local dev stack
echo   -----------------------------------
echo.

REM Pick Python (prefer project venv)
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

REM Frontend reads this (defaults to http://localhost:8003 if unset)
set "VITE_API_URL=http://localhost:8003"

where npm >nul 2>nul
if errorlevel 1 (
  echo [ERROR] npm was not found. Install Node.js, then run this again.
  pause
  exit /b 1
)

echo [1/3] Starting API on http://127.0.0.1:8003 ...
start "VoxNerve API" cmd /k "cd /d ""%~dp0"" && ""%PY%"" -m uvicorn backend.api:app --host 127.0.0.1 --port 8003"

echo [2/3] Starting frontend on http://localhost:5177 ...
if exist "frontend\node_modules\" (
  start "VoxNerve UI" cmd /k "cd /d ""%~dp0frontend"" && set ""VITE_API_URL=%VITE_API_URL%"" && npm run dev"
) else (
  start "VoxNerve UI" cmd /k "cd /d ""%~dp0frontend"" && set ""VITE_API_URL=%VITE_API_URL%"" && npm install && npm run dev"
)

echo [3/3] Opening browser...
timeout /t 4 /nobreak >nul
start "" "http://localhost:5177"

echo.
echo   API:  http://127.0.0.1:8003   (docs: http://127.0.0.1:8003/docs)
echo   UI:   http://localhost:5177
echo.
echo   Two windows were opened (API + UI). Close them to stop VoxNerve.
echo.
pause
