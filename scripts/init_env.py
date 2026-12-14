"""Create local configuration without overwriting an existing Django secret."""
import secrets
from pathlib import Path

root = Path(__file__).resolve().parent.parent
path = root / ".env.local"
text = path.read_text() if path.exists() else (root / ".env.example").read_text()
lines = text.splitlines()
for index, line in enumerate(lines):
    key, separator, value = line.partition("=")
    if separator and key.strip() == "DJANGO_SECRET_KEY":
        if not value.strip().strip("\"'"):
            lines[index] = "DJANGO_SECRET_KEY=" + secrets.token_urlsafe(64)
        break
else:
    lines.append("DJANGO_SECRET_KEY=" + secrets.token_urlsafe(64))
path.write_text("\n".join(lines) + "\n")
path.chmod(0o600)
print("Ready: .env.local. Existing configuration and secrets were preserved.")
