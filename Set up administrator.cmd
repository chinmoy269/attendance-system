@echo off
cd /d "%~dp0"
if exist .localpg\enabled (
    .venv\Scripts\python.exe localdb.py || goto fail
)
.venv\Scripts\python.exe manage.py setup_admin
:fail
pause
