# نشر المشروع على GitHub في ١٠ دقايق

الهدف: يبقى عندك ريبو عام (open source) فيه المشروع كله، والناس تقدر تشوفه وتنزّله.

## ١) اعمل حساب
- افتح [github.com](https://github.com) → Sign up (لو معندكش حساب).
- اختار اسم مستخدم، إيميل، وباسورد، وأكّد الإيميل.

## ٢) اعمل ريبو جديد
- من فوق على اليمين: علامة **+** → **New repository**.
- **Repository name**: `saeed-ai`
- **Description**: مساعد شخصي شغال على جهازك: ذاكرة دايمة، صوت، ترجمة، وبناء مشاريع.
- اختار **Public** (عشان يبقى open source).
- **متعلّمش** على "Add a README" (عندك README جاهز).
- دوس **Create repository**.

## ٣) ارفع الملفات (من غير أي أوامر)
- في صفحة الريبو الفاضية هتلاقي رابط **uploading an existing file** — دوس عليه.
- افتح فولدر المشروع على جهازك، وحدد **اللي جوّاه** (app.py، static، docs، README.md، LICENSE، CONTRIBUTING.md، .gitignore، .env.example، render.yaml) واسحبهم على الصفحة.
  - اسحب **محتويات** الفولدر مش الفولدر نفسه، عشان الملفات ما تبقاش جوه فولدر زيادة.
  - لو المتصفح مش بيوريك الملفات اللي بتبدأ بنقطة (زي `.env.example` و `.gitignore`)، فعّل "Show hidden files" في ويندوز.
- **مهم جدًا**: متـرفعش ملف `.env` (اللي فيه مفتاحك) ولا `saeed_ai.db` ولا فولدر `projects/`. الملف `.gitignore` بيمنعهم لو رفعت بأوامر git، لكن في الرفع اليدوي انت اللي بتختار.
- تحت في **Commit changes** اكتب: `أول نسخة من SAEED AI` ودوس **Commit changes**.

## ٤) تظبيط الصفحة (اختياري بس حلو)
- من **Settings** → **Topics** ضيف: `arabic`, `ai-assistant`, `python`, `openai`, `self-hosted`.
- من **About** (على يمين صفحة الريبو) دوس الترس وضيف وصف وويب سايت لو عندك.

## ٥) لو عندك git على جهازك (طريقة أسرع بعد كده)
```bash
cd saeed-ai
git init
git add .
git commit -m "أول نسخة من SAEED AI"
git branch -M main
git remote add origin https://github.com/USERNAME/saeed-ai.git
git push -u origin main
```
بدّل `USERNAME` باسم حسابك. لو طلب باسورد، استخدم Personal Access Token مش باسورد الحساب.

## ٦) الترخيص
الملف `LICENSE` فيه MIT باسمك، ومعناها: أي حد يقدر يستخدم ويعدّل الكود، بشرط يحتفظ بنسبة العمل ليك. لو عايز ترخيص تاني قولي.
