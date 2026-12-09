#!/usr/bin/env python3
"""Samkørsel – simpel ugeplan for samkørsel. Kun Python-standardbibliotek + SQLite."""
import json
import os
import re
import sqlite3
import traceback
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "samkorsel.db"
STATIC = Path(__file__).parent / "static"
PORT = int(os.environ.get("PORT", "8080"))
WEEK_RE = re.compile(r"^\d{4}-W(0[1-9]|[1-4]\d|5[0-3])$")
DIRS = ("aflever", "hent")

SCHEMA = """
CREATE TABLE IF NOT EXISTS children (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS cars (
    id       INTEGER PRIMARY KEY,
    week     TEXT NOT NULL,
    day      INTEGER NOT NULL CHECK (day BETWEEN 0 AND 4),
    dir      TEXT NOT NULL CHECK (dir IN ('aflever','hent')),
    child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
    seats    INTEGER NOT NULL CHECK (seats BETWEEN 1 AND 8),
    note     TEXT NOT NULL DEFAULT '',
    UNIQUE (week, day, dir, child_id)
);
CREATE TABLE IF NOT EXISTS riders (
    car_id   INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE,
    child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
    PRIMARY KEY (car_id, child_id)
);
"""


class ApiError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg


def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with closing(db()) as conn, conn:
        conn.executescript(SCHEMA)


def as_int(v, label, lo, hi):
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ApiError(400, f"{label} er ugyldig")
    if not lo <= n <= hi:
        raise ApiError(400, f"{label} skal være mellem {lo} og {hi}")
    return n


def child_or_404(conn, cid):
    row = conn.execute("SELECT * FROM children WHERE id=?", (cid,)).fetchone()
    if not row:
        raise ApiError(404, "Barnet findes ikke")
    return row


def children_list(conn):
    return [dict(r) for r in conn.execute("SELECT id, name FROM children ORDER BY name COLLATE NOCASE")]


# ---------- routes ----------
def r_children(conn, body):
    return children_list(conn)


def r_add_children(conn, body):
    raw = body.get("names", body.get("name", ""))
    names = [n.strip() for n in re.split(r"[,\n;]", str(raw)) if n.strip()]
    if not names:
        raise ApiError(400, "Skriv mindst ét navn")
    for n in names:
        if len(n) > 40:
            raise ApiError(400, "Navnet er for langt")
        conn.execute("INSERT OR IGNORE INTO children(name) VALUES (?)", (n,))
    return children_list(conn)


def r_del_child(conn, body, cid):
    conn.execute("DELETE FROM children WHERE id=?", (int(cid),))
    return {"ok": True}


def r_week(conn, body, week):
    if not WEEK_RE.match(week):
        raise ApiError(400, "Ugyldig uge")
    cars = []
    for c in conn.execute("SELECT * FROM cars WHERE week=? ORDER BY id", (week,)):
        d = dict(c)
        d["riders"] = [r["child_id"] for r in conn.execute(
            "SELECT child_id FROM riders WHERE car_id=? ORDER BY rowid", (c["id"],))]
        cars.append(d)
    return {"week": week, "children": children_list(conn), "cars": cars}


def r_upsert_car(conn, body):
    week = str(body.get("week", ""))
    if not WEEK_RE.match(week):
        raise ApiError(400, "Ugyldig uge")
    day = as_int(body.get("day"), "Dag", 0, 4)
    direction = body.get("dir")
    if direction not in DIRS:
        raise ApiError(400, "Ugyldig retning")
    child = child_or_404(conn, as_int(body.get("child_id"), "Barn", 1, 10**9))
    seats = as_int(body.get("seats"), "Antal pladser", 1, 8)
    note = str(body.get("note", "")).strip()[:200]
    existing = conn.execute(
        "SELECT id FROM cars WHERE week=? AND day=? AND dir=? AND child_id=?",
        (week, day, direction, child["id"])).fetchone()
    if existing:
        n = conn.execute("SELECT COUNT(*) FROM riders WHERE car_id=?", (existing["id"],)).fetchone()[0]
        if seats < n:
            raise ApiError(400, f"Der er allerede {n} med i bilen")
        conn.execute("UPDATE cars SET seats=?, note=? WHERE id=?", (seats, note, existing["id"]))
        return {"id": existing["id"]}
    # Hvis barnet sad på en anden bil samme dag/retning, bliver det nu selv chauffør
    conn.execute(
        "DELETE FROM riders WHERE child_id=? AND car_id IN "
        "(SELECT id FROM cars WHERE week=? AND day=? AND dir=?)",
        (child["id"], week, day, direction))
    cur = conn.execute(
        "INSERT INTO cars(week, day, dir, child_id, seats, note) VALUES (?,?,?,?,?,?)",
        (week, day, direction, child["id"], seats, note))
    return {"id": cur.lastrowid}


def r_del_car(conn, body, car_id):
    conn.execute("DELETE FROM cars WHERE id=?", (int(car_id),))
    return {"ok": True}


def r_add_rider(conn, body, car_id):
    car = conn.execute("SELECT * FROM cars WHERE id=?", (int(car_id),)).fetchone()
    if not car:
        raise ApiError(404, "Bilen findes ikke")
    child = child_or_404(conn, as_int(body.get("child_id"), "Barn", 1, 10**9))
    if conn.execute(
        "SELECT 1 FROM cars WHERE week=? AND day=? AND dir=? AND child_id=?",
        (car["week"], car["day"], car["dir"], child["id"])).fetchone():
        raise ApiError(400, f"{child['name']} kører selv den dag")
    already = conn.execute(
        "SELECT 1 FROM riders WHERE car_id=? AND child_id=?", (car["id"], child["id"])).fetchone()
    if not already:
        n = conn.execute("SELECT COUNT(*) FROM riders WHERE car_id=?", (car["id"],)).fetchone()[0]
        if n >= car["seats"]:
            raise ApiError(400, "Bilen er fuld")
        conn.execute(
            "DELETE FROM riders WHERE child_id=? AND car_id IN "
            "(SELECT id FROM cars WHERE week=? AND day=? AND dir=?)",
            (child["id"], car["week"], car["day"], car["dir"]))
        conn.execute("INSERT INTO riders(car_id, child_id) VALUES (?,?)", (car["id"], child["id"]))
    return {"ok": True}


def r_del_rider(conn, body, car_id, child_id):
    conn.execute("DELETE FROM riders WHERE car_id=? AND child_id=?", (int(car_id), int(child_id)))
    return {"ok": True}


def r_stats(conn, body):
    rows = conn.execute("""
        SELECT ch.id, ch.name,
               (SELECT COUNT(*) FROM cars c WHERE c.child_id = ch.id) AS driven,
               (SELECT COUNT(*) FROM riders r JOIN cars c ON c.id = r.car_id
                 WHERE c.child_id = ch.id) AS carried,
               (SELECT COUNT(*) FROM riders r WHERE r.child_id = ch.id) AS rode
        FROM children ch ORDER BY ch.name COLLATE NOCASE""")
    return [dict(r) for r in rows]


ROUTES = [
    ("GET", re.compile(r"^/healthz$"), lambda conn, b: {"ok": True}),
    ("GET", re.compile(r"^/api/children$"), r_children),
    ("POST", re.compile(r"^/api/children$"), r_add_children),
    ("DELETE", re.compile(r"^/api/children/(\d+)$"), r_del_child),
    ("GET", re.compile(r"^/api/week/([\w-]+)$"), r_week),
    ("POST", re.compile(r"^/api/cars$"), r_upsert_car),
    ("DELETE", re.compile(r"^/api/cars/(\d+)$"), r_del_car),
    ("POST", re.compile(r"^/api/cars/(\d+)/riders$"), r_add_rider),
    ("DELETE", re.compile(r"^/api/cars/(\d+)/riders/(\d+)$"), r_del_rider),
    ("GET", re.compile(r"^/api/stats$"), r_stats),
]


class Handler(BaseHTTPRequestHandler):
    server_version = "Samkorsel"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, obj=None, raw=None, ctype="application/json; charset=utf-8"):
        body = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 10_000:
            raise ApiError(413, "For stor forespørgsel")
        if not n:
            return {}
        try:
            data = json.loads(self.rfile.read(n))
        except ValueError:
            raise ApiError(400, "Ugyldig JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "Ugyldig JSON")
        return data

    def _dispatch(self, method):
        path = urlparse(self.path).path
        try:
            for m, rx, fn in ROUTES:
                mt = rx.match(path) if m == method else None
                if mt:
                    body = self._body() if method == "POST" else {}
                    with closing(db()) as conn, conn:
                        return self._send(200, fn(conn, body, *mt.groups()))
            if method == "GET" and path in ("/", "/index.html"):
                return self._send(200, raw=(STATIC / "index.html").read_bytes(),
                                  ctype="text/html; charset=utf-8")
            raise ApiError(404, "Ikke fundet")
        except ApiError as e:
            self._send(e.code, {"error": e.msg})
        except Exception:
            traceback.print_exc()
            self._send(500, {"error": "Serverfejl"})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")


if __name__ == "__main__":
    init_db()
    print(f"Samkørsel kører på port {PORT}, data i {DATA_DIR}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
