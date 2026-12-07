#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
اختبارات SAEED AI v3 — بتشغّل السيرفر فعليًا وتكلمه بـ HTTP.

    python3 tests/test_app.py            # كل الاختبارات (من غير Postgres)
    TEST_PG=1 python3 tests/test_app.py  # وكمان مسار Postgres (محتاج pgserver)
"""

import http.cookiejar
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(APP_DIR, "app.py")
PASSED = []


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    """عميل HTTP بجلسة كوكيز لوحده."""

    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), NoRedirect()
        )

    def _do(self, req):
        try:
            with self.opener.open(req, timeout=30) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def get(self, path, headers=None):
        return self._do(urllib.request.Request(self.base + path, headers=headers or {}))

    def post_form(self, path, data, headers=None):
        body = urllib.parse.urlencode(data).encode()
        hdrs = {"Content-Type": "application/x-www-form-urlencoded"}
        hdrs.update(headers or {})
        req = urllib.request.Request(self.base + path, data=body, headers=hdrs)
        return self._do(req)

    def post_json(self, path, obj):
        req = urllib.request.Request(
            self.base + path, data=json.dumps(obj).encode(),
            headers={"Content-Type": "application/json"},
        )
        return self._do(req)

    def json(self, path):
        status, headers, body = self.get(path)
        return status, (json.loads(body.decode("utf-8")) if body else None)

    def cookie(self, name):
        for c in self.jar:
            if c.name == name:
                return c.value
        return None


class Server:
    """سيرفر app.py شغال على بورت فاضي."""

    def __init__(self, env_extra, tmpdir):
        self.port = free_port()
        self.base = "http://127.0.0.1:" + str(self.port)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", "/tmp"),
            "PYTHONUNBUFFERED": "1",
            "SAEED_DB": os.path.join(tmpdir, "test.db"),
            "SAEED_PROJECTS": os.path.join(tmpdir, "projects"),
        }
        env.update(env_extra)
        env.setdefault("PORT", str(self.port))
        self.env = env
        self.proc = subprocess.Popen(
            [sys.executable, APP], cwd=APP_DIR, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )

    def wait(self, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            if self.proc.poll() is not None:
                out = self.proc.stdout.read().decode("utf-8", "replace")
                err = self.proc.stderr.read().decode("utf-8", "replace")
                raise RuntimeError("server died:\n" + out + "\n" + err)
            try:
                with urllib.request.urlopen(self.base + "/healthz", timeout=2) as res:
                    if res.status == 200:
                        return self
            except Exception:
                time.sleep(0.15)
        raise RuntimeError("server did not start")

    def stop(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=8)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass

    def logs(self):
        try:
            return self.proc.stderr.read().decode("utf-8", "replace")
        except Exception:
            return ""


def tmp():
    return tempfile.mkdtemp(prefix="saeed-test-")


class LocalMode(unittest.TestCase):
    """نسخة الجهاز: من غير تسجيل دخول، كل حاجة زي الأول."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tmp()
        cls.server = Server(
            {
                "SAEED_DB": os.path.join(cls.dir, "local.db"),
                "SAEED_PROJECTS": os.path.join(cls.dir, "projects"),
                "SAEED_LOCAL": "1",
                "DAILY_MESSAGE_LIMIT": "1",
            },
            cls.dir,
        ).wait()
        cls.c = Client(cls.server.base)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_01_opens_without_login(self):
        status, headers, body = self.c.get("/")
        self.assertEqual(status, 200)
        self.assertIn("SAEED AI".encode(), body)

    def test_02_status_local_user(self):
        status, data = self.c.json("/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(data["user"]["username"], "saeed")
        self.assertFalse(data["hosted"])
        self.assertEqual(len(data["modes"]), 7)

    def test_03_chat_and_memory(self):
        status, _, data = self.c.post_json("/api/chat", {"text": "اسمي سعيد", "mode": "general"})
        self.assertEqual(status, 200)
        payload = json.loads(data)
        self.assertTrue(payload["reply"])
        self.assertTrue(any("اسمك" in f["fact"] for f in payload["facts"]))

    def test_04_civil_dxf_project(self):
        text = "ارسملي مسقط افقي لغرفة 5 متر في 4 متر بباب 90 سم وطلع DXF"
        status, _, data = self.c.post_json("/api/chat", {"text": text, "mode": "civil"})
        self.assertEqual(status, 200)
        payload = json.loads(data)
        project = payload.get("project")
        self.assertIsNotNone(project, payload["reply"])
        self.assertTrue(any(f.endswith(".dxf") for f in project["files"]))
        status, headers, body = self.c.get("/projects/" + project["slug"] + ".zip")
        self.assertEqual(status, 200)
        self.assertGreater(len(body), 100)


class HostedAuth(unittest.TestCase):
    """موقع منشور: حسابات، أدمن، عزل، حد يومي."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tmp()
        cls.server = Server(
            {
                "SAEED_DB": os.path.join(cls.dir, "hosted.db"),
                "SAEED_PROJECTS": os.path.join(cls.dir, "projects"),
                "ADMIN_PASSWORD": "admin-strong-pass-123",
                "ADMIN_PATH": "/admin-test-9f2a",
                "SESSION_SECRET": "test-secret-0123456789abcdef",
                "DAILY_MESSAGE_LIMIT": "3",
                "MAX_USERS": "50",
            },
            cls.dir,
        ).wait()
        cls.admin_path = "/admin-test-9f2a"

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def client(self):
        return Client(self.server.base)

    def test_01_gate(self):
        c = self.client()
        status, headers, body = c.get("/")
        self.assertEqual(status, 302)
        self.assertTrue(headers.get("Location", "").endswith("/login"))
        status, _, _ = c.get("/api/status")
        self.assertEqual(status, 401)

    def test_02_login_page_has_no_google(self):
        c = self.client()
        status, _, body = c.get("/login")
        self.assertEqual(status, 200)
        html = body.decode()
        # الدخول بجوجل مش موجود بالكل في النسخة دي
        self.assertNotIn("google", html.lower())
        self.assertIn("تسجيل الدخول", html)

        status, _, body = c.get("/signup")
        self.assertNotIn("google", body.decode().lower())

    def test_03_signup_login_isolation(self):
        a, b = self.client(), self.client()
        status, headers, _ = a.post_form(
            "/signup",
            {"username": "ahmed", "email": "ahmed@example.com", "password": "password123", "password2": "password123"},
        )
        self.assertEqual(status, 302)
        self.assertIsNotNone(a.cookie("saeed_session"))

        status, data = a.json("/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(data["user"]["username"], "ahmed")
        self.assertEqual(data["quota"]["limit"], 3)

        # إيميل مكرر
        dup = self.client()
        status, _, body = dup.post_form(
            "/signup",
            {"username": "Ahmed", "email": "other@example.com", "password": "password123", "password2": "password123"},
        )
        self.assertEqual(status, 409)
        self.assertIn("محجوز".encode(), body)

        # مستخدم تاني
        status, _, _ = b.post_form(
            "/signup",
            {"username": "mona", "email": "mona@example.com", "password": "password456", "password2": "password456"},
        )
        self.assertEqual(status, 302)

        # عزل الذاكرة
        a.post_json("/api/chat", {"text": "اسمي أحمد", "mode": "general"})
        status, data = a.json("/api/memory")
        self.assertTrue(len(data["facts"]) >= 1)
        status, data = b.json("/api/memory")
        self.assertEqual(data["facts"], [])

    def test_04_wrong_password_and_short_password(self):
        c = self.client()
        status, _, body = c.post_form("/login", {"username": "ahmed", "password": "wrong-one"})
        self.assertEqual(status, 401)
        self.assertIn("اسم المستخدم أو الباسورد غلط".encode(), body)
        self.assertIsNone(c.cookie("saeed_session"))

        # إيميل مش موجود: نفس الرسالة
        status, _, body = c.post_form("/login", {"username": "nobody", "password": "whatever1"})
        self.assertEqual(status, 401)
        self.assertIn("اسم المستخدم أو الباسورد غلط".encode(), body)

        # باسورد قصير عند التسجيل
        status, _, body = c.post_form(
            "/signup",
            {"username": "shorty", "email": "short@example.com", "password": "123", "password2": "123"},
        )
        self.assertEqual(status, 400)
        self.assertIn("8".encode(), body)

    def test_05_login_logout(self):
        c = self.client()
        status, headers, _ = c.post_form("/login", {"username": "ahmed", "password": "password123"})
        self.assertEqual(status, 302)
        status, _ = c.json("/api/status")
        self.assertEqual(status, 200)
        status, headers, _ = c.get("/logout")
        self.assertEqual(status, 302)
        status, _ = c.json("/api/status")
        self.assertEqual(status, 401)

    def test_06_quota(self):
        c = self.client()
        c.post_form("/login", {"username": "mona", "password": "password456"})
        codes = []
        for i in range(3):
            status, _, _ = c.post_json("/api/chat", {"text": "رسالة " + str(i), "mode": "general"})
            codes.append(status)
        self.assertEqual(codes, [200, 200, 200])
        status, _, body = c.post_json("/api/chat", {"text": "الرابعة", "mode": "general"})
        self.assertEqual(status, 429)
        data = json.loads(body)
        self.assertIn("حد الرسايل", data["error"])
        self.assertEqual(data["quota"]["left"], 0)

    def test_07_admin(self):
        c = self.client()
        status, _, body = c.get(self.admin_path)
        self.assertEqual(status, 200)
        self.assertIn("صفحة الأدمن".encode(), body)

        status, _, _ = c.post_form(self.admin_path, {"action": "login", "password": "wrong"})
        self.assertEqual(status, 401)
        self.assertIsNone(c.cookie("saeed_admin"))

        status, headers, _ = c.post_form(
            self.admin_path, {"action": "login", "password": "admin-strong-pass-123"}
        )
        self.assertEqual(status, 302)
        self.assertIsNotNone(c.cookie("saeed_admin"))

        status, _, body = c.get(self.admin_path)
        html = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("ahmed", html)
        self.assertIn("mona", html)
        self.assertNotIn("password123", html)
        csrf = re.search(r'name="csrf" value="([^"]+)"', html)
        self.assertIsNotNone(csrf)
        return c, csrf.group(1)

    def test_08_admin_actions(self):
        c, csrf = self.test_07_admin()
        # من غير csrf: مفيش تغيير
        status, _, _ = c.post_form(self.admin_path, {"action": "disable", "id": "2"})
        self.assertEqual(status, 302)

        # إيقاف منى (id=2)
        status, _, body = c.post_form(
            self.admin_path, {"action": "disable", "id": "2", "csrf": csrf}
        )
        self.assertEqual(status, 200)
        self.assertIn("اتوقف".encode(), body)

        m = self.client()
        status, _, body = m.post_form("/login", {"username": "mona", "password": "password456"})
        self.assertEqual(status, 403)
        self.assertIn("متوقف".encode(), body)

        # تشغيلها تاني
        c.post_form(self.admin_path, {"action": "enable", "id": "2", "csrf": csrf})
        status, _, _ = m.post_form("/login", {"username": "mona", "password": "password456"})
        self.assertEqual(status, 302)

        # حذف: يمسح المستخدم وكل بياناته
        status, _, body = c.post_form(
            self.admin_path, {"action": "delete", "id": "2", "csrf": csrf}
        )
        self.assertEqual(status, 200)
        self.assertNotIn("mona", body.decode())
        m2 = self.client()
        status, _, _ = m2.post_form("/login", {"username": "mona", "password": "password456"})
        self.assertEqual(status, 401)

    def test_09_admin_requires_password(self):
        """من غير ADMIN_PASSWORD صفحة الأدمن مش موجودة خالص."""
        d = tmp()
        srv = Server(
            {
                "SAEED_DB": os.path.join(d, "noadmin.db"),
                "SAEED_PROJECTS": os.path.join(d, "projects"),
                "ADMIN_PATH": "/admin-test-9f2a",
                "SESSION_SECRET": "test-secret-0123456789abcdef",
            },
            d,
        ).wait()
        try:
            c = Client(srv.base)
            status, _, _ = c.get("/admin-test-9f2a")
            self.assertEqual(status, 404)
        finally:
            srv.stop()
            shutil.rmtree(d, ignore_errors=True)

    def test_10_project_isolation(self):
        a, b = self.client(), self.client()
        a.post_form("/login", {"username": "ahmed", "password": "password123"})
        b.post_form(
            "/signup",
            {"username": "sara", "email": "", "password": "password789", "password2": "password789"},
        )
        # أحمد عنده حد 3 رسايل وواحدة استخدمها في test_03
        status, _, body = a.post_json("/api/chat", {"text": "اعملي لعبة تخمين", "mode": "general"})
        if status == 429:
            self.skipTest("quota consumed")
        payload = json.loads(body)
        project = payload.get("project")
        self.assertIsNotNone(project)
        status, data = b.json("/api/projects")
        self.assertEqual(data["projects"], [])
        status, _, _ = b.get("/projects/" + project["slug"] + ".zip")
        self.assertEqual(status, 404)


    def test_11_admin_reset_password(self):
        c = self.client()
        c.post_form(self.admin_path, {"action": "login", "password": "admin-strong-pass-123"})
        csrf = re.search(r'name="csrf" value="([^"]+)"', c.get(self.admin_path)[2].decode()).group(1)
        u = self.client()
        status, _, _ = u.post_form(
            "/signup",
            {"username": "resetme", "password": "oldpass123", "password2": "oldpass123"},
        )
        self.assertEqual(status, 302)

        html = c.get(self.admin_path)[2].decode()
        self.assertNotIn("pbkdf2", html)
        row = [r for r in html.split("<tr>") if "resetme" in r][0]
        uid = re.search(r'name="id" value="(\d+)"', row).group(1)

        status, _, body = c.post_form(
            self.admin_path, {"action": "reset_password", "id": uid, "csrf": csrf}
        )
        self.assertEqual(status, 200)
        page = body.decode()
        match = re.search(r'<code dir="ltr">([a-z0-9]+)</code>', page)
        self.assertIsNotNone(match, "new password not shown once")
        fresh = match.group(1)
        self.assertGreaterEqual(len(fresh), 10)

        # الباسورد الجديد شغال، والقديم لأ
        status, _, _ = u.post_form("/login", {"username": "resetme", "password": fresh})
        self.assertEqual(status, 302)
        old = self.client()
        status, _, _ = old.post_form("/login", {"username": "resetme", "password": "oldpass123"})
        self.assertEqual(status, 401)

        # مش بيظهر تاني في الصفحة
        again = c.get(self.admin_path)[2].decode()
        self.assertNotIn(fresh, again)

class FailClosed(unittest.TestCase):
    def test_key_without_admin_password_refuses(self):
        d = tmp()
        port = free_port()
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", "/tmp"),
            "PORT": str(port),
            "GEMINI_API_KEY": "fake-key",
            "SAEED_DB": os.path.join(d, "x.db"),
            "SAEED_PROJECTS": os.path.join(d, "projects"),
        }
        proc = subprocess.run(
            [sys.executable, APP], cwd=APP_DIR, env=env,
            capture_output=True, timeout=30,
        )
        try:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("ADMIN_PASSWORD", proc.stderr.decode("utf-8", "replace"))
        finally:
            shutil.rmtree(d, ignore_errors=True)


def pg_available():
    try:
        import pgserver  # noqa: F401
        return True
    except Exception:
        return False


class Postgres(unittest.TestCase):
    """نفس الحاجات الأساسية على Postgres حقيقي (لو pgserver متاح)."""

    @classmethod
    def setUpClass(cls):
        if not os.environ.get("TEST_PG") or not pg_available():
            raise unittest.SkipTest("TEST_PG مش متحدد أو pgserver مش موجود")
        import pgserver

        cls.pgdir = tempfile.mkdtemp(prefix="saeed-pg-")
        cls.pg = pgserver.get_server(cls.pgdir)
        cls.url = cls.pg.get_uri()
        cls.dir = tmp()
        cls.server = Server(
            {
                "SAEED_DB": os.path.join(cls.dir, "unused.db"),
                "SAEED_PROJECTS": os.path.join(cls.dir, "projects"),
                "DATABASE_URL": cls.url,
                "ADMIN_PASSWORD": "admin-strong-pass-123",
                "SESSION_SECRET": "test-secret-0123456789abcdef",
                "DAILY_MESSAGE_LIMIT": "5",
            },
            cls.dir,
        ).wait()

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "server", None):
            cls.server.stop()
        if getattr(cls, "pg", None):
            try:
                cls.pg.cleanup()
            except Exception:
                pass
        shutil.rmtree(getattr(cls, "dir", "/tmp/none"), ignore_errors=True)

    def test_01_healthz_reports_postgres(self):
        c = Client(self.server.base)
        status, data = c.json("/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(data["db"], "postgres")

    def test_02_signup_chat_admin(self):
        c = Client(self.server.base)
        status, _, _ = c.post_form(
            "/signup",
            {"username": "pguser", "email": "pg@example.com", "password": "password123", "password2": "password123"},
        )
        self.assertEqual(status, 302)
        status, _, body = c.post_json("/api/chat", {"text": "اسمي بج", "mode": "general"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["reply"])
        status, data = c.json("/api/memory")
        self.assertTrue(data["facts"])

        dup = Client(self.server.base)
        status, _, _ = dup.post_form(
            "/signup",
            {"username": "PGUSER", "password": "password123", "password2": "password123"},
        )
        self.assertEqual(status, 409)
        c.post_json("/api/chat", {"text": "اسمي بج", "mode": "general"})
        status, data = c.json("/api/memory")
        facts = [f["fact"] for f in data["facts"]]
        self.assertEqual(len(facts), len(set(facts)))

        admin = Client(self.server.base)
        status, _, _ = admin.post_form("/admin", {"action": "login", "password": "admin-strong-pass-123"})
        self.assertEqual(status, 302)
        status, _, body = admin.get("/admin")
        self.assertEqual(status, 200)
        self.assertIn("pguser", body.decode())



class Extras(unittest.TestCase):
    """حاجات إضافية: صفحات المشاريع، الترجمة، كوكيز https، والترقية من النسخة القديمة."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tmp()
        cls.server = Server(
            {
                "SAEED_DB": os.path.join(cls.dir, "x.db"),
                "SAEED_PROJECTS": os.path.join(cls.dir, "projects"),
                "ADMIN_PASSWORD": "admin-strong-pass-123",
                "SESSION_SECRET": "test-secret-0123456789abcdef",
                "DAILY_MESSAGE_LIMIT": "20",
            },
            cls.dir,
        ).wait()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def login(self):
        c = Client(self.server.base)
        status, _, _ = c.post_form("/signup", {"username": "karim", "email": "karim@example.com",
                                               "password": "password123", "password2": "password123"})
        if status != 302:
            c.post_form("/login", {"username": "karim", "password": "password123"})
        return c

    def test_01_projects_pages(self):
        c = self.login()
        status, _, body = c.post_json("/api/chat", {"text": "اعملي لعبة تخمين", "mode": "general"})
        self.assertEqual(status, 200)
        project = json.loads(body)["project"]
        status, _, page = c.get("/projects")
        self.assertEqual(status, 200)
        self.assertIn(project["slug"].encode(), page)
        status, _, page = c.get("/projects/" + project["slug"])
        self.assertEqual(status, 200)
        self.assertIn(b"index.html", page)
        status, _, _ = c.get("/projects/does-not-exist")
        self.assertEqual(status, 404)

    def test_02_translate_endpoint(self):
        c = self.login()
        status, _, body = c.post_json("/api/translate", {"text": "صباح الخير", "to": "English"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["translation"])

    def test_03_https_cookie_flags(self):
        c = Client(self.server.base)
        status, headers, _ = c.post_form(
            "/login",
            {"username": "karim", "password": "password123"},
            headers={"X-Forwarded-Proto": "https"},
        )
        self.assertEqual(status, 302)
        cookies = headers.get("Set-Cookie", "")
        self.assertIn("Secure", cookies)
        self.assertIn("HttpOnly", cookies)
        self.assertIn("SameSite=Lax", cookies)

    def test_04_plain_http_has_no_secure(self):
        c = Client(self.server.base)
        status, headers, _ = c.post_form(
            "/login", {"username": "karim", "password": "password123"}
        )
        self.assertNotIn("Secure", headers.get("Set-Cookie", ""))

    def test_05_unknown_route(self):
        c = self.login()
        status, _, _ = c.get("/nope")
        self.assertEqual(status, 404)


class Migration(unittest.TestCase):
    """قاعدة قديمة من النسخة اللي قبل الحسابات: البيانات تتنقل للمستخدم المحلي."""

    def test_old_db_migrates(self):
        import sqlite3

        d = tmp()
        db = os.path.join(d, "saeed_ai.db")
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE facts (id INTEGER PRIMARY KEY AUTOINCREMENT, fact TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)")
        con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL, project TEXT)")
        con.execute("INSERT INTO facts (fact, created_at) VALUES (?, ?)", ("اسمك سعيد", "2026-12-06 10:00"))
        con.execute("INSERT INTO messages (role, content, created_at) VALUES ('user', 'اهلا', '2026-12-06 10:00')")
        con.commit()
        con.close()

        srv = Server(
            {
                "SAEED_DB": db,
                "SAEED_PROJECTS": os.path.join(d, "projects"),
                "SAEED_LOCAL": "1",
            },
            d,
        ).wait()
        try:
            c = Client(srv.base)
            status, data = c.json("/api/memory")
            self.assertEqual(status, 200)
            self.assertTrue(any("اسمك سعيد" in f["fact"] for f in data["facts"]))
            status, data = c.json("/api/history")
            self.assertTrue(any(m["content"] == "اهلا" for m in data["messages"]))
        finally:
            srv.stop()
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for cls in (LocalMode, HostedAuth, FailClosed, Extras, Migration, Postgres):
        suite.addTests(loader.loadTestsFromTestCase(cls))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
