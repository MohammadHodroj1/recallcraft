# contracts.md: العقود بين الأجزاء الثلاثة (مسودة العضو 1)

> الأقسام: **(1) أدوات الوكيل** كتبها العضو 1 (هذه المسودة). **(2) شكل البيانات** يكتبه العضو 2. **(3) نقاط API وحالات الحالة** يكتبها العضو 3.
> يُراجَع الملف كاملاً في اجتماع 30 نوفمبر، وأي تغيير بعده يُبلَّغ للجميع في نفس اليوم.

## 1. أدوات الوكيل

كل أداة دالة Python تأخذ `case_id` أولاً. الأدوات التي تغيّر شيئاً **تقترح فقط** (حالة pending). التنفيذ الفعلي يتم بالكود بعد زر المسؤول، لا بقرار النموذج.

| الأداة | تنفّذها | مدخلات | ما تعيده | تغيّر شيئاً؟ |
|---|---|---|---|---|
| `parse_notice` | العضو 1 | `case_id, raw_text, clarifications` | `{product, strength, form, manufacturer, lots[], lots_normalized[], expiry, recall_class, reason, quotes{}, needs_clarification, missing[], absent_optional[], rejected[], uncertainties[], other_products[]}` (`uncertainties` و`other_products`: ملاحظات الوكيل باقتباس من البلاغ؛ `lots_normalized`: أحرف كبيرة بلا مسافات أو `-` أو `/`، للمطابقة عند العضو 2) | لا |
| `find_matches` | العضو 2 | `notice` | `[{row_ref, site, product, strength, form, lot, qty, expiry, decision: matched/review/excluded, evidence[]}]` | لا |
| `compute_impact` | العضو 2 | `case_id, notice, confirmed_rows[], rejected_rows[], today` (الأخيرتان اختياريتان) | `[{site, daily_demand, available, days_cover, dispensed_before_stop, below_threshold, shortage_date}]` | لا |
| `inventory_snapshot_hash` | العضو 2 | `case_id` | `{hash}` | لا |
| `propose_plan` | العضو 1 | `case_id, constraints[]` (كائنات منظمة، انظر أدناه) + `notice` يفرضه الكود (ليس من Claude) | `{lines[{line_id, from, to, lot, qty, expiry, reason}], uncovered[{site, missing_qty}]}` | يكتب خطة pending |
| `validate_plan` | العضو 1 | `plan` + `notice` و`constraints` يفرضهما الكود (ليسا من Claude) | `[{line_id, valid, invalid_reason}]` | لا |
| `send_alert` | العضو 3 | `to, subject, body, case_id, channel` (`email` أو `dashboard`) | `{alert_id, status}` ومعهما `error` إن فشل الإيميل | **تنفيذ فقط بعد الموافقة** (الأولوية: الخطوة 4 مراجعة، الخطوة 10 تنفيذ) |
| `log_event` | العضو 2 | `case_id, actor (agent/user), action, details` | `{event_id, time}` | يكتب في سجل التدقيق فقط (لا يُحذف ولا يُعدّل) |

> وافق العضو 2 على حقول نتائج `find_matches` وإضافة `log_event`. يتطلب حساب الأثر تمرير البلاغ وقرارات المسؤول كما هو موضح أدناه، ويحتاج هذا التغيير تنسيق الربط مع العضوين 1 و3.

### قواعد ثابتة
- حقول `parse_notice` الإلزامية أربعة: `product` و`lots` و`strength` و`form`. نقص أي منها (أو رفض اقتباسه) يضع القضية في `needs_clarification` ويدرج الاسم في `missing`.
- بعد التحليل يضيف الكود `notice.checks` (`backend/agent/notice_checks.py`): `blocking` (أكثر من مستحضر، تركيز أو شكل متعارض، دفعة مذكورة لم تُستخرج، أو تاريخا انتهاء لدفعة واحدة) يوقف المطابقة بـ `needs_clarification`؛ و`doubts` و`dangers` و`related_cases` للعرض فقط. `link_check` المحفوظ فيه العدد والمصدر فقط؛ نتيجة Google (`unsafe`) تبقى في ذاكرة الخادم حتى تنتهي صلاحيتها (`cacheDuration`، 30 دقيقة بحد أقصى)، ويضيفها عرض القضية المفتوحة فقط، فتظهر مع `dangers` بصيغة «يُشتبه» ومنسوبة إلى Google. لا تُحفظ في القضية أو التقرير ولا تصل إلى Claude (شروط Safe Browsing). التوضيح الذي يذكر موضوع المشكلة يحسمها.
- `send_alert` كما يراه Claude: `{site, subject, body}` فقط، و`site` محصور بوجهات الخطة الحالية. الكود يثبّت `channel=email`، ويرفض أي رقم في النص لا يخص هذا الفرع، ثم يضيف الكميات والدفعات والصلاحيات من الخطة المعتمدة. الكود يحوّل الموقع إلى `to` (من `site_contacts.py`) ويفرض `case_id`، ويرفض موقعاً مجهولاً أو تنبيهاً ثانياً لموقع نفسه في الخطة. توقيع الدالة نفسها (`to, subject, body, case_id, channel`) لم يتغير.
- `propose_plan` و`validate_plan` يفرض الكود عليهما أيضاً `suspended` (أسطر الموافقة 1: `[{site, lot}]`) و`today` (من `as_of` في القضية إن وُجد). خطة فارغة تُغلق عند الموافقة 2 بالسبب `no_transfer`.
- قيم `decision` الوحيدة: `matched` · `review` · `excluded`. القرار بقاعدة في الكود، لا بثقة النموذج.
- `clarifications` يفرضها الكود من القضية: تصل المحلل في `<pharmacist_answer>` منفصلة عن `<notice>`، ووسم مزوّر داخل البلاغ يُعطَّل.
- كل حقل في `parse_notice` معه اقتباس حرفي في `quotes`، ويتحقق الكود أن النص موجود حرفياً في البلاغ، وإلا يُرفض الحقل.
- `propose_plan` للمستحضر نفسه فقط (الاسم + التركيز + الشكل)، وبقاعدة FEFO.
- الوكيل لا يصل إلى بيانات مرضى، ولا يقدّم نصيحة علاجية أو جرعة أو بديلاً دوائياً.
- محتوى البلاغ يُمرَّر دائماً كبيانات داخل رسالة المستخدم، ولا يُدمج في تعليمات النظام.
- الفحص قبل التنفيذ: إن اختلف `inventory_snapshot_hash` عن وقت الموافقة 2 تبطل الموافقة ويعود الوكيل لـ `compute_impact`.
- الفحص نفسه يتكرر قبل أول تنبيه. بعد خروج أي تنبيه لا يُعاد التخطيط: تُكمل الخطة المعتمدة، وأي نقص يبلّغه الفرع عند الاستلام. وتغيّر المخزون أثناء `validate_plan` يلغي نتيجته.
- رفض سطر: يُضاف قيده المنظم إلى `constraints[]` ويُستدعى `propose_plan` من جديد.
- شكل القيد: `{type, value, note?}` حيث `type` أحد: `exclude_source` (value = اسم الموقع) · `exclude_lot` (value = رقم الدفعة) · `max_qty` (value = عدد صحيح موجب، سقف كل سطر نقل). `note` نص اختياري. نوع أو قيمة غير صالحين يرفعان ValueError.
- قواعد الخطة (ثوابت في `plan_builder.py`): حد التغطية 5 أيام، الهدف 7 أيام، أدنى صلاحية متبقية 3 شهور، الكمية تُقرّب لأسفل لمضاعفات 10، المستودع يحتفظ بـ 20 على الأقل، والفرع المحتاج لا يكون مصدراً. ما بقي أقل من حزمة يظهر في `uncovered` إذا أبقى الفرع تحت حد الخمسة أيام.
- «المستحضر نفسه» يحدده `product_text.py` للمطابقة والتخطيط معاً: `250 mg/5 ml` = `50 mg/ml`، و`0.5 g` = `500 mg`، ومادة فعالة إضافية أو صيغة ممتدة (`XR`) مستحضر آخر.
- دفعة لا تظهر في البلاغ إلا جزءاً من رقم أطول، أو مدى غير واضح، أو رمز بلا أرقام بين الدفعات: `needs_clarification` بدل تخمين. ونفي دفعة («C-999 غير مشمولة») لا يخفي غيرها في الجملة نفسها.

## 2. شكل البيانات (العضو 2)

- مخزون التجربة في `backend/data/inventory/*.csv`، ومصدره وتعريف أعمدته في `backend/data/README.md`.
- `find_matches(case_id, notice)` تقرأ ملفات CSV وتعطي كل صف `row_ref` بصيغة `اسم الملف:رقم السطر`، و`decision`، و`evidence` يحوي عناصر `{check, ok, detail}`. تكون `ok` إما `true` أو `false` أو `null` عند الحاجة للمراجعة.
- `compute_impact(case_id, notice, confirmed_rows, rejected_rows=[], today=None)` تستقبل البلاغ المتحقق منه، ومراجع الصفوف التي أكد المسؤول تأثرها. تمرر مراجع صفوف `review` التي استبعدها المسؤول في `rejected_rows`. يتوقف الحساب إذا لم يُحسم صف `review` للمستحضر أو إذا كانت المراجع غير صالحة. الصف المطابق غير المؤكد لا يُحسب متاحًا، وفق سياسة المخطط الحالية.
- مراجع الصفوف تعتمد ترتيب ملفات CSV وقد تتغير عند إدراج صفوف أو حذفها. لذلك يحفظ الوكيل عند `find_matches` بصمة معنى الصفوف غير المستبعدة (`rows_fingerprint`: المرجع والموقع والمنتج والتركيز والشكل والدفعة والقرار، بلا الكميات)، ويعيد حسابها عند الموافقة 1 وقبل التخطيط وعند الموافقة 2. إذا اختلفت تعود القضية إلى `matching` بقرار من الكود وحده، وتُمسح الصفوف المؤكدة وما بني عليها. تغير الكميات وحده لا يغيرها، ويكفيه إعادة التخطيط عبر بصمة المخزون الكاملة (`inventory_snapshot_hash`) لجميع ملفات CSV بأسمائها ومحتوياتها.
- `available` مجموع كميات الدفعات المتاحة للمستحضر في الموقع، بلا المنتهية أو التي بقي لها أقل من 3 شهور، و`daily_demand` معدل الطلب الواحد للمستحضر في الموقع، و`days_cover` ناتج القسمة مقربًا لمنزلة عشرية. يقارَن الناتج قبل التقريب بحد خمسة أيام. `dispensed_before_stop` مجموع الصرف المسجل للصفوف المؤكدة. عندما يكون الطلب صفرًا تكون `days_cover` و`below_threshold` و`shortage_date` قيمًا فارغة (`null`). تاريخ النفاد تقديري من `today`، أو تاريخ الجهاز إذا لم يُمرر، مع تقريب مدة التغطية للأعلى. يمرر الوكيل تاريخ `as_of` للقضية في `today` عند توفره.
- `log_event` تضيف حدثًا إلى `backend/data/audit.sqlite3`، و`get_events(case_id)` تقرأ أحداث الحالة بترتيب إضافتها. ينشأ الملف محليًا عند أول استخدام ولا يُرفع إلى Git.
- هذه واجهة أدوات البيانات الحالية. حفظ الحالات والموافقات وانتقالات الوكيل منفّذة في `backend/agent/` و`backend/api/live_app.py`.

## 3. نقاط API وحالات الحالة (العضو 3)

### حالات القضية
`matching` · `needs_clarification` · `awaiting_confirmation` · `planning` · `awaiting_plan_approval` · `executing` · `awaiting_receipt` · `closed` (السبب: `done` أو `done_with_shortage` أو `no_impact` أو `no_transfer`).
الأسماء ثابتة بالإنجليزي. التفاصيل والانتقالات والمؤجّل في [README.md](README.md).

### نقاط API القديمة (مرجع تاريخي)

> النقاط من `GET /cases` حتى `POST /tasks/{task_id}/confirm` هي عقد النسخة الأولى (`backend/api/main.py`). المرجع الحالي هو `backend/api/live_app.py` تحت `/api/cases`.

كل الاستجابات تُعيد `application/json`. عند الخطأ تُعيد رمز HTTP مناسب مع `{detail: ...}`.

#### `GET /cases`
القائمة المختصرة للقضايا المرتبة (القضايا بانتظار قرار أولاً).
**الاستجابة:** `[{case_id, product, lot, recall_class, state}]`

#### `GET /cases/{case_id}`
تفاصيل القضية كاملة بالشكل المتفق عليه في `sample_case.json` (المفاتيح العليا: `case_id`, `state`, `close_reason`, `notice`, `lines`, `impact`, `plan`, `coverage_after`, `alerts`, `tasks`, `audit`).

#### `POST /cases`
ينشئ قضية جديدة من نص البلاغ.
**جسد الطلب:** `{raw_text: string}`
**الاستجابة:** كائن الحالة (201) تبدأ حالتها `matching`.

#### `POST /cases/{case_id}/confirm-lines`
موافقة 1: تأكيد الأسطر المطابقة وتعليق الدفعة.
**جسد الطلب (اختياري):** `{confirmed_line_ids: string[]}` — إن أُهمِل تُؤكَّد كل الأسطر المطابقة.
**الانتقال:** `awaiting_confirmation → awaiting_plan_approval` (تُحسب الأثر وتُقترح الخطة وتُؤخذ بصمة المخزون خلال الاستدعاء).
إن لم يُؤكَّد أي سطر مطابق → `closed` مع `close_reason=no_impact`.

#### `POST /cases/{case_id}/approve-plan`
موافقة 2.
- مع `?line_id=L1`: يعتمد سطر واحد ويبقى في `awaiting_plan_approval`.
- بدون `line_id`: يعتمد كل الأسطر وينفّذ → `executing` ثم `awaiting_receipt` (تُرسل التنبيهات وتُنشأ مهام الاستلام).
- من حالة `planning` (بعد رفض): يعيد الاقتراح مراعياً القيود وينفّذ.

#### `POST /cases/{case_id}/reject-line`
رفض سطر من الخطة مع السبب.
**جسد الطلب:** `line_id` و`reason`.
**الانتقال:** `awaiting_plan_approval → planning` (يُضاف السبب إلى `constraints` ويُعاد الاقتراح).

#### `POST /tasks/{task_id}/confirm`
تأكيد استلام مهمة من شاشة الفرع.
**الانتقال:** `awaiting_receipt → closed` مع `close_reason=done` عند تأكيد كل المهام.

#### روابط الفروع والاستلام في الخادم الحي (`backend/api/live_app.py`)
- `GET /api/cases/{case_id}/branch-links` → `[{site, url}]` لوجهات نسخة الخطة الحالية (فارغة قبل الاعتماد). الرابط فيه `token` موقّع: فرع واحد، `plan_revision` واحدة، صالح 72 ساعة. لا يُحفظ الرمز في القضية. يمنع خطأ الفرع والرابط القديم، ولا يمنع مهاجماً لأن الواجهة بلا تسجيل دخول في نسخة العرض. ضع `RECALLCRAFT_LINK_SECRET` حتى تبقى الروابط صالحة بعد إعادة تشغيل الخادم.
- `POST /api/cases/{case_id}/receipt` بجسد `{site, token}`. رمز ناقص أو لفرع آخر أو لخطة قديمة أو منتهي = 403 بلا تسجيل في السجل.
- `POST /api/cases/{case_id}/receipt-issue` بجسد `{site, token, kind, received_qty, note}` حيث `kind ∈ {short, wrong_lot, damaged}`؛ مع `short` يكون `0 ≤ received_qty < المطلوب`، ومع غيره حتى المطلوب و`note` حتى 300 حرف. يُضاف إلى `receipt_issues[]` (`{site, kind, expected_qty, received_qty, note, at}`) وحدث `receipt_issue`. لا يُحسب استلاماً ولا يغيّر الحالة، ويبقى الاستلام الكامل ممكناً بعده. يُصفَّر مع `received_sites` عند إعادة التخطيط.
- قرارات الصيدلي بعد مشكلة استلام (كلها 202، و409 عند نسخة قديمة أو حالة غير مناسبة):
  - `POST /receipt-settle` بجسد `{site, accepted_qty, plan_revision, issues_seen?}`: `issues_seen` عدد بلاغات الاستلام وقت فتح النافذة، وبلاغ أحدث منها = 409 حتى يراجعه الصيدلي. يعتمد العلب السليمة (`0 ≤ accepted_qty < المطلوب`) لفرع سجّل مشكلة. لا يُغلق القضية ما دام في `shortfalls[]` نقص.
  - `POST /compensate` بجسد `{plan_revision}`: خطة للناقص فقط يبنيها الكود بلا Claude وتنتقل إلى `awaiting_plan_approval`. الجولة السابقة تُحفظ في `receipt_rounds[]`. `POST /compensate/cancel` يرجع للقرار.
  - `POST /close-short` بجسد `{plan_revision}`: إغلاق بالسبب `done_with_shortage`.
- `POST /api/cases/{case_id}/alerts/resend` بجسد `{site}`: يعيد إيميلاً حالته `queued` فقط، حتى 5 محاولات. `alerts[].error ∈ {not_configured, recorded_mode, auth_failed, recipient_refused, connection_failed, send_failed}`.
- مع `RECALLCRAFT_PHARMACIST_KEY` كل `/api/*` يحتاج الترويسة `X-Pharmacist-Key` (مرمّزة URL)، وإلا 401. الاستثناء: `POST receipt` و`receipt-issue` بالرمز في الجسد، و`GET /api/cases/{case_id}` بترويستي `X-Branch-Token` و`X-Branch-Site`.
- مع `RECALLCRAFT_PHARMACIST_EMAIL` كل `receipt-issue` مقبول يرسل إيميلاً للصيدلي (حتى 10 لكل قضية) ويسجل `pharmacist_emailed`.
- `POST /constraints/remove` يعمل أيضاً في `awaiting_receipt` عند وجود نقص مفتوح: يزيل القيد فقط بلا إعادة تخطيط. الجسد `{index, plan_revision, constraints}` و`constraints` هي القائمة كما عُرضت، وأي اختلاف = 409 (نقرة مكررة لا تحذف قيداً ثانياً).
- `alerts[].error = unconfirmed`: انقطع الخادم أثناء إرسال تنبيه، فلا يُعاد تلقائياً ويقرر الصيدلي. تغيّر المخزون بعد الاعتماد يعيد التخطيط ما دام لم يخرج أي تنبيه؛ تنبيه `sent` أو `unconfirmed` قد يكون وصل فرعاً، فتُكمل الخطة المعتمدة.
- `held_lots` يضعها الكود وقت التخطيط: دفعة مذكورة في البلاغ ولم تُستبعد صراحة، أو صف `review` رقم دفعته مشكوك فيه ولم يؤكده الصيدلي (`P1O0` مقابل `P100`). تبقى متاحة في فرعها ولا تُنقل.
- احتياطي الموقع المصدر يُحسب من علب صالحة للنقل فقط: دفعة معلقة في أي موقع، أو في `held_lots`، أو بتاريخي انتهاء مختلفين لا تُحسب.
- `GET /api/drug-names` → `[{name, us_name, arabic[], added_arabic[], builtin, rxcui, added_at}]`. `POST /api/drug-names` بجسد `{name, arabic?}`: المقابل الأمريكي من RxNorm وحده؛ 409 للاسم المرفوض ومعه `suggestion` (الاسم المقترح أو نص فارغ، ولا يُحفظ من نفسه)، و503 إن تعذّر RxNorm (بلا حفظ). `POST /api/drug-names/remove` بجسد `{name}` للإضافات فقط. تُحفظ في `names/drug_names.json` داخل مجلد القضايا، فإعادة نشر الخادم المستضاف تمسحها معها.
- `POST /api/notice-file`: الجسد هو الملف نفسه (PDF إنجليزي حتى 5 MiB و20 صفحة، أو XML حتى 1 MiB). يرجع `{kind, text, pages, image_pages[], sha256}` بلا Claude وبلا حفظ الملف أو فتح قضية. 422 لملف لا نضمن قراءته (عربي في PDF، صفحة ممسوحة، نص مخفي، خانات أو تعليقات، كلمة سر، DOCTYPE، أو XML يخلط النص بحقول مسماة أو يقسم رقماً بين حقول)، ولـ XML أكبر من 1 MiB، ومعه رسالة للصيدلي. 413 لأي جسم أكبر من 5 MiB، و503 إن ظل القارئ مشغولاً بملف آخر بعد انتظار ثانية.
- `POST /api/cases` يقبل اختيارياً `source_file: {kind, sha256, reviewed, edited}`. مع `reviewed=false` يرجع 422 ولا تُفتح قضية، وإلا يُسجَّل `notice_from_file` في سجل التدقيق. البصمة يرسلها المتصفح، فتُقارن بالملف الأصلي عند التدقيق.
- `POST /api/cases` لنص بلاغ له قضية غير مغلقة (النص نفسه بلا اعتبار للمسافات وحالة الأحرف) يرجع 409 ومعه `open_case: {case_id, state}`، بلا فتح قضية وبلا تكلفة. إرسال `duplicate_ok: true` بعد اختيار الصيدلي يفتح قضية جديدة ويُسجَّل `duplicate_accepted`. البلاغ نفسه بصياغة أخرى لا يُكشف هنا، بل بعد القراءة في `checks.related_cases`.
- أثناء عمل الوكيل (`busy=true`) يحاول حفظ القضية قبل تنفيذ الأدوات المسموحة وبعدها، فيُظهر `audit_chain` الخطوات أولاً بأول. فشل حفظ التقدم لا يمنع التحليل، ويبقى الحفظ النهائي إلزامياً. `running_tool` اسم الأداة الجارية أو `null`، للعرض فقط ولا يُبنى عليه قرار؛ بعد انقطاع الخادم قد يبقى اسم آخر أداة رغم `busy=false`.
- `as_of` تاريخ ISO صالح، وغيره 422 قبل فتح القضية.
- أي جسم JSON أكبر من 256 KB = 413، وجسم بلا `Content-Length` = 411 (`backend/api/http_guard.py`). رد 422 يذكر الحقل والسبب ولا يعيد القيمة المرسلة. `plan_revision` و`index` أعداد صحيحة فقط (`true` و`"1"` = 422).
- `stock_overlap[]` في القضية: علب مصدر واحد تطلبها قضية مفتوحة أخرى. تنبيه للصيدلي فقط، بلا حجز.
- إيميل التنبيه يضيف الكود رابط الفرع الموقّع وقت الإرسال فقط، إن عُرف عنوان الموقع (`RECALLCRAFT_PUBLIC_URL` أو `RENDER_EXTERNAL_URL`).
- `phone_approval.nonce` لا يظهر في `GET /api/cases/{case_id}`.

#### `GET /alerts`
إرجاع كل التنبيهات المسجلة (`{alert_id, to, subject, channel, status, case_id}`) للواجهة والتدقيق.

### أشكال البيانات (العضو 3)
- `alerts[]`: `{to, subject, channel, status}` حيث `status ∈ {sent, queued}`.
- `tasks[]`: `{task_id, branch, description, status}` حيث `status ∈ {pending, confirmed}`.
- `plan.lines[]`: `{line_id, from, to, lot, qty, expiry, reason, valid, invalid_reason, approval, reject_reason}` حيث `approval ∈ {pending, approved, rejected}`.
- `impact[]`: `{site, daily_demand, available, days_cover, dispensed_before_stop, below_threshold, shortage_date}`.
- `coverage_after[]`: `{site, available_after, days_cover_after, below_threshold}`.

### القواعد
- نقاط الموافقة لا تُستدعى بقرار النموذج؛ فقط بعد زر المسؤول.
- البريد يُرسل عبر SMTP (Gmail App Password من `.env` فقط) عند `channel=email`؛ `channel=dashboard` يُسجل للعرض بالواجهة.
- قبل التنفيذ تُقارن `inventory_snapshot_hash`؛ إن تغيّرت تُبطل الموافقة وتُعاد القضية إلى `planning`.
