@echo off
cd /d "%~dp0"
if not exist .venv (
    echo Creating virtual environment...
    python -m venv .venv || goto :err
)
.venv\Scripts\python.exe -m pip install --upgrade pip -q
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto :err
if not exist .env copy .env.example .env >nul
echo.
echo Done. Now open .env, paste your GROQ_API_KEY, then run check.bat
pause
exit /b 0
:err
echo Setup failed.
pause
exit /b 1
