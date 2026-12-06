# المساهمة / Contributing

## عربي

شكرًا إنك عايز تساهم. المشروع صغير ومقصود يفضل بسيط.

قبل ما تبدأ:
- **مفيش مكتبات خارجية.** المشروع كله بيستخدم مكتبة بايثون القياسية بس (Standard Library). أي `pip install` مرفوض في الكود الأساسي.
- شغّل المشروع محليًا الأول: `python app.py` وافتح `http://127.0.0.1:8000`.
- جرّب تعديلك في الوضع التجريبي (من غير مفتاح) وفي الوضع الحقيقي لو معاك مفتاح.

طريقة المساهمة:
1. اعمل Fork للريبو.
2. اعمل برانش: `git checkout -b feature/اسم-الحاجة`
3. اكتب تعديلك، وجرّبه فعليًا (مش بس syntax check).
4. ابعت Pull Request، واكتب فيه: إيه اللي اتغير، وإزاي جربته.

أفكار محتاجة شغل:
- أصوات عربية أفضل / اختيار الصوت من الواجهة.
- حفظ المشاريع في قاعدة بيانات بدل ملفات.
- اختبارات آلية للسيرفر.

## English

Thanks for wanting to help. This project is small on purpose.

- **No third-party packages.** Standard library only. Any `pip install` in core code will be rejected.
- Run it locally first: `python app.py`, then open `http://127.0.0.1:8000`.
- Test your change in demo mode (no key) and in live mode if you have a key.

Workflow: fork, branch (`feature/your-thing`), make the change, test it for real, open a PR describing what changed and how you tested it.

Ideas: better Arabic TTS voices, storing projects in a database, automated tests for the server.
