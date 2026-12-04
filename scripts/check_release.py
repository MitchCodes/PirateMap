"""Inspect publishable Git files, not ignored live configuration or build output."""
from pathlib import Path
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
result = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                        cwd=root, capture_output=True, check=True)
names = sorted(set(result.stdout.decode().split("\0")) - {""})
blocked_names = {".env", "config.yaml", "auth.json", "access-token", "verification.json", "deploy.py", "fetch_artifacts.py"}
patterns = {
    "credential-looking value": re.compile(r"(?:sk-or-v1-|ghp_|github_pat_)[A-Za-z0-9_\-]{20,}"),
    "private IPv4 address": re.compile(r"\b(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3})\b"),
    "absolute user home": re.compile(r"(?:/" + r"home/[^/\s'\"]+|[A-Z]:[\\/]Users[\\/][^\\/\s'\"]+)", re.I),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
}
issues = []
for name in names:
    path = root / name
    if not path.is_file():
        continue
    if path.name in blocked_names or path.suffix in (".pem", ".key", ".sqlite3", ".db", ".log"):
        issues.append((name, "private/runtime file"))
    text = path.read_text(encoding="utf-8", errors="replace")
    for description, pattern in patterns.items():
        if pattern.search(text):
            issues.append((name, description))
for name, description in issues:
    print(f"FAIL {name}: {description}")  # Never print the suspected secret itself.
if issues:
    sys.exit(1)
print(f"Checked {len(names)} publishable files; no configured privacy patterns found.")
