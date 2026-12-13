"""Local app preferences, activity and task history."""
from contextlib import closing
from datetime import datetime
import json
import sqlite3


class Store:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise RuntimeError("This database requires a newer version of Shadow Android Controller")
            if version == 0:
                db.executescript("""
                    BEGIN;
                    CREATE TABLE IF NOT EXISTS preferences (name TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS history (
                        id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, category TEXT NOT NULL,
                        device TEXT NOT NULL, operation TEXT NOT NULL, status TEXT NOT NULL,
                        duration REAL NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS workflows (name TEXT PRIMARY KEY, steps TEXT NOT NULL);
                    PRAGMA user_version=1;
                    COMMIT;
                """)

    def settings(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {key: json.loads(value) for key, value in db.execute("SELECT name,value FROM preferences")}

    def save(self, settings):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT OR REPLACE INTO preferences VALUES (?,?)",
                           ((key, json.dumps(value)) for key, value in settings.items()))

    def record(self, category, device, name, status, duration):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO history(timestamp,category,device,operation,status,duration) VALUES (?,?,?,?,?,?)",
                       (datetime.now().isoformat(timespec="seconds"), category, device, name, status, duration))
            db.execute("DELETE FROM history WHERE id < (SELECT max(id)-5000 FROM history)")

    def history(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT timestamp,category,device,operation,status,duration FROM history ORDER BY id DESC").fetchall()

    def clear_history(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM history")

    def workflows(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {name: json.loads(steps) for name, steps in db.execute("SELECT name,steps FROM workflows ORDER BY name")}

    def save_workflow(self, name, steps):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO workflows VALUES (?,?)", (name, json.dumps(steps)))

    def delete_workflow(self, name):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM workflows WHERE name=?", (name,))
