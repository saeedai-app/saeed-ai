# SAEED AI

مساعد شخصي شغال على جهازك: شات، ذاكرة دايمة، صوت، ترجمة، أنماط تخصصية (هندسة، طب، محاسبة، برمجة)، وبناء ملفات جاهزة: مشاريع كود، رسمات DXF تفتح في أوتوكاد، وجداول إكسل للمقايسات.

A personal AI assistant that runs on your own machine: chat, persistent memory, voice, translation, domain modes (engineering, medicine, accounting, coding), and real file output: code projects, DXF drawings you can open in AutoCAD, and Excel sheets for BOQs.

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
- **أنماط تخصصية**: عام، مدني ومعماري، ميكانيكا، كهربا، طب، محاسبة، برمجة. كل نمط له شخصية وأدوات وحدود معلنة.
- **رسمات أوتوكاد**: بيولّد ملف DXF حقيقي (خطوط، بوليلاين، دوائر، أقواس، نصوص) بمقاسات بالمليمتر، يفتح في أوتوكاد وأي برنامج CAD.
- **جداول إكسل**: مقايسات وجداول كميات وقوائم دخل ومصروفات، بمعادلات حقيقية، بتتولد `.xlsx` + `.csv` من غير أي مكتبة خارجية.
- **صور الرسمات**: ترفع صورة رسمة، يقراها ويقول اللي فيها والمقاسات المقروءة، ويقول صريح اللي مش مقروء.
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
# افتح .env وحط:  GEMINI_API_KEY=...
python app.py
```
البرنامج بيقرا `GEMINI_API_KEY` الأول، وبعده `OPENAI_API_KEY`، ولو مفيش أي مفتاح بيفضل الوضع التجريبي.
**عمرك ما تحط أي مفتاح في الشات ولا تبعته لحد.**

### الأنماط وحدودها
| النمط | بيعمل إيه | الحد الصريح |
|---|---|---|
| عام | أي حاجة | مساعد عام، مش بديل متخصص |
| مدني ومعماري | مخططات DXF، مقايسات وكميات، مواصفات | مساعد، مش بديل مهندس مرخّص؛ مش بيفتح أوتوكاد |
| ميكانيكا | HVAC وصحي وحريق، جداول كميات | حسابات أولية بافتراضات، تراجعها مع مهندس |
| كهربا | أحمال، لوحات، كابلات وقواطع | أي حساب لازم يراجعه مهندس |
| طب | شرح تقارير وتحاليل، تجهيز أسئلة للطبيب | مش تشخيص ولا وصفة؛ الطوارئ للطوارئ |
| محاسبة | قوائم دخل ومصروفات، تكاليف، إكسل | مش بديل محاسب؛ الضرايب تقديرية |
| برمجة | مشاريع كود كاملة بملفات و README | بيكتب بس مش بينفّذ على جهازك |

**حدود ثابتة في كل الأنماط:** مساعد ذكي مش بديل لمتخصص مرخّص، مش بيفتح أوتوكاد أو 3ds Max على جهازك، ومش بيحوّل صورة رسمة لموديل بمقاسات مضمونة.

### الإعدادات (متغيرات البيئة)
| المتغير | إلزامي؟ | الوظيفة |
|---|---|---|
| `GEMINI_API_KEY` | لا | مفتاح Gemini (الأساسي، وفيه رصيد مجاني). |
| `GEMINI_MODEL` | لا | اسم موديل معيّن؛ لو فاضي بيختار أنسب موديل متاح لوحده. |
| `OPENAI_API_KEY` | لا | بديل لو مش عايز Gemini. |
| `OPENAI_MODEL` | لا | اسم الموديل، الافتراضي `gpt-4o-mini`. |
| `ACCESS_PASSWORD` | لا | لو موجود، الموقع بيطلب باسورد قبل أي استخدام. **حطه لو هتنشر على النت.** لو فيه مفتاح موديل ومن غيره، البرنامج بيرفض يشتغل. |
| `SESSION_SECRET` | لا | سر توقيع جلسات الدخول. لو مش متحدد بيتولّد سر مؤقت للعملية، وأي إعادة تشغيل بتلغي الجلسات. على الاستضافة حط قيمة عشوائية طويلة. |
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
- Domain modes: general, civil/architectural, mechanical, electrical, medicine, accounting, coding. Each has its own prompt, tools and a stated limit line.
- Project generation: complete runnable files written to `projects/`, a projects page, and a one-click zip per project.
- Real CAD output: valid DXF (R12) with lines, polylines, circles, arcs and text in millimetres, generated server-side with the standard library only.
- Real spreadsheets: `.xlsx` (with live formulas) plus `.csv`, written without any third-party library.
- Drawing photos: upload an image, it describes what it sees and which dimensions it can read, and says plainly what it cannot.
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
| `GEMINI_API_KEY` | no | Gemini key (primary, has a free tier). |
| `GEMINI_MODEL` | no | Pin a specific model; auto-discovered when empty. |
| `OPENAI_API_KEY` | no | Fallback brain instead of Gemini. |
| `OPENAI_MODEL` | no | Model name, default `gpt-4o-mini`. |
| `ACCESS_PASSWORD` | no | If set, the site requires a password. Set it before deploying publicly. With a model key set and no password, the app refuses to start. |
| `SESSION_SECRET` | no | Signing secret for login sessions. Generated per process when empty, so restarts drop sessions. Set a long random value when hosted. |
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
