# -*- coding: utf-8 -*-
"""Real Foodsave Pâté / ROYALTY chat messages (25.11–01.12.2026) that went to manual review
or to the wrong branch. Each test is one case Tomiris reported."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from parse_daily import process  # noqa: E402
from green_api import branch_from_sender, build_publication_reply  # noqa: E402
from upload_to_crm import resolve_store_id  # noqa: E402

CATALOG = json.loads((ROOT / "catalog_paste.json").read_text(encoding="utf-8"))


def cards(text):
    return process(text, CATALOG)


def view(card):
    return card["name"], card["price"], card["originalPrice"], card["stockQuantity"]


class Pate(unittest.TestCase):
    def assert_published(self, out):
        self.assertTrue(out)
        bad = [(c.get("name") or c.get("rawLine"), c.get("reviewReasons")) for c in out if c.get("needsReview")]
        self.assertEqual(bad, [])

    def test_ishim_numbered_list_with_dashes(self):
        out = cards(
            "Пате Ишим \n"
            "1. синнабон клубника - 6 шт - 960 вместо 1600\n"
            "2. ⁠круассан - 4 шт - 660 вместо 1100\n"
            "3. ⁠слойка черника - 7 шт - 720 вместо 1200\n"
            "4. ⁠пирожок с капустой - 2 шт - 300 вместо 500\n"
            "5. ⁠пирожок с картошкой - 4 шт - 300 вместо 500\n"
            "6. ⁠тарт шоко макс - 1 шт - 5160 вместо 8600\n"
            "7. ⁠галета клубника макс - 1 шт - 3390 вместо 5650 \n"
            "8. ⁠галета клубника мини - 1 шт - 1590 вместо 2650 \n"
            "9. ⁠тарт ягодный микс мини - 3 шт - 1260 вместо 2100\n"
            "10. ⁠мерси папа мини - 3 шт - 1980 вместо 3300 \n"
            "11. ⁠версаль мини - 2 шт - 1800 вместо 3000\n"
            "12. ⁠киш с курицей и грибами - 4 порции - 1560 вместо 2600"
        )
        self.assert_published(out)
        self.assertEqual(len(out), 12)
        self.assertEqual(view(out[0]), ("Синнабон клубничный (1шт)", 960, 1600, 6))
        self.assertEqual(view(out[1]), ("Круассан (1шт)", 660, 1100, 4))          # not "Сет с круассан сэндвичами"
        self.assertEqual(view(out[3]), ("Пирожок с капустой (1шт)", 300, 500, 2))
        self.assertEqual(view(out[5]), ("Шоколадный тарт (большой)", 5160, 8600, 1))
        self.assertEqual(out[9]["name"], "Мерси папа (мини)")
        self.assertEqual(view(out[11]), ("Киш с курицей и грибами (порция)", 1560, 2600, 4))

    def test_wording_variants_resolve_to_the_same_product(self):
        same = {
            "Синнабон черничный (1шт)": ["синнабон черника", "синнабон с черникой", "Синнабон черникой"],
            "Синнабон с корицей (1шт)": ["Синнабон корицей", "синнабон с корицей"],
            "Синнабон шоколадно-ореховый (1шт)": ["Синнабон ореховая", "синнабон ореховый", "Синнабон с орехом"],
            "Синнабон маковый (1шт)": ["Синнабон с маком", "Синнабон маком"],
            "Слойка черника (1шт)": ["слойка черника", "слойка с черникой"],
            "Пирожок с картошкой (1шт)": ["пирожок картошка", "пирожок с картошкой"],
            "Кольца творожные (1шт)": ["Кольцо творожное", "Творожный кольцо"],
        }
        prices = {"Синнабон черничный (1шт)": (1140, 1900), "Слойка черника (1шт)": (720, 1200),
                  "Пирожок с картошкой (1шт)": (300, 500), "Кольца творожные (1шт)": (1020, 1700)}
        for expected, variants in same.items():
            price, orig = prices.get(expected, (960, 1600))
            for variant in variants:
                out = cards(f"Пате Туран\n{variant} {price} вместо {orig}")
                self.assertEqual(out[0]["name"], expected, variant)
                self.assertFalse(out[0]["needsReview"], variant)

    def test_size_words_and_typos(self):
        for line, name in [
            ("марсель макс - 1 шт - 5280 вместо 8800", "Марсель (большой)"),
            ("Марсель большой 5280 вместо 8800", "Марсель (большой)"),
            ("Марсель макси 5280 вместо 8800", "Марсель (большой)"),
            ("Марсель мини 2 шт 1920 вместо 3200", "Марсель (мини)"),
            ("Бордо макси 5040 вместо 8400", "Бордо (большой)"),
            ("Бордо мини 1800 весто 3000", "Бордо (мини)"),
            ("Версаль болшой 5040 вместо 8400", "Версаль (большой)"),
            ("Мерси папа макси 5040 вместо 8400(2шт)", "Мерси папа (большой)"),
            ("Испанский чизкейк  макси 6660 вместо 11100(2шт)", "Испанский чизкейк Pâté (большой)"),
            ("испанский мини 2040 ыместо 3400", "Испанский чизкейк Pâté (мини)"),
            ("Фисташка малина порция 1440т вместо 2400т 3 шт", "Фисташковый пирог с малиной (порция)"),
            ("Тарт яблочно фисташка мини 1080 тенге вместо 1800", "Яблоко-фисташка тарт (мини)"),
            ("скандинавский макс - 1 шт - 7800 вместо 13.000", "Скандинавский с лососем (большой)"),
        ]:
            out = cards("Пате Бухар жырау\n" + line)
            self.assertEqual(len(out), 1, line)
            self.assertEqual(out[0]["name"], name, line)
            self.assertFalse(out[0]["needsReview"], (line, out[0]["reviewReasons"]))

    def test_marsel_mini_and_maxi_are_stable(self):
        text = ("Пате Достык\nМарсель мини 1920 вместо 3200\nМарсель макси 5280 вместо 8800\n"
                "Версаль макси 5040 вместо 8400\nБордо мини 1800 вместо 3000\nМерси папа макси 5040 вместо 8400")
        for _ in range(3):
            out = cards(text)
            self.assert_published(out)
            self.assertEqual([c["name"] for c in out], ["Марсель (мини)", "Марсель (большой)", "Версаль (большой)",
                                                        "Бордо (мини)", "Мерси папа (большой)"])

    def test_price_wrapped_to_the_next_line(self):
        out = cards("Пате Достык\n\nИспанский чизкейк мини 2040 вместо 3400\nФисташка малина 1440\nВместо 2400\n"
                    "Грушевый Тарт микс 5160 вместо 8600\nТворожный Тарт микс 5160\nВместо 8600")
        self.assert_published(out)
        self.assertEqual([(c["price"], c["originalPrice"]) for c in out],
                         [(2040, 3400), (1440, 2400), (5160, 8600), (5160, 8600)])

    def test_lazy_filling_lines_inherit_the_product(self):
        out = cards("Толе би\nБордо макси 5040 вместо 8400\nИспанский чизкейк 6660 вместо 11100\n"
                    "Синнабон с маком 960 вместо 1600\nС орехом 960 вместо 1600\nС корицей 960 вместо 1600\n"
                    "С черникой 1140 вместо 1900")
        self.assert_published(out)
        self.assertEqual([c["name"] for c in out[2:]], ["Синнабон маковый (1шт)", "Синнабон шоколадно-ореховый (1шт)",
                                                        "Синнабон с корицей (1шт)", "Синнабон черничный (1шт)"])

    def test_filling_alone_is_resolved_by_price(self):
        self.assertEqual(cards("Пате Туран\nчерника 1140 вместо 1900")[0]["name"], "Синнабон черничный (1шт)")
        self.assertEqual(cards("Пате Туран\nчерника 720 вместо 1200")[0]["name"], "Слойка черника (1шт)")

    def test_unknown_product_is_published_under_its_own_name_without_photo(self):
        out = cards("Толе Би \nФисташкам малина 1440 вместо 2400 (1шт)\n"
                    "Печенье клюква 300гр 1320 вместо 2200 (3шт)\nПеченье шоколадная 300гр 1980 вместо 3300 (1шт)")
        self.assert_published(out)
        self.assertEqual([(c["price"], c["originalPrice"]) for c in out], [(1440, 2400), (1320, 2200), (1980, 3300)])
        self.assertTrue(out[1]["name"].lower().startswith("печенье клюква"))
        out = cards("Пате Бухар жырау\nПирог вишня большой 5220т вместо 8700т 1 шт")
        self.assertEqual(view(out[0]), ("Пирог вишня большой", 5220, 8700, 1))   # not "Пирожок с вишней"
        self.assertFalse(out[0]["needsReview"])

    def test_spaced_thousands_are_one_price(self):
        out = cards("Пате Бухар жырау\nФрикадельки с говядиной \n2 880 тг вместо 3600т 1 уп\n"
                    "Манты с говядиной и тыквой, без глютена 2 080 тг вместо 2600т 1 уп")
        self.assertEqual([(c["price"], c["originalPrice"]) for c in out], [(2880, 3600), (2080, 2600)])

    def test_croissant_set_is_inactive(self):
        out = cards("Пате Ишим\nкруассан 660 вместо 1100")
        self.assertEqual(out[0]["name"], "Круассан (1шт)")
        self.assertNotIn("Сет", out[0]["name"])

    def test_chat_replies_are_not_products(self):
        for text in ["Оки", "Да", "принято", "Версаль стоп", "Аргентина большой стоп", "Ой черника нету",
                     "Фрикасе только осталось", "Спасибо", "Счет отправили"]:
            self.assertEqual(cards(text), [], text)

    def test_quantity_is_never_invented(self):
        out = cards("Пате Туран\nСкандинавский большой 7800 вместо 13000")
        self.assertEqual(out[0]["stockQuantity"], 1)      # parser default when the partner wrote no quantity


class RoyaltyBranches(unittest.TestCase):
    STORES = [
        {"id": 5, "name": 'Royalty Coffee | ТРЦ "Аружан"'}, {"id": 6, "name": 'Royalty Coffee | ТРЦ "Жаннур"'},
        {"id": 7, "name": "Royalty Coffee | Сыганак 3"}, {"id": 9, "name": "Royalty Coffee | Республика 45"},
        {"id": 10, "name": "Royalty Coffee | Сембинова 19/1"}, {"id": 11, "name": "Royalty Coffee | Шары Жиенкуловой"},
        {"id": 2, "name": "Coffi | Бокейхана 10"},
    ]

    def resolve(self, label):
        return resolve_store_id(label, self.STORES, {})[0]

    def test_headers_map_to_the_right_branch(self):
        for label, store in [("сыганак 3", 7), ("сыганак", 7), ("Syganak 3", 7), ("республика 45", 9),
                             ("Республика", 9), ("добрый вечер республика 45", 9), ("Жаннур. Абая 48", 6)]:
            self.assertEqual(self.resolve(label), store, label)

    def test_brand_only_never_guesses_a_branch(self):
        self.assertIsNone(self.resolve("royalty"))

    def test_header_wins_and_sender_name_fills_a_missing_header(self):
        out = process("Сыганак 3\n\nБокс 1 — 2000 тг\nФренч дог сырный — 1 шт.\nФетучини с сёмгой — 1 шт.",
                      CATALOG, default_store="royalty")
        self.assertEqual(out[0]["storeName"], "сыганак 3")
        self.assertIsNone(branch_from_sender("сыганак 3", "royalty", "Royal, Республика 45"))
        self.assertEqual(branch_from_sender("royalty", "royalty", "Syganak 3"), "Syganak 3")
        self.assertEqual(branch_from_sender("", "royalty", "Royal, Республика 45"), "Royal, Республика 45")
        self.assertIsNone(branch_from_sender("royalty", "royalty", "+7 707 440 3678"))
        self.assertIsNone(branch_from_sender("пате", "пате", "Syganak 3"))         # other groups untouched
        self.assertEqual(self.resolve(branch_from_sender("royalty", "royalty", "Syganak 3")), 7)


class Reply(unittest.TestCase):
    def test_repeated_list_is_not_reported_as_left_to_check(self):
        report = {"summary": {"total": 12, "ok": 2, "skipped": 10, "failed": 0}, "report": (
            [{"result": "ok", "name": "Галета"}] * 2
            + [{"result": "skipped", "name": "Синнабон клубника", "reason": "needsReview=true"}]
            + [{"result": "skipped", "name": f"x{i}", "reason": "Такая карточка уже опубликована"} for i in range(9)])}
        text = build_publication_reply({"total": 12, "ok": 11, "review": 1}, report, True)
        self.assertIn("Уже были опубликованы раньше: 9", text)
        self.assertIn("Осталось проверить: 1", text)
        self.assertNotIn("x0", text)


if __name__ == "__main__":
    unittest.main()
