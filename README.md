# SAEED AI — v3

مساعد شخصي: شات، ذاكرة دايمة، صوت، ترجمة، سبع أنماط تخصصية (هندسة، طب، محاسبة، برمجة)، وملفات جاهزة: مشاريع كود، رسمات DXF تفتح في أوتوكاد، وجداول إكسل للمقايسات.

النسخة دي بقت **موقع بحسابات**: أي حد يعمل حساب، كل واحد له ذاكرته ومشاريعه لوحده، وصفحة أدمن لصاحب الموقع بس.

A personal AI assistant with real user accounts, an admin page, and per-user isolation. Arabic-first UI (RTL), stdlib-only Python, DXF/Excel output, seven domain modes.

---

## عربي

### الجديد في v3
- **حسابات**: اسم مستخدم وباسورد (مشفّر PBKDF2 بملح لكل مستخدم). الإيميل اختياري في التسجيل.
- **عزل كامل**: ذاكرة كل مستخدم ومحادثاته ومشاريعه في مكانه لوحده. مفيش حد يشوف حاجة حد.
- **صفحة أدمن** على مسار خاص بيك، بباسورد لوحده: بتشوف كل اللي سجلوا (الاسم، الإيميل، الطريقة، وقت التسجيل، آخر دخول، عدد الرسايل)، وتوقف أو تحذف أي مستخدم.
- **حد استهلاك**: حد رسايل يومي لكل مستخدم + حد للموقع كله، عشان مفتاحك ما يتصرفش.
- **Postgres اختياري**: لو حطيت `DATABASE_URL` الحسابات بتتحفظ في قاعدة بيانات حقيقية (Neon/Supabase مجانًا). من غيره SQLite محلي.
- كل القديم زي ما هو: الأنماط السبعة، DXF، إكسل، الصور، الصوت، الترجمة، الواجهة العربي.

### على جهازك (زي الأول بالظبط)
```bash
python app.py
# افتح: http://127.0.0.1:8000
```
من غير `PORT` ومن غير باسورد أدمن، البرنامج بيفتح على طول من غير تسجيل دخول، والداتا في `saeed_ai.db` ومشاريعك في `projects/`.

عايز ردود بذكاء حقيقي؟ حط `GEMINI_API_KEY` في `.env` (انسخ `.env.example` وغيّر اسمه).

### على النت (Render)
كل الخطوات في `docs/DEPLOY-RENDER-AR.md`. المختصر:

| المتغير | إلزامي؟ | إيه هو |
|---|---|---|
| `GEMINI_API_KEY` | لو عايز ردود حقيقية | مفتاح Gemini |
| `ADMIN_PASSWORD` | **إلزامي** مع مفتاح | باسورد صفحة الأدمن (12 حرف+) |
| `SESSION_SECRET` | إلزامي | نص عشوائي طويل لتوقيع الجلسات |
| `ADMIN_PATH` | مستحسن | مسار صفحة الأدمن، مثال `/admin-7f3c9a2b` |
| `DATABASE_URL` | مستحسن | Postgres مجاني عشان الحسابات ما تتمسحش |
| `DAILY_MESSAGE_LIMIT` | اختياري | حد الرسايل لكل مستخدم في اليوم (افتراضي 30) |
| `GLOBAL_DAILY_LIMIT` | اختياري | حد الموقع كله في اليوم (افتراضي 300) |
| `MAX_USERS` | اختياري | أقصى عدد حسابات (افتراضي 200) |

**مهم:** لو فيه مفتاح موديل ومن غير `ADMIN_PASSWORD`، السيرفر بيرفض يشتغل. ده مقصود: مفتاحك ما يتصرفش من غير ما يكون فيه صفحة تديرها.

### الباسوردات
- المستخدم بيسجل باسم مستخدم (3-20 حرف: إنجليزي، أرقام، `_`) وباسورد.
- الباسورد بيتحفظ **مشفّر** (PBKDF2-HMAC-SHA256، 210 ألف دورة، ملح عشوائي لكل مستخدم).
- **مفيش أي طريقة نقرا بيها باسورد حد** — لا إنت ولا البرنامج. مفيش استرجاع، مفيش عرض.
- لو حد نسي باسوره: من صفحة الأدمن دوس «باسورد جديد» — البرنامج بيولّد باسورد عشوائي ويعرضه **مرة واحدة** لك انت، وانت اللي تبعتهوله. بعد كده مبيتخزنش غير نسخة مشفّرة.

### صفحة الأدمن
- المسار: `ADMIN_PATH` (لو مش متحدد: `/admin`).
- باسورد لوحده، منفصل عن حسابات المستخدمين، ومحمي بنفس حد المحاولات (5 غلط = قفل 15 دقيقة).
- بتعرض: الاسم، الإيميل، طريقة الدخول، وقت التسجيل، آخر دخول، رسايل النهاردة/الكلي، والحالة.
- إيقاف مؤقت، حذف نهائي (بيمسح ذاكرته ومحادثاته ومشاريعه)، أو **باسورد جديد** (بيتعرض مرة واحدة لك).
- **مفيش باسوردات معروضة ولا متخزنة كنص** — هاش بس.

### الداتا بتتحفظ فين؟
| الاختيار | التكلفة | البيتصرف |
|---|---|---|
| SQLite (افتراضي) | صفر | على Render الخطة المجانية الديسك بيتمسح مع أي إعادة تشغيل → الحسابات تضيع |
| Postgres مجاني (Neon / Supabase) | صفر، من غير كارت | آمن. ده اللي بننصح بيه لو الموقع هيبقى للناس |
| ديسك دائم على Render | 7 دولار/شهر | مش محتاجه لو استخدمت Postgres |

**التوصية:** SQLite على جهازك، و Postgres مجاني على النت.

### الأمان
- باسوردات: PBKDF2-HMAC-SHA256، 210 ألف دورة، ملح عشوائي لكل مستخدم.
- الجلسات: توكن عشوائي لكل دخول، موقّع بـ `SESSION_SECRET`، صلاحية 3 أيام، `HttpOnly` و`SameSite=Lax` و`Secure` على https.
- حد محاولات الدخول: تأخير متزايد، وبعد 5 محاولات غلط قفل 15 دقيقة للـ IP.
- حد تسجيل الحسابات لكل IP في اليوم.
- رسايل خطأ عامة عند الدخول (مش بتقول الإيميل موجود ولا لأ).
- صفحة الأدمن ليها CSRF token في كل فورم.
- مفيش أي سر في الريبو: كل المفاتيح من متغيرات البيئة.

### الاختبارات
```bash
python3 tests/test_app.py             # 24 اختبار (محلي + حسابات + أدمن + ترقية)
TEST_PG=1 python3 tests/test_app.py   # وكمان على Postgres حقيقي
```

---

## English (short)

SAEED AI v3 turns the single-password personal app into a multi-user site:

- Username + password accounts (PBKDF2-SHA256, per-user salt, case-insensitive unique usernames); email is optional. No Google/OAuth code path exists.
- Per-user isolation of memory, chat history and generated projects.
- Admin page on a configurable path with its own password, rate limiting, CSRF tokens, user disable/delete, and a password reset that shows a new random password once. Plaintext passwords are never stored, logged or displayed.
- Per-user and site-wide daily message caps to protect the Gemini quota.
- SQLite by default (zero install locally); optional Postgres through `DATABASE_URL` with `psycopg2-binary` (the only dependency, and only needed for Postgres).
- Everything from v2 still works: seven modes, DXF, XLSX/CSV, image upload, voice, translation, Arabic RTL UI.

Run locally: `python app.py` → http://127.0.0.1:8000 (no login, local single user).
Deploy: see `docs/DEPLOY-RENDER-AR.md`.
Tests: `python3 tests/test_app.py` (add `TEST_PG=1` for the Postgres path).
