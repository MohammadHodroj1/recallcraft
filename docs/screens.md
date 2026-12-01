# مواصفة الشاشات

المرجع البصري: `docs/mockup/recallcraft_screens.html`. المصدر الوحيد للبيانات: `backend/shared_sample/sample_case.json` (شكل `GET /cases/{id}`).
نقاط API المذكورة مسودة حتى يكتب العضو 3 القسم 3 من `contracts.md` (الآن تعيد 501 ما عدا GET).

## 1. قائمة القضايا

| العنصر | يعرض | الحقل |
|---|---|---|
| بطاقة قضية | رقم القضية | `case_id` |
| | اسم الصنف | `notice.fields.product.value` |
| | الدفعة | `notice.fields.lots.value` |
| | الفئة (Class) | `notice.fields.recall_class.value` |
| | الحالة | `state` |
| ترتيب | القضايا بانتظار قرار (`awaiting_confirmation` و`awaiting_plan_approval`) أولاً | `state` |

| الزر | الطلب |
|---|---|
| فتح القضية | `GET /cases/{id}` |
| قضية جديدة | ينقل لشاشة 2 |

يظهر دائماً. القائمة نفسها من `GET /cases`.

## 2. قضية جديدة

| العنصر | يعرض | الحقل |
|---|---|---|
| نص البلاغ | حقل نص | `notice.raw_text` (يُرسل) |
| ملفات المخزون | أسماء الملفات المرفوعة | لا حقل بعد (يحدده العضو 2) |

| الزر | الطلب |
|---|---|
| ابدأ الوكيل | `POST /cases` (الحالة تبدأ `matching`) |

## 3. صفحة القضية

الشريط العلوي والتقدم (يظهران في كل الحالات):

| العنصر | الحقل | ملاحظة |
|---|---|---|
| العنوان والفئة | `case_id` و`notice.fields.product` و`recall_class` | |
| الحالة | `state` | `close_reason` عند `closed` |
| مراحل القضية | `state` | مطابقة، موافقة 1، تخطيط، موافقة 2، تنفيذ، استلام، مغلقة |
| مؤشرات (KPI) | مواقع متأثرة = عدد `lines` بقرار `matched`، علب معلّقة = مجموع `qty` لها، فروع تحت الحد = عدد `impact[].below_threshold`، أقل تغطية = أقل `coverage_after[].days_cover_after` | |
| سجل القرارات | `audit[]` (`time` و`actor` و`action` و`details`) | جانب الصفحة، دائماً |

### البلاغ والأدلة

| العنصر | الحقل | الحالة |
|---|---|---|
| نص البلاغ مع إبراز الاقتباس | `notice.raw_text` | من `awaiting_confirmation` فما بعد |
| الحقول المستخرجة | `notice.fields.*.value` | نفسه |
| شارة "الاقتباس موجود حرفياً" | `notice.fields.*.quote` (يتحقق منه `verify_quotes`) | نفسه |
| حالة `matching` | هيكل تحميل بدون بيانات | `matching` |

### موافقة 1: تأكيد الأسطر (حالة `awaiting_confirmation`)

| العنصر | الحقل |
|---|---|
| مجموعة مطابق / بحاجة مراجعة / مستبعد | `lines[].decision` (`matched` / `review` / `excluded`) |
| نص السطر: الموقع، الدفعة، الكمية، الانتهاء | `lines[].site` و`lot` و`qty` و`expiry` |
| شارات الأدلة (الصنف، التركيز، الشكل، الدفعة) | `lines[].evidence[]` (`check` و`ok` و`detail`) |
| سبب الاستبعاد | `evidence[]` التي `ok=false` |
| خانة تفعيل سطر | تعديل محلي ثم يُرسل |

| الزر | الطلب |
|---|---|
| تأكيد الأسطر وتعليق الدفعة | `POST /cases/{id}/confirm-lines` (الأسطر المؤكدة) ثم الحالة `planning` |
| إغلاق القضية: لا أثر (إن لم يُؤكَّد سطر) | نفس الطلب، والنتيجة `closed` و`close_reason=no_impact` |

بعد الحالة تُعرض الموافقة للقراءة فقط.

## 4. الأثر (أيام التغطية)

يظهر من `planning` فما بعد. لا يظهر عند `no_impact`.

| العنصر | الحقل |
|---|---|
| اسم الفرع | `impact[].site` |
| المخزون ÷ الاستهلاك = الأيام | `available` و`daily_demand` و`days_cover` |
| لون الشريط (أحمر تحت الحد) | `below_threshold` |
| شريط "بعد الخطة" | `coverage_after[].days_cover_after` (يظهر من `awaiting_plan_approval`) |
| تاريخ النفاد المتوقع | `impact[].shortage_date` (قد يكون null) |

## 5. موافقة 2: خطة إعادة التوزيع (حالة `awaiting_plan_approval`)

| العنصر | الحقل |
|---|---|
| رقم السطر | `plan.lines[].line_id` |
| من ← إلى | `from` و`to` |
| الدفعة والكمية والانتهاء | `lot` و`qty` و`expiry` |
| السبب (FEFO) | `reason` |
| شارة "صالح" أو سبب عدم الصلاحية | `valid` و`invalid_reason` |
| حالة السطر (موافق عليه / مرفوض) | `approval` (`pending` / `approved` / `rejected`) |
| سبب الرفض المعروض | `reject_reason` |
| فحص بصمة المخزون | من `inventory_snapshot_hash` (لا حقل في الحالة بعد) |

| الزر | الطلب |
|---|---|
| موافقة (سطر) | `POST /cases/{id}/approve-plan` (`line_id`) |
| رفض + سبب | `POST /cases/{id}/reject-line` (`line_id` و`reason`) ثم الحالة `planning` من جديد |
| تنفيذ الأسطر الموافق عليها (مفعّل عند موافقة كل الأسطر) | `POST /cases/{id}/approve-plan` للأسطر كلها، ثم الحالة `executing` |

سطر مرفوض يعود به الوكيل إلى `planning` بقيد جديد. تغيّر البصمة يبطل الموافقة.

## 6. التنفيذ (حالات `executing` و`awaiting_receipt` و`closed`)

| العنصر | الحقل |
|---|---|
| جدول التنبيهات: إلى، الموضوع، القناة، الحالة | `alerts[]` (`to` و`subject` و`channel` و`status`) |
| جدول المهام: وصف المهمة وحالتها | `tasks[]` (`description` و`status`) |
| بطاقة الإغلاق | `state=closed` و`close_reason` |

لا أزرار في هذه الشاشة. التأكيد من شاشة الفرع. (شكل عناصر `alerts` و`tasks` يحدده العضو 3 و`sample_case.json` الآن فيهما قائمة فارغة.)

## 7. سجل القرارات

| العنصر | الحقل |
|---|---|
| الوقت | `audit[].time` |
| الفاعل (وكيل أو مستخدم) | `audit[].actor` |
| الفعل والتفاصيل | `audit[].action` و`audit[].details` |

يظهر في كل حالة، للقراءة فقط، والأحدث في الأسفل. يُكتب عبر `log_event` فقط.

## 8. شاشة الفرع

| العنصر | يعرض | الحقل |
|---|---|---|
| اختيار الفرع (A أو B) | تبويبات | `plan.lines[].to` |
| مهمة استلام | الكمية والدفعة والمصدر | `plan.lines[]` التي `to` = الفرع |
| مهمة عزل الدفعة | الكمية في الفرع | `lines[]` التي `site` = الفرع و`decision=matched` |
| حالة التأكيد | تم أو بانتظار | `tasks[].status` |
| فارغة | "لا مهام بعد" | قبل `awaiting_receipt` |

| الزر | الطلب |
|---|---|
| تأكيد الاستلام | `POST /tasks/{id}/confirm`، وعند تأكيد كل الفروع تصبح الحالة `closed` و`close_reason=done` |
