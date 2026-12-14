#!/usr/bin/env python3
"""Samkørsel – ugeplan for samkørsel med brugere, aktiviteter og invitationer.

Kun Python-standardbibliotek + SQLite. Se README.md for opsætning.
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import smtplib
import sqlite3
import ssl
import sys
import threading
import time
import traceback
from contextlib import closing
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

# ---------- konfiguration ----------
def env(name, default=""):
    """Miljøvariabel; tom streng behandles som ikke sat (praktisk med docker compose)."""
    return os.environ.get(name) or default


try:
    VERSION = (Path(__file__).parent / "VERSION").read_text().strip()
except OSError:
    VERSION = "dev"
DATA_DIR = Path(env("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "samkorsel.db"
BACKUP_DIR = DATA_DIR / "backups"
STATIC = Path(__file__).parent / "static"
PORT = int(env("PORT", "8080"))
BASE_URL = env("BASE_URL", "http://localhost:8080").rstrip("/")
TRUST_PROXY = env("TRUST_PROXY", "0") == "1"
COOKIE_SECURE = env("COOKIE_SECURE", "0") == "1"
# Kun når appen KUN kan nås via Cloudflare Tunnel (cloudflared): stol på Cloudflares headere
TRUST_CLOUDFLARE = env("TRUST_CLOUDFLARE", "0") == "1"
ADMIN_EMAIL = env("ADMIN_EMAIL").strip().lower()
ADMIN_PASSWORD = env("ADMIN_PASSWORD")
SMTP_HOST = env("SMTP_HOST")
SMTP_SECURITY = env("SMTP_SECURITY", "starttls").lower()  # starttls | ssl | none
SMTP_PORT = int(env("SMTP_PORT", "465" if SMTP_SECURITY == "ssl" else "587"))
SMTP_USER = env("SMTP_USER")
SMTP_PASSWORD = env("SMTP_PASSWORD")
SMTP_FROM = env("SMTP_FROM", SMTP_USER or "samkorsel@localhost")
BACKUP_KEEP = int(env("BACKUP_KEEP", "14"))
# Valgfri anden placering til backup (fx en monteret NAS-mappe), så backup ikke kun ligger i samme volumen som databasen
BACKUP_COPY_DIR = Path(env("BACKUP_COPY_DIR")) if env("BACKUP_COPY_DIR") else None
# Dage efter arkivering, hvor en aktivitet og dens persondata slettes automatisk (0 = aldrig automatisk)
RETENTION_DAYS = int(env("RETENTION_DAYS", "365"))
# Klokkeslæt (lokal tid), hvor mail-påmindelser om næste dags kørsel sendes
REMINDER_HOUR = int(env("REMINDER_HOUR", "17"))
AUDIT_KEEP_DAYS = int(env("AUDIT_KEEP_DAYS", "365"))
MAIL_ENABLED = bool(SMTP_HOST and (SMTP_USER or SMTP_SECURITY == "none"))

SESSION_SECONDS = 30 * 86400
INVITE_SECONDS = 7 * 86400
RESET_SECONDS = 2 * 3600
SESSION_COOKIE = "sk_session"
MIN_PASSWORD = 8

WEEK_RE = re.compile(r"^\d{4}-W(0[1-9]|[1-4]\d|5[0-3])$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
DIRS = ("aflever", "hent")
DAYNAMES = ["mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag"]
STATUSES = ("", "picked", "delivered", "noshow")
DEFAULT_DAYS = "0,1,2,3,4"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id         INTEGER PRIMARY KEY,
    email      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name       TEXT NOT NULL DEFAULT '',
    pw_hash    TEXT,
    phone      TEXT NOT NULL DEFAULT '',
    is_admin   INTEGER NOT NULL DEFAULT 0,
    active     INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    last_seen  INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose    TEXT NOT NULL CHECK (purpose IN ('invite','reset')),
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS teams (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    days TEXT NOT NULL DEFAULT '0,1,2,3,4'
);
CREATE TABLE IF NOT EXISTS memberships (
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role    TEXT NOT NULL CHECK (role IN ('admin','member')),
    PRIMARY KEY (team_id, user_id)
);
CREATE TABLE IF NOT EXISTS children (
    id      INTEGER PRIMARY KEY,
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    name    TEXT NOT NULL COLLATE NOCASE,
    UNIQUE (team_id, name)
);
CREATE TABLE IF NOT EXISTS user_children (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, child_id)
);
CREATE TABLE IF NOT EXISTS vehicles (
    id       INTEGER PRIMARY KEY,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name     TEXT NOT NULL,
    capacity INTEGER NOT NULL CHECK (capacity BETWEEN 1 AND 8)
);
CREATE TABLE IF NOT EXISTS cars (
    id         INTEGER PRIMARY KEY,
    team_id    INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    week       TEXT NOT NULL,
    day        INTEGER NOT NULL CHECK (day BETWEEN 0 AND 6),
    dir        TEXT NOT NULL CHECK (dir IN ('aflever','hent')),
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    seats      INTEGER NOT NULL CHECK (seats BETWEEN 1 AND 8),
    note       TEXT NOT NULL DEFAULT '',
    UNIQUE (team_id, week, day, dir, vehicle_id)
);
CREATE TABLE IF NOT EXISTS riders (
    car_id   INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE,
    child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
    PRIMARY KEY (car_id, child_id)
);
CREATE INDEX IF NOT EXISTS idx_cars_week ON cars(team_id, week);
-- Fast ugentligt behov for kørsel pr. barn (dag + retning)
CREATE TABLE IF NOT EXISTS child_needs (
    child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
    day      INTEGER NOT NULL CHECK (day BETWEEN 0 AND 6),
    dir      TEXT NOT NULL CHECK (dir IN ('aflever','hent')),
    PRIMARY KEY (child_id, day, dir)
);
-- Tidspunkter pr. ugedag og retning. week='' er aktivitetens standard; en række med en uge er en undtagelse for netop den uge.
CREATE TABLE IF NOT EXISTS team_times (
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    week    TEXT NOT NULL DEFAULT '',
    day     INTEGER NOT NULL CHECK (day BETWEEN 0 AND 6),
    dir     TEXT NOT NULL CHECK (dir IN ('aflever','hent')),
    time    TEXT NOT NULL,
    PRIMARY KEY (team_id, week, day, dir)
);
-- Undtagelser for en bestemt uge: needed=1 tilføjer behov, needed=0 fjerner det
CREATE TABLE IF NOT EXISTS need_overrides (
    child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
    week     TEXT NOT NULL,
    day      INTEGER NOT NULL CHECK (day BETWEEN 0 AND 6),
    dir      TEXT NOT NULL CHECK (dir IN ('aflever','hent')),
    needed   INTEGER NOT NULL,
    PRIMARY KEY (child_id, week, day, dir)
);
-- Ændringslog pr. aktivitet (hvem gjorde hvad, uden telefonnumre)
CREATE TABLE IF NOT EXISTS audit (
    id      INTEGER PRIMARY KEY,
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    actor   TEXT NOT NULL,
    action  TEXT NOT NULL,
    detail  TEXT NOT NULL DEFAULT '',
    at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_team ON audit(team_id, id);
CREATE TABLE IF NOT EXISTS app_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- Fravær: barnet har ikke behov for kørsel i hele ugen (uden at ændre det faste behov)
CREATE TABLE IF NOT EXISTS absences (
    child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
    week     TEXT NOT NULL,
    PRIMARY KEY (child_id, week)
);
-- Hemmeligt kalenderlink pr. bruger (kun hash gemmes)
CREATE TABLE IF NOT EXISTS calendar_tokens (
    user_id    INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    created_at INTEGER NOT NULL
);
-- Sendte påmindelser (så ingen får samme mail to gange)
CREATE TABLE IF NOT EXISTS reminders_sent (key TEXT PRIMARY KEY, at INTEGER NOT NULL);
-- "Vi henter hinanden": voksne beder om kørsel fra A til B. Tur/retur er to ben med samme pair_id; hvert ben kan tages af hver sin chauffør
CREATE TABLE IF NOT EXISTS lifts (
    id        INTEGER PRIMARY KEY,
    team_id   INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    pair_id   TEXT NOT NULL,
    leg       TEXT NOT NULL CHECK (leg IN ('ud','retur')),
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    origin    TEXT NOT NULL,
    dest      TEXT NOT NULL,
    date      TEXT NOT NULL,
    time      TEXT NOT NULL,
    pax       INTEGER NOT NULL DEFAULT 1 CHECK (pax BETWEEN 1 AND 6),
    note      TEXT NOT NULL DEFAULT '',
    driver_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    status    TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','cancelled')),
    created   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS lifts_team ON lifts(team_id, date);
-- Abonnement: besked på mail, når en ny tur ønskes i aktiviteten
CREATE TABLE IF NOT EXISTS lift_subs (
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (team_id, user_id)
);
"""


class ApiError(Exception):
    def __init__(self, code, msg, extra=None):
        super().__init__(msg)
        self.code, self.msg, self.extra = code, msg, extra or {}


# ---------- database ----------
def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        # Gammel v1-database (uden brugere/hold) flyttes til side i stedet for at blive ødelagt
        with closing(sqlite3.connect(DB_PATH)) as c:
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "children" in tables and "teams" not in tables:
            DB_PATH.rename(DATA_DIR / f"samkorsel.v1-{int(time.time())}.db")
    with closing(db()) as conn, conn:
        had_needs = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name='child_needs'").fetchone())
        conn.executescript(SCHEMA)
        if "phone" not in {r["name"] for r in conn.execute("PRAGMA table_info(users)")}:
            conn.execute("ALTER TABLE users ADD COLUMN phone TEXT NOT NULL DEFAULT ''")
        if "weeks" not in {r["name"] for r in conn.execute("PRAGMA table_info(teams)")}:
            conn.execute("ALTER TABLE teams ADD COLUMN weeks TEXT NOT NULL DEFAULT ''")
        if "archived_at" not in {r["name"] for r in conn.execute("PRAGMA table_info(teams)")}:
            conn.execute("ALTER TABLE teams ADD COLUMN archived_at TEXT NOT NULL DEFAULT ''")
        if "status" not in {r["name"] for r in conn.execute("PRAGMA table_info(riders)")}:
            conn.execute("ALTER TABLE riders ADD COLUMN status TEXT NOT NULL DEFAULT ''")
        if "remind" not in {r["name"] for r in conn.execute("PRAGMA table_info(users)")}:
            conn.execute("ALTER TABLE users ADD COLUMN remind INTEGER NOT NULL DEFAULT 1")
        if "seat_kits" not in {r["name"] for r in conn.execute("PRAGMA table_info(vehicles)")}:
            conn.execute("ALTER TABLE vehicles ADD COLUMN seat_kits INTEGER NOT NULL DEFAULT 0")
        if "address" not in {r["name"] for r in conn.execute("PRAGMA table_info(children)")}:
            conn.execute("ALTER TABLE children ADD COLUMN address TEXT NOT NULL DEFAULT ''")
        if "km" not in {r["name"] for r in conn.execute("PRAGMA table_info(teams)")}:
            conn.execute("ALTER TABLE teams ADD COLUMN km INTEGER NOT NULL DEFAULT 0")
        if "needs_seat" not in {r["name"] for r in conn.execute("PRAGMA table_info(children)")}:
            conn.execute("ALTER TABLE children ADD COLUMN needs_seat INTEGER NOT NULL DEFAULT 0")
        if "frozen_at" not in {r["name"] for r in conn.execute("PRAGMA table_info(teams)")}:
            conn.execute("ALTER TABLE teams ADD COLUMN frozen_at TEXT NOT NULL DEFAULT ''")
        if not had_needs:  # opgradering: eksisterende børn får behov alle dage, begge retninger
            for c in conn.execute("SELECT id FROM children").fetchall():
                add_default_needs(conn, c["id"])
        conn.execute("PRAGMA journal_mode = WAL")


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def now():
    return int(time.time())


def today():
    return dt.date.today()


def cur_week():
    y, w, _ = today().isocalendar()
    return f"{y}-W{w:02d}"


def car_date(week, day):
    """Kørslens kalenderdato (ISO-uge + ugedag), eller None hvis ugen ikke findes."""
    try:
        return dt.date.fromisocalendar(int(week[:4]), int(week[6:]), day + 1)
    except ValueError:
        return None


def queue_mails(mails):
    """Sender (modtager, emne, tekst) i baggrunden, efter at ændringen er gemt, så en langsom mailserver ikke holder databasen låst."""
    mails = [m for m in mails if m[0]]
    if not mails or not MAIL_ENABLED:
        return

    def run():
        for to, subject, body in mails:
            send_mail(to, subject, body)
    threading.Thread(target=run, daemon=True).start()


def audit(ctx, tid, action, detail=""):
    actor = (ctx.user["name"] or ctx.user["email"]) if ctx.user else ""
    ctx.conn.execute("INSERT INTO audit(team_id,actor,action,detail,at) VALUES (?,?,?,?,?)",
                     (int(tid), actor, action, str(detail)[:300], now()))


# ---------- kodeord ----------
def hash_pw(pw):
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def verify_pw(pw, stored):
    try:
        _, s, h = stored.split("$")
        salt, exp = base64.b64decode(s), base64.b64decode(h)
    except Exception:
        return False
    got = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(got, exp)


DUMMY_HASH = hash_pw(secrets.token_hex(8))


def check_new_password(pw):
    if not isinstance(pw, str) or len(pw) < MIN_PASSWORD:
        raise ApiError(400, f"Adgangskoden skal være mindst {MIN_PASSWORD} tegn")
    if len(pw) > 200:
        raise ApiError(400, "Adgangskoden er for lang")


# ---------- forsøgsbegrænsning ----------
_hits, _hits_lock = {}, threading.Lock()


def rl_ok(key, limit, window=900):
    t = time.time()
    with _hits_lock:
        lst = [x for x in _hits.get(key, []) if t - x < window]
        _hits[key] = lst
        return len(lst) < limit


def rl_hit(*keys):
    t = time.time()
    with _hits_lock:
        for k in keys:
            _hits.setdefault(k, []).append(t)


def rl_clear(key):
    with _hits_lock:
        _hits.pop(key, None)


# ---------- mail ----------
def send_mail(to, subject, body):
    """Returnerer (ok, fejltekst)."""
    if not MAIL_ENABLED:
        return False, "Mail er ikke sat op på serveren"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = SMTP_FROM, to, subject
    msg.set_content(body)
    try:
        if SMTP_SECURITY == "ssl":
            s = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=10, context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10)
            if SMTP_SECURITY == "starttls":
                s.starttls(context=ssl.create_default_context())
        with s:
            if SMTP_USER:
                s.login(SMTP_USER, SMTP_PASSWORD)
            s.send_message(msg)
        return True, ""
    except Exception as e:  # netværk, login, afvist modtager ...
        print("Mailfejl:", repr(e), flush=True)
        return False, "Mailen kunne ikke sendes"


# ---------- hjælpere ----------
class Ctx:
    def __init__(self, handler, conn, body):
        self.h, self.conn, self.body, self.user = handler, conn, body, None
        self.cookies = []
        self.mails = []
        self.query = dict(parse_qsl(urlparse(handler.path).query))
        hdr = handler.headers
        self.secure = COOKIE_SECURE or TRUST_CLOUDFLARE or (
            TRUST_PROXY and hdr.get("X-Forwarded-Proto", "").lower() == "https")
        if TRUST_CLOUDFLARE and hdr.get("CF-Connecting-IP"):
            self.ip = hdr["CF-Connecting-IP"].strip()  # den rigtige besøgende, sat af Cloudflare
        elif TRUST_PROXY and hdr.get("X-Forwarded-For"):
            self.ip = hdr["X-Forwarded-For"].split(",")[-1].strip()  # det proxyen selv tilføjede
        else:
            self.ip = handler.client_address[0]

    def set_session_cookie(self, token, max_age):
        parts = [f"{SESSION_COOKIE}={token}", "Path=/", "HttpOnly", "SameSite=Lax", f"Max-Age={max_age}"]
        if self.secure:
            parts.append("Secure")
        self.cookies.append("; ".join(parts))


def norm_email(v):
    e = str(v or "").strip().lower()
    if len(e) > 254 or not EMAIL_RE.match(e):
        raise ApiError(400, "Ugyldig e-mailadresse")
    return e


def clean_name(v, label="Navn", maxlen=60, required=False):
    n = " ".join(str(v or "").split())
    if required and not n:
        raise ApiError(400, f"{label} mangler")
    if len(n) > maxlen:
        raise ApiError(400, f"{label} er for langt")
    return n


def as_int(v, label, lo, hi):
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ApiError(400, f"{label} er ugyldig") from None
    if not lo <= n <= hi:
        raise ApiError(400, f"{label} skal være mellem {lo} og {hi}")
    return n


def clean_phone(v, required=True):
    p = re.sub(r"[\s\-().]", "", str(v or ""))
    if not p and not required:
        return ""
    if p.startswith("0045"):
        p = "+45" + p[4:]
    if not re.fullmatch(r"\+?\d{8,15}", p):
        raise ApiError(400, "Skriv et gyldigt telefonnummer (fx 12 34 56 78)")
    return p


def parse_days(v):
    if not isinstance(v, list):
        raise ApiError(400, "Ugedage er ugyldige")
    days = sorted({as_int(x, "Ugedag", 0, 6) for x in v})
    if not days:
        raise ApiError(400, "Vælg mindst én ugedag")
    return ",".join(map(str, days))


def days_list(s):
    return [int(x) for x in s.split(",") if x != ""]


def add_default_needs(conn, child_id):
    for day in range(7):
        for d in DIRS:
            conn.execute("INSERT OR IGNORE INTO child_needs(child_id,day,dir) VALUES (?,?,?)", (child_id, day, d))


def week_key(v, label="Uge"):
    v = str(v or "")
    if not WEEK_RE.match(v):
        raise ApiError(400, f"{label} er ugyldig")
    return v


def parse_weeks(v):
    """Liste af {"from": "ÅÅÅÅ-Wuu", "to": ...} -> normaliseret tekst. Tom liste = ingen uger valgt (ældre aktiviteter kører alle uger)."""
    if not isinstance(v, list) or len(v) > 100:
        raise ApiError(400, "Ugerne er ugyldige")
    ranges = set()
    for r in v:
        if not isinstance(r, dict):
            raise ApiError(400, "Ugerne er ugyldige")
        a, b = week_key(r.get("from")), week_key(r.get("to"))
        if a > b:
            raise ApiError(400, "Første uge skal ligge før sidste uge")
        ranges.add((a, b))
    return ",".join(a if a == b else f"{a}:{b}" for a, b in sorted(ranges))


def weeks_list(s):
    out = []
    for part in (s or "").split(","):
        if part:
            a, _, b = part.partition(":")
            out.append({"from": a, "to": b or a})
    return out


def week_active(s, week):
    rs = weeks_list(s)
    return not rs or any(r["from"] <= week <= r["to"] for r in rs)


def make_token(conn, user_id, purpose, ttl):
    t = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM tokens WHERE user_id=?", (user_id,))
    conn.execute("INSERT INTO tokens(token_hash,user_id,purpose,expires_at) VALUES (?,?,?,?)",
                 (sha(t), user_id, purpose, now() + ttl))
    return t


def start_session(ctx, user_id):
    ctx.conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now(),))
    token = secrets.token_urlsafe(32)
    t = now()
    ctx.conn.execute("INSERT INTO sessions(token_hash,user_id,created_at,last_seen,expires_at) VALUES (?,?,?,?,?)",
                     (sha(token), user_id, t, t, t + SESSION_SECONDS))
    ctx.set_session_cookie(token, SESSION_SECONDS)


def current_user(ctx):
    raw = ctx.h.headers.get("Cookie", "")
    token = None
    for part in raw.split(";"):
        k, _, v = part.strip().partition("=")
        if k == SESSION_COOKIE:
            token = v
    if not token:
        return None
    row = ctx.conn.execute(
        "SELECT u.*, s.last_seen FROM sessions s JOIN users u ON u.id=s.user_id "
        "WHERE s.token_hash=? AND s.expires_at>? AND u.active=1", (sha(token), now())).fetchone()
    if not row:
        return None
    if now() - row["last_seen"] > 86400:  # løbende forlængelse
        ctx.conn.execute("UPDATE sessions SET last_seen=?, expires_at=? WHERE token_hash=?",
                         (now(), now() + SESSION_SECONDS, sha(token)))
        ctx.set_session_cookie(token, SESSION_SECONDS)
    return row


def me_payload(conn, u):
    teams = [{"id": r["id"], "name": r["name"], "role": r["role"], "days": days_list(r["days"]),
              "weeks": weeks_list(r["weeks"])}
             for r in conn.execute(
                 "SELECT t.id,t.name,t.days,t.weeks,m.role FROM memberships m JOIN teams t ON t.id=m.team_id "
                 "WHERE m.user_id=? AND t.archived_at='' ORDER BY t.name COLLATE NOCASE", (u["id"],))]
    vehicles = [dict(r) for r in conn.execute(
        "SELECT id,name,capacity,seat_kits FROM vehicles WHERE user_id=? ORDER BY name COLLATE NOCASE", (u["id"],))]
    return {"user": {"id": u["id"], "email": u["email"], "name": u["name"], "phone": u["phone"],
                     "is_admin": bool(u["is_admin"]), "remind": bool(u["remind"]),
                     "calendar": bool(conn.execute("SELECT 1 FROM calendar_tokens WHERE user_id=?", (u["id"],)).fetchone())},
            "teams": teams, "vehicles": vehicles}


def r_vehicle_save(ctx):
    b = ctx.body
    name = clean_name(b.get("name"), "Bilens navn", 40, required=True)
    cap = as_int(b.get("capacity"), "Antal pladser", 1, 8)
    kits = as_int(b.get("seat_kits", 0) or 0, "Antal autostole/puder", 0, 8)
    vid = b.get("id")
    if vid:
        v = ctx.conn.execute("SELECT * FROM vehicles WHERE id=? AND user_id=?", (as_int(vid, "Bil", 1, 10**9), ctx.user["id"])).fetchone()
        if not v:
            raise ApiError(404, "Bilen findes ikke")
        most = ctx.conn.execute(
            "SELECT COALESCE(MAX(n),0) FROM (SELECT COUNT(r.child_id) AS n FROM cars c LEFT JOIN riders r ON r.car_id=c.id "
            "WHERE c.vehicle_id=? GROUP BY c.id)", (v["id"],)).fetchone()[0]
        if cap < most:
            raise ApiError(400, f"Der er allerede {most} børn med i bilen i en af ugerne")
        ctx.conn.execute("UPDATE vehicles SET name=?, capacity=?, seat_kits=? WHERE id=?", (name, cap, kits, v["id"]))
        ctx.conn.execute("UPDATE cars SET seats=MIN(seats, ?) WHERE vehicle_id=?", (cap, v["id"]))
        return {"id": v["id"]}
    if ctx.conn.execute("SELECT COUNT(*) FROM vehicles WHERE user_id=?", (ctx.user["id"],)).fetchone()[0] >= 10:
        raise ApiError(400, "Du kan højst have 10 biler")
    cur = ctx.conn.execute("INSERT INTO vehicles(user_id,name,capacity,seat_kits) VALUES (?,?,?,?)", (ctx.user["id"], name, cap, kits))
    return {"id": cur.lastrowid}


def r_vehicle_delete(ctx, vid):
    own = ctx.conn.execute("SELECT 1 FROM vehicles WHERE id=? AND user_id=?", (int(vid), ctx.user["id"])).fetchone()
    if own:
        ids = [r["id"] for r in ctx.conn.execute("SELECT id FROM cars WHERE vehicle_id=? AND week>=?", (int(vid), cur_week()))]
        cancel_cars(ctx, ids, "bilen er slettet")
    ctx.conn.execute("DELETE FROM vehicles WHERE id=? AND user_id=?", (int(vid), ctx.user["id"]))
    return {"ok": True}


def team_row(ctx, tid):
    t = ctx.conn.execute("SELECT * FROM teams WHERE id=?", (int(tid),)).fetchone()
    if not t:
        raise ApiError(404, "Aktiviteten findes ikke")
    return t


def role_in(ctx, tid):
    r = ctx.conn.execute("SELECT m.role FROM memberships m JOIN teams t ON t.id=m.team_id "
                         "WHERE m.team_id=? AND m.user_id=? AND t.archived_at=''", (int(tid), ctx.user["id"])).fetchone()
    return r["role"] if r else None


def need_member(ctx, tid):
    """Adgang til aktivitetens indhold. Ikke-medlemmer får 404, så eksistens ikke afsløres."""
    role = role_in(ctx, tid)
    if not role:
        raise ApiError(404, "Aktiviteten findes ikke")
    return team_row(ctx, tid), role


def need_manage(ctx, tid):
    """Aktivitetsadministrator eller global administrator."""
    role = role_in(ctx, tid)
    if role != "admin":
        if ctx.user["is_admin"]:
            team_row(ctx, tid)
        elif role:
            raise ApiError(403, "Kun aktivitetsadministratorer kan det")
        else:
            raise ApiError(404, "Aktiviteten findes ikke")
    return team_row(ctx, tid)


def count_admins(conn):
    return conn.execute("SELECT COUNT(*) FROM users WHERE is_admin=1 AND active=1").fetchone()[0]


# ---------- login / konto ----------
def r_login(ctx):
    email = str(ctx.body.get("email", "")).strip().lower()
    pw = str(ctx.body.get("password", ""))[:200]
    if not (rl_ok(("ip", ctx.ip), 30) and rl_ok(("acct", email), 8)):
        raise ApiError(429, "For mange forsøg. Prøv igen om lidt.")
    u = ctx.conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    ok = verify_pw(pw, u["pw_hash"] if u and u["pw_hash"] else DUMMY_HASH)
    if not (u and u["pw_hash"] and u["active"] and ok):
        rl_hit(("ip", ctx.ip), ("acct", email))
        raise ApiError(401, "Forkert e-mail eller adgangskode")
    rl_clear(("acct", email))
    start_session(ctx, u["id"])
    return me_payload(ctx.conn, u)


def r_logout(ctx):
    raw = ctx.h.headers.get("Cookie", "")
    for part in raw.split(";"):
        k, _, v = part.strip().partition("=")
        if k == SESSION_COOKIE:
            ctx.conn.execute("DELETE FROM sessions WHERE token_hash=?", (sha(v),))
    ctx.set_session_cookie("", 0)
    return {"ok": True}


def r_me(ctx):
    return me_payload(ctx.conn, ctx.user)


def r_account(ctx):
    name = clean_name(ctx.body.get("name"), required=True)
    phone = clean_phone(ctx.body.get("phone"))
    remind = ctx.body.get("remind", bool(ctx.user["remind"]))
    ctx.conn.execute("UPDATE users SET name=?, phone=?, remind=? WHERE id=?", (name, phone, 1 if remind else 0, ctx.user["id"]))
    return {"ok": True}


def r_password(ctx):
    cur, new = str(ctx.body.get("current", "")), ctx.body.get("new", "")
    if not rl_ok(("pw", ctx.user["id"]), 8):
        raise ApiError(429, "For mange forsøg. Prøv igen om lidt.")
    if not verify_pw(cur, ctx.user["pw_hash"]):
        rl_hit(("pw", ctx.user["id"]))
        raise ApiError(400, "Nuværende adgangskode er forkert")
    check_new_password(new)
    ctx.conn.execute("UPDATE users SET pw_hash=? WHERE id=?", (hash_pw(new), ctx.user["id"]))
    # log alle andre enheder ud
    raw = ctx.h.headers.get("Cookie", "")
    keep = next((sha(v) for k, _, v in (p.strip().partition("=") for p in raw.split(";")) if k == SESSION_COOKIE), "")
    ctx.conn.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (ctx.user["id"], keep))
    return {"ok": True}


def token_row(conn, token):
    row = conn.execute(
        "SELECT t.*, u.email, u.name, u.active FROM tokens t JOIN users u ON u.id=t.user_id "
        "WHERE t.token_hash=? AND t.expires_at>?", (sha(str(token or "")), now())).fetchone()
    if not row or not row["active"]:
        raise ApiError(404, "Linket er udløbet eller ugyldigt")
    return row


def r_token_info(ctx):
    if not rl_ok(("tok", ctx.ip), 30):
        raise ApiError(429, "For mange forsøg. Prøv igen om lidt.")
    rl_hit(("tok", ctx.ip))
    t = token_row(ctx.conn, ctx.body.get("token"))
    return {"email": t["email"], "name": t["name"], "purpose": t["purpose"]}


def r_accept(ctx):
    if not rl_ok(("tok", ctx.ip), 30):
        raise ApiError(429, "For mange forsøg. Prøv igen om lidt.")
    rl_hit(("tok", ctx.ip))
    t = token_row(ctx.conn, ctx.body.get("token"))
    check_new_password(ctx.body.get("password"))
    name = clean_name(ctx.body.get("name")) or t["name"] or t["email"].split("@")[0]
    phone = clean_phone(ctx.body.get("phone"), required=(t["purpose"] == "invite"))
    ctx.conn.execute("UPDATE users SET pw_hash=?, name=?, phone=COALESCE(NULLIF(?, ''), phone) WHERE id=?",
                     (hash_pw(ctx.body["password"]), name, phone, t["user_id"]))
    ctx.conn.execute("DELETE FROM tokens WHERE user_id=?", (t["user_id"],))
    ctx.conn.execute("DELETE FROM sessions WHERE user_id=?", (t["user_id"],))
    start_session(ctx, t["user_id"])
    u = ctx.conn.execute("SELECT * FROM users WHERE id=?", (t["user_id"],)).fetchone()
    return me_payload(ctx.conn, u)


def issue_link(ctx, user, notify=True, team_name=None):
    """Opretter invitations-/nulstillingslink (eller blot login-link) og forsøger at mailse det."""
    if user["pw_hash"]:
        link = BASE_URL
        if team_name:
            subject = f"Du er tilføjet til {team_name} i Samkørsel"
            body = f"Hej {user['name'] or ''}\n\nDu er blevet tilføjet til aktiviteten {team_name} i Samkørsel.\nLog ind her: {link}\n"
        else:
            token = make_token(ctx.conn, user["id"], "reset", RESET_SECONDS)
            link = f"{BASE_URL}/#reset={token}"
            subject = "Nulstil din adgangskode til Samkørsel"
            body = f"Hej {user['name'] or ''}\n\nBrug dette link til at vælge en ny adgangskode (gælder i 2 timer):\n{link}\n"
    else:
        token = make_token(ctx.conn, user["id"], "invite", INVITE_SECONDS)
        link = f"{BASE_URL}/#invite={token}"
        subject = "Du er inviteret til Samkørsel"
        extra = f" til aktiviteten {team_name}" if team_name else ""
        body = (f"Hej {user['name'] or ''}\n\nDu er inviteret{extra} i Samkørsel. Brug linket her til at oprette din adgangskode "
                f"(gælder i 7 dage):\n{link}\n")
    emailed, err = (send_mail(user["email"], subject, body) if notify else (False, ""))
    return {"link": link, "emailed": emailed, "mail_error": err}


def r_forgot(ctx):
    if not rl_ok(("forgot", ctx.ip), 10):
        raise ApiError(429, "For mange forsøg. Prøv igen om lidt.")
    rl_hit(("forgot", ctx.ip))
    email = str(ctx.body.get("email", "")).strip().lower()
    u = ctx.conn.execute("SELECT * FROM users WHERE email=? AND active=1", (email,)).fetchone()
    if u and MAIL_ENABLED:
        info = issue_link(ctx, u, notify=False)
        link = info["link"]
        threading.Thread(target=send_mail, daemon=True, args=(
            u["email"], "Nulstil din adgangskode til Samkørsel",
            f"Hej {u['name'] or ''}\n\nBrug dette link til at vælge en adgangskode (gælder kort tid):\n{link}\n\n"
            "Har du ikke bedt om det, kan du blot ignorere mailen.\n")).start()
    return {"ok": True}  # samme svar uanset om adressen findes


# ---------- invitationer ----------
def invite_user(ctx, email, name, team_id, role, make_admin):
    email = norm_email(email)
    name = clean_name(name)
    team = team_row(ctx, team_id) if team_id else None
    if role not in ("admin", "member"):
        raise ApiError(400, "Ugyldig rolle")
    u = ctx.conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    created = False
    if not u:
        cur = ctx.conn.execute("INSERT INTO users(email,name,is_admin,created_at) VALUES (?,?,?,?)",
                               (email, name, 1 if make_admin else 0, now()))
        u = ctx.conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
        created = True
    elif not u["active"]:
        raise ApiError(400, "Brugeren er deaktiveret")
    elif make_admin and not u["is_admin"]:
        ctx.conn.execute("UPDATE users SET is_admin=1 WHERE id=?", (u["id"],))
    if team:
        ctx.conn.execute("INSERT OR IGNORE INTO memberships(team_id,user_id,role) VALUES (?,?,?)", (team["id"], u["id"], role))
    info = issue_link(ctx, u, team_name=team["name"] if team else None)
    info.update({"user_id": u["id"], "created": created})
    return info


def r_team_invite(ctx, tid):
    need_manage(ctx, tid)
    return invite_user(ctx, ctx.body.get("email"), ctx.body.get("name"), int(tid),
                       ctx.body.get("role", "member"), False)


def r_admin_invite(ctx):
    tid = ctx.body.get("team_id")
    return invite_user(ctx, ctx.body.get("email"), ctx.body.get("name"), int(tid) if tid else None,
                       ctx.body.get("role", "member"), bool(ctx.body.get("is_admin")))


# ---------- hold: indstillinger, medlemmer, børn ----------
def r_team_update(ctx, tid):
    need_manage(ctx, tid)
    name = clean_name(ctx.body.get("name"), "Aktivitetens navn", required=True)
    days = parse_days(ctx.body.get("days"))
    if "weeks" in ctx.body:
        weeks = parse_weeks(ctx.body["weeks"])
        if not weeks:
            raise ApiError(400, "Vælg mindst én uge, aktiviteten kører")
        ctx.conn.execute("UPDATE teams SET weeks=? WHERE id=?", (weeks, int(tid)))
    ctx.conn.execute("UPDATE teams SET name=?, days=? WHERE id=?", (name, days, int(tid)))
    audit(ctx, tid, "indstillinger", f"navn «{name}», dage {days}" + (", uger ændret" if "weeks" in ctx.body else ""))
    return {"ok": True}


def r_member_role(ctx, tid, uid):
    need_manage(ctx, tid)
    role = ctx.body.get("role")
    if role not in ("admin", "member"):
        raise ApiError(400, "Ugyldig rolle")
    cur = ctx.conn.execute("SELECT role FROM memberships WHERE team_id=? AND user_id=?", (int(tid), int(uid))).fetchone()
    if not cur:
        raise ApiError(404, "Medlemmet findes ikke")
    if cur["role"] == "admin" and role != "admin" and last_team_admin(ctx.conn, tid):
        raise ApiError(400, "Aktiviteten skal have mindst én administrator")
    ctx.conn.execute("UPDATE memberships SET role=? WHERE team_id=? AND user_id=?", (role, int(tid), int(uid)))
    audit(ctx, tid, "rolle", f"bruger {int(uid)} er nu {role}")
    return {"ok": True}


def last_team_admin(conn, tid):
    return conn.execute("SELECT COUNT(*) FROM memberships WHERE team_id=? AND role='admin'", (int(tid),)).fetchone()[0] <= 1


def r_member_remove(ctx, tid, uid):
    uid = int(uid)
    if uid != ctx.user["id"]:
        need_manage(ctx, tid)
    else:
        team_row(ctx, tid)
    cur = ctx.conn.execute("SELECT role FROM memberships WHERE team_id=? AND user_id=?", (int(tid), uid)).fetchone()
    if not cur:
        raise ApiError(404, "Medlemmet findes ikke")
    if cur["role"] == "admin" and last_team_admin(ctx.conn, tid):
        raise ApiError(400, "Aktiviteten skal have mindst én administrator")
    ctx.conn.execute("DELETE FROM memberships WHERE team_id=? AND user_id=?", (int(tid), uid))
    ctx.conn.execute("DELETE FROM user_children WHERE user_id=? AND child_id IN (SELECT id FROM children WHERE team_id=?)",
                     (uid, int(tid)))
    ids = [r["id"] for r in ctx.conn.execute("SELECT id FROM cars WHERE team_id=? AND user_id=? AND week>=?",
                                              (int(tid), uid, cur_week()))]
    cancel_cars(ctx, ids, "chaufføren forlod aktiviteten")
    ctx.conn.execute("DELETE FROM cars WHERE team_id=? AND user_id=?", (int(tid), uid))
    lifts_member_left(ctx, tid, uid)
    audit(ctx, tid, "medlem_fjernet", f"bruger {uid}")
    return {"ok": True}


def r_add_children(ctx, tid):
    need_manage(ctx, tid)
    names = [clean_name(n, "Navn", 80) for n in re.split(r"[,\n;]", str(ctx.body.get("names", "")))]
    names = [n for n in names if n]
    if not names:
        raise ApiError(400, "Skriv mindst ét navn")
    for n in names:
        if len(n.split()) < 2:
            raise ApiError(400, f"Skriv både fornavn og efternavn: {n}")
    for n in names:
        cur = ctx.conn.execute("INSERT OR IGNORE INTO children(team_id,name) VALUES (?,?)", (int(tid), n))
        if cur.rowcount:  # nyt barn: behov for kørsel alle holdets dage som udgangspunkt
            add_default_needs(ctx.conn, cur.lastrowid)
    audit(ctx, tid, "børn_tilføjet", ", ".join(names))
    return {"ok": True}


def r_del_child(ctx, tid, cid):
    need_manage(ctx, tid)
    ch = ctx.conn.execute("SELECT name FROM children WHERE id=? AND team_id=?", (int(cid), int(tid))).fetchone()
    ctx.conn.execute("DELETE FROM children WHERE id=? AND team_id=?", (int(cid), int(tid)))
    if ch:
        audit(ctx, tid, "barn_fjernet", ch["name"])
    return {"ok": True}


def r_my_children(ctx, tid):
    need_member(ctx, tid)
    ids = ctx.body.get("child_ids")
    if not isinstance(ids, list):
        raise ApiError(400, "Ugyldigt valg")
    valid = {r["id"] for r in ctx.conn.execute("SELECT id FROM children WHERE team_id=?", (int(tid),))}
    chosen = {as_int(i, "Barn", 1, 10**9) for i in ids} & valid
    ctx.conn.execute("DELETE FROM user_children WHERE user_id=? AND child_id IN (SELECT id FROM children WHERE team_id=?)",
                     (ctx.user["id"], int(tid)))
    for c in chosen:
        ctx.conn.execute("INSERT INTO user_children(user_id,child_id) VALUES (?,?)", (ctx.user["id"], c))
    return {"ok": True}


# ---------- ugeplan ----------
def r_week(ctx, tid, week):
    team, role = need_member(ctx, tid)
    if not WEEK_RE.match(week):
        raise ApiError(400, "Ugyldig uge")
    conn = ctx.conn
    parents = {}
    for r in conn.execute("SELECT uc.child_id, uc.user_id FROM user_children uc JOIN children c ON c.id=uc.child_id "
                          "WHERE c.team_id=?", (team["id"],)):
        parents.setdefault(r["child_id"], []).append(r["user_id"])
    # Adresser er følsomme: kun barnets forældre, aktivitetens administratorer og dagens chauffør (på kørselsdagen) ser dem
    drives_today = {r["child_id"] for r in conn.execute(
        "SELECT ri.child_id, c.week, c.day FROM riders ri JOIN cars c ON c.id=ri.car_id WHERE c.team_id=? AND c.user_id=? AND c.week=?",
        (team["id"], ctx.user["id"], cur_week())) if car_date(r["week"], r["day"]) == today()}

    def show_addr(cid):
        return role == "admin" or ctx.user["id"] in parents.get(cid, []) or cid in drives_today
    children = [{"id": r["id"], "name": r["name"], "parents": parents.get(r["id"], []), "needs_seat": bool(r["needs_seat"]),
                 "address": r["address"] if show_addr(r["id"]) else ""}
                for r in conn.execute("SELECT id,name,needs_seat,address FROM children WHERE team_id=? ORDER BY name COLLATE NOCASE", (team["id"],))]
    absent = [r["child_id"] for r in conn.execute("SELECT a.child_id FROM absences a JOIN children c ON c.id=a.child_id "
                                                   "WHERE c.team_id=? AND a.week=?", (team["id"], week))]
    cars = []
    for c in conn.execute("SELECT c.*, u.name AS driver, u.phone AS phone, v.name AS vehicle, v.capacity, v.seat_kits FROM cars c "
                          "JOIN users u ON u.id=c.user_id JOIN vehicles v ON v.id=c.vehicle_id "
                          "WHERE c.team_id=? AND c.week=? ORDER BY c.id", (team["id"], week)):
        cars.append({"id": c["id"], "day": c["day"], "dir": c["dir"], "user_id": c["user_id"],
                     "driver": c["driver"] or "?", "phone": c["phone"], "vehicle_id": c["vehicle_id"], "vehicle": c["vehicle"],
                     "capacity": c["capacity"], "seats": c["seats"], "note": c["note"], "seat_kits": c["seat_kits"]})
        rr = conn.execute("SELECT child_id,status FROM riders WHERE car_id=? ORDER BY rowid", (c["id"],)).fetchall()
        cars[-1]["riders"] = [r["child_id"] for r in rr]
        cars[-1]["status"] = {str(r["child_id"]): r["status"] for r in rr if r["status"]}
        d = car_date(week, c["day"])
        cars[-1]["date"] = d.isoformat() if d else ""
        cars[-1]["state"] = trip_state(d, [r["status"] for r in rr])
    members = [{"id": r["id"], "name": r["name"] or r["email"].split("@")[0], "role": r["role"],
                "phone": r["phone"], "invited": r["pw_hash"] is None, "email": r["email"] if role == "admin" else None}
               for r in conn.execute(
                   "SELECT u.id,u.name,u.email,u.phone,u.pw_hash,m.role FROM memberships m JOIN users u ON u.id=m.user_id "
                   "WHERE m.team_id=? ORDER BY u.name COLLATE NOCASE", (team["id"],))]
    needs = [{"child_id": c, "day": d, "dir": r} for c, d, r in sorted(effective_needs(conn, team, week))]
    standing = {}
    for r in conn.execute("SELECT n.child_id,n.day,n.dir FROM child_needs n JOIN children c ON c.id=n.child_id "
                          "WHERE c.team_id=? ORDER BY n.day,n.dir", (team["id"],)):
        standing.setdefault(r["child_id"], []).append({"day": r["day"], "dir": r["dir"]})
    return {"today": today().isoformat(),
            "team": {"id": team["id"], "name": team["name"], "days": days_list(team["days"]), "role": role,
                     "weeks": weeks_list(team["weeks"]), "active": week_active(team["weeks"], week),
                     "frozen_at": team["frozen_at"], "km": team["km"]},
            "frozen_changes": [dict(r) for r in conn.execute(
                "SELECT actor,detail,at FROM audit WHERE team_id=? AND action='frossen_ændring' ORDER BY id DESC LIMIT 8", (team["id"],))]
            if team["frozen_at"] else [],
            "children": children, "absent": absent, "cars": cars, "members": members, "needs": needs, "standing": standing,
            "times": team_times(conn, team, week),
            "time_defaults": [{"day": r["day"], "dir": r["dir"], "time": r["time"]} for r in conn.execute(
                "SELECT day,dir,time FROM team_times WHERE team_id=? AND week='' ORDER BY day,dir", (team["id"],))]}


def clean_time(v):
    v = str(v or "").strip()
    if v and not TIME_RE.match(v):
        raise ApiError(400, "Skriv tidspunktet som tt:mm, fx 17:00")
    return v


def team_times(conn, team, week):
    """Tidspunkter for ugen: [{day, dir, time, custom}] – standard for aktiviteten, med ugens undtagelser ovenpå."""
    days = set(days_list(team["days"]))
    out = {}
    for r in conn.execute("SELECT week,day,dir,time FROM team_times WHERE team_id=? AND week IN ('', ?) ORDER BY week",
                          (team["id"], week)):
        if r["day"] in days:
            out[(r["day"], r["dir"])] = {"day": r["day"], "dir": r["dir"], "time": r["time"], "custom": r["week"] != ""}
    return [out[k] for k in sorted(out)]


def r_team_times(ctx, tid):
    """Aktivitetens standardtidspunkter pr. ugedag: aflevering og hentning."""
    need_manage(ctx, tid)
    items = ctx.body.get("times")
    if not isinstance(items, list) or len(items) > 14:
        raise ApiError(400, "Ugyldigt valg")
    chosen = {}
    for it in items:
        if not isinstance(it, dict) or it.get("dir") not in DIRS:
            raise ApiError(400, "Ugyldigt valg")
        t = clean_time(it.get("time"))
        if t:
            chosen[(as_int(it.get("day"), "Dag", 0, 6), it["dir"])] = t
    ctx.conn.execute("DELETE FROM team_times WHERE team_id=? AND week=''", (int(tid),))
    for (day, d), t in sorted(chosen.items()):
        ctx.conn.execute("INSERT INTO team_times(team_id,week,day,dir,time) VALUES (?,'',?,?,?)", (int(tid), day, d, t))
    return {"ok": True}


def r_week_time(ctx, tid):
    """Tidspunkt for én dag/retning i én bestemt uge. Tomt tidspunkt fjerner ugens undtagelse."""
    team = need_manage(ctx, tid)
    frozen_gate(ctx, team)
    b = ctx.body
    week = week_key(b.get("week"))
    day = as_int(b.get("day"), "Dag", 0, 6)
    if day not in days_list(team["days"]):
        raise ApiError(400, "Aktiviteten kører ikke den dag")
    if b.get("dir") not in DIRS:
        raise ApiError(400, "Ugyldig retning")
    if not week_active(team["weeks"], week):
        raise ApiError(400, "Aktiviteten kører ikke i den uge")
    t = clean_time(b.get("time"))
    if t:
        ctx.conn.execute("INSERT OR REPLACE INTO team_times(team_id,week,day,dir,time) VALUES (?,?,?,?,?)",
                         (team["id"], week, day, b["dir"], t))
    else:
        ctx.conn.execute("DELETE FROM team_times WHERE team_id=? AND week=? AND day=? AND dir=?",
                         (team["id"], week, day, b["dir"]))
    frozen_notify(ctx, team, f"Tidspunkt ændret: {DAYNAMES[day]} {'aflevering' if b['dir'] == 'aflever' else 'hentning'}, uge {int(week[6:])}: "
                  f"{t or 'tilbage til standardtid'}")
    return {"ok": True}


def effective_needs(conn, team, week):
    """Mængde af (barn, dag, retning), der har behov for kørsel i den uge: fast mønster + ugens undtagelser."""
    if not week_active(team["weeks"], week):
        return set()
    days = set(days_list(team["days"]))
    needs = {(r["child_id"], r["day"], r["dir"]) for r in conn.execute(
        "SELECT n.child_id,n.day,n.dir FROM child_needs n JOIN children c ON c.id=n.child_id WHERE c.team_id=?",
        (team["id"],))}
    for r in conn.execute("SELECT o.* FROM need_overrides o JOIN children c ON c.id=o.child_id "
                          "WHERE c.team_id=? AND o.week=?", (team["id"], week)):
        key = (r["child_id"], r["day"], r["dir"])
        needs.add(key) if r["needed"] else needs.discard(key)
    away = {r["child_id"] for r in conn.execute("SELECT a.child_id FROM absences a JOIN children c ON c.id=a.child_id "
                                                 "WHERE c.team_id=? AND a.week=?", (team["id"], week))}
    return {n for n in needs if n[1] in days and n[0] not in away}


def may_edit_child(ctx, role, cid):
    """Forældre til barnet og aktivitetens administratorer må ændre barnets behov."""
    return role == "admin" or bool(ctx.conn.execute(
        "SELECT 1 FROM user_children WHERE user_id=? AND child_id=?", (ctx.user["id"], int(cid))).fetchone())


def child_in_team(ctx, tid, cid):
    child = ctx.conn.execute("SELECT * FROM children WHERE id=? AND team_id=?", (int(cid), int(tid))).fetchone()
    if not child:
        raise ApiError(404, "Barnet findes ikke")
    return child


def r_child_needs(ctx, tid, cid):
    """Sæt barnets faste behov (hvilke dage/retninger barnet normalt skal have kørsel)."""
    _, role = need_member(ctx, tid)
    child_in_team(ctx, tid, cid)
    if not may_edit_child(ctx, role, cid):
        raise ApiError(403, "Kun barnets forældre og aktivitetens administratorer kan ændre behovet")
    slots = ctx.body.get("slots")
    if not isinstance(slots, list) or len(slots) > 14:
        raise ApiError(400, "Ugyldigt valg")
    chosen = set()
    for sl in slots:
        if not isinstance(sl, dict) or sl.get("dir") not in DIRS:
            raise ApiError(400, "Ugyldigt valg")
        chosen.add((as_int(sl.get("day"), "Dag", 0, 6), sl["dir"]))
    ctx.conn.execute("DELETE FROM child_needs WHERE child_id=?", (int(cid),))
    for day, d in sorted(chosen):
        ctx.conn.execute("INSERT INTO child_needs(child_id,day,dir) VALUES (?,?,?)", (int(cid), day, d))
    return {"ok": True}


def r_week_need(ctx, tid):
    """Behov for kørsel for ét barn i én bestemt uge (undtagelse fra det faste mønster)."""
    team, role = need_member(ctx, tid)
    frozen_gate(ctx, team)
    b = ctx.body
    week = week_key(b.get("week"))
    cid = as_int(b.get("child_id"), "Barn", 1, 10**9)
    child_in_team(ctx, tid, cid)
    if not may_edit_child(ctx, role, cid):
        raise ApiError(403, "Kun barnets forældre og aktivitetens administratorer kan ændre behovet")
    day = as_int(b.get("day"), "Dag", 0, 6)
    if day not in days_list(team["days"]):
        raise ApiError(400, "Aktiviteten kører ikke den dag")
    if b.get("dir") not in DIRS:
        raise ApiError(400, "Ugyldig retning")
    if not week_active(team["weeks"], week):
        raise ApiError(400, "Aktiviteten kører ikke i den uge")
    needed = 1 if b.get("needed") else 0
    standing = bool(ctx.conn.execute("SELECT 1 FROM child_needs WHERE child_id=? AND day=? AND dir=?",
                                     (cid, day, b["dir"])).fetchone())
    if standing == bool(needed):  # samme som det faste mønster: ingen undtagelse nødvendig
        ctx.conn.execute("DELETE FROM need_overrides WHERE child_id=? AND week=? AND day=? AND dir=?",
                         (cid, week, day, b["dir"]))
    else:
        ctx.conn.execute("INSERT OR REPLACE INTO need_overrides(child_id,week,day,dir,needed) VALUES (?,?,?,?,?)",
                         (cid, week, day, b["dir"], needed))
    nm = ctx.conn.execute("SELECT name FROM children WHERE id=?", (cid,)).fetchone()["name"]
    frozen_notify(ctx, team, f"{nm}: {'behov for kørsel tilføjet' if needed else 'behov for kørsel fjernet'}, {DAYNAMES[day]} "
                  f"{'aflevering' if b['dir'] == 'aflever' else 'hentning'}, uge {int(week[6:])}")
    return {"ok": True}


FREEZE_SECRET = secrets.token_hex(16)  # pr. proces; en genstart gør åbne bekræftelser ugyldige, hvilket er uskadeligt


def frozen_token(ctx, team):
    return sha(f"{FREEZE_SECRET}:{ctx.user['id']}:{team['id']}:{team['frozen_at']}")[:20]


def frozen_gate(ctx, team):
    """Blød frysning: planen kan stadig ændres, men kun med en bekræftelse knyttet til brugeren og frysningen (to trin i klienten).
    Første kald uden bekræftelse svarer 409 med en token; kaldet gentages med token som `confirm_frozen`."""
    if not team["frozen_at"]:
        return
    tok = frozen_token(ctx, team)
    if (ctx.body.get("confirm_frozen") if isinstance(ctx.body, dict) else None) != tok and ctx.query.get("confirm_frozen") != tok:
        raise ApiError(409, "Planen er frosset af aktivitetens administrator. Vil du ændre den alligevel? Alle forældre får besked.",
                       {"frozen_token": tok})


def frozen_notify(ctx, team, text):
    """Efter en ændring i en frossen plan: log og besked til alle aktivitetens medlemmer om, hvad der er ændret."""
    if not team["frozen_at"]:
        return
    who = ctx.user["name"] or ctx.user["email"]
    audit(ctx, team["id"], "frossen_ændring", text)
    for u in ctx.conn.execute("SELECT u.email FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.team_id=? AND u.active=1",
                              (team["id"],)).fetchall():
        ctx.mails.append((u["email"], f"Samkørsel: ændring i frossen plan ({team['name']})",
                          f"Hej\n\n{who} har ændret planen i {team['name']}, efter at den blev frosset:\n\n{text}\n\nSe planen: {BASE_URL}/\n"))


def r_freeze(ctx, tid):
    """Aktivitetens ejer fryser planen (fx når begivenheden starter eller lukker) eller åbner den igen."""
    team = need_manage(ctx, tid)
    freeze = bool(ctx.body.get("frozen"))
    if freeze == bool(team["frozen_at"]):
        return {"ok": True}
    ctx.conn.execute("UPDATE teams SET frozen_at=? WHERE id=?", (dt.datetime.now().isoformat(timespec="minutes") if freeze else "", team["id"]))
    audit(ctx, tid, "frosset" if freeze else "åbnet", "")
    txt = ("Planen er nu frosset. Du kan stadig ændre den, men skal bekræfte to gange, og alle forældre får besked om ændringen."
           if freeze else "Planen er åbnet igen og kan ændres frit.")
    for u in ctx.conn.execute("SELECT u.email FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.team_id=? AND u.active=1",
                              (team["id"],)).fetchall():
        ctx.mails.append((u["email"], f"Samkørsel: planen for {team['name']} er {'frosset' if freeze else 'åbnet'}",
                          f"Hej\n\n{team['name']}: {txt}\n\n{BASE_URL}/\n"))
    return {"ok": True}


# ---------- "Vi henter hinanden": voksenture ----------
def clean_place(v, label):
    t = " ".join(str(v or "").split())
    if not t:
        raise ApiError(400, f"{label} mangler")
    if len(t) > 80:
        raise ApiError(400, f"{label} er for langt")
    return t


def lift_date(v, label="Dato"):
    try:
        d = dt.date.fromisoformat(str(v or ""))
    except ValueError:
        raise ApiError(400, f"{label}: skriv datoen som åååå-mm-dd") from None
    if d < today():
        raise ApiError(400, f"{label} ligger i fortiden")
    if d > today() + dt.timedelta(days=400):
        raise ApiError(400, f"{label} ligger for langt ude i fremtiden")
    return d


def lift_row(ctx, tid, lid):
    r = ctx.conn.execute("SELECT * FROM lifts WHERE id=? AND team_id=?", (int(lid), int(tid))).fetchone()
    if not r:
        raise ApiError(404, "Turen findes ikke")
    return r


def lift_text(r):
    return f"{r['origin']} → {r['dest']}, {dt.date.fromisoformat(r['date']).strftime('%d.%m.%Y')} kl. {r['time']}" + (f", {r['pax']} personer" if r["pax"] > 1 else "")


def lift_mail(ctx, user_id, subject, body):
    u = ctx.conn.execute("SELECT email FROM users WHERE id=? AND active=1", (user_id,)).fetchone()
    if u:
        ctx.mails.append((u["email"], subject, body))  # aldrig telefonnumre i mails


def lift_subscribers(ctx, tid, exclude):
    return [r["user_id"] for r in ctx.conn.execute(
        "SELECT s.user_id FROM lift_subs s JOIN memberships m ON m.team_id=s.team_id AND m.user_id=s.user_id WHERE s.team_id=?", (int(tid),))
        if r["user_id"] != exclude]


def r_lifts(ctx, tid):
    team, _ = need_member(ctx, tid)
    users = {r["id"]: r for r in ctx.conn.execute("SELECT id,name,email,phone FROM users")}
    uinfo = lambda i: ({"id": i, "name": users[i]["name"] or users[i]["email"], "phone": users[i]["phone"]} if i in users else None)  # noqa: E731
    rows = ctx.conn.execute("SELECT * FROM lifts WHERE team_id=? AND status='open' AND date>=? ORDER BY date,time,id",
                            (team["id"], today().isoformat())).fetchall()
    sub = ctx.conn.execute("SELECT 1 FROM lift_subs WHERE team_id=? AND user_id=?", (team["id"], ctx.user["id"])).fetchone()
    return {"subscribed": bool(sub), "lifts": [
        {"id": r["id"], "pair": r["pair_id"], "leg": r["leg"], "origin": r["origin"], "dest": r["dest"], "date": r["date"], "time": r["time"],
         "pax": r["pax"], "note": r["note"], "requester": uinfo(r["user_id"]), "driver": uinfo(r["driver_id"]) if r["driver_id"] else None}
        for r in rows]}


def r_lift_create(ctx, tid):
    team, _ = need_member(ctx, tid)
    b = ctx.body
    origin, dest = clean_place(b.get("origin"), "Fra"), clean_place(b.get("dest"), "Til")
    d = lift_date(b.get("date"))
    t = clean_time(b.get("time"))
    if not t:
        raise ApiError(400, "Skriv tidspunktet som tt:mm, fx 17:00")
    pax = as_int(b.get("pax") or 1, "Antal personer", 1, 6)
    note = " ".join(str(b.get("note", "")).split())[:200]
    legs = [("ud", origin, dest, d, t)]
    rt = clean_time(b.get("return_time"))
    if rt:
        rd = lift_date(b.get("return_date") or d.isoformat(), "Returdato")
        if (rd, rt) <= (d, t):
            raise ApiError(400, "Returen skal ligge efter udturen")
        legs.append(("retur", dest, origin, rd, rt))
    n_open = ctx.conn.execute("SELECT COUNT(*) FROM lifts WHERE team_id=? AND user_id=? AND status='open' AND date>=?",
                              (team["id"], ctx.user["id"], today().isoformat())).fetchone()[0]
    if n_open + len(legs) > 30:
        raise ApiError(400, "Du har for mange åbne ønsker – slet nogle først")
    pair = secrets.token_hex(6)
    who = ctx.user["name"] or ctx.user["email"]
    lines = []
    for leg, o, de, dd, tt in legs:
        ctx.conn.execute("INSERT INTO lifts(team_id,pair_id,leg,user_id,origin,dest,date,time,pax,note,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (team["id"], pair, leg, ctx.user["id"], o, de, dd.isoformat(), tt, pax, note, now()))
        lines.append(f"{'Udtur' if leg == 'ud' else 'Retur'}: {o} → {de}, {dd.strftime('%d.%m.%Y')} kl. {tt}")
    audit(ctx, tid, "tur_ønsket", f"{origin} → {dest}, {d.isoformat()} {t}" + (" (tur/retur)" if rt else ""))
    for uid in lift_subscribers(ctx, tid, ctx.user["id"]):
        lift_mail(ctx, uid, f"Samkørsel: {who} ønsker kørsel ({team['name']})",
                  f"Hej\n\n{who} ønsker at blive kørt:\n" + "\n".join(lines) + (f"\n{note}" if note else "") +
                  f"\n\nKan du tage turen? Det kan du under «Vi henter hinanden»: {BASE_URL}/\n\n(Du får denne mail, fordi du abonnerer på nye ture. Du kan slå det fra under «Vi henter hinanden».)\n")
    return {"ok": True, "legs": len(legs)}


def r_lift_take(ctx, tid, lid):
    team, _ = need_member(ctx, tid)
    r = lift_row(ctx, tid, lid)
    if r["status"] != "open":
        raise ApiError(409, "Turen er aflyst")
    if r["user_id"] == ctx.user["id"]:
        raise ApiError(400, "Du kan ikke tage din egen tur")
    if dt.date.fromisoformat(r["date"]) < today():
        raise ApiError(400, "Turen ligger i fortiden")
    cur = ctx.conn.execute("UPDATE lifts SET driver_id=? WHERE id=? AND driver_id IS NULL AND status='open'", (ctx.user["id"], r["id"]))
    if cur.rowcount != 1:
        raise ApiError(409, "Nogen nåede at tage turen først")
    who = ctx.user["name"] or ctx.user["email"]
    audit(ctx, tid, "tur_taget", lift_text(r))
    lift_mail(ctx, r["user_id"], f"Samkørsel: {who} kører dig ({team['name']})",
              f"Hej\n\n{who} har taget din tur: {lift_text(r)}.\n\nSe kontaktoplysninger i appen: {BASE_URL}/\n")
    return {"ok": True}


def r_lift_release(ctx, tid, lid):
    team, _ = need_member(ctx, tid)
    r = lift_row(ctx, tid, lid)
    if r["driver_id"] != ctx.user["id"]:
        raise ApiError(403, "Det er ikke din tur")
    ctx.conn.execute("UPDATE lifts SET driver_id=NULL WHERE id=?", (r["id"],))
    who = ctx.user["name"] or ctx.user["email"]
    audit(ctx, tid, "tur_frigivet", lift_text(r))
    lift_mail(ctx, r["user_id"], f"Samkørsel: {who} kan alligevel ikke køre dig ({team['name']})",
              f"Hej\n\n{who} kan alligevel ikke tage turen {lift_text(r)}. Den er åben igen, så en anden kan tage den.\n\n{BASE_URL}/\n")
    for uid in lift_subscribers(ctx, tid, r["user_id"]):
        if uid != ctx.user["id"]:
            lift_mail(ctx, uid, f"Samkørsel: en tur mangler chauffør ({team['name']})",
                      f"Hej\n\nTuren {lift_text(r)} har igen brug for en chauffør.\n\n{BASE_URL}/\n")
    return {"ok": True}


def r_lift_cancel(ctx, tid, lid):
    team, role = need_member(ctx, tid)
    r = lift_row(ctx, tid, lid)
    if r["user_id"] != ctx.user["id"] and role != "admin":
        raise ApiError(403, "Kun den, der ønsker turen, eller en administrator kan slette den")
    rows = [r]
    if ctx.query.get("pair") == "1":
        rows = ctx.conn.execute("SELECT * FROM lifts WHERE team_id=? AND pair_id=? AND status='open'", (team["id"], r["pair_id"])).fetchall()
    who = ctx.user["name"] or ctx.user["email"]
    for x in rows:
        ctx.conn.execute("UPDATE lifts SET status='cancelled' WHERE id=?", (x["id"],))
        audit(ctx, tid, "tur_aflyst", lift_text(x))
        if x["driver_id"] and x["driver_id"] != ctx.user["id"]:
            lift_mail(ctx, x["driver_id"], f"Samkørsel: en tur du skulle køre er aflyst ({team['name']})",
                      f"Hej\n\n{who} har aflyst turen {lift_text(x)}. Du skal ikke længere køre den.\n\n{BASE_URL}/\n")
    return {"ok": True, "cancelled": len(rows)}


def r_lift_subscribe(ctx, tid):
    team, _ = need_member(ctx, tid)
    if ctx.body.get("subscribed"):
        ctx.conn.execute("INSERT OR IGNORE INTO lift_subs(team_id,user_id) VALUES (?,?)", (team["id"], ctx.user["id"]))
    else:
        ctx.conn.execute("DELETE FROM lift_subs WHERE team_id=? AND user_id=?", (team["id"], ctx.user["id"]))
    return {"ok": True}


def lifts_member_left(ctx, tid, uid):
    """Et medlem forlader aktiviteten: egne ønsker aflyses, og ture medlemmet skulle køre, åbnes igen (med besked)."""
    ctx.conn.execute("DELETE FROM lift_subs WHERE team_id=? AND user_id=?", (int(tid), uid))
    for x in ctx.conn.execute("SELECT * FROM lifts WHERE team_id=? AND status='open' AND date>=? AND (user_id=? OR driver_id=?)",
                              (int(tid), today().isoformat(), uid, uid)).fetchall():
        if x["user_id"] == uid:
            ctx.conn.execute("UPDATE lifts SET status='cancelled' WHERE id=?", (x["id"],))
            if x["driver_id"]:
                lift_mail(ctx, x["driver_id"], "Samkørsel: en tur du skulle køre er aflyst", f"Hej\n\nTuren {lift_text(x)} er aflyst.\n\n{BASE_URL}/\n")
        else:
            ctx.conn.execute("UPDATE lifts SET driver_id=NULL WHERE id=?", (x["id"],))
            lift_mail(ctx, x["user_id"], "Samkørsel: din tur mangler igen chauffør",
                      f"Hej\n\nChaufføren til {lift_text(x)} er ikke længere med i aktiviteten. Turen er åben igen.\n\n{BASE_URL}/\n")


def team_maps(conn, team_id):
    """Barnenavne og forældre (til fordeling)."""
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id,name FROM children WHERE team_id=?", (team_id,))}
    parents = {}
    for r in conn.execute("SELECT uc.child_id,uc.user_id FROM user_children uc JOIN children c ON c.id=uc.child_id "
                          "WHERE c.team_id=?", (team_id,)):
        parents.setdefault(r["child_id"], set()).add(r["user_id"])
    return names, parents


def cancel_cars(ctx, car_ids, reason):
    """Fjerner biler, forsøger at flytte børnene til andre biler samme dag/retning, og underretter berørte forældre og administratorer.
    Mails køes og sendes først efter commit. Returnerer {"moved": n, "missing": n}."""
    conn, moved, missing, notes = ctx.conn, 0, 0, {}
    for car_id in car_ids:
        car = conn.execute("SELECT c.*, u.name AS dname, u.email AS demail, t.name AS tname FROM cars c "
                           "JOIN users u ON u.id=c.user_id JOIN teams t ON t.id=c.team_id WHERE c.id=?", (car_id,)).fetchone()
        if not car:
            continue
        kids = [r["child_id"] for r in conn.execute("SELECT child_id FROM riders WHERE car_id=? ORDER BY rowid", (car_id,))]
        conn.execute("DELETE FROM cars WHERE id=?", (car_id,))
        team = conn.execute("SELECT * FROM teams WHERE id=?", (car["team_id"],)).fetchone()
        names, parents = team_maps(conn, team["id"])
        if kids:
            allocate_slot(conn, team, car["week"], car["day"], car["dir"], kids, names, parents)
        slot = f"{DAYNAMES[car['day']]} {'aflevering' if car['dir'] == 'aflever' else 'hentning'}, uge {int(car['week'][6:])}"
        driver = car["dname"] or car["demail"]
        for k in kids:
            now_in = conn.execute("SELECT u.name AS n FROM riders r JOIN cars c ON c.id=r.car_id JOIN users u ON u.id=c.user_id "
                                  "WHERE r.child_id=? AND c.team_id=? AND c.week=? AND c.day=? AND c.dir=?",
                                  (k, team["id"], car["week"], car["day"], car["dir"])).fetchone()
            moved, missing = moved + bool(now_in), missing + (not now_in)
            line = (f"{names[k]} er flyttet til {now_in['n']}s bil." if now_in else f"{names[k]} mangler nu plads.")
            for pid in parents.get(k, ()):
                notes.setdefault(pid, []).append(f"{slot} i {car['tname']}: {driver} har aflyst. {line}")
            if not now_in:
                notes.setdefault("admin", []).append(f"{slot} i {car['tname']}: {names[k]} mangler plads efter aflysning ({driver}).")
        audit(ctx, team["id"], "bil_aflyst", f"{driver}: {slot}; {len(kids)} børn; {reason}")
    for who, lines in notes.items():
        if who == "admin":
            rows = conn.execute("SELECT u.email FROM memberships m JOIN users u ON u.id=m.user_id "
                                "WHERE m.team_id=? AND m.role='admin' AND u.active=1", (team["id"],)).fetchall()
        else:
            rows = conn.execute("SELECT email FROM users WHERE id=? AND active=1", (who,)).fetchall()
        for r in rows:
            ctx.mails.append((r["email"], "Samkørsel: ændring i kørsel", "Hej\n\n" + "\n".join(lines) +
                              f"\n\nSe planen: {BASE_URL}/\n"))
    return {"moved": moved, "missing": missing}


def allocate_slot(conn, team, week, day, dr, needing, names, parents):
    """Placér børn med behov, der endnu ikke sidder i en bil. Flytter aldrig børn, der allerede er placeret."""
    cars = []
    seat_kids = {r["id"] for r in conn.execute("SELECT id FROM children WHERE team_id=? AND needs_seat=1", (team["id"],))}
    for c in conn.execute("SELECT c.id,c.user_id,c.seats,v.seat_kits FROM cars c JOIN vehicles v ON v.id=c.vehicle_id "
                          "WHERE c.team_id=? AND c.week=? AND c.day=? AND c.dir=? ORDER BY c.id", (team["id"], week, day, dr)):
        n = conn.execute("SELECT COUNT(*) FROM riders WHERE car_id=?", (c["id"],)).fetchone()[0]
        used = conn.execute("SELECT COUNT(*) FROM riders r JOIN children ch ON ch.id=r.child_id WHERE r.car_id=? AND ch.needs_seat=1",
                            (c["id"],)).fetchone()[0]
        cars.append({"id": c["id"], "user": c["user_id"], "free": c["seats"] - n, "kits": c["seat_kits"] - used})
    riding = {r["child_id"] for r in conn.execute(
        "SELECT r.child_id FROM riders r JOIN cars c ON c.id=r.car_id "
        "WHERE c.team_id=? AND c.week=? AND c.day=? AND c.dir=?", (team["id"], week, day, dr))}
    # Retfærdighed: hvem har kørt flest børn indtil nu (bruges kun som tiebreaker, aldrig til at overtrumfe plads og søskende)
    load = {r["user_id"]: r["n"] for r in conn.execute(
        "SELECT c.user_id, COUNT(*) AS n FROM riders r JOIN cars c ON c.id=r.car_id WHERE c.team_id=? GROUP BY c.user_id", (team["id"],))}
    for c in cars:
        c["load"] = load.get(c["user"], 0)
    todo = sorted((c for c in needing if c not in riding), key=lambda c: (names[c].lower(), c))
    placed = 0

    def can(cid, car):  # plads, og autostol/pude hvis barnet skal have det (hård begrænsning)
        return car["free"] > 0 and (cid not in seat_kids or car["kits"] > 0)

    def put(cid, car):
        nonlocal placed
        conn.execute("INSERT INTO riders(car_id,child_id) VALUES (?,?)", (car["id"], cid))
        car["free"] -= 1
        car["kits"] -= cid in seat_kids
        placed += 1

    # 1) børn i deres egen forælders bil
    rest = []
    for cid in todo:
        own = next((c for c in cars if can(cid, c) and c["user"] in parents.get(cid, ())), None)
        put(cid, own) if own else rest.append(cid)
    # 2) resten: søskende/børn med samme forældre samles og lægges i den bil, hvor de passer bedst
    groups = []
    for cid in rest:
        grp = next((g for g in groups if any(parents.get(cid, set()) & parents.get(o, set()) for o in g)), None)
        grp.append(cid) if grp else groups.append([cid])
    groups.sort(key=lambda g: (-len(g), names[g[0]].lower()))
    for g in groups:
        fits = [c for c in cars if c["free"] >= len(g) and c["kits"] >= sum(k in seat_kids for k in g)]
        if fits:
            car = min(fits, key=lambda c: (c["free"], c["load"], c["id"]))
            for cid in g:
                put(cid, car)
        else:
            for cid in g:
                open_cars = [c for c in cars if can(cid, c)]
                if open_cars:
                    put(cid, max(open_cars, key=lambda c: (c["free"], -c["load"], -c["id"])))
    return placed, len(todo) - placed


def r_allocate(ctx, tid):
    """Fordel automatisk børn med behov, der mangler plads, på ugens biler (hele ugen eller én dag/retning)."""
    team, _ = need_member(ctx, tid)
    frozen_gate(ctx, team)
    week = week_key(ctx.body.get("week"))
    if not week_active(team["weeks"], week):
        raise ApiError(400, "Aktiviteten kører ikke i den uge")
    day = ctx.body.get("day")
    day = None if day in (None, "") else as_int(day, "Dag", 0, 6)
    dr = ctx.body.get("dir") or None
    if dr is not None and dr not in DIRS:
        raise ApiError(400, "Ugyldig retning")
    conn = ctx.conn
    names, parents = team_maps(conn, team["id"])
    needs = effective_needs(conn, team, week)
    placed = missing = 0
    for d, r in sorted({(n[1], n[2]) for n in needs}):
        if (day is not None and d != day) or (dr and r != dr):
            continue
        p, m = allocate_slot(conn, team, week, d, r, [n[0] for n in needs if n[1] == d and n[2] == r], names, parents)
        placed, missing = placed + p, missing + m
    if placed:
        audit(ctx, team["id"], "fordelt", f"uge {week}: {placed} børn placeret automatisk")
        frozen_notify(ctx, team, f"Automatisk fordeling uge {int(week[6:])}: {placed} børn placeret, {missing} mangler stadig plads")
    return {"placed": placed, "missing": missing}


def r_upsert_car(ctx, tid):
    team, _ = need_member(ctx, tid)
    frozen_gate(ctx, team)
    b = ctx.body
    week = str(b.get("week", ""))
    if not WEEK_RE.match(week):
        raise ApiError(400, "Ugyldig uge")
    if not week_active(team["weeks"], week):
        raise ApiError(400, "Aktiviteten kører ikke i den uge")
    day = as_int(b.get("day"), "Dag", 0, 6)
    if day not in days_list(team["days"]):
        raise ApiError(400, "Aktiviteten kører ikke den dag")
    if b.get("dir") not in DIRS:
        raise ApiError(400, "Ugyldig retning")
    veh = ctx.conn.execute("SELECT * FROM vehicles WHERE id=? AND user_id=?",
                           (as_int(b.get("vehicle_id"), "Bil", 1, 10**9), ctx.user["id"])).fetchone()
    if not veh:
        raise ApiError(404, "Du har ikke den bil. Opret den under Mine biler.")
    seats = as_int(b.get("seats"), "Antal pladser", 1, 8)
    if seats > veh["capacity"]:
        raise ApiError(400, f"{veh['name']} har kun plads til {veh['capacity']}")
    note = " ".join(str(b.get("note", "")).split())[:200]
    ex = ctx.conn.execute("SELECT id FROM cars WHERE team_id=? AND week=? AND day=? AND dir=? AND vehicle_id=?",
                          (team["id"], week, day, b["dir"], veh["id"])).fetchone()
    if ex:
        n = ctx.conn.execute("SELECT COUNT(*) FROM riders WHERE car_id=?", (ex["id"],)).fetchone()[0]
        if seats < n:
            raise ApiError(400, f"Der er allerede {n} med i bilen")
        ctx.conn.execute("UPDATE cars SET seats=?, note=? WHERE id=?", (seats, note, ex["id"]))
        frozen_notify(ctx, team, f"Bil ændret: {ctx.user['name'] or ctx.user['email']}, {DAYNAMES[day]} {b['dir']}, uge {int(week[6:])}, {seats} pladser")
        return {"id": ex["id"]}
    cur = ctx.conn.execute("INSERT INTO cars(team_id,week,day,dir,user_id,vehicle_id,seats,note) VALUES (?,?,?,?,?,?,?,?)",
                           (team["id"], week, day, b["dir"], ctx.user["id"], veh["id"], seats, note))
    audit(ctx, team["id"], "bil_oprettet", f"{ctx.user['name'] or ctx.user['email']}: {DAYNAMES[day]} {b['dir']}, uge {int(week[6:])}")
    frozen_notify(ctx, team, f"Ny bil: {ctx.user['name'] or ctx.user['email']} kører {DAYNAMES[day]} {'aflevering' if b['dir'] == 'aflever' else 'hentning'}, uge {int(week[6:])}")
    return {"id": cur.lastrowid}


def r_copy_week(ctx, tid):
    """Kopiér brugerens egne biler fra en uge til en anden (uden passagerer), så man ikke skal oprette dem forfra hver uge."""
    team, _ = need_member(ctx, tid)
    frozen_gate(ctx, team)
    src, dst = week_key(ctx.body.get("from"), "Fra-uge"), week_key(ctx.body.get("to"), "Til-uge")
    if src == dst:
        raise ApiError(400, "Vælg to forskellige uger")
    if not week_active(team["weeks"], dst):
        raise ApiError(400, "Aktiviteten kører ikke i den uge")
    days = set(days_list(team["days"]))
    copied = 0
    for c in ctx.conn.execute("SELECT c.*, v.capacity FROM cars c JOIN vehicles v ON v.id=c.vehicle_id "
                              "WHERE c.team_id=? AND c.week=? AND c.user_id=?", (team["id"], src, ctx.user["id"])).fetchall():
        if c["day"] not in days:
            continue
        cur = ctx.conn.execute(
            "INSERT OR IGNORE INTO cars(team_id,week,day,dir,user_id,vehicle_id,seats,note) VALUES (?,?,?,?,?,?,?,?)",
            (team["id"], dst, c["day"], c["dir"], ctx.user["id"], c["vehicle_id"], min(c["seats"], c["capacity"]), c["note"]))
        copied += cur.rowcount
    if copied:
        frozen_notify(ctx, team, f"{ctx.user['name'] or ctx.user['email']} har kopieret {copied} bil(er) til uge {int(dst[6:])}")
    return {"copied": copied}


def car_in_team(ctx, tid, car_id):
    car = ctx.conn.execute("SELECT * FROM cars WHERE id=? AND team_id=?", (int(car_id), int(tid))).fetchone()
    if not car:
        raise ApiError(404, "Bilen findes ikke")
    return car


def r_del_car(ctx, tid, car_id):
    team, role = need_member(ctx, tid)
    car = car_in_team(ctx, tid, car_id)
    if car["user_id"] != ctx.user["id"] and role != "admin":
        raise ApiError(403, "Kun chaufføren eller aktivitetens administrator kan fjerne bilen")
    frozen_gate(ctx, team)
    drv = ctx.conn.execute("SELECT COALESCE(NULLIF(name,''),email) AS n FROM users WHERE id=?", (car["user_id"],)).fetchone()["n"]
    res = cancel_cars(ctx, [car["id"]], "fjernet af " + ("chaufføren" if car["user_id"] == ctx.user["id"] else "administrator"))
    frozen_notify(ctx, team, f"Bil aflyst: {drv}, {DAYNAMES[car['day']]} {'aflevering' if car['dir'] == 'aflever' else 'hentning'}, uge {int(car['week'][6:])} "
                  f"({res['moved']} børn flyttet, {res['missing']} mangler plads)")
    return {"ok": True, **res}


def r_add_rider(ctx, tid, car_id):
    team, _ = need_member(ctx, tid)
    frozen_gate(ctx, team)
    car = car_in_team(ctx, tid, car_id)
    cid = as_int(ctx.body.get("child_id"), "Barn", 1, 10**9)
    child = ctx.conn.execute("SELECT * FROM children WHERE id=? AND team_id=?", (cid, int(tid))).fetchone()
    if not child:
        raise ApiError(404, "Barnet findes ikke")
    if not ctx.conn.execute("SELECT 1 FROM riders WHERE car_id=? AND child_id=?", (car["id"], cid)).fetchone():
        n = ctx.conn.execute("SELECT COUNT(*) FROM riders WHERE car_id=?", (car["id"],)).fetchone()[0]
        if n >= car["seats"]:
            raise ApiError(400, "Bilen er fuld")
        if child["needs_seat"]:
            kits = ctx.conn.execute("SELECT seat_kits FROM vehicles WHERE id=?", (car["vehicle_id"],)).fetchone()["seat_kits"]
            used = ctx.conn.execute("SELECT COUNT(*) FROM riders r JOIN children ch ON ch.id=r.child_id "
                                    "WHERE r.car_id=? AND ch.needs_seat=1", (car["id"],)).fetchone()[0]
            if used >= kits:
                raise ApiError(400, f"{child['name']} skal have autostol eller pude, og bilen har ikke flere")
        ctx.conn.execute(
            "DELETE FROM riders WHERE child_id=? AND car_id IN "
            "(SELECT id FROM cars WHERE team_id=? AND week=? AND day=? AND dir=?)",
            (cid, car["team_id"], car["week"], car["day"], car["dir"]))
        ctx.conn.execute("INSERT INTO riders(car_id,child_id) VALUES (?,?)", (car["id"], cid))
        audit(ctx, car["team_id"], "barn_i_bil", f"{child['name']}: {DAYNAMES[car['day']]} {car['dir']}, uge {int(car['week'][6:])}")
        frozen_notify(ctx, team, f"{child['name']} er sat i en bil: {DAYNAMES[car['day']]} {'aflevering' if car['dir'] == 'aflever' else 'hentning'}, uge {int(car['week'][6:])}")
    return {"ok": True}


def r_del_rider(ctx, tid, car_id, child_id):
    team, _ = need_member(ctx, tid)
    frozen_gate(ctx, team)
    car = car_in_team(ctx, tid, car_id)
    ch = ctx.conn.execute("SELECT name FROM children WHERE id=? AND team_id=?", (int(child_id), int(tid))).fetchone()
    ctx.conn.execute("DELETE FROM riders WHERE car_id=? AND child_id=?", (car["id"], int(child_id)))
    audit(ctx, car["team_id"], "barn_ud_af_bil", f"barn {int(child_id)}: {DAYNAMES[car['day']]} {car['dir']}, uge {int(car['week'][6:])}")
    if ch:
        frozen_notify(ctx, team, f"{ch['name']} er taget ud af en bil: {DAYNAMES[car['day']]} {'aflevering' if car['dir'] == 'aflever' else 'hentning'}, uge {int(car['week'][6:])}")
    return {"ok": True}


def r_child_seat(ctx, tid, cid):
    """Barnet skal have autostol/pude: forældre og aktivitetens administratorer."""
    _, role = need_member(ctx, tid)
    child_in_team(ctx, tid, cid)
    if not may_edit_child(ctx, role, int(cid)):
        raise ApiError(403, "Kun barnets forældre og aktivitetens administratorer kan ændre det")
    ctx.conn.execute("UPDATE children SET needs_seat=? WHERE id=?", (1 if ctx.body.get("needs_seat") else 0, int(cid)))
    return {"ok": True}


def r_child_address(ctx, tid, cid):
    """Afhentningsadresse pr. barn. Kun forældre og administratorer kan sætte den; se r_week for hvem der kan læse den."""
    _, role = need_member(ctx, tid)
    child_in_team(ctx, tid, cid)
    if not may_edit_child(ctx, role, int(cid)):
        raise ApiError(403, "Kun barnets forældre og aktivitetens administratorer kan ændre det")
    addr = " ".join(str(ctx.body.get("address", "")).split())
    if len(addr) > 120:
        raise ApiError(400, "Adressen er for lang")
    ctx.conn.execute("UPDATE children SET address=? WHERE id=?", (addr, int(cid)))
    audit(ctx, tid, "adresse_ændret", f"barn {int(cid)}")  # selve adressen skrives aldrig i loggen
    return {"ok": True}


def r_import_children(ctx, tid):
    """CSV/tekst: «Navn» eller «Navn;forælder@mail» pr. linje. Eksisterende børn springes over; forælder kobles kun, hvis mailen er medlem."""
    team = need_manage(ctx, tid)
    lines = [ln for ln in str(ctx.body.get("text", "")).replace("\ufeff", "").splitlines() if ln.strip()]
    if lines and re.match(r"^\s*(navn|name|barn)\b", lines[0], re.I):
        lines = lines[1:]
    if not lines:
        raise ApiError(400, "Der er ingen børn i teksten")
    if len(lines) > 150:
        raise ApiError(400, "Højst 150 børn ad gangen")
    added, skipped, linked, unknown = [], [], 0, []
    for ln in lines:
        parts = [x.strip() for x in re.split(r"[;\t]|,(?=\s*\S+@)", ln)]
        name = clean_name(parts[0], "Navn", 80)
        if len(name.split()) < 2:
            raise ApiError(400, f"Skriv både fornavn og efternavn: {name}")
        cur = ctx.conn.execute("INSERT OR IGNORE INTO children(team_id,name) VALUES (?,?)", (team["id"], name))
        if cur.rowcount:
            add_default_needs(ctx.conn, cur.lastrowid)
            added.append(name)
            cid = cur.lastrowid
        else:
            skipped.append(name)
            cid = ctx.conn.execute("SELECT id FROM children WHERE team_id=? AND name=?", (team["id"], name)).fetchone()["id"]
        for em in parts[1:]:
            em = em.strip().lower()
            if not em:
                continue
            u = ctx.conn.execute("SELECT u.id FROM users u JOIN memberships m ON m.user_id=u.id AND m.team_id=? WHERE lower(u.email)=?",
                                 (team["id"], em)).fetchone()
            if u:
                linked += ctx.conn.execute("INSERT OR IGNORE INTO user_children(user_id,child_id) VALUES (?,?)", (u["id"], cid)).rowcount
            else:
                unknown.append(em)
    audit(ctx, tid, "børn_importeret", f"{len(added)} nye, {len(skipped)} fandtes")
    return {"added": len(added), "skipped": len(skipped), "linked": linked, "unknown_emails": sorted(set(unknown))}


def r_transfer(ctx, tid):
    """Overdrag administratorrollen: modtageren bliver administrator, og den, der overdrager, bliver almindeligt medlem."""
    team, role = need_member(ctx, tid)
    if role != "admin":
        raise ApiError(403, "Kun aktivitetens administrator kan overdrage rollen")
    uid = as_int(ctx.body.get("user_id"), "Medlem", 1, 10**9)
    if uid == ctx.user["id"]:
        raise ApiError(400, "Vælg et andet medlem")
    tgt = ctx.conn.execute("SELECT u.email,u.name FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.team_id=? AND u.id=? AND u.active=1",
                           (team["id"], uid)).fetchone()
    if not tgt:
        raise ApiError(404, "Medlemmet findes ikke")
    ctx.conn.execute("UPDATE memberships SET role='admin' WHERE team_id=? AND user_id=?", (team["id"], uid))
    ctx.conn.execute("UPDATE memberships SET role='member' WHERE team_id=? AND user_id=?", (team["id"], ctx.user["id"]))
    who = ctx.user["name"] or ctx.user["email"]
    audit(ctx, tid, "administrator_overdraget", f"til {tgt['name'] or tgt['email']}")
    ctx.mails.append((tgt["email"], f"Samkørsel: du er nu administrator af {team['name']}",
                      f"Hej\n\n{who} har overdraget administratorrollen for {team['name']} til dig.\n\n{BASE_URL}/\n"))
    return {"ok": True}


def r_set_km(ctx, tid):
    team = need_manage(ctx, tid)
    km = as_int(ctx.body.get("km") or 0, "Kilometer", 0, 500)
    ctx.conn.execute("UPDATE teams SET km=? WHERE id=?", (km, team["id"]))
    return {"ok": True}


def r_economy(ctx, tid):
    """Valgfrit kørselsregnskab: gennemførte ture (dato passeret) pr. chauffør × aktivitetens km pr. tur. Administratorer ser alle, andre kun sig selv."""
    team, role = need_member(ctx, tid)
    rows = {}
    for c in ctx.conn.execute("SELECT c.id,c.week,c.day,c.user_id,COALESCE(NULLIF(u.name,''),u.email) AS name,"
                              "(SELECT COUNT(*) FROM riders r WHERE r.car_id=c.id AND r.status!='noshow') AS kids "
                              "FROM cars c JOIN users u ON u.id=c.user_id WHERE c.team_id=?", (team["id"],)):
        d = car_date(c["week"], c["day"])
        if not d or d > today():
            continue
        x = rows.setdefault(c["user_id"], {"user_id": c["user_id"], "name": c["name"], "rides": 0, "children": 0})
        x["rides"] += 1
        x["children"] += c["kids"]
    out = []
    for x in rows.values():
        x["km"] = x["rides"] * team["km"]
        if role == "admin" or x["user_id"] == ctx.user["id"]:
            out.append(x)
    out.sort(key=lambda x: (-x["rides"], x["name"].lower()))
    return {"km_per_ride": team["km"], "rows": out, "all_visible": role == "admin"}


def r_absence(ctx, tid):
    """Fravær for en hel uge: barnet har ikke behov for kørsel og fjernes fra ugens biler. Chaufførerne får besked."""
    team, role = need_member(ctx, tid)
    frozen_gate(ctx, team)
    week = week_key(ctx.body.get("week"))
    cid = as_int(ctx.body.get("child_id"), "Barn", 1, 10**9)
    child = child_in_team(ctx, tid, cid)
    if not may_edit_child(ctx, role, cid):
        raise ApiError(403, "Kun barnets forældre og aktivitetens administratorer kan registrere fravær")
    if not ctx.body.get("absent"):
        ctx.conn.execute("DELETE FROM absences WHERE child_id=? AND week=?", (cid, week))
        audit(ctx, tid, "fravær_fjernet", f"{child['name']}, uge {int(week[6:])}")
        return {"ok": True}
    ctx.conn.execute("INSERT OR IGNORE INTO absences(child_id,week) VALUES (?,?)", (cid, week))
    cars = ctx.conn.execute("SELECT c.id,c.day,c.dir,c.user_id FROM cars c JOIN riders r ON r.car_id=c.id "
                            "WHERE c.team_id=? AND c.week=? AND r.child_id=?", (team["id"], week, cid)).fetchall()
    for c in cars:
        ctx.conn.execute("DELETE FROM riders WHERE car_id=? AND child_id=?", (c["id"], cid))
        for u in ctx.conn.execute("SELECT email FROM users WHERE id=? AND active=1", (c["user_id"],)):
            ctx.mails.append((u["email"], "Samkørsel: barn er fraværende",
                              f"{child['name']} er fraværende i uge {int(week[6:])} ({DAYNAMES[c['day']]} "
                              f"{'aflevering' if c['dir'] == 'aflever' else 'hentning'}) og er taget af din bil.\n\n{BASE_URL}/\n"))
    audit(ctx, tid, "fravær", f"{child['name']}, uge {int(week[6:])}")
    frozen_notify(ctx, team, f"{child['name']} er fraværende i uge {int(week[6:])} og er taget af {len(cars)} bil(er)")
    return {"ok": True, "removed": len(cars)}


def csv_cell(v):
    v = str(v if v is not None else "")
    if v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        v = "'" + v  # forhindrer formler i regneark
    return '"' + v.replace('"', '""') + '"'


def r_export(ctx, tid):
    """Børn og medlemmer som CSV (kun administratorer)."""
    team = need_manage(ctx, tid)
    names, parents = team_maps(ctx.conn, team["id"])
    users = {r["id"]: r["name"] or r["email"] for r in ctx.conn.execute(
        "SELECT u.id,u.name,u.email FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.team_id=?", (team["id"],))}
    rows = [["Type", "Navn", "E-mail", "Telefon", "Rolle / forældre"]]
    for cid, n in sorted(names.items(), key=lambda x: x[1].lower()):
        rows.append(["Barn", n, "", "", "; ".join(sorted(users.get(p, "") for p in parents.get(cid, ())))])
    for r in ctx.conn.execute("SELECT u.name,u.email,u.phone,m.role FROM memberships m JOIN users u ON u.id=m.user_id "
                              "WHERE m.team_id=? ORDER BY u.name COLLATE NOCASE", (team["id"],)):
        rows.append(["Medlem", r["name"], r["email"], r["phone"], r["role"]])
    audit(ctx, tid, "eksport", "børn og medlemmer som CSV")
    return {"filename": "samkorsel-" + re.sub(r"[^\w-]+", "-", team["name"]).strip("-").lower() + ".csv",
            "csv": "\ufeff" + "\r\n".join(";".join(csv_cell(c) for c in row) for row in rows) + "\r\n"}


def r_invite_many(ctx, tid):
    need_manage(ctx, tid)
    emails = [e for e in re.split(r"[\s,;]+", str(ctx.body.get("emails", ""))) if e]
    if not emails:
        raise ApiError(400, "Skriv mindst én e-mailadresse")
    if len(emails) > 50:
        raise ApiError(400, "Højst 50 ad gangen")
    role = ctx.body.get("role", "member")
    out = []
    for e in emails:
        try:
            r = invite_user(ctx, e, "", int(tid), role, False)
            out.append({"email": norm_email(e), "emailed": r["emailed"], "link": r["link"], "error": r["mail_error"]})
        except ApiError as err:
            out.append({"email": e, "error": err.msg, "emailed": False, "link": ""})
    audit(ctx, tid, "masseinvitation", f"{len(emails)} adresser")
    return {"results": out}


def r_copy_season(ctx, tid):
    """Opretter en ny aktivitet til næste sæson med samme indstillinger, børn (med behov) og medlemmer. Biler og uger starter forfra."""
    old = need_manage(ctx, tid)
    name = clean_name(ctx.body.get("name"), "Aktivitetens navn", required=True)
    weeks = parse_weeks(ctx.body.get("weeks"))
    if not weeks:
        raise ApiError(400, "Vælg mindst én uge, aktiviteten kører")
    c = ctx.conn
    new = c.execute("INSERT INTO teams(name,days,weeks) VALUES (?,?,?)", (name, old["days"], weeks)).lastrowid
    for m in c.execute("SELECT user_id,role FROM memberships WHERE team_id=?", (old["id"],)).fetchall():
        c.execute("INSERT OR IGNORE INTO memberships(team_id,user_id,role) VALUES (?,?,?)", (new, m["user_id"], m["role"]))
    c.execute("INSERT OR IGNORE INTO memberships(team_id,user_id,role) VALUES (?,?,'admin')", (new, ctx.user["id"]))
    for r in c.execute("SELECT day,dir,time FROM team_times WHERE team_id=? AND week=''", (old["id"],)).fetchall():
        c.execute("INSERT INTO team_times(team_id,week,day,dir,time) VALUES (?,'',?,?,?)", (new, r["day"], r["dir"], r["time"]))
    for ch in c.execute("SELECT id,name,needs_seat FROM children WHERE team_id=?", (old["id"],)).fetchall():
        nid = c.execute("INSERT INTO children(team_id,name,needs_seat) VALUES (?,?,?)", (new, ch["name"], ch["needs_seat"])).lastrowid
        c.execute("INSERT INTO child_needs(child_id,day,dir) SELECT ?,day,dir FROM child_needs WHERE child_id=?", (nid, ch["id"]))
        c.execute("INSERT INTO user_children(user_id,child_id) SELECT user_id,? FROM user_children WHERE child_id=?", (nid, ch["id"]))
    audit(ctx, new, "kopieret_fra", f"«{old['name']}»")
    return {"id": new}


# ---------- kalender (ICS) og påmindelser ----------
def ics_text(v):
    return str(v).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_ics(conn, user, today_=None):
    """Brugerens kørsler og børns kørsel fra sidste uge og 8 uger frem. Med børnenes fornavne og chaufførens navn (egen kørsel og egne børns kørsel), men aldrig telefonnumre."""
    today_ = today_ or today()
    first = today_ - dt.timedelta(days=7)
    lo, hi = first.isocalendar(), (today_ + dt.timedelta(weeks=8)).isocalendar()
    wk = lambda i: f"{i[0]}-W{i[1]:02d}"  # noqa: E731
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SAEM//Samkorsel//DA", "CALSCALE:GREGORIAN", "X-WR-CALNAME:Samkørsel"]
    mykids = {r["child_id"] for r in conn.execute("SELECT child_id FROM user_children WHERE user_id=?", (user["id"],))}
    cars = conn.execute("SELECT c.*, t.name AS tname, u.name AS dname FROM cars c JOIN teams t ON t.id=c.team_id "
                        "JOIN memberships m ON m.team_id=c.team_id AND m.user_id=? JOIN users u ON u.id=c.user_id "
                        "WHERE t.archived_at='' AND c.week>=? AND c.week<=? ORDER BY c.week,c.day", (user["id"], wk(lo), wk(hi))).fetchall()
    times, count = {}, 0
    for c in cars:
        rrows = conn.execute("SELECT r.child_id, ch.name FROM riders r JOIN children ch ON ch.id=r.child_id WHERE r.car_id=? ORDER BY ch.name", (c["id"],)).fetchall()
        riders = [r["child_id"] for r in rrows]
        names = {r["child_id"]: r["name"] for r in rrows}
        mine_kids = [k for k in riders if k in mykids]
        if c["user_id"] != user["id"] and not mine_kids:
            continue
        d = car_date(c["week"], c["day"])
        if not d:
            continue
        key = (c["team_id"], c["week"])
        if key not in times:
            team = conn.execute("SELECT * FROM teams WHERE id=?", (c["team_id"],)).fetchone()
            times[key] = {(x["day"], x["dir"]): x["time"] for x in team_times(conn, team, c["week"])}
        tm = times[key].get((c["day"], c["dir"]))
        what = "aflevering" if c["dir"] == "aflever" else "hentning"
        if c["user_id"] == user["id"]:
            summ = f"Kører {what}: {c['tname']} ({len(riders)} børn)"
            desc = "Børn med i bilen: " + (", ".join(names[k] for k in riders) if riders else "ingen endnu")
        else:
            kids = ", ".join(names[k] for k in mine_kids)
            summ = f"Kørsel {what}: {kids} ({c['tname']}) med {c['dname'] or 'chauffør'}"
            desc = f"{kids} kører med {c['dname'] or 'chauffør'}"
            others = [names[k] for k in riders if k not in mykids]
            if others:
                desc += ". Også med i bilen: " + ", ".join(others)
        lines += ["BEGIN:VEVENT", f"UID:car{c['id']}-u{user['id']}@samkorsel", f"DTSTAMP:{stamp}", f"SUMMARY:{ics_text(summ)}",
                  f"DESCRIPTION:{ics_text(desc)}"]
        if tm:
            start = dt.datetime.combine(d, dt.time(int(tm[:2]), int(tm[3:])))
            lines += [f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}", f"DTEND:{(start + dt.timedelta(minutes=30)).strftime('%Y%m%dT%H%M%S')}"]
        else:
            lines += [f"DTSTART;VALUE=DATE:{d.strftime('%Y%m%d')}", f"DTEND;VALUE=DATE:{(d + dt.timedelta(days=1)).strftime('%Y%m%d')}"]
        lines += ["END:VEVENT"]
        count += 1
    for x in conn.execute("SELECT l.*, t.name AS tname, ru.name AS rname, du.name AS dname FROM lifts l JOIN teams t ON t.id=l.team_id "
                          "JOIN users ru ON ru.id=l.user_id LEFT JOIN users du ON du.id=l.driver_id "
                          "WHERE l.status='open' AND t.archived_at='' AND l.date>=? AND l.date<=? AND (l.user_id=? OR l.driver_id=?) ORDER BY l.date,l.time",
                          (first.isoformat(), (today_ + dt.timedelta(weeks=8)).isoformat(), user["id"], user["id"])):
        if x["driver_id"] == user["id"]:
            summ, desc = f"Kører {x['rname']}: {x['origin']} → {x['dest']}", f"Du kører {x['rname']} ({x['tname']}), {x['pax']} person(er)"
        else:
            who = f"med {x['dname']}" if x["dname"] else "(mangler chauffør)"
            summ, desc = f"Kørsel {who}: {x['origin']} → {x['dest']}", f"{x['origin']} → {x['dest']} {who} ({x['tname']})"
        start = dt.datetime.combine(dt.date.fromisoformat(x["date"]), dt.time(int(x["time"][:2]), int(x["time"][3:])))
        lines += ["BEGIN:VEVENT", f"UID:lift{x['id']}-u{user['id']}@samkorsel", f"DTSTAMP:{stamp}", f"SUMMARY:{ics_text(summ)}",
                  f"DESCRIPTION:{ics_text(desc)}", f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}",
                  f"DTEND:{(start + dt.timedelta(minutes=30)).strftime('%Y%m%dT%H%M%S')}", "END:VEVENT"]
        count += 1
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n", count


def r_calendar_token(ctx):
    """Opretter (eller nulstiller) brugerens hemmelige kalenderlink. Linket vises kun her."""
    token = secrets.token_urlsafe(24)
    ctx.conn.execute("INSERT OR REPLACE INTO calendar_tokens(user_id,token_hash,created_at) VALUES (?,?,?)",
                     (ctx.user["id"], sha(token), now()))
    return {"url": f"{BASE_URL}/cal/{token}.ics"}


def r_calendar_revoke(ctx):
    ctx.conn.execute("DELETE FROM calendar_tokens WHERE user_id=?", (ctx.user["id"],))
    return {"ok": True}


def send_reminders(when=None):
    """Mail dagen før: kørsler man har ansvar for, børns kørsel og børn uden chauffør. Sendes én gang pr. bruger, aktivitet og dag
    efter REMINDER_HOUR, kun til brugere der ikke har slået påmindelser fra. Returnerer antal mails."""
    when = when or dt.datetime.now()
    if when.hour < REMINDER_HOUR:
        return 0
    tomorrow = when.date() + dt.timedelta(days=1)
    y, w, wd = tomorrow.isocalendar()
    week, day = f"{y}-W{w:02d}", wd - 1
    mails = []
    with closing(db()) as conn, conn:
        for team in conn.execute("SELECT * FROM teams WHERE archived_at=''").fetchall():
            if day not in days_list(team["days"]) or not week_active(team["weeks"], week):
                continue
            names, parents = team_maps(conn, team["id"])
            lines = {}  # bruger -> linjer
            needs = [n for n in effective_needs(conn, team, week) if n[1] == day]
            tmap = {(x["day"], x["dir"]): x["time"] for x in team_times(conn, team, week)}
            riding = {}
            for c in conn.execute("SELECT c.id,c.dir,c.user_id,COALESCE(NULLIF(u.name,''),u.email) AS dn FROM cars c "
                                  "JOIN users u ON u.id=c.user_id WHERE c.team_id=? AND c.week=? AND c.day=?", (team["id"], week, day)):
                kids = [r["child_id"] for r in conn.execute("SELECT child_id FROM riders WHERE car_id=?", (c["id"],))]
                at = f" kl. {tmap[(day, c['dir'])]}" if (day, c["dir"]) in tmap else ""
                what = "aflevering" if c["dir"] == "aflever" else "hentning"
                lines.setdefault(c["user_id"], []).append(f"Du kører {what}{at} ({len(kids)} børn).")
                for k in kids:
                    riding[(k, c["dir"])] = c["dn"]
                    for p in parents.get(k, ()):
                        lines.setdefault(p, []).append(f"{names[k]}: {what}{at} med {c['dn']}.")
            missing = [(k, d_) for k, _, d_ in needs if (k, d_) not in riding]
            for k, d_ in missing:
                what = "aflevering" if d_ == "aflever" else "hentning"
                for p in parents.get(k, ()):
                    lines.setdefault(p, []).append(f"{names[k]} mangler chauffør til {what} i morgen.")
            if missing:
                adm = [r["user_id"] for r in conn.execute("SELECT user_id FROM memberships WHERE team_id=? AND role='admin'", (team["id"],))]
                for a in adm:
                    lines.setdefault(a, []).append(f"{len(missing)} kørsler mangler chauffør i morgen.")
            for uid, ls in lines.items():
                u = conn.execute("SELECT email,remind FROM users WHERE id=? AND active=1", (uid,)).fetchone()
                key = f"{tomorrow.isoformat()}:{team['id']}:{uid}"
                if not u or not u["remind"] or conn.execute("SELECT 1 FROM reminders_sent WHERE key=?", (key,)).fetchone():
                    continue
                conn.execute("INSERT INTO reminders_sent(key,at) VALUES (?,?)", (key, now()))
                mails.append((u["email"], f"Samkørsel i morgen: {team['name']}",
                              "Hej\n\n" + "\n".join(dict.fromkeys(ls)) + f"\n\nSe planen: {BASE_URL}/\n\n"
                              "(Du kan slå påmindelser fra under Konto.)\n"))
        conn.execute("DELETE FROM reminders_sent WHERE at<?", (now() - 14 * 86400,))
    queue_mails(mails)
    return len(mails)


def send_hour_reminders(when=None):
    """Påmindelse senest én time før en tur (kræver, at aktiviteten har et tidspunkt for dagen/retningen): chauffør og børnenes forældre,
    samt chauffør og ønsker på voksenture. Én gang pr. bruger og tur; brugere kan slå påmindelser fra. Returnerer antal mails."""
    when = when or dt.datetime.now()
    day_d = when.date()
    y, w, wd = day_d.isocalendar()
    week, day = f"{y}-W{w:02d}", wd - 1

    def soon(t):
        try:
            start = dt.datetime.combine(day_d, dt.time(int(t[:2]), int(t[3:])))
        except (ValueError, TypeError):
            return False
        return dt.timedelta(0) < start - when <= dt.timedelta(minutes=60)
    mails = []

    def add(conn, uid, key, subject, body):
        u = conn.execute("SELECT email,remind FROM users WHERE id=? AND active=1", (uid,)).fetchone()
        if not u or not u["remind"] or conn.execute("SELECT 1 FROM reminders_sent WHERE key=?", (key,)).fetchone():
            return
        conn.execute("INSERT INTO reminders_sent(key,at) VALUES (?,?)", (key, now()))
        mails.append((u["email"], subject, body + f"\n\n{BASE_URL}/\n\n(Du kan slå påmindelser fra under Konto.)\n"))
    with closing(db()) as conn, conn:
        for team in conn.execute("SELECT * FROM teams WHERE archived_at=''").fetchall():
            if day not in days_list(team["days"]) or not week_active(team["weeks"], week):
                continue
            names, parents = team_maps(conn, team["id"])
            tmap = {(x["day"], x["dir"]): x["time"] for x in team_times(conn, team, week)}
            for c in conn.execute("SELECT id,dir,user_id FROM cars WHERE team_id=? AND week=? AND day=?", (team["id"], week, day)):
                t = tmap.get((day, c["dir"]))
                if not t or not soon(t):
                    continue
                kids = [r["child_id"] for r in conn.execute("SELECT child_id FROM riders WHERE car_id=?", (c["id"],))]
                what = "aflevering" if c["dir"] == "aflever" else "hentning"
                add(conn, c["user_id"], f"h:car{c['id']}:{c['user_id']}:{day_d}", f"Samkørsel: du kører {what} kl. {t}",
                    f"Hej\n\nDu kører {what} i {team['name']} kl. {t}. Børn i bilen: " + (", ".join(sorted(names[k] for k in kids)) or "ingen") + ".")
                for k in kids:
                    for p in parents.get(k, ()):
                        add(conn, p, f"h:car{c['id']}:{p}:{day_d}", f"Samkørsel: {names[k]} skal køres kl. {t}",
                            f"Hej\n\n{names[k]} skal køres ({what}) kl. {t} i {team['name']}.")
        for x in conn.execute("SELECT l.*, t.name AS tname FROM lifts l JOIN teams t ON t.id=l.team_id "
                              "WHERE l.status='open' AND l.date=? AND t.archived_at=''", (day_d.isoformat(),)).fetchall():
            if not soon(x["time"]):
                continue
            if x["driver_id"]:
                add(conn, x["driver_id"], f"h:lift{x['id']}:{x['driver_id']}", f"Samkørsel: du kører kl. {x['time']}",
                    f"Hej\n\nDu kører {lift_text(x)} ({x['tname']}).")
            add(conn, x["user_id"], f"h:lift{x['id']}:{x['user_id']}", f"Samkørsel: din tur kl. {x['time']}",
                f"Hej\n\nDin tur: {lift_text(x)} ({x['tname']})." + ("" if x["driver_id"] else " Der er endnu ingen chauffør."))
    queue_mails(mails)
    return len(mails)


STATUS_TEXT = {"": "nulstillet", "picked": "hentet", "delivered": "afleveret", "noshow": "mødte ikke op"}


def r_rider_status(ctx, tid, car_id, child_id):
    """Lukket kørselsflow: chaufføren (eller aktivitetens administrator) registrerer hentet / afleveret / mødte ikke op."""
    _, role = need_member(ctx, tid)
    car = car_in_team(ctx, tid, car_id)
    if car["user_id"] != ctx.user["id"] and role != "admin":
        raise ApiError(403, "Kun chaufføren eller aktivitetens administrator kan registrere status")
    status = ctx.body.get("status", "")
    if status not in STATUSES:
        raise ApiError(400, "Ugyldig status")
    d = car_date(car["week"], car["day"])
    if d and d > today():
        raise ApiError(400, "Kørslen ligger i fremtiden")
    r = ctx.conn.execute("SELECT r.child_id, c.name FROM riders r JOIN children c ON c.id=r.child_id "
                         "WHERE r.car_id=? AND r.child_id=?", (car["id"], int(child_id))).fetchone()
    if not r:
        raise ApiError(404, "Barnet er ikke i bilen")
    ctx.conn.execute("UPDATE riders SET status=? WHERE car_id=? AND child_id=?", (status, car["id"], r["child_id"]))
    audit(ctx, car["team_id"], "status", f"{r['name']}: {STATUS_TEXT[status]} ({DAYNAMES[car['day']]} {car['dir']}, uge {int(car['week'][6:])})")
    if status == "noshow":  # udeblevet barn: giv forældre og administratorer besked med det samme
        names, parents = team_maps(ctx.conn, car["team_id"])
        tname = ctx.conn.execute("SELECT name FROM teams WHERE id=?", (car["team_id"],)).fetchone()["name"]
        ids = set(parents.get(r["child_id"], ())) | {a["user_id"] for a in ctx.conn.execute(
            "SELECT user_id FROM memberships WHERE team_id=? AND role='admin'", (car["team_id"],))}
        rows = [u for i in ids for u in ctx.conn.execute("SELECT email FROM users WHERE id=? AND active=1", (i,))]
        for row in rows:
            ctx.mails.append((row["email"], "Samkørsel: barn mødte ikke op",
                              f"{r['name']} mødte ikke op til {DAYNAMES[car['day']]} "
                              f"{'aflevering' if car['dir'] == 'aflever' else 'hentning'} i {tname}.\n\nTjek planen: {BASE_URL}/\n"))
    return {"ok": True}


def trip_state(date, statuses):
    """planned | underway | done | attention (dato passeret uden at alle børn er afsluttet)."""
    if not statuses:
        return "none"
    done = all(x in ("delivered", "noshow") for x in statuses)
    if done:
        return "done"
    if date and date < today():
        return "attention"
    return "underway" if any(statuses) else "planned"


def r_log(ctx, tid):
    need_manage(ctx, tid)
    return {"log": [dict(r) for r in ctx.conn.execute(
        "SELECT actor,action,detail,at FROM audit WHERE team_id=? ORDER BY id DESC LIMIT 200", (int(tid),))]}


def r_stats(ctx, tid):
    team, role = need_member(ctx, tid)
    drivers = [dict(r) for r in ctx.conn.execute("""
        SELECT COALESCE(NULLIF(u.name,''), u.email) AS name,
               COUNT(c.id) AS driven,
               (SELECT COUNT(*) FROM riders r JOIN cars c2 ON c2.id=r.car_id WHERE c2.user_id=u.id AND c2.team_id=m.team_id) AS carried
        FROM memberships m JOIN users u ON u.id=m.user_id
        LEFT JOIN cars c ON c.user_id=u.id AND c.team_id=m.team_id
        WHERE m.team_id=? GROUP BY u.id ORDER BY name COLLATE NOCASE""", (team["id"],))]
    kids = [dict(r) for r in ctx.conn.execute("""
        SELECT ch.name, (SELECT COUNT(*) FROM riders r WHERE r.child_id=ch.id) AS rode
        FROM children ch WHERE ch.team_id=? ORDER BY ch.name COLLATE NOCASE""", (team["id"],))]
    # uafklarede ture: dato passeret, børn uden afsluttet status. Administratorer ser alle, andre kun egne børn og egne kørsler.
    mine = {r["child_id"] for r in ctx.conn.execute("SELECT child_id FROM user_children WHERE user_id=?", (ctx.user["id"],))}
    attention = []
    for c in ctx.conn.execute("SELECT c.id,c.week,c.day,c.dir,c.user_id,COALESCE(NULLIF(u.name,''),u.email) AS driver FROM cars c "
                              "JOIN users u ON u.id=c.user_id WHERE c.team_id=? AND c.week<=? ORDER BY c.week DESC,c.day DESC",
                              (team["id"], cur_week())):
        d = car_date(c["week"], c["day"])
        if not d or d >= today():
            continue
        if d < today() - dt.timedelta(days=14):
            break
        open_kids = [(r["child_id"], r["name"]) for r in ctx.conn.execute(
            "SELECT r.child_id,ch.name FROM riders r JOIN children ch ON ch.id=r.child_id WHERE r.car_id=? "
            "AND r.status NOT IN ('delivered','noshow')", (c["id"],))]
        if open_kids and (role == "admin" or c["user_id"] == ctx.user["id"] or any(k in mine for k, _ in open_kids)):
            attention.append({"car_id": c["id"], "date": d.isoformat(), "day": c["day"], "dir": c["dir"], "driver": c["driver"],
                              "children": [n for _, n in open_kids]})
    return {"drivers": drivers, "children": kids, "attention": attention}


# ---------- administration (global) ----------
def r_admin_overview(ctx):
    conn = ctx.conn
    teams = []
    for r in conn.execute(
            "SELECT t.id,t.name,t.weeks,t.archived_at,(SELECT COUNT(*) FROM memberships WHERE team_id=t.id) AS members,"
            "(SELECT COUNT(*) FROM children WHERE team_id=t.id) AS children FROM teams t ORDER BY t.name COLLATE NOCASE"):
        wl = weeks_list(r["weeks"])
        teams.append({**dict(r), "weeks": wl, "ended": bool(wl) and max(x["to"] for x in wl) < cur_week()})
    users = []
    for u in conn.execute("SELECT * FROM users ORDER BY name COLLATE NOCASE, email"):
        users.append({"id": u["id"], "email": u["email"], "name": u["name"], "phone": u["phone"], "is_admin": bool(u["is_admin"]),
                      "active": bool(u["active"]), "invited": u["pw_hash"] is None,
                      "teams": [{"id": r["id"], "name": r["name"], "role": r["role"]} for r in conn.execute(
                          "SELECT t.id,t.name,m.role FROM memberships m JOIN teams t ON t.id=m.team_id "
                          "WHERE m.user_id=? ORDER BY t.name COLLATE NOCASE", (u["id"],))]})
    return {"teams": teams, "users": users, "mail_configured": MAIL_ENABLED, "base_url": BASE_URL,
            "backup": backup_status(conn), "retention_days": RETENTION_DAYS}


def r_admin_archive_team(ctx, tid):
    team_row(ctx, tid)
    archived = bool(ctx.body.get("archived", True))
    ctx.conn.execute("UPDATE teams SET archived_at=? WHERE id=?", (today().isoformat() if archived else "", int(tid)))
    audit(ctx, tid, "arkiveret" if archived else "gendannet", "")
    return {"ok": True, "retention_days": RETENTION_DAYS}


def r_admin_new_team(ctx):
    name = clean_name(ctx.body.get("name"), "Aktivitetens navn", required=True)
    days = parse_days(ctx.body["days"]) if "days" in ctx.body else DEFAULT_DAYS
    weeks = parse_weeks(ctx.body.get("weeks"))
    if not weeks:
        raise ApiError(400, "Vælg mindst én uge, aktiviteten kører")
    cur = ctx.conn.execute("INSERT INTO teams(name,days,weeks) VALUES (?,?,?)", (name, days, weeks))
    ctx.conn.execute("INSERT INTO memberships(team_id,user_id,role) VALUES (?,?,'admin')", (cur.lastrowid, ctx.user["id"]))
    return {"id": cur.lastrowid}


def r_admin_del_team(ctx, tid):
    team_row(ctx, tid)
    ctx.conn.execute("DELETE FROM teams WHERE id=?", (int(tid),))
    return {"ok": True}


def r_admin_user_update(ctx, uid):
    u = ctx.conn.execute("SELECT * FROM users WHERE id=?", (int(uid),)).fetchone()
    if not u:
        raise ApiError(404, "Brugeren findes ikke")
    active = bool(ctx.body.get("active", u["active"]))
    is_admin = bool(ctx.body.get("is_admin", u["is_admin"]))
    if u["id"] == ctx.user["id"] and (not active or not is_admin):
        raise ApiError(400, "Du kan ikke fjerne dine egne administratorrettigheder")
    if (u["is_admin"] and u["active"]) and not (active and is_admin) and count_admins(ctx.conn) <= 1:
        raise ApiError(400, "Der skal være mindst én aktiv administrator")
    ctx.conn.execute("UPDATE users SET active=?, is_admin=? WHERE id=?", (int(active), int(is_admin), u["id"]))
    if not active:
        cancel_cars(ctx, [r["id"] for r in ctx.conn.execute("SELECT id FROM cars WHERE user_id=? AND week>=?", (u["id"], cur_week()))],
                    "chaufføren er deaktiveret")
        ctx.conn.execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
    return {"ok": True}


def r_admin_user_delete(ctx, uid):
    u = ctx.conn.execute("SELECT * FROM users WHERE id=?", (int(uid),)).fetchone()
    if not u:
        raise ApiError(404, "Brugeren findes ikke")
    if u["id"] == ctx.user["id"]:
        raise ApiError(400, "Du kan ikke slette dig selv")
    if u["is_admin"] and u["active"] and count_admins(ctx.conn) <= 1:
        raise ApiError(400, "Der skal være mindst én aktiv administrator")
    cancel_cars(ctx, [r["id"] for r in ctx.conn.execute("SELECT id FROM cars WHERE user_id=? AND week>=?", (u["id"], cur_week()))],
                "chaufføren er slettet")
    ctx.conn.execute("DELETE FROM users WHERE id=?", (u["id"],))
    return {"ok": True}


def r_admin_user_link(ctx, uid):
    u = ctx.conn.execute("SELECT * FROM users WHERE id=? AND active=1", (int(uid),)).fetchone()
    if not u:
        raise ApiError(404, "Brugeren findes ikke")
    return issue_link(ctx, u)


# ---------- routing ----------
def _R(method, pattern, fn, auth="user"):
    return (method, re.compile("^" + pattern + "$"), fn, auth)


ROUTES = [
    _R("GET", r"/api/healthz", lambda ctx: {"ok": True, "version": VERSION}, "public"),
    _R("POST", r"/api/login", r_login, "public"),
    _R("POST", r"/api/logout", r_logout, "public"),
    _R("POST", r"/api/forgot", r_forgot, "public"),
    _R("POST", r"/api/token-info", r_token_info, "public"),
    _R("POST", r"/api/accept", r_accept, "public"),
    _R("GET", r"/api/me", r_me),
    _R("POST", r"/api/account", r_account),
    _R("POST", r"/api/password", r_password),
    _R("POST", r"/api/vehicles", r_vehicle_save),
    _R("DELETE", r"/api/vehicles/(\d+)", r_vehicle_delete),
    _R("POST", r"/api/teams/(\d+)", r_team_update),
    _R("POST", r"/api/teams/(\d+)/invite", r_team_invite),
    _R("POST", r"/api/teams/(\d+)/members/(\d+)", r_member_role),
    _R("DELETE", r"/api/teams/(\d+)/members/(\d+)", r_member_remove),
    _R("POST", r"/api/teams/(\d+)/children", r_add_children),
    _R("DELETE", r"/api/teams/(\d+)/children/(\d+)", r_del_child),
    _R("POST", r"/api/teams/(\d+)/children/(\d+)/needs", r_child_needs),
    _R("POST", r"/api/teams/(\d+)/needs", r_week_need),
    _R("POST", r"/api/teams/(\d+)/allocate", r_allocate),
    _R("POST", r"/api/teams/(\d+)/copy-week", r_copy_week),
    _R("POST", r"/api/teams/(\d+)/times", r_team_times),
    _R("POST", r"/api/teams/(\d+)/times/week", r_week_time),
    _R("POST", r"/api/teams/(\d+)/mychildren", r_my_children),
    _R("GET", r"/api/teams/(\d+)/week/([\w-]+)", r_week),
    _R("POST", r"/api/teams/(\d+)/cars", r_upsert_car),
    _R("DELETE", r"/api/teams/(\d+)/cars/(\d+)", r_del_car),
    _R("POST", r"/api/teams/(\d+)/cars/(\d+)/riders", r_add_rider),
    _R("DELETE", r"/api/teams/(\d+)/cars/(\d+)/riders/(\d+)", r_del_rider),
    _R("GET", r"/api/teams/(\d+)/stats", r_stats),
    _R("GET", r"/api/teams/(\d+)/log", r_log),
    _R("GET", r"/api/teams/(\d+)/export", r_export),
    _R("POST", r"/api/teams/(\d+)/invite-many", r_invite_many),
    _R("POST", r"/api/teams/(\d+)/copy-season", r_copy_season),
    _R("POST", r"/api/teams/(\d+)/absence", r_absence),
    _R("POST", r"/api/teams/(\d+)/freeze", r_freeze),
    _R("GET", r"/api/teams/(\d+)/lifts", r_lifts),
    _R("POST", r"/api/teams/(\d+)/lifts", r_lift_create),
    _R("POST", r"/api/teams/(\d+)/lifts/subscribe", r_lift_subscribe),
    _R("POST", r"/api/teams/(\d+)/lifts/(\d+)/take", r_lift_take),
    _R("POST", r"/api/teams/(\d+)/lifts/(\d+)/release", r_lift_release),
    _R("DELETE", r"/api/teams/(\d+)/lifts/(\d+)", r_lift_cancel),
    _R("POST", r"/api/teams/(\d+)/children/(\d+)/seat", r_child_seat),
    _R("POST", r"/api/teams/(\d+)/children/(\d+)/address", r_child_address),
    _R("POST", r"/api/teams/(\d+)/children-import", r_import_children),
    _R("POST", r"/api/teams/(\d+)/transfer", r_transfer),
    _R("POST", r"/api/teams/(\d+)/km", r_set_km),
    _R("GET", r"/api/teams/(\d+)/economy", r_economy),
    _R("POST", r"/api/calendar", r_calendar_token),
    _R("DELETE", r"/api/calendar", r_calendar_revoke),
    _R("POST", r"/api/teams/(\d+)/cars/(\d+)/riders/(\d+)/status", r_rider_status),
    _R("GET", r"/api/admin/overview", r_admin_overview, "admin"),
    _R("POST", r"/api/admin/teams", r_admin_new_team, "admin"),
    _R("POST", r"/api/admin/teams/(\d+)/archive", r_admin_archive_team, "admin"),
    _R("DELETE", r"/api/admin/teams/(\d+)", r_admin_del_team, "admin"),
    _R("POST", r"/api/admin/invite", r_admin_invite, "admin"),
    _R("POST", r"/api/admin/users/(\d+)", r_admin_user_update, "admin"),
    _R("DELETE", r"/api/admin/users/(\d+)", r_admin_user_delete, "admin"),
    _R("POST", r"/api/admin/users/(\d+)/link", r_admin_user_link, "admin"),
]

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
    "/weeks.js": ("weeks.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
    "/logo-reverse.svg": ("logo-reverse.svg", "image/svg+xml"),
    "/fonts/SAEM-Normal-Regular.ttf": ("fonts/SAEM-Normal-Regular.ttf", "font/ttf"),
    "/fonts/SAEM-Normal-Bold.ttf": ("fonts/SAEM-Normal-Bold.ttf", "font/ttf"),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class Handler(BaseHTTPRequestHandler):
    server_version = "Samkorsel"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, obj=None, raw=None, ctype="application/json; charset=utf-8", cookies=(), secure=False):
        body = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if secure:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        for c in cookies:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20_000:
            raise ApiError(413, "For stor forespørgsel")
        if not n:
            return {}
        try:
            data = json.loads(self.rfile.read(n))
        except ValueError:
            raise ApiError(400, "Ugyldig JSON") from None
        if not isinstance(data, dict):
            raise ApiError(400, "Ugyldig JSON")
        return data

    def _csrf(self):
        if self.headers.get("X-Requested-With") != "sk":
            raise ApiError(403, "Ugyldig forespørgsel")
        origin = self.headers.get("Origin")
        if origin:
            allowed = {urlparse(BASE_URL).netloc, self.headers.get("Host", "")}
            if TRUST_PROXY and self.headers.get("X-Forwarded-Host"):
                allowed.add(self.headers["X-Forwarded-Host"])
            if urlparse(origin).netloc not in allowed:
                raise ApiError(403, "Ugyldig oprindelse")

    def _dispatch(self, method):
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/"):
                for m, rx, fn, auth in ROUTES:
                    mt = rx.match(path) if m == method else None
                    if not mt:
                        continue
                    if method != "GET":
                        self._csrf()
                    body = self._body() if method == "POST" else {}
                    with closing(db()) as conn, conn:
                        if method != "GET":
                            conn.execute("BEGIN IMMEDIATE")  # skrivelås før kontrol, så to samtidige forespørgsler ikke overfylder en bil
                        ctx = Ctx(self, conn, body)
                        if auth != "public":
                            ctx.user = current_user(ctx)
                            if not ctx.user:
                                raise ApiError(401, "Du er ikke logget ind")
                            if auth == "admin" and not ctx.user["is_admin"]:
                                raise ApiError(403, "Kun for administratorer")
                        res = fn(ctx, *mt.groups())
                    queue_mails(ctx.mails)  # først efter commit
                    return self._send(200, res, cookies=ctx.cookies, secure=ctx.secure)
                raise ApiError(404, "Ikke fundet")
            m = re.match(r"^/cal/([\w-]{20,80})\.ics$", path)
            if method == "GET" and m:
                if not rl_ok("ics:" + self.client_address[0], 120, 3600):
                    raise ApiError(429, "For mange forespørgsler")
                rl_hit("ics:" + self.client_address[0])
                with closing(db()) as conn:
                    u = conn.execute("SELECT u.* FROM calendar_tokens t JOIN users u ON u.id=t.user_id WHERE t.token_hash=? AND u.active=1",
                                     (sha(m.group(1)),)).fetchone()
                    if not u:
                        raise ApiError(404, "Ikke fundet")
                    text, _ = build_ics(conn, u)
                return self._send(200, raw=text.encode(), ctype="text/calendar; charset=utf-8")
            if method == "GET" and path in STATIC_FILES:
                name, ctype = STATIC_FILES[path]
                return self._send(200, raw=(STATIC / name).read_bytes(), ctype=ctype)
            raise ApiError(404, "Ikke fundet")
        except ApiError as e:
            self._send(e.code, {"error": e.msg, **e.extra})
        except Exception:
            traceback.print_exc()
            self._send(500, {"error": "Serverfejl"})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")


# ---------- opstart, backup, nødværktøj ----------
def bootstrap_admin():
    with closing(db()) as conn, conn:
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            return
        if not ADMIN_EMAIL:
            print("ADVARSEL: Ingen brugere og ADMIN_EMAIL er ikke sat – ingen kan logge ind.", flush=True)
            return
        if ADMIN_PASSWORD:
            check_new_password(ADMIN_PASSWORD)
            conn.execute("INSERT INTO users(email,name,pw_hash,is_admin,created_at) VALUES (?,?,?,1,?)",
                         (ADMIN_EMAIL, "Administrator", hash_pw(ADMIN_PASSWORD), now()))
            print(f"Administrator {ADMIN_EMAIL} oprettet med ADMIN_PASSWORD.", flush=True)
        else:
            cur = conn.execute("INSERT INTO users(email,name,is_admin,created_at) VALUES (?,?,1,?)",
                               (ADMIN_EMAIL, "Administrator", now()))
            token = make_token(conn, cur.lastrowid, "invite", INVITE_SECONDS)
            print(f"Administrator {ADMIN_EMAIL} oprettet. Opret adgangskode her (gælder 7 dage):\n"
                  f"  {BASE_URL}/#invite={token}", flush=True)


def set_state(key, value):
    with closing(db()) as conn, conn:
        conn.execute("INSERT OR REPLACE INTO app_state(key,value) VALUES (?,?)", (key, str(value)))


def backup_status(conn):
    st = {r["key"]: r["value"] for r in conn.execute("SELECT key,value FROM app_state WHERE key LIKE 'backup_%'")}
    last = int(st.get("backup_last", 0) or 0)
    return {"last": last, "ok": st.get("backup_ok", "") == "1", "error": st.get("backup_error", ""),
            "stale": not last or time.time() - last > 36 * 3600, "copy_dir": bool(BACKUP_COPY_DIR),
            "files": len(list(BACKUP_DIR.glob("samkorsel-*.db"))) if BACKUP_DIR.exists() else 0}


def check_db_file(path):
    """Kontrollerer en databasefil: integritet, fremmednøgler og at de vigtigste tabeller kan læses. Returnerer (ok, tekst)."""
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as c:
            res = c.execute("PRAGMA integrity_check").fetchall()
            if [r[0] for r in res] != ["ok"]:
                return False, "integritetstjek: " + "; ".join(str(r[0]) for r in res[:3])
            if c.execute("PRAGMA foreign_key_check").fetchall():
                return False, "fremmednøgler er brudt"
            n = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            c.execute("SELECT COUNT(*) FROM cars").fetchone()
        return True, f"{n} brugere"
    except Exception as e:
        return False, repr(e)


def make_backup():
    """Konsistent backup med SQLites backup-API (også mens databasen er i brug), kontrolleres bagefter. Returnerer filens sti."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dst = BACKUP_DIR / time.strftime("samkorsel-%Y%m%d-%H%M%S.db")
    with closing(sqlite3.connect(DB_PATH)) as src, closing(sqlite3.connect(dst)) as out:
        src.backup(out)
    ok, txt = check_db_file(dst)
    if not ok:
        dst.unlink(missing_ok=True)
        raise RuntimeError("backup kunne ikke verificeres: " + txt)
    for d in [BACKUP_DIR] + ([BACKUP_COPY_DIR] if BACKUP_COPY_DIR else []):
        if d is not BACKUP_DIR:
            d.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, d / dst.name)
        for old in sorted(d.glob("samkorsel-*.db"))[:-BACKUP_KEEP]:
            old.unlink()
    return dst


def alert_admins(subject, body):
    with closing(db()) as conn:
        mails = [(r["email"], subject, body) for r in conn.execute("SELECT email FROM users WHERE is_admin=1 AND active=1")]
    queue_mails(mails)


def purge_expired():
    """Sletter arkiverede aktiviteter (med børn, biler og log) efter RETENTION_DAYS, og gammel ændringslog."""
    n = 0
    with closing(db()) as conn, conn:
        if RETENTION_DAYS > 0:
            limit = (today() - dt.timedelta(days=RETENTION_DAYS)).isoformat()
            for t in conn.execute("SELECT id,name FROM teams WHERE archived_at!='' AND archived_at<=?", (limit,)).fetchall():
                conn.execute("DELETE FROM teams WHERE id=?", (t["id"],))
                n += 1
                print(f"Slettede arkiveret aktivitet «{t['name']}» (opbevaringsfristen på {RETENTION_DAYS} dage er udløbet)", flush=True)
        conn.execute("DELETE FROM lifts WHERE date<?", ((today() - dt.timedelta(days=30)).isoformat(),))
        conn.execute("DELETE FROM audit WHERE at<?", (now() - AUDIT_KEEP_DAYS * 86400,))
        conn.execute("DELETE FROM sessions WHERE expires_at<?", (now(),))
        conn.execute("DELETE FROM tokens WHERE expires_at<?", (now() - 86400,))
    return n


_last_alert = [0.0]


def backup_loop():
    while True:
        try:
            files = sorted(BACKUP_DIR.glob("samkorsel-*.db")) if BACKUP_DIR.exists() else []
            if not files or time.time() - files[-1].stat().st_mtime > 86000:
                make_backup()
                set_state("backup_last", now())
                set_state("backup_ok", 1)
                set_state("backup_error", "")
        except Exception as e:
            traceback.print_exc()
            set_state("backup_ok", 0)
            set_state("backup_error", str(e)[:200])
            if time.time() - _last_alert[0] > 82800:
                _last_alert[0] = time.time()
                alert_admins("Samkørsel: backup fejlede", f"Den automatiske backup mislykkedes:\n{e}\n\nTjek serverens log.")
        try:
            purge_expired()
            send_reminders()
        except Exception:
            traceback.print_exc()
        time.sleep(3600)


def reminder_loop():
    while True:
        try:
            send_hour_reminders()
        except Exception:
            traceback.print_exc()
        time.sleep(300)


def cli_verify_backup(path):
    """python server.py --verify-backup /data/backups/samkorsel-....db"""
    ok, txt = check_db_file(path)
    print(("OK: " if ok else "FEJL: ") + txt)
    sys.exit(0 if ok else 1)


def cli_reset_link(email):
    """docker exec samkorsel python server.py --reset-link mail@example.com"""
    init_db()
    with closing(db()) as conn, conn:
        u = conn.execute("SELECT * FROM users WHERE email=?", (email.strip().lower(),)).fetchone()
        if not u:
            sys.exit("Ingen bruger med den e-mail")
        purpose = "reset" if u["pw_hash"] else "invite"
        t = make_token(conn, u["id"], purpose, INVITE_SECONDS)
        print(f"{BASE_URL}/#{purpose}={t}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-backup":
        cli_verify_backup(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == "--reset-link":
        cli_reset_link(sys.argv[2])
        sys.exit(0)
    init_db()
    bootstrap_admin()
    threading.Thread(target=backup_loop, daemon=True).start()
    threading.Thread(target=reminder_loop, daemon=True).start()
    print(f"Samkørsel {VERSION} kører på port {PORT}, data i {DATA_DIR}, adresse {BASE_URL}", flush=True)
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)  # noqa: S104 – skal lytte i containeren

    def stop(*_):  # docker stop sender SIGTERM: afslut pænt i stedet for at vente på SIGKILL
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    httpd.serve_forever()
    httpd.server_close()
