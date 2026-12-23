@echo off
cd /d "%~dp0"
if exist .localpg\enabled (
    .venv\Scripts\python.exe localdb.py || goto fail
)
.venv\Scripts\python.exe manage.py migrate || goto fail
.venv\Scripts\python.exe manage.py collectstatic --noinput || goto fail
where.exe node.exe >nul 2>&1 || goto basic
if not exist .localpg\enabled if not defined PGDATABASE goto basic
node.exe backend\config\local.cjs 8010
goto fail
:basic
set "PYTHONPATH=%CD%\backend"
echo Single-process mode. Use PostgreSQL and Node.js for classroom bursts.
.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8010 --threads=6 config.wsgi:application
:fail
pause
