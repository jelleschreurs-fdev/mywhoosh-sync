"""Ledger: per rit (sleutel = starttijd UTC) wat er al mee gebeurd is."""
import sqlite3
from datetime import datetime

from . import paths

# Statussen die betekenen: niet opnieuw uploaden.
DONE = {"uploaded", "duplicate", "in_garmin", "garmin_device", "ignored"}


class Ledger:
    def __init__(self, db=None):
        paths.ensure_dirs()
        self.c = sqlite3.connect(db or paths.DB, check_same_thread=False)
        self.c.execute("""CREATE TABLE IF NOT EXISTS rides(
            key TEXT PRIMARY KEY, source TEXT, status TEXT,
            garmin_id TEXT, detail TEXT, updated TEXT)""")
        self.c.commit()

    def get(self, key):
        r = self.c.execute("SELECT status, garmin_id, detail, updated FROM rides WHERE key=?",
                           (key,)).fetchone()
        return dict(zip(("status", "garmin_id", "detail", "updated"), r, strict=False)) if r else None

    def set(self, key, status, source=None, garmin_id=None, detail=None):
        self.c.execute("INSERT OR REPLACE INTO rides VALUES(?,?,?,?,?,?)",
                       (key, str(source or ""), status, garmin_id, detail,
                        datetime.now().isoformat(timespec="seconds")))
        self.c.commit()

    def forget(self, key):
        self.c.execute("DELETE FROM rides WHERE key=?", (key,))
        self.c.commit()

    def all(self):
        cols = ("key", "source", "status", "garmin_id", "detail", "updated")
        return [dict(zip(cols, r, strict=False)) for r in
                self.c.execute("SELECT * FROM rides ORDER BY key DESC")]
