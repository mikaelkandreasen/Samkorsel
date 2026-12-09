"""API-tests for Samkørsel. Kør med:  python -m unittest discover -s tests -v

Serveren startes i samme proces mod en midlertidig database; der sendes ingen rigtig mail.
"""
import http.cookiejar
import itertools
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="samkorsel-test-")
ADMIN_EMAIL, ADMIN_PW = "admin@example.com", "test-admin-password"  # kun til tests
os.environ.update(DATA_DIR=TMP, BASE_URL="http://test.invalid", ADMIN_EMAIL=ADMIN_EMAIL, ADMIN_PASSWORD=ADMIN_PW)
for key in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "TRUST_PROXY", "COOKIE_SECURE", "TRUST_CLOUDFLARE"):
    os.environ.pop(key, None)
sys.path.insert(0, str(ROOT / "app"))
import server  # noqa: E402  (skal importeres efter miljøvariablerne er sat)

BASE = ""
_httpd = None
_counter = itertools.count(1)
WEEK = "2026-W50"
ALL_WEEKS = [{"from": "2026-W01", "to": "2027-W53"}]


def setUpModule():
    global BASE, _httpd
    server.init_db()
    server.bootstrap_admin()
    _httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    BASE = f"http://127.0.0.1:{_httpd.server_address[1]}"
    threading.Thread(target=_httpd.serve_forever, daemon=True).start()


def tearDownModule():
    _httpd.shutdown()
    _httpd.server_close()
    shutil.rmtree(TMP, ignore_errors=True)


class Client:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None, csrf=True):
        headers = {"Content-Type": "application/json"}
        if csrf:
            headers["X-Requested-With"] = "sk"
        data = json.dumps(body).encode() if method == "POST" else None
        req = urllib.request.Request(BASE + path, method=method, data=data, headers=headers)  # noqa: S310 – kun localhost
        try:
            with self.opener.open(req) as resp:
                return resp.status, json.loads(resp.read()), resp.headers
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read()), err.headers

    def ok(self, method, path, body=None):
        status, data, _ = self.call(method, path, body)
        assert status == 200, f"{method} {path} -> {status} {data}"
        return data

    def code(self, method, path, body=None):
        return self.call(method, path, body)[0]


def admin_client():
    c = Client()
    c.ok("POST", "/api/login", {"email": ADMIN_EMAIL, "password": ADMIN_PW})
    return c


def new_team(admin, name=None):
    return admin.ok("POST", "/api/admin/teams", {"name": name or f"Aktivitet {next(_counter)}", "weeks": ALL_WEEKS})["id"]


def new_user(admin, team_id, role="member", phone="12 34 56 78"):
    """Inviterer en bruger, accepterer invitationen og returnerer (klient, bruger-id)."""
    n = next(_counter)
    info = admin.ok("POST", "/api/admin/invite",
                    {"email": f"user{n}@example.com", "name": f"Bruger {n}", "team_id": team_id, "role": role})
    token = info["link"].split("#invite=")[1]
    c = Client()
    c.ok("POST", "/api/accept", {"token": token, "password": "test-password-1", "name": f"Bruger {n}", "phone": phone})
    return c, info["user_id"]


class AuthTests(unittest.TestCase):
    def setUp(self):
        server._hits.clear()

    def test_login_wrong_and_right(self):
        self.assertEqual(Client().code("POST", "/api/login", {"email": ADMIN_EMAIL, "password": "forkert"}), 401)
        self.assertTrue(admin_client().ok("GET", "/api/me")["user"]["is_admin"])

    def test_requires_login(self):
        self.assertEqual(Client().code("GET", "/api/me"), 401)
        self.assertEqual(Client().code("GET", "/api/admin/overview"), 401)

    def test_csrf_header_required(self):
        a = admin_client()
        self.assertEqual(a.call("POST", "/api/account", {"name": "X", "phone": "12345678"}, csrf=False)[0], 403)

    def test_security_headers_and_version(self):
        status, data, headers = Client().call("GET", "/api/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(data["version"], (ROOT / "app" / "VERSION").read_text().strip())
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")

    def test_login_rate_limit(self):
        codes = [Client().code("POST", "/api/login", {"email": "ingen@example.com", "password": "x"}) for _ in range(10)]
        self.assertIn(429, codes)

    def test_password_change(self):
        admin = admin_client()
        c, _ = new_user(admin, new_team(admin))
        self.assertEqual(c.code("POST", "/api/password", {"current": "nej", "new": "nyt-password-123"}), 400)
        self.assertEqual(c.code("POST", "/api/password", {"current": "test-password-1", "new": "kort"}), 400)
        c.ok("POST", "/api/password", {"current": "test-password-1", "new": "nyt-password-123"})


class CloudflareTests(unittest.TestCase):
    """Bag Cloudflare Tunnel: den besøgendes IP kommer fra CF-Connecting-IP, og cookien er Secure."""

    def setUp(self):
        server._hits.clear()
        self.old = server.TRUST_CLOUDFLARE

    def tearDown(self):
        server.TRUST_CLOUDFLARE = self.old

    def login(self, headers):
        body = json.dumps({"email": ADMIN_EMAIL, "password": ADMIN_PW}).encode()
        h = {"Content-Type": "application/json", "X-Requested-With": "sk", **headers}
        req = urllib.request.Request(BASE + "/api/login", data=body, headers=h, method="POST")  # noqa: S310
        with urllib.request.urlopen(req) as resp:  # noqa: S310 – kun localhost
            return resp.headers.get_all("Set-Cookie") or []

    def test_ignored_unless_enabled(self):
        server.TRUST_CLOUDFLARE = False
        cookies = self.login({"CF-Connecting-IP": "203.0.113.9"})
        self.assertFalse(any("Secure" in c for c in cookies))
        self.assertNotIn(("ip", "203.0.113.9"), server._hits)

    def test_uses_visitor_ip_and_secure_cookie(self):
        server.TRUST_CLOUDFLARE = True
        cookies = self.login({"CF-Connecting-IP": "203.0.113.9"})
        self.assertTrue(any("Secure" in c for c in cookies))
        # en mislykket login registreres på den besøgendes IP, ikke på tunnelens
        req = urllib.request.Request(  # noqa: S310
            BASE + "/api/login", method="POST",
            data=json.dumps({"email": "x@example.com", "password": "y"}).encode(),
            headers={"Content-Type": "application/json", "X-Requested-With": "sk", "CF-Connecting-IP": "203.0.113.9"})
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(req)  # noqa: S310
        self.assertIn(("ip", "203.0.113.9"), server._hits)


class NeedsTests(unittest.TestCase):
    """Behov for kørsel, aktive uger og automatisk fordeling."""

    def setUp(self):
        server._hits.clear()

    def setup_team(self, kids="Ida Nielsen, Agnes Holm, Matilde Berg, Lily Sand"):
        admin = admin_client()
        t = new_team(admin)
        admin.ok("POST", f"/api/teams/{t}/children", {"names": kids})
        ids = {c["name"]: c["id"] for c in admin.ok("GET", f"/api/teams/{t}/week/{WEEK}")["children"]}
        return admin, t, ids

    def week(self, c, t, week=WEEK):
        return c.ok("GET", f"/api/teams/{t}/week/{week}")

    def car(self, c, t, seats, day=0, direction="aflever"):
        vid = c.ok("POST", "/api/vehicles", {"name": "Bil", "capacity": 8})["id"]
        return c.ok("POST", f"/api/teams/{t}/cars", {"week": WEEK, "day": day, "dir": direction,
                                                    "vehicle_id": vid, "seats": seats})["id"]

    def test_new_children_default_to_needing_rides_on_team_days(self):
        admin, t, ids = self.setup_team()
        needs = self.week(admin, t)["needs"]
        self.assertEqual(len(needs), 4 * 5 * 2)  # fire børn, fem hverdage, begge retninger
        admin.ok("POST", f"/api/teams/{t}", {"name": "Hold", "days": [1]})
        self.assertEqual({n["day"] for n in self.week(admin, t)["needs"]}, {1})

    def test_standing_needs_and_weekly_exceptions_with_permissions(self):
        admin, t, ids = self.setup_team()
        p, _ = new_user(admin, t)
        q, _ = new_user(admin, t)
        ida = ids["Ida Nielsen"]
        slot = {"child_id": ida, "week": WEEK, "day": 0, "dir": "aflever"}
        self.assertEqual(p.code("POST", f"/api/teams/{t}/needs", {**slot, "needed": False}), 403)  # ikke forælder
        p.ok("POST", f"/api/teams/{t}/mychildren", {"child_ids": [ida]})
        p.ok("POST", f"/api/teams/{t}/needs", {**slot, "needed": False})
        has = lambda w: any(n["child_id"] == ida and n["day"] == 0 and n["dir"] == "aflever" for n in w["needs"])  # noqa: E731
        self.assertFalse(has(self.week(q, t)))
        self.assertTrue(has(self.week(q, t, "2026-W51")))  # kun den ene uge
        p.ok("POST", f"/api/teams/{t}/needs", {**slot, "needed": True})
        self.assertTrue(has(self.week(q, t)))
        self.assertEqual(q.code("POST", f"/api/teams/{t}/children/{ida}/needs", {"slots": []}), 403)
        p.ok("POST", f"/api/teams/{t}/children/{ida}/needs", {"slots": [{"day": 2, "dir": "hent"}]})
        mine = [n for n in self.week(q, t)["needs"] if n["child_id"] == ida]
        self.assertEqual(mine, [{"child_id": ida, "day": 2, "dir": "hent"}])
        self.assertEqual(admin.code("POST", f"/api/teams/{t}/children/{ida}/needs", {"slots": [{"day": 9, "dir": "hent"}]}), 400)
        outsider, _ = new_user(admin, new_team(admin))
        self.assertEqual(outsider.code("POST", f"/api/teams/{t}/needs", {**slot, "needed": False}), 404)

    def test_active_weeks(self):
        admin, t, ids = self.setup_team("Ida Nielsen")
        p, _ = new_user(admin, t)
        self.assertTrue(self.week(p, t)["team"]["active"])  # oprettet med uger der dækker ugen
        self.assertEqual(p.code("POST", f"/api/teams/{t}", {"name": "X", "days": [0], "weeks": []}), 403)
        self.assertEqual(admin.code("POST", f"/api/teams/{t}", {"name": "X", "days": [0],
                                                                "weeks": [{"from": "2026-W12", "to": "2026-W10"}]}), 400)
        admin.ok("POST", f"/api/teams/{t}", {"name": "Hold", "days": [0, 1], "weeks": [
            {"from": "2026-W50", "to": "2026-W51"}, {"from": "2027-W02", "to": "2027-W02"}]})
        w = self.week(p, t, WEEK)
        self.assertTrue(w["team"]["active"])
        self.assertEqual(w["team"]["weeks"][0], {"from": "2026-W50", "to": "2026-W51"})
        off = self.week(p, t, "2026-W49")
        self.assertFalse(off["team"]["active"])
        self.assertEqual(off["needs"], [])
        self.assertTrue(self.week(p, t, "2027-W02")["team"]["active"])
        vid = p.ok("POST", "/api/vehicles", {"name": "Bil", "capacity": 4})["id"]
        self.assertEqual(p.code("POST", f"/api/teams/{t}/cars", {"week": "2026-W49", "day": 0, "dir": "hent",
                                                                 "vehicle_id": vid, "seats": 2}), 400)
        self.assertEqual(p.code("POST", f"/api/teams/{t}/allocate", {"week": "2026-W49"}), 400)
        self.assertEqual(admin.code("POST", f"/api/teams/{t}", {"name": "Hold", "days": [0, 1], "weeks": []}), 400)  # mindst én uge
        admin.ok("POST", f"/api/teams/{t}", {"name": "Hold", "days": [0, 1], "weeks": ALL_WEEKS})
        self.assertTrue(self.week(p, t, "2026-W49")["team"]["active"])

    def test_auto_allocation_prefers_own_car_respects_seats_and_keeps_existing(self):
        admin, t, ids = self.setup_team()
        admin.ok("POST", f"/api/teams/{t}", {"name": "Hold", "days": [0]})
        p, pid = new_user(admin, t)
        q, _ = new_user(admin, t)
        p.ok("POST", f"/api/teams/{t}/mychildren", {"child_ids": [ids["Ida Nielsen"]]})
        car_p = self.car(p, t, seats=2)
        car_q = self.car(q, t, seats=2)
        q.ok("POST", f"/api/teams/{t}/cars/{car_q}/riders", {"child_id": ids["Lily Sand"]})  # allerede placeret
        res = p.ok("POST", f"/api/teams/{t}/allocate", {"week": WEEK, "day": 0, "dir": "aflever"})
        self.assertEqual(res, {"placed": 3, "missing": 0})
        cars = {c["id"]: c["riders"] for c in self.week(p, t)["cars"]}
        self.assertIn(ids["Ida Nielsen"], cars[car_p])  # eget barn i egen bil
        self.assertIn(ids["Lily Sand"], cars[car_q])  # eksisterende placering uændret
        self.assertEqual(sum(len(r) for r in cars.values()), 4)
        self.assertTrue(all(len(r) <= 2 for r in cars.values()))
        # "hent" har ingen biler: intet kan placeres, og det rapporteres som manglende
        res2 = p.ok("POST", f"/api/teams/{t}/allocate", {"week": WEEK})
        self.assertEqual(res2, {"placed": 0, "missing": 4})

    def test_auto_allocation_reports_children_without_seats_and_keeps_siblings_together(self):
        admin, t, ids = self.setup_team("Ida Nielsen, Agnes Nielsen, Lily Sand")
        admin.ok("POST", f"/api/teams/{t}", {"name": "Hold", "days": [0]})
        p, _ = new_user(admin, t)
        q, _ = new_user(admin, t)
        p.ok("POST", f"/api/teams/{t}/mychildren", {"child_ids": [ids["Ida Nielsen"], ids["Agnes Nielsen"]]})
        v1 = self.car(q, t, seats=2)
        outsider, _ = new_user(admin, new_team(admin))
        self.assertEqual(outsider.code("POST", f"/api/teams/{t}/allocate", {"week": WEEK}), 404)
        res = q.ok("POST", f"/api/teams/{t}/allocate", {"week": WEEK, "day": 0, "dir": "aflever"})
        self.assertEqual(res, {"placed": 2, "missing": 1})
        riders = [c["riders"] for c in self.week(q, t)["cars"] if c["id"] == v1][0]
        self.assertEqual(set(riders), {ids["Ida Nielsen"], ids["Agnes Nielsen"]})  # søskende samlet


class TimeTests(unittest.TestCase):
    """Afleverings- og hentetidspunkter pr. ugedag, med undtagelser for enkelte uger."""

    def setUp(self):
        server._hits.clear()

    def test_default_times_and_weekly_exceptions(self):
        admin = admin_client()
        t = new_team(admin)
        p, _ = new_user(admin, t)
        outsider, _ = new_user(admin, new_team(admin))
        body = {"times": [{"day": 0, "dir": "aflever", "time": "17:00"}, {"day": 0, "dir": "hent", "time": "18:30"},
                          {"day": 2, "dir": "aflever", "time": "16:45"}]}
        self.assertEqual(p.code("POST", f"/api/teams/{t}/times", body), 403)
        self.assertEqual(outsider.code("POST", f"/api/teams/{t}/times", body), 404)
        self.assertEqual(admin.code("POST", f"/api/teams/{t}/times", {"times": [{"day": 0, "dir": "hent", "time": "25:00"}]}), 400)
        self.assertEqual(admin.code("POST", f"/api/teams/{t}/times", {"times": [{"day": 9, "dir": "hent", "time": "10:00"}]}), 400)
        admin.ok("POST", f"/api/teams/{t}/times", body)
        w = p.ok("GET", f"/api/teams/{t}/week/{WEEK}")
        got = {(x["day"], x["dir"]): (x["time"], x["custom"]) for x in w["times"]}
        self.assertEqual(got, {(0, "aflever"): ("17:00", False), (0, "hent"): ("18:30", False), (2, "aflever"): ("16:45", False)})
        slot = {"week": WEEK, "day": 0, "dir": "aflever"}
        self.assertEqual(p.code("POST", f"/api/teams/{t}/times/week", {**slot, "time": "15:00"}), 403)
        admin.ok("POST", f"/api/teams/{t}/times/week", {**slot, "time": "15:15"})
        w = p.ok("GET", f"/api/teams/{t}/week/{WEEK}")
        self.assertIn({"day": 0, "dir": "aflever", "time": "15:15", "custom": True}, w["times"])
        other = p.ok("GET", f"/api/teams/{t}/week/2026-W51")
        self.assertIn({"day": 0, "dir": "aflever", "time": "17:00", "custom": False}, other["times"])  # kun den ene uge
        admin.ok("POST", f"/api/teams/{t}/times/week", {**slot, "time": ""})  # nulstil til standard
        self.assertIn({"day": 0, "dir": "aflever", "time": "17:00", "custom": False}, p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["times"])
        admin.ok("POST", f"/api/teams/{t}", {"name": "Hold", "days": [2]})  # dage uden for holdets dage vises ikke
        self.assertEqual({x["day"] for x in p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["times"]}, {2})

    def test_times_not_allowed_in_inactive_week(self):
        admin = admin_client()
        t = new_team(admin)
        admin.ok("POST", f"/api/teams/{t}", {"name": "Hold", "days": [0], "weeks": [{"from": "2026-W50", "to": "2026-W50"}]})
        self.assertEqual(admin.code("POST", f"/api/teams/{t}/times/week", {"week": "2026-W49", "day": 0, "dir": "hent", "time": "10:00"}), 400)
        self.assertEqual(admin.code("POST", f"/api/teams/{t}/times/week", {"week": WEEK, "day": 0, "dir": "hent", "time": "10:00"}), 200)


class RoutineTests(unittest.TestCase):
    """Ting en rutineret planlægger/udvikler spørger om: gentagelse, samtidighed, nedlukning."""

    def setUp(self):
        server._hits.clear()

    def test_copy_week_copies_only_own_cars_without_riders(self):
        admin = admin_client()
        t = new_team(admin)
        admin.ok("POST", f"/api/teams/{t}/children", {"names": "Ida Nielsen"})
        p, _ = new_user(admin, t)
        q, _ = new_user(admin, t)
        vp = p.ok("POST", "/api/vehicles", {"name": "Volvo", "capacity": 3})["id"]
        vq = q.ok("POST", "/api/vehicles", {"name": "Tesla", "capacity": 4})["id"]
        kid = p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["children"][0]["id"]
        for c, v, day in ((p, vp, 0), (p, vp, 1), (q, vq, 0)):
            car = c.ok("POST", f"/api/teams/{t}/cars", {"week": WEEK, "day": day, "dir": "hent", "vehicle_id": v, "seats": 3, "note": "n"})["id"]
            if c is p and day == 0:
                p.ok("POST", f"/api/teams/{t}/cars/{car}/riders", {"child_id": kid})
        self.assertEqual(p.ok("POST", f"/api/teams/{t}/copy-week", {"from": WEEK, "to": "2026-W51"}), {"copied": 2})
        self.assertEqual(p.ok("POST", f"/api/teams/{t}/copy-week", {"from": WEEK, "to": "2026-W51"}), {"copied": 0})  # ingen dubletter
        cars = p.ok("GET", f"/api/teams/{t}/week/2026-W51")["cars"]
        self.assertEqual(sorted((c["day"], c["note"], c["riders"]) for c in cars), [(0, "n", []), (1, "n", [])])  # kun egne, ingen børn
        self.assertEqual(p.code("POST", f"/api/teams/{t}/copy-week", {"from": WEEK, "to": WEEK}), 400)
        outsider, _ = new_user(admin, new_team(admin))
        self.assertEqual(outsider.code("POST", f"/api/teams/{t}/copy-week", {"from": WEEK, "to": "2026-W51"}), 404)

    def test_concurrent_requests_never_overfill_a_car(self):
        admin = admin_client()
        t = new_team(admin)
        admin.ok("POST", f"/api/teams/{t}/children", {"names": ", ".join(f"Barn{chr(65 + i)} Test" for i in range(10))})
        p, _ = new_user(admin, t)
        kids = [c["id"] for c in p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["children"]]
        vid = p.ok("POST", "/api/vehicles", {"name": "Volvo", "capacity": 8})["id"]
        car = p.ok("POST", f"/api/teams/{t}/cars", {"week": WEEK, "day": 0, "dir": "hent", "vehicle_id": vid, "seats": 2})["id"]
        results = []

        def grab(kid):
            results.append(p.code("POST", f"/api/teams/{t}/cars/{car}/riders", {"child_id": kid}))

        threads = [threading.Thread(target=grab, args=(k,)) for k in kids]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        riders = p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["cars"][0]["riders"]
        self.assertEqual(len(riders), 2)
        self.assertEqual(sorted(results).count(200), 2)


class MigrationTests(unittest.TestCase):
    def test_upgrade_from_older_database_keeps_data_and_backfills_needs(self):
        import sqlite3
        import tempfile as tf
        old_dir = Path(tf.mkdtemp(prefix="samkorsel-mig-"))
        db = old_dir / "samkorsel.db"
        # en database som version 1.1.x lavede den: uden child_needs, need_overrides, team_times og teams.weeks
        schema = server.SCHEMA.split("-- Fast ugentligt behov")[0]
        con = sqlite3.connect(db)
        con.executescript(schema)
        con.execute("INSERT INTO teams(id,name) VALUES (1,'Gammelt hold')")
        con.execute("INSERT INTO children(id,team_id,name) VALUES (1,1,'Ida Nielsen')")
        con.commit()
        con.close()
        saved = (server.DATA_DIR, server.DB_PATH)
        server.DATA_DIR, server.DB_PATH = old_dir, db
        try:
            server.init_db()
            server.init_db()  # idempotent
            with closing(sqlite3.connect(db)) as c:
                self.assertEqual(c.execute("SELECT name FROM teams").fetchone()[0], "Gammelt hold")
                self.assertEqual(c.execute("SELECT weeks FROM teams").fetchone()[0], "")
                self.assertEqual(c.execute("SELECT COUNT(*) FROM child_needs WHERE child_id=1").fetchone()[0], 14)
                c.execute("DELETE FROM child_needs WHERE child_id=1")
                c.commit()
            server.init_db()  # må ikke genskabe behov, som brugeren har fjernet
            with closing(sqlite3.connect(db)) as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM child_needs").fetchone()[0], 0)
        finally:
            server.DATA_DIR, server.DB_PATH = saved
            shutil.rmtree(old_dir, ignore_errors=True)


class ActivityTests(unittest.TestCase):
    """Aktiviteter: oprettes med uger, isolation mellem aktiviteter og udseende/sikkerhed i frontend-filerne."""

    def setUp(self):
        server._hits.clear()

    def test_activity_must_be_created_with_weeks(self):
        admin = admin_client()
        base = {"name": "Fodboldskole"}
        self.assertEqual(admin.code("POST", "/api/admin/teams", base), 400)  # uge mangler
        self.assertEqual(admin.code("POST", "/api/admin/teams", {**base, "weeks": []}), 400)
        self.assertEqual(admin.code("POST", "/api/admin/teams", {**base, "weeks": [{"from": "2026-W12", "to": "2026-W10"}]}), 400)
        self.assertEqual(admin.code("POST", "/api/admin/teams", {**base, "weeks": [{"from": "x", "to": "y"}]}), 400)
        self.assertEqual(admin.code("POST", "/api/admin/teams", {**base, "weeks": "2026-W10"}), 400)
        self.assertEqual(admin.code("POST", "/api/admin/teams", {**base, "weeks": [{"from": "2026-W10", "to": "2026-W12"}], "days": []}), 400)
        self.assertEqual(admin.code("POST", "/api/admin/teams", {"name": "", "weeks": ALL_WEEKS}), 400)
        t = admin.ok("POST", "/api/admin/teams", {**base, "weeks": [{"from": "2026-W10", "to": "2026-W12"}, {"from": "2026-W15", "to": "2026-W15"}],
                                                   "days": [1, 3]})["id"]
        mine = [x for x in admin.ok("GET", "/api/me")["teams"] if x["id"] == t][0]
        self.assertEqual(mine["days"], [1, 3])
        self.assertEqual(mine["weeks"], [{"from": "2026-W10", "to": "2026-W12"}, {"from": "2026-W15", "to": "2026-W15"}])
        overview = [x for x in admin.ok("GET", "/api/admin/overview")["teams"] if x["id"] == t][0]
        self.assertEqual(len(overview["weeks"]), 2)
        default = admin.ok("POST", "/api/admin/teams", {"name": "Standarddage", "weeks": ALL_WEEKS})["id"]
        self.assertEqual([x for x in admin.ok("GET", "/api/me")["teams"] if x["id"] == default][0]["days"], [0, 1, 2, 3, 4])

    def test_only_system_admin_creates_activities(self):
        admin = admin_client()
        t = new_team(admin)
        coach, _ = new_user(admin, t, role="admin")
        member, _ = new_user(admin, t)
        for c in (coach, member):
            self.assertEqual(c.code("POST", "/api/admin/teams", {"name": "Min", "weeks": ALL_WEEKS}), 403)
        self.assertEqual(Client().code("POST", "/api/admin/teams", {"name": "Min", "weeks": ALL_WEEKS}), 401)

    def test_older_activity_without_weeks_still_runs_and_must_get_weeks_when_edited(self):
        admin = admin_client()
        t = new_team(admin)
        with closing(server.db()) as conn, conn:
            conn.execute("UPDATE teams SET weeks='' WHERE id=?", (t,))  # som aktiviteter oprettet før version 1.4
        w = admin.ok("GET", f"/api/teams/{t}/week/{WEEK}")
        self.assertTrue(w["team"]["active"])
        self.assertEqual(w["team"]["weeks"], [])
        self.assertEqual(admin.code("POST", f"/api/teams/{t}", {"name": "Gammel", "days": [0], "weeks": []}), 400)
        admin.ok("POST", f"/api/teams/{t}", {"name": "Gammel", "days": [0]})  # uden weeks-nøgle ændres ugerne ikke
        admin.ok("POST", f"/api/teams/{t}", {"name": "Gammel", "days": [0], "weeks": [{"from": WEEK, "to": WEEK}]})
        self.assertFalse(self.week(admin, t, "2026-W49")["team"]["active"])

    def week(self, c, t, week):
        return c.ok("GET", f"/api/teams/{t}/week/{week}")

    def test_changing_weeks_never_deletes_data(self):
        admin = admin_client()
        t = new_team(admin)
        p, _ = new_user(admin, t)
        vid = p.ok("POST", "/api/vehicles", {"name": "Bil", "capacity": 3})["id"]
        p.ok("POST", f"/api/teams/{t}/cars", {"week": WEEK, "day": 0, "dir": "hent", "vehicle_id": vid, "seats": 2})
        admin.ok("POST", f"/api/teams/{t}", {"name": "A", "days": [0], "weeks": [{"from": "2027-W01", "to": "2027-W02"}]})
        self.assertFalse(self.week(p, t, WEEK)["team"]["active"])
        admin.ok("POST", f"/api/teams/{t}", {"name": "A", "days": [0], "weeks": ALL_WEEKS})
        self.assertEqual(len(self.week(p, t, WEEK)["cars"]), 1)

    def test_every_activity_endpoint_hides_the_activity_from_non_members(self):
        admin = admin_client()
        t = new_team(admin)
        admin.ok("POST", f"/api/teams/{t}/children", {"names": "Ida Nielsen"})
        p, pid = new_user(admin, t)
        kid = self.week(p, t, WEEK)["children"][0]["id"]
        vid = p.ok("POST", "/api/vehicles", {"name": "Bil", "capacity": 3})["id"]
        car = p.ok("POST", f"/api/teams/{t}/cars", {"week": WEEK, "day": 0, "dir": "hent", "vehicle_id": vid, "seats": 2})["id"]
        outsider, _ = new_user(admin, new_team(admin))
        slot = {"week": WEEK, "day": 0, "dir": "hent"}
        calls = [
            ("GET", f"/week/{WEEK}", None), ("GET", "/stats", None),
            ("POST", "/cars", {**slot, "vehicle_id": vid, "seats": 1}), ("DELETE", f"/cars/{car}", None),
            ("POST", f"/cars/{car}/riders", {"child_id": kid}), ("DELETE", f"/cars/{car}/riders/{kid}", None),
            ("POST", "/needs", {**slot, "child_id": kid, "needed": False}), ("POST", f"/children/{kid}/needs", {"slots": []}),
            ("POST", "/allocate", {"week": WEEK}), ("POST", "/times", {"times": []}),
            ("POST", "/times/week", {**slot, "time": "10:00"}), ("POST", "/copy-week", {"from": WEEK, "to": "2026-W51"}),
            ("POST", "/mychildren", {"child_ids": [kid]}), ("POST", "/children", {"names": "Ny Pige"}),
            ("DELETE", f"/children/{kid}", None), ("POST", "/invite", {"email": "x@example.com"}),
            ("POST", f"/members/{pid}", {"role": "admin"}), ("DELETE", f"/members/{pid}", None),
            ("POST", "", {"name": "Kapret", "days": [0], "weeks": ALL_WEEKS}),
        ]
        for method, path, body in calls:
            self.assertEqual(outsider.code(method, f"/api/teams/{t}{path}", body), 404, f"{method} {path}")
        # intet er ændret
        w = self.week(p, t, WEEK)
        self.assertEqual((len(w["children"]), len(w["cars"]), w["team"]["name"].startswith("Kapret")), (1, 1, False))

    def test_names_are_stored_verbatim_and_escaped_by_the_client(self):
        admin = admin_client()
        evil = "<img src=x onerror=alert(1)>"
        t = admin.ok("POST", "/api/admin/teams", {"name": evil, "weeks": ALL_WEEKS})["id"]
        admin.ok("POST", f"/api/teams/{t}/children", {"names": "Ida <b>Nielsen</b>"})
        w = admin.ok("GET", f"/api/teams/{t}/week/{WEEK}")
        self.assertEqual((w["team"]["name"], w["children"][0]["name"]), (evil, "Ida <b>Nielsen</b>"))  # data er data; esc() i frontend + CSP

    def test_frontend_files_have_no_inline_script_or_style(self):
        import re
        with urllib.request.urlopen(BASE + "/theme.js") as resp:  # noqa: S310 – kun localhost
            self.assertEqual(resp.status, 200)
            self.assertIn("javascript", resp.headers["Content-Type"])
        for name in ("index.html", "app.js", "weeks.js", "theme.js"):
            src = (ROOT / "app" / "static" / name).read_text(encoding="utf-8")
            if name == "index.html":
                self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", src), [], "inline script")
                self.assertNotIn(" style=", src)
                self.assertNotIn(" onclick=", src)
            else:
                self.assertNotIn(" style=", src.replace("data-style", ""), f"{name}: inline style")
                self.assertNotRegex(src, r"\son(click|change|submit|load|error)=", f"{name}: inline handler")
                self.assertNotIn("innerHTML +=", src)
        req = urllib.request.Request(BASE + "/")  # noqa: S310
        with urllib.request.urlopen(req) as resp:  # noqa: S310 – kun localhost
            csp = resp.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)


class InviteTests(unittest.TestCase):
    def setUp(self):
        server._hits.clear()

    def test_invite_flow_requires_phone(self):
        admin = admin_client()
        info = admin.ok("POST", "/api/admin/invite", {"email": "ny@example.com", "name": "Ny", "team_id": new_team(admin)})
        token = info["link"].split("#invite=")[1]
        self.assertFalse(info["emailed"])  # ingen SMTP i test
        c = Client()
        self.assertEqual(c.ok("POST", "/api/token-info", {"token": token})["email"], "ny@example.com")
        self.assertEqual(c.code("POST", "/api/accept", {"token": token, "password": "test-password-1", "name": "Ny"}), 400)
        self.assertEqual(c.code("POST", "/api/accept", {"token": token, "password": "test-password-1", "name": "Ny", "phone": "abc"}), 400)
        self.assertEqual(c.code("POST", "/api/accept", {"token": token, "password": "kort", "name": "Ny", "phone": "12345678"}), 400)
        me = c.ok("POST", "/api/accept", {"token": token, "password": "test-password-1", "name": "Ny", "phone": "+45 12 34 56 78"})
        self.assertEqual(me["user"]["phone"], "+4512345678")
        self.assertEqual(Client().code("POST", "/api/token-info", {"token": token}), 404)  # engangs

    def test_existing_user_is_added_to_team(self):
        admin = admin_client()
        c, uid = new_user(admin, new_team(admin))
        t2 = new_team(admin)
        email = [u for u in admin.ok("GET", "/api/admin/overview")["users"] if u["id"] == uid][0]["email"]
        info = admin.ok("POST", "/api/admin/invite", {"email": email, "team_id": t2})
        self.assertNotIn("#invite=", info["link"])
        self.assertEqual(len(c.ok("GET", "/api/me")["teams"]), 2)

    def test_deactivate_logs_out_and_blocks_last_admin_removal(self):
        admin = admin_client()
        c, uid = new_user(admin, new_team(admin))
        admin.ok("POST", f"/api/admin/users/{uid}", {"active": False})
        self.assertEqual(c.code("GET", "/api/me"), 401)
        my_id = admin.ok("GET", "/api/me")["user"]["id"]
        self.assertEqual(admin.code("POST", f"/api/admin/users/{my_id}", {"active": False}), 400)
        self.assertEqual(admin.code("DELETE", f"/api/admin/users/{my_id}"), 400)


class TeamTests(unittest.TestCase):
    def setUp(self):
        server._hits.clear()

    def test_teams_are_isolated(self):
        admin = admin_client()
        t1, t2 = new_team(admin), new_team(admin)
        p, _ = new_user(admin, t1)
        q, _ = new_user(admin, t2)
        self.assertEqual(p.code("GET", f"/api/teams/{t2}/week/{WEEK}"), 404)
        self.assertEqual(q.code("GET", f"/api/teams/{t1}/week/{WEEK}"), 404)
        self.assertEqual(q.code("GET", f"/api/teams/{t1}/stats"), 404)
        self.assertEqual([t["id"] for t in p.ok("GET", "/api/me")["teams"]], [t1])

    def test_global_admin_only_sees_teams_they_belong_to(self):
        admin = admin_client()
        t = new_team(admin)
        coach, _ = new_user(admin, t, role="admin")
        my_id = admin.ok("GET", "/api/me")["user"]["id"]
        admin.ok("DELETE", f"/api/teams/{t}/members/{my_id}")  # admin forlader holdet
        self.assertEqual(admin.code("GET", f"/api/teams/{t}/week/{WEEK}"), 404)
        self.assertEqual(coach.code("GET", "/api/admin/overview"), 403)  # holdadmin er ikke systemadmin
        self.assertEqual(coach.code("POST", "/api/admin/teams", {"name": "Hack"}), 403)

    def test_member_cannot_manage_team(self):
        admin = admin_client()
        t = new_team(admin)
        p, _ = new_user(admin, t)
        self.assertEqual(p.code("POST", f"/api/teams/{t}/invite", {"email": "z@example.com"}), 403)
        self.assertEqual(p.code("POST", f"/api/teams/{t}/children", {"names": "Ida Nielsen"}), 403)
        self.assertEqual(p.code("POST", f"/api/teams/{t}", {"name": "X", "days": [0]}), 403)

    def test_team_admin_can_invite_and_last_admin_is_protected(self):
        admin = admin_client()
        t = new_team(admin)
        coach, coach_id = new_user(admin, t, role="admin")
        info = coach.ok("POST", f"/api/teams/{t}/invite", {"email": "kid-parent@example.com", "role": "member"})
        self.assertIn("#invite=", info["link"])
        my_id = admin.ok("GET", "/api/me")["user"]["id"]
        admin.ok("DELETE", f"/api/teams/{t}/members/{my_id}")  # admin forlader holdet (coach er stadig holdadmin)
        self.assertEqual(coach.code("DELETE", f"/api/teams/{t}/members/{coach_id}"), 400)  # sidste holdadmin

    def test_children_need_full_name_and_parents_and_phone_are_visible_to_members(self):
        admin = admin_client()
        t = new_team(admin)
        p, pid = new_user(admin, t, phone="40 12 34 56")
        self.assertEqual(admin.code("POST", f"/api/teams/{t}/children", {"names": "Ida"}), 400)
        admin.ok("POST", f"/api/teams/{t}/children", {"names": "Ida Nielsen, Agnes Holm"})
        week = p.ok("GET", f"/api/teams/{t}/week/{WEEK}")
        ids = {c["name"]: c["id"] for c in week["children"]}
        self.assertEqual(set(ids), {"Ida Nielsen", "Agnes Holm"})
        p.ok("POST", f"/api/teams/{t}/mychildren", {"child_ids": [ids["Ida Nielsen"]]})
        week = admin.ok("GET", f"/api/teams/{t}/week/{WEEK}")
        ida = [c for c in week["children"] if c["name"] == "Ida Nielsen"][0]
        self.assertEqual(ida["parents"], [pid])
        self.assertEqual({m["id"]: m["phone"] for m in week["members"]}[pid], "40123456")
        self.assertTrue(all(m["email"] is None for m in p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["members"]))


class CarTests(unittest.TestCase):
    def setUp(self):
        server._hits.clear()

    def setup_team(self):
        admin = admin_client()
        t = new_team(admin)
        admin.ok("POST", f"/api/teams/{t}/children", {"names": "Ida Nielsen, Agnes Holm, Matilde Berg, Lily Sand"})
        p, pid = new_user(admin, t)
        kids = {c["name"]: c["id"] for c in p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["children"]}
        return admin, t, p, pid, kids

    def car(self, c, t, vehicle, day=0, seats=2, direction="aflever", **extra):
        return c.ok("POST", f"/api/teams/{t}/cars", {"week": WEEK, "day": day, "dir": direction,
                                                    "vehicle_id": vehicle, "seats": seats, **extra})["id"]

    def test_vehicle_seats_per_day(self):
        admin, t, p, pid, kids = self.setup_team()
        vid = p.ok("POST", "/api/vehicles", {"name": "Volvo", "capacity": 4})["id"]
        self.assertEqual(p.code("POST", f"/api/teams/{t}/cars", {"week": WEEK, "day": 0, "dir": "hent", "vehicle_id": vid, "seats": 5}), 400)
        self.car(p, t, vid, day=0, seats=2)
        self.car(p, t, vid, day=1, seats=3)  # samme bil, andet antal pladser en anden dag
        seats = sorted(c["seats"] for c in p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["cars"])
        self.assertEqual(seats, [2, 3])
        p.ok("POST", "/api/vehicles", {"id": vid, "name": "Volvo", "capacity": 2})  # kapacitet klemmer pladser
        seats = sorted(c["seats"] for c in p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["cars"])
        self.assertEqual(seats, [2, 2])

    def test_vehicles_are_private_to_owner(self):
        admin, t, p, pid, kids = self.setup_team()
        vid = p.ok("POST", "/api/vehicles", {"name": "Volvo", "capacity": 4})["id"]
        q, _ = new_user(admin, t)
        self.assertEqual(q.code("POST", f"/api/teams/{t}/cars", {"week": WEEK, "day": 0, "dir": "hent", "vehicle_id": vid, "seats": 1}), 404)
        self.assertEqual(q.code("DELETE", f"/api/vehicles/{vid}"), 200)  # sletter kun egne (ingen effekt)
        self.assertEqual(len(p.ok("GET", "/api/me")["vehicles"]), 1)

    def test_capacity_and_moving_riders(self):
        admin, t, p, pid, kids = self.setup_team()
        vid = p.ok("POST", "/api/vehicles", {"name": "Volvo", "capacity": 4})["id"]
        car = self.car(p, t, vid, seats=2)
        for name in ("Agnes Holm", "Matilde Berg"):
            p.ok("POST", f"/api/teams/{t}/cars/{car}/riders", {"child_id": kids[name]})
        self.assertEqual(p.call("POST", f"/api/teams/{t}/cars/{car}/riders", {"child_id": kids["Lily Sand"]})[1]["error"], "Bilen er fuld")
        self.assertEqual(p.code("POST", f"/api/teams/{t}/cars", {"week": WEEK, "day": 0, "dir": "aflever", "vehicle_id": vid, "seats": 1}), 400)
        q, _ = new_user(admin, t)
        v2 = q.ok("POST", "/api/vehicles", {"name": "Tesla", "capacity": 3})["id"]
        car2 = self.car(q, t, v2, seats=3)
        q.ok("POST", f"/api/teams/{t}/cars/{car2}/riders", {"child_id": kids["Agnes Holm"]})
        cars = p.ok("GET", f"/api/teams/{t}/week/{WEEK}")["cars"]
        self.assertEqual(sum(kids["Agnes Holm"] in c["riders"] for c in cars), 1)  # kun ét sted pr. dag/retning

    def test_only_driver_or_team_admin_removes_car(self):
        admin, t, p, pid, kids = self.setup_team()
        vid = p.ok("POST", "/api/vehicles", {"name": "Volvo", "capacity": 4})["id"]
        car = self.car(p, t, vid)
        q, _ = new_user(admin, t)
        self.assertEqual(q.code("DELETE", f"/api/teams/{t}/cars/{car}"), 403)
        outsider, _ = new_user(admin, new_team(admin))
        self.assertEqual(outsider.code("DELETE", f"/api/teams/{t}/cars/{car}"), 404)
        self.assertEqual(outsider.code("POST", f"/api/teams/{t}/cars/{car}/riders", {"child_id": kids["Lily Sand"]}), 404)
        self.assertEqual(admin.code("DELETE", f"/api/teams/{t}/cars/{car}"), 200)

    def test_driver_phone_and_stats(self):
        admin, t, p, pid, kids = self.setup_team()
        vid = p.ok("POST", "/api/vehicles", {"name": "Volvo", "capacity": 4})["id"]
        car = self.car(p, t, vid, note="henter kl. 15")
        p.ok("POST", f"/api/teams/{t}/cars/{car}/riders", {"child_id": kids["Ida Nielsen"]})
        week = p.ok("GET", f"/api/teams/{t}/week/{WEEK}")
        self.assertEqual(week["cars"][0]["phone"], "12345678")
        stats = p.ok("GET", f"/api/teams/{t}/stats")
        self.assertEqual([d["driven"] for d in stats["drivers"] if d["carried"]], [1])


if __name__ == "__main__":
    unittest.main()
