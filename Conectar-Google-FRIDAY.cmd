@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Ambiente Python da FRIDAY ausente.
    pause
    exit /b 1
)
echo.
echo ====================================================================
echo   FRIDAY - CONEXAO COM ECOSSISTEMA GOOGLE
echo   (Gmail, Calendar, Meet, Drive, Docs, Sheets, Slides, Tasks,
echo    Contacts e YouTube)
echo ====================================================================
echo.
echo Abrindo navegador para autorizacao OAuth 2.0 segura...
".venv\Scripts\python.exe" -X utf8 -c "from plugins._google_core import get_account_status; ok, info = get_account_status(interactive=True); print('\nSTATUS:', 'CONECTADO' if ok else 'FALHA'); print('CONTA:', info.get('email') or info.get('name') or '-'); print('DETALHE:', info.get('message'))"
echo.
pause
