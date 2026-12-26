"""جمل مولّدة تجمع دفعات مسحوبة ومستثناة بترتيبات كثيرة: لا تختفي دفعة مسحوبة أبداً، والسؤال الزائد مقبول."""
import random
import time
import unittest

from backend.agent import notice_checks
from backend.agent.notice_parser import is_cut_from_longer_lot, normalize_lot
from backend.api.live_app import MAX_NOTICE_CHARS

LOTS = ["B-204", "B-311", "C-999", "P-100", "K-450", "T-777"]
RECALLED = ["Lots {} are recalled", "Recalled lots: {}", "Recall of {}", "{} are affected", "Quarantine {}", "Affected: {}",
            "Stop using {}", "الدفعات {} مسحوبة", "الدفعات المسحوبة: {}", "يشمل السحب {}", "أوقفوا صرف {}"]
UNAFFECTED = ["{} are not affected", "{} is unaffected", "Not affected: {}", "{} are not part of this recall",
              "{} غير مشمولة", "الدفعات {} غير متأثرة", "لا يشمل {}"]
WITHIN = [", ", " and ", ", and ", " & ", " / ", "، ", " و ", " و"]
BETWEEN = [". ", "; ", ", ", "\n", " but ", " while ", " and ", "، ", "، أما ", " لكن "]


def read_lots(text):
    return {normalize_lot(match) for match in notice_checks._ANY_LOT.findall(notice_checks._clean(text).upper())}


class MixedSentenceTests(unittest.TestCase):
    def test_a_recalled_lot_never_disappears(self):
        rng = random.Random(20261226)
        for _ in range(8000):
            lots = rng.sample(LOTS, rng.randint(2, 5))
            split = rng.randint(1, len(lots) - 1)
            recalled = rng.choice(RECALLED).format(rng.choice(WITHIN).join(lots[:split]))
            unaffected = rng.choice(UNAFFECTED).format(rng.choice(WITHIN).join(lots[split:]))
            parts = [recalled, unaffected]
            rng.shuffle(parts)
            sentence = rng.choice(BETWEEN).join(parts)
            missing = {normalize_lot(lot) for lot in lots[:split]} - read_lots(notice_checks._affirmed(sentence))
            self.assertFalse(missing, sentence)

    def test_a_plain_denial_asks_nothing(self):
        for denial in UNAFFECTED:
            for join in WITHIN:
                sentence = denial.format(join.join(LOTS[:3]))
                self.assertEqual(read_lots(notice_checks._affirmed(sentence)), set(), sentence)


class HostileLengthTests(unittest.TestCase):
    def test_the_longest_notice_made_of_one_repeated_piece_is_read_in_seconds(self):
        for piece in ("B-204-", "lot 1201, ", "دفعة ", "B-1 not affected, ", "500 mg and ", "AB/", "9", "1و"):
            text = (piece * MAX_NOTICE_CHARS)[:MAX_NOTICE_CHARS]
            started = time.perf_counter()
            notice_checks.apply_checks({"raw_text": text}, {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules",
                                                            "lots": ["B-204"], "lots_normalized": ["B204"], "quotes": {}, "missing": []})
            is_cut_from_longer_lot("B-204", text)
            self.assertLess(time.perf_counter() - started, 15, piece)  # كان بعضها لا ينتهي


if __name__ == "__main__":
    unittest.main()
