"""قاموس الأسماء: RxNorm يحدد المقابل الأمريكي، والإضافة العربية تطلب مراجعة ولا تطابق ولا تستبعد وحدها."""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from backend.agent import drug_names
from backend.agent.external_http import ExternalToolError
from backend.agent.notice_checks import check_notice
from backend.agent.rxnorm_lookup import build_search_term, is_name_plausible
from backend.api import live_app
from backend.data import tools

# إجابات RxNorm الحقيقية (22 ديسمبر 2026)
RXNORM = {"frusemide": ("4603", "IN", "furosemide"), "furosemide": ("4603", "IN", "furosemide"), "paracetamol": ("161", "IN", "acetaminophen"),
          "metronidazole": ("6922", "IN", "metronidazole"), "amoxicillin": ("723", "IN", "amoxicillin"), "acetaminophen": ("161", "IN", "acetaminophen"),
          "amoxycillin": ("723", "IN", "amoxicillin"), "acetylsalicylic acid": ("1191", "IN", "aspirin"), "folic acid": ("4511", "IN", "folic acid"),
          "cefalexin": ("2231", "IN", "cephalexin"), "cephalexin": ("2231", "IN", "cephalexin"), "insulin": ("253182", "IN", "insulin, regular, human"),
          "panadol": ("202432", "BN", "Panadol"), "augmentin": ("151392", "BN", "Augmentin"), "metformin hydrochloride": ("235743", "PIN", "metformin hydrochloride")}
INGREDIENTS = {"202432": ["acetaminophen"], "151392": ["clavulanate", "amoxicillin"], "235743": ["metformin"]}
CLOSE = {"warfarn": [None, "warfarin", "WARFARIN"]}


def fake_fetch(tool, url, params=None, **_):
    if url.endswith("/rxcui.json"):
        hit = RXNORM.get(params["name"])
        return {"idGroup": {"rxnormId": [hit[0]]} if hit else {}}, "live"
    if url.endswith("/approximateTerm.json"):
        return {"approximateGroup": {"candidate": [{"rxcui": "11289", "name": name} for name in CLOSE.get(params["term"], [])]}}, "live"
    rxcui = url.split("/")[-2]
    if url.endswith("/related.json"):
        return {"relatedGroup": {"conceptGroup": [{"tty": "IN", "conceptProperties": [{"name": name} for name in INGREDIENTS[rxcui]]}]}}, "live"
    tty, name = next(row[1:] for row in RXNORM.values() if row[0] == rxcui)
    return {"properties": {"tty": tty, "name": name}}, "live"


class DrugNameTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (mock.patch.dict(os.environ, {"RECALLCRAFT_CASES_DIR": folder.name}),
                      mock.patch.object(drug_names, "fetch_json", side_effect=fake_fetch)):
            patch.start()
            self.addCleanup(patch.stop)
        self.http = TestClient(live_app.app)

    def add(self, name, arabic=""):
        return self.http.post("/api/drug-names", json={"name": name, "arabic": arabic})

    def row(self, name):
        return next((r for r in self.http.get("/api/drug-names").json() if r["name"] == name), None)

    def test_us_name_comes_from_rxnorm_and_pairs_work_everywhere(self):
        self.assertIsNone(self.row("frusemide"))
        self.assertEqual(self.add("Frusemide", "فروسيميد").status_code, 200)
        self.assertEqual((self.row("frusemide")["us_name"], self.row("frusemide")["added_arabic"]), ("furosemide", ["فروسيميد"]))
        self.assertTrue(is_name_plausible("Frusemide", "furosemide 40 MG Oral Tablet"))
        self.assertEqual(build_search_term({"product": "فروسيميد", "strength": "40 ملغ", "form": "أقراص"}), "frusemide 40 mg tablet")
        text = "Brand: X\nProduct: Frusemide 40 mg Tablets\nLot: B-204\nDrug name: Furosemide"
        self.assertEqual(check_notice(text, {"lots": ["B-204"]})["blocking"], [])
        self.assertEqual(self.http.get("/api/cases").json(), [])  # ملف القاموس لا يُقرأ كقضية

    def test_added_names_ask_for_review_and_never_match_alone(self):
        self.add("frusemide", "فروسيميد")
        for name in ("Furosemide", "فروسيميد", "دواء فروسيميد 40 ملغ"):
            with self.subTest(name=name):
                self.assertIsNone(tools._compare_known_names(name, "Frusemide")[0])
        # كتابة عربية خاطئة لدواء آخر لا تستبعد الصف ولا تطابقه
        self.add("metronidazole", "أموكسيل")
        rows = tools.find_matches("T", {"product": "أموكسيل", "strength": "500 mg", "form": "Capsules", "lots": ["B-204"]})
        affected = {row["decision"] for row in rows if row["lot"].replace("-", "") == "B204" and "250" not in json.dumps(row)}
        self.assertEqual(affected, {"review"})

    def test_bad_input_is_refused_and_nothing_is_saved(self):
        for name, arabic in (("warfarn", ""), ("panadol", ""), ("", ""), ("<b>", ""), ("40 mg", ""), ("amoxicillin", ""),
                             ("metronidazole", ""), ("frusemide", "أموكسيسيلين"), ("frusemide", "كبسولات"), ("frusemide", "دواء"),
                             ("frusemide", "abc"), ("frusemide", "فروسيميد 40")):
            with self.subTest(name=name, arabic=arabic):
                self.assertEqual(self.add(name, arabic).status_code, 409)
        with mock.patch.object(drug_names, "fetch_json", side_effect=ExternalToolError("down")):
            self.assertEqual(self.add("frusemide").status_code, 503)
        self.assertEqual(drug_names.read_added(), [])

    def test_refusal_tells_the_pharmacist_what_to_write(self):
        for name, suggestion, words in (("warfarn", "warfarin", "هل تقصد"), ("panadol", "acetaminophen", "اسم تجاري"),
                                        ("metformin hydrochloride", "metformin", "ملح"), ("augmentin", "", "أكثر من مادة"),
                                        ("insulin", "", "اسم عام"), ("sodium", "", "كلمة عامة"), ("xyzdrug", "", "تأكد")):
            with self.subTest(name=name):
                answer = self.add(name, "تجربة")
                self.assertEqual((answer.status_code, answer.json()["suggestion"]), (409, suggestion))
                self.assertIn(words, answer.json()["detail"])
        self.assertEqual(drug_names.read_added(), [])

    def test_one_dropped_call_is_retried(self):
        calls = []

        def flaky(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise ExternalToolError("timed out")
            return fake_fetch(*args, **kwargs)
        with mock.patch.object(drug_names, "fetch_json", side_effect=flaky):
            self.assertEqual(self.add("frusemide").status_code, 200)

    def test_two_word_names(self):
        self.assertEqual(self.add("Acetylsalicylic  Acid").json()["us_name"], "aspirin")
        self.assertIsNone(tools._compare_known_names("Aspirin 81 mg Tablets", "Acetylsalicylic acid")[0])
        self.assertIsNone(tools._compare_known_names("Acetylsalicylic acid", "Aspirin")[0])
        self.assertTrue(is_name_plausible("Acetylsalicylic acid", "aspirin 81 MG Oral Tablet"))
        self.assertEqual(self.add("folic acid", "فوليك").status_code, 200)
        self.assertFalse(is_name_plausible("Folic acid", "ascorbic acid 500 MG Oral Tablet"))

    def test_shared_words_do_not_make_two_drugs_alike(self):
        self.assertFalse(is_name_plausible("Amoxicillin 500 mg Capsules", "doxycycline 100 MG Oral Capsule"))
        self.assertTrue(is_name_plausible("Amoxicillin 500 mg Capsules", "amoxicillin 500 MG Oral Capsule"))

    def test_two_spellings_of_one_drug_share_the_arabic_name(self):
        self.add("cephalexin", "سيفالكسين")
        self.assertEqual(self.add("cefalexin", "سيفالكسين").status_code, 200)  # الدواء نفسه، ليس «دواء آخر»
        self.assertEqual(self.add("frusemide", "سيفالكسين").status_code, 409)
        self.assertEqual(self.add("amoxycillin", "أموكسيسيلين").json()["us_name"], "amoxicillin")

    def test_new_pair_brings_back_a_row_that_was_excluded(self):
        """بلاغ أمريكي Furosemide ومخزون أردني Frusemide: قبل الإضافة الصف ضائع، وبعدها ينتظر قرار الصيدلي."""
        folder = Path(tempfile.mkdtemp(dir=os.environ["RECALLCRAFT_CASES_DIR"]))
        (folder / "branch_A.csv").write_text("site,product,strength,form,lot,qty,expiry,daily_demand,dispensed_before_stop\n"
                                             "Branch A,Frusemide,40 mg,Tablets,F-10,30,2027-09,2,0\n"
                                             "Branch A,Frusemide,40 mg,Tablets,F-11,30,2027-09,2,0\n", encoding="utf-8")
        notice = {"product": "Furosemide", "strength": "40 mg", "form": "Tablets", "lots": ["F-10"]}
        with mock.patch.object(tools, "INVENTORY_DIR", folder):
            before = tools.find_matches("T", notice)
            self.add("frusemide")
            after = tools.find_matches("T", notice)
        self.assertEqual([row["decision"] for row in before], ["excluded", "excluded"])
        self.assertEqual([row["decision"] for row in after], ["review", "excluded"])  # الدفعة الأخرى تبقى خارج السحب
        self.assertIn("RxNorm 4603", after[0]["evidence"][0]["detail"])

    def test_every_base_name_has_its_rxnorm_code(self):
        self.assertEqual({row["name"] for row in drug_names.list_names()}, set(drug_names.BASE_RXCUI))

    def test_us_spelling_joins_the_existing_line(self):
        self.add("frusemide")
        self.add("furosemide", "فروسيميد")
        self.add("acetaminophen", "بنادول")
        self.assertEqual([item["name"] for item in drug_names.read_added()], ["frusemide", "paracetamol"])
        self.assertEqual(self.row("paracetamol")["added_arabic"], ["بنادول"])

    def test_only_added_names_can_be_removed(self):
        self.add("frusemide")
        remove = lambda name: self.http.post("/api/drug-names/remove", json={"name": name}).status_code
        self.assertEqual((remove("amoxicillin"), remove("frusemide"), remove("frusemide")), (409, 200, 409))
        self.assertIsNone(self.row("frusemide"))
        self.assertTrue(self.row("amoxicillin"))

    def test_pharmacist_key_protects_the_dictionary(self):
        with mock.patch.dict(os.environ, {"RECALLCRAFT_PHARMACIST_KEY": "k"}):
            self.assertEqual((self.add("frusemide").status_code, self.http.get("/api/drug-names").status_code), (401, 401))

    def test_mock_page_shows_the_same_base_names(self):
        page = Path("web/live.html").read_text(encoding="utf-8")
        shown = json.loads(re.search(r"const mockNames=(\[.*?\]);  //", page).group(1))
        self.assertEqual(shown, [[r["name"], r["us_name"], r["arabic"], r["rxcui"]] for r in drug_names.list_names()])


if __name__ == "__main__":
    unittest.main()
