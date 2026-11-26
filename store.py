"""
CacaoX - local SQLite store
===========================
Every workbook run is archived in one local SQLite file (default: data/cacaox.db,
git-ignored).  This gives the dashboard a memory that Excel exports do not have:

* imports        - one row per imported workbook (file name, SHA-256, size, as-of date).
                   The same file imported twice is detected and not stored again.
* sheet_rows     - every non-empty row of every sheet, as JSON, linked to its import.
                   Lets you rebuild any past day or audit what the ERP export said.
* kpi_snapshots  - the calculated KPIs per as-of date (one row per day, last run wins).
* material_snapshots - per-material stock / cover / status per as-of date.
* materials (view) - the latest material snapshot; what the dashboard's Database tab opens.
* saturation_history - shared / dedicated position saturation per date.  Readings from
                   the workbook history and from every run are merged here, so the trend
                   chart keeps growing even when the sheet history is trimmed.

Only the Python standard library is used (sqlite3).
"""
import datetime as dt
import hashlib
import json
import os
import sqlite3

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS imports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,              -- 'stock' | 'positions'
    file_name   TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    size_bytes  INTEGER NOT NULL,
    as_of       TEXT NOT NULL,              -- YYYY-MM-DD the data refers to
    imported_at TEXT NOT NULL,              -- ISO timestamp of the run
    UNIQUE (kind, sha256)
);
CREATE TABLE IF NOT EXISTS sheet_rows (
    import_id INTEGER NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
    sheet     TEXT NOT NULL,
    row_no    INTEGER NOT NULL,
    data      TEXT NOT NULL,                -- JSON array of cell values
    PRIMARY KEY (import_id, sheet, row_no)
);
CREATE TABLE IF NOT EXISTS kpi_snapshots (
    as_of       TEXT PRIMARY KEY,
    import_id   INTEGER REFERENCES imports(id) ON DELETE SET NULL,
    materials   INTEGER,
    total_kg    REAL,
    value       REAL,
    value_per_kg REAL,
    availability INTEGER,
    critical    INTEGER,
    overstocked INTEGER,
    transfer_kg REAL,
    payload     TEXT,                       -- full KPI/status JSON
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS material_snapshots (
    as_of     TEXT NOT NULL,
    material  TEXT NOT NULL,
    description TEXT,
    dc_kg     REAL,
    ext_kg    REAL,
    total_kg  REAL,
    weekly_demand REAL,
    weeks_cover REAL,
    status    TEXT,
    price     REAL,
    value     REAL,
    PRIMARY KEY (as_of, material)
);
CREATE TABLE IF NOT EXISTS saturation_history (
    date      TEXT PRIMARY KEY,
    shared    REAL,
    dedicated REAL,
    source    TEXT                          -- 'sheet' | 'run'
);
CREATE INDEX IF NOT EXISTS ix_material_snap ON material_snapshots(material, as_of);
DROP VIEW IF EXISTS materials;
CREATE VIEW materials AS
    SELECT material AS code, description, dc_kg, ext_kg, total_kg, weekly_demand,
           weeks_cover AS weeks, status, price, value, as_of
    FROM material_snapshots
    WHERE as_of = (SELECT MAX(as_of) FROM material_snapshots);
"""


def _jsonable(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, (int, float, str)) or v is None:
        return v
    return str(v)


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Store:
    def __init__(self, path):
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT OR REPLACE INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        self.db.commit()

    def close(self):
        self.db.close()

    # ---- raw workbook archive ---------------------------------------------
    def import_workbook(self, kind, path, as_of, sheets):
        """Archive a workbook.  `sheets` = {sheet name: iterable of row tuples}.
        Returns (import_id, is_new).  A file already stored (same SHA-256) is not re-inserted."""
        sha = file_sha256(path)
        row = self.db.execute("SELECT id FROM imports WHERE kind = ? AND sha256 = ?", (kind, sha)).fetchone()
        if row:
            return row[0], False
        with self.db:
            cur = self.db.execute(
                "INSERT INTO imports (kind, file_name, sha256, size_bytes, as_of, imported_at) VALUES (?,?,?,?,?,?)",
                (kind, os.path.basename(path), sha, os.path.getsize(path), as_of.isoformat(),
                 dt.datetime.now().isoformat(timespec="seconds")))
            import_id = cur.lastrowid
            for sheet, rows in sheets.items():
                self.db.executemany(
                    "INSERT INTO sheet_rows (import_id, sheet, row_no, data) VALUES (?,?,?,?)",
                    ((import_id, sheet, i, json.dumps([_jsonable(c) for c in r], ensure_ascii=False))
                     for i, r in enumerate(rows)
                     if r and any(c is not None for c in r)))
        return import_id, True

    def sheet_rows(self, import_id, sheet):
        """Rows of one archived sheet, as lists (same order as the workbook)."""
        cur = self.db.execute("SELECT data FROM sheet_rows WHERE import_id = ? AND sheet = ? ORDER BY row_no",
                              (import_id, sheet))
        return [json.loads(d) for (d,) in cur]

    # ---- calculated history -----------------------------------------------
    def save_snapshot(self, as_of, import_id, R):
        k = R["kpi"]
        day = as_of.isoformat()
        payload = dict(kpi=k, by_status=R["by_status"], capital=R["capital"])
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO kpi_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (day, import_id, k["materials"], k["total_stock"], k["value"], k["rkg"], k["availability"],
                 k["critical"], k["overstocked"], k["transfer"], json.dumps(payload, default=_jsonable),
                 dt.datetime.now().isoformat(timespec="seconds")))
            self.db.execute("DELETE FROM material_snapshots WHERE as_of = ?", (day,))
            self.db.executemany(
                "INSERT INTO material_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ((day, x["code"], x.get("desc"), x.get("dc"), x.get("ext"), x.get("total"), x.get("weekly"),
                  x.get("weeks"), x.get("status"), x.get("price"), x.get("value"))
                 for x in R.get("all", [])))

    def save_saturation(self, readings, source):
        """readings: iterable of (date, shared %, dedicated %).  Sheet readings never overwrite run readings."""
        with self.db:
            for d, sv, dv in readings:
                if d is None or sv is None or dv is None:
                    continue
                key = d.isoformat() if hasattr(d, "isoformat") else str(d)
                if source == "sheet":
                    self.db.execute("INSERT OR IGNORE INTO saturation_history VALUES (?,?,?,?)",
                                    (key, sv, dv, source))
                else:
                    self.db.execute("INSERT OR REPLACE INTO saturation_history VALUES (?,?,?,?)",
                                    (key, sv, dv, source))

    def saturation_trend(self, last_n):
        cur = self.db.execute("SELECT date, shared, dedicated FROM saturation_history ORDER BY date DESC LIMIT ?",
                              (last_n,))
        return [(dt.date.fromisoformat(d), s, de) for d, s, de in reversed(cur.fetchall())]

    def previous_kpi(self, as_of):
        """KPIs of the most recent stored day before `as_of` (None if there is none)."""
        row = self.db.execute("SELECT as_of, materials, total_kg, critical FROM kpi_snapshots "
                              "WHERE as_of < ? ORDER BY as_of DESC LIMIT 1", (as_of.isoformat(),)).fetchone()
        return dict(zip(("as_of", "materials", "total_kg", "critical"), row)) if row else None

    TABLE_INFO = [
        ("materials", "Latest snapshot: one row per active material with every KPI"),
        ("kpi_snapshots", "One row per day: the KPIs shown on the overview"),
        ("material_snapshots", "Stock, cover, status and value per material per day"),
        ("saturation_history", "Shared / dedicated position saturation per day"),
        ("imports", "Every workbook imported, with its SHA-256"),
        ("sheet_rows", "Every row of every imported sheet, as JSON"),
    ]

    def summary(self, history_n=30):
        """Metadata for the dashboard's Database tab (embedded in the page and served by serve_dashboard.py)."""
        q = self.db.execute
        tables = [dict(name=n, description=d, rows=q(f"SELECT COUNT(*) FROM {n}").fetchone()[0])
                  for n, d in self.TABLE_INFO]
        cols = ("id", "as_of", "created_at", "materials", "total_kg", "value", "availability", "critical", "overstocked")
        rows = q("SELECT k.rowid, k.as_of, k.updated_at, k.materials, k.total_kg, k.value, k.availability, "
                 "k.critical, k.overstocked FROM kpi_snapshots k ORDER BY k.as_of DESC LIMIT ?", (history_n,)).fetchall()
        history = [dict(zip(cols, r)) for r in rows]
        snap = dict(history[0]) if history else {}
        if snap:
            src = q("SELECT i.file_name FROM kpi_snapshots k JOIN imports i ON i.id = k.import_id WHERE k.as_of = ?",
                    (snap["as_of"],)).fetchone()
            snap["source_file"] = src[0] if src else None
        for h in history:
            h["created_at"] = (h["created_at"] or "").replace("T", " ")
        if snap.get("created_at"):
            snap["created_at"] = snap["created_at"].replace("T", " ")
        self.db.commit()
        return dict(engine="SQLite " + sqlite3.sqlite_version, filename=os.path.basename(self.path),
                    size_bytes=os.path.getsize(self.path),
                    generated_at=dt.datetime.now().isoformat(sep=" ", timespec="seconds"),
                    snapshot=snap, tables=tables, history=history, live=False)

    def stats(self):
        q = lambda s: self.db.execute(s).fetchone()[0]
        return dict(imports=q("SELECT COUNT(*) FROM imports"), rows=q("SELECT COUNT(*) FROM sheet_rows"),
                    days=q("SELECT COUNT(*) FROM kpi_snapshots"), saturation=q("SELECT COUNT(*) FROM saturation_history"))
