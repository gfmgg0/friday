@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Ambiente Python da FRIDAY ausente. Veja as instrucoes em readme.md.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -X utf8 "%~dp0main.py"
if errorlevel 1 (
    pause
    exit /b 1
)
