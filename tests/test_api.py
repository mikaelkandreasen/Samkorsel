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
    return admin.ok("POST", "/api/admin/teams", {"name": name or f"Hold {next(_counter)}"})["id"]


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
