"""Find likely secrets without printing their values. Use --staged for a Git hook."""
import argparse
import ast
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", ".venv", ".localpg", ".run", "staticfiles", "__pycache__", "node_modules"}
PATTERNS = {
    "private key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "GitHub token": re.compile(rb"(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"),
    "cloud access key": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "service token": re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{20,}"),
    "credential URL": re.compile(rb"(?:postgres(?:ql)?|mysql|redis)://[^\s/:]+:[^\s/@]+@", re.I),
    "literal credential": re.compile(
        rb"""(?im)^\s*(?:SECRET_KEY|DJANGO_SECRET_KEY|PGPASSWORD|PASSWORD|API_KEY|ACCESS_TOKEN)\s*[:=]\s*['"][^'"\r\n]{8,}['"]"""),
}


def private_path(path):
    parts = Path(path).parts
    name = Path(path).name.lower()
    return (any(p.lower() in SKIP for p in parts) or name.startswith(".env")
            or name.endswith((".pem", ".key", ".p12", ".pfx", ".sql", ".dump", ".backup",
                              ".sqlite3", ".db", ".csv", ".xlsx", ".log"))
            or path.replace("\\", "/") in {"Test-Roster.html", "Weekly-Routines.html"})


def inspect(path, data):
    for label, pattern in PATTERNS.items():
        for match in pattern.finditer(data):
            yield f"{path}:{data.count(bytes([10]), 0, match.start()) + 1}: {label}"
    if (path.endswith(".py") and not Path(path).name.startswith("test")
            and Path(path).name not in {"tests.py", "browser_check.py"}):
        try:
            tree = ast.parse(data)
        except (SyntaxError, ValueError, UnicodeError):
            return
        sensitive = {"password", "secret_key", "api_key", "access_token", "private_key", "pgpassword"}
        for node in ast.walk(tree):
            pairs = []
            if isinstance(node, ast.Call):
                pairs = [(kw.arg, kw.value) for kw in node.keywords]
            elif isinstance(node, ast.Assign):
                pairs = [(target.id, node.value) for target in node.targets if isinstance(target, ast.Name)]
            for name, value in pairs:
                if (name and name.lower() in sensitive and isinstance(value, ast.Constant)
                        and isinstance(value.value, str) and value.value):
                    yield f"{path}:{node.lineno}: hardcoded {name}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--tracked", action="store_true")
    args = parser.parse_args()
    os.chdir(ROOT)
    findings = []
    if args.staged or args.tracked:
        command = ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"] if args.staged else ["git", "ls-files", "-z"]
        paths = subprocess.check_output(command).decode("utf-8").split("\0")
        for path in filter(None, paths):
            if private_path(path):
                findings.append(f"{path}: private file tracked")
                continue
            data = subprocess.check_output(["git", "show", ":" + path])
            findings.extend(inspect(path, data))
    else:
        # Compare local secret files to source without displaying their contents.
        local_secrets = []
        for secret_file in (ROOT / ".env.local-key", ROOT / ".localpg" / "password"):
            if secret_file.is_file():
                value = secret_file.read_bytes().strip()
                if len(value) >= 8:
                    local_secrets.append(value)
        for directory, folders, files in os.walk(ROOT):
            folders[:] = [f for f in folders if f.lower() not in SKIP]
            for name in files:
                path = Path(directory, name).relative_to(ROOT).as_posix()
                if private_path(path):
                    continue
                file = ROOT / path
                if file.stat().st_size <= 2_000_000:
                    data = file.read_bytes()
                    findings.extend(inspect(path, data))
                    if any(value in data for value in local_secrets):
                        findings.append(f"{path}: contains a local secret")
    print("\n".join(findings) if findings else "No matching credential patterns found.")
    return int(bool(findings))


if __name__ == "__main__":
    sys.exit(main())
