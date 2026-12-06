# SAEED AI

مساعد شخصي شغال على جهازك: شات، ذاكرة دايمة، صوت، ترجمة، وبناء مشاريع كاملة.

A personal AI assistant that runs on your own machine: chat, persistent memory, voice, translation, and full project generation.

**مفيش أي مكتبة خارجية — بايثون القياسي بس. مفيش `pip install`.**

---

## عربي

### إيه ده؟
برنامج صغير بتشغّله بأمر واحد، وتفتحه من المتصفح. كل حاجة بتتحفظ عندك على الديسك، مش على سيرفر حد تاني.

### المميزات
- **شات عربي** واجهة RTL نظيفة.
- **ذاكرة دايمة**: بيحفظ حقائق عنك في قاعدة بيانات SQLite، وتفضل موجودة بعد ما تقفل البرنامج، وتقدر تشوفها وتمسحها.
- **صوت**: تسجّل بالمايك (Web Speech API في المتصفح)، والرد بيتنطق.
- **ترجمة**: وضع ترجمة للردود، أو ترجمة أي رسالة لوحدها.
- **بناء مشاريع**: لو طلبت كود أو مشروع، بيكتب ملفات كاملة، يحفظها في فولدر `projects/`، ويعرضها في صفحة المشاريع مع تحميل zip لكل مشروع.
- **وضع تجريبي** من غير أي مفتاح: الذاكرة والصوت والمشاريع وقوالب جاهزة شغالة على طول.
- **حماية اختيارية بباسورد** لو نشرته على النت.

### التشغيل في ٣ خطوات
```bash
# 1) نزّل بايثون 3.10 أو أحدث من python.org (علّم على Add to PATH)
# 2) شغّل البرنامج
python app.py
# 3) افتح المتصفح على
#    http://127.0.0.1:8000
```

### عايز ردود بذكاء حقيقي؟
```bash
cp .env.example .env      # على ويندوز: انسخ الملف وغيّر اسمه لـ .env
# افتح .env وحط:  OPENAI_API_KEY=sk-...
python app.py
```
المفتاح بياخده من `OPENAI_API_KEY` في البيئة أو من `.env`. **عمرك ما تحطه في الشات ولا تبعته لحد.**

### الإعدادات (متغيرات البيئة)
| المتغير | إلزامي؟ | الوظيفة |
|---|---|---|
| `OPENAI_API_KEY` | لا | مفتاح OpenAI. من غيره البرنامج شغال وضع تجريبي. |
| `OPENAI_MODEL` | لا | اسم الموديل، الافتراضي `gpt-4o-mini`. |
| `ACCESS_PASSWORD` | لا | لو موجود، الموقع بيطلب باسورد قبل أي استخدام. **حطه لو هتنشر على النت.** |
| `PORT` | لا | البورت، الافتراضي `8000`. الاستضافة بتحدده لوحدها. |
| `HOST` | لا | العنوان اللي السيرفر بيسمع عليه. افتراضيًا `127.0.0.1`، وبيبقى `0.0.0.0` لو `PORT` متحدد. |

### شكل الريبو
```
app.py              السيرفر + المخ + الذاكرة + المشاريع (ملف واحد)
static/index.html   واجهة الشات
.env.example        نموذج الإعدادات
render.yaml         نشر على Render
docs/               شرح النشر بالعربي
projects/           المشاريع المولّدة (بتتولد وقت التشغيل، مش في الريبو)
saeed_ai.db         الذاكرة والمحادثة (بتتولد وقت التشغيل)
```

### النشر
- GitHub: [`docs/DEPLOY-GITHUB-AR.md`](docs/DEPLOY-GITHUB-AR.md)
- لينك عام مجاني على Render: [`docs/DEPLOY-RENDER-AR.md`](docs/DEPLOY-RENDER-AR.md)

### حدود معروفة
- التعرف على الكلام ونطقه بيتم في المتصفح: محتاج Chrome أو Edge، ومحتاج نت للتعرف على الكلام. نطق العربي بيعتمد على أصوات اللغة العربية في نظامك.
- في الوضع التجريبي الكلام جاهز (قوالب)، مش ذكاء حقيقي.
- الاستضافة المجانية بتعمل ملفات مؤقتة: المشاريع والذاكرة بيروحوا مع كل إعادة تشغيل. على جهازك بيفضلوا.
- لو نشرت الموقع بباسورد، الباسورد بيمشي على HTTP/HTTPS بسيط (cookie). مش نظام حسابات كامل.

### الترخيص
MIT — شوف [LICENSE](LICENSE).

---

## English

A small self-hosted personal assistant. One command, open the browser, everything stays on your disk.

### Features
- Arabic-first RTL chat UI.
- Persistent memory in SQLite (facts you can view and delete).
- Voice in and out via the browser Web Speech API.
- Translation mode for replies, or for a single message.
- Project generation: complete runnable files written to `projects/`, a projects page, and a one-click zip per project.
- Full demo mode with no API key: memory, voice, projects and templates work immediately.
- Optional password gate for public deployments.

### Quick start
```bash
python app.py
# open http://127.0.0.1:8000
```

### Real replies
```bash
cp .env.example .env
# edit .env -> OPENAI_API_KEY=sk-...
python app.py
```

### Environment variables
| Name | Required | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | no | OpenAI key. Without it the app runs in demo mode. |
| `OPENAI_MODEL` | no | Model name, default `gpt-4o-mini`. |
| `ACCESS_PASSWORD` | no | If set, the site requires a password. Set it before deploying publicly. |
| `PORT` | no | Default `8000`. Hosting platforms set it. |
| `HOST` | no | Bind address. `127.0.0.1` locally, `0.0.0.0` when `PORT` is set. |

### Deployment
- GitHub: [`docs/DEPLOY-GITHUB-AR.md`](docs/DEPLOY-GITHUB-AR.md)
- Free public link on Render: [`docs/DEPLOY-RENDER-AR.md`](docs/DEPLOY-RENDER-AR.md)

### Known limits
- Speech recognition and synthesis happen in the browser: Chrome or Edge, and recognition needs internet. Arabic voices depend on your OS.
- Demo mode answers from built-in templates, not a real model.
- Free hosting has an ephemeral filesystem: projects and memory are lost on restart. Locally they persist.
- The password gate is a simple cookie check, not a full account system.

### License
MIT — see [LICENSE](LICENSE).
