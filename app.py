#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SAEED AI — مساعد شخصي شغال على جهازك
=====================================
شات + ذاكرة دايمة + صوت + ترجمة + بناء مشاريع كاملة تحفظها على الديسك.

مفيش أي مكتبة خارجية: بايثون بس. مش محتاج pip install.

التشغيل:
    python3 app.py          (ويندوز: python app.py)
وبعدين افتح:  http://127.0.0.1:8000

الإعدادات في ملف .env (اختياري):
    OPENAI_API_KEY=sk-...     مفتاح OpenAI (من غيره البرنامج شغال وضع تجريبي)
    ACCESS_PASSWORD=...       باسورد بسيط لو هتنشر الموقع على النت
    PORT=8000                 البورت
"""

import hashlib
import hmac
import io
import json
import os
import random
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DB_PATH = BASE_DIR / "saeed_ai.db"
PROJECTS_DIR = BASE_DIR / "projects"
META_DIR = PROJECTS_DIR / "_meta"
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


ACCESS_PASSWORD = env("ACCESS_PASSWORD")
AUTH_COOKIE = "saeed_auth"

try:
    PORT = int(env("PORT") or 8000)
except ValueError:
    PORT = 8000
# على الاستضافة المنصة بتحدد PORT، وساعتها لازم نسمع على كل العناوين
HOST = env("HOST") or ("0.0.0.0" if env("PORT") else "127.0.0.1")


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


# =================================================================== التخزين
def db():
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    META_DIR.mkdir(parents=True, exist_ok=True)
    with db() as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS facts ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " fact TEXT NOT NULL UNIQUE,"
            " created_at TEXT NOT NULL)"
        )
        con.execute(
            "CREATE TABLE IF NOT EXISTS messages ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " role TEXT NOT NULL,"
            " content TEXT NOT NULL,"
            " created_at TEXT NOT NULL,"
            " project TEXT)"
        )
        try:  # قاعدة بيانات قديمة: نضيف العمود لو مش موجود
            con.execute("ALTER TABLE messages ADD COLUMN project TEXT")
        except sqlite3.OperationalError:
            pass


# =================================================================== الذاكرة
def list_facts():
    with db() as con:
        rows = con.execute("SELECT id, fact, created_at FROM facts ORDER BY id").fetchall()
    return [{"id": r["id"], "fact": r["fact"], "created_at": r["created_at"]} for r in rows]


def add_fact(fact):
    fact = fact.strip(" .،,!")
    if not fact:
        return False
    with db() as con:
        cur = con.execute(
            "INSERT OR IGNORE INTO facts (fact, created_at) VALUES (?, ?)", (fact, now_str())
        )
        return cur.rowcount > 0


def delete_fact(fact_id):
    with db() as con:
        con.execute("DELETE FROM facts WHERE id = ?", (int(fact_id),))


def clear_facts():
    with db() as con:
        con.execute("DELETE FROM facts")


def save_message(role, content, project=None):
    with db() as con:
        con.execute(
            "INSERT INTO messages (role, content, created_at, project) VALUES (?, ?, ?, ?)",
            (role, content, now_str(), project),
        )


def get_history(limit=60):
    with db() as con:
        rows = con.execute(
            "SELECT role, content, created_at, project FROM messages ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "role": r["role"],
            "content": r["content"],
            "created_at": r["created_at"],
            "project": r["project"],
        }
        for r in reversed(rows)
    ]


def clear_history():
    with db() as con:
        con.execute("DELETE FROM messages")


# =================================================================== المشاريع
def slugify(name):
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:30]
    if not base:
        # اسم عربي: نعمل سلاج ثابت مقروء منه جزء
        base = "project-" + hashlib.sha1((name or "x").encode("utf-8")).hexdigest()[:5]
    return base


def unique_slug(name):
    base = slugify(name)
    slug, i = base, 2
    while (PROJECTS_DIR / slug).exists() or (META_DIR / (slug + ".json")).exists():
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


def create_project(name, files, source="demo", slug_hint=None):
    """يحفظ المشروع على الديسك ويرجع بياناته، أو None لو مفيش ملفات سليمة."""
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
    if not clean:
        return None

    name = (name or "مشروع جديد").strip()[:80]
    slug = unique_slug(slug_hint or name)
    root = PROJECTS_DIR / slug
    for path, content in clean.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    meta = {
        "slug": slug,
        "name": name,
        "created_at": now_str(),
        "source": source,
        "files": sorted(clean),
    }
    META_DIR.mkdir(parents=True, exist_ok=True)
    (META_DIR / (slug + ".json")).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return meta


def list_projects():
    META_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for f in sorted(META_DIR.glob("*.json")):
        try:
            meta = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not (PROJECTS_DIR / meta.get("slug", "")).is_dir():
            continue
        out.append(meta)
    out.sort(key=lambda m: m.get("created_at", ""), reverse=True)
    return out


def get_project(slug):
    if not re.fullmatch(r"[a-z0-9\-]{1,60}", slug or ""):
        return None
    meta_path = META_DIR / (slug + ".json")
    if not meta_path.is_file():
        return None
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def read_project_files(slug):
    meta = get_project(slug)
    if not meta:
        return None, {}
    root = PROJECTS_DIR / slug
    files = {}
    for rel in meta.get("files", []):
        target = root / rel
        try:
            files[rel] = target.read_text(encoding="utf-8", errors="replace")
        except OSError:
            files[rel] = ""
    return meta, files


def delete_project(slug):
    meta = get_project(slug)
    if not meta:
        return False
    root = PROJECTS_DIR / slug
    if root.is_dir():
        for child in sorted(root.rglob("*"), reverse=True):
            try:
                child.unlink() if child.is_file() else child.rmdir()
            except OSError:
                pass
        try:
            root.rmdir()
        except OSError:
            pass
    try:
        (META_DIR / (slug + ".json")).unlink()
    except OSError:
        pass
    return True


def project_zip(slug):
    meta, files = read_project_files(slug)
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
        "تقدر تشوف الكود كله وتنزّل zip من صفحة المشاريع." + tail
    )
    if with_code:
        _, stored = read_project_files(meta["slug"])
        main = "index.html" if "index.html" in stored else (meta["files"][0] if meta["files"] else None)
        code = (stored.get(main) or "").strip("\n") if main else ""
        if code:
            if len(code) > 6000:
                code = code[:6000] + "\n... (الباقي في الملف)"
            text += "\n\nده كود " + main + " كامل، وزر النسخ جنبه:\n```" + main + "\n" + code + "\n```"
    return text


# =================================================================== المخ التجريبي
SAVE_PATTERNS = [
    (r"^(?:افتكر|افتكرى|احفظ|خلي\s*بالك|سجّل|سجل)\s+(?:إن|ان|انه|أن|إنّ|انّ)?\s*(.+)$", "{}"),
    (r"^(?:انا\s+)?اسمي\s+(.+)$", "اسمك {}"),
    (r"^(?:انا\s+)?ساكن\s+(?:في|ف)\s*(.+)$", "ساكن في {}"),
    (r"^(?:انا\s+)?بحب\s+(.+)$", "بتحب {}"),
    (r"^(?:انا\s+)?بشتغل\s+(.+)$", "بتشتغل {}"),
    (r"^(?:انا\s+)?شغال\s+(?:في|ف)\s*(.+)$", "بتشتغل في {}"),
    (r"^(?:انا\s+)?مشروعي\s+(.+)$", "مشروعك {}"),
    (r"^(?:انا\s+)?عندي\s+(.+)$", "عندك {}"),
]

RECALL_WORDS = ["فاكرة", "فاكر", "افتكر ايه", "افتكر إيه", "ذاكرتك", "ذاكرة", "تعرف عني", "بتعرف عني", "حفظت ايه", "حفظت إيه"]
GREET_WORDS = ["ازيك", "إزيك", "ازايك", "أهلا", "اهلا", "هاي", "هلا", "السلام", "صباح", "مساء", "hello", "hi"]
THANKS_WORDS = ["شكرا", "شكرًا", "تسلم", "ميرسي", "thanks"]
WHO_WORDS = ["انت مين", "إنت مين", "مين انت", "مين إنت", "عرفني بنفسك"]
CAP_WORDS = ["بتعرف تعمل", "تقدر تعمل", "بتعمل ايه", "بتعملي ايه", "امكانيات", "إمكانيات", "بتقدر"]

FALLBACKS = [
    "أنا دلوقتي في الوضع التجريبي، يعني بردود جاهزة من غير ذكاء حقيقي. عشان أرد عليك بذكاء فعلي، حط مفتاح OpenAI في ملف .env (الخطوات في ملف «خطوات التشغيل»).\n\nاللي بيشتغل دلوقتي: أحفظ حقائق عنك، أبني مشاريع كاملة وأحفظها على جهازك، أرد صوتيًا، وأترجم. جرّب: «اعملي لعبة تخمين».",
    "سؤالك ده محتاج الذكاء الحقيقي، وده محتاج مفتاح OpenAI في ملف .env. لحد ساعتها أنا شغال تجريبي.\n\nبس أقدر أعمل حاجات مفيدة دلوقتي: قولي «اعملي آلة حاسبة» أو «اعملي صفحة تعريفية» وهتلاقي مشروع كامل في صفحة المشاريع.",
    "معلش، الوضع التجريبي محدود في الكلام. بس في الشغل: أقدر أبني لك مشاريع جاهزة وأحفظها على الديسك. جرّب «اعملي قائمة مهام».",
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


def demo_reply(text, facts):
    """يرجع (الرد، المشروع أو None)."""
    t = text.strip()
    low = t.lower().strip(" .،,!")

    if re.search(r"(امسح|مسح|شيل)\s+(ال)?ذاكرة", t):
        clear_facts()
        return "مسحت الذاكرة كلها. مبقاش فاضل أي حاجة محفوظة عنك.", None

    for pattern, template in SAVE_PATTERNS:
        m = re.match(pattern, low)
        if m:
            raw = m.group(1).strip(" .،,!")
            if len(raw) < 2:
                continue
            fact = template.format(raw)
            added = add_fact(fact)
            if added:
                return (
                    "تمام، حفظت: «" + fact + "»\n"
                    "هفضل فاكرة الحاجة دي معاك، وهتلاقيها في لوحة الذاكرة. قولي «إيه اللي فاكره عني؟» في أي وقت.",
                    None,
                )
            return "الحاجة دي محفوظة عندي أصلًا: «" + fact + "»", None

    if any(w in t for w in RECALL_WORDS):
        if not facts:
            return "لسه مفيش حاجة محفوظة عنك. قولي «اسمي …» أو «افتكر إن …» وأنا أسجلها على طول.", None
        lines = "\n".join("- " + f["fact"] for f in facts)
        return "دي الحقائق اللي محفوظة عنك:\n" + lines, None

    # طلب كود / مشروع
    if any(w in low for w in PROJECT_TRIGGER):
        name, files, hint = demo_project(text)
        meta = create_project(name, files, "demo", hint)
        if meta:
            return project_reply_text(meta, demo=True), meta

    if any(w in low for w in GREET_WORDS) and len(low) < 30:
        return (
            "أهلًا يا سعيد، أنا SAEED AI، مساعدك الشخصي.\n"
            "جرّب تقولي «اسمي سعيد» أو «اعملي لعبة تخمين» وشوف الشغل بيحصل.",
            None,
        )

    if any(w in low for w in THANKS_WORDS):
        return "العفو يا سعيد، موجود في أي وقت.", None

    if any(w in low for w in WHO_WORDS):
        return (
            "أنا SAEED AI: نسخة شغالة على جهازك.\n"
            "فيه شات، وذاكرة دايمة بتفضل معاك، ومايك ورد صوتي، ووضع ترجمة، وأقدر أبني مشاريع كاملة وأحفظها على الديسك.\n"
            "دلوقتي أنا في الوضع التجريبي؛ لما تحط مفتاح OpenAI في ملف .env هبقى أكتب كود من الصفر على طلبك وأرد بذكاء حقيقي.",
            None,
        )

    if any(w in low for w in CAP_WORDS):
        return (
            "اللي أقدر أعمله:\n"
            "• أحفظ حقائق عنك وأفكرك بيها («افتكر إن …»)\n"
            "• أبني مشاريع كاملة (لعبة، حاسبة، قائمة مهام، صفحة تعريفية…) وأحفظها في فولدر projects وتنزّلها zip من صفحة المشاريع\n"
            "• تكلّمني بالمايك وأنا أرد صوتيًا\n"
            "• وضع الترجمة للردود أو لأي رسالة\n"
            "ولما تحط مفتاح OpenAI، أقدر أكتب أي كود أو مشروع من وصفك انت.",
            None,
        )

    if "مفتاح" in t or ".env" in t:
        return (
            "المفتاح بيتحط في ملف .env جنب app.py، في السطر:\n"
            "OPENAI_API_KEY=sk-...\n"
            "بعد ما تحفظ الملف، اقفل السيرفر بـ Ctrl+C وشغّله تاني. متبعتش المفتاح لأي حد ولا تكتبه في الشات.",
            None,
        )

    return random.choice(FALLBACKS), None


# =================================================================== المخ الحقيقي
SYSTEM_PROMPT = (
    "انت «SAEED AI»، مساعد شخصي بيشتغل على جهاز صاحبه. بتتكلم مصري بسيط وودود ومختصر.\n"
    "المستخدم اسمه سعيد وهو من مصر.\n"
    "قواعد: ردودك قصيرة ومفيدة، من غير مقدمات طويلة ولا حشو. "
    "لو فيه حقائق محفوظة عنه استخدمها لو ليها علاقة بالسؤال. "
    "لو مش عارف حاجة قول مش عارف. متخترعش معلومات."
)

PROJECT_JSON_RULES = (
    "\n\nقدرة إضافية مهمة: لو المستخدم طلب منك كود أو مشروع أو لعبة أو صفحة أو برنامج، "
    "ابني المشروع كامل وشغال، وردّك يكون JSON صحيح بالشكل ده بالظبط ومن غير أي كلام برّاه:\n"
    '{"reply":"شرح قصير بالمصري عن المشروع وإزاي يشغله","project":{"name":"اسم قصير","files":[{"path":"index.html","content":"..."}]}}\n'
    "قواعد المشروع: كل ملف كامل وشغال من أول مرة، مسارات بسيطة (من غير .. ولا / في الأول)، "
    "أقصى 12 ملف، وكل ملف أقل من 60000 حرف، وضيف README.md فيه طريقة التشغيل. "
    'لو الطلب مش طلب كود، ردّك يكون JSON بالشكل ده بس: {"reply":"..."}.\n'
    "واهتم إن الـ JSON يكون صالح: استخدم \\n للأسطر الجديدة جوه النصوص ومتعملش أسطر حقيقية جوه النص."
)


def extract_json(raw):
    text = raw.strip()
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


def live_reply(text, facts, translate_to=None, hist=None):
    """يرجع (الرد، المشروع أو None)."""
    key = api_key()
    if not key:
        raise RuntimeError("no-key")
    system = SYSTEM_PROMPT
    if facts:
        system += "\n\nحقائق محفوظة عن المستخدم:\n" + "\n".join("- " + f["fact"] for f in facts)
    if translate_to:
        system += "\n\nاكتب ردك كله باللغة " + translate_to + "، من غير أي شرح إضافي."
    else:
        system += PROJECT_JSON_RULES

    msgs = [{"role": "system", "content": system}]
    for m in (hist or [])[-10:]:
        if m["role"] in ("user", "assistant"):
            msgs.append({"role": m["role"], "content": m["content"]})
    msgs.append({"role": "user", "content": text})

    payload = {"model": model_name(), "messages": msgs, "temperature": 0.6, "max_tokens": 3000}
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            body = json.loads(e.read().decode("utf-8", "replace"))
            detail = ((body.get("error") or {}).get("message") or "")
        except Exception:
            pass
        raise RuntimeError(("HTTP " + str(e.code) + " " + detail).strip()[:250])
    except Exception as e:
        raise RuntimeError(str(e)[:250])

    try:
        raw = data["choices"][0]["message"]["content"].strip()
    except Exception:
        raise RuntimeError("رد غير متوقع من OpenAI")

    if translate_to:
        return raw, None

    parsed = extract_json(raw)
    if not isinstance(parsed, dict):
        return raw, None

    reply = str(parsed.get("reply") or "").strip()
    project = None
    spec = parsed.get("project")
    if isinstance(spec, dict) and spec.get("files"):
        meta = create_project(spec.get("name") or "مشروع جديد", spec.get("files"), "openai")
        if meta:
            project = meta
            reply = (reply or "تم.") + "\n\n" + project_reply_text(meta, demo=False, with_code=False)
    return (reply or raw), project


def build_reply(text, translate_to=None):
    """يرجع (الرد، المشروع، رسالة الخطأ)."""
    facts = list_facts()
    if api_key():
        try:
            reply, project = live_reply(text, facts, translate_to, get_history(20))
            return reply, project, None
        except RuntimeError as e:
            reply, project = demo_reply(text, facts)
            if translate_to:
                reply = demo_translate(reply)
            warn = (
                "مفتاح OpenAI مش شغال (" + str(e) + ").\n"
                "هرد عليك بالوضع التجريبي لحد ما تظبط المفتاح في ملف .env.\n\n"
            )
            return warn + reply, project, str(e)
    reply, project = demo_reply(text, facts)
    if translate_to:
        reply = "ترجمة تجريبية تقريبية (من غير مفتاح):\n" + demo_translate(reply)
    return reply, project, None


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
  .logo{display:flex;align-items:center;gap:10px;font-weight:800;font-size:15px}
  .logo i{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;
          font-style:normal;background:linear-gradient(135deg,var(--accent),#3b82f6);color:#06222a}
  nav a{color:var(--muted);text-decoration:none;margin-inline-start:16px;font-size:13px}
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
  .btn{font:inherit;font-size:12.5px;padding:7px 13px;border-radius:9px;cursor:pointer;
       border:1px solid var(--accent);background:var(--accent);color:#04212b;
       text-decoration:none;font-weight:700;display:inline-block}
  .btn.ghost{background:transparent;color:var(--text);border-color:var(--border)}
  .btn.danger{background:transparent;color:#f87171;border-color:#7f1d1d}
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
  .login{max-width:360px;margin:12vh auto;background:var(--surface);border:1px solid var(--border);
         border-radius:16px;padding:26px}
  .login input{width:100%;padding:11px;border-radius:10px;border:1px solid var(--border);
               background:#0b0f14;color:var(--text);font:inherit;margin:10px 0 14px}
  .err{color:#f87171;font-size:13px}
</style>
</head>
<body>
<header>
  <div class="logo"><i>S</i> SAEED AI</div>
  <nav>__NAV__</nav>
</header>
<div class="wrap">
__BODY__
</div>
</body>
</html>
"""


def page(title, body):
    nav = '<a href="/">الشات</a><a href="/projects">المشاريع</a>'
    if ACCESS_PASSWORD:
        nav += '<a href="/logout">خروج</a>'
    return (
        PAGE_HEAD.replace("__TITLE__", escape(title))
        .replace("__NAV__", nav)
        .replace("__BODY__", body)
    )


def projects_page():
    items = list_projects()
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
        src = "مكتوب بمفتاح OpenAI" if p.get("source") == "openai" else "قالب الوضع التجريبي"
        cards.append(
            '<div class="proj">'
            '<div class="phead"><div>'
            "<h3>" + escape(p.get("name", "")) + "</h3>"
            '<div class="meta">' + escape(p.get("created_at", "")) + " · "
            + str(len(p.get("files", []))) + " ملف · " + escape(src) + "</div>"
            "</div><div>"
            '<a class="btn" href="/projects/' + escape(p["slug"]) + '.zip">نزّل zip</a> '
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
        '<p class="sub">' + str(len(items)) + ' مشروع محفوظ على جهازك في فولدر projects. '
        "تقدر تنزّل أي واحد zip أو تشوف كوده.</p>"
        + "".join(cards) + script
    )
    return page("المشاريع", body)


def project_page(slug):
    meta, files = read_project_files(slug)
    if not meta:
        return None
    blocks = []
    for rel, content in files.items():
        blocks.append(
            '<div class="file">'
            '<div class="fhead"><span>' + escape(rel) + "</span>"
            '<button onclick="copyFile(this)">نسخ</button></div>'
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
    body = (
        "<h1>" + escape(meta.get("name", "")) + "</h1>"
        '<p class="sub">' + escape(meta.get("created_at", "")) + " · "
        + str(len(files)) + ' ملف · على الديسك في projects/' + escape(slug) + "</p>"
        '<p><a class="btn" href="/projects/' + escape(slug) + '.zip">نزّل zip</a> '
        '<a class="btn ghost" href="/projects">كل المشاريع</a></p>'
        + "".join(blocks) + script
    )
    return page(meta.get("name", "مشروع"), body)


def login_page(error=""):
    err = '<p class="err">' + escape(error) + "</p>" if error else ""
    body = (
        '<div class="login">'
        "<h1>تسجيل الدخول</h1>"
        '<p class="sub">الموقع ده عليه باسورد عشان مفتاحك ما يتصرفش من حد تاني.</p>'
        + err +
        '<form method="post" action="/login">'
        '<input type="password" name="password" placeholder="الباسورد" autofocus>'
        '<button class="btn" type="submit">دخول</button>'
        "</form></div>"
    )
    return page("تسجيل الدخول", body)


# =================================================================== السيرفر
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}


def auth_token():
    return hashlib.sha256(("saeed-ai::" + ACCESS_PASSWORD).encode("utf-8")).hexdigest()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SAEEDAI/1.1"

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

    def read_raw_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 5_000_000:
            return ""
        return self.rfile.read(length).decode("utf-8", "replace")

    def read_json(self):
        raw = self.read_raw_body()
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except Exception:
            return {}

    # ---------- الحماية
    def is_authed(self):
        if not ACCESS_PASSWORD:
            return True
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            if "=" in part:
                key, value = part.split("=", 1)
                if key.strip() == AUTH_COOKIE and hmac.compare_digest(value.strip(), auth_token()):
                    return True
        return False

    def gate(self, path):
        """يرجع True لو الطلب اتوقف هنا (محتاج تسجيل دخول)."""
        if self.is_authed() or path in ("/login", "/logout", "/api/status"):
            return False
        if path.startswith("/api/"):
            self.send_json({"error": "محتاج تسجيل دخول"}, 401)
        else:
            self.send_redirect("/login")
        return True

    # ---------- GET
    def do_GET(self):
        path = urlparse(self.path).path
        if self.gate(path):
            return

        if path == "/login":
            self.send_body(login_page())
            return
        if path == "/logout":
            self.send_redirect(
                "/login",
                {"Set-Cookie": AUTH_COOKIE + "=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"},
            )
            return
        if path in ("/", "/index.html"):
            self.send_static(STATIC_DIR / "index.html")
            return
        if path == "/projects":
            self.send_body(projects_page())
            return

        m = re.fullmatch(r"/projects/([a-z0-9\-]{1,60})\.zip", path)
        if m:
            meta, blob = project_zip(m.group(1))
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

        m = re.fullmatch(r"/projects/([a-z0-9\-]{1,60})", path)
        if m:
            html = project_page(m.group(1))
            if html is None:
                self.send_json({"error": "المشروع مش موجود"}, 404)
                return
            self.send_body(html)
            return

        if path == "/api/status":
            self.send_json(
                {
                    "mode": "live" if api_key() else "demo",
                    "model": model_name() if api_key() else None,
                    "projects": len(list_projects()),
                    "locked": bool(ACCESS_PASSWORD),
                }
            )
            return
        if path == "/api/history":
            self.send_json({"messages": get_history(60)})
            return
        if path == "/api/memory":
            self.send_json({"facts": list_facts()})
            return
        if path == "/api/projects":
            self.send_json({"projects": list_projects()})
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
        if self.gate(path):
            return

        if path == "/login":
            raw = self.read_raw_body()
            password = ""
            if raw.startswith("{"):
                try:
                    password = str(json.loads(raw).get("password") or "")
                except Exception:
                    password = ""
            else:
                password = (parse_qs(raw).get("password") or [""])[0]
            if ACCESS_PASSWORD and hmac.compare_digest(password, ACCESS_PASSWORD):
                self.send_redirect(
                    "/",
                    {
                        "Set-Cookie": AUTH_COOKIE + "=" + auth_token()
                        + "; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax"
                    },
                )
                return
            time.sleep(0.4)
            self.send_body(login_page("الباسورد غلط، جرّب تاني."), code=401)
            return

        body = self.read_json()

        if path == "/api/chat":
            text = str(body.get("text") or "").strip()
            if not text:
                self.send_json({"error": "الرسالة فاضية"}, 400)
                return
            translate_to = body.get("translate_to") or None
            save_message("user", text)
            reply, project, error = build_reply(text, translate_to)
            save_message("assistant", reply, project["slug"] if project else None)
            self.send_json(
                {
                    "reply": reply,
                    "project": project,
                    "facts": list_facts(),
                    "mode": "live" if api_key() else "demo",
                    "error": error,
                }
            )
            return

        if path == "/api/translate":
            text = str(body.get("text") or "").strip()
            target = str(body.get("to") or "English").strip()
            if not text:
                self.send_json({"error": "مفيش نص"}, 400)
                return
            if api_key():
                try:
                    out, _ = live_reply("ترجم النص ده:\n\n" + text, list_facts(), target, [])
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
            fact = str(body.get("fact") or "").strip()
            if not fact:
                self.send_json({"error": "الحقيقة فاضية"}, 400)
                return
            add_fact(fact)
            self.send_json({"facts": list_facts()})
            return

        if path == "/api/memory/delete":
            try:
                delete_fact(body.get("id"))
            except Exception:
                pass
            self.send_json({"facts": list_facts()})
            return

        if path == "/api/memory/clear":
            clear_facts()
            self.send_json({"facts": []})
            return

        if path == "/api/history/clear":
            clear_history()
            self.send_json({"ok": True})
            return

        if path == "/api/projects/delete":
            slug = str(body.get("slug") or "")
            ok = delete_project(slug)
            self.send_json({"ok": ok, "projects": list_projects()})
            return

        self.send_json({"error": "مش موجود"}, 404)


def main():
    init_db()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    mode = "متصل بـ OpenAI (" + model_name() + ")" if api_key() else "تجريبي (من غير مفتاح)"
    print("")
    print("  ============================================")
    print("   SAEED AI — النسخة الكاملة (ويب)")
    print("  ============================================")
    print("   افتح المتصفح على:  http://127.0.0.1:" + str(PORT))
    print("   الوضع: " + mode)
    print("   الداتا: " + DB_PATH.name + "  +  فولدر projects/")
    print("   الحماية: " + ("باسورد مفعّل (ACCESS_PASSWORD)" if ACCESS_PASSWORD else "من غير باسورد (محلي بس)"))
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
