@echo off
chcp 65001 >nul
title ICTU Admission Chatbot Demo (Local FastAPI Server)
echo ====================================================================
echo   ICTU ADMISSION CHATBOT DEMO — KHOI CHAY NHANH TREN MAY LOCAL
echo ====================================================================

cd /d "%~dp0"

set PY_CMD=python
where py >nul 2>nul && set PY_CMD=py

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao moi truong ao Python (.venv)...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [LOI] Khong tim thay Python 3.10+. Vui long cai Python tai https://python.org
        echo Hoac mo truc tiep file docs\index.html tren trinh duyet (khong can cai Python)!
        pause
        exit /b 1
    )
    echo [2/3] Dang cai dat thu vien tu requirements.txt...
    ".venv\Scripts\pip.exe" install -r requirements.txt
)

echo [3/3] Dang khoi dong may chu tai http://127.0.0.1:8000 ...
echo       Tai lieu API (Swagger): http://127.0.0.1:8000/docs
echo.
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8000"
".venv\Scripts\python.exe" main.py
pause
