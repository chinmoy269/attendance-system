# Campus Attendance

## About

Campus Attendance is a Django portal for managing departments, faculty, students,
class routines and attendance. Faculty generate rotating classroom QR codes.
Students verify their registered passkeys to submit attendance.

### Features

- Department and section filters for students, routines and reports
- Faculty approval, department head assignment and role based access
- Rotating QR codes, passkey enrollment and duplicate check-in prevention
- Attendance history, corrections and CSV/Excel roster import
- Excel and PDF reports, activity logs and institution settings
- Responsive templates, privacy and terms pages

### Requirements

| Component | Requirement |
| --- | --- |
| Python | 3.13 and pip |
| Database | SQLite for local development, PostgreSQL for production |
| Browser | A current browser with WebAuthn support for passkeys |
| HTTPS | A trusted, stable hostname for phone passkey registration and check-in |
| Node.js | Optional for the Windows multiworker launcher and npm based local PostgreSQL setup |
| Docker | Optional Docker Compose installation for the supplied deployment configuration |

Python packages are pinned in [requirements.txt](requirements.txt). Install them
inside a virtual environment using the commands below.

### Configuration

| Variable | Purpose |
| --- | --- |
| `DJANGO_SECRET_KEY` | Private Django secret for production |
| `DJANGO_DEBUG` | Set to `0` in production |
| `DJANGO_ALLOWED_HOSTS` | Comma separated hostnames accepted by Django |
| `QR_BASE_URL` | Optional HTTPS origin used in attendance QR links |
| `PGDATABASE`, `PGUSER`, `PGPASSWORD` | PostgreSQL connection settings |
| `PGHOST`, `PGPORT` | PostgreSQL host and port |
| `CAMPUS_DOMAIN` | Public hostname for the Docker Compose and Caddy configuration |
| `ATTENDANCE_BACKUP_KEY` | Private Fernet key for encrypted snapshots |
| `TRUST_TLS_PROXY` | Set to `1` only behind a trusted TLS proxy |

Keep credentials in a private environment configuration. Never commit keys,
student records, database files or backups.


## Project structure

```text
backend/
  college/        Django models, views, forms and migrations
  config/         Django settings, routing and server processes
frontend/
  templates/      Django HTML templates
  static/         CSS, JavaScript and images
tools/            Project maintenance tools
manage.py         Django command entry point
```

The root also contains the Windows launchers, dependency list and deployment files.
Local databases, keys and generated assets remain outside the source folders.

## Local setup

Install Python 3.13, then run these commands in the project directory.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py setup_admin
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8010
```

Open http://127.0.0.1:8010/login/. Pair the administrator authenticator during setup.
Add departments, courses, sections and students from the portal. Faculty can
register and an administrator can approve them. The development database is
SQLite by default. See Development for optional local PostgreSQL setup.

For passkeys on phones, use a stable trusted HTTPS hostname configured in
`DJANGO_ALLOWED_HOSTS` and `QR_BASE_URL`. Issue each student an enrollment
code from Students after verifying their identity. Keep keys and databases private.

## Portal settings

Admins can publish a phone number and email address through **Settings**. Blank fields keep the corresponding footer links hidden. Staff can use the menu on small screens to reach the same sections as on desktop.

## Permissions and terms

The sign-in, registration, roster, correction and attendance screens ask for permission when collecting details. Student check-in uses a registered passkey. No student location is requested.

Open **Privacy Policy → Permission choices on this browser** to review or clear the last checkbox choices. The portal uses signed, HTTP-only cookies lasting 30 days. A saved choice never replaces a fresh confirmation or grants browser location access. Clearing these cookies does not delete attendance or change account acceptance.

New faculty accept the terms at registration. Initial administrator setup asks for an explicit YES in the console. Existing faculty without a current record review the terms on their next sign-in. Administrators can accept during sign-in. If confirmation is still needed after the authenticator code is verified, the sign-in screen asks once without requesting another code. The portal then opens the originally requested page or the dashboard. Staff can see their own acceptance on the Terms and Conditions page. Administrators can also see the read-only acceptance fields in a faculty member’s record. When revising the terms, update TERMS_VERSION in backend/config/settings.py so the next sign-in asks for the new version.

## Finding a section

Open Students to search all active students by name or ID, or combine the search with department, course, batch, semester and section. Staff have read access. Admins and the relevant department head can edit or archive records. Select a section letter to open its weekly timetable.

Routine shows one section at a time. Use Previous and Next to browse matching groups or select a specific section. On phones, the timetable stacks by day and each period shows its time. Admins and heads can select an empty period to create an assignment or edit an existing entry. History and Reports use the same academic filters and retain the attendance access limits for each staff role.

## Taking attendance

Students need a registered passkey. In **Students**, an administrator selects **Issue passkey code** after checking the student's identity in person. Give the code privately to that student. It expires in 15 minutes and is usable once. Registering a new passkey replaces the previous one.

The student opens **Register a passkey** from the sign-in page, enters the code, accepts the terms and completes the device prompt. Use the same HTTPS site for registration and attendance. Passkeys are bound to the site hostname.

Faculty opens **Create attendance QR**, selects the class, subject and period, and generates the QR. Students scan it, enter their ID and verify their registered passkey. The portal then records attendance against the verified student. Student location is not requested.

The QR rotates every 90 seconds by default. Each scan opens a form for 60 seconds by default. Pause invalidates existing forms. Close attendance to finalize absences. Corrections and reports remain available.

Phones require a trusted HTTPS address reachable from the network. A localhost address only works on the computer itself. Set `QR_BASE_URL` to the shared HTTPS origin if staff use a different address. Set `DJANGO_ALLOWED_HOSTS` to include the hostname and configure HTTPS and the trusted proxy settings as appropriate. This setting alone does not create an HTTPS endpoint.

Passkeys verify control of the registered credential. A shared device, shared PIN or synced passkey can still allow another person to check in. Enrollment identity checks remain important.

## Development

The current Windows workspace uses project-local PostgreSQL 17 on 127.0.0.1 port 55439. The files under .localpg and the old SQLite database are ignored by Git. Keep .env.local-key safe because it protects authenticator keys. PostgreSQL runs until shutdown or until stopped with the following command after stopping the web server.

```powershell
.\.venv\Scripts\python.exe localdb.py stop
```

For a new Windows checkout use Python 3.13 and npm. Run the following from the project directory.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd install --prefix .localpg --ignore-scripts --no-audit --no-fund "@embedded-postgres/windows-x64@17.12.0-beta.19"
.\.venv\Scripts\python.exe localdb.py
New-Item -ItemType File .localpg/enabled
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed --batch 2026
```

LOCAL_POSTGRES=0 selects the separate SQLite development database when PGDATABASE is unset. Data is never synchronized between the two.

## Deployment and backups

The supplied Docker Compose configuration is a deployment candidate. It has not been run on this host. Use a dedicated server with public DNS, ports 80 and 443, and Docker Compose. Only Caddy should be publicly reachable. Waitress trusts forwarded headers from the internal network, so keep the app port private. Set CAMPUS_DOMAIN to the hostname, plus PGPASSWORD, DJANGO_SECRET_KEY and ATTENDANCE_BACKUP_KEY through a private environment file. Use independent random values. Generate the last value with cryptography.fernet.Fernet.generate_key(). Keep both keys in a separate secure recovery store.

```sh
docker compose up -d --build --wait
docker compose exec app python manage.py check --deploy
docker compose exec app python manage.py seed --batch 2026
docker compose exec app python manage.py setup_admin
docker compose exec backups python manage.py snapshot
```

The backup service takes an encrypted application snapshot daily after 02:00 IST, excluding session cookies and classroom coordinates. Copy snapshots off the server, monitor the job and set a retention policy. No files are automatically pruned. Local development does not run the worker automatically. For recovery, migrate a clean database using the original Django secret, skip seeding, and run **python manage.py snapshot --restore PATH** with the original backup key. Close any interrupted sessions. Check accounts, totals, exports and authenticator login before switching traffic. Application snapshots complement database-level backups.

Before a public pilot, review HSTS subdomain and preload settings with the domain owner, check font coverage in PDF exports, configure monitoring and off-site recovery, and verify physical camera scanning and passkey enrollment. The current rate limiter uses process-local memory. Use a shared limiter before deploying multiple application instances.
