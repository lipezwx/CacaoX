"""
CacaoX - local dashboard server
===============================
Serves index.html and a small read-only API over the SQLite history, so the
dashboard's Database tab can browse tables and run SELECT queries live.

    python serve_dashboard.py            # http://127.0.0.1:8765
    python serve_dashboard.py --port 9000 --db data/cacaox.db

Only the standard library is used.  The database is opened read-only, only one
SELECT / WITH statement is accepted per query, and results are capped at 200 rows.
The server listens on 127.0.0.1 (this computer only) by default.
"""
import argparse
import json
import os
import re
import sqlite3
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import store

MAX_ROWS = 200
ROOT = os.path.dirname(os.path.abspath(__file__))
TABLES = {name for name, _ in store.Store.TABLE_INFO}


def connect_ro(path):
    uri = "file:" + os.path.abspath(path).replace("\\", "/") + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.execute("PRAGMA query_only = ON")
    return con


def run_select(path, sql, limit):
    sql = (sql or "").strip().rstrip(";").strip()
    if not re.match(r"(?is)^(select|with)\b", sql):
        raise ValueError("Only SELECT (or WITH ... SELECT) queries are allowed")
    if ";" in sql:
        raise ValueError("One statement per query")
    con = connect_ro(path)
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(max(1, min(int(limit or MAX_ROWS), MAX_ROWS)))
        return dict(ok=True, columns=cols, rows=[list(r) for r in rows])
    finally:
        con.close()


class Handler(SimpleHTTPRequestHandler):
    db_path = store_path = None

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def send_json(self, obj, code=200):
        body = json.dumps(obj, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def api_error(self, e, code=400):
        self.send_json(dict(ok=False, error=str(e)), code)

    def do_GET(self):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            if u.path.endswith((".db", ".db-wal", ".db-shm", ".xlsx", ".py")) or u.path.startswith("/data/"):
                return self.send_error(404)
            return super().do_GET()
        try:
            if u.path == "/api/summary":
                s = store.Store(self.db_path)
                try:
                    meta = s.summary()
                finally:
                    s.close()
                meta["live"] = True
                return self.send_json(meta)
            if u.path.startswith("/api/tables/"):
                name = unquote(u.path[len("/api/tables/"):])
                if name not in TABLES:
                    return self.api_error(f"Unknown table '{name}'", 404)
                limit = parse_qs(u.query).get("limit", [100])[0]
                return self.send_json(run_select(self.db_path, f"SELECT * FROM {name}", limit))
            return self.api_error("Not found", 404)
        except Exception as e:
            return self.api_error(e)

    def do_POST(self):
        if urlparse(self.path).path != "/api/query":
            return self.api_error("Not found", 404)
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 100_000)
            req = json.loads(self.rfile.read(n) or b"{}")
            return self.send_json(run_select(self.db_path, req.get("sql"), req.get("limit")))
        except Exception as e:
            return self.api_error(e)


def main():
    ap = argparse.ArgumentParser(description="Serve the CacaoX dashboard with a read-only SQLite API")
    ap.add_argument("--db", default=os.path.join(ROOT, "data", "cacaox.db"))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    if not os.path.isfile(a.db):
        raise SystemExit(f"Database not found: {a.db}\nRun  python update_dashboard.py  first.")
    Handler.db_path = a.db
    print(f"CacaoX on http://{a.host}:{a.port}  (database: {a.db}, read-only)  Ctrl+C to stop")
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
