import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from parse_daily import process  # noqa: E402


class PartnerFormatsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(ROOT / "catalog_paste.json", encoding="utf-8") as f:
            cls.catalog = json.load(f)

    def test_tortikipirogi_dash_price_uses_partner_discount(self):
        out = process("Сосиски в тесте - 320\nТорт Молочная девочка-8000", self.catalog, default_store="Tortikipirogi")
        self.assertEqual([(c["name"], c["price"], c["originalPrice"]) for c in out],
                         [("Сосиски в тесте", 320, 400), ("Торт молочная девочка", 8000, 10000)])
        self.assertTrue(all(not c["needsReview"] for c in out))

    def test_kahve_percent_format(self):
        card = process("Киш с курицей 1290-20%=1 032", self.catalog, default_store="Kahve.kazakhstan")[0]
        self.assertEqual((card["price"], card["originalPrice"]), (1032, 1290))
        self.assertFalse(card["needsReview"])

    def test_price_units_before_vmesto_keep_tail(self):
        card = process("Фрэнчдоги - 1112тг вместо 1390тг - 4шт", self.catalog, default_store="Global Coffee")[0]
        self.assertEqual((card["price"], card["originalPrice"], card["stockQuantity"]), (1112, 1390, 4))
        self.assertFalse(card["needsReview"])

    def test_status_messages_are_ignored(self):
        self.assertEqual(process("Забрали:\nТорт Шоколадный пломбир-8000", self.catalog, default_store="Tortikipirogi"), [])

    def test_chat_reply_with_small_number_is_not_a_product(self):
        self.assertEqual(process("1 человек пирога заберет? 2", self.catalog, default_store="Tortikipirogi"), [])


if __name__ == "__main__":
    unittest.main()
