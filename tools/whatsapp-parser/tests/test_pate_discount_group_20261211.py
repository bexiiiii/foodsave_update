"""07–11.12: under "Пате Бухар жырау" the line "безглютеновых замороженных полуфабрикатов
скидкой 20%" was taken for a store name, so 34 positions failed with "не нашли storeId"."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from parse_daily import parse_lines, parse_store_header  # noqa: E402

MESSAGE = """Пате Бухар жырау

безглютеновых замороженных полуфабрикатов скидкой 20%
Котлеты с говядиной 3960т вместо 4950т 1 уп
Колбаски из курицы  2560т вместо 3200т 1 кп
Фрикадельки с говядиной
2 880 тг вместо 3600т 1 уп
Самса с индейкой, без глютена  2 440 тг вместо 3050т 1 уп
"""


class PateDiscountGroup(unittest.TestCase):
    def test_group_line_keeps_the_store(self):
        blocks = parse_lines(MESSAGE)
        store = parse_store_header("Пате Бухар жырау")[0]
        self.assertEqual({b["store"] for b in blocks}, {store})
        self.assertNotIn("безглютен", " ".join(b["store"] for b in blocks))
        self.assertEqual(blocks[-1]["discount_pct"], 20)
        self.assertEqual(len(blocks[-1]["lines"]), 4)
        self.assertEqual(blocks[-1]["reviewReasons"], [])

    def test_lines_before_the_group_keep_their_discount(self):
        blocks = parse_lines("Пате Туран\nКруассан 500т вместо 1000т 1 шт\nЗаморозка скидкой 20%\nМанты 2080т вместо 2600т 1 уп")
        self.assertEqual([(len(b["lines"]), b["discount_pct"]) for b in blocks], [(1, None), (1, 20)])
        self.assertEqual(len({b["store"] for b in blocks}), 1)

    def test_discount_line_without_a_store_still_opens_a_block(self):
        # Old behaviour stays when no store was named before: the line is the header.
        blocks = parse_lines("Тортики 30%\nМедовик 1 шт")
        self.assertEqual(blocks[0]["discount_pct"], 30)

    def test_real_store_header_still_switches_store(self):
        blocks = parse_lines("Пате Туран\nКруассан 500т вместо 1000т 1 шт\nПате Достык\nКруассан 500т вместо 1000т 1 шт")
        self.assertEqual(len({b["store"] for b in blocks}), 2)


if __name__ == "__main__":
    unittest.main()
