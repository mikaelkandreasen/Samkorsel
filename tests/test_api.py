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


PAST, FUTURE = "2026-W02", "2027-W40"  # uge 2 2026 ligger altid i fortiden, uge 40 2027 i fremtiden
_y, _w, _ = (server.today() - server.dt.timedelta(days=7)).isocalendar()
RECENT = f"{_y}-W{_w:02d}"
_y, _w, _ = (server.today() + server.dt.timedelta(days=14)).isocalendar()
SOON = f"{_y}-W{_w:02d}"  # inden for kalenderfeedets vindue (8 uger frem)  # for 7-13 dage siden: inden for vinduet, hvor uafklarede ture vises


class Recorder:
    """Opsamler de mails, serveren ville have sendt (tests sender aldrig rigtig mail)."""

    def __enter__(self):
        self.sent, self.orig = [], server.queue_mails
        server.queue_mails = lambda mails: self.sent.extend(m for m in mails if m[0])
        return self

    def __exit__(self, *a):
        server.queue_mails = self.orig

    def to(self, user_id_email):
        return [m for m in self.sent if m[0] == user_id_email]


def parent_email(admin, uid):
    return next(u["email"] for u in admin.ok("GET", "/api/admin/overview")["users"] if u["id"] == uid)


class ClosedLoopTests(unittest.TestCase):
    """Lukket kørselsflow: status pr. barn, uafklarede ture, aflysning med omfordeling og besked."""

    def setUp(self):
        server._hits.clear()
        self.admin = admin_client()
        self.t = new_team(self.admin)
        self.admin.ok("POST", f"/api/teams/{self.t}/children", {"names": "Ida Nielsen, Agnes Holm, Matilde Berg"})
        self.kids = {c["name"]: c["id"] for c in self.admin.ok("GET", f"/api/teams/{self.t}/week/{PAST}")["children"]}
        self.driver, self.did = new_user(self.admin, self.t)
        self.other, self.oid = new_user(self.admin, self.t)
        self.parent, self.pid = new_user(self.admin, self.t)
        self.parent.ok("POST", f"/api/teams/{self.t}/mychildren", {"child_ids": [self.kids["Ida Nielsen"]]})

    def car(self, who, week=PAST, seats=3, day=0, dr="aflever"):
        vid = who.ok("POST", "/api/vehicles", {"name": "Bil", "capacity": 8})["id"]
        return who.ok("POST", f"/api/teams/{self.t}/cars", {"week": week, "day": day, "dir": dr, "vehicle_id": vid, "seats": seats})["id"]

    def put(self, who, car, *names):
        for n in names:
            who.ok("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": self.kids[n]})

    def week(self, c, w=PAST):
        return c.ok("GET", f"/api/teams/{self.t}/week/{w}")

    def status(self, c, car, name, st):
        return c.call("POST", f"/api/teams/{self.t}/cars/{car}/riders/{self.kids[name]}/status", {"status": st})[0]

    def test_status_flow_and_permissions(self):
        car = self.car(self.driver)
        self.put(self.driver, car, "Ida Nielsen", "Agnes Holm")
        self.assertEqual(self.week(self.driver)["cars"][0]["state"], "attention")  # dato passeret, ingen status
        self.assertEqual(self.status(self.other, car, "Ida Nielsen", "picked"), 403)  # ikke chaufføren
        self.assertEqual(self.status(Client(), car, "Ida Nielsen", "picked"), 401)
        self.assertEqual(self.status(self.driver, car, "Ida Nielsen", "teleporteret"), 400)
        self.assertEqual(self.status(self.driver, car, "Matilde Berg", "picked"), 404)  # ikke i bilen
        self.assertEqual(self.status(self.driver, car, "Ida Nielsen", "picked"), 200)
        self.assertEqual(self.status(self.admin, car, "Agnes Holm", "noshow"), 200)  # administrator må rette
        self.assertEqual(self.week(self.driver)["cars"][0]["state"], "attention")  # Ida mangler stadig at blive afleveret
        self.assertEqual(self.status(self.driver, car, "Ida Nielsen", "delivered"), 200)
        w = self.week(self.driver)["cars"][0]
        self.assertEqual(w["state"], "done")
        self.assertEqual(w["status"][str(self.kids["Ida Nielsen"])], "delivered")
        self.assertEqual(self.status(self.driver, car, "Ida Nielsen", ""), 200)  # fejlregistrering kan nulstilles
        self.assertEqual(self.week(self.driver)["cars"][0]["state"], "attention")

    def test_status_cannot_be_set_in_the_future_and_is_isolated(self):
        car = self.car(self.driver, FUTURE)
        self.put(self.driver, car, "Ida Nielsen")
        self.assertEqual(self.status(self.driver, car, "Ida Nielsen", "picked"), 400)
        self.assertEqual(self.week(self.driver, FUTURE)["cars"][0]["state"], "planned")
        outsider, _ = new_user(self.admin, new_team(self.admin))
        self.assertEqual(outsider.code("POST", f"/api/teams/{self.t}/cars/{car}/riders/{self.kids['Ida Nielsen']}/status", {"status": "picked"}), 404)

    def test_unresolved_trips_are_visible_to_the_right_people_only(self):
        car = self.car(self.driver, RECENT)
        self.put(self.driver, car, "Ida Nielsen")
        att = lambda c: c.ok("GET", f"/api/teams/{self.t}/stats")["attention"]  # noqa: E731
        self.assertEqual(len(att(self.admin)), 1)
        self.assertEqual(att(self.admin)[0]["children"], ["Ida Nielsen"])
        self.assertEqual(len(att(self.driver)), 1)  # chaufføren
        self.assertEqual(len(att(self.parent)), 1)  # barnets forælder
        self.assertEqual(att(self.other), [])  # uvedkommende medlem
        self.assertEqual(self.status(self.driver, car, "Ida Nielsen", "delivered"), 200)
        self.assertEqual(att(self.admin), [])

    def test_noshow_notifies_parent_and_admins_without_phone_numbers(self):
        car = self.car(self.driver)
        self.put(self.driver, car, "Ida Nielsen")
        with Recorder() as rec:
            self.status(self.driver, car, "Ida Nielsen", "noshow")
        got = {m[0] for m in rec.sent}
        self.assertIn(parent_email(self.admin, self.pid), got)
        self.assertIn(ADMIN_EMAIL, got)
        self.assertNotIn(parent_email(self.admin, self.oid), got)
        self.assertTrue(all("12 34 56 78" not in m[2] for m in rec.sent))

    def test_cancelled_car_moves_children_and_notifies_parents(self):
        a, b = self.car(self.driver, FUTURE, 3), self.car(self.other, FUTURE, 3)
        self.put(self.driver, a, "Ida Nielsen", "Agnes Holm")
        with Recorder() as rec:
            res = self.driver.ok("DELETE", f"/api/teams/{self.t}/cars/{a}")
        self.assertEqual((res["moved"], res["missing"]), (2, 0))
        w = self.week(self.admin, FUTURE)
        self.assertEqual([c["id"] for c in w["cars"]], [b])
        self.assertEqual(sorted(w["cars"][0]["riders"]), sorted([self.kids["Ida Nielsen"], self.kids["Agnes Holm"]]))
        mails = rec.to(parent_email(self.admin, self.pid))
        self.assertEqual(len(mails), 1)
        self.assertIn("flyttet til", mails[0][2])
        self.assertEqual(rec.to(ADMIN_EMAIL), [])  # ingen mangler, så ingen alarm til administrator

    def test_cancelled_car_without_alternative_alerts_admin(self):
        a = self.car(self.driver, FUTURE, 3)
        self.put(self.driver, a, "Ida Nielsen")
        with Recorder() as rec:
            res = self.driver.ok("DELETE", f"/api/teams/{self.t}/cars/{a}")
        self.assertEqual((res["moved"], res["missing"]), (0, 1))
        self.assertIn("mangler nu plads", rec.to(parent_email(self.admin, self.pid))[0][2])
        self.assertIn("mangler plads efter aflysning", rec.to(ADMIN_EMAIL)[0][2])

    def test_full_alternative_car_is_never_overfilled_on_cancel(self):
        a, b = self.car(self.driver, FUTURE, 3), self.car(self.other, FUTURE, 1)
        self.put(self.driver, a, "Ida Nielsen", "Agnes Holm")
        res = self.driver.ok("DELETE", f"/api/teams/{self.t}/cars/{a}")
        self.assertEqual((res["moved"], res["missing"]), (1, 1))
        self.assertEqual(len(self.week(self.admin, FUTURE)["cars"][0]["riders"]), 1)
        self.assertEqual(self.week(self.admin, FUTURE)["cars"][0]["id"], b)

    def test_deactivating_driver_cancels_future_but_keeps_past(self):
        past, fut, other = self.car(self.driver, PAST), self.car(self.driver, FUTURE), self.car(self.other, FUTURE, 3)
        self.put(self.driver, fut, "Ida Nielsen")
        self.admin.ok("POST", f"/api/admin/users/{self.did}", {"active": False})
        self.assertEqual([c["id"] for c in self.week(self.admin, FUTURE)["cars"]], [other])
        self.assertEqual([c["id"] for c in self.week(self.admin, PAST)["cars"]], [past])  # historik bevares
        self.assertEqual(self.week(self.admin, FUTURE)["cars"][0]["riders"], [self.kids["Ida Nielsen"]])

    def test_member_removed_and_vehicle_deleted_cancel_future_cars(self):
        vid = self.driver.ok("POST", "/api/vehicles", {"name": "Min bil", "capacity": 4})["id"]
        self.driver.ok("POST", f"/api/teams/{self.t}/cars", {"week": FUTURE, "day": 1, "dir": "hent", "vehicle_id": vid, "seats": 2})
        self.put(self.driver, self.week(self.admin, FUTURE)["cars"][0]["id"], "Matilde Berg")
        with Recorder() as rec:
            self.driver.ok("DELETE", f"/api/vehicles/{vid}")
        self.assertEqual(self.week(self.admin, FUTURE)["cars"], [])
        self.assertIn(ADMIN_EMAIL, [m[0] for m in rec.sent])  # barnet mister sin plads: administrator får besked
        car = self.car(self.other, FUTURE, 2)
        self.put(self.other, car, "Agnes Holm")
        self.admin.ok("DELETE", f"/api/teams/{self.t}/members/{self.oid}")
        self.assertEqual(self.week(self.admin, FUTURE)["cars"], [])

    def test_child_deleted_while_in_rides_leaves_consistent_plan(self):
        car = self.car(self.driver, FUTURE)
        self.put(self.driver, car, "Ida Nielsen", "Agnes Holm")
        self.admin.ok("DELETE", f"/api/teams/{self.t}/children/{self.kids['Ida Nielsen']}")
        w = self.week(self.admin, FUTURE)
        self.assertEqual(w["cars"][0]["riders"], [self.kids["Agnes Holm"]])
        self.assertNotIn(self.kids["Ida Nielsen"], [n["child_id"] for n in w["needs"]])

    def test_audit_log_is_admin_only_and_has_no_phone_numbers(self):
        car = self.car(self.driver, FUTURE)
        self.put(self.driver, car, "Ida Nielsen")
        self.driver.ok("DELETE", f"/api/teams/{self.t}/cars/{car}")
        log = self.admin.ok("GET", f"/api/teams/{self.t}/log")["log"]
        self.assertEqual({e["action"] for e in log} >= {"bil_oprettet", "barn_i_bil", "bil_aflyst"}, True)
        self.assertNotIn("12 34 56 78", json.dumps(log))
        self.assertEqual(self.driver.code("GET", f"/api/teams/{self.t}/log"), 403)
        outsider, _ = new_user(self.admin, new_team(self.admin))
        self.assertEqual(outsider.code("GET", f"/api/teams/{self.t}/log"), 404)

    def test_fairness_breaks_ties_but_never_overrides_capacity(self):
        # driver har allerede kørt tre børn tirsdag; mandag skal et barn uden egen bil til den, der har kørt mindst
        busy = self.car(self.driver, FUTURE, 3, day=1)
        self.put(self.driver, busy, "Ida Nielsen", "Agnes Holm", "Matilde Berg")
        a, b = self.car(self.driver, FUTURE, 2), self.car(self.other, FUTURE, 2)
        self.admin.ok("POST", f"/api/teams/{self.t}/allocate", {"week": FUTURE, "day": 0, "dir": "aflever"})
        by = {c["id"]: c["riders"] for c in self.week(self.admin, FUTURE)["cars"] if c["day"] == 0}
        self.assertGreaterEqual(len(by[b]), len(by[a]))  # den med mindst belastning får mindst lige så mange
        self.assertTrue(all(len(v) <= 2 for v in by.values()))


class AllocationInvariantTests(unittest.TestCase):
    """Tilfældige scenarier: ingen bil overfyldes, ingen børn står to steder, og fordelingen kan gentages uden at flytte nogen."""

    def test_random_scenarios(self):
        import random
        rnd = random.Random(7)
        admin = admin_client()
        for round_ in range(12):
            server._hits.clear()
            t = new_team(admin)
            n_kids = rnd.randint(3, 12)
            admin.ok("POST", f"/api/teams/{t}/children", {"names": ", ".join(f"Barn{round_} Nr{i}" for i in range(n_kids))})
            kids = [c["id"] for c in admin.ok("GET", f"/api/teams/{t}/week/{PAST}")["children"]]
            drivers = [new_user(admin, t)[0] for _ in range(rnd.randint(1, 4))]
            for d in drivers:
                vid = d.ok("POST", "/api/vehicles", {"name": "B", "capacity": 8})["id"]
                d.ok("POST", f"/api/teams/{t}/cars", {"week": FUTURE, "day": 0, "dir": "aflever", "vehicle_id": vid, "seats": rnd.randint(1, 5)})
            for k in rnd.sample(kids, rnd.randint(0, len(kids) // 2)):  # nogle sidder allerede i en bil
                car = rnd.choice(admin.ok("GET", f"/api/teams/{t}/week/{FUTURE}")["cars"])
                admin.call("POST", f"/api/teams/{t}/cars/{car['id']}/riders", {"child_id": k})
            admin.ok("POST", f"/api/teams/{t}/allocate", {"week": FUTURE})
            before = admin.ok("GET", f"/api/teams/{t}/week/{FUTURE}")["cars"]
            seen = [r for c in before for r in c["riders"]]
            self.assertEqual(len(seen), len(set(seen)), "barn i to biler")
            self.assertTrue(all(len(c["riders"]) <= c["seats"] for c in before), "bil overfyldt")
            admin.ok("POST", f"/api/teams/{t}/allocate", {"week": FUTURE})
            self.assertEqual(before, admin.ok("GET", f"/api/teams/{t}/week/{FUTURE}")["cars"], "anden kørsel ændrede planen")


class ArchiveAndRetentionTests(unittest.TestCase):
    def setUp(self):
        server._hits.clear()

    def test_archive_hides_activity_and_restore_brings_it_back(self):
        admin = admin_client()
        t = new_team(admin)
        p, _ = new_user(admin, t)
        self.assertEqual(p.code("GET", f"/api/teams/{t}/week/{PAST}"), 200)
        admin.ok("POST", f"/api/admin/teams/{t}/archive", {"archived": True})
        self.assertEqual(p.code("GET", f"/api/teams/{t}/week/{PAST}"), 404)
        self.assertNotIn(t, [x["id"] for x in p.ok("GET", "/api/me")["teams"]])
        self.assertEqual(admin.code("GET", f"/api/teams/{t}/week/{PAST}"), 404)  # også administratoren skal først gendanne
        row = next(x for x in admin.ok("GET", "/api/admin/overview")["teams"] if x["id"] == t)
        self.assertEqual(row["archived_at"], server.today().isoformat())
        self.assertEqual(p.code("POST", f"/api/admin/teams/{t}/archive", {"archived": False}), 403)  # kun systemadministrator
        admin.ok("POST", f"/api/admin/teams/{t}/archive", {"archived": False})
        self.assertEqual(p.code("GET", f"/api/teams/{t}/week/{PAST}"), 200)

    def test_ended_activity_is_flagged(self):
        admin = admin_client()
        t = admin.ok("POST", "/api/admin/teams", {"name": "Gammel", "weeks": [{"from": "2026-W01", "to": "2026-W02"}]})["id"]
        row = next(x for x in admin.ok("GET", "/api/admin/overview")["teams"] if x["id"] == t)
        self.assertTrue(row["ended"])

    def test_retention_purges_only_expired_archived_activities(self):
        admin = admin_client()
        old, recent, live = new_team(admin), new_team(admin), new_team(admin)
        admin.ok("POST", f"/api/teams/{old}/children", {"names": "Ida Nielsen"})
        for t in (old, recent):
            admin.ok("POST", f"/api/admin/teams/{t}/archive", {"archived": True})
        with closing(server.db()) as c, c:
            c.execute("UPDATE teams SET archived_at=? WHERE id=?", ((server.today() - server.dt.timedelta(days=400)).isoformat(), old))
        orig, server.RETENTION_DAYS = server.RETENTION_DAYS, 365
        try:
            self.assertEqual(server.purge_expired(), 1)
            server.RETENTION_DAYS = 0  # 0 = slet aldrig automatisk
            with closing(server.db()) as c, c:
                c.execute("UPDATE teams SET archived_at='2000-01-01' WHERE id=?", (recent,))
            self.assertEqual(server.purge_expired(), 0)
        finally:
            server.RETENTION_DAYS = orig
        with closing(server.db()) as c:
            ids = {r[0] for r in c.execute("SELECT id FROM teams")}
            kids = c.execute("SELECT COUNT(*) FROM children WHERE team_id=?", (old,)).fetchone()[0]
        self.assertNotIn(old, ids)
        self.assertEqual(kids, 0)  # børnene er slettet sammen med aktiviteten
        self.assertTrue({recent, live} <= ids)


class BackupTests(unittest.TestCase):
    def test_backup_is_verified_copied_and_restorable_on_clean_install(self):
        admin = admin_client()
        t = new_team(admin, "Backuptest")
        admin.ok("POST", f"/api/teams/{t}/children", {"names": "Ida Nielsen"})
        copy_dir = Path(TMP) / "ekstern"
        orig = server.BACKUP_COPY_DIR
        server.BACKUP_COPY_DIR = copy_dir
        try:
            path = server.make_backup()
        finally:
            server.BACKUP_COPY_DIR = orig
        self.assertTrue((copy_dir / path.name).exists())  # kopi på anden placering
        self.assertEqual(server.check_db_file(path)[0], True)
        # gendannelse på en ren installation: ny datamappe, kopiér backup, åbn og find data
        clean = Path(tempfile.mkdtemp(prefix="samkorsel-restore-"))
        try:
            shutil.copy2(copy_dir / path.name, clean / "samkorsel.db")
            with closing(__import__("sqlite3").connect(clean / "samkorsel.db")) as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM teams WHERE name='Backuptest'").fetchone()[0], 1)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM children ch JOIN teams t ON t.id=ch.team_id "
                                           "WHERE t.name='Backuptest' AND ch.name='Ida Nielsen'").fetchone()[0], 1)
        finally:
            shutil.rmtree(clean, ignore_errors=True)

    def test_corrupt_backup_is_detected_and_status_is_reported(self):
        bad = Path(TMP) / "ødelagt.db"
        bad.write_bytes(b"SQLite format 3\x00" + b"\x00" * 100 + b"garbage" * 500)
        self.assertFalse(server.check_db_file(bad)[0])
        server.set_state("backup_last", server.now())
        server.set_state("backup_ok", 1)
        server.set_state("backup_error", "")
        b = admin_client().ok("GET", "/api/admin/overview")["backup"]
        self.assertTrue(b["ok"])
        self.assertFalse(b["stale"])
        server.set_state("backup_ok", 0)
        server.set_state("backup_error", "diskfejl")
        b = admin_client().ok("GET", "/api/admin/overview")["backup"]
        self.assertEqual((b["ok"], b["error"]), (False, "diskfejl"))

    def test_only_admins_see_backup_status(self):
        admin = admin_client()
        p, _ = new_user(admin, new_team(admin))
        self.assertEqual(p.code("GET", "/api/admin/overview"), 403)


class AccountSafetyTests(unittest.TestCase):
    def setUp(self):
        server._hits.clear()

    def test_invitation_cannot_be_reused_or_used_after_expiry(self):
        admin = admin_client()
        t = new_team(admin)
        info = admin.ok("POST", "/api/admin/invite", {"email": "engang@example.com", "name": "En Gang", "team_id": t})
        token = info["link"].split("#invite=")[1]
        c = Client()
        c.ok("POST", "/api/accept", {"token": token, "password": "test-password-1", "name": "En Gang", "phone": "12345678"})
        self.assertIn(Client().code("POST", "/api/accept", {"token": token, "password": "test-password-2", "name": "X", "phone": "12345678"}), (400, 404))
        info2 = admin.ok("POST", "/api/admin/invite", {"email": "udloebet@example.com", "name": "Ud Løbet", "team_id": t})
        token2 = info2["link"].split("#invite=")[1]
        with closing(server.db()) as conn, conn:
            conn.execute("UPDATE tokens SET expires_at=1 WHERE user_id=?", (info2["user_id"],))
        self.assertIn(Client().code("POST", "/api/accept", {"token": token2, "password": "test-password-1", "name": "X", "phone": "12345678"}), (400, 404))

    def test_manifest_is_served_without_weakening_csp(self):
        with urllib.request.urlopen(BASE + "/manifest.webmanifest") as r:  # noqa: S310
            self.assertIn("manifest+json", r.headers["Content-Type"])
            self.assertEqual(json.loads(r.read())["short_name"], "Samkørsel")
            self.assertNotIn("unsafe", r.headers["Content-Security-Policy"])


class FreezeTests(unittest.TestCase):
    """Blød frysning: ændringer er mulige, men kræver bekræftelse, og alle medlemmer får besked om ændringen."""

    def setUp(self):
        server._hits.clear()
        self.admin = admin_client()
        self.t = new_team(self.admin)
        self.admin.ok("POST", f"/api/teams/{self.t}/children", {"names": "Ida Nielsen, Agnes Holm"})
        self.kids = {c["name"]: c["id"] for c in self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")["children"]}
        self.d, self.did = new_user(self.admin, self.t)
        self.p, self.pid = new_user(self.admin, self.t)
        self.vid = self.d.ok("POST", "/api/vehicles", {"name": "Bil", "capacity": 4})["id"]
        self.car_body = {"week": FUTURE, "day": 0, "dir": "aflever", "vehicle_id": self.vid, "seats": 3}

    def freeze(self, on=True):
        return self.admin.ok("POST", f"/api/teams/{self.t}/freeze", {"frozen": on})

    def week(self, c=None):
        return (c or self.admin).ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")

    def test_only_owner_can_freeze_and_state_is_visible(self):
        self.assertEqual(self.p.code("POST", f"/api/teams/{self.t}/freeze", {"frozen": True}), 403)
        outsider, _ = new_user(self.admin, new_team(self.admin))
        self.assertEqual(outsider.code("POST", f"/api/teams/{self.t}/freeze", {"frozen": True}), 404)
        self.assertEqual(self.week()["team"]["frozen_at"], "")
        with Recorder() as rec:
            self.freeze()
        self.assertEqual(len(rec.sent), 3)  # alle medlemmer får besked (admin + to forældre)
        self.assertTrue(self.week(self.p)["team"]["frozen_at"])

    def test_unfrozen_plan_needs_no_confirmation(self):
        self.assertEqual(self.d.code("POST", f"/api/teams/{self.t}/cars", self.car_body), 200)

    def test_frozen_change_requires_token_and_notifies_everyone(self):
        self.freeze()
        status, data, _ = self.d.call("POST", f"/api/teams/{self.t}/cars", self.car_body)
        self.assertEqual(status, 409)
        tok = data["frozen_token"]
        self.assertEqual(self.d.code("POST", f"/api/teams/{self.t}/cars", {**self.car_body, "confirm_frozen": "forkert"}), 409)
        self.assertEqual(self.week()["cars"], [])  # intet er ændret endnu
        with Recorder() as rec:
            car = self.d.ok("POST", f"/api/teams/{self.t}/cars", {**self.car_body, "confirm_frozen": tok})["id"]
        self.assertEqual(len(rec.sent), 3)
        self.assertTrue(all("Ny bil" in m[2] and "mandag" in m[2] for m in rec.sent))
        self.assertTrue(all("12 34 56 78" not in m[2] for m in rec.sent))
        changes = self.week(self.p)["frozen_changes"]
        self.assertEqual(len(changes), 1)
        self.assertIn("Ny bil", changes[0]["detail"])
        # token er knyttet til brugeren: en anden kan ikke genbruge den
        self.assertEqual(self.p.code("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": self.kids["Ida Nielsen"], "confirm_frozen": tok}), 409)

    def test_every_plan_changing_endpoint_is_gated(self):
        car = self.d.ok("POST", f"/api/teams/{self.t}/cars", self.car_body)["id"]
        self.d.ok("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": self.kids["Agnes Holm"]})
        self.freeze()
        ida = self.kids["Ida Nielsen"]
        calls = [
            ("POST", f"/api/teams/{self.t}/cars", {**self.car_body, "seats": 2}, self.d),
            ("POST", f"/api/teams/{self.t}/copy-week", {"from": FUTURE, "to": "2027-W41"}, self.d),
            ("DELETE", f"/api/teams/{self.t}/cars/{car}", None, self.d),
            ("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": ida}, self.d),
            ("DELETE", f"/api/teams/{self.t}/cars/{car}/riders/{self.kids['Agnes Holm']}", None, self.d),
            ("POST", f"/api/teams/{self.t}/allocate", {"week": FUTURE}, self.d),
            ("POST", f"/api/teams/{self.t}/needs", {"child_id": ida, "week": FUTURE, "day": 0, "dir": "aflever", "needed": False}, self.admin),
            ("POST", f"/api/teams/{self.t}/absence", {"child_id": ida, "week": FUTURE, "absent": True}, self.admin),
            ("POST", f"/api/teams/{self.t}/times/week", {"week": FUTURE, "day": 0, "dir": "aflever", "time": "09:00"}, self.admin),
        ]
        for method, path, body, who in calls:
            self.assertEqual(who.code(method, path, body), 409, f"{method} {path} burde være beskyttet")
        self.assertEqual(len(self.week()["cars"]), 1)  # intet blev ændret
        self.assertEqual(self.week()["cars"][0]["riders"], [self.kids["Agnes Holm"]])

    def test_delete_is_confirmed_with_query_token_and_status_is_not_gated(self):
        car = self.d.ok("POST", f"/api/teams/{self.t}/cars", {**self.car_body, "week": PAST})["id"]
        self.d.ok("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": self.kids["Ida Nielsen"]})
        self.freeze()
        # kørselsstatus er daglig drift og påvirkes ikke af frysningen
        self.assertEqual(self.d.code("POST", f"/api/teams/{self.t}/cars/{car}/riders/{self.kids['Ida Nielsen']}/status", {"status": "delivered"}), 200)
        tok = self.d.call("DELETE", f"/api/teams/{self.t}/cars/{car}")[1]["frozen_token"]
        with Recorder() as rec:
            self.assertEqual(self.d.code("DELETE", f"/api/teams/{self.t}/cars/{car}?confirm_frozen={tok}"), 200)
        self.assertTrue(any("Bil aflyst" in m[2] for m in rec.sent))

    def test_reopening_removes_the_gate(self):
        self.freeze()
        self.assertEqual(self.d.code("POST", f"/api/teams/{self.t}/cars", self.car_body), 409)
        self.freeze(False)
        self.assertEqual(self.d.code("POST", f"/api/teams/{self.t}/cars", self.car_body), 200)
        self.assertEqual(self.week()["frozen_changes"], [])


class ExtraFeatureTests(unittest.TestCase):
    """Kalender-feed, påmindelser, autostole, fravær, eksport, masseinvitation og sæsonkopi."""

    def setUp(self):
        server._hits.clear()
        self.admin = admin_client()
        self.t = new_team(self.admin)
        self.admin.ok("POST", f"/api/teams/{self.t}/children", {"names": "Ida Nielsen, Agnes Holm"})
        self.kids = {c["name"]: c["id"] for c in self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")["children"]}
        self.d, self.did = new_user(self.admin, self.t)
        self.p, self.pid = new_user(self.admin, self.t)
        self.o, self.oid = new_user(self.admin, self.t)
        self.p.ok("POST", f"/api/teams/{self.t}/mychildren", {"child_ids": [self.kids["Ida Nielsen"]]})

    def car(self, who=None, week=FUTURE, seats=3, day=0, dr="aflever", kits=0):
        who = who or self.d
        vid = who.ok("POST", "/api/vehicles", {"name": "Bil", "capacity": 8, "seat_kits": kits})["id"]
        return who.ok("POST", f"/api/teams/{self.t}/cars", {"week": week, "day": day, "dir": dr, "vehicle_id": vid, "seats": seats})["id"]

    def get_ics(self, url):
        with urllib.request.urlopen(url.replace("http://test.invalid", BASE)) as r:  # noqa: S310 – kun localhost
            self.assertIn("text/calendar", r.headers["Content-Type"])
            return r.read().decode()

    # --- kalender ---
    def test_calendar_feed_is_private_minimal_and_revocable(self):
        car = self.car(week=SOON)
        self.d.ok("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": self.kids["Ida Nielsen"]})
        self.admin.ok("POST", f"/api/teams/{self.t}/times", {"times": [{"day": 0, "dir": "aflever", "time": "16:30"}]})
        durl = self.d.ok("POST", "/api/calendar", {})["url"]
        purl = self.p.ok("POST", "/api/calendar", {})["url"]
        ourl = self.o.ok("POST", "/api/calendar", {})["url"]
        d_ics, p_ics, o_ics = self.get_ics(durl), self.get_ics(purl), self.get_ics(ourl)
        self.assertIn("Kører aflevering", d_ics)
        self.assertIn("DTSTART:", d_ics)
        self.assertIn("T163000", d_ics)  # aktivitetens tidspunkt
        self.assertIn("Kørsel aflevering", p_ics)  # forælderen ser sit barns kørsel
        self.assertNotIn("VEVENT", o_ics)  # uvedkommende medlem: ingen begivenheder
        self.assertIn("Børn med i bilen: Ida Nielsen", d_ics)  # chaufføren ser hvem der skal med
        self.assertIn("Ida Nielsen kører med", p_ics)  # forælderen ser, hvem barnet kører med
        self.assertIn(f"Bruger {self.did - 0}", "Bruger") if False else None
        self.assertIn("med Bruger", p_ics)
        self.assertNotIn("Ida", o_ics)
        for ics in (d_ics, p_ics):
            self.assertNotIn("12 34 56 78", ics)  # aldrig telefonnumre
        with closing(server.db()) as c:  # kun hash gemmes
            self.assertEqual(c.execute("SELECT COUNT(*) FROM calendar_tokens WHERE token_hash=?", (durl.split("/cal/")[1][:-4],)).fetchone()[0], 0)
        self.d.ok("POST", "/api/calendar", {})  # nulstil: gammelt link virker ikke mere
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get_ics(durl)
        self.assertEqual(cm.exception.code, 404)
        self.assertEqual(self.d.ok("GET", "/api/me")["user"]["calendar"], True)
        self.d.ok("DELETE", "/api/calendar", {})
        self.assertEqual(self.d.ok("GET", "/api/me")["user"]["calendar"], False)
        with self.assertRaises(urllib.error.HTTPError):
            self.get_ics(BASE + "/cal/" + "x" * 30 + ".ics")

    # --- påmindelser ---
    def test_reminders_once_per_day_respect_opt_out_and_hide_phones(self):
        when = server.dt.datetime(2027, 3, 14, 18, 0)  # søndag aften: i morgen er mandag, uge 2027-W11
        wk = "2027-W11"
        car = self.car(week=wk)
        self.d.ok("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": self.kids["Ida Nielsen"]})
        mails = {}
        with Recorder() as rec:
            self.assertEqual(server.send_reminders(server.dt.datetime(2027, 3, 14, 12, 0)), 0)  # for tidligt
            server.send_reminders(when)
        for m in rec.sent:
            mails.setdefault(m[0], m)
        de, pe = parent_email(self.admin, self.did), parent_email(self.admin, self.pid)
        self.assertIn("Du kører aflevering", mails[de][2])
        self.assertIn("Ida Nielsen: aflevering", mails[pe][2])
        self.assertIn("kørsler mangler chauffør", mails[ADMIN_EMAIL][2])  # administratoren får antal uden chauffør
        self.assertTrue(all("12 34 56 78" not in m[2] for m in rec.sent))
        with Recorder() as rec2:
            server.send_reminders(when)
        self.assertEqual([m for m in rec2.sent if m[0] in (de, pe)], [])  # kun én gang pr. dag
        # fravalg
        self.p.ok("POST", "/api/account", {"name": "P", "phone": "12 34 56 78", "remind": False})
        with closing(server.db()) as c, c:
            c.execute("DELETE FROM reminders_sent")
        with Recorder() as rec3:
            server.send_reminders(when)
        self.assertNotIn(pe, [m[0] for m in rec3.sent])
        self.assertIn(de, [m[0] for m in rec3.sent])

    # --- autostole ---
    def test_car_seat_is_a_hard_constraint_for_manual_and_automatic_placement(self):
        ida, agnes = self.kids["Ida Nielsen"], self.kids["Agnes Holm"]
        self.assertEqual(self.o.code("POST", f"/api/teams/{self.t}/children/{ida}/seat", {"needs_seat": True}), 403)
        self.p.ok("POST", f"/api/teams/{self.t}/children/{ida}/seat", {"needs_seat": True})
        self.admin.ok("POST", f"/api/teams/{self.t}/children/{agnes}/seat", {"needs_seat": True})
        none, one = self.car(self.d, kits=0), self.car(self.o, kits=1)
        self.assertEqual(self.d.code("POST", f"/api/teams/{self.t}/cars/{none}/riders", {"child_id": ida}), 400)
        self.assertEqual(self.o.code("POST", f"/api/teams/{self.t}/cars/{one}/riders", {"child_id": ida}), 200)
        self.assertEqual(self.o.code("POST", f"/api/teams/{self.t}/cars/{one}/riders", {"child_id": agnes}), 400)  # kun én pude
        self.admin.ok("POST", f"/api/teams/{self.t}/allocate", {"week": FUTURE})
        w = self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")
        by = {c["id"]: c["riders"] for c in w["cars"] if c["day"] == 0}
        self.assertEqual(by[none], [])  # bilen uden pude får ingen af børnene
        self.assertEqual(by[one], [ida])
        self.assertTrue(next(c for c in w["children"] if c["id"] == ida)["needs_seat"])

    # --- fravær ---
    def test_absence_removes_child_notifies_driver_and_is_reversible(self):
        car = self.car()
        ida = self.kids["Ida Nielsen"]
        self.d.ok("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": ida})
        self.assertEqual(self.o.code("POST", f"/api/teams/{self.t}/absence", {"child_id": ida, "week": FUTURE, "absent": True}), 403)
        with Recorder() as rec:
            self.assertEqual(self.p.ok("POST", f"/api/teams/{self.t}/absence", {"child_id": ida, "week": FUTURE, "absent": True})["removed"], 1)
        self.assertEqual([m[0] for m in rec.sent], [parent_email(self.admin, self.did)])
        w = self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")
        self.assertEqual((w["cars"][0]["riders"], w["absent"]), ([], [ida]))
        self.assertFalse(any(n["child_id"] == ida for n in w["needs"]))
        self.assertTrue(any(n["child_id"] == ida for n in self.admin.ok("GET", f"/api/teams/{self.t}/week/2027-W41")["needs"]))  # andre uger er urørte
        self.p.ok("POST", f"/api/teams/{self.t}/absence", {"child_id": ida, "week": FUTURE, "absent": False})
        w = self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")
        self.assertTrue(any(n["child_id"] == ida for n in w["needs"]))  # fast behov er bevaret

    # --- eksport, masseinvitation, sæsonkopi ---
    def test_export_is_admin_only_and_neutralises_formulas(self):
        self.o.ok("POST", "/api/account", {"name": "=HYPERLINK(1)", "phone": "12 34 56 78"})
        self.assertEqual(self.p.code("GET", f"/api/teams/{self.t}/export"), 403)
        out = self.admin.ok("GET", f"/api/teams/{self.t}/export")
        self.assertIn("Ida Nielsen", out["csv"])
        self.assertIn("\"'=HYPERLINK(1)\"", out["csv"])
        self.assertNotIn('"=HYPERLINK', out["csv"])
        self.assertTrue(out["filename"].endswith(".csv"))

    def test_mass_invite(self):
        res = self.admin.ok("POST", f"/api/teams/{self.t}/invite-many", {"emails": "a1@example.com, b1@example.com; ikke-en-mail"})["results"]
        self.assertEqual([bool(r["link"]) for r in res], [True, True, False])
        self.assertEqual(self.p.code("POST", f"/api/teams/{self.t}/invite-many", {"emails": "x@example.com"}), 403)
        self.assertEqual(self.admin.code("POST", f"/api/teams/{self.t}/invite-many", {"emails": ",".join(f"m{i}@example.com" for i in range(51))}), 400)

    def test_copy_season_keeps_children_members_needs_but_not_cars(self):
        self.car()
        self.admin.ok("POST", f"/api/teams/{self.t}/times", {"times": [{"day": 0, "dir": "aflever", "time": "16:30"}]})
        self.admin.ok("POST", f"/api/teams/{self.t}/children/{self.kids['Ida Nielsen']}/needs", {"slots": [{"day": 1, "dir": "hent"}]})
        self.assertEqual(self.p.code("POST", f"/api/teams/{self.t}/copy-season", {"name": "Ny", "weeks": ALL_WEEKS}), 403)
        self.assertEqual(self.admin.code("POST", f"/api/teams/{self.t}/copy-season", {"name": "Ny", "weeks": []}), 400)
        new = self.admin.ok("POST", f"/api/teams/{self.t}/copy-season", {"name": "Næste sæson", "weeks": [{"from": "2027-W35", "to": "2027-W45"}]})["id"]
        w = self.admin.ok("GET", f"/api/teams/{new}/week/2027-W40")
        self.assertEqual(sorted(c["name"] for c in w["children"]), ["Agnes Holm", "Ida Nielsen"])
        self.assertEqual(len(w["members"]), len(self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")["members"]))
        self.assertEqual(w["cars"], [])
        self.assertEqual([x for x in w["needs"] if x["child_id"] == next(c["id"] for c in w["children"] if c["name"] == "Ida Nielsen")],
                         [{"child_id": next(c["id"] for c in w["children"] if c["name"] == "Ida Nielsen"), "day": 1, "dir": "hent"}])
        self.assertEqual(w["time_defaults"], [{"day": 0, "dir": "aflever", "time": "16:30"}])
        self.assertEqual(len(self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")["cars"]), 1)  # den gamle er uberørt
        # forælderens kobling til barnet følger med
        self.assertEqual(len([c for c in self.p.ok("GET", f"/api/teams/{new}/week/2027-W40")["children"] if c["parents"]]), 1)


class LiftTests(unittest.TestCase):
    """«Vi henter hinanden»: voksne ønsker kørsel A→B (evt. tur/retur), andre tager turen."""

    def setUp(self):
        server._hits.clear()
        self.admin = admin_client()
        self.t = new_team(self.admin)
        self.a, self.aid = new_user(self.admin, self.t)
        self.b, self.bid = new_user(self.admin, self.t)
        self.c, self.cid = new_user(self.admin, self.t)
        self.day = (server.today() + server.dt.timedelta(days=3)).isoformat()
        self.body = {"origin": "Virring", "dest": "Aarhus H", "date": self.day, "time": "17:00", "pax": 2}

    def lifts(self, who):
        return who.ok("GET", f"/api/teams/{self.t}/lifts")["lifts"]

    def test_round_trip_creates_two_legs_with_swapped_places(self):
        self.a.ok("POST", f"/api/teams/{self.t}/lifts", {**self.body, "return_time": "22:30"})
        legs = self.lifts(self.b)
        self.assertEqual([(x["leg"], x["origin"], x["dest"], x["time"]) for x in legs],
                         [("ud", "Virring", "Aarhus H", "17:00"), ("retur", "Aarhus H", "Virring", "22:30")])
        self.assertEqual(legs[0]["pair"], legs[1]["pair"])
        self.assertEqual(legs[0]["requester"]["id"], self.aid)

    def test_validation(self):
        url = f"/api/teams/{self.t}/lifts"
        yesterday = (server.today() - server.dt.timedelta(days=1)).isoformat()
        for bad in ({"date": yesterday}, {"time": ""}, {"time": "25:99"}, {"origin": ""}, {"dest": "x" * 81}, {"pax": 9}, {"date": "i morgen"},
                    {"return_time": "16:00"}):  # retur før udtur samme dag
            self.assertEqual(self.a.code("POST", url, {**self.body, **bad}), 400, bad)
        self.assertEqual(self.a.code("POST", url, self.body), 200)
        outsider, _ = new_user(self.admin, new_team(self.admin))
        self.assertEqual(outsider.code("POST", url, self.body), 404)
        self.assertEqual(outsider.code("GET", url), 404)

    def test_take_release_and_conflicts(self):
        self.a.ok("POST", f"/api/teams/{self.t}/lifts", self.body)
        lid = self.lifts(self.a)[0]["id"]
        base = f"/api/teams/{self.t}/lifts/{lid}"
        self.assertEqual(self.a.code("POST", base + "/take", {}), 400)  # egen tur
        with Recorder() as rec:
            self.b.ok("POST", base + "/take", {})
        self.assertEqual([m[0] for m in rec.sent], [parent_email(self.admin, self.aid)])
        self.assertNotIn("12 34 56 78", rec.sent[0][2])
        self.assertEqual(self.c.code("POST", base + "/take", {}), 409)  # allerede taget
        self.assertEqual(self.lifts(self.c)[0]["driver"]["id"], self.bid)
        self.assertEqual(self.c.code("POST", base + "/release", {}), 403)
        with Recorder() as rec:
            self.b.ok("POST", base + "/release", {})
        self.assertEqual([m[0] for m in rec.sent], [parent_email(self.admin, self.aid)])
        self.assertIsNone(self.lifts(self.c)[0]["driver"])

    def test_subscribers_get_mail_for_new_requests_only_if_subscribed(self):
        self.c.ok("POST", f"/api/teams/{self.t}/lifts/subscribe", {"subscribed": True})
        self.a.ok("POST", f"/api/teams/{self.t}/lifts/subscribe", {"subscribed": True})
        with Recorder() as rec:
            self.a.ok("POST", f"/api/teams/{self.t}/lifts", self.body)
        self.assertEqual([m[0] for m in rec.sent], [parent_email(self.admin, self.cid)])  # ikke anmoderen selv, ikke b
        self.assertIn("Virring → Aarhus H", rec.sent[0][2])
        self.assertTrue(self.c.ok("GET", f"/api/teams/{self.t}/lifts")["subscribed"])
        self.c.ok("POST", f"/api/teams/{self.t}/lifts/subscribe", {"subscribed": False})
        with Recorder() as rec:
            self.a.ok("POST", f"/api/teams/{self.t}/lifts", self.body)
        self.assertEqual(rec.sent, [])

    def test_cancel_rules_and_pair_and_driver_notice(self):
        self.a.ok("POST", f"/api/teams/{self.t}/lifts", {**self.body, "return_time": "22:30"})
        ud, retur = self.lifts(self.a)
        self.b.ok("POST", f"/api/teams/{self.t}/lifts/{ud['id']}/take", {})
        self.assertEqual(self.c.code("DELETE", f"/api/teams/{self.t}/lifts/{ud['id']}"), 403)
        with Recorder() as rec:
            self.assertEqual(self.a.ok("DELETE", f"/api/teams/{self.t}/lifts/{ud['id']}?pair=1")["cancelled"], 2)
        self.assertEqual([m[0] for m in rec.sent], [parent_email(self.admin, self.bid)])
        self.assertEqual(self.lifts(self.a), [])
        self.assertEqual(self.a.code("POST", f"/api/teams/{self.t}/lifts/{retur['id']}/take", {}), 409)  # aflyst
        self.a.ok("POST", f"/api/teams/{self.t}/lifts", self.body)
        self.admin.ok("DELETE", f"/api/teams/{self.t}/lifts/{self.lifts(self.a)[0]['id']}")  # administrator må slette

    def test_leaving_member_releases_and_cancels(self):
        self.a.ok("POST", f"/api/teams/{self.t}/lifts", self.body)
        mine = self.lifts(self.a)[0]["id"]
        self.b.ok("POST", f"/api/teams/{self.t}/lifts", {**self.body, "origin": "Skanderborg"})
        theirs = next(x for x in self.lifts(self.a) if x["origin"] == "Skanderborg")["id"]
        self.a.ok("POST", f"/api/teams/{self.t}/lifts/{theirs}/take", {})
        self.c.ok("POST", f"/api/teams/{self.t}/lifts/{mine}/take", {})
        self.admin.ok("DELETE", f"/api/teams/{self.t}/members/{self.aid}")
        left = self.lifts(self.admin)
        self.assertEqual([x["origin"] for x in left], ["Skanderborg"])  # a's ønske er væk
        self.assertIsNone(left[0]["driver"])  # a's chaufførtur er åben igen

    def test_calendar_contains_lifts_for_both_sides(self):
        self.a.ok("POST", f"/api/teams/{self.t}/lifts", self.body)
        self.b.ok("POST", f"/api/teams/{self.t}/lifts/{self.lifts(self.a)[0]['id']}/take", {})
        with closing(server.db()) as c:
            a_ics = server.build_ics(c, c.execute("SELECT * FROM users WHERE id=?", (self.aid,)).fetchone())[0]
            b_ics = server.build_ics(c, c.execute("SELECT * FROM users WHERE id=?", (self.bid,)).fetchone())[0]
            c_ics = server.build_ics(c, c.execute("SELECT * FROM users WHERE id=?", (self.cid,)).fetchone())[0]
        self.assertIn("Kørsel med Bruger", a_ics)
        self.assertIn("T170000", a_ics)
        self.assertIn("Kører", b_ics)
        self.assertNotIn("VEVENT", c_ics)
        self.assertNotIn("12 34 56 78", a_ics + b_ics)


class V18Tests(unittest.TestCase):
    """Adresser, påmindelse 1 time før, CSV-import, overdragelse af administratorrolle og kørselsregnskab."""

    def setUp(self):
        server._hits.clear()
        self.admin = admin_client()
        self.t = new_team(self.admin)
        self.admin.ok("POST", f"/api/teams/{self.t}/children", {"names": "Ida Nielsen, Agnes Holm"})
        self.kids = {c["name"]: c["id"] for c in self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")["children"]}
        self.d, self.did = new_user(self.admin, self.t)
        self.p, self.pid = new_user(self.admin, self.t)
        self.o, self.oid = new_user(self.admin, self.t)
        self.ida = self.kids["Ida Nielsen"]
        self.p.ok("POST", f"/api/teams/{self.t}/mychildren", {"child_ids": [self.ida]})

    def child(self, who, wk=FUTURE):
        return next(c for c in who.ok("GET", f"/api/teams/{self.t}/week/{wk}")["children"] if c["id"] == self.ida)

    def car(self, week, day=0, dr="aflever"):
        vid = self.d.ok("POST", "/api/vehicles", {"name": "Bil", "capacity": 4})["id"]
        return self.d.ok("POST", f"/api/teams/{self.t}/cars", {"week": week, "day": day, "dir": dr, "vehicle_id": vid, "seats": 3})["id"]

    # --- adresser ---
    def test_address_only_visible_to_parent_admin_and_todays_driver(self):
        self.assertEqual(self.o.code("POST", f"/api/teams/{self.t}/children/{self.ida}/address", {"address": "Vej 1"}), 403)
        self.assertEqual(self.p.code("POST", f"/api/teams/{self.t}/children/{self.ida}/address", {"address": "x" * 121}), 400)
        self.p.ok("POST", f"/api/teams/{self.t}/children/{self.ida}/address", {"address": "Birkevej 12, Virring"})
        self.assertEqual(self.child(self.p)["address"], "Birkevej 12, Virring")
        self.assertEqual(self.child(self.admin)["address"], "Birkevej 12, Virring")
        self.assertEqual(self.child(self.o)["address"], "")
        # chaufføren ser kun adressen på kørselsdagen, ikke på andre dage
        self.assertEqual(self.child(self.d, RECENT)["address"], "")
        y, w, wd = server.today().isocalendar()
        this = f"{y}-W{w:02d}"
        car = self.car(this, day=wd - 1)
        self.d.ok("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": self.ida})
        self.assertEqual(self.child(self.d, this)["address"], "Birkevej 12, Virring")
        self.assertEqual(self.child(self.o, this)["address"], "")
        # aldrig i loggen
        log = self.admin.ok("GET", f"/api/teams/{self.t}/log")["log"]
        self.assertFalse(any("Birkevej" in x["detail"] for x in log))
        self.assertNotIn("Birkevej", self.admin.ok("GET", f"/api/teams/{self.t}/export")["csv"])

    # --- 1 time før ---
    def test_hour_reminder_driver_parents_once_and_opt_out(self):
        wk = "2027-W11"
        self.admin.ok("POST", f"/api/teams/{self.t}/times", {"times": [{"day": 0, "dir": "aflever", "time": "16:30"}]})
        car = self.car(wk)
        self.d.ok("POST", f"/api/teams/{self.t}/cars/{car}/riders", {"child_id": self.ida})
        dt = server.dt
        with Recorder() as rec:
            self.assertEqual(server.send_hour_reminders(dt.datetime(2027, 3, 15, 14, 0)), 0)  # for tidligt
            self.assertEqual(server.send_hour_reminders(dt.datetime(2027, 3, 15, 16, 45)), 0)  # for sent
            self.assertEqual(server.send_hour_reminders(dt.datetime(2027, 3, 15, 15, 40)), 2)
            self.assertEqual(server.send_hour_reminders(dt.datetime(2027, 3, 15, 15, 50)), 0)  # kun én gang
        to = {m[0]: m for m in rec.sent}
        self.assertIn("Ida Nielsen", to[parent_email(self.admin, self.did)][2])  # chaufføren ser børnenes navne
        self.assertIn("kl. 16:30", to[parent_email(self.admin, self.pid)][1])
        self.assertNotIn("12 34 56 78", "".join(m[2] for m in rec.sent))
        with closing(server.db()) as c, c:
            c.execute("DELETE FROM reminders_sent")
        self.p.ok("POST", "/api/account", {"name": "P", "phone": "12 34 56 78", "remind": False})
        with Recorder() as rec:
            self.assertEqual(server.send_hour_reminders(dt.datetime(2027, 3, 15, 15, 40)), 1)

    def test_hour_reminder_for_adult_lift(self):
        day = server.today() + server.dt.timedelta(days=0)
        self.o.ok("POST", f"/api/teams/{self.t}/lifts", {"origin": "A", "dest": "B", "date": day.isoformat(), "time": "18:00"})
        lid = self.d.ok("GET", f"/api/teams/{self.t}/lifts")["lifts"][0]["id"]
        self.d.ok("POST", f"/api/teams/{self.t}/lifts/{lid}/take", {})
        with Recorder() as rec:
            n = server.send_hour_reminders(server.dt.datetime.combine(day, server.dt.time(17, 20)))
        self.assertEqual(n, 2)
        self.assertEqual(sorted(m[0] for m in rec.sent), sorted([parent_email(self.admin, self.did), parent_email(self.admin, self.oid)]))

    # --- import ---
    def test_import_children_links_known_parents_and_skips_existing(self):
        pe = parent_email(self.admin, self.pid)
        text = f"Navn;Forælder\nIda Nielsen;{pe}\nMaja Berg;{pe}\nSofie Lund;ukendt@example.com\nOtto Hansen\n"
        self.assertEqual(self.p.code("POST", f"/api/teams/{self.t}/children-import", {"text": text}), 403)
        r = self.admin.ok("POST", f"/api/teams/{self.t}/children-import", {"text": text})
        self.assertEqual((r["added"], r["skipped"], r["unknown_emails"]), (3, 1, ["ukendt@example.com"]))
        self.assertEqual(r["linked"], 1)  # Maja; Ida var allerede koblet
        names = [c["name"] for c in self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")["children"]]
        self.assertEqual(len(names), 5)
        self.assertEqual(self.admin.code("POST", f"/api/teams/{self.t}/children-import", {"text": "Fornavn"}), 400)
        self.assertEqual(self.admin.code("POST", f"/api/teams/{self.t}/children-import", {"text": ""}), 400)

    # --- overdragelse ---
    def test_transfer_admin_role(self):
        new_admin, nid = new_user(self.admin, self.t)
        a2, a2id = new_user(self.admin, self.t)
        self.assertEqual(a2.code("POST", f"/api/teams/{self.t}/transfer", {"user_id": nid}), 403)
        self.admin.ok("POST", f"/api/teams/{self.t}/members/{a2id}", {"role": "admin"})
        outsider, oid = new_user(self.admin, new_team(self.admin))
        self.assertEqual(a2.code("POST", f"/api/teams/{self.t}/transfer", {"user_id": oid}), 404)
        self.assertEqual(a2.code("POST", f"/api/teams/{self.t}/transfer", {"user_id": a2id}), 400)
        with Recorder() as rec:
            a2.ok("POST", f"/api/teams/{self.t}/transfer", {"user_id": nid})
        self.assertEqual([m[0] for m in rec.sent], [parent_email(self.admin, nid)])
        roles = {m["id"]: m["role"] for m in self.admin.ok("GET", f"/api/teams/{self.t}/week/{FUTURE}")["members"]}
        self.assertEqual((roles[nid], roles[a2id]), ("admin", "member"))

    # --- regnskab ---
    def test_economy_counts_only_past_rides_and_hides_others(self):
        self.admin.ok("POST", f"/api/teams/{self.t}/km", {"km": 12})
        self.assertEqual(self.p.code("POST", f"/api/teams/{self.t}/km", {"km": 5}), 403)
        past = self.car(PAST)
        self.d.ok("POST", f"/api/teams/{self.t}/cars/{past}/riders", {"child_id": self.ida})
        self.car(FUTURE)
        r = self.admin.ok("GET", f"/api/teams/{self.t}/economy")
        self.assertEqual(r["km_per_ride"], 12)
        self.assertEqual([(x["rides"], x["children"], x["km"]) for x in r["rows"]], [(1, 1, 12)])
        self.assertEqual(len(self.o.ok("GET", f"/api/teams/{self.t}/economy")["rows"]), 0)  # kun egne tal
        self.assertEqual(len(self.d.ok("GET", f"/api/teams/{self.t}/economy")["rows"]), 1)
