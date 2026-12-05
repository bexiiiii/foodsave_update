# -*- coding: utf-8 -*-
"""Partner "стоп" messages take exactly one box of the right store off the shelf, or ask for a manual check."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from green_api import extract_green_api_message  # noqa: E402
from stop_handler import handle_stop, remember_sender_store, stop_names  # noqa: E402

STORES = [
    {"id": 28, "name": "Pate | Достык 8"}, {"id": 25, "name": "Pate | Туран 22/1"},
    {"id": 27, "name": "Pate | Толе би 48"}, {"id": 7, "name": "Royalty Coffee | Сыганак 3"},
    {"id": 9, "name": "Royalty Coffee | Республика 45"},
]
ALIASES = {"пате достык": "Pate | Достык 8", "достык": "Pate | Достык 8"}


class Response:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data or {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeCrm:
    def __init__(self, shelves, patch_status=200):
        self.shelves, self.patch_status, self.calls = shelves, patch_status, []

    def _request_with_retry(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs.get("params")))
        if method == "GET":
            store = int(path.rsplit("/", 1)[1])
            return Response(200, {"content": self.shelves.get(store, []), "last": True})
        return Response(self.patch_status, {})

    def patches(self):
        return [(path, params) for method, path, params in self.calls if method == "PATCH"]


def product(pid, name, store, qty=1):
    return {"id": pid, "name": name, "storeId": store, "availableQuantity": qty, "canReserve": qty > 0}


SHELVES = {
    28: [product(101, "Версаль (мини)", 28), product(102, "Версаль (большой)", 28), product(103, "Мерси папа (мини)", 28),
         product(104, "Бордо (большой)", 28), product(105, "Марсель (мини)", 28, qty=0), product(106, "Чужой ручной", 28)],
    25: [product(201, "Версаль (мини)", 25)],
    7: [product(301, "Бокс №1", 7), product(302, "Бокс №11 — Сытный", 7)],
}
PUBLISHED = {101, 102, 103, 104, 105, 201, 301, 302}


class StopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        with open(self.data / "published_cards.jsonl", "w", encoding="utf-8") as f:
            for pid in sorted(PUBLISHED):
                f.write(json.dumps({"fingerprint": f"fp{pid}", "productId": pid}) + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def stop(self, text, quoted=None, sender="s1@c.us", configured="пате", dry_run=False, crm=None, name="Партнёр"):
        self.crm = crm or FakeCrm(SHELVES)
        return handle_stop(text=text, quoted_text=quoted, sender=sender, sender_name=name, configured_store=configured,
                           client=self.crm, stores=STORES, store_aliases=ALIASES,
                           journal=self.data / "published_cards.jsonl", data_dir=self.data, dry_run=dry_run)

    def test_detects_stop_wording(self):
        self.assertEqual(stop_names("Версаль стоп"), ["Версаль"])
        self.assertEqual(stop_names("Мерси папа на СТОП 🛑"), ["Мерси папа"])
        self.assertEqual(stop_names("Тарт вишневый макси и тарт лимонный макси на стоп"),
                         ["Тарт вишневый макси и тарт лимонный макси"])   # split later, only if needed
        self.assertEqual(stop_names("Тарт творожный стоп галета с нектарином стоп"),
                         ["Тарт творожный", "галета с нектарином"])
        self.assertEqual(stop_names("Тарт вишня стоп\nСкандинавский 1 шт ость"), ["Тарт вишня"])
        self.assertEqual(stop_names("Все позиции на стопе указанные здесь, остался только тарт творожный"), [])
        self.assertIsNone(stop_names("Еще нет данных?"))
        self.assertEqual(stop_names("Фрикасе с курицей и грибами, тарт грушевый макси на СТОП 🛑")[-1], "тарт грушевый макси")
        self.assertEqual(stop_names("Слойка нету"), ["Слойка"])
        self.assertEqual(stop_names("Все стоп"), [])
        self.assertIsNone(stop_names("Мы фрикасе уже продали, я выше писал, что он на стопе давно"))
        self.assertIsNone(stop_names("Версаль мини 1800 вместо 3000"))
        self.assertIsNone(stop_names("Оки"))

    def test_reply_to_list_takes_the_store_from_the_quoted_list(self):
        out = self.stop("Версаль мини стоп", quoted="Пате Достык\nВерсаль мини 1800 вместо 3000\nВерсаль макси 5040 вместо 8400")
        self.assertEqual(self.crm.patches(), [("/products/101/stock", {"stockQuantity": 0})])
        self.assertEqual(out["reply"], "⛔ Снято с витрины: Версаль (мини) (Pate | Достык 8)")

    def test_ambiguous_size_changes_nothing_and_asks(self):
        out = self.stop("Версаль стоп", quoted="Пате Достык\nВерсаль мини 1800 вместо 3000")
        self.assertEqual(self.crm.patches(), [])
        self.assertIn("Проверьте вручную: Версаль — подходят несколько", out["reply"])

    def test_and_splits_only_when_the_whole_name_is_not_a_product(self):
        shelves = dict(SHELVES)
        shelves[28] = SHELVES[28] + [product(107, "Фрикасе с курицей и грибами (мини)", 28)]
        out = self.stop("Пате Достык\nМерси папа и Бордо макси стоп", crm=FakeCrm(shelves))
        self.assertEqual([p for p, _ in self.crm.patches()], ["/products/103/stock", "/products/104/stock"])
        PUBLISHED.add(107)
        with open(self.data / "published_cards.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"fingerprint": "fp107", "productId": 107}) + "\n")
        self.stop("Пате Достык\nФрикасе с курицей и грибами стоп", crm=FakeCrm(shelves))
        self.assertEqual([p for p, _ in self.crm.patches()], ["/products/107/stock"])

    def test_header_in_the_message_and_several_names(self):
        out = self.stop("Пате Достык\nМерси папа стоп\nБордо макси стоп")
        self.assertEqual([p for p, _ in self.crm.patches()], ["/products/103/stock", "/products/104/stock"])
        self.assertIn("Мерси папа (мини), Бордо (большой)", out["reply"])

    def test_never_touches_other_stores_or_unpublished_or_sold_out(self):
        out = self.stop("Пате Достык\nЧужой ручной стоп\nМарсель стоп")
        self.assertEqual(self.crm.patches(), [])            # 106 not published by the parser, 105 already 0
        self.assertIn("нет на витрине этой точки", out["reply"])
        self.stop("Пате Туран\nВерсаль стоп")
        self.assertEqual(self.crm.patches(), [("/products/201/stock", {"stockQuantity": 0})])

    def test_store_from_the_sender_last_list(self):
        remember_sender_store(self.data, "s9@c.us", "пате достык")
        self.stop("Мерси папа стоп", sender="s9@c.us")
        self.assertEqual([p for p, _ in self.crm.patches()], ["/products/103/stock"])

    def test_unknown_store_asks_and_changes_nothing(self):
        out = self.stop("Мерси папа стоп", sender="nobody@c.us")
        self.assertEqual(self.crm.patches(), [])
        self.assertIn("для какой точки", out["reply"])

    def test_all_stop_is_manual(self):
        out = self.stop("Все стоп", quoted="Пате Достык\nВерсаль мини 1800 вместо 3000")
        self.assertEqual(self.crm.patches(), [])
        self.assertIn("вручную", out["reply"])

    def test_weak_no_is_silent_unless_it_matches(self):
        self.assertIsNone(self.stop("Нет, не получится", quoted="Пате Достык\nВерсаль мини 1800 вместо 3000"))
        out = self.stop("Мерси папа нету", quoted="Пате Достык\nМерси папа мини 1980 вместо 3300")
        self.assertEqual([p for p, _ in self.crm.patches()], ["/products/103/stock"])
        self.assertIn("Мерси папа (мини)", out["reply"])

    def test_dry_run_reports_without_changing(self):
        out = self.stop("Пате Достык\nМерси папа стоп", dry_run=True)
        self.assertEqual(self.crm.patches(), [])
        self.assertIn("тестовый режим", out["reply"])

    def test_crm_error_is_reported(self):
        out = self.stop("Пате Достык\nМерси папа стоп", crm=FakeCrm(SHELVES, patch_status=403))
        self.assertIn("CRM ответила 403", out["reply"])

    def test_royalty_sender_branch(self):
        out = self.stop("Бокс 1 стоп", configured="royalty", sender="r@c.us", name="Syganak 3")
        self.assertEqual(self.crm.patches(), [("/products/301/stock", {"stockQuantity": 0})])
        self.assertIn("Сыганак 3", out["reply"])

    def test_quoted_message_is_extracted_but_not_as_list_text(self):
        msg = extract_green_api_message({
            "typeWebhook": "incomingMessageReceived", "idMessage": "q1",
            "senderData": {"chatId": "1@g.us", "chatName": "Foodsave Pâté", "sender": "s@c.us", "senderName": "x"},
            "messageData": {"typeMessage": "quotedMessage",
                            "quotedMessage": {"typeMessage": "textMessage", "textMessage": "Пате Достык\nВерсаль мини 1800 вместо 3000"},
                            "extendedTextMessageData": {"text": "Версаль мини стоп"}},
        })
        self.assertIsNone(msg["text"])
        self.assertEqual(msg["replyText"], "Версаль мини стоп")
        self.assertTrue(msg["quotedText"].startswith("Пате Достык"))


if __name__ == "__main__":
    unittest.main()
