# Reddit-Video-Pipeline

خط إنتاج برمجي مؤتمت بالكامل (free, 100%) لصيد خامات الفيديو الفيروسية من Reddit،
تنقيتها، مطابقتها للمعايير الإنتاجية، وتوزيعها في دفعات متجانسة من 5 مقاطع جاهزة
فوراً لدخول سكربت مونتاج الترتيب (Top 5 Ranking).

## المكون

**`reddit_hunter.py`** — محرك هجين متقدم (Hybrid Engine) يضم:

1. **محرك اقتناص مرن**: تقليد بصمة TLS لمتصفح حقيقي (curl_cffi) لتجاوز حجب
   Cloudflare / HTTP 403، تبديل تلقائي بين نقاط Reddit، OAuth اختياري، وyt-dlp
   كخط دفاع أخير. ينزّل أعلى جودة MP4 مع مسار الصوت الأصلي المدمج.
2. **بوابة فحص صارمة**: أبعاد (max(W,H)≥720، أفقي وعمودي)، مسار صوتي إلزامي،
   مدة 4.0–15.0 ثانية، وكاشف تكرار بصري (pHash) ضد `used_hashes.json`.
3. **معالجة قبل المونتاج**: قص أول/آخر 0.5 ثانية، تطبيع صوت EBU R128
   (loudnorm بتمريرتين)، توحيد `yuv420p`/H.264/AAC/`+faststart`.
4. **توزيع ذكي**: فلترة كلمات سلبية لمنع اختلاط التصنيفات، مجلدات دفعات
   تسلسلية (`Kids_Fails_Batch_01`...)، تُغلق بـ `[READY]` عند اكتمال 5 مقاطع.
5. **أمان**: كل الملفّات المؤقتة داخل `_temp_downloads` وتُنظَّف دائماً (حتى عند
   الأخطاء أو Ctrl+C)، مع معالجة استثناءات شاملة وتقرير نهائي مفصّل.

## التثبيت

```powershell
pip install curl_cffi yt-dlp numpy
```

**FFmpeg** (مجاني) مطلوب أيضاً — ثبّته بأحد:

```powershell
winget install --id Gyan.FFmpeg -e
scoop install ffmpeg
```

## التشغيل

```powershell
# الإعداد الافتراضي: مسار Windows، أحدث المنشورات أسبوعياً، 3 دفعات
python reddit_hunter.py

# ضبط متقدم
python reddit_hunter.py --base-dir C:\Users\Owner\Desktop\Ranking_Project `
    --timeframe week --batches 3 --categories Kids_Fails,Animals_Funny,Funny_Fails
```

## مخرجات المشروع

```
Ranking_Project/
├── _temp_downloads/          # المجلد المؤقت (يُمسح دائماً بعد كل جولة)
├── used_hashes.json          # قاعدة البصمات البصرية الدائمة
├── latest_report.json        # التقرير النهائي لكل جولة
├── Kids_Fails_Batch_01/      # دفعة جاهزة
│   ├── clip_1.mp4 ... clip_5.mp4
│   ├── manifest.json         # ميتاداتا كل مقطع (معرّف، عنوان، رابط، بصمة)
│   └── READY                 # علامة اكتمال الدفعة
└── Kids_Fails_Batch_02/...
```

## ملاحظة

البيئة المستهدفة هي Windows. تم اختبار المنطق الوظيفي (pHash، قاعدة البصمات،
الفلاتر، إدارة الدفعات، الفحص عبر ffprobe، والتحسين عبر FFmpeg) محلياً.
للتشغيل الحي يتطلب اتصالاً بالشبكة لReddit ووجود FFmpeg على PATH.
