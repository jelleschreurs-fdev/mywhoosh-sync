import os
import sys
from pathlib import Path

HOME = Path(os.environ.get("M2G_HOME", Path.home() / ".mywhoosh-sync"))
DB = HOME / "ledger.db"
ARCHIVE = HOME / "archive"      # ruwe kopie van elke MyWhoosh-rit (MyWhoosh overschrijft)
CLEAN = HOME / "clean"          # opgeschoonde versie die naar Garmin gaat
INBOX = HOME / "inbox"          # Strava-archief, downloads van mywhoosh.com
TO_UPLOAD = HOME / "to_upload"  # handmatige modus: zelf importeren in Garmin Connect
TOKENS = HOME / "garmin_tokens"
LOG = HOME / "sync.log"


def ensure_dirs():
    for p in (HOME, ARCHIVE, CLEAN, INBOX, TO_UPLOAD):
        p.mkdir(parents=True, exist_ok=True)


def mywhoosh_dir():
    """Map waar de MyWhoosh-app MyNewActivity-*.fit schrijft (logica uit MyWhoosh2Garmin)."""
    override = os.environ.get("M2G_MYWHOOSH_DIR")
    if override:
        p = Path(override)
        return p if p.is_dir() else None
    if sys.platform == "darwin":
        p = (Path.home() / "Library/Containers/com.whoosh.whooshgame/Data/Library/"
             "Application Support/Epic/MyWhoosh/Content/Data")
        return p if p.is_dir() else None
    if os.name == "nt":
        base = Path.home() / "AppData/Local/Packages"
        for d in base.glob("MyWhooshTechnologyService.*"):
            p = d / "LocalCache/Local/MyWhoosh/Content/Data"
            if p.is_dir():
                return p
    return None


def device_setting():
    """Toestel om in de FIT te zetten (bv. edge1040), uit M2G_DEVICE of ~/.mywhoosh-sync/device."""
    v = os.environ.get("M2G_DEVICE")
    if v is None and (HOME / "device").exists():
        v = (HOME / "device").read_text().strip()
    v = (v or "").strip().lower().replace(" ", "").replace("_", "").replace("-", "") or None
    from .fitio import DEVICES
    return v if v in DEVICES else (f"onbekend:{v}" if v else None)
