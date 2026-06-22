@echo off
echo ============================================================
echo  Kaggle Manager — Starting Server
echo ============================================================
echo.

cd /d "%~dp0backend"

:: Check Python is available
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found. Please install Python 3.10+.
    pause
    exit /b 1
)

:: Install dependencies if needed
echo [1/2] Installing dependencies...
pip install -q -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

:: Start server
echo [2/2] Starting Flask server on http://localhost:5000
echo.
echo  Open your browser and go to: http://localhost:5000
echo  Press Ctrl+C to stop.
echo.
python app.py

pause
