# shared_sample: مثال العقد المشترك

`sample_case.json` هو شكل ما يعيده `GET /cases/CASE-001` للحالة المرجعية (سحب Amoxicillin 500 mg كبسولات، الدفعة B-204).

- العضو 3 يبني الواجهة عليه، والعضو 1 والعضو 2 يطابقان مخرجات أدواتهما مع شكله.
- البيانات اصطناعية بالكامل، وحالة القضية فيه `awaiting_confirmation`.
- المفاتيح العليا: `case_id` و`state` و`close_reason` و`notice` و`lines` و`impact` و`plan` و`coverage_after` و`alerts` و`tasks` و`audit`.
- لا يُعدَّل شكله إلا باتفاق الفريق وتحديث `contracts.md`؛ اختبار `tests/test_contracts.py` يفحصه.
- `load_sample_case()` في `__init__.py` تعيد نسخة جديدة منه في كل استدعاء.
