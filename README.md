# Reddit-Video-Pipeline

خط إنتاج برمجي مؤتمت بالكامل (free, 100%) لصيد خامات الفيديو الفيروسية من Reddit،
تنقيتها، مطابقتها للمعايير الإنتاجية، وتوزيعها في دفعات متجانسة من 5 مقاطع جاهزة
فوراً لدخول سكربت مونتاج الترتيب (Top 5 Ranking).

## المكون

**`reddit_hunter.py`** — محرك هجين متقدم (Hybrid Engine) يضم:

1. **محرك اقتناص مرن**: تقليد بصمة TLS لمتصفح حقيقي (curl_cffi) + **إذن موثّق
   إلزامي** (OAuth رسمي أو جلسة متصفح عبر Cookies) لتجاوز حجب Reddit (403)،
   وyt-dlp كخط دفاع أخير. ينزّل أعلى جودة MP4 مع مسار الصوت الأصلي المدمج.
2. **بوابة فحص صارمة**: أبعاد (max(W,H)≥720، أفقي وعمودي)، مسار صوتي إلزامي،
   مدة 4.0–15.0 ثانية، وكاشف تكرار بصري (pHash) ضد `used_hashes.json`.
3. **معالجة قبل المونتاج**: قص أول/آخر 0.5 ثانية، تطبيع صوت EBU R128
   (loudnorm بتمريرتين)، توحيد `yuv420p`/H.264/AAC/`+faststart`.
4. **توزيع ذكي**: فلترة كلمات سلبية لمنع اختلاط التصنيفات، مجلدات دفعات
   تسلسلية (`Kids_Fails_Batch_01`...)، تُغلق بـ `[READY]` عند اكتمال 5 مقاطع.
5. **أمان**: كل الملفّات المؤقتة داخل `_temp_downloads` وتُنظَّف دائماً (حتى عند
   الأخطاء أو Ctrl+C)، مع معالجة استثناءات شاملة وتقرير نهائي مفصّل.

## ⚠️ متطلب إلزامي: الإذن الموثّق (مهم جداً)

اعتباراً من **مايو 2026**، أغلقت Reddit نهايات `.json` غير الموثّقة وأصبحت تُرجع
**403 Forbidden**. لذا **الإذن إلزامي** — بدون رمز موثّق، السكربت لن يجلب أي مقاطع
(ويُبلّغ بذلك بوضوح في فحص ذاتي عند التشغيل، بدل الفشل الصامت). اختر **أحد المسارين**:

### الخيار 1 — تطبيق Reddit (OAuth) — الأفضل
1. افتح https://www.reddit.com/prefs/apps
2. أنشئ تطبيقاً جديداً (type: **script**، لا يحتاج redirect)
3. ضَع الـ credentials في متغيرات البيئة (تستمر بعد إعادة التشغيل):
   ```powershell
   setx REDDIT_CLIENT_ID "your-client-id"
   setx REDDIT_CLIENT_SECRET "your-client-secret"
   ```
   (أعد فتح نافذة Terminal بعد `setx` لتصبح فعالة)

### الخيار 2 — جلسة متصفح (بدون تطبيق)
إذا لم تستطع إنشاء تطبيق (Reddit أغلقت تقديم الطلبات الجديدة في أكتوبر 2026):
1. سجّل الدخول إلى `reddit.com` في متصفح Chrome/Edge
2. استخرج ملف Cookies (يجب أن يحتوي على `token_v2`) بإضافة مثل
   **"Get cookies.txt LOCALLY"** ثم حفظ الملف
3. شغِل السكربت بمسار الملف:
   ```powershell
   python reddit_hunter.py --cookie-file C:\Users\Owner\Desktop\Ranking_Project\cookies.txt
   ```

> ملاحظة: Reddit تحظر بقوة الطلبات من IPs مركزية/سحابية. إذا كنت على شبكة مركزية،
> استخدم بروكسي جهاز منزلي: `--proxy http://127.0.0.1:7890`.

## التثبيت

```powershell
pip install curl_cffi yt-dlp numpy
```

**FFmpeg** (مجاني) مطلوب أيضاً:

```powershell
winget install --id Gyan.FFmpeg -e
scoop install ffmpeg
```

## التشغيل

```powershell
# الإعداد الافتراضي: مسار Windows، أحدث المنشورات أسبوعياً، 3 دفعات
python reddit_hunter.py

# مع إذن Cookie:
python reddit_hunter.py --cookie-file C:\Users\Owner\Desktop\Ranking_Project\cookies.txt

# ضبط متقدم
python reddit_hunter.py --base-dir C:\Users\Owner\Desktop\Ranking_Project `
    --timeframe week --batches 3 --categories Kids_Fails,Animals_Funny,Funny_Fails
```

## مخرجات المشروع

```
Ranking_Project/
├── _temp_downloads/          # المجلد المؤقت (يُمسح دائماً بعد كل جولة)
├── used_hashes.json          # قاعدـة البصمات البصرية الدائمة
├── latest_report.json        # التقرير النهائي لكل جولة
├── Kids_Fails_Batch_01/      # دفعة جاهزة
│   ├── clip_1.mp4 ... clip_5.mp4
│   ├── manifest.json         # ميتاداتا كل مقطع (معرّف، عنوان، رابط، بصمة)
│   └── READY                 # علامة اكتمال الدفعة
└── Kids_Fails_Batch_02/...
```

## ملاحظة

البيئة المستهدفة هي Windows. تم اختبار المنطق الوظيفي (pHash، قاعدة البصمات، الفلاتر،
إدارة الدفعات، الفحص عبر ffprobe، التحسين عبر FFmpeg، وطبقة الإذن) محلياً.
للتشغيل الحي يتطلب اتصالاً بالشبكة، إذناً موثّقاً (OAuth أو Cookie)، وFFmpeg على PATH.
