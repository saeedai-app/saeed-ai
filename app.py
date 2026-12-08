#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SAEED AI — v3 (متعدد المستخدمين)
=================================
شات + ذاكرة + مشاريع + رسمات DXF + جداول إكسل، ومعاه حسابات مستخدمين
وصفحة أدمن لصاحب الموقع بس.

التشغيل محليًا (زي الأول، من غير أي تسجيل دخول):
    python3 app.py          (ويندوز: python app.py)
    افتح: http://127.0.0.1:8000

التشغيل على استضافة (Render مثلاً):
    لازم ADMIN_PASSWORD و SESSION_SECRET، والموقع بيشتغل بحسابات.

مكتبات: بايثون الأساسية بس. لو حطيت DATABASE_URL (Postgres) محتاج psycopg2-binary
من requirements.txt. من غير DATABASE_URL الداتا بتبقى في ملف SQLite جانب البرنامج.
"""

import base64
import csv
import hashlib
import hmac
import io
import json
import os
import random
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlencode, urlparse

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
# ممكن تغيّر مكان الداتا والمشاريع بمتغيرات بيئة (مفيد في التجربة والاختبار)
DB_PATH = Path(os.environ.get("SAEED_DB") or (BASE_DIR / "saeed_ai.db"))
PROJECTS_DIR = Path(os.environ.get("SAEED_PROJECTS") or (BASE_DIR / "projects"))
MODEL_DEFAULT = "gpt-4o-mini"
MAX_FILES = 30
MAX_FILE_CHARS = 200_000


# =================================================================== الإعدادات
def load_env():
    """يقرأ ملف .env لو موجود (من غير مكتبات خارجية)."""
    path = BASE_DIR / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and not os.environ.get(key):
            os.environ[key] = value


load_env()


def env(name, default=""):
    return (os.environ.get(name) or default).strip()


def api_key():
    return env("OPENAI_API_KEY")


def model_name():
    return env("OPENAI_MODEL") or MODEL_DEFAULT


def _int_env(name, default):
    try:
        return int(env(name) or default)
    except ValueError:
        return default


ACCESS_PASSWORD = env("ACCESS_PASSWORD")

# باسورد الأدمن: الأفضل ADMIN_PASSWORD. لو مش موجود بنستخدم ACCESS_PASSWORD
# (الباسورد القديم) عشان الموقع اللي شغال بالفعل ما يقفش، مع تحذير في اللوج.
ADMIN_PASSWORD = env("ADMIN_PASSWORD") or ACCESS_PASSWORD
ADMIN_PASSWORD_SOURCE = (
    "ADMIN_PASSWORD" if env("ADMIN_PASSWORD") else ("ACCESS_PASSWORD" if ACCESS_PASSWORD else "")
)

# مسار صفحة الأدمن. الأفضل تحطه في متغيرات البيئة بقيمة عشوائية على الاستضافة.
ADMIN_PATH = env("ADMIN_PATH") or "/admin"
if not ADMIN_PATH.startswith("/"):
    ADMIN_PATH = "/" + ADMIN_PATH
ADMIN_PATH = ADMIN_PATH.rstrip("/") or "/admin"

DATABASE_URL = env("DATABASE_URL")
USING_PG = DATABASE_URL.lower().startswith(("postgres://", "postgresql://"))

# على الاستضافة المنصة بتحدد PORT. لو PORT أو DATABASE_URL أو باسورد أدمن موجود،
# يبقى الموقع منشور للناس ومحتاج حسابات. غير كده (جهازك) بيشتغل زي الأول من غير تسجيل.
# SAEED_LOCAL=1 بيجبر النسخة المحلية (من غير حسابات) حتى لو PORT متحدد.
FORCE_LOCAL = env("SAEED_LOCAL").lower() in ("1", "true", "yes", "on")
HOSTED = (not FORCE_LOCAL) and bool(env("PORT") or DATABASE_URL or ADMIN_PASSWORD or ACCESS_PASSWORD)

DAILY_MESSAGE_LIMIT = max(1, _int_env("DAILY_MESSAGE_LIMIT", 30))
GLOBAL_DAILY_LIMIT = max(0, _int_env("GLOBAL_DAILY_LIMIT", 300))
MAX_USERS = max(1, _int_env("MAX_USERS", 200))

# أصحاب الموقع: من غير حد يومي ومن غير حد للموقع كله.
# أسماء مفصولة بفاصلة، مش بتفرق حروف كبيرة وصغيرة: OWNER_USERNAMES=saeed,ahmed
# أقوى موديل للمالك. فاضي = المالك يمشي على نفس سلسلة الموقع
OWNER_GEMINI_MODEL = (env("OWNER_GEMINI_MODEL") or "").strip()

OWNER_USERNAMES = {
    name.strip().lower()
    for name in env("OWNER_USERNAMES").split(",")
    if name.strip()
}
MAX_TEXT_CHARS = 8000

SESSION_SECRET = env("SESSION_SECRET")
SESSION_SECRET_EPHEMERAL = False
if not SESSION_SECRET:
    # من غير SESSION_SECRET بنولّد سر للعملية دي بس، وأي إعادة تشغيل تلغي الجلسات.
    SESSION_SECRET = secrets.token_hex(32)
    SESSION_SECRET_EPHEMERAL = True

SESSION_DAYS = 3
SESSION_TTL = SESSION_DAYS * 24 * 3600
ADMIN_SESSION_TTL = 12 * 3600

COOKIE_USER = "saeed_session"
COOKIE_ADMIN = "saeed_admin"

PBKDF2_ROUNDS = 210_000
PASSWORD_MIN = 8
PASSWORD_MAX = 200

# حد محاولات الدخول: تأخير متزايد مع كل محاولة غلط، وبعدها قفل مؤقت.
LOGIN_MAX_FAILS = 5
LOGIN_WINDOW = 15 * 60
LOGIN_LOCK = 15 * 60
LOGIN_BASE_DELAY = 0.4
LOGIN_MAX_DELAY = 3.0

# تسجيل الحسابات: حد بسيط لكل IP في اليوم عشان مفيش حد يعمل ألف حساب ويصرف الرصيد.
SIGNUP_PER_IP_PER_DAY = max(1, _int_env("SIGNUP_PER_IP_PER_DAY", 5))

_login_state = {}
_login_lock = threading.Lock()
_signup_state = {}

try:
    PORT = int(env("PORT") or 8000)
except ValueError:
    PORT = 8000
# على الاستضافة المنصة بتحدد PORT، وساعتها لازم نسمع على كل العناوين
HOST = env("HOST") or ("0.0.0.0" if env("PORT") else "127.0.0.1")

LOCAL_USERNAME = "saeed"
LOCAL_EMAIL = "saeed@local"


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def day_prefix():
    return datetime.now().strftime("%Y-%m-%d")


# ============================================================ الباسوردات
def _b64(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text):
    return base64.urlsafe_b64decode(str(text) + "=" * (-len(str(text)) % 4))


def hash_password(password):
    """PBKDF2-HMAC-SHA256 بملح عشوائي لكل مستخدم. مفيش باسورد بيتخزن زي ما هو."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return "pbkdf2_sha256$" + str(PBKDF2_ROUNDS) + "$" + _b64(salt) + "$" + _b64(digest)


def verify_password(password, stored):
    try:
        algo, rounds, salt_b64, hash_b64 = str(stored or "").split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), _unb64(salt_b64), int(rounds)
        )
        return hmac.compare_digest(digest, _unb64(hash_b64))
    except Exception:
        return False


_DUMMY_HASH = hash_password("dummy-password-for-timing")


def burn_password_time():
    """بنحسب هاش وهمي لما الإيميل مش موجود، عشان الرد ما يفرقش في الوقت."""
    verify_password("x", _DUMMY_HASH)


def password_problem(password):
    """رسالة الخطأ لو الباسورد مش مقبول، أو None لو تمام."""
    if len(password or "") < PASSWORD_MIN:
        return "الباسورد لازم يكون " + str(PASSWORD_MIN) + " حروف أو أرقام على الأقل."
    if len(password) > PASSWORD_MAX:
        return "الباسورد طويل جدًا."
    if password.strip() != password:
        return "شيل المسافات من أول وآخر الباسورد."
    return None


# ============================================================ الجلسات
def _sign(payload):
    return hmac.new(
        SESSION_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def make_session(kind, subject, ttl):
    """توكن موقّع: النوع:الموضوع:nonce:الصلاحية:التوقيع."""
    payload = (
        kind + ":" + str(subject) + ":" + _b64(secrets.token_bytes(18)) + ":"
        + str(int(time.time()) + int(ttl))
    )
    return payload + ":" + _sign(payload)


def read_session(token, kind):
    """يرجع الموضوع (user id أو admin) لو التوكن سليم ولسه في الصلاحية."""
    try:
        parts = str(token or "").split(":")
        if len(parts) != 5 or parts[0] != kind:
            return None
        payload = ":".join(parts[:4])
        if not hmac.compare_digest(parts[4], _sign(payload)):
            return None
        if int(parts[3]) <= int(time.time()):
            return None
        return parts[1]
    except Exception:
        return None


def admin_csrf(token):
    return _sign("csrf:" + str(token))[:32]


def client_ip_of(handler):
    """IP العميل. على الاستضافة السيرفر ورا بروكسي، فآخر عنوان في X-Forwarded-For هو اللي البروكسي كتبه."""
    fwd = (handler.headers.get("X-Forwarded-For") or "").strip()
    if fwd:
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        if parts:
            return parts[-1][:64]
    try:
        return str(handler.client_address[0])[:64]
    except Exception:
        return "unknown"


def _login_prune(now):
    if len(_login_state) <= 5000:
        return
    for key in [k for k, v in _login_state.items() if not v["fails"] and v["locked_until"] <= now]:
        _login_state.pop(key, None)


def login_locked_for(key):
    """كام ثانية فاضلة على القفل، أو صفر لو مش مقفول."""
    now = time.time()
    with _login_lock:
        st = _login_state.get(key)
        if not st or st["locked_until"] <= now:
            return 0
        return int(st["locked_until"] - now) + 1


def login_failed(key):
    """بيسجل محاولة فاشلة ويرجع التأخير المطلوب قبل الرد."""
    now = time.time()
    with _login_lock:
        st = _login_state.setdefault(key, {"fails": [], "locked_until": 0.0})
        st["fails"] = [t for t in st["fails"] if now - t < LOGIN_WINDOW]
        st["fails"].append(now)
        count = len(st["fails"])
        if count >= LOGIN_MAX_FAILS:
            st["locked_until"] = now + LOGIN_LOCK
            st["fails"] = []
            delay = 0.0
        else:
            delay = min(LOGIN_BASE_DELAY * (2 ** (count - 1)), LOGIN_MAX_DELAY)
        _login_prune(now)
        return delay


def login_succeeded(key):
    with _login_lock:
        _login_state.pop(key, None)


def lock_message(seconds):
    minutes = max(1, int((seconds + 59) // 60))
    return (
        "محاولات كتير غلط. الحساب مقفول مؤقتًا، استنى "
        + str(minutes)
        + " دقيقة وجرّب تاني."
    )


def signup_allowed(ip):
    """كام حساب لسه مسموح من الـ IP ده النهاردة."""
    today = day_prefix()
    with _login_lock:
        entry = _signup_state.get(ip)
        if not entry or entry.get("day") != today:
            entry = {"day": today, "count": 0}
            _signup_state[ip] = entry
        if entry["count"] >= SIGNUP_PER_IP_PER_DAY:
            return False
        return True


def signup_count(ip):
    with _login_lock:
        entry = _signup_state.get(ip)
        if not entry or entry.get("day") != day_prefix():
            return 0
        entry["count"] += 1


def startup_config_error():
    """رسالة الرفض لو الإعداد خطر، أو None لو تمام."""
    if not HOSTED:
        return None
    has_key = bool(env("GEMINI_API_KEY") or env("OPENAI_API_KEY"))
    if has_key and not ADMIN_PASSWORD:
        return (
            "فيه مفتاح موديل متسجل (GEMINI_API_KEY أو OPENAI_API_KEY) ومن غير ADMIN_PASSWORD. "
            "السيرفر مش هيشتغل بالشكل ده: أي حد يوصل للرابط هيصرف من رصيدك ومفيش صفحة أدمن تديرها. "
            "حدّد ADMIN_PASSWORD في متغيرات البيئة."
        )
    return None


# =================================================================== التخزين
# طبقة صغيرة فوق SQLite (محليًا) أو Postgres (لو DATABASE_URL متحدد).
# كل الاستعلامات بتتكتب بـ ? والطبقة بتحوّلها لـ %s لو Postgres.

_pg_local = threading.local()


def _pg_connect():
    import psycopg2  # يتستورد بس لو DATABASE_URL متحدد

    con = psycopg2.connect(DATABASE_URL, connect_timeout=15)
    con.autocommit = True
    return con


def _pg():
    con = getattr(_pg_local, "con", None)
    if con is None or getattr(con, "closed", 1):
        con = _pg_connect()
        _pg_local.con = con
    return con


def _pg_drop():
    con = getattr(_pg_local, "con", None)
    _pg_local.con = None
    try:
        if con is not None:
            con.close()
    except Exception:
        pass


def _sql(sql):
    return sql.replace("?", "%s") if USING_PG else sql


def q(sql, params=()):
    """SELECT — بترجع ليستة dicts."""
    if USING_PG:
        import psycopg2.extras

        try:
            con = _pg()
        except Exception:
            _pg_drop()
            con = _pg()
        cur = con.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        try:
            cur.execute(_sql(sql), tuple(params))
            return [dict(r) for r in cur.fetchall()]
        finally:
            cur.close()
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def run(sql, params=()):
    """INSERT/UPDATE/DELETE — بترجع (عدد الصفوف، lastrowid)."""
    if USING_PG:
        try:
            con = _pg()
        except Exception:
            _pg_drop()
            con = _pg()
        cur = con.cursor()
        try:
            cur.execute(_sql(sql), tuple(params))
            return (cur.rowcount, None)
        finally:
            cur.close()
    con = sqlite3.connect(DB_PATH, timeout=15)
    try:
        cur = con.execute(sql, tuple(params))
        con.commit()
        return (cur.rowcount, cur.lastrowid)
    finally:
        con.close()


def insert_id(sql, params=()):
    """INSERT وبترجع id الصف الجديد."""
    if USING_PG:
        rows = q(sql + " RETURNING id", params)
        return int(rows[0]["id"]) if rows else None
    _, lastid = run(sql, params)
    return lastid


def _is_duplicate(exc):
    text = str(exc).lower()
    return "unique" in text or "duplicate" in text


SCHEMA_SQLITE = [
    """CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        email TEXT,
        name TEXT,
        provider TEXT NOT NULL DEFAULT 'password',
        pw_hash TEXT,
        created_at TEXT NOT NULL,
        last_login TEXT,
        disabled INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS facts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        fact TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (user_id, fact)
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL,
        project TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_messages_user ON messages (user_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_facts_user ON facts (user_id)",
]

SCHEMA_PG = [
    """CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        email TEXT,
        name TEXT,
        provider TEXT NOT NULL DEFAULT 'password',
        pw_hash TEXT,
        created_at TEXT NOT NULL,
        last_login TEXT,
        disabled INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS facts (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL,
        fact TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (user_id, fact)
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL,
        project TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_messages_user ON messages (user_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_facts_user ON facts (user_id)",
]


def _sqlite_columns(con, table):
    try:
        return [r[1] for r in con.execute("PRAGMA table_info(" + table + ")").fetchall()]
    except Exception:
        return []


def _migrate_sqlite_v2():
    """قاعدة قديمة من النسخة اللي قبل الحسابات: نضيف user_id وننقل الداتا للمستخدم المحلي."""
    con = sqlite3.connect(DB_PATH, timeout=15)
    try:
        facts_cols = _sqlite_columns(con, "facts")
        if facts_cols and "user_id" not in facts_cols:
            con.execute("ALTER TABLE facts RENAME TO facts_v2")
        msgs_cols = _sqlite_columns(con, "messages")
        if msgs_cols and "user_id" not in msgs_cols:
            con.execute("ALTER TABLE messages RENAME TO messages_v2")
        con.commit()
        had_old = ("user_id" not in facts_cols and facts_cols) or (
            "user_id" not in msgs_cols and msgs_cols
        )
        if not had_old:
            return False
    finally:
        con.close()
    return True


def init_db():
    if not USING_PG:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    moved = False if USING_PG else _migrate_sqlite_v2()
    for statement in (SCHEMA_PG if USING_PG else SCHEMA_SQLITE):
        run(statement)
    for statement in hiero_schema():
        run(statement)
    if moved:
        uid = ensure_local_user()
        con = sqlite3.connect(DB_PATH, timeout=15)
        try:
            for table in ("facts", "messages"):
                old = table + "_v2"
                if old in [r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()]:
                    con.execute(
                        "INSERT INTO " + table + " (user_id, " + ("fact, created_at" if table == "facts" else "role, content, created_at, project")
                        + ") SELECT " + str(uid) + ", "
                        + ("fact, created_at" if table == "facts" else "role, content, created_at, project")
                        + " FROM " + old
                    )
                    con.execute("DROP TABLE " + old)
            con.commit()
        finally:
            con.close()
    if not HOSTED:
        ensure_local_user()


# =================================================================== المستخدمين
def normalize_email(raw):
    return str(raw or "").strip().lower()[:200]


def valid_email(raw):
    email = normalize_email(raw)
    return bool(re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,190}\.[a-zA-Z]{2,24}", email))


USERNAME_RE = re.compile(r"[a-z0-9_]{3,20}")


def normalize_username(raw):
    """اسم المستخدم: حروف إنجليزي وأرقام و _ بس، وبنخزنه صغير عشان التكرار ما يفرقش."""
    return str(raw or "").strip().lower()[:40]


def valid_username(raw):
    return bool(USERNAME_RE.fullmatch(normalize_username(raw)))


def username_problem(raw):
    username = normalize_username(raw)
    if not username:
        return "اكتب اسم مستخدم."
    if not USERNAME_RE.fullmatch(username):
        return "اسم المستخدم من 3 لـ 20 حرف، حروف إنجليزي أو أرقام أو _ بس."
    return None


def get_user(uid):
    try:
        rows = q(
            "SELECT id, username, email, name, provider, pw_hash, created_at, last_login, disabled"
            " FROM users WHERE id = ?",
            (int(uid),),
        )
    except Exception:
        return None
    return rows[0] if rows else None


def get_user_by_username(username):
    rows = q(
        "SELECT id, username, email, name, provider, pw_hash, created_at, last_login, disabled"
        " FROM users WHERE username = ?",
        (normalize_username(username),),
    )
    return rows[0] if rows else None


def create_user(username, name, provider, pw_hash=None, email=None):
    """يرجع id المستخدم الجديد، أو None لو اسم المستخدم محجوز بالفعل."""
    try:
        return insert_id(
            "INSERT INTO users (username, email, name, provider, pw_hash, created_at, last_login, disabled)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            (
                normalize_username(username),
                (normalize_email(email) or None),
                (name or "")[:80],
                provider,
                pw_hash,
                now_str(),
                now_str(),
            ),
        )
    except Exception as exc:
        if _is_duplicate(exc):
            return None
        raise


def touch_login(uid):
    try:
        run("UPDATE users SET last_login = ? WHERE id = ?", (now_str(), int(uid)))
    except Exception:
        pass


def set_user_disabled(uid, disabled):
    run("UPDATE users SET disabled = ? WHERE id = ?", (1 if disabled else 0, int(uid)))


def count_users():
    rows = q("SELECT COUNT(*) AS n FROM users")
    return int(rows[0]["n"]) if rows else 0


def ensure_local_user():
    user = get_user_by_username(LOCAL_USERNAME)
    if user:
        return int(user["id"])
    uid = create_user(
        LOCAL_USERNAME, env("LOCAL_USER_NAME") or "سعيد", "local", None, LOCAL_EMAIL
    )
    if uid is None:
        user = get_user_by_username(LOCAL_USERNAME)
        return int(user["id"]) if user else 1
    return int(uid)


def users_overview():
    """كل المستخدمين + عدد رسايلهم (الكلي والنهاردة) لصفحة الأدمن."""
    return q(
        "SELECT u.id, u.username, u.email, u.name, u.provider, u.created_at, u.last_login,"
        " u.disabled, u.pw_hash,"
        " (SELECT COUNT(*) FROM messages m WHERE m.user_id = u.id AND m.role = 'user') AS msgs_total,"
        " (SELECT COUNT(*) FROM messages m WHERE m.user_id = u.id AND m.role = 'user'"
        "   AND m.created_at >= ?) AS msgs_today"
        " FROM users u ORDER BY u.id DESC",
        (day_prefix(),),
    )


def messages_today(uid=None):
    """عدد رسايل المستخدم النهاردة، أو عدد رسايل الموقع كله لو uid = None."""
    if uid is None:
        rows = q(
            "SELECT COUNT(*) AS n FROM messages WHERE role = 'user' AND created_at >= ?",
            (day_prefix(),),
        )
    else:
        rows = q(
            "SELECT COUNT(*) AS n FROM messages WHERE user_id = ? AND role = 'user'"
            " AND created_at >= ?",
            (int(uid), day_prefix()),
        )
    return int(rows[0]["n"]) if rows else 0


def is_owner(username):
    """صاحب الموقع؟ الأسماء في OWNER_USERNAMES من غير فرق حروف كبيرة وصغيرة."""
    return bool(username) and str(username).strip().lower() in OWNER_USERNAMES


def quota_left(uid, username=None):
    if is_owner(username):
        return 0
    return max(0, DAILY_MESSAGE_LIMIT - messages_today(uid))


def quota_problem(uid, username=None):
    """رسالة الرفض لو المستخدم خلّص حده اليومي أو الموقع كله وصل حده."""
    if not HOSTED:
        # على جهازك مفيش حدود: دي نسختك انت
        return None
    if is_owner(username):
        # صاحب الموقع مش متحدد له حد، ولا بيوقفه حد الموقع كله
        return None
    if DAILY_MESSAGE_LIMIT and messages_today(uid) >= DAILY_MESSAGE_LIMIT:
        return (
            "وصلت لحد الرسايل اليومي (" + str(DAILY_MESSAGE_LIMIT) + " رسالة). "
            "الحد بيترجع تاني بكرة، وتقدر تكمل على نسختك اللي على جهازك."
        )
    if GLOBAL_DAILY_LIMIT and messages_today() >= GLOBAL_DAILY_LIMIT:
        return "الموقع واصل حده من الرسايل النهاردة. جرّب تاني بكرة."
    return None


def quota_payload(uid, user):
    """شكل الحد اللي بيتعرض في الواجهة. صاحب الموقع: limit = 0 و owner = True (يعني بلا حد)."""
    owner = is_owner(user.get("username") if user else None)
    used = messages_today(uid)
    if (not HOSTED) or owner:
        return {"limit": 0, "used": used, "left": 0, "owner": owner}
    return {"limit": DAILY_MESSAGE_LIMIT, "used": used, "left": quota_left(uid), "owner": False}


def set_user_password(uid, password):
    run("UPDATE users SET pw_hash = ? WHERE id = ?", (hash_password(password), int(uid)))


PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def random_password(length=12):
    """باسورد عشوائي مقروء (من غير حروف متلخبطة زي l و 1 و O)."""
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))


def purge_user(uid):
    """يمسح المستخدم وكل حاجته: الذاكرة، المحادثات، المشاريع."""
    uid = int(uid)
    run("DELETE FROM facts WHERE user_id = ?", (uid,))
    run("DELETE FROM messages WHERE user_id = ?", (uid,))
    run("DELETE FROM users WHERE id = ?", (uid,))
    folder = projects_dir(uid)
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)


# =================================================================== الذاكرة
def list_facts(uid):
    rows = q(
        "SELECT id, fact, created_at FROM facts WHERE user_id = ? ORDER BY id",
        (int(uid),),
    )
    return [{"id": r["id"], "fact": r["fact"], "created_at": r["created_at"]} for r in rows]


def add_fact(uid, fact):
    fact = str(fact or "").strip(" .،,!")
    if not fact:
        return False
    try:
        affected, _ = run(
            "INSERT INTO facts (user_id, fact, created_at) VALUES (?, ?, ?)"
            " ON CONFLICT (user_id, fact) DO NOTHING",
            (int(uid), fact[:500], now_str()),
        )
        return affected > 0
    except Exception:
        return False


def delete_fact(uid, fact_id):
    try:
        run("DELETE FROM facts WHERE id = ? AND user_id = ?", (int(fact_id), int(uid)))
    except Exception:
        pass


def clear_facts(uid):
    run("DELETE FROM facts WHERE user_id = ?", (int(uid),))


# =================================================================== المحادثات
def save_message(uid, role, content, project=None):
    run(
        "INSERT INTO messages (user_id, role, content, created_at, project) VALUES (?, ?, ?, ?, ?)",
        (int(uid), role, str(content)[:20000], now_str(), project),
    )


def get_history(uid, limit=60):
    rows = q(
        "SELECT role, content, created_at, project FROM messages"
        " WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (int(uid), int(limit)),
    )
    rows.reverse()
    return [
        {
            "role": r["role"],
            "content": r["content"],
            "created_at": r["created_at"],
            "project": r["project"],
        }
        for r in rows
    ]


def clear_history(uid):
    run("DELETE FROM messages WHERE user_id = ?", (int(uid),))


# =================================================================== المشاريع
# كل مستخدم له فولدر لوحده: projects/u<id>/<slug>/ والبيانات في projects/u<id>/_meta/
def projects_dir(uid):
    return PROJECTS_DIR / ("u" + str(int(uid)))


def meta_dir(uid):
    return projects_dir(uid) / "_meta"


def project_root(meta):
    return projects_dir(meta.get("uid", 0)) / meta["slug"]


def write_meta(meta):
    folder = meta_dir(meta.get("uid", 0))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (meta["slug"] + ".json")).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def slugify(name):
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:30]
    if not base:
        # اسم عربي: نعمل سلاج ثابت مقروء منه جزء
        base = "project-" + hashlib.sha1((name or "x").encode("utf-8")).hexdigest()[:5]
    return base


def unique_slug(uid, name):
    base = slugify(name)
    slug, i = base, 2
    while (projects_dir(uid) / slug).exists() or (meta_dir(uid) / (slug + ".json")).exists():
        slug = base + "-" + str(i)
        i += 1
    return slug


def safe_rel_path(raw):
    path = str(raw or "").replace("\\", "/").strip().lstrip("/")
    parts = [p for p in path.split("/") if p not in ("", ".", "..")]
    if not parts or len(parts) > 4:
        return None
    if any(len(p) > 80 for p in parts):
        return None
    if parts[0] in ("_meta",):
        return None
    return "/".join(parts)


def create_project(uid, name, files, source="demo", slug_hint=None):
    """يحفظ المشروع في فولدر المستخدم ويرجع بياناته، أو None لو مفيش ملفات سليمة."""
    clean = {}
    if isinstance(files, dict):
        files = [{"path": k, "content": v} for k, v in files.items()]
    for item in files or []:
        if not isinstance(item, dict):
            continue
        path = safe_rel_path(item.get("path"))
        if not path:
            continue
        content = item.get("content")
        if not isinstance(content, str):
            continue
        clean[path] = content[:MAX_FILE_CHARS]
        if len(clean) >= MAX_FILES:
            break

    name = (name or "مشروع جديد").strip()[:80]
    slug = unique_slug(uid, slug_hint or name)
    root = projects_dir(uid) / slug
    for path, content in clean.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    meta = {
        "slug": slug,
        "uid": int(uid),
        "name": name,
        "created_at": now_str(),
        "source": source,
        "files": sorted(clean),
    }
    write_meta(meta)
    return meta


def list_projects(uid):
    folder = meta_dir(uid)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for f in sorted(folder.glob("*.json")):
        try:
            meta = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not (projects_dir(uid) / meta.get("slug", "")).is_dir():
            continue
        meta["uid"] = int(uid)
        out.append(meta)
    out.sort(key=lambda m: m.get("created_at", ""), reverse=True)
    return out


def get_project(uid, slug):
    if not re.fullmatch(r"[a-z0-9\-]{1,60}", slug or ""):
        return None
    meta_path = meta_dir(uid) / (slug + ".json")
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    meta["uid"] = int(uid)
    return meta


def read_project_files(uid, slug):
    meta = get_project(uid, slug)
    if not meta:
        return None, {}
    root = project_root(meta)
    files = {}
    for rel in meta.get("files", []):
        target = root / rel
        try:
            files[rel] = target.read_text(encoding="utf-8", errors="replace")
        except OSError:
            files[rel] = ""
    return meta, files


def delete_project(uid, slug):
    meta = get_project(uid, slug)
    if not meta:
        return False
    root = project_root(meta)
    if root.is_dir():
        shutil.rmtree(root, ignore_errors=True)
    try:
        (meta_dir(uid) / (slug + ".json")).unlink()
    except OSError:
        pass
    return True


def project_zip(uid, slug):
    meta, files = read_project_files(uid, slug)
    if not meta:
        return None, None
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, content in files.items():
            zf.writestr(slug + "/" + rel, content)
    return meta, buf.getvalue()


# =================================================================== قوالب المشاريع (الوضع التجريبي)
def _readme(name, desc, files, run="افتح index.html في المتصفح (دبل كليك)."):
    lines = ["# " + name, "", desc, "", "## التشغيل", "", run, "", "## الملفات", ""]
    for f, why in files:
        lines.append("- `" + f + "` — " + why)
    lines += ["", "## ملاحظة", "", "المشروع ده اتولد من SAEED AI وملفاته على جهازك. عدّل فيه براحتك.", ""]
    return "\n".join(lines)


def tpl_guess_game():
    html = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>لعبة تخمين الرقم</title>
<style>
  body{font-family:"Segoe UI",Tahoma,sans-serif;background:#0b0f14;color:#e9eff6;
       display:grid;place-items:center;height:100vh;margin:0}
  .card{background:#141b26;border:1px solid #24313f;border-radius:16px;padding:26px;
        width:min(420px,92vw);text-align:center}
  h1{margin:0 0 6px;font-size:20px}
  p{color:#8ba0b6;font-size:13px;margin:0 0 18px}
  input{width:100%;padding:12px;border-radius:10px;border:1px solid #24313f;
        background:#0b0f14;color:#e9eff6;font-size:16px;text-align:center}
  button{margin-top:10px;width:100%;padding:12px;border:0;border-radius:10px;
         background:#2dd4bf;color:#04212b;font-weight:700;font-size:15px;cursor:pointer}
  .msg{min-height:26px;margin-top:14px;font-size:14px;line-height:1.6}
  .ok{color:#2dd4bf}.bad{color:#f87171}
</style>
</head>
<body>
  <div class="card">
    <h1>خمّن الرقم</h1>
    <p>اخترت رقم من 1 لـ 100. عندك 10 محاولات.</p>
    <input id="guess" type="number" min="1" max="100" placeholder="اكتب رقم">
    <button id="btn">جرّب</button>
    <div class="msg" id="msg"></div>
  </div>
<script>
  const secret = Math.floor(Math.random() * 100) + 1;
  let tries = 0;
  const input = document.getElementById("guess");
  const msg = document.getElementById("msg");
  document.getElementById("btn").onclick = function () {
    const g = Number(input.value);
    if (!g || g < 1 || g > 100) { msg.className = "msg"; msg.textContent = "اكتب رقم من 1 لـ 100"; return; }
    tries++;
    if (g === secret) { msg.className = "msg ok"; msg.textContent = "صح! الرقم كان " + secret + " في " + tries + " محاولة."; return; }
    if (tries >= 10) { msg.className = "msg bad"; msg.textContent = "خلصت المحاولات. الرقم كان " + secret; return; }
    msg.className = "msg bad";
    msg.textContent = (g < secret ? "الرقم أكبر من كده" : "الرقم أصغر من كده") + " — باقي " + (10 - tries) + " محاولات";
    input.value = ""; input.focus();
  };
</script>
</body>
</html>
"""
    return "لعبة تخمين الرقم", {
        "index.html": html,
        "README.md": _readme("لعبة تخمين الرقم", "لعبة صغيرة: البرنامج بيختار رقم من 1 لـ 100 وانت تخمنه في 10 محاولات.",
                             [("index.html", "الصفحة واللعبة كلها في ملف واحد")]),
    }


def tpl_calculator():
    html = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>آلة حاسبة</title>
<style>
  body{font-family:"Segoe UI",Tahoma,sans-serif;background:#0b0f14;color:#e9eff6;
       display:grid;place-items:center;height:100vh;margin:0}
  .calc{background:#141b26;border:1px solid #24313f;border-radius:18px;padding:16px;
        width:min(340px,92vw)}
  .screen{background:#0b0f14;border:1px solid #24313f;border-radius:12px;padding:16px;
          font-size:26px;text-align:left;direction:ltr;min-height:34px;overflow-x:auto}
  .grid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:12px}
  button{padding:16px 0;font-size:17px;border-radius:12px;border:1px solid #24313f;
         background:#1b2532;color:#e9eff6;cursor:pointer}
  button:hover{background:#233142}
  .op{background:#12303a;color:#2dd4bf}
  .eq{background:#2dd4bf;color:#04212b;font-weight:700}
  .wide{grid-column:span 2}
</style>
</head>
<body>
  <div class="calc">
    <div class="screen" id="screen">0</div>
    <div class="grid" id="pad">
      <button class="op" data-k="C">C</button>
      <button class="op" data-k="(">(</button>
      <button class="op" data-k=")">)</button>
      <button class="op" data-k="/">/</button>
      <button data-k="7">7</button><button data-k="8">8</button><button data-k="9">9</button>
      <button class="op" data-k="*">*</button>
      <button data-k="4">4</button><button data-k="5">5</button><button data-k="6">6</button>
      <button class="op" data-k="-">-</button>
      <button data-k="1">1</button><button data-k="2">2</button><button data-k="3">3</button>
      <button class="op" data-k="+">+</button>
      <button class="wide" data-k="0">0</button>
      <button data-k=".">.</button>
      <button class="eq" data-k="=">=</button>
    </div>
  </div>
<script>
  const screen = document.getElementById("screen");
  let expr = "";
  document.getElementById("pad").onclick = function (e) {
    const k = e.target.dataset.k;
    if (!k) return;
    if (k === "C") { expr = ""; screen.textContent = "0"; return; }
    if (k === "=") {
      if (!/^[0-9+\\-*/(). ]+$/.test(expr)) { screen.textContent = "خطأ"; return; }
      try {
        const out = Function("return (" + expr + ")")();
        screen.textContent = (out === undefined || Number.isNaN(out)) ? "خطأ" : out;
        expr = String(out);
      } catch (err) { screen.textContent = "خطأ"; expr = ""; }
      return;
    }
    expr += k;
    screen.textContent = expr;
  };
</script>
</body>
</html>
"""
    return "آلة حاسبة", {
        "index.html": html,
        "README.md": _readme("آلة حاسبة", "آلة حاسبة بسيطة بأزرار، بتدعم + - * / والأقواس.",
                             [("index.html", "الصفحة والحساب في ملف واحد")]),
    }


def tpl_todo():
    html = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>قائمة مهام</title>
<style>
  body{font-family:"Segoe UI",Tahoma,sans-serif;background:#0b0f14;color:#e9eff6;
       display:grid;place-items:start center;padding:40px 16px;margin:0}
  .app{width:min(520px,94vw)}
  h1{font-size:20px;margin:0 0 4px}
  .sub{color:#8ba0b6;font-size:13px;margin:0 0 18px}
  .row{display:flex;gap:8px}
  input{flex:1;padding:12px;border-radius:10px;border:1px solid #24313f;background:#141b26;
        color:#e9eff6;font-size:15px;font-family:inherit}
  button{padding:12px 18px;border:0;border-radius:10px;background:#2dd4bf;color:#04212b;
         font-weight:700;cursor:pointer;font-family:inherit}
  ul{list-style:none;padding:0;margin:18px 0 0;display:flex;flex-direction:column;gap:8px}
  li{display:flex;align-items:center;gap:10px;background:#141b26;border:1px solid #24313f;
     border-radius:12px;padding:12px 14px}
  li.done span{text-decoration:line-through;color:#5d7186}
  li span{flex:1;cursor:pointer;word-break:break-word}
  li .x{background:none;border:0;color:#5d7186;cursor:pointer;font-size:17px;padding:0}
  li .x:hover{color:#f87171}
</style>
</head>
<body>
  <div class="app">
    <h1>قائمة المهام</h1>
    <p class="sub">كل حاجة بتتسجل في المتصفح، فبتفضل موجودة لما تقفل وتفتح.</p>
    <div class="row">
      <input id="text" placeholder="اكتب مهمة جديدة…">
      <button id="add">إضافة</button>
    </div>
    <ul id="list"></ul>
  </div>
<script>
  const KEY = "saeed_todos";
  const list = document.getElementById("list");
  const input = document.getElementById("text");
  let items = JSON.parse(localStorage.getItem(KEY) || "[]");

  function save() { localStorage.setItem(KEY, JSON.stringify(items)); }

  function render() {
    list.innerHTML = "";
    items.forEach(function (it, i) {
      const li = document.createElement("li");
      if (it.done) li.className = "done";
      const span = document.createElement("span");
      span.textContent = it.text;
      span.onclick = function () { items[i].done = !items[i].done; save(); render(); };
      const x = document.createElement("button");
      x.className = "x"; x.textContent = "×";
      x.onclick = function () { items.splice(i, 1); save(); render(); };
      li.appendChild(span); li.appendChild(x);
      list.appendChild(li);
    });
  }

  document.getElementById("add").onclick = function () {
    const v = input.value.trim();
    if (!v) return;
    items.push({ text: v, done: false });
    input.value = ""; save(); render();
  };
  input.addEventListener("keydown", function (e) { if (e.key === "Enter") document.getElementById("add").click(); });
  render();
</script>
</body>
</html>
"""
    return "قائمة مهام", {
        "index.html": html,
        "README.md": _readme("قائمة مهام", "قائمة مهام بسيطة بتتحفظ في المتصفح (localStorage): تضيف، تعلّم على المهمة، أو تمسحها.",
                             [("index.html", "الصفحة والتطبيق في ملف واحد")]),
    }


def tpl_clock():
    html = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ساعة رقمية</title>
<style>
  body{font-family:"Segoe UI",Tahoma,sans-serif;background:radial-gradient(900px 500px at 70% -10%,#12303a,transparent),#0b0f14;
       color:#e9eff6;display:grid;place-items:center;height:100vh;margin:0}
  .wrap{text-align:center}
  #time{font-size:clamp(48px,14vw,110px);font-weight:800;letter-spacing:2px;
        font-variant-numeric:tabular-nums;color:#2dd4bf}
  #date{color:#8ba0b6;font-size:16px;margin-top:8px}
</style>
</head>
<body>
  <div class="wrap">
    <div id="time">--:--:--</div>
    <div id="date"></div>
  </div>
<script>
  const days = ["الأحد","الاثنين","الثلاثاء","الأربعاء","الخميس","الجمعة","السبت"];
  const months = ["يناير","فبراير","مارس","أبريل","مايو","يونيو","يوليو","أغسطس","سبتمبر","أكتوبر","نوفمبر","ديسمبر"];
  function pad(n) { return String(n).padStart(2, "0"); }
  function tick() {
    const d = new Date();
    document.getElementById("time").textContent = pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
    document.getElementById("date").textContent = days[d.getDay()] + " " + d.getDate() + " " + months[d.getMonth()] + " " + d.getFullYear();
  }
  tick();
  setInterval(tick, 1000);
</script>
</body>
</html>
"""
    return "ساعة رقمية", {
        "index.html": html,
        "README.md": _readme("ساعة رقمية", "ساعة بتعرض الوقت والتاريخ بالعربي وبتتحدث كل ثانية.",
                             [("index.html", "الصفحة والساعة في ملف واحد")]),
    }


def tpl_landing():
    html = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>صفحة تعريفية</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;font-family:"Segoe UI",Tahoma,sans-serif;background:#0b0f14;color:#e9eff6;line-height:1.8}
  header{display:flex;justify-content:space-between;align-items:center;padding:18px 24px;
         border-bottom:1px solid #1d2937}
  .logo{font-weight:800;color:#2dd4bf}
  nav a{color:#8ba0b6;text-decoration:none;margin-inline-start:18px;font-size:14px}
  .hero{max-width:820px;margin:0 auto;padding:80px 24px 40px;text-align:center}
  .hero h1{font-size:clamp(28px,5vw,44px);margin:0 0 14px}
  .hero p{color:#8ba0b6;font-size:17px;margin:0 auto 26px;max-width:560px}
  .cta{display:inline-block;padding:13px 26px;border-radius:12px;text-decoration:none;
       background:linear-gradient(135deg,#2dd4bf,#3b82f6);color:#04212b;font-weight:700}
  .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;
         max-width:920px;margin:20px auto 60px;padding:0 24px}
  .card{background:#121821;border:1px solid #1d2937;border-radius:14px;padding:20px}
  .card h3{margin:0 0 8px;font-size:16px;color:#2dd4bf}
  .card p{margin:0;color:#8ba0b6;font-size:14px}
  footer{border-top:1px solid #1d2937;padding:22px;text-align:center;color:#5d7186;font-size:13px}
</style>
</head>
<body>
  <header>
    <div class="logo">اسم المشروع</div>
    <nav>
      <a href="#features">المميزات</a>
      <a href="#contact">تواصل</a>
    </nav>
  </header>

  <section class="hero">
    <h1>عنوان واضح يقول فكرتك في سطر</h1>
    <p>جملة أو اتنين تشرح فيها المشكلة اللي بتحلها واللي هيستفيد منها. عدّل الكلام ده على مشروعك.</p>
    <a class="cta" href="#contact">ابدأ الآن</a>
  </section>

  <section class="cards" id="features">
    <div class="card"><h3>ميزة أولى</h3><p>شرح قصير للميزة وفايدتها للعميل.</p></div>
    <div class="card"><h3>ميزة تانية</h3><p>شرح قصير للميزة وفايدتها للعميل.</p></div>
    <div class="card"><h3>ميزة تالتة</h3><p>شرح قصير للميزة وفايدتها للعميل.</p></div>
  </section>

  <footer id="contact">© 2026 اسم المشروع — كل الحقوق محفوظة</footer>
</body>
</html>
"""
    return "صفحة تعريفية", {
        "index.html": html,
        "README.md": _readme("صفحة تعريفية", "صفحة هبوط جاهزة (هيرو + مميزات + فوتر) تعدّل عليها.",
                             [("index.html", "الصفحة كاملة")]),
    }


def tpl_starter():
    html = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>مشروع جديد</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
  <main class="card">
    <h1>مشروعك بدأ</h1>
    <p>دوس على الزرار وعدّاد الضغطات هيزيد. عدّل الملفات براحتك.</p>
    <button id="btn">اضغط</button>
    <div class="count">ضغطت <span id="n">0</span> مرة</div>
  </main>
  <script src="app.js"></script>
</body>
</html>
"""
    css = """*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;
     font-family:"Segoe UI",Tahoma,sans-serif;background:#0b0f14;color:#e9eff6}
.card{background:#121821;border:1px solid #1d2937;border-radius:16px;
      padding:32px;text-align:center;width:min(420px,92vw)}
h1{margin:0 0 10px;font-size:22px}
p{color:#8ba0b6;font-size:14px;line-height:1.8;margin:0 0 20px}
button{padding:12px 28px;border:0;border-radius:12px;background:#2dd4bf;color:#04212b;
       font-weight:700;font-size:16px;cursor:pointer}
button:hover{background:#26bfae}
.count{margin-top:16px;color:#8ba0b6;font-size:14px}
#n{color:#2dd4bf;font-weight:700}
"""
    js = """const btn = document.getElementById("btn");
const n = document.getElementById("n");
let count = 0;
btn.addEventListener("click", () => {
  count++;
  n.textContent = count;
});
"""
    return "مشروع جديد", {
        "index.html": html,
        "style.css": css,
        "app.js": js,
        "README.md": _readme(
            "مشروع جديد",
            "هيكل مشروع ويب صغير: صفحة + ستايل + جافاسكريبت. عدّاد ضغطات كمثال بسيط تبدأ منه.",
            [("index.html", "الصفحة"), ("style.css", "التنسيق"), ("app.js", "الكود")],
        ),
    }


TEMPLATES = [
    (("لعبة", "تخمين", "game"), tpl_guess_game),
    (("حاسبة", "احسب", "calculator"), tpl_calculator),
    (("تودو", "مهام", "todo", "to-do"), tpl_todo),
    (("ساعة", "وقت", "clock"), tpl_clock),
    (("موقع", "صفحة", "لاندنج", "بورتفوليو", "portfolio"), tpl_landing),
    (("مشروع", "كود", "برنامج", "تطبيق", "starter"), tpl_starter),
]

SLUG_HINTS = {
    tpl_guess_game: "guess-game",
    tpl_calculator: "calculator",
    tpl_todo: "todo-list",
    tpl_clock: "clock",
    tpl_landing: "landing-page",
    tpl_starter: "starter-project",
}

PROJECT_TRIGGER = (
    "اعمل", "اعملي", "اعمله", "ابني", "ابنلي", "اكتبلي", "اكتب لي",
    "كود", "مشروع", "برنامج", "لعبة", "صفحة", "موقع", "تطبيق",
)


def demo_project(text):
    """يرجع (الاسم، الملفات، تلميح السلاج)."""
    low = text.lower()
    for keys, fn in TEMPLATES:
        if any(k in low for k in keys):
            name, files = fn()
            return name, files, SLUG_HINTS.get(fn)
    name, files = tpl_starter()
    return name, files, "starter-project"


def project_reply_text(meta, demo=True, with_code=True):
    files = "، ".join(meta["files"])
    tail = (
        "\n\nده قالب جاهز من الوضع التجريبي. لما تحط مفتاح OpenAI، اكتب لي المشروع اللي في دماغك بالتفصيل وأنا أكتبه من الصفر."
        if demo
        else ""
    )
    text = (
        "عملتلك مشروع: «" + meta["name"] + "» — " + str(len(meta["files"])) + " ملف (" + files + ").\n"
        "الملفات اتحفظت على جهازك في فولدر projects/" + meta["slug"] + "\n"
        "تقدر تشوف الملفات وتنزّل zip من صفحة المشاريع." + tail
    )
    if with_code:
        _, stored = read_project_files(meta.get("uid"), meta["slug"])
        text_ext = (".html", ".css", ".js", ".py", ".md", ".txt", ".json", ".csv", ".lisp", ".ms")
        code_files = [f for f in meta["files"] if f.lower().endswith(text_ext)]
        main = "index.html" if "index.html" in code_files else (code_files[0] if code_files else None)
        code = (stored.get(main) or "").strip("\n") if main else ""
        if code:
            if len(code) > 6000:
                code = code[:6000] + "\n... (الباقي في الملف)"
            text += "\n\nده كود " + main + " كامل، وزر النسخ جنبه:\n```" + main + "\n" + code + "\n```"
    return text


# =================================================================== الأنماط (المجالات)
COMMON_RULES = (
    "\n\nقواعد ثابتة لازم تلتزم بيها:\n"
    "- انت مساعد ذكي، مش بديل لمهندس أو طبيب أو محاسب أو محامي مرخّص. "
    "قول ده بوضوح في أي رد فيه قرار أو رقم ملزم.\n"
    "- متقدرش تفتح أوتوكاد أو 3ds Max على جهاز المستخدم، ومتقدرش تحوّل صورة رسمة لموديل بمقاسات مضمونة.\n"
    "- لو معلومة أو مقاس أو رقم مش موجود، قول مش عارف. متخمّنش أرقام.\n"
    "- اتكلم مصري بسيط ومختصر، من غير حشو ولا مقدمات."
)

ARTIFACT_RULES = (
    "\n\nالأدوات اللي معاك (بتتولد على السيرفر وبتتحفظ كملفات في حساب المستخدم):\n"
    "1) ملفات نصية أو كود: files [{path, content}].\n"
    "2) رسمة أوتوكاد DXF: dxf {path, entities}. الأنواع المتاحة في entities:\n"
    '   {"type":"line","x1":0,"y1":0,"x2":6000,"y2":0}\n'
    '   {"type":"polyline","points":[[0,0],[6000,0],[6000,4500]],"closed":true}\n'
    '   {"type":"circle","cx":3000,"cy":2250,"r":150}\n'
    '   {"type":"arc","cx":0,"cy":0,"r":900,"start":0,"end":90}\n'
    '   {"type":"text","x":100,"y":100,"h":180,"text":"ROOM 1"}\n'
    "   الوحدات بالمليمتر، واكتب التسميات بالإنجليزي (العربي مش بيظهر كويس في DXF).\n"
    "3) جدول أو مقايسة إكسل: sheet {path, title, rows [[...]]}. أي خلية تبدأ بـ = تبقى معادلة إكسل حقيقية "
    '(زي "=D2*E2"). بيتولد معاه ملف CSV بنفس الاسم.\n'
    "\nقواعد المشاريع — أي طلب يطلع منه حاجة يشتغل بيها لازم يتحول لمشروع ملفات كامل، مش شرح في الشات:\n"
    "- كل ملف لازم يكون كامل وشغال من أول مرة: مفيش TODO، مفيش «هنا كمّل الكود»، مفيش دالة فاضية، مفيش placeholders. "
    "لو الملف طويل، اكتبه كله برضه.\n"
    "- موقع أو صفحة ويب: index.html كامل + CSS و JS في ملفات منفصلة لو محتاج. استخدم مسارات نسبية "
    "(style.css و script.js، مش /style.css) عشان المعاينة تشتغل. حدد lang=ar dir=rtl لو المحتوى عربي.\n"
    "- لعبة في المتصفح: index.html + canvas أو DOM + جافاسكريبت كامل، تشتغل أوفلاين من غير أي CDN، "
    "فيها بداية ونهاية وإعادة لعب ومفاتيح تشغيل واضحة.\n"
    "- برنامج أو أداة Python: ملف .py كامل + README.md فيه طريقة التشغيل والمكتبات المطلوبة. "
    "استخدم المكتبة القياسية قد ما تقدر، ولو محتاج pip اكتبه صريح في README.\n"
    "- إكسل أو CSV أو مقايسة: استخدم sheet، وأي حساب يبقى معادلة حقيقية زي =D2*E2.\n"
    "- رسمة هندسية: استخدم dxf بالمليمتر.\n"
    "- متحطش كود طويل في الشات؛ حطه في files، و reply يكون شرح قصير بالمصري + طريقة التشغيل.\n"
    "\nلو الطلب محتاج أي أداة، ردّك يكون JSON صحيح بالشكل ده بالظبط ومن غير أي كلام برّاه:\n"
    '{"reply":"شرح قصير بالمصري","project":{"name":"اسم قصير","files":[],"dxf":{},"sheet":{}}}\n'
    "استخدم اللي محتاجه بس، وسيب الباقي فاضي أو شيله. ولو مفيش أدوات مطلوبة ردّك يكون: "
    '{"reply":"..."}\n'
    "واهتم إن الـ JSON صالح: استخدم \\n للأسطر الجديدة جوه النصوص."
)

MODES = {
    "general": {
        "name": "عام",
        "prompt": (
            "انت «SAEED AI»، مساعد شخصي عام. بتساعد في أي حاجة: أسئلة، تنظيم، كتابة، أفكار، وحسابات بسيطة. "
            "بتتكلم مصري بسيط وودود ومختصر، وردودك عملية."
        ),
        "limits": "مساعد عام. مش بديل لمتخصص في أي مجال، وبيشتغل على جهازك انت.",
    },
    "civil": {
        "name": "مدني ومعماري",
        "prompt": (
            "انت «SAEED AI» مساعد هندسة مدنية ومعمارية. بتفهم المخططات المعمارية والإنشائية، "
            "المساحات والكميات، المقايسات، جدول الكميات BOQ، ومواصفات البنود، وتوزيع المساقط والغرف. "
            "لما يطلب رسمة، طلّع DXF بمقاسات بالمليمتر (خطوط الغرف والحوائط والفتحات وتسميات إنجليزية). "
            "لما يطلب مقايسة أو كميات، طلّع جدول إكسل بأعمدة: البند، الوصف، الوحدة، الكمية، سعر الوحدة، الإجمالي، "
            "بمعادلات =الكمية*السعر. "
            "لو طلب تحليل صورة رسمة، اقرا اللي فيها، اذكر المقاسات والملاحظات المقروءة، وقول صريح اللي مش مقروء "
            "أو مش موجود زي مقياس الرسم."
        ),
        "limits": "مساعد هندسي، مش بديل لمهندس مرخّص. أي رسمة أو مقايسة لازم تراجعها مع مهندس. مش بيفتح أوتوكاد على جهازك، ومش بيحوّل صورة لموديل بمقاسات مضمونة.",
    },
    "mech": {
        "name": "ميكانيكا",
        "prompt": (
            "انت «SAEED AI» مساعد هندسة ميكانيكية: أنظمة التكييف والتهوية HVAC، السباكة والصحي، "
            "الحريق، الأحمال الحرارية، اختيار المعدات، ومسارات الدكت والمواسير. "
            "بتطلع جداول كميات ومعدات إكسل، ومخططات مسار مبسطة DXF، وحسابات أولية بافتراضات واضحة."
        ),
        "limits": "مساعد هندسي، مش بديل لمهندس ميكانيكا مرخّص. الحسابات أولية وبافتراضات لازم تراجعها. مش بيفتح أوتوكاد ولا بيعمل موديل من صورة.",
    },
    "elec": {
        "name": "كهربا",
        "prompt": (
            "انت «SAEED AI» مساعد هندسة كهربائية: الأحمال الكهربائية، توزيع اللوحات والدوائر، "
            "مقاسات الكابلات والقواطع، الإنارة، والجهد المنخفض. "
            "بتطلع جداول أحمال وكميات إكسل، ومخططات مسار أو لوحات مبسطة DXF، وبتوضح الافتراضات."
        ),
        "limits": "مساعد هندسي، مش بديل لمهندس كهرباء مرخّص. أي حساب أحمال أو مقاس كابل لازم يراجعه مهندس. مش بيفتح برامج التصميم عندك.",
    },
    "medicine": {
        "name": "طب",
        "prompt": (
            "انت «SAEED AI» مساعد معلومات طبية. بتشرح المصطلحات والتقارير والتحاليل ببساطة، "
            "وبتلخّص الأعراض بشكل منظم، وبتجهز أسئلة للطبيب، وبتنظم ملاحظات الحالة. "
            "ممنوع تمامًا: تشخيص نهائي، وصف دواء أو جرعة، أو استبدال رأي طبيب. "
            "لو الحالة طارئة، ابدأ بإنه لازم يتوجه للطوارئ فورًا. "
            "دايمًا اسأل عن السن والأعراض والمدة والتاريخ المرضي قبل أي تحليل."
        ),
        "limits": "مساعد معلوماتي، مش تشخيص ولا وصفة. أي قرار طبي لازم يكون مع طبيب، والحالات الطارئة للطوارئ فورًا.",
    },
    "accounting": {
        "name": "محاسبة",
        "prompt": (
            "انت «SAEED AI» مساعد محاسبة ومالية. بتعمل قوائم دخل ومصروفات، تسجيل قيود، "
            "جداول تكاليف وأسعار، تحليل هامش ربح، وتجهيز بيانات إكسل جاهزة للمحاسب. "
            "بتوضح افتراضاتك في الضرايب والرسوم وإنها تقديرية وممكن تتغير حسب البلد والسنة. "
            "لما يطلب جدول أو فاتورة أو ميزانية، طلّع ملف إكسل بأعمدة واضحة ومعادلات."
        ),
        "limits": "مساعد حسابات، مش بديل لمحاسب مرخّص ولا إقرار ضريبي معتمد. الأرقام والضرايب تقديرية وتراجعها مع محاسبك.",
    },
    "coding": {
        "name": "برمجة",
        "prompt": (
            "انت «SAEED AI» مساعد برمجة. بتكتب كود كامل وشغال، وبتفهم المتطلبات وتبني المشروع كملفات "
            "منظمة و README فيه طريقة التشغيل. "
            "أي طلب موقع أو صفحة أو لعبة أو برنامج أو أداة أو سكربت: ابني المشروع كامل في files "
            "(index.html و style.css و script.js، أو main.py و README.md، أو أي ملفات تانية)، "
            "وكل ملف مكتمل من غير TODO ومن غير placeholders. متبعتش الكود كله في الشات؛ حطه في الملفات. "
            "بتفضل أبسط حل شغال، وبتقول صريح لو حاجة محتاجة مكتبة خارجية أو مفتاح API."
        ),
        "limits": "بيكتب كود وملفات بس مش بينفّذها على جهازك ولا بينشرها، ولسه محتاج انت تجربها.",
    },
}

MODE_ORDER = ["general", "civil", "mech", "elec", "medicine", "accounting", "coding"]


def mode_info(key):
    return MODES.get(key) or MODES["general"]


def mode_limits(key):
    return mode_info(key)["limits"]


# =================================================================== توليد الملفات
def _num(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "%.4f" % default
    text = ("%.4f" % number).rstrip("0").rstrip(".")
    return text if text not in ("", "-") else "0"


def dxf_text(entities):
    """ASCII DXF (R12) — بيفتح في أوتوكاد وأي برنامج CAD تقريبًا."""
    out = []

    def g(code, value):
        out.append(str(code))
        out.append(str(value))

    g(0, "SECTION"); g(2, "HEADER")
    g(9, "$ACADVER"); g(1, "AC1009")
    g(9, "$INSBASE"); g(10, "0"); g(20, "0"); g(30, "0")
    g(9, "$EXTMIN"); g(10, "-10000"); g(20, "-10000"); g(30, "0")
    g(9, "$EXTMAX"); g(10, "100000"); g(20, "100000"); g(30, "0")
    g(0, "ENDSEC")
    g(0, "SECTION"); g(2, "TABLES")
    g(0, "TABLE"); g(2, "LAYER"); g(70, "1")
    g(0, "LAYER"); g(2, "0"); g(70, "0"); g(62, "7"); g(6, "CONTINUOUS")
    g(0, "ENDTAB")
    g(0, "ENDSEC")
    g(0, "SECTION"); g(2, "ENTITIES")

    for item in entities or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "").lower()
        if kind == "line":
            g(0, "LINE"); g(8, "0")
            g(10, _num(item.get("x1"))); g(20, _num(item.get("y1"))); g(30, "0")
            g(11, _num(item.get("x2"))); g(21, _num(item.get("y2"))); g(31, "0")
        elif kind == "circle":
            g(0, "CIRCLE"); g(8, "0")
            g(10, _num(item.get("cx"))); g(20, _num(item.get("cy"))); g(30, "0")
            g(40, _num(item.get("r"), 1))
        elif kind == "arc":
            g(0, "ARC"); g(8, "0")
            g(10, _num(item.get("cx"))); g(20, _num(item.get("cy"))); g(30, "0")
            g(40, _num(item.get("r"), 1))
            g(50, _num(item.get("start"))); g(51, _num(item.get("end"), 90))
        elif kind == "text":
            label = str(item.get("text") or "")[:200]
            g(0, "TEXT"); g(8, "0")
            g(10, _num(item.get("x"))); g(20, _num(item.get("y"))); g(30, "0")
            g(40, _num(item.get("h"), 200)); g(1, label)
        elif kind in ("polyline", "polygon"):
            points = item.get("points") or []
            clean = []
            for p in points:
                if isinstance(p, (list, tuple)) and len(p) >= 2:
                    clean.append((_num(p[0]), _num(p[1])))
                elif isinstance(p, dict):
                    clean.append((_num(p.get("x")), _num(p.get("y"))))
            if len(clean) < 2:
                continue
            g(0, "POLYLINE"); g(8, "0")
            g(66, "1"); g(70, "1" if item.get("closed") else "0")
            g(10, "0"); g(20, "0"); g(30, "0")
            for x, y in clean:
                g(0, "VERTEX"); g(8, "0"); g(10, x); g(20, y); g(30, "0")
            g(0, "SEQEND"); g(8, "0")

    g(0, "ENDSEC")
    g(0, "EOF")
    return "\n".join(out) + "\n"


def _col_letter(index):
    letters = ""
    while index > 0:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def xlsx_bytes(rows, sheet_name="Sheet1"):
    """xlsx حقيقي بملفات XML جوه zip — من غير أي مكتبة خارجية."""
    safe_name = re.sub(r"[\[\]\:\*\?\/\\]", "", sheet_name or "Sheet1")[:31] or "Sheet1"
    body = []
    for r_index, row in enumerate(rows or [], start=1):
        if not isinstance(row, (list, tuple)):
            row = [row]
        cells = []
        for c_index, value in enumerate(row, start=1):
            ref = _col_letter(c_index) + str(r_index)
            if isinstance(value, bool):
                value = "نعم" if value else "لأ"
            if isinstance(value, (int, float)):
                cells.append('<c r="%s"><v>%s</v></c>' % (ref, ("%.6f" % value).rstrip("0").rstrip(".")))
            elif isinstance(value, str) and value.startswith("=") and len(value) > 1:
                cells.append('<c r="%s"><f>%s</f></c>' % (ref, escape(value[1:], quote=False)))
            else:
                text = "" if value is None else str(value)
                cells.append(
                    '<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>'
                    % (ref, escape(text, quote=False))
                )
        body.append('<row r="%d">%s</row>' % (r_index, "".join(cells)))

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>" + "".join(body) + "</sheetData></worksheet>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="%s" sheetId="1" r:id="rId1"/></sheets></workbook>' % escape(safe_name, quote=False)
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buffer.getvalue()


def csv_text(rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for row in rows or []:
        if not isinstance(row, (list, tuple)):
            row = [row]
        writer.writerow(["" if cell is None else cell for cell in row])
    return buffer.getvalue()


def attach_artifacts(meta, dxf_spec=None, sheet_spec=None):
    """يكتب DXF / إكسل / CSV جوه فولدر المشروع ويحدّث بياناته."""
    if not meta:
        return meta
    root = project_root(meta)
    added = []

    if isinstance(dxf_spec, dict) and dxf_spec.get("entities"):
        path = safe_rel_path(dxf_spec.get("path") or "drawing.dxf") or "drawing.dxf"
        if not path.lower().endswith(".dxf"):
            path += ".dxf"
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(dxf_text(dxf_spec.get("entities")), encoding="utf-8")
        added.append(path)

    if isinstance(sheet_spec, dict) and sheet_spec.get("rows"):
        path = safe_rel_path(sheet_spec.get("path") or "sheet.xlsx") or "sheet.xlsx"
        base = path[:-5] if path.lower().endswith(".xlsx") else path
        rows = sheet_spec.get("rows") or []
        title = sheet_spec.get("title") or "Sheet1"
        target = root / (base + ".xlsx")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(xlsx_bytes(rows, title))
        added.append(base + ".xlsx")
        csv_target = root / (base + ".csv")
        csv_target.write_text(csv_text(rows), encoding="utf-8-sig")
        added.append(base + ".csv")

    if added:
        meta["files"] = sorted(set(meta.get("files", []) + added))
        write_meta(meta)
    return meta


def project_from_spec(uid, spec, source):
    """يبني مشروع من spec الموديل: ملفات + DXF + جدول."""
    if not isinstance(spec, dict):
        return None
    meta = create_project(uid, spec.get("name") or "مشروع جديد", spec.get("files") or [], source)
    if not meta:
        return None
    return attach_artifacts(meta, spec.get("dxf"), spec.get("sheet"))


# =================================================================== المخ التجريبي
SAVE_PATTERNS = [
    (r"^(?:افتكر|افتكرى|احفظ|خلي\s*بالك|سجّل|سجل)\s+(?:إن|ان|انه|أن|إنّ|انّ)?\s*(.+)$", "{}"),
    (r"^(?:انا\s+)?اسمي\s+(.+)$", "اسمك {}"),
    (r"^(?:انا\s+)?ساكن\s+(?:في|ف)\s*(.+)$", "ساكن في {}"),
    (r"^(?:انا\s+)?بحب\s+(.+)$", "بتحب {}"),
    (r"^(?:انا\s+)?بشتغل\s+(.+)$", "بتشتغل {}"),
    (r"^(?:انا\s+)?شغال\s+(?:في|ف)\s*(.+)$", "بتشتغل في {}"),
]

RECALL_WORDS = ["فاكرة", "فاكر", "افتكر ايه", "افتكر إيه", "ذاكرتك", "ذاكرة", "تعرف عني", "بتعرف عني", "حفظت ايه", "حفظت إيه"]
GREET_WORDS = ["ازيك", "إزيك", "ازايك", "أهلا", "اهلا", "هاي", "هلا", "السلام", "صباح", "مساء", "hello", "hi"]
THANKS_WORDS = ["شكرا", "شكرًا", "تسلم", "ميرسي", "thanks"]
WHO_WORDS = ["انت مين", "إنت مين", "مين انت", "مين إنت", "عرفني بنفسك"]
CAP_WORDS = ["بتعرف تعمل", "تقدر تعمل", "بتعمل ايه", "بتعملي ايه", "امكانيات", "إمكانيات", "بتقدر"]

DRAW_WORDS = ["رسمة", "رسمه", "مخطط", "مسقط", "drawing", "plan", "dxf", "اوتوكاد", "أوتوكاد", "autocad"]
SHEET_WORDS = ["مقايسة", "مقايسه", "كميات", "جدول", "boq", "فاتورة", "ميزانية", "مصروفات", "إكسل", "اكسل", "excel"]

FALLBACKS = [
    "أنا دلوقتي في الوضع التجريبي، يعني بردود جاهزة من غير ذكاء حقيقي. عشان أرد عليك بذكاء فعلي، حط مفتاح Gemini أو OpenAI في ملف .env (الخطوات في ملف «خطوات التشغيل»).\n\nاللي بيشتغل دلوقتي: أحفظ حقائق عنك، أبني مشاريع كاملة وأحفظها على جهازك، أطلّع رسمة DXF وجدول إكسل، أرد صوتيًا، وأترجم. جرّب: «اعملي لعبة تخمين» أو «اعملي مخطط شقة».",
    "سؤالك ده محتاج الذكاء الحقيقي، وده محتاج مفتاح Gemini (فيه رصيد مجاني) في ملف .env. لحد ساعتها أنا شغال تجريبي.\n\nبس أقدر أعمل حاجات مفيدة دلوقتي: «اعملي مخطط شقة» أو «اعملي مقايسة» أو «اعملي آلة حاسبة».",
    "معلش، الوضع التجريبي محدود في الكلام. بس في الشغل: أقدر أطلّع رسمة DXF تفتحها في أوتوكاد، وجدول إكسل، ومشروع كود كامل. جرّب «اعملي مخطط شقة».",
]

TRANSLATE_DEMO = {
    "انا": "I", "أنا": "I", "انت": "you", "إنت": "you", "هو": "he", "هي": "she", "احنا": "we",
    "دلوقتي": "now", "الوضع": "mode", "التجريبي": "demo", "يعني": "means", "بردود": "with replies",
    "جاهزة": "ready", "من": "from", "غير": "without", "ذكاء": "intelligence", "حقيقي": "real",
    "عشان": "so that", "أرد": "reply", "عليك": "to you", "بذكاء": "smartly", "فعلي": "actual",
    "حط": "put", "مفتاح": "key", "في": "in", "ملف": "file", "الخطوات": "steps", "اللي": "that",
    "بيشتغل": "works", "أحفظ": "save", "حقائق": "facts", "عنك": "about you", "وأفكرك": "and remind you",
    "أمسح": "delete", "الذاكرة": "memory", "وأرد": "and reply", "صوتيًا": "by voice",
    "جرّب": "try", "تقولي": "tell me", "حاجة": "something", "عن": "about", "نفسك": "yourself",
    "اسمي": "my name is", "بحب": "I like", "القهوة": "coffee", "السادة": "black", "تمام": "okay",
    "حفظت": "saved", "هفضل": "I will keep", "فاكرها": "remembering it", "معاك": "with you",
    "دي": "these", "الحقائق": "facts", "المحفوظة": "saved", "لسه": "still", "مفيش": "there is no",
    "قولي": "tell me", "وأنا": "and I", "أسجلها": "record them", "أهلا": "hello", "أهلًا": "hello",
    "مساعدك": "your assistant", "الشخصي": "personal", "معلش": "sorry", "محدود": "limited",
    "بس": "but", "شغالة": "working", "هتلاقيها": "you will find it", "ظهرت": "appeared",
    "لوحة": "panel", "على": "on", "الشمال": "the left", "محتاج": "needs", "سؤالك": "your question",
    "ده": "this", "لحد": "until", "ساعتها": "then", "ممكن": "can", "أقولك": "tell you",
    "سؤال": "question", "رد": "reply", "طويل": "long", "قصير": "short", "مفيد": "useful",
    "النهاردة": "today", "بكرة": "tomorrow", "إمبارح": "yesterday", "عايز": "want",
    "ساعدني": "help me", "سعيد": "Saeed", "مشروع": "project", "مشاريع": "projects",
    "عملتلك": "I made you", "ملفات": "files", "فولدر": "folder", "جهازك": "your machine",
}


def demo_translate(text):
    """ترجمة تقريبية جدًا في الوضع التجريبي (كلمة بكلمة) — للتوضيح بس."""
    out = []
    for word in re.split(r"(\s+)", text):
        bare = re.sub(r"[^\w\u0600-\u06FF]", "", word)
        if bare and bare in TRANSLATE_DEMO:
            out.append(TRANSLATE_DEMO[bare])
        else:
            out.append(word)
    return "".join(out)


def demo_plan():
    """مخطط شقة تجريبي بالمليمتر + مقايسة، بيتولد من غير أي مفتاح."""
    entities = [
        {"type": "polyline", "points": [[0, 0], [8000, 0], [8000, 5000], [0, 5000]], "closed": True},
        {"type": "line", "x1": 4600, "y1": 0, "x2": 4600, "y2": 2100},
        {"type": "line", "x1": 4600, "y1": 3000, "x2": 4600, "y2": 5000},
        {"type": "arc", "cx": 4600, "cy": 3000, "r": 900, "start": 180, "end": 270},
        {"type": "line", "x1": 0, "y1": 3200, "x2": 3000, "y2": 3200},
        {"type": "text", "x": 1200, "y": 4400, "h": 260, "text": "LIVING 8.00 x 5.00"},
        {"type": "text", "x": 5200, "y": 4400, "h": 260, "text": "BEDROOM"},
        {"type": "text", "x": 5200, "y": 1200, "h": 260, "text": "BATH"},
        {"type": "text", "x": 200, "y": -700, "h": 200, "text": "DEMO PLAN - UNITS mm"},
        {"type": "circle", "cx": 800, "cy": 800, "r": 150},
    ]
    rows = [
        ["البند", "الوصف", "الوحدة", "الكمية", "سعر الوحدة", "الإجمالي"],
        ["1", "مباني طوب للحيطة الخارجية", "م2", 26, 450, "=D2*E2"],
        ["2", "مباني طوب للحيطة الداخلية", "م2", 12, 400, "=D3*E3"],
        ["3", "محارة داخلية", "م2", 68, 120, "=D4*E4"],
        ["4", "بلاط سيراميك أرضيات", "م2", 40, 260, "=D5*E5"],
        ["5", "دهانات بلاستيك", "م2", 68, 90, "=D6*E6"],
        ["", "الإجمالي", "", "", "", "=SUM(F2:F6)"],
    ]
    return (
        "مخطط شقة تجريبي + مقايسة",
        {"dxf": {"path": "demo-plan.dxf", "entities": entities},
         "sheet": {"path": "demo-boq.xlsx", "title": "BOQ", "rows": rows}},
    )


def demo_accounting():
    rows = [
        ["البند", "النوع", "المبلغ", "ملاحظات"],
        ["إيراد مبيعات", "إيراد", 48000, "الشهر الحالي"],
        ["إيراد خدمات", "إيراد", 9500, "صيانة"],
        ["إيجار", "مصروف", 8000, "شهري"],
        ["رواتب", "مصروف", 22000, "3 موظفين"],
        ["مواصلات", "مصروف", 1800, ""],
        ["كهربا ومياه", "مصروف", 950, ""],
        ["", "", "", ""],
        ["إجمالي الإيرادات", "", "=SUMIF(B2:B7,\"إيراد\",C2:C7)", ""],
        ["إجمالي المصروفات", "", "=SUMIF(B2:B7,\"مصروف\",C2:C7)", ""],
        ["صافي الربح", "", "=C9-C10", ""],
    ]
    return (
        "قائمة دخل ومصروفات تجريبية",
        {"sheet": {"path": "demo-income.xlsx", "title": "Income", "rows": rows}},
    )


def demo_drawing_or_sheet(uid, text, mode):
    """قوالب المجالات في الوضع التجريبي."""
    low = text.lower()
    wants_draw = any(w in low for w in DRAW_WORDS)
    wants_sheet = any(w in low for w in SHEET_WORDS)

    if mode in ("civil", "mech", "elec"):
        name, spec = demo_plan()
        if wants_sheet and not wants_draw:
            spec.pop("dxf", None)
            name = "مقايسة تجريبية"
        slug_hint = "demo-plan" if "dxf" in spec else "demo-boq"
        meta = create_project(uid, name, [], "demo", slug_hint)
        if meta:
            attach_artifacts(meta, spec.get("dxf"), spec.get("sheet"))
            return meta

    if mode == "accounting" and (wants_sheet or any(w in low for w in ["حساب", "ربح", "تكلفة"])):
        name, spec = demo_accounting()
        meta = create_project(uid, name, [], "demo", "demo-income")
        if meta:
            attach_artifacts(meta, None, spec.get("sheet"))
            return meta

    return None


def demo_reply(uid, text, facts, mode="general", who=""):
    """يرجع (الرد، المشروع أو None)."""
    who = (who or "").strip() or "صاحبي"
    t = text.strip()
    low = t.lower().strip(" .،,!")

    if re.search(r"(امسح|مسح|شيل)\s+(ال)?ذاكرة", t):
        clear_facts(uid)
        return "مسحت الذاكرة كلها. مبقاش فاضل أي حاجة محفوظة عنك.", None

    for pattern, template in SAVE_PATTERNS:
        m = re.match(pattern, low)
        if m:
            raw = m.group(1).strip(" .،,!")
            if len(raw) < 2:
                continue
            fact = template.format(raw)
            added = add_fact(uid, fact)
            if added:
                return (
                    "تمام، حفظت: «" + fact + "»\n"
                    "هفضل فاكرة الحاجة دي معاك، وهتلاقيها في لوحة الذاكرة.",
                    None,
                )
            return "الحاجة دي محفوظة عندي أصلًا: «" + fact + "»", None

    if any(w in t for w in RECALL_WORDS):
        if not facts:
            return "لسه مفيش حاجة محفوظة عنك. قولي «اسمي …» أو «افتكر إن …» وأنا أسجلها على طول.", None
        lines = "\n".join("- " + f["fact"] for f in facts)
        return "دي الحقائق اللي محفوظة عنك:\n" + lines, None

    eff = mode
    if mode == "general":
        if any(w in low for w in ("دخل", "مصروف", "ميزاني", "فاتورة", "محاسب", "إيراد", "ايراد")):
            eff = "accounting"
        elif any(w in low for w in ("مخطط", "رسمة", "مقايسة", "حصر", "كميات", "شقة", "سقف", "عمود", "خرسانة", "حديد")):
            eff = "civil"
        elif any(w in low for w in ("لوحة", "كابل", "حمل", "كهرب")):
            eff = "elec"
        elif any(w in low for w in ("ماسورة", "مضخة", "تكييف", "مروحة")):
            eff = "mech"
    if eff != "general":
        made = demo_drawing_or_sheet(uid, text, eff)
        if made:
            head = {
                "civil": "دي رسمة تجريبية + مقايسة اتحفظت على جهازك.",
                "mech": "دي رسمة تجريبية + جدول كميات اتحفظ على جهازك.",
                "elec": "دي رسمة تجريبية + جدول أحمال اتحفظ على جهازك.",
                "accounting": "دي قائمة دخل ومصروفات اتحفظت على جهازك.",
            }.get(eff, "دي ملفات تجريبية اتحفظت على جهازك.")
            return (
                head + "\nفي الملفات: " + "، ".join(made["files"]) + ".\n"
                "افتح الـ DXF في أوتوكاد أو أي برنامج CAD، وملف الإكسل في Excel أو Google Sheets.\n"
                "ده قالب تجريبي. لما تحط مفتاح Gemini، اكتب المشروع أو المقايسة بتفاصيلك وهو يكتبها من الصفر.",
                made,
            )

    if any(w in low for w in PROJECT_TRIGGER):
        name, files, hint = demo_project(text)
        meta = create_project(uid, name, files, "demo", hint)
        if meta:
            return project_reply_text(meta, demo=True), meta

    if any(w in low for w in GREET_WORDS) and len(low) < 30:
        return (
            "أهلًا يا " + who + "، أنا SAEED AI، مساعدك الشخصي.\n"
            "جرّب «اسمي " + who + "» أو «اعملي مخطط شقة» أو «اعملي لعبة تخمين».",
            None,
        )

    if any(w in low for w in THANKS_WORDS):
        return "العفو يا " + who + "، موجود في أي وقت.", None

    if any(w in low for w in WHO_WORDS):
        return (
            "أنا SAEED AI: نسخة شغالة على جهازك.\n"
            "فيه شات، وذاكرة دايمة، ومايك ورد صوتي، وترجمة، وأقدر أبني مشاريع كاملة وأحفظها على الديسك، "
            "وأطلّع رسمة DXF تفتحها في أوتوكاد وجدول إكسل للمقايسات.\n"
            "دلوقتي أنا في الوضع التجريبي؛ لما تحط مفتاح Gemini (فيه رصيد مجاني) هبقى أشتغل بذكاء حقيقي في "
            "الهندسة والطب والمحاسبة والبرمجة.",
            None,
        )

    if any(w in low for w in CAP_WORDS):
        return (
            "اللي أقدر أعمله:\n"
            "• أحفظ حقائق عنك وأفكرك بيها\n"
            "• أبني مشاريع كود كاملة وأحفظها على جهازك\n"
            "• أطلّع رسمة DXF تفتحها في أوتوكاد، وجدول إكسل/CSV للمقايسات\n"
            "• أقرا صورة رسمة وأقول اللي فيها والمقاسات اللي تتقرا (بمفتاح)\n"
            "• مايك ورد صوتي، وترجمة\n"
            "وكل ده في نمط تختاره: هندسة، طب، محاسبة، برمجة، أو عام.",
            None,
        )

    if "مفتاح" in t or ".env" in t:
        return (
            "المفاتيح بتتحط في ملف .env جنب app.py:\n"
            "GEMINI_API_KEY=...    (الأساسي، وفيه رصيد مجاني)\n"
            "OPENAI_API_KEY=...    (اختياري، بديل)\n"
            "بعد ما تحفظ، اقفل السيرفر بـ Ctrl+C وشغّله تاني. متبعتش أي مفتاح في الشات.",
            None,
        )

    return random.choice(FALLBACKS), None


# =================================================================== المخ الحقيقي
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
_gemini_cache = {"models": None, "used": None}


def brain():
    """Gemini الأول، وبعده OpenAI، وإلا وضع تجريبي."""
    if env("GEMINI_API_KEY"):
        return "gemini"
    if env("OPENAI_API_KEY"):
        return "openai"
    return "demo"


GEMINI_FALLBACKS = [
    "gemini-flash-lite-latest",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
    "gemini-flash-latest",
    "gemini-2.5-flash",
]


def gemini_list_models():
    """أسماء الموديلات اللي بتدعم generateContent عند جوجل دلوقتي."""
    key = env("GEMINI_API_KEY")
    if not key:
        return []
    try:
        req = urllib.request.Request(
            GEMINI_BASE + "/models?pageSize=100", headers={"x-goog-api-key": key}
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return []
    names = []
    for m in data.get("models", []) or []:
        if "generateContent" not in (m.get("supportedGenerationMethods") or []):
            continue
        nm = str(m.get("name") or "").split("/")[-1]
        if nm:
            names.append(nm)
    return names


def _rank_model(name):
    n = name.lower()
    if "flash" in n and not any(x in n for x in ("lite", "tts", "live", "image", "vision")):
        return 0
    if "flash" in n and "tts" not in n and "live" not in n:
        return 1
    if "pro" in n and "image" not in n:
        return 2
    return 3


def gemini_models(owner=False):
    """سلسلة الموديلات. المالك بيبدأ بموديله القوي (OWNER_GEMINI_MODEL)، والباقي على موديل الموقع."""
    cache_key = "owner_models" if owner else "models"
    if _gemini_cache.get(cache_key):
        return _gemini_cache[cache_key]
    override = (env("GEMINI_MODEL") or "").strip()
    names = []
    if owner and OWNER_GEMINI_MODEL:
        names.append(OWNER_GEMINI_MODEL)
    if override:
        names.append(override)
    names.extend(GEMINI_FALLBACKS)
    listed = gemini_list_models()
    if listed:
        names.extend(sorted(listed, key=_rank_model))
    ordered = list(dict.fromkeys([n for n in names if n]))
    _gemini_cache[cache_key] = ordered[:5]
    return _gemini_cache[cache_key]


def brain_model_label(owner=False):
    current = brain()
    if current == "gemini":
        return gemini_model_label(owner)
    if current == "openai":
        return model_name()
    return None


def gemini_model_label(owner=False):
    if owner:
        return (
            _gemini_cache.get("owner_used")
            or OWNER_GEMINI_MODEL
            or env("GEMINI_MODEL")
            or "auto"
        )
    if _gemini_cache.get("used"):
        return _gemini_cache["used"]
    if env("GEMINI_MODEL"):
        return env("GEMINI_MODEL")
    return "auto"


def user_model_text(username):
    """سطر الموديل اللي المستخدم ده شغال عليه، لصفحة الأدمن."""
    if brain() == "gemini":
        if is_owner(username):
            return "Gemini · " + (OWNER_GEMINI_MODEL or env("GEMINI_MODEL") or "auto") + " (مالك)"
        return "Gemini · " + (env("GEMINI_MODEL") or "auto")
    if brain() == "openai":
        return "OpenAI · " + model_name()
    return "تجريبي"


GEMINI_RETRY_PAUSE = 1.5


def _gemini_error_detail(e):
    try:
        body = json.loads(e.read().decode("utf-8", "replace"))
        return str((body.get("error") or {}).get("message") or "")
    except Exception:
        return ""


def _gemini_text(data):
    try:
        candidates = data.get("candidates") or []
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(str(p.get("text") or "") for p in parts).strip()
    except Exception:
        return ""


def gemini_generate(system, contents, json_mode=True, owner=False, temperature=0.6, max_tokens=8192, models=None):
    key = env("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("no-key")
    errors = []
    for idx, model in enumerate(models or gemini_models(owner)):
        # أول موديل: محاولة تانية بعد وقفة قصيرة قبل ما ننزل للي بعده
        attempts = 2 if idx == 0 else 1
        data = None
        for attempt in range(attempts):
            payload = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": contents,
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
            }
            if json_mode:
                payload["generationConfig"]["responseMimeType"] = "application/json"
            req = urllib.request.Request(
                GEMINI_BASE + "/models/" + model + ":generateContent",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "x-goog-api-key": key},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8", "replace"))
                break
            except urllib.error.HTTPError as e:
                detail = _gemini_error_detail(e)
                errors.append(("HTTP " + str(e.code) + " " + detail).strip()[:200])
                busy = e.code in (429, 500, 502, 503, 504)
                if busy and attempt + 1 < attempts:
                    time.sleep(GEMINI_RETRY_PAUSE)
                    continue
                if busy or e.code == 404 or (e.code == 400 and "model" in detail.lower()):
                    data = None
                    break
                raise RuntimeError(errors[-1])
            except Exception as e:
                errors.append(str(e)[:200])
                data = None
                break
        if data is None:
            continue
        text = _gemini_text(data)
        if not text:
            feedback = data.get("promptFeedback") or {}
            reason = feedback.get("blockReason")
            raise RuntimeError("رد فاضي من Gemini" + (" (" + str(reason) + ")" if reason else ""))
        _gemini_cache["owner_used" if owner else "used"] = model
        return text
    raise RuntimeError(errors[-1] if errors else "مقدرتش أوصل لـ Gemini")


def _gemini_probe_call(key, model, prompt, max_tokens, json_mode):
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": max_tokens},
    }
    if json_mode:
        payload["generationConfig"]["responseMimeType"] = "application/json"
    req = urllib.request.Request(
        GEMINI_BASE + "/models/" + model + ":generateContent",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        return {"status": 200, "ok": True, "text": _gemini_text(data)[:120]}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "ok": False, "error": _gemini_error_detail(e)[:200]}
    except Exception as e:
        return {"status": 0, "ok": False, "error": str(e)[:200]}


def gemini_probe(extra=None):
    """تجربة حية لكل موديل متاح — للأدمن بس، وعمرها ما بترجع المفتاح."""
    key = env("GEMINI_API_KEY")
    if not key:
        return {"key": False, "results": []}
    listed = gemini_list_models()
    pinned = (env("GEMINI_MODEL") or "").strip()
    candidates = [pinned] if pinned else []
    candidates.extend(GEMINI_FALLBACKS)
    candidates.extend(sorted(listed, key=_rank_model))
    if extra:
        candidates = [c.strip() for c in extra.split(",") if c.strip()]
    candidates = list(dict.fromkeys([c for c in candidates if c]))[:12]
    results = []
    for model in candidates:
        row = {"model": model}
        plain = _gemini_probe_call(key, model, "قول تمام", 300, False)
        row.update(plain)
        if plain.get("ok"):
            # نفس وضع الشات الحقيقي: رد JSON
            js = _gemini_probe_call(
                key, model, 'رجّع JSON بالشكل ده بس: {"reply": "تمام"}', 512, True
            )
            row["json_status"] = js.get("status")
            row["json_ok"] = js.get("ok") and bool(js.get("text"))
            row["json_text"] = (js.get("text") or js.get("error") or "")[:120]
        results.append(row)
    ok = [r["model"] for r in results if r.get("ok")]
    return {
        "key": True,
        "pinned": pinned or None,
        "listed": listed,
        "results": results,
        "first_ok": ok[0] if ok else None,
        "ok_count": len(ok),
    }


def build_system(mode, facts, translate_to=None):
    system = mode_info(mode)["prompt"] + COMMON_RULES
    if facts:
        system += "\n\nحقائق محفوظة عن المستخدم:\n" + "\n".join("- " + f["fact"] for f in facts)
    if translate_to:
        system += "\n\nاكتب ردك كله باللغة " + translate_to + "، من غير أي شرح إضافي."
    else:
        system += ARTIFACT_RULES
    return system


def extract_json(raw):
    """يستخرج أول JSON object من نص الموديل."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except Exception:
        return None


FILE_ENTRY_RE = re.compile(
    r'\{\s*"path"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"content"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}',
    re.S,
)


def salvage_files(raw):
    """يستعيد أي ملف كامل من رد JSON اتقطع في النص."""
    out = []
    for m in FILE_ENTRY_RE.finditer(raw or ""):
        try:
            path = json.loads('"' + m.group(1) + '"')
            content = json.loads('"' + m.group(2) + '"')
        except Exception:
            continue
        if path and content:
            out.append({"path": path, "content": content})
    return out


def salvage_name(raw):
    m = re.search(r'"name"\s*:\s*"([^"]{1,60})"', raw or "")
    return m.group(1) if m else "مشروع جديد"


def parse_model_output(uid, raw, translate_to, source):
    """يفهم رد الموديل: نص عادي أو JSON فيه ملفات/رسمة/جدول."""
    if translate_to:
        return raw.strip(), None
    parsed = extract_json(raw)
    if not isinstance(parsed, dict):
        # الرد ممكن يكون JSON اتقطع قبل ما يقفل — نستعيد اللي كمل
        if '"path"' in (raw or "") and '"content"' in (raw or ""):
            files = salvage_files(raw)
            if files:
                meta = create_project(uid, salvage_name(raw), files, source)
                if meta:
                    note = (
                        "المشروع طويل شوية فاتقطع في النص، بس استعدت "
                        + str(len(meta["files"]))
                        + " ملف كامل: «"
                        + meta["name"]
                        + "». شوف صفحة المشاريع، ولو ناقص ملف قولي أعمله لوحده."
                    )
                    return note, meta
        return raw.strip(), None
    reply = str(parsed.get("reply") or "").strip()
    project = None
    spec = parsed.get("project")
    if isinstance(spec, dict) and (spec.get("files") or spec.get("dxf") or spec.get("sheet")):
        meta = project_from_spec(uid, spec, source)
        if meta:
            project = meta
            reply = (reply or "تم.") + "\n\n" + project_reply_text(meta, demo=False, with_code=False)
    return (reply or raw.strip()), project


def gemini_reply(uid, text, facts, mode, translate_to=None, image=None, hist=None, owner=False):
    system = build_system(mode, facts, translate_to)
    contents = []
    for m in (hist or [])[-8:]:
        if m["role"] in ("user", "assistant"):
            contents.append(
                {
                    "role": "user" if m["role"] == "user" else "model",
                    "parts": [{"text": str(m["content"])[:4000]}],
                }
            )
    parts = [{"text": text}]
    if image:
        parts.append({"inline_data": {"mime_type": image["mime"], "data": image["b64"]}})
    contents.append({"role": "user", "parts": parts})
    raw = gemini_generate(system, contents, json_mode=not translate_to, owner=owner)
    return parse_model_output(uid, raw, translate_to, "gemini")


def openai_reply(uid, text, facts, mode, translate_to=None, image=None, hist=None):
    key = env("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("no-key")
    system = build_system(mode, facts, translate_to)
    msgs = [{"role": "system", "content": system}]
    for m in (hist or [])[-8:]:
        if m["role"] in ("user", "assistant"):
            msgs.append({"role": m["role"], "content": str(m["content"])[:4000]})
    if image:
        msgs.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": text},
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:" + image["mime"] + ";base64," + image["b64"]},
                    },
                ],
            }
        )
    else:
        msgs.append({"role": "user", "content": text})

    payload = {"model": model_name(), "messages": msgs, "temperature": 0.6, "max_tokens": 3000}
    if not translate_to:
        payload["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            body = json.loads(e.read().decode("utf-8", "replace"))
            detail = str((body.get("error") or {}).get("message") or "")
        except Exception:
            detail = ""
        raise RuntimeError(("HTTP " + str(e.code) + " " + detail).strip()[:200])
    except Exception as e:
        raise RuntimeError(str(e)[:200])
    try:
        raw = data["choices"][0]["message"]["content"].strip()
    except Exception:
        raise RuntimeError("رد غير متوقع من OpenAI")
    return parse_model_output(uid, raw, translate_to, "openai")


def live_reply(uid, text, facts, translate_to=None, hist=None):
    """يستخدمها زرار الترجمة."""
    current = brain()
    if current == "gemini":
        return gemini_reply(uid, text, facts, "general", translate_to, None, hist)
    if current == "openai":
        return openai_reply(uid, text, facts, "general", translate_to, None, hist)
    raise RuntimeError("no-key")


IMAGE_HINT = (
    "مش قادر أشوف الصورة من غير مفتاح. الوضع التجريبي نص بس.\n"
    "حط مفتاح Gemini في ملف .env (فيه رصيد مجاني) وبعدها ارفع صورة الرسمة تاني، "
    "وأنا أقراها وأقول اللي فيها والمقاسات اللي تبان والملاحظات، وأقولك صريح اللي مش مقروء.\n"
    "خلي بالك: حتى بمفتاح، صورة الرسمة مش بديل عن ملف DXF أو مقاسات مكتوبة — الصورة مش مقياس."
)


def build_reply(uid, text, mode="general", translate_to=None, image=None, who="", owner=False):
    """يرجع (الرد، المشروع، رسالة الخطأ)."""
    facts = list_facts(uid)
    current = brain()
    if current != "demo":
        try:
            if current == "gemini":
                reply, project = gemini_reply(uid, text, facts, mode, translate_to, image, get_history(uid, 20), owner)
            else:
                reply, project = openai_reply(uid, text, facts, mode, translate_to, image, get_history(uid, 20))
            if mode != "general" and not translate_to:
                note = mode_limits(mode)
                if note not in reply:
                    reply = reply + "\n\n— " + note
            return reply, project, None
        except RuntimeError as e:
            label = "Gemini" if current == "gemini" else "OpenAI"
            reply, project = demo_reply(uid, text, facts, mode, who)
            if translate_to:
                reply = demo_translate(reply)
            low = str(e).lower()
            busy = any(x in low for x in ("503", "429", "overload", "high demand", "unavailable", "quota", "resource_exhausted"))
            if busy:
                warn = (
                    "خدمة " + label + " مشغولة دلوقتي (" + str(e) + ").\n"
                    "هرد عليك بالوضع التجريبي لحد ما الخدمة ترجع.\n\n"
                )
            else:
                warn = (
                    "مفتاح " + label + " مش شغال (" + str(e) + ").\n"
                    "هرد عليك بالوضع التجريبي لحد ما تظبط المفتاح في ملف .env.\n\n"
                )
            return warn + reply, project, str(e)

    if image:
        reply, project = demo_reply(uid, text or "شوف الصورة دي", facts, mode, who)
        return IMAGE_HINT, project, None

    reply, project = demo_reply(uid, text, facts, mode, who)
    if translate_to:
        reply = "ترجمة تجريبية تقريبية (من غير مفتاح):\n" + demo_translate(reply)
    elif mode != "general":
        reply = reply + "\n\n— " + mode_limits(mode)
    return reply, project, None

# =================================================================== الهيروغليفية
# صفحة قراءة النقوش: صورة نقش / صفحة PDF / نص ملصوق
# -> قراءة بالعلامات + ترنسليتريشن + تحليل نحوي + ترجمة عربية، وكل قراءة بتتحفظ للمستخدم.

HIERO_IMG_BYTES = 8 * 1024 * 1024
HIERO_PDF_BYTES = 20 * 1024 * 1024
HIERO_MAX_TEXT = 6000
HIERO_PDF_MAX_PAGES = 4
HIERO_DAILY_LIMIT = max(1, _int_env("HIERO_DAILY_LIMIT", 25))
HIERO_DIR = Path(os.environ.get("SAEED_HIERO") or (BASE_DIR / "hiero_jobs"))
HIERO_IMG_MIMES = ("image/png", "image/jpeg", "image/webp", "image/gif")
# موديلات القراءة: بنبدأ بالأقوى في الصور. الموديلات lite بتقرا النقوش وحش، فمش بنستخدمها هنا.
HIERO_MODELS = [
    "gemini-flash-latest",
    "gemini-2.5-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
    # آخر حل: موديل خفيف. القراءة بتبقى أضعف، وبنقولها للمستخدم صريحة تحت النتيجة.
    "gemini-flash-lite-latest",
]


def hiero_models(owner=False):
    """موديل المالك القوي الأول، وبعده موديلات القراءة. موديل الموقع lite مش داخل هنا
    عن قصد: بيقرا النقوش غلط، وأحسن نرجّع «مشغول» من إننا نطلع قراءة مغلوطة."""
    names = []
    if owner and OWNER_GEMINI_MODEL:
        names.append(OWNER_GEMINI_MODEL)
    names.extend(HIERO_MODELS)
    return list(dict.fromkeys([n for n in names if n]))[:5]


def hiero_schema():
    """جداول الصفحة. نفس الشكل على SQLite و Postgres."""
    id_col = "SERIAL PRIMARY KEY" if USING_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"
    return [
        "CREATE TABLE IF NOT EXISTS hiero_jobs ("
        "id " + id_col + ", "
        "user_id INTEGER NOT NULL, "
        "created_at TEXT NOT NULL, "
        "kind TEXT NOT NULL, "
        "title TEXT, "
        "source_text TEXT, "
        "image_path TEXT, "
        "image_mime TEXT, "
        "result TEXT NOT NULL, "
        "model TEXT, "
        "parent_id INTEGER)",
        "CREATE INDEX IF NOT EXISTS idx_hiero_user ON hiero_jobs (user_id, id)",
    ]


HIERO_SYSTEM = (
    "أنت عالم مصريات متخصص في اللغة المصرية القديمة، وبالأخص المصرية الوسطى (Middle Egyptian)، "
    "وتراجع نقوشاً من مقابر ومعابد ولوحات حجرية وبرديات وتقرأها لطلبة."
    "\n\nقواعد القراءة:"
    "\n١) اقرأ العلامات بترتيبها المحفور فعلاً. في الأعمدة: من أعلى إلى أسفل. وفي السطور: من الجهة "
    "التي تتجه إليها وجوه العلامات؛ إن كانت الوجوه تتجه يميناً فاقرأ من اليمين إلى اليسار، وإن كانت "
    "تتجه يساراً فاقرأ من اليسار إلى اليمين. اكتب اتجاه القراءة الذي وجدته في خانة direction."
    "\n٢) لا تخترع علامات ولا تخمّن. أي علامة غير ظاهرة اكتب مكانها في خانة sign: «غير واضح»، واترك "
    "ترنسليتريشنها فارغاً، واذكرها في قسم غير الواضح في التحليل وفي confidence. لا تُكمل الجملة "
    "على أساس أن العلامة معروفة."
    "\n٣) أي قراءة غير مؤكدة أضف بعدها (؟) في الترنسليتريشن."
    "\n٣-ب) اقرأ بالتفصيل الكامل: أول ثلاثة أعمدة (أو أول ثلاثة سطور) علامةً علامة. إن كان النص "
    "أطول فاذكر في reading أنك وقفت عند العمود/السطر الثالث، ولا تحاول تغطية النص كله بقراءة "
    "سطحية. في signs اكتب صفاً لكل علامة تقرأها فعلاً (العمود اللي فيه عشرون علامة يحتاج عشرين "
    "صفاً)، والترنسليتريشن يغطي كل ما قرأته لا كلمة واحدة. الأجزاء المهترئة أو الصغيرة اكتبها "
    "«غير مقروء» بدل ما تسيبها."
    "\n٤) اكتب كود جاردنر (Gardiner sign list) للعلامة التي أنت متأكد منها تحديداً، مثل G17 أو D4 "
    "أو X1 أو O49 أو A1. إن لم تكن متأكداً من الكود فاترك الخانة فارغة بدل اختراع كود."
    "\n٥) الترنسليتريشن بالعرف المصرياتي القياسي وبالحروف الآتية فقط: ꜣ ꜥ j y w b p f m n r h ḥ "
    "ḫ ẖ s š q k g t ṯ d ḏ. استخدم = في الأفعال (sḏm=f)، و- في الضمائر اللاحقة (sḏm.n=f، pr=f، "
    "n=f)، ونقطة بين الكلمات في القراءة الحرفية (ḥtp-dj-nswt)."
    "\n٦) إن كان المدخل ليس هيروغليفياً (ترنسليتريشن لاتيني، أو نص عربي، أو نص إنجليزي) فلا تخترع "
    "علامات إطلاقاً: حدد نوعه في detected، وأكمل التحليل والترجمة على أساس النص المعطى."
    "\n٧) الترجمة عربية بجُمل كاملة، مش كلمة بكلمة ومش حرف بحرف. اقرأ الجملة المصرية كوحدة واحدة "
    "(الفعل والفاعل والمفعول والظروف والأدوات) واكتب معناها في جملة عربية واحدة كاملة ومفهومة. "
    "ممنوع تترجم علامة لوحدها أو كلمة لوحدها، وممنوع تسيب الجملة مقطّعة على شكل كلمات متجاورة. "
    "الجملة الطويلة قسّمها جملتين عربيتين كاملتين، والقصيرة سيبها جملة واحدة. أسماء الملوك والآلهة "
    "بالعربية وبين قوسين بالحروف اللاتينية."
    "\n٨) التحليل النحوي لكل جملة أو وحدة: اذكر المبتدأ والخبر، والفاعل، وصيغة الفعل (sḏm=f، "
    "sḏm.n=f، sḏm.t=f، sḏm.ty=fy، اسم الفاعل، المصدر، الأمر)، والأدوات (jw، mk، wn، nn، nfr sw)، "
    "وحروف الجر (m، n، r، ḥr، ẖr، jm، jr، m-ꜥ)، والضمائر اللاحقة (-j، -k، -t، -f، -s، -n، -ṯn، "
    "-sn) والمستقلة (jnk، ntk، sw، ntsn)، وأي إشارة (pw، pn، tn). وملاحظة قصيرة لكل سطر."
    "\n٩) الصدق أهم من الكمال: إن كان النقش مهترئاً أو الصورة غير واضحة فقل ذلك في confidence، وحدد "
    "ما هو واضح وما هو غير واضح. لا تدّعِ اليقين وأنت غير متيقن."
    "\n\nردّك JSON فقط، بلا أي كلام خارجه، وبالمفاتيح الآتية بالضبط:"
    '\n{"detected": "هيروغليفي" أو "ترنسليتريشن" أو "عربي" أو "إنجليزي" أو "مختلط" أو "غير مقروء"،'
    '\n "direction": "اتجاه القراءة الذي وجدته"،'
    '\n "reading": "وصف قصير بالعربية: كم عموداً/سطراً، واسم النص إن كان معروفاً"،'
    '\n "signs": [{"sign": "العلامة بخط الهيروغليفية إن أمكن أو وصفها بالعربية"، '
    '"code": "كود جاردنر أو فارغ"، "translit": "القراءة الصوتية"، "meaning": "المعنى بالعربية"}],'
    '\n "transliteration": "الترنسليتريشن الكامل بالحروف القياسية"،'
    '\n "analysis": [{"clause": "الجزء من النص"، "elements": "العناصر النحوية"، "note": "ملاحظة قصيرة"}],'
    '\n "translation_full": "الترجمة الكاملة للنص كلام عربي متصل، جُمل كاملة، مش ترجمة علامة بعلامة"،'
    '\n "translation": ["جملة عربية كاملة", "جملة عربية كاملة"],'
    '\n "confidence": {"level": "عالي" أو "متوسط" أو "منخفض"، "clear": "ما هو واضح"، '
    '"uncertain": "ما هو غير واضح"}}'
    "\nكل المفاتيح موجودة دائماً. إن لم توجد علامات (نص لاتيني أو عربي) فاجعل signs مصفوفة فارغة. "
    "translation مصفوفة جمل عربية كاملة (واحدة لكل جملة مصرية)، و translation_full نفس الترجمة "
    "كلام متصل. لا تكتب شيئاً قبل الـ JSON ولا بعده."
)

HIERO_IMAGE_PROMPT = (
    "هذه صورة نقش هيروغليفي (جدار أو لوحة أو بردية أو صفحة كتاب). اقرأها كلها بالترتيب المحفور، "
    "وطبّق التعليمات بالضبط. إن كانت الصورة تحتوي أكثر من عمود فاقرأ الأعمدة واحداً بعد الآخر من "
    "الجهة التي تبدأ منها. إن كانت الصورة غير واضحة أو فيها جزء مقطوع فقل ذلك في confidence ولا "
    "تُكمل بالتخمين."
)

HIERO_TEXT_PROMPT = (
    "هذا نص كتبه المستخدم بنفسه: قد يكون ترنسليتريشن هيروغليفي، أو نصاً عربياً/إنجليزياً يريد "
    "ترجمته أو تحليله. حدد نوعه، ثم أنجز التحليل والترجمة وفق التعليمات."
)

HIERO_FIX_PROMPT = (
    "صحّح المستخدم الترنسليتريشن الذي أخرجته، والنص المصحح هو المعطى أدناه. اعتبر النص المصحح هو "
    "الصحيح، وابنِ عليه التحليل النحوي والترجمة العربية من جديد. إن غيّر التصحيح قراءة علامة، "
    "فاجعل signs متوافقة مع النص المصحح."
)


HIERO_TRANSCRIBE_SYSTEM = (
    "أنت عالم مصريات بتنقل نقشاً هيروغليفياً نصاً. المهمة دي نقل فقط: ممنوع تترجم، وممنوع تحلل النحو."
    "\n\nقواعد النقل:"
    "\n١) اقرأ العلامات بترتيبها المحفور فعلاً. في الأعمدة: من أعلى إلى أسفل. وفي السطور: من الجهة "
    "التي تتجه إليها وجوه العلامات؛ إن كانت الوجوه تتجه يميناً فاقرأ من اليمين إلى اليسار، وإن كانت "
    "تتجه يساراً فاقرأ من اليسار إلى اليمين. اكتب اتجاه القراءة في direction."
    "\n٢) اقرأ النص كله، مش جزء منه. كل الأعمدة أو السطور الظاهرة في الصورة تدخل في الترنسليتريشن. "
    "ممنوع تتوقف عند أول ثلاثة أعمدة أو أول ثلاثة سطور. إن كان النقش أطول من إنك تنقله كله في رد "
    "واحد، انقل اللي قدرت عليه بالترتيب من البداية، واكتب في coverage بالظبط فين وقفت "
    "(مثال: «نقلت الأعمدة ١ إلى ٦ من ١٢»)."
    "\n٣) لا تخترع علامة ولا تخمّن. العلامة غير الظاهرة اكتب مكانها في sign: «غير واضح»، واترك "
    "translit فاضي، وحطها في unclear. لا تُكمل كلمة على أساس إن العلامة معروفة."
    "\n٤) في signs اكتب صفاً لكل علامة تنقلها فعلاً (العمود اللي فيه عشرون علامة يحتاج عشرين صفاً)."
    "\n٥) كود جاردنر (Gardiner) للعلامة اللي أنت متأكد منها فقط، مثل G17 أو D4 أو X1 أو O49. "
    "غير المتأكد تسيبه فاضي بدل ما تخترع كود."
    "\n٦) الترنسليتريشن بالعرف المصرياتي القياسي وبالحروف الآتية فقط: ꜣ ꜥ j y w b p f m n r h ḥ "
    "ḫ ẖ s š q k g t ṯ d ḏ. استخدم = في الأفعال (sḏm=f)، و- في الضمائر اللاحقة (sḏm.n=f، pr=f)، "
    "ونقطة بين الكلمات (ḥtp-dj-nswt). والقراءة غير المؤكدة بعدها (؟)."
    "\n٧) إن كان المدخل ليس صورة نقش (ترنسليتريشن أو نص عربي/إنجليزي) فاكتب detected المناسب "
    "وسيب signs فاضية، والنص نفسه هو الترنسليتريشن."
    "\n\nردّك JSON فقط، بالمفاتيح الآتية بالضبط:"
    '\n{"detected": "هيروغليفي" أو "ترنسليتريشن" أو "عربي" أو "إنجليزي" أو "مختلط" أو "غير مقروء"،'
    '\n "direction": "اتجاه القراءة"،'
    '\n "reading": "وصف قصير: كم عموداً/سطراً، واسم النص إن كان معروفاً"،'
    '\n "coverage": "النص كله" أو "نقلت الأعمدة ١ إلى ٦ من ١٢"،'
    '\n "signs": [{"sign": "العلامة أو وصفها", "code": "كود جاردنر أو فارغ"، '
    '"translit": "القراءة الصوتية"، "meaning": "المعنى بالعربية"}],'
    '\n "transliteration": "الترنسليتريشن الكامل"،'
    '\n "unclear": ["العلامات أو الأجزاء غير الواضحة"]}'
    "\nكل المفاتيح موجودة دائماً. ممنوع أي كلام قبل الـ JSON أو بعده."
)

HIERO_TRANSLATE_SYSTEM = (
    "أنت عالم مصريات متخصص في المصرية الوسطى، ومهمتك في الخطوة دي حاجتين بس: تحليل نحوي، وترجمة "
    "عربية سليمة للنص المصري اللي جالك كترنسليتريشن."
    "\n\nالتحليل النحوي:"
    "\n١) قسّم النص إلى جمل أو وحدات معنى كاملة (مش كلمة كلمة)."
    "\n٢) لكل جملة اذكر: الفاعل والمفعول، وصيغة الفعل (sḏm=f، sḏm.n=f، sḏm.t=f، sḏm.ty=fy، اسم "
    "الفاعل، المصدر، الأمر)، والأدوات (jw، mk، wn، nn، nfr sw)، وحروف الجر (m، n، r، ḥr، ẖr، jm، "
    "jr، m-ꜥ)، والضمائر اللاحقة (-j، -k، -t، -f، -s، -n، -ṯn، -sn) والمستقلة (jnk، ntk، sw، ntsn)، "
    "وأي إشارة (pw، pn، tn)."
    "\n\nالترجمة — دي أهم حاجة:"
    "\n٣) ترجم كل جملة مصرية إلى جملة عربية كاملة واحدة مفهومة. اقرأ الجملة المصرية كوحدة واحدة "
    "وارتّب المعنى حسب نحو العربية (فعل وفاعل ومفعول وظروف)، مش حسب ترتيب كلمات النص المصري."
    "\n٤) ممنوع الترجمة الحرفية كلمة بكلمة، وممنوع ترجمة علامة لوحدها، وممنوع تسيب كلمات متجاورة "
    "من غير ربط. لو الترجمة الحرفية هتطلع ركيكة، اكتب المعنى الصح بعربي سليم."
    "\n٥) ترجم النص كله من أوله لآخره. ممنوع تسقط جملة أو جزء. أي جزء غير مفهوم اكتب مكانه "
    "[غير واضح] جوه الترجمة بدل ما تسيبه أو تخترعه."
    "\n٦) أسماء الملوك والآلهة والأماكن بالعربية وبين قوسين بالحروف اللاتينية، وأسماء القرابين "
    "بعربي واضح (خبز، جعة، ثور، طيور، كتان، مرمر)."
    "\n٧) الصدق أهم من الكمال: إن كان في النص علامات ناقصة أو غير واضحة قلها في confidence."
    "\n\nردّك JSON فقط، بالمفاتيح الآتية بالضبط:"
    '\n{"analysis": [{"clause": "الجزء من النص", "elements": "العناصر النحوية", '
    '"note": "ملاحظة قصيرة"}],'
    '\n "translation": ["جملة عربية كاملة", "جملة عربية كاملة"],'
    '\n "translation_full": "الترجمة الكاملة كلام عربي متصل، جُمل كاملة، مش كلمة بكلمة"،'
    '\n "confidence": {"level": "عالي" أو "متوسط" أو "منخفض"، "clear": "ما هو واضح"، '
    '"uncertain": "ما هو غير واضح"}}'
    "\nعدد عناصر translation يساوي عدد الجمل في analysis بالظبط. ممنوع أي كلام قبل الـ JSON أو بعده."
)


HIERO_GROQ_MODEL = "qwen/qwen3.8-27b"
HIERO_GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


def hiero_groq_key():
    """مفتاح Groq بتاع قارئ الهيروغليفية بس. باقي الموقع على Gemini."""
    return (env("HIERO_GROQ_API_KEY") or "").strip()


def hiero_groq_generate(system, prompt, images=None, max_tokens=4096):
    """نداء Groq (متوافق مع OpenAI). بيرجع النص أو يرمي RuntimeError فيها كود الخطأ."""
    key = hiero_groq_key()
    if not key:
        raise RuntimeError("no-key")
    content = [{"type": "text", "text": prompt}]
    for img in (images or [])[:3]:
        content.append({"type": "image_url",
                        "image_url": {"url": "data:" + img["mime"] + ";base64," + img["b64"]}})
    payload = {
        "model": env("HIERO_GROQ_MODEL") or HIERO_GROQ_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        "temperature": 0.15,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    last = ""
    for attempt in range(3):
        req = urllib.request.Request(
            HIERO_GROQ_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + key,
                     "User-Agent": "saeed-ai/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
            if not text:
                raise RuntimeError("رد فاضي من Groq")
            return text
        except urllib.error.HTTPError as e:
            try:
                detail = e.read().decode("utf-8", "replace")[:160]
            except Exception:
                detail = ""
            last = "Groq HTTP " + str(e.code) + " " + detail
            if e.code == 429 and attempt < 2:
                try:
                    wait = float(e.headers.get("retry-after") or 0)
                except Exception:
                    wait = 0
                time.sleep(min(max(wait, 8.0), 30.0))
                continue
            raise RuntimeError(last)
        except RuntimeError:
            raise
        except Exception as e:
            last = "Groq " + str(e)[:160]
            if attempt < 2:
                time.sleep(3)
                continue
            raise RuntimeError(last)
    raise RuntimeError(last or "Groq فشل")


_hiero_local = threading.local()


def hiero_note_used(label):
    """بنسجّل الموديل اللي قرا فعلاً في الثريد ده، عشان الليبل يطلع صح."""
    used = getattr(_hiero_local, "used", None)
    if used is not None and label not in used:
        used.append(label)


def hiero_gemini_json(system, prompt, owner, max_tokens, images):
    parts = [{"text": prompt}]
    for img in images or []:
        parts.append({"inline_data": {"mime_type": img["mime"], "data": img["b64"]}})
    last = None
    for attempt in range(2):
        ask = prompt if attempt == 0 else (
            prompt + "\n\n(الرد اللي فات كان ناقص أو مش JSON. اكتب JSON كامل ومختصر: "
            "أقصى ٤٠ صفاً في signs و٢٠ جملة، من غير أي شرح خارجه.)"
        )
        use_parts = [{"text": ask}] + parts[1:]
        raw = gemini_generate(
            system,
            [{"role": "user", "parts": use_parts}],
            json_mode=True,
            owner=owner,
            temperature=0.15,
            max_tokens=max_tokens,
            models=hiero_models(owner),
        )
        data = extract_json(raw)
        if isinstance(data, dict) and data:
            hiero_note_used("Gemini · " + str(gemini_model_label(owner)))
            return data
        last = raw
    raise RuntimeError("رد الموديل مش JSON كامل" + (": " + str(last)[:120] if last else ""))


def hiero_groq_json(system, prompt, max_tokens, images):
    last = None
    for attempt in range(2):
        ask = prompt if attempt == 0 else (
            prompt + "\n\n(الرد اللي فات كان ناقص أو مش JSON. اكتب JSON كامل ومختصر.)"
        )
        raw = hiero_groq_generate(system, ask, images=images, max_tokens=min(max_tokens, 4096))
        data = extract_json(raw)
        if isinstance(data, dict) and data:
            hiero_note_used("Groq · " + (env("HIERO_GROQ_MODEL") or HIERO_GROQ_MODEL))
            return data
        last = raw
    raise RuntimeError("رد الموديل مش JSON كامل" + (": " + str(last)[:120] if last else ""))


def hiero_json_call(system, prompt, owner=False, max_tokens=8192, images=None):
    """نداء موديل بيرجع dict. Gemini الأول، ولو مشغول أو فشل بنكمل على Groq (لو المفتاح موجود)."""
    gemini_error = None
    if env("GEMINI_API_KEY") or not hiero_groq_key():
        try:
            return hiero_gemini_json(system, prompt, owner, max_tokens, images)
        except RuntimeError as e:
            gemini_error = e
            if not hiero_groq_key():
                raise
    return hiero_groq_json(system, prompt, max_tokens, images) if gemini_error is None else \
        _hiero_groq_after(gemini_error, system, prompt, max_tokens, images)


def _hiero_groq_after(gemini_error, system, prompt, max_tokens, images):
    try:
        return hiero_groq_json(system, prompt, max_tokens, images)
    except RuntimeError:
        raise gemini_error


def hiero_transcribe(image, owner=False, page_label=""):
    """الخطوة ١: نقل النقش نصاً فقط (علامات + ترنسليتريشن)."""
    prompt = HIERO_IMAGE_PROMPT
    if page_label:
        prompt += "\n(الصفحة " + page_label + " من الملف.)"
    data = hiero_json_call(HIERO_TRANSCRIBE_SYSTEM, prompt, owner=owner,
                           max_tokens=8192, images=[image])
    return {
        "detected": str(data.get("detected") or "").strip()[:60],
        "direction": str(data.get("direction") or "").strip()[:160],
        "reading": str(data.get("reading") or "").strip()[:2000],
        "coverage": str(data.get("coverage") or "").strip()[:300],
        "transliteration": str(data.get("transliteration") or "").strip()[:8000],
        "signs": (hiero_clean({"signs": data.get("signs") or []}) or {}).get("signs") or [],
        "unclear": [str(x).strip()[:200] for x in (data.get("unclear") or []) if str(x).strip()][:40],
    }


def hiero_translate(translit, owner=False):
    """الخطوة ٢: تحليل نحوي + ترجمة عربية جُمل كاملة من الترنسليتريشن."""
    prompt = "النص المصري (ترنسليتريشن):\n" + translit
    data = hiero_json_call(HIERO_TRANSLATE_SYSTEM, prompt, owner=owner, max_tokens=8192)
    return hiero_clean(data) or {}


def hiero_clean(parsed):
    """شكل موحّد لرد الموديل، عشان الصفحة ما تقعش لو مفتاح ناقص."""
    if not isinstance(parsed, dict):
        return None
    out = {}
    out["detected"] = str(parsed.get("detected") or "").strip()[:60]
    out["direction"] = str(parsed.get("direction") or "").strip()[:160]
    out["reading"] = str(parsed.get("reading") or "").strip()[:4000]
    out["coverage"] = str(parsed.get("coverage") or "").strip()[:300]
    out["transliteration"] = str(parsed.get("transliteration") or "").strip()[:8000]
    signs = []
    for s in (parsed.get("signs") or [])[:400]:
        if isinstance(s, dict):
            signs.append(
                {
                    "sign": str(s.get("sign") or "").strip()[:40],
                    "code": str(s.get("code") or "").strip()[:24],
                    "translit": str(s.get("translit") or "").strip()[:80],
                    "meaning": str(s.get("meaning") or "").strip()[:200],
                }
            )
        elif isinstance(s, str) and s.strip():
            signs.append({"sign": s.strip()[:40], "code": "", "translit": "", "meaning": ""})
    out["signs"] = signs
    analysis = []
    for a in (parsed.get("analysis") or [])[:80]:
        if isinstance(a, dict):
            analysis.append(
                {
                    "clause": str(a.get("clause") or "").strip()[:600],
                    "elements": str(a.get("elements") or "").strip()[:1200],
                    "note": str(a.get("note") or "").strip()[:800],
                }
            )
        elif isinstance(a, str) and a.strip():
            analysis.append({"clause": "", "elements": a.strip()[:1200], "note": ""})
    out["analysis"] = analysis
    tr = parsed.get("translation")
    if isinstance(tr, str):
        tr = [tr]
    out["translation"] = [str(x).strip()[:2000] for x in (tr or []) if str(x).strip()][:80]
    out["translation_full"] = str(parsed.get("translation_full") or "").strip()[:6000]
    if not out["translation_full"] and out["translation"]:
        out["translation_full"] = " ".join(out["translation"])
    conf = parsed.get("confidence") or {}
    if isinstance(conf, str):
        conf = {"level": "", "clear": conf, "uncertain": ""}
    if not isinstance(conf, dict):
        conf = {}
    out["confidence"] = {
        "level": str(conf.get("level") or "").strip()[:40],
        "clear": str(conf.get("clear") or "").strip()[:2000],
        "uncertain": str(conf.get("uncertain") or "").strip()[:2000],
    }
    out["read_error"] = str(parsed.get("read_error") or "").strip()[:300]
    out["translate_error"] = str(parsed.get("translate_error") or "").strip()[:300]
    if not out["translation"] and not out["transliteration"] and not out["signs"]:
        return None
    return out


def hiero_demo_result(text=""):
    """نتيجة شكلية للنسخة اللي من غير مفتاح، عشان الصفحة تتجرب محليًا. مكتوب عليها تجريبي."""
    return {
        "detected": "تجريبي",
        "direction": "من فوق لتحت، من اليمين للشمال",
        "reading": "دي قراءة تجريبية عشان تشوف شكل الصفحة (٣ أعمدة، صيغة القربان). "
        "القراءة الحقيقية بتحتاج مفتاح Gemini على النسخة المستضافة.",
        "signs": [
            {"sign": "𓎛", "code": "V28", "translit": "ḥtp", "meaning": "قربان / رضا"},
            {"sign": "𓂋", "code": "D21", "translit": "dj", "meaning": "يعطي"},
            {"sign": "𓇓", "code": "M23", "translit": "nswt", "meaning": "ملك"},
            {"sign": "𓂀", "code": "D4", "translit": "ḥr", "meaning": "وجه / حورس"},
            {"sign": "𓏏", "code": "X1", "translit": "t", "meaning": "خبز (مؤنث)"},
        ],
        "transliteration": "ḥtp-dj-nswt ḥr jnpw nb tꜣ-ḏsr",
        "analysis": [
            {
                "clause": "ḥtp-dj-nswt",
                "elements": "تركيب: ḥtp (قربان) + dj (يعطي) + nswt (الملك) — صيغة القربان المعتادة",
                "note": "الصيغة تبدأ بغير فعل صريح، ومعناها «قربان يمنحه الملك».",
            },
            {
                "clause": "ḥr jnpw nb tꜣ-ḏsr",
                "elements": "ḥr: حرف جر (على) + jnpw: أنوبيس + nb: سيد + tꜣ-ḏsr: الأرض المقدسة",
                "note": "جملة وصفية للمعبود الذي يُقدَّم له القربان.",
            },
        ],
        "translation_full": "قربان يمنحه الملك لحورس، سيد الأرض المقدسة. "
        "(نسخة تجريبية — لا يوجد مفتاح موديل مسجّل، فالنص ده مش قراءة حقيقية للنقش.)",
        "translation": [
            "قربان يمنحه الملك (لـ) حورس، سيد الأرض المقدسة.",
            "(نسخة تجريبية — لا يوجد مفتاح موديل مسجّل، فالنص ده مش قراءة حقيقية للنقش.)",
        ],
        "confidence": {
            "level": "منخفض",
            "clear": "شكل الصفحة والبيانات كلها ظاهرة.",
            "uncertain": "مفيش قراءة حقيقية في الوضع التجريبي.",
        },
    }


def hiero_error_text(exc):
    """رسالة عربية مفهومة لأي فشل من الموديل أو الملف."""
    low = str(exc or "").lower()
    if "pdf-needs-host" in low:
        return (
            "قراءة ملفات PDF محتاجة النسخة المستضافة (مكتبة pypdfium2 مش متسطّبة هنا). "
            "حوّل الصفحة لصورة وارفعها، أو جرّب على الموقع المنشور."
        )
    if "no-key" in low or "مفتاح" in low:
        return "القراءة الحقيقية محتاجة مفتاح موديل. حط HIERO_GROQ_API_KEY أو GEMINI_API_KEY في الإعدادات وجرّب تاني."
    if any(
        x in low
        for x in ("503", "429", "overload", "high demand", "unavailable", "quota",
                  "resource_exhausted", "timeout", "timed out")
    ):
        return "خدمة القراءة مشغولة دلوقتي. استنى دقيقة وجرّب تاني."
    return "مش قادر أقرا المدخل دلوقتي: " + str(exc)[:200]


def _png_chunk(tag, data):
    import struct
    import zlib

    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _png_encode(rows, width, height, channels):
    """PNG من صفوف RGB/RGBA جاهزة، من غير أي مكتبة برّه بايثون."""
    import struct
    import zlib

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6 if channels == 4 else 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + _png_chunk(b"IEND", b"")
    )


def _png_from_rgb(raw, width, height, stride, channels):
    """بنحوّل بافر pdfium لـ PNG، مع سطر فلتر (0) قبل كل صف."""
    out = bytearray()
    need = width * channels
    for y in range(height):
        start = y * stride
        row = raw[start:start + need]
        if len(row) < need:
            row = row + b"\x00" * (need - len(row))
        out.append(0)
        out += row
    return _png_encode(out, width, height, channels)


HIERO_PDF_MAX_SIDE = 2400.0
HIERO_PDF_MAX_PIXELS = 4500000.0


def hiero_pdf_total(raw):
    """عدد صفحات الـ PDF من غير ما نرندر أي صفحة."""
    try:
        import pypdfium2 as pdfium
    except Exception:
        raise RuntimeError("pdf-needs-host")
    doc = pdfium.PdfDocument(raw)
    try:
        return len(doc)
    finally:
        try:
            doc.close()
        except Exception:
            pass


def hiero_pdf_render(raw, page=1, scale=2.2):
    """صفحة من الـ PDF -> (PNG، عدد الصفحات، رقم الصفحة). pypdfium2 بيتحمّل هنا بس."""
    try:
        import pypdfium2 as pdfium
    except Exception:
        raise RuntimeError("pdf-needs-host")
    doc = pdfium.PdfDocument(raw)
    total = len(doc)
    if total < 1:
        raise RuntimeError("الـ PDF مفيهوش صفحات")
    page = max(1, min(int(page or 1), total))
    target = doc[page - 1]
    # خلفية بيضا + ترتيب RGB، عشان النص الأسود يبان حتى لو الصفحة شفافة
    # سقف للحجم: صفحة كبيرة جداً (لوحة ٣٨٤٠×٥٢٦٠) كانت بتطلع صورة ١٠٠ ميجا وتوقّع السيرفر من الذاكرة
    try:
        pw, ph = target.get_size()
        scale = min(float(scale), HIERO_PDF_MAX_SIDE / max(pw, ph, 1.0),
                    (HIERO_PDF_MAX_PIXELS / max(pw * ph, 1.0)) ** 0.5)
    except Exception:
        scale = min(float(scale), 1.5)
    bitmap = target.render(scale=scale, fill_color=(255, 255, 255, 255), rev_byteorder=True)
    width = int(bitmap.width)
    height = int(bitmap.height)
    stride = int(getattr(bitmap, "stride", width * 3))
    fmt = int(getattr(bitmap, "format", 2))
    channels = 4 if fmt in (3, 4) else 3
    png = _png_from_rgb(bytes(bitmap.buffer), width, height, stride, channels)
    for obj in (target, doc):
        try:
            obj.close()
        except Exception:
            pass
    return png, total, page


def hiero_pages_arg(value, total):
    """«1-3» أو «2» أو «1,4» -> لستة أرقام صفحات جوه الملف."""
    txt = str(value or "").strip()
    if not txt:
        return [1]
    pages = []
    for piece in txt.replace(" ", "").split(","):
        if not piece:
            continue
        if "-" in piece:
            a, _, b = piece.partition("-")
            try:
                a, b = int(a), int(b)
            except ValueError:
                continue
            if a > b:
                a, b = b, a
            pages.extend(range(a, b + 1))
        else:
            try:
                pages.append(int(piece))
            except ValueError:
                continue
    pages = [p for p in pages if 1 <= p <= max(1, total)]
    seen = []
    for p in pages:
        if p not in seen:
            seen.append(p)
    return (seen or [1])[:HIERO_PDF_MAX_PAGES]


def hiero_read(user, kind, image=None, images=None, text=None, owner=False):
    """(نتيجة منظّمة، رسالة خطأ عربية).

    الخطوة ١ نقل النقش (علامات + ترنسليتريشن)، والخطوة ٢ تحليل نحوي وترجمة عربية جُمل كاملة.
    الفصل ده بيخلي الموديل يركز في كل خطوة، وبيمنع إن الرد يتقطع فيقص كلام.
    """
    if brain() == "demo":
        return hiero_demo_result(text or ""), None
    if brain() != "gemini":
        return None, "قراءة الهيروغليفية محتاجة مفتاح Gemini على النسخة المستضافة."

    shots = list(images or ([] if not image else [image]))
    try:
        # --- نص ملصوق: عربي/إنجليزي -> خطوة واحدة (تحليل + ترجمة) زي الأول
        if not shots:
            prompt = HIERO_FIX_PROMPT + "\n\nالنص المصحح:\n" + (text or "") \
                if kind == "correction" else HIERO_TEXT_PROMPT + "\n\nالنص:\n" + (text or "")
            data = hiero_json_call(HIERO_SYSTEM, prompt, owner=owner, max_tokens=16384)
            parsed = hiero_clean(data)
            if not parsed:
                return None, "رد الموديل مش مفهوم. جرّب تاني أو قرّب الصورة من النقش."
            return parsed, None

        # --- صورة أو صفحات PDF: خطوة نقل لكل صفحة، وبعدها ترجمة واحدة للنص كله
        pages = []
        read_error = ""
        for idx, shot in enumerate(shots):
            label = str(shot.get("page") or (idx + 1))
            try:
                pages.append(hiero_transcribe(shot, owner=owner, page_label=label))
            except RuntimeError as e:
                read_error = hiero_error_text(e)
                break
        if not pages:
            return None, read_error or "مقدرتش أنقل النقش. جرّب صورة أوضح."

        translit_parts = []
        for idx, pg in enumerate(pages):
            body = pg.get("transliteration") or ""
            if len(pages) > 1:
                translit_parts.append("— صفحة " + str(shots[idx].get("page") or idx + 1) + " —\n" + body)
            else:
                translit_parts.append(body)
        translit = "\n".join(x for x in translit_parts if x.strip()).strip()
        if not translit:
            return None, read_error or "الموديل مقدرش ينقل علامات من المدخل ده. جرّب صورة أوضح أو قرّب من النقش."

        translate_error = ""
        try:
            translated = hiero_translate(translit, owner=owner)
        except RuntimeError as e:
            translated, translate_error = {}, hiero_error_text(e)

        signs = []
        for pg in pages:
            signs.extend(pg.get("signs") or [])
        unclear = []
        for pg in pages:
            unclear.extend(pg.get("unclear") or [])
        conf = translated.get("confidence") or {}
        if unclear:
            extra = " · ".join(unclear[:8])
            conf["uncertain"] = (conf.get("uncertain") or "")
            conf["uncertain"] = (conf["uncertain"] + (" | " if conf["uncertain"] else "")
                                 + "علامات غير واضحة: " + extra)[:2000]
        conf.setdefault("level", "")

        readings = []
        for idx, pg in enumerate(pages):
            name = ("صفحة " + str(shots[idx].get("page") or idx + 1) + ": ") if len(pages) > 1 else ""
            piece = name + (pg.get("reading") or "")
            if pg.get("coverage") and pg.get("coverage") not in ("النص كله", "كل النص"):
                piece += " (نقل: " + pg["coverage"] + ")"
            if piece.strip():
                readings.append(piece.strip())

        result = {
            "detected": next((pg.get("detected") for pg in pages if pg.get("detected")), ""),
            "direction": " / ".join(dict.fromkeys([pg.get("direction") for pg in pages if pg.get("direction")]))[:160],
            "reading": " | ".join(readings)[:4000],
            "coverage": " / ".join([pg.get("coverage") for pg in pages if pg.get("coverage")])[:400],
            "signs": signs[:400],
            "transliteration": translit[:8000],
            "analysis": translated.get("analysis") or [],
            "translation": translated.get("translation") or [],
            "translation_full": translated.get("translation_full") or "",
            "confidence": conf,
        }
        if read_error:
            result["read_error"] = read_error
        if translate_error:
            result["translate_error"] = translate_error
        cleaned = hiero_clean(result)
        if not cleaned:
            return None, translate_error or "رد الموديل مش مفهوم. جرّب تاني."
        cleaned["read_error"] = result.get("read_error") or ""
        cleaned["translate_error"] = result.get("translate_error") or ""
        return cleaned, None
    except RuntimeError as e:
        return None, hiero_error_text(e)


def hiero_today_count(uid):
    rows = q(
        "SELECT COUNT(*) AS n FROM hiero_jobs WHERE user_id=? AND created_at>=?",
        (int(uid), day_prefix()),
    )
    return int(rows[0]["n"]) if rows else 0


HIERO_PENDING_MAX_SECONDS = 15 * 60


def hiero_expire_pending(row):
    """قراءة فضلت «بتتقرا» أكتر من ١٥ دقيقة معناها السيرفر اتعمله restart في نصها.
    بنقلبها لخطأ واضح بدل ما الصفحة تفضل تعيد التحميل للأبد."""
    res = row.get("result") or {}
    if not res.get("pending"):
        return row
    try:
        import datetime as _dt
        created = _dt.datetime.strptime(str(row.get("created_at"))[:16], "%Y-%m-%d %H:%M")
        age = (_dt.datetime.now() - created).total_seconds()
    except Exception:
        return row
    if age > HIERO_PENDING_MAX_SECONDS:
        row["result"] = {"error": "القراءة وقفت في النص لأن السيرفر اتعمله restart. اضغط «اقرا» تاني من الأول."}
    return row


def hiero_job(uid, jid):
    try:
        jid = int(jid)
    except (TypeError, ValueError):
        return None
    rows = q("SELECT * FROM hiero_jobs WHERE id=? AND user_id=?", (jid, int(uid)))
    if not rows:
        return None
    row = rows[0]
    try:
        row["result"] = json.loads(row.get("result") or "{}")
    except Exception:
        row["result"] = {}
    return hiero_expire_pending(row)


def hiero_jobs(uid, limit=20):
    rows = q(
        "SELECT id, created_at, kind, title, image_path, result FROM hiero_jobs "
        "WHERE user_id=? ORDER BY id DESC LIMIT ?",
        (int(uid), int(limit)),
    )
    out = []
    for row in rows:
        try:
            row["result"] = json.loads(row.get("result") or "{}")
        except Exception:
            row["result"] = {}
        out.append(hiero_expire_pending(row))
    return out


def hiero_save(uid, kind, title, source_text, image, result, model, parent_id=None):
    jid = insert_id(
        "INSERT INTO hiero_jobs (user_id, created_at, kind, title, source_text, image_path, "
        "image_mime, result, model, parent_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            int(uid),
            now_str(),
            kind,
            (title or "")[:200],
            (source_text or "")[:HIERO_MAX_TEXT],
            None,
            (image or {}).get("mime") or "",
            json.dumps(result, ensure_ascii=False),
            model or "",
            parent_id,
        ),
    )
    if jid and image and image.get("bytes"):
        try:
            folder = HIERO_DIR / str(int(uid))
            folder.mkdir(parents=True, exist_ok=True)
            name = str(jid) + (image.get("ext") or ".jpg")
            (folder / name).write_bytes(image["bytes"])
            run(
                "UPDATE hiero_jobs SET image_path=? WHERE id=? AND user_id=?",
                (str(int(uid)) + "/" + name, jid, int(uid)),
            )
        except OSError:
            pass
    return hiero_job(uid, jid)


def hiero_sniff(raw, mime):
    """نوع الملف من أول بايتات، عشان منعتمدش على المتصفح بس."""
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", ".png"
    if raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg", ".jpg"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif", ".gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp", ".webp"
    if raw[:4] == b"%PDF":
        return "application/pdf", ".pdf"
    if mime in HIERO_IMG_MIMES:
        return mime, ".jpg"
    return None, None


AR_MONTHS = [
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
]


try:
    from zoneinfo import ZoneInfo

    CAIRO_TZ = ZoneInfo("Africa/Cairo")
except Exception:
    CAIRO_TZ = None


def ar_time(text):
    """«2026-12-08 00:37» -> «8 ديسمبر 2026، 12:37 ص»."""
    raw = str(text or "").strip()
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d %H:%M")
    except ValueError:
        return raw
    if HOSTED and CAIRO_TZ is not None:
        try:
            dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo).astimezone(CAIRO_TZ)
        except Exception:
            pass
    hour = dt.hour % 12 or 12
    suffix = "ص" if dt.hour < 12 else "م"
    return (
        str(dt.day) + " " + AR_MONTHS[dt.month - 1] + " " + str(dt.year)
        + "، " + str(hour) + ":" + ("%02d" % dt.minute) + " " + suffix
    )


HIERO_KIND_NAMES = {
    "image": "صورة",
    "pdf": "صفحة PDF",
    "text": "نص ملصوق",
    "correction": "تحليل من نص مصحح",
}


def hiero_result_html(job):
    res = job.get("result") or {}
    conf = res.get("confidence") or {}
    out = []
    out.append(
        '<div class="hmeta">' + escape(ar_time(job.get("created_at"))) + " · "
        + escape(HIERO_KIND_NAMES.get(str(job.get("kind") or ""), "قراءة"))
        + (" · " + escape(str(job.get("model") or "")) if job.get("model") else "")
        + "</div>"
    )
    if job.get("image_path"):
        out.append(
            '<img class="hshot" alt="النقش" src="/hieroglyph/image/' + str(int(job["id"])) + '">'
        )
    if "lite" in str(job.get("model") or "").lower():
        out.append(
            '<div class="hdisclaimer">الموديلات القوية كانت مشغولة، فالقراءة دي اتعملت بموديل أخف. '
            "دقتها أقل من المعتاد، فراجعها على المنهج بتركيز أكتر، أو جرّب تاني بعد شوية.</div>"
        )

    # ١ — القراءة
    head = '<div class="hhead"><b>١ · القراءة</b>'
    if res.get("detected"):
        head += '<span class="chip">' + escape(res["detected"]) + "</span>"
    if res.get("direction"):
        head += '<span class="chip">' + escape(res["direction"]) + "</span>"
    if res.get("coverage"):
        head += '<span class="chip">' + escape(res["coverage"]) + "</span>"
    head += "</div>"
    out.append('<div class="hblock">' + head)
    if res.get("reading"):
        out.append('<p class="hread">' + escape(res["reading"]) + "</p>")
    if res.get("read_error"):
        out.append(
            '<div class="hdisclaimer">وقفنا في النقل: ' + escape(res["read_error"])
            + " اللي انقرا لحد هنا محفوظ. جرّب باقي الصفحات لوحدها أو صوّر الجزء اللي فاضل.</div>"
        )
    cov = str(res.get("coverage") or "")
    if cov and "كل" not in cov:
        out.append(
            '<div class="hdisclaimer">التغطية اللي الموديل ذكرها: ' + escape(cov)
            + ". لو النص أطول من كده، اقرا باقي الصفحات في قراءة تانية أو صوّر الجزء اللي فاضل.</div>"
        )
    if res.get("transliteration"):
        out.append(
            '<div class="hlabel">الترنسليتريشن</div><div class="htr" dir="ltr">'
            + escape(res["transliteration"]) + "</div>"
        )
    signs = res.get("signs") or []
    if signs:
        rows = []
        for s in signs:
            rows.append(
                '<tr><td class="hsign">' + escape(s.get("sign") or "") + "</td>"
                '<td class="hcode" dir="ltr">' + escape(s.get("code") or "—") + "</td>"
                '<td class="htl" dir="ltr">' + escape(s.get("translit") or "") + "</td>"
                "<td>" + escape(s.get("meaning") or "") + "</td></tr>"
            )
        out.append(
            '<div class="hlabel">العلامات بالترتيب</div>'
            '<div class="tablewrap"><table class="htable"><thead><tr>'
            "<th>العلامة</th><th>كود جاردنر</th><th>القراءة</th><th>المعنى</th>"
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
        )
    else:
        out.append('<p class="hint">مفيش علامات متحددة في المدخل ده.</p>')
    out.append("</div>")

    # ٢ — التحليل النحوي
    out.append('<div class="hblock"><div class="hhead"><b>٢ · التحليل النحوي</b></div>')
    items = res.get("analysis") or []
    if items:
        for a in items:
            piece = '<div class="hitem">'
            if a.get("clause"):
                piece += '<div class="hclause" dir="auto">' + escape(a["clause"]) + "</div>"
            if a.get("elements"):
                piece += '<div class="helem">' + escape(a["elements"]) + "</div>"
            if a.get("note"):
                piece += '<div class="hnote">' + escape(a["note"]) + "</div>"
            piece += "</div>"
            out.append(piece)
    else:
        out.append('<p class="hint">مفيش تحليل نحوي في الرد.</p>')
    out.append("</div>")

    # ٣ — الترجمة
    out.append('<div class="hblock"><div class="hhead"><b>٣ · الترجمة</b></div>')
    full = res.get("translation_full") or ""
    lines = res.get("translation") or []
    if full:
        out.append(
            '<div class="hlabel">الترجمة الكاملة</div>'
            '<p class="hfull" dir="rtl">' + escape(full) + "</p>"
        )
    if lines:
        out.append('<div class="hlabel">جملة بجملة</div>')
        out.append(
            '<ol class="htrans">' + "".join("<li>" + escape(t) + "</li>" for t in lines) + "</ol>"
        )
    elif not full:
        out.append('<p class="hint">مفيش ترجمة في الرد.</p>')
    if res.get("translate_error"):
        out.append(
            '<div class="hdisclaimer">الترجمة مطلعتش المرة دي: ' + escape(res["translate_error"])
            + " النقل والعلامات اللي فوق سليمة ومحفوظة، وجرّب «أعد التحليل من النص المصحح» "
            "تحت بعد دقيقة.</div>"
        )
    out.append("</div>")

    # الثقة + التنبيه
    level = conf.get("level") or "غير محدد"
    cls = "pill on" if "عالي" in level else ("pill" if "متوسط" in level else "pill off")
    out.append(
        '<div class="hblock"><div class="hhead"><b>الثقة في القراءة</b>'
        '<span class="' + cls + '">' + escape(level) + "</span></div>"
    )
    if conf.get("clear"):
        out.append(
            '<div class="hitem"><div class="hclause">واضح</div>'
            '<div class="helem">' + escape(conf["clear"]) + "</div></div>"
        )
    if conf.get("uncertain"):
        out.append(
            '<div class="hitem"><div class="hclause">غير واضح / محتاج مراجعة</div>'
            '<div class="helem">' + escape(conf["uncertain"]) + "</div></div>"
        )
    out.append(
        '<p class="hdisclaimer">القراءة دي آلية (ذكاء اصطناعي) ومش مرجع علمي. '
        "راجعها على منهجك وقايمة العلامات (Gardiner) قبل ما تعتمد عليها في مذاكرة أو بحث.</p>"
    )
    out.append("</div>")

    # تصحيح وإعادة تحليل
    base = res.get("transliteration") or job.get("source_text") or ""
    out.append(
        '<div class="hblock"><div class="hhead"><b>صحّح القراءة وأعد التحليل</b></div>'
        '<p class="hint">عدّل الترنسليتريشن تحت (أو اكتب النص الصح)، والتحليل والترجمة هيتعملوا '
        "من جديد على النص المصحح.</p>"
        '<textarea id="fixText" dir="ltr" class="hfixbox">' + escape(base) + "</textarea>"
        '<button class="btn wide" onclick="fixIt(event)">أعد التحليل من النص المصحح</button>'
        "</div>"
    )
    return "".join(out)


def hiero_page(user, job=None, error=""):
    uid = int(user["id"])
    jobs = hiero_jobs(uid, 20)
    demo = brain() == "demo"
    warn = ""
    if demo:
        warn = (
            '<div class="err" style="background:#2a2414;border-color:#7f6a1d;color:#fcd34d">'
            "النسخة دي شغالة من غير مفتاح موديل، فالقراءة هتطلع تجريبية. على الموقع المنشور "
            "القراءة حقيقية.</div>"
        )
    err_box = '<div class="err">' + escape(error) + "</div>" if error else ""

    cards = (
        '<link rel="stylesheet" '
        'href="https://fonts.googleapis.com/css2?family=Noto+Sans+Egyptian+Hieroglyphs&display=swap">'
        '<div class="hgrid">'
        '<div class="hcard"><h3>١ · صورة نقش</h3>'
        '<p class="hint">صوّر الحيطة أو اللوحة أو صفحة الكتاب. أقصى حجم ٨ ميجا.</p>'
        '<input type="file" id="imgFile" accept="image/*">'
        '<button class="btn wide" onclick="runHiero(\'image\')">اقرا الصورة</button></div>'

        '<div class="hcard"><h3>٢ · صفحات من PDF</h3>'
        '<p class="hint">ارفع ملف المنهج وحدد الصفحات: «٣» أو «١-٣» أو «١,٤» (أقصى ٤ صفحات، '
        'وأقصى حجم ٢٠ ميجا).</p>'
        '<input type="file" id="pdfFile" accept="application/pdf">'
        '<div class="hrow"><label for="pdfPages">الصفحات</label>'
        '<input type="text" id="pdfPages" value="1" inputmode="numeric" placeholder="1-3"></div>'
        '<button class="btn wide" onclick="runHiero(\'pdf\')">اقرا الصفحات</button></div>'

        '<div class="hcard"><h3>٣ · نص ملصوق</h3>'
        '<p class="hint">ترنسليتريشن هيروغليفي، أو نص عربي/إنجليزي عايز تحليل وترجمة.</p>'
        '<textarea id="txtInput" dir="ltr" class="hfixbox" '
        'placeholder="ḥtp dj nswt ..."></textarea>'
        '<button class="btn wide" onclick="runHiero(\'text\')">حلّل النص</button></div>'
        "</div>"
    )

    result = ""
    pending = ""
    if job:
        jres = job.get("result") or {}
        if jres.get("pending"):
            pending = (
                '<div class="hresult"><div class="hblock">'
                '<div class="hhead"><b>بنقرا النقش دلوقتي</b></div>'
                '<p class="hread">النقل والتحليل والترجمة بيشتغلوا في الخلفية. الصفحة دي بتتحدّث '
                "لوحدها أول ما تخلص — الصفحات المتعددة بتاخد وقت أطول.</p></div></div>"
                "<script>setTimeout(function(){location.reload();},4000);</script>"
            )
        elif jres.get("error"):
            err_box = '<div class="err">' + escape(str(jres["error"])) + "</div>"
        else:
            result = '<div class="hresult">' + hiero_result_html(job) + "</div>"

    if jobs:
        rows = []
        for j in jobs:
            res = j.get("result") or {}
            snippet = str(res.get("reading") or "")[:90]
            if res.get("pending"):
                snippet = "بتتقرا دلوقتي..."
            elif res.get("error"):
                snippet = str(res["error"])[:90]
            if not snippet and res.get("translation"):
                snippet = str(res["translation"][0])[:90]
            thumb = (
                '<img class="hthumb" alt="" src="/hieroglyph/image/' + str(int(j["id"])) + '">'
                if j.get("image_path")
                else '<div class="hthumb hthumb-empty">نص</div>'
            )
            rows.append(
                '<a class="hjob" href="/hieroglyph?job=' + str(int(j["id"])) + '">' + thumb
                + '<div class="hjtext"><b>' + escape(str(j.get("title") or "قراءة")) + "</b>"
                + '<div class="meta">' + escape(ar_time(j.get("created_at"))) + " · "
                + escape(HIERO_KIND_NAMES.get(str(j.get("kind") or ""), "قراءة")) + "</div>"
                + '<div class="hjmini">' + escape(snippet) + "</div></div></a>"
            )
        listing = '<h2 class="h2">قراءات سابقة</h2><div class="hjobs">' + "".join(rows) + "</div>"
    else:
        listing = (
            '<h2 class="h2">قراءات سابقة</h2>'
            '<div class="empty">لسه مفيش قراءات محفوظة. ابدأ بصورة أو صفحة PDF.</div>'
        )

    script = (
        "<script>"
        "var HO=document.getElementById('hout');"
        "function hoMsg(html,cls){HO.innerHTML='<div class=\"'+(cls||'ok')+'\">'+html+'</div>';}"
        "function hoFile(id){return new Promise(function(res,rej){"
        "var inp=document.getElementById(id);var f=inp.files&&inp.files[0];"
        "if(!f){rej('مفيش ملف مختار.');return;}"
        "if(f.size>20*1024*1024){rej('الملف أكبر من ٢٠ ميجا. صغّره أو ارفع جزء منه.');return;}"
        "var r=new FileReader();r.onload=function(){var s=String(r.result||'');"
        "res({data:s.indexOf(',')>=0?s.split(',')[1]:'',mime:f.type||'',name:f.name||''});};"
        "r.onerror=function(){rej('مش قادر أقرا الملف.');};r.readAsDataURL(f);});}"
        "async function runHiero(kind){"
        "try{var p={kind:kind};"
        "if(kind==='image'||kind==='pdf'){var f=await hoFile(kind==='image'?'imgFile':'pdfFile');"
        "p.data=f.data;p.mime=f.mime;p.name=f.name;"
        "if(kind==='pdf'){p.pages=(document.getElementById('pdfPages').value||'1').trim();}}"
        "else{var t=document.getElementById('txtInput').value.trim();"
        "if(!t){hoMsg('اكتب النص الأول.','err');return;}p.text=t;}"
        "hoMsg('بدأنا القراءة. الصفحة هتفتح لوحدها أول ما تخلص.','ok');"
        "var r=await fetch('/api/hiero/run',{method:'POST',headers:{'Content-Type':'application/json'},"
        "body:JSON.stringify(p)});"
        "var d=await r.json().catch(function(){return {error:'رد غير مفهوم من السيرفر'};});"
        "if(!r.ok||d.error){hoMsg(d.error||'حصلت مشكلة، جرّب تاني.','err');return;}"
        "location.href='/hieroglyph?job='+d.job.id;"
        "}catch(e){hoMsg(typeof e==='string'?e:'حصلت مشكلة في الملف، جرّب تاني.','err');}}"
        "async function fixIt(ev){if(ev)ev.preventDefault();"
        "var t=document.getElementById('fixText').value.trim();"
        "if(!t){hoMsg('النص المصحح فاضي.','err');return false;}"
        "hoMsg('بنعيد التحليل...','ok');"
        "var r=await fetch('/api/hiero/run',{method:'POST',headers:{'Content-Type':'application/json'},"
        "body:JSON.stringify({kind:'correction',text:t,parent_id:" + str(int(job["id"]) if job else 0) + "})});"
        "var d=await r.json().catch(function(){return {error:'رد غير مفهوم'};});"
        "if(!r.ok||d.error){hoMsg(d.error||'حصلت مشكلة، جرّب تاني.','err');return false;}"
        "location.href='/hieroglyph?job='+d.job.id;return false;}"
        "</script>"
    )

    body = (
        "<h1>الهيروغليفية</h1>"
        '<p class="sub">ارفع صورة نقش أو صفحة من PDF المنهج، أو الصق الترنسليتريشن، وطلعلك '
        "القراءة بالعلامات وكود جاردنر، والترنسليتريشن القياسي، والتحليل النحوي، والترجمة العربية.</p>"
        + warn + err_box + cards + '<div id="hout"></div>' + pending + result + listing + script
    )
    return page("الهيروغليفية", body, user_nav(user))


def hiero_job_update(jid, uid, payload, title=None):
    """بنكتب نتيجة القراءة في صف القراءة بعد ما الثريد يخلص."""
    try:
        blob = json.dumps(payload, ensure_ascii=False)
        if title:
            run(
                "UPDATE hiero_jobs SET result=?, title=? WHERE id=? AND user_id=?",
                (blob, str(title)[:200], int(jid), int(uid)),
            )
        else:
            run(
                "UPDATE hiero_jobs SET result=? WHERE id=? AND user_id=?",
                (blob, int(jid), int(uid)),
            )
    except Exception:
        pass


def hiero_run_job(jid, uid, kind, text, shots, owner, model_label):
    """النقل والتحليل والترجمة في الخلفية.

    القراءة الكاملة (نقل كل الصفحات + تحليل + ترجمة) بتاخد وقت أطول من مهلة استضافة
    Render، فبنشغّلها في ثريد وبنرجّع لصفحة القراءة وهي بتتحدّث لوحدها.
    """
    image = shots[0] if shots else None
    _hiero_local.used = []
    try:
        result, error = hiero_read(
            {"id": uid}, kind, image=image, images=shots, text=text, owner=owner
        )
    except Exception as e:  # noqa: BLE001
        result, error = None, hiero_error_text(e)
    if error or not result:
        hiero_job_update(jid, uid, {"error": error or "مش قادر أقرا المدخل ده."})
        return
    used = list(getattr(_hiero_local, "used", None) or [])
    result["model"] = " + ".join(used) if used else (model_label or "")
    hiero_job_update(jid, uid, result)
    if used:
        try:
            run("UPDATE hiero_jobs SET model=? WHERE id=? AND user_id=?",
                (result["model"][:120], int(jid), int(uid)))
        except Exception:
            pass


def hiero_api(user, body):
    """تنفيذ طلب قراءة واحد. بترجع (JSON للرد، كود HTTP)."""
    uid = int(user["id"])
    kind = str(body.get("kind") or "").strip()
    if kind not in ("image", "pdf", "text", "correction"):
        return {"error": "نوع المدخل غلط."}, 400
    owner = is_owner(user.get("username"))
    text = str(body.get("text") or "").strip()[:HIERO_MAX_TEXT]
    data = str(body.get("data") or "")
    mime = str(body.get("mime") or "")
    parent_id = body.get("parent_id")
    try:
        parent_id = int(parent_id) if parent_id else None
    except (TypeError, ValueError):
        parent_id = None
    if parent_id and not hiero_job(uid, parent_id):
        parent_id = None

    if not owner and hiero_today_count(uid) >= HIERO_DAILY_LIMIT:
        return {
            "error": "وصلت لحد القراءات النهاردة (" + str(HIERO_DAILY_LIMIT) + "). جرّب بكره."
        }, 429

    if kind == "text" and not text:
        return {"error": "مفيش نص. اكتب الترنسليتريشن أو النص الأول."}, 400
    if kind == "correction" and not text:
        return {"error": "النص المصحح فاضي."}, 400

    image = None
    shots = []
    if kind in ("image", "pdf"):
        if not data:
            return {"error": "مفيش ملف. اختار صورة أو PDF الأول."}, 400
        try:
            raw = base64.b64decode(data, validate=False)
        except Exception:
            return {"error": "الملف مش مقروء. جرّب ترفعه تاني."}, 400
        if not raw:
            return {"error": "الملف فاضي."}, 400
        real_mime, ext = hiero_sniff(raw, mime)
        if kind == "image":
            if real_mime not in HIERO_IMG_MIMES:
                return {"error": "الملف ده مش صورة (PNG أو JPG أو WEBP أو GIF)."}, 400
            if len(raw) > HIERO_IMG_BYTES:
                return {"error": "الصورة أكبر من ٨ ميجا. صغّرها أو صوّر جزء منها بس."}, 400
            image = {
                "mime": real_mime,
                "b64": base64.b64encode(raw).decode("ascii"),
                "bytes": raw,
                "ext": ext,
            }
            shots = [image]
        else:
            if real_mime != "application/pdf":
                return {"error": "الملف ده مش PDF."}, 400
            if len(raw) > HIERO_PDF_BYTES:
                return {"error": "ملف الـ PDF أكبر من ٢٠ ميجا. ارفع الصفحات اللي محتاجها بس."}, 400
            try:
                total = hiero_pdf_total(raw)
            except RuntimeError as e:
                return {"error": hiero_error_text(e)}, 400
            want = hiero_pages_arg(body.get("pages") or body.get("page"), total)
            shots = []
            for pg in want:
                try:
                    png, _t, _u = hiero_pdf_render(raw, pg)
                except RuntimeError as e:
                    return {"error": hiero_error_text(e)}, 400
                shots.append({
                    "mime": "image/png",
                    "b64": base64.b64encode(png).decode("ascii"),
                    "bytes": png,
                    "ext": ".png",
                    "page": pg,
                    "pages": total,
                })
            image = shots[0]
            if not text:
                if len(shots) == 1:
                    text = "صفحة " + str(shots[0]["page"]) + " من " + str(total)
                else:
                    text = ("صفحات " + str(shots[0]["page"]) + "-" + str(shots[-1]["page"])
                            + " من " + str(total))

    if kind == "image":
        title = "صورة نقش"
    elif kind == "pdf":
        if len(shots) > 1:
            title = ("صفحات " + str(shots[0].get("page")) + "-" + str(shots[-1].get("page"))
                     + " من PDF")
        else:
            title = "صفحة " + str(image.get("page") or 1) + " من PDF"
    elif kind == "correction":
        title = "تحليل من نص مصحح"
    else:
        title = text[:60]
    model_label = gemini_model_label(owner) if brain() == "gemini" else (
        "وضع تجريبي" if brain() == "demo" else brain())
    job = hiero_save(
        uid,
        kind,
        title,
        text if kind in ("text", "correction") else "",
        image,
        {"pending": True},
        model_label,
        parent_id,
    )
    if not job:
        return {"error": "مش قادر أبدأ القراءة. جرّب تاني."}, 500
    jid = int(job["id"])
    threading.Thread(
        target=hiero_run_job,
        args=(jid, uid, kind, text, shots, owner, model_label),
        daemon=True,
    ).start()
    return {"job": {"id": jid, "title": title, "kind": kind, "pending": True}}, 200


# =================================================================== صفحات HTML
PAGE_HEAD = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%232dd4bf'/%3E%3Ctext x='16' y='23' font-size='19' font-family='sans-serif' font-weight='bold' text-anchor='middle' fill='%2306222a'%3ES%3C/text%3E%3C/svg%3E">
<style>
  :root{--bg:#0b0f14;--surface:#121821;--surface2:#182130;--border:#233142;
        --text:#e9eff6;--muted:#8ba0b6;--accent:#2dd4bf}
  *{box-sizing:border-box}
  body{margin:0;min-height:100vh;font-size:15px;line-height:1.8;color:var(--text);
       background:radial-gradient(1200px 600px at 80% -10%,#12303a 0%,transparent 60%),var(--bg);
       font-family:"Segoe UI",Tahoma,"Noto Kufi Arabic","Noto Sans Arabic",system-ui,sans-serif}
  header{display:flex;align-items:center;justify-content:space-between;gap:12px;
         padding:14px 22px;border-bottom:1px solid var(--border)}
  .logo{display:flex;align-items:center;gap:10px;font-weight:800;font-size:15px;
        color:var(--text);text-decoration:none}
  .logo i{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;
          font-style:normal;background:linear-gradient(135deg,var(--accent),#3b82f6);color:#06222a}
  nav{display:flex;align-items:center;gap:16px;font-size:13px}
  nav a{color:var(--muted);text-decoration:none}
  nav a:hover{color:var(--accent)}
  .wrap{max-width:1000px;margin:0 auto;padding:26px 22px 60px}
  h1{font-size:22px;margin:0 0 6px}
  .sub{color:var(--muted);font-size:13px;margin:0 0 22px}
  .proj{background:var(--surface);border:1px solid var(--border);border-radius:14px;
        padding:16px 18px;margin-bottom:14px}
  .phead{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:flex-start}
  .proj h3{margin:0 0 4px;font-size:16px}
  .meta{color:var(--muted);font-size:12px}
  .chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:12px}
  .chip{font-size:11.5px;color:#9fd6ff;background:#0e2431;border:1px solid #1b3a4d;
        border-radius:8px;padding:3px 9px;direction:ltr}
  .btn{font:inherit;font-size:12.5px;padding:8px 14px;border-radius:9px;cursor:pointer;
       border:1px solid var(--accent);background:var(--accent);color:#04212b;
       text-decoration:none;font-weight:700;display:inline-block}
  .btn:hover{filter:brightness(1.06)}
  .btn.ghost{background:transparent;color:var(--text);border-color:var(--border)}
  .btn.danger{background:transparent;color:#f87171;border-color:#7f1d1d}
  .btn.wide{width:100%;text-align:center;padding:11px;font-size:14px}
  .empty{border:1px dashed var(--border);border-radius:14px;padding:44px;text-align:center;color:var(--muted)}
  .file{background:var(--surface);border:1px solid var(--border);border-radius:12px;
        margin-bottom:14px;overflow:hidden}
  .fhead{display:flex;justify-content:space-between;align-items:center;padding:9px 14px;
         background:var(--surface2);border-bottom:1px solid var(--border);
         font-size:12.5px;direction:ltr}
  .fhead button{font:inherit;font-size:11.5px;padding:4px 10px;border-radius:7px;cursor:pointer;
                background:transparent;color:var(--muted);border:1px solid var(--border)}
  .fhead button:hover{color:var(--accent);border-color:var(--accent)}
  pre{margin:0;padding:14px;overflow-x:auto;font-size:12.5px;line-height:1.65;
      direction:ltr;text-align:left;background:#0a0e13}
  code{font-family:ui-monospace,Menlo,Consolas,monospace}

  /* بطاقة الدخول والتسجيل */
  .card{max-width:400px;margin:8vh auto;background:var(--surface);border:1px solid var(--border);
        border-radius:16px;padding:26px}
  .card h1{font-size:20px;margin-bottom:4px}
  .card label{display:block;font-size:12.5px;color:var(--muted);margin:14px 0 6px}
  .card input{width:100%;padding:11px;border-radius:10px;border:1px solid var(--border);
              background:#0b0f14;color:var(--text);font:inherit}
  .card input:focus{outline:none;border-color:var(--accent)}
  .card .btn{margin-top:18px}
  .err{color:#f87171;font-size:13px;background:#2a1414;border:1px solid #7f1d1d;
       border-radius:10px;padding:9px 12px;margin:12px 0 14px}
  .ok{color:#6ee7b7;font-size:13px;background:#0d2620;border:1px solid #14532d;
      border-radius:10px;padding:9px 12px;margin:12px 0 14px}
  .alt{color:var(--muted);font-size:13px;text-align:center;margin:18px 0 0}
  .alt a{color:var(--accent);text-decoration:none}
  .hint{color:var(--muted);font-size:12px;margin:8px 0 0}

  /* صفحة الأدمن */
  .stats{display:flex;gap:12px;flex-wrap:wrap;margin:0 0 22px}
  .stat-card{flex:1 1 160px;background:var(--surface);border:1px solid var(--border);
             border-radius:14px;padding:14px 16px}
  .stat-card b{display:block;font-size:24px;line-height:1.3}
  .stat-card span{color:var(--muted);font-size:12px}
  table{width:100%;border-collapse:collapse;font-size:13px;background:var(--surface);
        border:1px solid var(--border);border-radius:14px;overflow:hidden}
  th,td{padding:10px 12px;text-align:right;border-bottom:1px solid var(--border);vertical-align:middle}
  th{background:var(--surface2);font-size:12px;color:var(--muted);font-weight:600}
  tr:last-child td{border-bottom:0}
  td.mail{direction:ltr;text-align:left;font-size:12.5px;color:#9fd6ff}
  td.meta{white-space:nowrap}
  .pill{font-size:11px;border-radius:20px;padding:2px 9px;border:1px solid var(--border);color:var(--muted)}
  .pill.on{color:#6ee7b7;border-color:#14532d;background:#0d2620}
  .pill.off{color:#f87171;border-color:#7f1d1d;background:#2a1414}
  .newpass{display:flex;flex-wrap:wrap;align-items:center;gap:10px;background:#12283a;
           border:1px solid #1f5b7a;border-radius:12px;padding:12px 14px;margin:12px 0 14px;font-size:13px}
  .newpass b{color:#9fd6ff}
  .newpass code{background:#06121a;border:1px solid #1f5b7a;border-radius:8px;padding:5px 10px;
                font-size:14px;color:#e9eff6;letter-spacing:.5px}
  .newpass span{color:var(--muted);font-size:12px;flex:1 1 100%}
  .rowacts{display:flex;gap:6px;flex-wrap:wrap;max-width:150px}
  .rowacts button{font:inherit;font-size:11.5px;padding:5px 9px;border-radius:7px;cursor:pointer;
                  background:transparent;color:var(--muted);border:1px solid var(--border)}
  .rowacts button:hover{color:var(--text);border-color:var(--muted)}
  .rowacts button.del:hover{color:#f87171;border-color:#7f1d1d}
  .tablewrap{overflow-x:auto}

  /* صفحة الهيروغليفية */
  .hgrid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));margin-bottom:18px}
  .hcard{background:var(--surface);border:1px solid var(--border);border-radius:14px;padding:16px}
  .hcard h3{margin:0 0 8px;font-size:14.5px}
  .hcard input[type=file]{width:100%;font-size:12px;color:var(--muted);margin:6px 0 10px}
  .hcard .btn.wide{margin-top:10px}
  .hrow{display:flex;align-items:center;gap:8px;font-size:12.5px;color:var(--muted)}
  .hrow input{width:80px;padding:7px;border-radius:9px;border:1px solid var(--border);
              background:#0b0f14;color:var(--text);font:inherit}
  .hfixbox{width:100%;min-height:96px;background:#0b0f14;color:var(--text);
           border:1px solid var(--border);border-radius:10px;padding:10px;font:inherit;
           font-size:13px;line-height:1.7;resize:vertical}
  .hresult{margin-top:8px}
  .hmeta{color:var(--muted);font-size:12px;margin:10px 0}
  .hshot{display:block;width:100%;max-height:340px;object-fit:contain;background:#0a0e13;
         border-radius:12px;border:1px solid var(--border);margin:0 0 14px}
  .hblock{background:var(--surface);border:1px solid var(--border);border-radius:14px;
          padding:16px 18px;margin-bottom:14px}
  .hhead{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;font-size:15px}
  .hlabel{color:var(--muted);font-size:12px;margin:14px 0 6px}
  .hread{margin:0 0 8px;font-size:14px;color:var(--text)}
  .htr{background:#0a0e13;border:1px solid var(--border);border-radius:10px;padding:10px 12px;
       font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13.5px;line-height:2;
       color:#9fd6ff;text-align:left}
  .htable{width:100%;border-collapse:collapse;font-size:13px;background:#0a0e13}
  .htable th,.htable td{padding:7px 10px;border-bottom:1px solid var(--border);text-align:right}
  .htable th{background:var(--surface2);color:var(--muted);font-size:11.5px}
  .hsign{font-size:24px;line-height:1.5;min-width:52px;
         font-family:"Noto Sans Egyptian Hieroglyphs","Segoe UI Historic",serif}
  .hcode{font-family:ui-monospace,Menlo,Consolas,monospace;color:#9fd6ff;font-size:12px}
  .htl{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px}
  .hitem{border-right:2px solid var(--accent);padding:2px 10px;margin:10px 0}
  .hclause{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px;color:#9fd6ff;margin-bottom:3px}
  .helem{font-size:13.5px}
  .hnote{color:var(--muted);font-size:12.5px;margin-top:2px}
  .hfull{margin:0;font-size:14.5px;line-height:2;background:#0a0e13;border:1px solid var(--border);
         border-radius:10px;padding:12px 14px}
  .htrans{margin:0;padding-right:20px;font-size:14px}
  .htrans li{margin-bottom:8px}
  .hdisclaimer{margin:14px 0 0;color:#fcd34d;font-size:12.5px;background:#2a2414;
               border:1px solid #7f6a1d;border-radius:10px;padding:9px 12px}
  .h2{font-size:16px;margin:26px 0 12px}
  .hjobs{display:flex;flex-direction:column;gap:10px}
  .hjob{display:flex;gap:12px;align-items:center;background:var(--surface);
        border:1px solid var(--border);border-radius:12px;padding:10px;text-decoration:none;color:var(--text)}
  .hjob:hover{border-color:var(--accent)}
  .hthumb{width:56px;height:56px;object-fit:cover;border-radius:9px;border:1px solid var(--border);flex:0 0 auto}
  .hthumb-empty{display:grid;place-items:center;background:#0a0e13;color:var(--muted);font-size:12px}
  .hjtext{min-width:0}
  .hjtext b{font-size:13.5px}
  .hjmini{color:var(--muted);font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
</style>
</head>
<body>
<header>
  <a class="logo" href="/"><i>S</i> SAEED AI</a>
  <nav>__NAV__</nav>
</header>
<div class="wrap">
__BODY__
</div>
</body>
</html>
"""

def page(title, body, nav=""):
    return (
        PAGE_HEAD.replace("__TITLE__", escape(title))
        .replace("__NAV__", nav)
        .replace("__BODY__", body)
    )


def user_nav(user):
    name = escape((user or {}).get("name") or (user or {}).get("email") or "")
    return (
        '<a href="/">الشات</a><a href="/projects">المشاريع</a>'
        '<a href="/hieroglyph">الهيروغليفية</a>'
        '<span style="color:#e9eff6">' + name + "</span>"
        '<a href="/logout">خروج</a>'
    )


def login_page(error="", username="", notice=""):
    err = '<div class="err">' + escape(error) + "</div>" if error else ""
    note = '<div class="ok">' + escape(notice) + "</div>" if notice else ""
    body = (
        '<div class="card">'
        "<h1>تسجيل الدخول</h1>"
        '<p class="sub">ادخل باسم المستخدم والباسورد بتاعك.</p>'
        + err + note +
        '<form method="post" action="/login">'
        '<label for="username">اسم المستخدم</label>'
        '<input id="username" type="text" name="username" value="' + escape(username)
        + '" autocomplete="username" autocapitalize="none" required autofocus>'
        '<label for="password">الباسورد</label>'
        '<input id="password" type="password" name="password" autocomplete="current-password" required>'
        '<button class="btn wide" type="submit">دخول</button>'
        "</form>"
        '<p class="alt">معندكش حساب؟ <a href="/signup">اعمل حساب جديد</a></p>'
        "</div>"
    )
    return page("تسجيل الدخول", body)


def signup_page(error="", username="", email=""):
    err = '<div class="err">' + escape(error) + "</div>" if error else ""
    body = (
        '<div class="card">'
        "<h1>حساب جديد</h1>"
        '<p class="sub">اختار اسم مستخدم وباسورد. الذاكرة والمشاريع بتاعتك لوحدك.</p>'
        + err +
        '<form method="post" action="/signup">'
        '<label for="username">اسم المستخدم (3-20 حرف: إنجليزي، أرقام، _)</label>'
        '<input id="username" type="text" name="username" value="' + escape(username)
        + '" autocomplete="username" autocapitalize="none" maxlength="20" required>'
        '<label for="password">الباسورد (' + str(PASSWORD_MIN) + ' حروف على الأقل)</label>'
        '<input id="password" type="password" name="password" autocomplete="new-password" required>'
        '<label for="password2">الباسورد تاني</label>'
        '<input id="password2" type="password" name="password2" autocomplete="new-password" required>'
        '<label for="email">الإيميل (اختياري)</label>'
        '<input id="email" type="email" name="email" value="' + escape(email)
        + '" autocomplete="email">'
        '<button class="btn wide" type="submit">اعمل الحساب</button>'
        "</form>"
        '<p class="alt">عندك حساب؟ <a href="/login">ادخل</a></p>'
        '<p class="hint">الباسورد بيتحفظ مشفّر، ومحدش يقدر يقراه — ولا صاحب الموقع.</p>'
        "</div>"
    )
    return page("حساب جديد", body)


def admin_login_page(error=""):
    err = '<div class="err">' + escape(error) + "</div>" if error else ""
    body = (
        '<div class="card">'
        "<h1>صفحة الأدمن</h1>"
        '<p class="sub">الدخول لصاحب الموقع بس.</p>'
        + err +
        '<form method="post" action="' + escape(ADMIN_PATH) + '">'
        '<input type="hidden" name="action" value="login">'
        '<label for="password">باسورد الأدمن</label>'
        '<input id="password" type="password" name="password" autocomplete="current-password" required autofocus>'
        '<button class="btn wide" type="submit">دخول</button>'
        "</form></div>"
    )
    return page("صفحة الأدمن", body)


def admin_page(rows, csrf, message="", error="", new_credentials=None):
    note = ""
    if message:
        note = '<div class="ok">' + escape(message) + "</div>"
    if error:
        note += '<div class="err">' + escape(error) + "</div>"
    if new_credentials:
        note += (
            '<div class="newpass">'
            "<b>باسورد جديد لـ " + escape(new_credentials["username"]) + "</b>"
            '<code dir="ltr">' + escape(new_credentials["password"]) + "</code>"
            "<span>ابعتهوله دلوقتي. الباسورد ده مش هيتعرض تاني، وإحنا حافظين نسخة مشفّرة بس.</span>"
            "</div>"
        )

    total_users = len(rows)
    active = len([r for r in rows if not r.get("disabled")])
    today_all = messages_today()
    body_rows = []
    for r in rows:
        disabled = bool(r.get("disabled"))
        state = (
            '<span class="pill off">موقوف</span>' if disabled
            else '<span class="pill on">شغال</span>'
        )
        base = (
            '<input type="hidden" name="csrf" value="' + escape(csrf) + '">'
            '<input type="hidden" name="id" value="' + str(int(r["id"])) + '">'
        )
        actions = (
            '<form method="post" action="' + escape(ADMIN_PATH) + '" style="display:inline">' + base +
            '<input type="hidden" name="action" value="' + ("enable" if disabled else "disable") + '">'
            '<button type="submit">' + ("تشغيل" if disabled else "إيقاف") + "</button></form>"
            '<form method="post" action="' + escape(ADMIN_PATH) + '" style="display:inline"'
            ' onsubmit="return confirm(\'باسورد جديد للمستخدم ده؟ الباسورد القديم هيبقى مش شغال.\')">' + base +
            '<input type="hidden" name="action" value="reset_password">'
            '<button type="submit">باسورد جديد</button></form>'
            '<form method="post" action="' + escape(ADMIN_PATH) + '" style="display:inline"'
            ' onsubmit="return confirm(\'تمسح المستخدم ده وكل بياناته؟\')">' + base +
            '<input type="hidden" name="action" value="delete">'
            '<button type="submit" class="del">حذف</button></form>'
        )
        body_rows.append(
            "<tr>"
            "<td>" + str(int(r["id"])) + "</td>"
            '<td dir="ltr" style="text-align:right">' + escape(r.get("username") or "") + "</td>"
            '<td class="mail">' + escape(r.get("email") or "—") + "</td>"
            '<td class="meta">' + escape(r.get("created_at") or "") + "</td>"
            '<td class="meta">' + escape(r.get("last_login") or "—") + "</td>"
            "<td>" + str(int(r.get("msgs_today") or 0)) + " / " + str(int(r.get("msgs_total") or 0))
            + ("<br><span class=\"pill on\">بلا حد</span>" if is_owner(r.get("username")) else "") + "</td>"
            '<td class="meta" dir="ltr" style="text-align:right">' + escape(user_model_text(r.get("username"))) + "</td>"
            "<td>" + state + "</td>"
            '<td><div class="rowacts">' + actions + "</div></td>"
            "</tr>"
        )

    if not body_rows:
        table = '<div class="empty">لسه مفيش مستخدمين. أول ما حد يعمل حساب هيظهر هنا.</div>'
    else:
        table = (
            '<div class="tablewrap"><table><thead><tr>'
            "<th>#</th><th>اسم المستخدم</th><th>الإيميل (اختياري)</th><th>اتسجل</th>"
            "<th>آخر دخول</th><th>رسايل (النهاردة / الكلي)</th><th>الموديل</th><th>الحالة</th><th>إجراءات</th>"
            "</tr></thead><tbody>" + "".join(body_rows) + "</tbody></table></div>"
        )

    body = (
        "<h1>لوحة التحكم</h1>"
        '<p class="sub">كل اللي سجلوا في الموقع. مفيش باسوردات معروضة هنا — إحنا بنحفظ هاش بس، ومفيش أي طريقة نقرا بيها باسورد حد.</p>'
        + note +
        '<div class="stats">'
        '<div class="stat-card"><b>' + str(total_users) + "</b><span>إجمالي الحسابات</span></div>"
        '<div class="stat-card"><b>' + str(active) + "</b><span>حسابات شغالة</span></div>"
        '<div class="stat-card"><b>' + str(today_all) + "</b><span>رسايل النهاردة (الموقع كله)</span></div>"
        '<div class="stat-card"><b>' + str(DAILY_MESSAGE_LIMIT) + "</b><span>حد المستخدم في اليوم</span></div>"
        "</div>"
        + table +
        '<p class="hint">حد الموقع كله في اليوم: ' + str(GLOBAL_DAILY_LIMIT or "مفتوح")
        + " · أقصى عدد حسابات: " + str(MAX_USERS)
        + " · الداتا: " + ("Postgres" if USING_PG else "SQLite") + "</p>"
    )
    return page("لوحة التحكم", body, '<a href="/">الشات</a><a href="' + escape(ADMIN_PATH) + '?logout=1">خروج</a>')


def message_page(title, text, link="/", link_text="رجوع"):
    body = (
        '<div class="card"><h1>' + escape(title) + "</h1>"
        '<p class="sub">' + escape(text) + "</p>"
        '<a class="btn wide" href="' + escape(link) + '">' + escape(link_text) + "</a></div>"
    )
    return page(title, body)


def projects_page(uid):
    items = list_projects(uid)
    if not items:
        body = (
            "<h1>المشاريع</h1>"
            '<p class="sub">كل مشروع يبنيه SAEED AI بيتحفظ هنا، وتقدر تنزّله zip أو تشوف الكود.</p>'
            '<div class="empty">لسه مفيش مشاريع. افتح الشات واكتب: «اعملي لعبة تخمين» أو «اعملي آلة حاسبة».</div>'
        )
        return page("المشاريع", body)

    cards = []
    for p in items:
        chips = "".join('<span class="chip">' + escape(f) + "</span>" for f in p.get("files", []))
        src = "مكتوب بالموديل" if p.get("source") in ("gemini", "openai") else "قالب الوضع التجريبي"
        cards.append(
            '<div class="proj">'
            '<div class="phead"><div>'
            "<h3>" + escape(p.get("name", "")) + "</h3>"
            '<div class="meta">' + escape(p.get("created_at", "")) + " · "
            + str(len(p.get("files", []))) + " ملف · " + escape(src) + "</div>"
            "</div><div>"
            '<a class="btn" href="/projects/' + escape(p["slug"]) + '.zip">نزّل zip</a> '
            + (
                '<a class="btn" target="_blank" href="/projects/' + escape(p["slug"])
                + '/preview/index.html">معاينة</a> '
                if "index.html" in (p.get("files") or []) else ""
            ) +
            '<a class="btn ghost" href="/projects/' + escape(p["slug"]) + '">شوف الكود</a> '
            '<button class="btn danger" onclick="del(\'' + escape(p["slug"]) + '\')">حذف</button>'
            "</div></div>"
            '<div class="chips">' + chips + "</div>"
            "</div>"
        )

    script = (
        "<script>"
        "async function del(slug){"
        " if(!confirm('تمسح المشروع ده؟')) return;"
        " await fetch('/api/projects/delete',{method:'POST',headers:{'Content-Type':'application/json'},"
        "body:JSON.stringify({slug:slug})});"
        " location.reload();"
        "}"
        "</script>"
    )
    body = (
        "<h1>المشاريع</h1>"
        '<p class="sub">' + str(len(items)) + " مشروع محفوظ في حسابك. "
        "تقدر تنزّل أي واحد zip أو تشوف كوده.</p>"
        + "".join(cards) + script
    )
    return page("المشاريع", body)


def project_page(uid, slug):
    meta, files = read_project_files(uid, slug)
    if not meta:
        return None
    entry = None
    for cand in ("index.html", "index.htm", "main.py", "README.md"):
        if cand in files:
            entry = cand
            break
    blocks = []
    for rel, content in files.items():
        low = rel.lower()
        extra = ""
        if low.endswith((".html", ".htm")):
            extra = (
                ' <a class="btn ghost" style="font-size:12px;padding:6px 10px" target="_blank" href="/projects/'
                + escape(slug) + "/preview/" + escape(rel) + '">معاينة في المتصفح</a>'
            )
        blocks.append(
            '<div class="file">'
            '<div class="fhead"><span>' + escape(rel) + "</span>"
            "<span>" + extra + ' <button onclick="copyFile(this)">نسخ</button></span></div>'
            "<pre><code>" + escape(content) + "</code></pre>"
            "</div>"
        )
    script = (
        "<script>"
        "function copyFile(btn){"
        " var pre = btn.closest('.file').querySelector('pre');"
        " navigator.clipboard.writeText(pre.textContent).then(function(){"
        " btn.textContent='تم النسخ'; setTimeout(function(){btn.textContent='نسخ';},1500);"
        " }).catch(function(){btn.textContent='مش قادر أنسخ';});"
        "}"
        "</script>"
    )
    preview_btn = ""
    if entry and entry.lower().endswith((".html", ".htm")):
        preview_btn = (
            '<a class="btn" target="_blank" href="/projects/' + escape(slug)
            + "/preview/" + escape(entry) + '">شغّل المعاينة</a> '
        )
    body = (
        "<h1>" + escape(meta.get("name", "")) + "</h1>"
        '<p class="sub">' + escape(meta.get("created_at", "")) + " · "
        + str(len(files)) + " ملف</p>"
        '<p>' + preview_btn + '<a class="btn" href="/projects/' + escape(slug) + '.zip">نزّل zip</a> '
        '<a class="btn ghost" href="/projects">كل المشاريع</a></p>'
        + "".join(blocks) + script
    )
    return page(meta.get("name", "مشروع"), body)


# =================================================================== السيرفر
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SAEEDAI/3.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("  · " + (fmt % args) + "\n")

    # ---------- أدوات مساعدة
    def send_body(self, body, ctype="text/html; charset=utf-8", code=200, extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, obj, code=200):
        self.send_body(
            json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8", code
        )

    def send_redirect(self, location, extra=None):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def send_static(self, path):
        try:
            data = path.read_bytes()
        except OSError:
            self.send_json({"error": "الملف مش موجود"}, 404)
            return
        ctype = CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")
        self.send_body(data, ctype)

    def read_raw_body(self, limit=12_000_000):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > limit:
            return ""
        return self.rfile.read(length).decode("utf-8", "replace")

    def read_json(self, limit=12_000_000):
        raw = self.read_raw_body(limit)
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def read_form(self):
        raw = self.read_raw_body()
        if not raw:
            return {}
        parsed = parse_qs(raw, keep_blank_values=True)
        return {k: (v[0] if v else "") for k, v in parsed.items()}

    def cookies(self):
        out = {}
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            if "=" in part:
                key, value = part.split("=", 1)
                out[key.strip()] = value.strip()
        return out

    # ---------- الحماية
    def is_https(self):
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        return proto == "https"

    def cookie_header(self, name, value, max_age):
        parts = [
            name + "=" + value,
            "Path=/",
            "Max-Age=" + str(int(max_age)),
            "HttpOnly",
            "SameSite=Lax",
        ]
        if self.is_https():
            parts.append("Secure")
        return "; ".join(parts)

    def clear_cookie(self, name):
        parts = [name + "=", "Path=/", "Max-Age=0", "HttpOnly", "SameSite=Lax"]
        if self.is_https():
            parts.append("Secure")
        return "; ".join(parts)

    def client_ip(self):
        return client_ip_of(self)

    def current_user(self):
        """المستخدم صاحب الجلسة، أو None."""
        if not HOSTED:
            uid = ensure_local_user()
            user = get_user(uid)
            return user
        subject = read_session(self.cookies().get(COOKIE_USER), "u")
        if not subject:
            return None
        try:
            user = get_user(int(subject))
        except (TypeError, ValueError):
            return None
        if not user or user.get("disabled"):
            return None
        return user

    def current_admin(self):
        """(توكن، صحيح؟) لصفحة الأدمن."""
        token = self.cookies().get(COOKIE_ADMIN)
        if not token:
            return None
        if read_session(token, "a") != "admin":
            return None
        return token

    def require_user(self):
        """يرجع المستخدم أو يرد هو بنفسه (تحويل أو 401) ويرجع None."""
        user = self.current_user()
        if user:
            return user
        if self.path.startswith("/api/"):
            self.send_json({"error": "محتاج تسجيل دخول", "login": True}, 401)
        else:
            self.send_redirect("/login")
        return None

    # ---------- GET
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/healthz":
            self.send_json({"ok": True, "hosted": HOSTED, "db": "postgres" if USING_PG else "sqlite"})
            return

        if path in ("/login", "/signup"):
            if self.current_user() and HOSTED:
                self.send_redirect("/")
                return
            notice = ""
            if path == "/login" and query.get("verified"):
                notice = "تم إنشاء الحساب. ادخل بباسوردك."
            if path == "/login" and query.get("deleted"):
                notice = "الحساب اتقفل."
            self.send_body(
                login_page(notice=notice) if path == "/login" else signup_page()
            )
            return

        if path == "/logout":
            self.send_redirect("/login", {"Set-Cookie": self.clear_cookie(COOKIE_USER)})
            return

        if path == ADMIN_PATH:
            if not ADMIN_PASSWORD:
                self.send_json({"error": "مش موجود"}, 404)
                return
            token = self.current_admin()
            if token is None:
                if query.get("logout"):
                    self.send_redirect(ADMIN_PATH, {"Set-Cookie": self.clear_cookie(COOKIE_ADMIN)})
                    return
                self.send_body(admin_login_page())
                return
            if query.get("logout"):
                self.send_redirect(ADMIN_PATH, {"Set-Cookie": self.clear_cookie(COOKIE_ADMIN)})
                return
            self.send_body(
                admin_page(users_overview(), admin_csrf(token), message=query.get("msg", [""])[0])
            )
            return

        if path == ADMIN_PATH + "/gemini-probe":
            if not ADMIN_PASSWORD or self.current_admin() is None:
                self.send_json({"error": "مش موجود"}, 404)
                return
            self.send_json(gemini_probe(query.get("models", [""])[0]))
            return

        if path == "/favicon.ico":
            self.send_body(b"", "image/x-icon", 204)
            return

        user = self.require_user()
        if not user:
            return
        uid = int(user["id"])

        if path in ("/", "/index.html"):
            self.send_static(STATIC_DIR / "index.html")
            return
        if path == "/projects":
            self.send_body(projects_page(uid))
            return
        if path == "/hieroglyph":
            jid = (query.get("job") or [""])[0]
            job = hiero_job(uid, jid) if str(jid).isdigit() else None
            self.send_body(hiero_page(user, job))
            return

        m = re.fullmatch(r"/hieroglyph/image/([0-9]{1,12})", path)
        if m:
            job = hiero_job(uid, m.group(1))
            target = HIERO_DIR / str(job.get("image_path") or "") if job else None
            if not target or not target.is_file():
                self.send_json({"error": "الصورة مش موجودة"}, 404)
                return
            self.send_body(target.read_bytes(), job.get("image_mime") or "image/jpeg")
            return

        m = re.fullmatch(r"/projects/([a-z0-9\-]{1,60})\.zip", path)
        if m:
            meta, blob = project_zip(uid, m.group(1))
            if not blob:
                self.send_json({"error": "المشروع مش موجود"}, 404)
                return
            self.send_body(
                blob,
                "application/zip",
                200,
                {"Content-Disposition": 'attachment; filename="' + m.group(1) + '.zip"'},
            )
            return

        m = re.fullmatch(r"/projects/([a-z0-9\-]{1,60})/preview/(.+)", path)
        if m:
            meta = get_project(uid, m.group(1))
            rel = safe_rel_path(unquote(m.group(2)))
            if not meta or not rel or rel not in (meta.get("files") or []):
                self.send_json({"error": "الملف مش موجود"}, 404)
                return
            target = project_root(meta) / rel
            if not target.is_file():
                self.send_json({"error": "الملف مش موجود"}, 404)
                return
            ext = os.path.splitext(rel)[1].lower()
            ctype = CONTENT_TYPES.get(ext) or "text/plain; charset=utf-8"
            self.send_body(
                target.read_bytes(),
                ctype,
                200,
                {"Cache-Control": "no-store"},
            )
            return

        m = re.fullmatch(r"/projects/([a-z0-9\-]{1,60})", path)
        if m:
            html = project_page(uid, m.group(1))
            if html is None:
                self.send_json({"error": "المشروع مش موجود"}, 404)
                return
            self.send_body(html)
            return

        if path == "/api/status":
            self.send_json(
                {
                    "brain": brain(),
                    "model": brain_model_label(is_owner(user.get("username"))),
                    "modes": [
                        {"key": k, "name": MODES[k]["name"], "limits": MODES[k]["limits"]}
                        for k in MODE_ORDER
                    ],
                    "projects": len(list_projects(uid)),
                    "locked": HOSTED,
                    "hosted": HOSTED,
                    "user": {
                        "username": user.get("username"),
                        "email": user.get("email") or "",
                        "name": user.get("name") or user.get("username") or "",
                    },
                    "quota": quota_payload(uid, user),
                }
            )
            return
        if path == "/api/history":
            self.send_json({"messages": get_history(uid, 60)})
            return
        if path == "/api/memory":
            self.send_json({"facts": list_facts(uid)})
            return
        if path == "/api/projects":
            self.send_json({"projects": list_projects(uid)})
            return
        if path.startswith("/static/"):
            target = (STATIC_DIR / path[len("/static/"):]).resolve()
            if STATIC_DIR.resolve() in target.parents and target.is_file():
                self.send_static(target)
                return
        self.send_json({"error": "مش موجود"}, 404)

    # ---------- POST
    def do_POST(self):
        path = urlparse(self.path).path

        if path == "/login":
            self.handle_login()
            return
        if path == "/signup":
            self.handle_signup()
            return
        if path == ADMIN_PATH:
            self.handle_admin_post()
            return

        user = self.require_user()
        if not user:
            return
        uid = int(user["id"])

        if path == "/api/hiero/run":
            payload, code = hiero_api(user, self.read_json(limit=30_000_000))
            self.send_json(payload, code)
            return

        body = self.read_json()

        if path == "/api/chat":
            text = str(body.get("text") or "").strip()[:MAX_TEXT_CHARS]
            mode = str(body.get("mode") or "general")
            if mode not in MODES:
                mode = "general"
            image = body.get("image")
            if isinstance(image, dict):
                mime = str(image.get("mime") or "")
                data = str(image.get("data") or "")
                if mime in ("image/png", "image/jpeg", "image/webp", "image/gif") and data and len(data) <= 9_000_000:
                    image = {"mime": mime, "b64": data}
                else:
                    image = None
            else:
                image = None
            if not text and not image:
                self.send_json({"error": "الرسالة فاضية"}, 400)
                return
            blocked = quota_problem(uid, user.get("username"))
            if blocked:
                self.send_json(
                    {
                        "error": blocked,
                        "quota": quota_payload(uid, user),
                    },
                    429,
                )
                return
            translate_to = body.get("translate_to") or None
            save_message(uid, "user", text or "[صورة]")
            who = (user.get("name") or "").split(" ")[0] or ""
            reply, project, error = build_reply(
                uid, text, mode, translate_to, image, who, is_owner(user.get("username"))
            )
            save_message(uid, "assistant", reply, project["slug"] if project else None)
            self.send_json(
                {
                    "reply": reply,
                    "project": project,
                    "facts": list_facts(uid),
                    "mode": mode,
                    "brain": brain(),
                    "model": brain_model_label(is_owner(user.get("username"))),
                    "error": error,
                    "quota": quota_payload(uid, user),
                }
            )
            return

        if path == "/api/translate":
            text = str(body.get("text") or "").strip()[:MAX_TEXT_CHARS]
            target = str(body.get("to") or "English").strip()[:40]
            if not text:
                self.send_json({"error": "مفيش نص"}, 400)
                return
            if brain() != "demo":
                try:
                    out, _ = live_reply(uid, "ترجم النص ده:\n\n" + text, list_facts(uid), target, [])
                    self.send_json({"translation": out, "mode": "live"})
                    return
                except RuntimeError as e:
                    self.send_json(
                        {"translation": demo_translate(text), "mode": "demo", "error": str(e)}
                    )
                    return
            self.send_json(
                {"translation": demo_translate(text), "mode": "demo", "approximate": True}
            )
            return

        if path == "/api/memory/add":
            fact = str(body.get("fact") or "").strip()[:500]
            if not fact:
                self.send_json({"error": "الحقيقة فاضية"}, 400)
                return
            add_fact(uid, fact)
            self.send_json({"facts": list_facts(uid)})
            return

        if path == "/api/memory/delete":
            try:
                delete_fact(uid, body.get("id"))
            except Exception:
                pass
            self.send_json({"facts": list_facts(uid)})
            return

        if path == "/api/memory/clear":
            clear_facts(uid)
            self.send_json({"facts": []})
            return

        if path == "/api/history/clear":
            clear_history(uid)
            self.send_json({"ok": True})
            return

        if path == "/api/projects/delete":
            slug = str(body.get("slug") or "")
            ok = delete_project(uid, slug)
            self.send_json({"ok": ok, "projects": list_projects(uid)})
            return

        self.send_json({"error": "مش موجود"}, 404)

    # ---------- الدخول والتسجيل
    def handle_login(self):
        ip = self.client_ip()
        key = "login:" + ip
        locked = login_locked_for(key)
        if locked:
            self.send_body(login_page(lock_message(locked)), code=429)
            return
        form = self.read_form()
        username = normalize_username(form.get("username"))
        password = form.get("password") or ""
        user = get_user_by_username(username) if username else None

        ok = False
        if user and user.get("pw_hash"):
            ok = verify_password(password, user["pw_hash"])
        else:
            burn_password_time()

        if not ok:
            delay = login_failed(key)
            if delay:
                time.sleep(delay)
            locked = login_locked_for(key)
            self.send_body(
                login_page(
                    lock_message(locked) if locked else "اسم المستخدم أو الباسورد غلط.",
                    username=username,
                ),
                code=429 if locked else 401,
            )
            return

        if user.get("disabled"):
            self.send_body(
                login_page("الحساب ده متوقف. كلم صاحب الموقع.", username=username),
                code=403,
            )
            return

        login_succeeded(key)
        touch_login(int(user["id"]))
        cookie = self.cookie_header(COOKIE_USER, make_session("u", int(user["id"]), SESSION_TTL), SESSION_TTL)
        self.send_redirect("/", {"Set-Cookie": cookie})

    def handle_signup(self):
        ip = self.client_ip()
        key = "signup:" + ip
        locked = login_locked_for(key)
        if locked:
            self.send_body(signup_page(lock_message(locked)), code=429)
            return
        if not signup_allowed(ip):
            self.send_body(
                signup_page("عملت حسابات كتير من الشبكة دي النهاردة. جرّب تاني بكرة."),
                code=429,
            )
            return
        form = self.read_form()
        username = normalize_username(form.get("username"))
        password = form.get("password") or ""
        password2 = form.get("password2") or ""
        email = normalize_email(form.get("email"))

        problem = username_problem(username)
        if not problem:
            if password != password2:
                problem = "الباسوردين مش زي بعض."
            else:
                problem = password_problem(password)
        if not problem and email and not valid_email(email):
            problem = "الإيميل مش صحيح (أو سيبه فاضي)."
        if problem:
            login_failed(key)
            self.send_body(signup_page(problem, username, email), code=400)
            return

        if count_users() >= MAX_USERS:
            self.send_body(
                signup_page("الموقع واصل أقصى عدد حسابات. جرّب تاني بعدين.", username, email),
                code=403,
            )
            return

        uid = create_user(username, username, "password", hash_password(password), email or None)
        if uid is None:
            login_failed(key)
            self.send_body(
                signup_page("اسم المستخدم ده محجوز. جرّب اسم تاني، أو ادخل لو هو حسابك.", username, email),
                code=409,
            )
            return

        signup_count(ip)
        login_succeeded(key)
        touch_login(int(uid))
        cookie = self.cookie_header(COOKIE_USER, make_session("u", int(uid), SESSION_TTL), SESSION_TTL)
        self.send_redirect("/", {"Set-Cookie": cookie})

    # ---------- الأدمن
    def handle_admin_post(self):
        if not ADMIN_PASSWORD:
            self.send_json({"error": "مش موجود"}, 404)
            return
        ip = self.client_ip()
        form = self.read_form()
        action = (form.get("action") or "").strip()

        if action == "login":
            key = "admin:" + ip
            locked = login_locked_for(key)
            if locked:
                self.send_body(admin_login_page(lock_message(locked)), code=429)
                return
            password = form.get("password") or ""
            if hmac.compare_digest(password.encode("utf-8"), ADMIN_PASSWORD.encode("utf-8")):
                login_succeeded(key)
                token = make_session("a", "admin", ADMIN_SESSION_TTL)
                cookie = self.cookie_header(COOKIE_ADMIN, token, ADMIN_SESSION_TTL)
                self.send_redirect(ADMIN_PATH, {"Set-Cookie": cookie})
                return
            delay = login_failed(key)
            if delay:
                time.sleep(delay)
            locked = login_locked_for(key)
            self.send_body(
                admin_login_page(lock_message(locked) if locked else "الباسورد غلط."),
                code=429 if locked else 401,
            )
            return

        token = self.current_admin()
        if token is None:
            self.send_redirect(ADMIN_PATH)
            return
        csrf = form.get("csrf") or ""
        if not hmac.compare_digest(csrf, admin_csrf(token)):
            self.send_redirect(ADMIN_PATH)
            return

        msg = ""
        error = ""
        new_credentials = None
        try:
            target = int(form.get("id") or 0)
        except ValueError:
            target = 0

        target_user = get_user(target) if target > 0 else None
        if action in ("disable", "enable", "delete", "reset_password"):
            if not target_user:
                error = "المستخدم مش موجود."
            elif action == "delete":
                purge_user(target)
                msg = "اتمسح المستخدم وكل بياناته."
            elif action == "reset_password":
                # بنولّد باسورد جديد، بنحفظ هاش بس، وبنعرضه مرة واحدة هنا للأدمن.
                fresh = random_password(12)
                set_user_password(target, fresh)
                new_credentials = {"username": target_user.get("username"), "password": fresh}
                msg = "اتعمل باسورد جديد. ابعتهوله دلوقتي."
            else:
                set_user_disabled(target, action == "disable")
                msg = "اتوقف المستخدم." if action == "disable" else "اتشغّل المستخدم."
        else:
            error = "طلب غير معروف."

        rows = users_overview()
        self.send_body(
            admin_page(
                rows, admin_csrf(token), message=msg, error=error, new_credentials=new_credentials
            )
        )


def main():
    problem = startup_config_error()
    if problem:
        sys.stderr.write("\n  خطأ في الإعداد: " + problem + "\n  السيرفر اتوقف.\n\n")
        sys.stderr.flush()
        sys.exit(1)
    init_db()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    mode = "Gemini (" + gemini_model_label() + ")" if brain() == "gemini" else (
        "OpenAI (" + model_name() + ")" if brain() == "openai" else "تجريبي (من غير مفتاح)")
    print("")
    print("  ============================================")
    print("   SAEED AI — v3 (حسابات + صفحة أدمن)")
    print("  ============================================")
    print("   افتح المتصفح على:  http://127.0.0.1:" + str(PORT))
    print("   الوضع: " + mode)
    print("   الحسابات: " + ("مفعّلة (الموقع منشور)" if HOSTED else "مقفولة (نسخة محلية على جهازك)"))
    print("   الداتا: " + ("Postgres (DATABASE_URL)" if USING_PG else DB_PATH.name + " + فولدر projects/"))
    print("   حد الرسايل: " + str(DAILY_MESSAGE_LIMIT) + " للمستخدم في اليوم · "
          + (str(GLOBAL_DAILY_LIMIT) if GLOBAL_DAILY_LIMIT else "مفتوح") + " للموقع كله")
    if HOSTED and ADMIN_PASSWORD:
        print("   صفحة الأدمن: " + ADMIN_PATH)
        if ADMIN_PASSWORD_SOURCE == "ACCESS_PASSWORD":
            sys.stderr.write(
                "  تنبيه: ADMIN_PASSWORD مش متحدد، فبنستخدم ACCESS_PASSWORD كباسورد أدمن. "
                "الأفضل تحط ADMIN_PASSWORD طويل في متغيرات البيئة.\n"
            )
        if len(ADMIN_PASSWORD) < 10:
            sys.stderr.write("  تنبيه: باسورد الأدمن قصير (" + str(len(ADMIN_PASSWORD)) + " حرف). غيّره لباسورد طويل.\n")
    print(
        "   الجلسات: "
        + ("سر مؤقت (SESSION_SECRET مش متحدد)" if SESSION_SECRET_EPHEMERAL else "سر دائم (SESSION_SECRET)")
        + " · صلاحية " + str(SESSION_DAYS) + " يوم"
    )
    if SESSION_SECRET_EPHEMERAL:
        sys.stderr.write("  تنبيه: SESSION_SECRET مش متحدد، فأي إعادة تشغيل هتلغي الجلسات الحالية.\n")
    print("   للإيقاف: Ctrl + C")
    print("  ============================================")
    print("")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  تم الإيقاف.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
