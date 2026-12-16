@echo off
setlocal
cd /d "%~dp0"
set "INDEX_MODE=local"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, cryptography, markdown, pydantic; assert pydantic.VERSION.startswith('2.')" >nul 2>nul
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt
  if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" app.py
if not errorlevel 1 exit /b 0
:fail
echo See the error above. See README.md for setup instructions.
pause
exit /b 1
