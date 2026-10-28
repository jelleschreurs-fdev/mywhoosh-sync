"""Instellingen uit .env-bestanden laden, zonder bestaande omgevingsvariabelen te overschrijven.

Volgorde (eerste wint): echte omgeving, ./.env (map waar je de tool start),
~/.mywhoosh-sync/.env.local (wat de app zelf bewaart).
"""
import os
from pathlib import Path

KEYS = ("MYWHOOSH_EMAIL", "MYWHOOSH_PASSWORD", "GARMIN_EMAIL", "GARMIN_PASSWORD",
        "GARMIN_PERSONAL_API_KEY", "M2G_DEVICE", "M2G_EVERY_HOURS", "M2G_AUTO_UPLOAD", "M2G_BIND",
        "M2G_ALLOWED_HOSTS", "M2G_PORT", "M2G_ENDPOINTS_URL", "M2G_MYWHOOSH_DIR")


def parse(path: Path) -> dict:
    out = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip().removeprefix("export ").strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        if k in KEYS and v:
            out[k] = v
    return out


def load(extra=()):
    """Laad .env-bestanden; geeft terug welke bestanden gelezen werden (zonder waarden)."""
    home = Path(os.environ.get("M2G_HOME", Path.home() / ".mywhoosh-sync"))
    files = [Path.cwd() / ".env", *map(Path, extra), home / ".env.local"]
    used = []
    for f in files:
        values = parse(f)
        if values:
            used.append(str(f))
        for k, v in values.items():
            os.environ.setdefault(k, v)
    return used
