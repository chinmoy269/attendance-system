"""Start or stop the optional Windows development PostgreSQL cluster."""
import secrets
import subprocess
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent / ".localpg"
BIN = ROOT / "node_modules/@embedded-postgres/windows-x64/native/bin"
DATA = ROOT / "data"
KEY = ROOT / "password"


def connection():
    return dict(host="127.0.0.1", port=55439, user="campus",
                password=KEY.read_text().strip(), dbname="attendance")


def main():
    ctl = [BIN / "pg_ctl.exe", "-D", DATA]
    if sys.argv[1:] == ["stop"]:
        subprocess.run([*ctl, "stop", "-m", "fast"], check=True)
        return
    if not (DATA / "PG_VERSION").exists():
        if not KEY.exists():
            KEY.write_text(secrets.token_urlsafe(40))
        subprocess.run([BIN / "initdb.exe", "-D", DATA, "-U", "campus",
                        "--pwfile=" + str(KEY), "--auth=scram-sha-256", "--locale=C",
                        "--encoding=UTF8"], check=True)
    if subprocess.run([*ctl, "status"], stdout=subprocess.DEVNULL).returncode:
        subprocess.run([*ctl, "-l", ROOT / "server.log", "-o",
                        "-h 127.0.0.1 -p 55439", "-w", "start"], check=True)
    with psycopg.connect(**(connection() | {"dbname": "postgres"}), autocommit=True) as db:
        if not db.execute("SELECT 1 FROM pg_database WHERE datname='attendance'").fetchone():
            db.execute("CREATE DATABASE attendance")
    print("Development PostgreSQL ready on 127.0.0.1 port 55439")


if __name__ == "__main__":
    main()
