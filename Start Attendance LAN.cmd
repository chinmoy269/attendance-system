@echo off
cd /d "%~dp0"
if exist .localpg\enabled (
    .venv\Scripts\python.exe localdb.py || goto fail
)
.venv\Scripts\python.exe manage.py migrate || goto fail
.venv\Scripts\python.exe manage.py collectstatic --noinput || goto fail
.venv\Scripts\python.exe lan_server.py %*
if errorlevel 1 goto fail
exit /b
:fail
pause
