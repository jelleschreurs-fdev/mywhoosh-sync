"""Auditlog: wie wat deed met de lokale server, zonder persoonsgegevens.

Elke regel is JSON met tijd, gebeurtenis en een paar technische velden (pad, status). Elke regel draagt de
hash van de vorige (`prev`) en zijn eigen hash (`h`): wie achteraf een regel wijzigt of weghaalt, breekt de
keten, en `verify()` wijst aan waar. Nooit inhoud van verzoeken, namen, hartslag of tokens loggen.
"""
import hashlib
import json
import threading
from datetime import datetime, timezone

from . import paths

LOCK = threading.Lock()
GENESIS = "0" * 64
ALLOWED = {"path", "status", "method", "reason", "version", "count", "app", "detail"}


def _file():
    return paths.HOME / "audit.log"


def _hash(prev, body):
    return hashlib.sha256((prev + body).encode()).hexdigest()


def _last_hash(f):
    try:
        with f.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 4096))
            tail = fh.read().decode(errors="ignore").strip().splitlines()
        return json.loads(tail[-1])["h"] if tail else GENESIS
    except (OSError, ValueError, KeyError, IndexError):
        return GENESIS


def record(event, **fields):
    """Eén gebeurtenis bijschrijven. Onbekende velden vallen weg, zodat er niets gevoeligs in sluipt."""
    data = {k: (str(v)[:200] if not isinstance(v, (int, float, bool)) else v) for k, v in fields.items() if k in ALLOWED}
    f = _file()
    with LOCK:
        try:
            paths.HOME.mkdir(parents=True, exist_ok=True)
            prev = _last_hash(f) if f.exists() else GENESIS
            entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": str(event)[:60], **data, "prev": prev}
            body = json.dumps(entry, sort_keys=True, separators=(",", ":"))
            entry["h"] = _hash(prev, body)
            with f.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n")
        except OSError:
            pass   # loggen mag de app nooit laten vallen


def verify():
    """Controleert de hele keten: {ok, count, broken_at (regelnummer of None), last}."""
    f = _file()
    if not f.exists():
        return {"ok": True, "count": 0, "broken_at": None, "last": None}
    prev, n, last = GENESIS, 0, None
    with f.open(encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            try:
                e = json.loads(line)
                h = e.pop("h")
                body = json.dumps(e, sort_keys=True, separators=(",", ":"))
                if e.get("prev") != prev or _hash(prev, body) != h:
                    return {"ok": False, "count": n, "broken_at": n, "last": last}
                prev, last = h, e.get("ts")
            except (ValueError, KeyError):
                return {"ok": False, "count": n, "broken_at": n, "last": last}
    return {"ok": True, "count": n, "broken_at": None, "last": last}
