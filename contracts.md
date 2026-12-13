# contracts.md: العقود بين الأجزاء الثلاثة (مسودة العضو 1)

> الأقسام: **(1) أدوات الوكيل** كتبها العضو 1 (هذه المسودة). **(2) شكل البيانات** يكتبه العضو 2. **(3) نقاط API وحالات الحالة** يكتبها العضو 3.
> يُراجَع الملف كاملاً في اجتماع 30 نوفمبر، وأي تغيير بعده يُبلَّغ للجميع في نفس اليوم.

## 1. أدوات الوكيل

كل أداة دالة Python تأخذ `case_id` أولاً. الأدوات التي تغيّر شيئاً **تقترح فقط** (حالة pending). التنفيذ الفعلي يتم بالكود بعد زر المسؤول، لا بقرار النموذج.

| الأداة | تنفّذها | مدخلات | ما تعيده | تغيّر شيئاً؟ |
|---|---|---|---|---|
| `parse_notice` | العضو 1 | `raw_text` | `{product, strength, form, manufacturer, lots[], expiry, recall_class, quotes{}, needs_clarification, missing[]}` | لا |
| `find_matches` | العضو 2 | `notice` | `[{row_ref, site, product, strength, form, lot, qty, expiry, decision: matched/review/excluded, evidence[]}]` | لا |
| `compute_impact` | العضو 2 | `case_id, notice, confirmed_rows[], rejected_rows[]` (الأخيرة اختيارية) | `[{site, daily_demand, available, days_cover, dispensed_before_stop, below_threshold, shortage_date}]` | لا |
| `inventory_snapshot_hash` | العضو 2 | `case_id` | `{hash}` | لا |
| `propose_plan` | العضو 1 | `case_id, constraints[]` | `[{from, to, lot, qty, expiry, reason}]` | يكتب خطة pending |
| `validate_plan` | العضو 1 | `plan` | `[{line_id, valid, invalid_reason}]` | لا |
| `send_alert` | العضو 3 | `to, subject, body, case_id, channel` (`email` أو `dashboard`) | `{alert_id, status}` | **تنفيذ فقط بعد الموافقة** (الأولوية: الخطوة 4 مراجعة، الخطوة 10 تنفيذ) |
| `log_event` | العضو 2 | `case_id, actor (agent/user), action, details` | `{event_id, time}` | يكتب في سجل التدقيق فقط (لا يُحذف ولا يُعدّل) |

> وافق العضو 2 على حقول نتائج `find_matches` وإضافة `log_event`. يتطلب حساب الأثر تمرير البلاغ وقرارات المسؤول كما هو موضح أدناه، ويحتاج هذا التغيير تنسيق الربط مع العضوين 1 و3.

### قواعد ثابتة
- قيم `decision` الوحيدة: `matched` · `review` · `excluded`. القرار بقاعدة في الكود، لا بثقة النموذج.
- كل حقل في `parse_notice` معه اقتباس حرفي في `quotes`، ويتحقق الكود أن النص موجود حرفياً في البلاغ، وإلا يُرفض الحقل.
- `propose_plan` للمستحضر نفسه فقط (الاسم + التركيز + الشكل)، وبقاعدة FEFO.
- الوكيل لا يصل إلى بيانات مرضى، ولا يقدّم نصيحة علاجية أو جرعة أو بديلاً دوائياً.
- محتوى البلاغ يُمرَّر دائماً كبيانات داخل رسالة المستخدم، ولا يُدمج في تعليمات النظام.
- الفحص قبل التنفيذ: إن اختلف `inventory_snapshot_hash` عن وقت الموافقة 2 تبطل الموافقة ويعود الوكيل لـ `compute_impact`.
- رفض سطر: يُضاف سببه إلى `constraints[]` ويُستدعى `propose_plan` من جديد.

## 2. شكل البيانات (العضو 2)

- مخزون التجربة في `backend/data/inventory/*.csv`، ومصدره وتعريف أعمدته في `backend/data/README.md`.
- `find_matches(case_id, notice)` تقرأ ملفات CSV وتعطي كل صف `row_ref` بصيغة `اسم الملف:رقم السطر`، و`decision`، و`evidence` يحوي عناصر `{check, ok, detail}`. تكون `ok` إما `true` أو `false` أو `null` عند الحاجة للمراجعة.
- `compute_impact(case_id, notice, confirmed_rows, rejected_rows=[])` تستقبل البلاغ المتحقق منه، ومراجع الصفوف التي أكد المسؤول تأثرها. تمرر مراجع صفوف `review` التي استبعدها المسؤول في `rejected_rows`. يتوقف الحساب إذا لم يُحسم صف `review` للمستحضر أو إذا كانت المراجع غير صالحة. الصف المطابق غير المؤكد يُعامل كمتاح، لذا يجب إرسال قرارات المسؤول الفعلية بعد الموافقة.
- مراجع الصفوف تعتمد ترتيب ملفات CSV وقد تتغير عند إدراج صفوف أو حذفها. يجب على الربط حفظ بصمة المخزون مع قرارات المراجعة، وإعادة المطابقة والموافقة إذا اختلفت البصمة قبل استخدام هذه المراجع. البصمة الحالية لجميع ملفات CSV، وتشمل أسماءها ومحتوياتها.
- `available` مجموع كميات الدفعات المتاحة للمستحضر في الموقع، و`daily_demand` معدل الطلب الواحد للمستحضر في الموقع، و`days_cover` ناتج القسمة مقربًا لمنزلة عشرية. يقارَن الناتج قبل التقريب بحد خمسة أيام. `dispensed_before_stop` مجموع الصرف المسجل للصفوف المؤكدة. عندما يكون الطلب صفرًا تكون `days_cover` و`below_threshold` و`shortage_date` قيمًا فارغة (`null`). تاريخ النفاد تقديري من تاريخ حساب الأثر مع تقريب مدة التغطية للأعلى.
- `log_event` تضيف حدثًا إلى `backend/data/audit.sqlite3`، و`get_events(case_id)` تقرأ أحداث الحالة بترتيب إضافتها. ينشأ الملف محليًا عند أول استخدام ولا يُرفع إلى Git.
- هذه واجهة أدوات البيانات الحالية. حفظ الحالات وقرارات الموافقة وربطها بالأدوات وانتقالات الوكيل وواجهات الموافقة ما زالت بحاجة تنفيذ من الأعضاء المسؤولين عنها.

## 3. نقاط API وحالات الحالة (العضو 3)
### حالات القضية (متفق عليها بين العضو 1 والعضو 3، 30 نوفمبر)
`matching` · `needs_clarification` · `awaiting_confirmation` · `planning` · `awaiting_plan_approval` · `executing` · `awaiting_receipt` · `closed` (السبب: `done` أو `no_impact`).
الأسماء ثابتة بالإنجليزي. التفاصيل والانتقالات والمؤجّل في [README.md](README.md).

### نقاط API
_(يكتبها العضو 3)_
