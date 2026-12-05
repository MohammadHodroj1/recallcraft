# contracts.md: العقود بين الأجزاء الثلاثة (مسودة العضو 1)

> الأقسام: **(1) أدوات الوكيل** كتبها العضو 1 (هذه المسودة). **(2) شكل البيانات** يكتبه العضو 2. **(3) نقاط API وحالات الحالة** يكتبها العضو 3.
> يُراجَع الملف كاملاً في اجتماع 30 نوفمبر، وأي تغيير بعده يُبلَّغ للجميع في نفس اليوم.

## 1. أدوات الوكيل

كل أداة دالة Python تأخذ `case_id` أولاً. الأدوات التي تغيّر شيئاً **تقترح فقط** (حالة pending). التنفيذ الفعلي يتم بالكود بعد زر المسؤول، لا بقرار النموذج.

| الأداة | تنفّذها | مدخلات | ما تعيده | تغيّر شيئاً؟ |
|---|---|---|---|---|
| `parse_notice` | العضو 1 | `case_id, raw_text` | `{product, strength, form, manufacturer, lots[], lots_normalized[], expiry, recall_class, reason, quotes{}, needs_clarification, missing[], absent_optional[], rejected[]}` (`lots_normalized`: أحرف كبيرة بلا مسافات أو `-` أو `/`، للمطابقة عند العضو 2) | لا |
| `find_matches` | العضو 2 | `notice` | `[{row_ref, site, product, strength, form, lot, qty, expiry, decision: matched/review/excluded, evidence[]}]` | لا |
| `compute_impact` | العضو 2 | `case_id` | `[{site, daily_demand, available, days_cover, dispensed_before_stop, below_threshold, shortage_date}]` | لا |
| `inventory_snapshot_hash` | العضو 2 | `case_id` | `{hash}` | لا |
| `propose_plan` | العضو 1 | `case_id, constraints[]` (كائنات منظمة، انظر أدناه) + `notice` يفرضه الكود (ليس من Claude) | `{lines[{line_id, from, to, lot, qty, expiry, reason}], uncovered[{site, missing_qty}]}` | يكتب خطة pending |
| `validate_plan` | العضو 1 | `plan` + `notice` و`constraints` يفرضهما الكود (ليسا من Claude) | `[{line_id, valid, invalid_reason}]` | لا |
| `send_alert` | العضو 3 | `to, subject, body, case_id, channel` (`email` أو `dashboard`) | `{alert_id, status}` | **تنفيذ فقط بعد الموافقة** (الأولوية: الخطوة 4 مراجعة، الخطوة 10 تنفيذ) |
| `log_event` | العضو 2 | `case_id, actor (agent/user), action, details` | `{event_id, time}` | يكتب في سجل التدقيق فقط (لا يُحذف ولا يُعدّل) |

> اتفاق 30 نوفمبر (العضو 1 والعضو 3): أُضيف `channel` لـ `send_alert`، وأُضيفت حقول العرض لكل سطر في `find_matches` (تحتاجها شاشة موافقة 1)، وأُضيفت `log_event` لسجل القرارات. ينتظر موافقة العضو 2 على ما يخصه.

### قواعد ثابتة
- حقول `parse_notice` الإلزامية أربعة: `product` و`lots` و`strength` و`form`. نقص أي منها (أو رفض اقتباسه) يضع القضية في `needs_clarification` ويدرج الاسم في `missing`.
- `send_alert` كما يراه Claude: `{site, subject, body, channel}` فقط، و`site` محصور بوجهات الخطة الحالية. الكود يحوّل الموقع إلى `to` (من `site_contacts.py`) ويفرض `case_id`، ويرفض موقعاً مجهولاً أو تنبيهاً ثانياً لموقع نفسه في الخطة. توقيع الدالة نفسها (`to, subject, body, case_id, channel`) لم يتغير.
- `propose_plan` و`validate_plan` يفرض الكود عليهما أيضاً `suspended` (أسطر الموافقة 1: `[{site, lot}]`) و`today` (من `as_of` في القضية إن وُجد). خطة فارغة تُغلق عند الموافقة 2 بالسبب `no_transfer`.
- قيم `decision` الوحيدة: `matched` · `review` · `excluded`. القرار بقاعدة في الكود، لا بثقة النموذج.
- كل حقل في `parse_notice` معه اقتباس حرفي في `quotes`، ويتحقق الكود أن النص موجود حرفياً في البلاغ، وإلا يُرفض الحقل.
- `propose_plan` للمستحضر نفسه فقط (الاسم + التركيز + الشكل)، وبقاعدة FEFO.
- الوكيل لا يصل إلى بيانات مرضى، ولا يقدّم نصيحة علاجية أو جرعة أو بديلاً دوائياً.
- محتوى البلاغ يُمرَّر دائماً كبيانات داخل رسالة المستخدم، ولا يُدمج في تعليمات النظام.
- الفحص قبل التنفيذ: إن اختلف `inventory_snapshot_hash` عن وقت الموافقة 2 تبطل الموافقة ويعود الوكيل لـ `compute_impact`.
- رفض سطر: يُضاف قيده المنظم إلى `constraints[]` ويُستدعى `propose_plan` من جديد.
- شكل القيد: `{type, value, note?}` حيث `type` أحد: `exclude_source` (value = اسم الموقع) · `exclude_lot` (value = رقم الدفعة) · `max_qty` (value = عدد صحيح موجب، سقف كل سطر نقل). `note` نص اختياري. نوع أو قيمة غير صالحين يرفعان ValueError.
- قواعد الخطة (ثوابت في `plan_builder.py`): حد التغطية 5 أيام، الهدف 7 أيام، أدنى صلاحية متبقية 3 شهور، الكمية تُقرّب لأسفل لمضاعفات 10، المستودع يحتفظ بـ 20 على الأقل، والفرع المحتاج لا يكون مصدراً.

## 2. شكل البيانات (العضو 2)
_(يُكتب)_

## 3. نقاط API وحالات الحالة (العضو 3)
### حالات القضية (متفق عليها بين العضو 1 والعضو 3، 30 نوفمبر)
`matching` · `needs_clarification` · `awaiting_confirmation` · `planning` · `awaiting_plan_approval` · `executing` · `awaiting_receipt` · `closed` (السبب: `done` أو `no_impact`).
الأسماء ثابتة بالإنجليزي. التفاصيل والانتقالات والمؤجّل في [README.md](README.md).

### نقاط API
_(يكتبها العضو 3)_
