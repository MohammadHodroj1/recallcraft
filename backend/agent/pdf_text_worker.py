"""عملية منفصلة تستخرج نص PDF: البايتات من stdin، وJSON إلى stdout.

منفصلة لأن الملف من خارج النظام وpdfium مكتبة C: ملف تالف يوقف هذه العملية وحدها، لا الخادم.
تشغّلها notice_file.py بخيار -I وبلا متغيرات البيئة، فلا يصلها أي مفتاح.

الفكرة: نرسم الصفحة ونتأكد أن كل حرف استخرجناه ظاهر عليها. أي فرق نكتشفه بين الظاهر والمستخرج = رفض.
"""
import bisect
import ctypes
import json
import re
import sys

MAX_PAGES = 20
MAX_CHARS = 40000
MEMORY_LIMIT = 300 * 1024 * 1024  # الخادم المستضاف كله 512 ميجابايت
SCAN_COVER = 0.5  # صور تغطي نصف الصفحة: صفحة ممسوحة، ونصها إن وُجد من OCR
HARMLESS_ANNOTATIONS = {2, 9, 10, 16}  # رابط، تظليل، خط تحت، نافذة
DRAWS_CONTENT = re.compile(r"\b(?:Tj|TJ|Do)\b|['\"]")  # تعليق يرسم نصاً أو شكلاً فوق الصفحة
RENDER_SCALE = 3
MIN_CONTRAST = 24  # من 255: أقل من هذا لا يراه القارئ
MIN_FONT_POINTS = 3
SMALL_DIGIT = 0.85  # رقم أصغر من جاره: حاشية أو أُس
CELL_GAP = 0.1  # فراغ بين رقمين بنسبة من حجم الخط: خانتان في جدول، لا رقم واحد


ARABIC = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")


class Refused(Exception):
    """ملف لا نضمن نصه. القيمة مفتاح في notice_file.PROBLEMS."""


def limit_resources() -> None:
    try:
        import resource  # Linux فقط (الخادم المستضاف)
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
        resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    except (ImportError, ValueError, OSError):
        pass


def overlap(a, b) -> float:
    """مساحة تقاطع مستطيلين (left, bottom, right, top)."""
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def object_bounds(item) -> tuple:
    """حدود العنصر على الصفحة، بعد تطبيق مصفوفة كل Form يحتويه (get_bounds لا يطبقها)."""
    left, bottom, right, top = item.get_bounds()
    corners = [(left, bottom), (left, top), (right, bottom), (right, top)]
    parent = item.container
    while parent is not None:
        m = parent.get_matrix()
        corners = [(m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f) for x, y in corners]
        parent = parent.container
    xs, ys = zip(*corners)
    return min(xs), min(ys), max(xs), max(ys)


def read_chars(textpage, raw) -> list:
    """كل حرف يحمل معنى: رقمه في النص، والحرف، وحدوده، وحجمه على الصفحة."""
    chars = []
    box = [ctypes.c_double() for _ in range(4)]
    loose = raw.FS_RECTF()
    for index in range(textpage.count_chars()):
        char = chr(raw.FPDFText_GetUnicode(textpage, index))
        if raw.FPDFText_IsGenerated(textpage, index) == 1 or not (char.isalnum() or char in "-./,"):
            continue
        raw.FPDFText_GetCharBox(textpage, index, *box)  # الترتيب: left, right, bottom, top
        left, right, bottom, top = (value.value for value in box)
        raw.FPDFText_GetLooseCharBox(textpage, index, loose)
        size = max(abs(loose.right - loose.left), abs(loose.top - loose.bottom))
        chars.append({"i": index, "c": char, "box": (left, bottom, right, top), "size": size,
                      "left": loose.left, "right": loose.right, "low": loose.bottom, "high": loose.top})
    return chars


def check_visible(page, chars, raw) -> None:
    """كل حرف يجب أن يترك أثراً على الصفحة المرسومة: يكشف الأبيض والشفاف والمقصوص والمغطى وخارج الصفحة."""
    width, height = page.get_size()
    scale = min(RENDER_SCALE, 3000 / max(width, height, 1))
    image = page.render(scale=scale, grayscale=True, may_draw_forms=False).to_pil().convert("L")
    x, y = ctypes.c_int(), ctypes.c_int()

    def to_pixel(px, py):
        # بدقة عُشر بكسل، ويراعي تدوير الصفحة وحدود القص
        raw.FPDF_PageToDevice(page, 0, 0, image.width * 10, image.height * 10, 0, px, py, x, y)
        return x.value / 10, y.value / 10

    for char in chars:
        left, bottom, right, top = char["box"]
        if char["size"] < MIN_FONT_POINTS:
            raise Refused("hidden_text")
        (x1, y1), (x2, y2) = to_pixel(left, bottom), to_pixel(right, top)
        area = (int(min(x1, x2)), int(min(y1, y2)), int(max(x1, x2)) + 1, int(max(y1, y2)) + 1)
        if area[0] < 0 or area[1] < 0 or area[2] > image.width + 1 or area[3] > image.height + 1:
            raise Refused("hidden_text")
        low, high = image.crop(area).getextrema()
        if high - low < MIN_CONTRAST:
            raise Refused("hidden_text")


def check_numbers(textpage, chars, raw) -> None:
    """أرقام تلتصق بالاستخراج: حاشية (B-204¹)، أُس (10⁶)، أو خانتا جدول (500|20)."""
    for before, now in zip(chars, chars[1:]):
        if now["i"] != before["i"] + 1:
            continue  # بينهما مسافة أو سطر جديد
        level = min(before["high"], now["high"]) - max(before["low"], now["low"]) > 0
        if before["c"].isdigit() and now["c"].isdigit() and level \
                and now["left"] - before["right"] > CELL_GAP * now["size"]:
            raise Refused("glued")
        sizes = sorted((before["size"], now["size"]))
        if sizes[0] < SMALL_DIGIT * sizes[1] and (before["c"].isdigit() or now["c"].isdigit()):
            small = before if before["size"] < now["size"] else now
            if small["c"].isdigit() and _word_has_other_digit(textpage, small, raw):
                raise Refused("glued")


def _word_has_other_digit(textpage, small, raw) -> bool:
    """mg/m² لا يغيّر رقماً، أما B-204¹ فيغيّره."""
    for step in (-1, 1):
        index = small["i"] + step
        while 0 <= index < textpage.count_chars():
            char = chr(raw.FPDFText_GetUnicode(textpage, index))
            if char.isspace():
                break
            if char.isdigit():
                return True
            index += step
    return False


def check_overlap(chars) -> None:
    """حرف فوق حرف: نص غُطّي وكُتب مكانه غيره، والاستخراج يرجع الاثنين."""
    cells = {}
    for char in chars:
        left, bottom, right, top = char["box"]
        middle = ((left + right) / 2, (bottom + top) / 2)
        cell = (int(middle[0] // 6), int(middle[1] // 6))
        for near in (n for dx in (-1, 0, 1) for dy in (-1, 0, 1) for n in cells.get((cell[0] + dx, cell[1] + dy), ())):
            box = near["box"]
            if char["i"] - near["i"] <= 3:
                continue  # حروف مدمجة مثل ti وffi في Calibri: شكل واحد لحروف متتالية
            if char["c"].isalnum() and near["c"].isalnum() and box[0] < middle[0] < box[2] and box[1] < middle[1] < box[3]:
                raise Refused("hidden_text")
        cells.setdefault(cell, []).append(char)


def check_strikes(lines, chars) -> None:
    """خط رفيع يمر في وسط الحروف: نص مشطوب، والاستخراج يرجعه كأنه سارٍ."""
    middles = sorted(((c["low"] + c["high"]) / 2, n) for n, c in enumerate(chars))
    for left, bottom, right, top in lines:
        y = (bottom + top) / 2
        start = bisect.bisect_left(middles, (y - 20, -1))
        hit = 0
        for middle, n in middles[start:]:
            if middle > y + 20:
                break
            char = chars[n]
            low, high = char["box"][1], char["box"][3]
            if char["c"].isalnum() and low + 0.2 * (high - low) < y < low + 0.8 * (high - low) \
                    and left <= (char["box"][0] + char["box"][2]) / 2 <= right:
                hit += 1
        if hit >= 2:
            raise Refused("strike")


def check_annotations(page, raw) -> None:
    for index in range(raw.FPDFPage_GetAnnotCount(page)):
        note = raw.FPDFPage_GetAnnot(page, index)
        kind = raw.FPDFAnnot_GetSubtype(note)
        length = raw.FPDFAnnot_GetAP(note, raw.FPDF_ANNOT_APPEARANCEMODE_NORMAL, None, 0)
        buffer = ctypes.create_string_buffer(length + 2)
        raw.FPDFAnnot_GetAP(note, raw.FPDF_ANNOT_APPEARANCEMODE_NORMAL,
                            ctypes.cast(buffer, ctypes.POINTER(raw.FPDF_WCHAR)), length)
        raw.FPDFPage_CloseAnnot(note)
        drawn = buffer.raw[:length].decode("utf-16-le", "replace")
        if kind not in HARMLESS_ANNOTATIONS or DRAWS_CONTENT.search(drawn):
            raise Refused("annotations")


def read_page(page, raw) -> tuple:
    """(نص الصفحة، هل فيها صور أو رسومات قد تحمل نصاً لا نقرؤه)."""
    page_box = page.get_bbox()
    page_area = max(1, (page_box[2] - page_box[0]) * (page_box[3] - page_box[1]))
    has_objects, drawings, images, lines = False, False, [], []
    for item in page.get_objects(max_depth=15):
        has_objects = True
        if item.type == raw.FPDF_PAGEOBJ_IMAGE:
            images.append(object_bounds(item))
        elif item.type == raw.FPDF_PAGEOBJ_PATH:
            bounds = object_bounds(item)
            if bounds[3] - bounds[1] <= 2.5 and bounds[2] - bounds[0] > 4:
                lines.append(bounds)
            drawings = drawings or raw.FPDFPath_CountSegments(item) > 5  # أكثر من خط أو مستطيل
    if sum(overlap(image, page_box) for image in images) >= SCAN_COVER * page_area:
        raise Refused("scan")
    check_annotations(page, raw)
    textpage = page.get_textpage()
    if textpage.count_chars() > MAX_CHARS:
        raise Refused("too_long")
    text = textpage.get_text_range()
    if has_objects and not text.strip():
        raise Refused("scan")
    if ARABIC.search(text):
        raise Refused("arabic")
    chars = read_chars(textpage, raw)
    if any(overlap(image, char["box"]) > 0 for image in images for char in chars):
        raise Refused("image_over_text")
    check_visible(page, chars, raw)
    check_numbers(textpage, chars, raw)
    check_overlap(chars)
    check_strikes(lines, chars)
    return text, bool(images) or drawings


def read_pdf(data: bytes) -> dict:
    import pypdfium2
    import pypdfium2.raw as raw
    try:
        pdf = pypdfium2.PdfDocument(data)
    except pypdfium2.PdfiumError as error:
        return {"problem": "password" if "password" in str(error).lower() else "broken"}
    if len(pdf) > MAX_PAGES:
        return {"problem": "too_many_pages"}
    if raw.FPDFDoc_GetAttachmentCount(pdf) > 0:
        return {"problem": "attachments"}
    texts, image_pages = [], []
    for number in range(1, len(pdf) + 1):
        page = pdf[number - 1]
        try:
            text, has_images = read_page(page, raw)
        except Refused as reason:
            return {"problem": str(reason), "page": number}
        texts.append(text)
        if has_images:
            image_pages.append(number)
        page.close()  # يحرر الصفحة المرسومة قبل التالية
    return {"texts": texts, "image_pages": image_pages}


if __name__ == "__main__":
    limit_resources()
    sys.stdout.write(json.dumps(read_pdf(sys.stdin.buffer.read())))  # ASCII: لا يتأثر بترميز الطرفية
