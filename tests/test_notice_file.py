"""قراءة البلاغ من ملف: النص الناقص أو المغلوط يُرفض، ولا تحليل قبل مراجعة الصيدلي."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from fpdf import FPDF
from PIL import Image

from backend.agent import case_store, notice_file, pdf_text_worker
from backend.agent.notice_file import NoticeFileError, read_notice_file
from backend.api import live_app

LINES = ["DRUG RECALL NOTICE", "Product: Amoxicillin 500 mg capsules", "Lots: B-204, C-311, 7741/A",
         "Expiry: 2027-03-31", "Strength: 0.5 g"]


def make_pdf(draw=None, lines=LINES, **output):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=13)
    for line in lines:
        pdf.cell(0, 9, line, new_x="LMARGIN", new_y="NEXT")
    if draw:
        draw(pdf)
    return bytes(pdf.output())


def picture(width):
    return lambda pdf: pdf.image(Image.new("RGB", (60, 80), "gray"), 0, 90, width)


class ReadPdfTests(unittest.TestCase):
    def refused(self, data, problem):
        with self.assertRaises(NoticeFileError) as caught:
            read_notice_file(data)
        self.assertEqual(caught.exception.problem, problem)
        unsafe = problem in notice_file.COPY_IS_UNSAFE
        self.assertIn("لا تنسخ" if unsafe else "الصق نص البلاغ", str(caught.exception))

    def test_every_line_arrives_exactly(self):
        result = read_notice_file(make_pdf())
        self.assertEqual(result["text"].split("\n"), LINES)
        self.assertEqual((result["kind"], result["pages"], result["image_pages"]), ("pdf", 1, []))
        self.assertEqual(len(result["sha256"]), 64)

    def test_lot_split_at_line_end_is_refused(self):
        data = make_pdf(lambda pdf: pdf.multi_cell(60, 9, "Recalled AB-\n9912 now"), lines=[])
        self.refused(data, "split_number")  # وإلا قد تلتصق خانتان: B- وتحتها C-311
        data = make_pdf(lambda pdf: pdf.multi_cell(40, 9, "Stop quaran-\ntine now"), lines=[])
        self.assertIn("quaran-\ntine", read_notice_file(data)["text"])

    def test_arabic_pdf_is_refused(self):
        font = Path(os.environ.get("WINDIR", "")) / "Fonts" / "arial.ttf"
        if not font.exists():
            font = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        if not font.exists():
            self.skipTest("no Arabic font")

        def arabic(pdf):
            pdf.add_font("A", "", str(font))
            pdf.set_font("A", size=13)
            pdf.cell(0, 9, "رقم الدفعة: B-204")
        self.refused(make_pdf(arabic), "arabic")

    def test_scan_is_refused_even_with_text_under_it(self):
        self.refused(make_pdf(picture(210), lines=[]), "scan")
        self.refused(make_pdf(picture(210)), "scan")

    def test_one_scanned_page_refuses_the_whole_file(self):
        def second(pdf):
            pdf.add_page()
            pdf.image(Image.new("RGB", (60, 80), "gray"), 10, 10, 60)
        self.refused(make_pdf(second), "scan")

    def test_small_picture_is_reported_not_refused(self):
        self.assertEqual(read_notice_file(make_pdf(picture(30)))["image_pages"], [1])

    def test_hidden_text_is_refused(self):
        def hidden(pdf):
            with pdf.local_context(text_mode="INVISIBLE"):
                pdf.cell(0, 9, "Lot: 8-204")
        self.refused(make_pdf(hidden), "hidden_text")

        def white(pdf):
            pdf.set_text_color(255, 255, 255)
            pdf.cell(0, 9, "Lot: B-999")
        self.refused(make_pdf(white), "hidden_text")

        def covered(pdf):
            pdf.text(20, 150, "Lot: B-204")
            pdf.set_fill_color(255, 255, 255)
            pdf.rect(10, 140, 80, 15, style="F")
            pdf.text(20, 150, "Lot: B-240")
        self.refused(make_pdf(covered), "hidden_text")
        self.refused(make_pdf(lambda pdf: pdf.text(300, 150, "Lot: B-999")), "hidden_text")

    def test_joined_letters_are_not_taken_for_covered_text(self):
        def joined(pdf):
            pdf.add_font("D", "", str(font))
            pdf.set_font("D", size=13)
            pdf.set_text_shaping(True)
            pdf.cell(0, 9, "Stop dispensing: official notification, affected lot B-204")
        font = Path(os.environ.get("WINDIR", "")) / "Fonts" / "calibri.ttf"
        if not font.exists():
            font = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        if not font.exists():
            self.skipTest("no font with ligatures")
        self.assertIn("official notification, affected lot B-204", read_notice_file(make_pdf(joined))["text"])

    def test_white_text_on_a_dark_table_header_is_fine(self):
        def header(pdf):
            pdf.set_fill_color(0, 60, 50)
            pdf.set_text_color(255, 255, 255)
            pdf.cell(60, 9, "Lot number", fill=True)
        self.assertIn("Lot number", read_notice_file(make_pdf(header))["text"])

    def test_small_raised_digit_never_joins_a_number(self):
        def raised(text):
            def draw(pdf):
                pdf.cell(pdf.get_string_width(text) + 2 * pdf.c_margin, 9, text)
                pdf.set_x(pdf.get_x() - 2 * pdf.c_margin)
                pdf.char_vpos = "SUP"
                pdf.cell(5, 9, "1")
            return make_pdf(draw)
        self.refused(raised("Lot B-204"), "glued")
        self.assertIn("JFDA", read_notice_file(raised("JFDA"))["text"])

    def test_struck_out_lot_is_refused(self):
        def struck(pdf):
            pdf.text(20, 150, "Lot: B-204")
            pdf.line(18, 148.4, 60, 148.4)
        self.refused(make_pdf(struck), "strike")
        self.assertIn("B-204", read_notice_file(make_pdf(lambda pdf: (
            pdf.text(20, 150, "Lot: B-204"), pdf.line(18, 151.5, 60, 151.5))))["text"])

    def test_attachment_inside_the_file_is_refused(self):
        self.refused(make_pdf(lambda pdf: pdf.embed_file(basename="lots.txt", bytes=b"Lot Z-9")), "attachments")

    def test_text_written_over_the_page_is_refused(self):
        self.refused(make_pdf(lambda pdf: pdf.free_text_annotation("Lot Z-9", x=20, y=150, w=60, h=10)), "annotations")

    def test_password_broken_long_and_empty_files(self):
        self.refused(make_pdf(lambda pdf: pdf.set_encryption("owner", "user")), "password")
        self.refused(b"%PDF-1.7\nnot really", "broken")
        self.refused(make_pdf(lambda pdf: [pdf.add_page() for _ in range(20)]), "too_many_pages")
        self.refused(make_pdf(lines=[]), "empty")
        self.refused(b"", "empty")
        self.refused(b"MZ\x90 program", "type")

    def test_unreadable_font_is_refused(self):
        with mock.patch.object(notice_file, "_run_worker", return_value={"texts": ["Lot \ue01f\ue020"], "image_pages": []}):
            self.refused(make_pdf(), "garbled")

    def test_slow_or_crashed_reader_never_hangs_or_leaks_secrets(self):
        with mock.patch.object(notice_file.subprocess, "run", side_effect=notice_file.subprocess.TimeoutExpired("x", 1)):
            self.refused(make_pdf(), "slow")
        crashed = mock.Mock(returncode=-11, stdout=b"")
        with mock.patch.dict(os.environ, {"FAKE_SECRET": "x"}), \
                mock.patch.object(notice_file.subprocess, "run", return_value=crashed) as run:
            self.refused(make_pdf(), "broken")
        self.assertLessEqual(set(run.call_args.kwargs["env"]), {"SYSTEMROOT", "PATH", "LD_LIBRARY_PATH"})

    def test_page_limit_matches_the_message(self):
        self.assertIn(f"أطول من {pdf_text_worker.MAX_PAGES} صفحة", notice_file.PROBLEMS["too_many_pages"])


class ReadXmlTests(unittest.TestCase):
    def read(self, body):
        return read_notice_file(('<?xml version="1.0" encoding="UTF-8"?>' + body).encode())["text"]

    def refused(self, body, problem):
        with self.assertRaises(NoticeFileError) as caught:
            self.read(body)
        self.assertEqual(caught.exception.problem, problem)

    def test_fields_attributes_and_empty_fields_are_visible(self):
        text = self.read('<notice xmlns="urn:x"><productName>Amoxicillin</productName><lots><lot_number>B-204</lot_number>'
                         '<lot_number expiry="2027-03-31">C-311</lot_number><lot_number/></lots></notice>')
        self.assertEqual(text.split("\n"), [
            "Notice:", "  Product name: Amoxicillin", "  Lots:", "    Lot number: B-204", "    Lot number: C-311",
            "      Lot number expiry: 2027-03-31", "    Lot number:"])

    def test_two_lots_never_stick_together(self):
        self.assertEqual(self.read("<p>Lots <b>D-1</b><b>D-2</b></p>"), "P: Lots D-1 D-2")
        self.assertEqual(self.read("<p>Lot B-<b>204</b> now</p>"), "P: Lot B-204 now")
        self.refused("<p>Lot 20<b>4</b></p>", "glued_xml")

    def test_arabic_xml_keeps_lot_and_date_order(self):
        text = self.read("<بلاغ><الدفعة>B-204</الدفعة><الانتهاء>2027-03-31</الانتهاء></بلاغ>")
        self.assertIn("الدفعة: B-204", text)
        self.assertIn("الانتهاء: 2027-03-31", text)

    def test_mixed_fields_never_lose_their_meaning(self):
        # إسقاط اسم unaffectedLot يجعل الدفعة السليمة جزءاً من نص السحب
        self.refused("<notice>Recall <recalledLot>B-204</recalledLot>"
                     "<unaffectedLot>C-311</unaffectedLot></notice>", "mixed_xml")

    def test_line_breaks_and_bold_inside_text_are_still_read(self):
        # تنسيق عادي بلا اسم حقل لا يُرفض
        text = notice_file.read_notice_file(b"<notice>Recall Amoxicillin<br/>Lot: <b>B-204</b></notice>")["text"]
        self.assertIn("Lot: B-204", text)

    def test_inline_markup_never_splits_dates_or_decimals(self):
        for body in ("<expiry><b>2027</b>-03-31</expiry>", "<strength><b>0</b>.5 mg</strength>"):
            with self.subTest(body=body):
                self.refused(body, "glued_xml")

    def test_attacks_and_bad_files(self):
        self.refused('<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>', "doctype")
        self.refused("<a><b></a>", "bad_xml")
        self.refused("<a>" * 60 + "x" + "</a>" * 60, "deep")
        self.refused("<a>" + "<b/>" * 4000 + "</a>", "deep")
        self.refused("<a>" + " " * notice_file.MAX_XML_BYTES + "</a>", "deep")
        self.refused("<a><lot/></a>", "empty")

    def test_utf16_file(self):
        data = '<?xml version="1.0" encoding="UTF-16"?><lot>B-204</lot>'.encode("utf-16")
        self.assertEqual(read_notice_file(data)["text"], "Lot: B-204")


class NoticeFileApiTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (mock.patch.dict(os.environ, {"RECALLCRAFT_CASES_DIR": folder.name}),
                      mock.patch.object(live_app, "_start")):
            patch.start()
            self.addCleanup(patch.stop)
        self.http = TestClient(live_app.app)

    def test_upload_returns_text_and_opens_no_case(self):
        reply = self.http.post("/api/notice-file", content=make_pdf())
        self.assertEqual(reply.status_code, 200)
        self.assertIn("B-204", reply.json()["text"])
        self.assertEqual(case_store.list_cases(), [])

    def test_refusals_have_clear_codes(self):
        self.assertEqual(self.http.post("/api/notice-file", content=b"hello").status_code, 422)
        self.assertEqual(self.http.post("/api/notice-file", content=b"%PDF-" + b"0" * notice_file.MAX_FILE_BYTES).status_code, 413)
        for data in (b"<notice>Recall <unaffectedLot>C-311</unaffectedLot></notice>",
                     b"<expiry><b>2027</b>-03-31</expiry>"):
            with self.subTest(data=data):
                self.assertEqual(self.http.post("/api/notice-file", content=data).status_code, 422)
        long_text = ("<a>" + "x" * (live_app.MAX_NOTICE_CHARS + 1) + "</a>").encode()
        self.assertEqual(self.http.post("/api/notice-file", content=long_text).status_code, 422)
        with mock.patch.object(notice_file, "read_notice_file", side_effect=notice_file.ReaderBusy):
            self.assertEqual(self.http.post("/api/notice-file", content=b"<a/>").status_code, 503)

    def test_pharmacist_key_protects_upload(self):
        with mock.patch.dict(os.environ, {"RECALLCRAFT_PHARMACIST_KEY": "k"}):
            self.assertEqual(self.http.post("/api/notice-file", content=b"<a>b</a>").status_code, 401)

    def test_no_analysis_before_review(self):
        source = {"kind": "pdf", "sha256": "a" * 64, "reviewed": False}
        body = {"raw_text": "Lot: B-204", "source_file": source}
        self.assertEqual(self.http.post("/api/cases", json=body).status_code, 422)
        self.assertEqual(case_store.list_cases(), [])
        live_app._start.assert_not_called()
        source.update(reviewed=True, edited=True)
        reply = self.http.post("/api/cases", json=body)
        self.assertEqual(reply.status_code, 202)
        case = case_store.load_case(reply.json()["case_id"])
        entry = case["audit_chain"][0]
        self.assertEqual((entry["actor"], entry["action"]), ("user", "notice_from_file"))
        self.assertIn("a" * 64, entry["details"])
        self.assertIn("edited", entry["details"])

    def test_pasted_text_still_needs_no_file(self):
        reply = self.http.post("/api/cases", json={"raw_text": "Lot: B-204"})
        self.assertEqual(reply.status_code, 202)
        self.assertEqual(case_store.load_case(reply.json()["case_id"])["audit_chain"], [])


if __name__ == "__main__":
    unittest.main()
