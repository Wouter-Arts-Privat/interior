@echo off
cd /d "%~dp0"
echo === Interieur Render setup ===
if not exist .venv (
    echo Python omgeving maken...
    py -3.12 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python.exe -m pip install --upgrade pip >nul
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto :fout
.venv\Scripts\python.exe -u setup_interieur.py || goto :fout
echo.
echo Setup klaar. Start de app met start.bat
pause
exit /b 0
:fout
echo.
echo Er ging iets mis. Start setup.bat opnieuw (downloads worden hervat).
pause
exit /b 1
