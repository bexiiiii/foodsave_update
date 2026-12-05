"""Royalty branches must resolve to Royalty's own store even when another venue shares the
place name (04.12: "сыганак 3" and "жаннур" boxes failed with "не нашли storeId")."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from upload_to_crm import resolve_store_id  # noqa: E402

STORES = [
    {"id": 7, "name": "Royalty Coffee | Сыганак 3"},
    {"id": 9, "name": "Royalty Coffee | Республика 45"},
    {"id": 6, "name": 'Royalty Coffee | ТРЦ "Жаннур"'},
    {"id": 10, "name": "Royalty Coffee | Сембинова 19/1"},
    {"id": 5, "name": 'Royalty Coffee | ТРЦ "Аружан"'},
    {"id": 11, "name": "Royalty Coffee | Шары Жиенкуловой"},
    {"id": 57, "name": '"Oй" by eat&feat -Сыганак'},
    {"id": 48, "name": "KULINAR&CA | ТРЦ Жаннур"},
]


class RoyaltyStores(unittest.TestCase):
    def check(self, raw, expected):
        sid, _, _ = resolve_store_id(raw, STORES, {})
        self.assertEqual(sid, expected, raw)

    def test_branches_with_shared_place_names(self):
        self.check("сыганак 3", 7)
        self.check("жаннур", 6)
        self.check("абая 48", 6)

    def test_other_branches(self):
        self.check("республика 45", 9)
        self.check("сембинова", 10)
        self.check("аружан", 5)
        self.check("шары жиенкуловой", 11)

    def test_brand_only_is_not_guessed(self):
        self.check("royalty", None)


if __name__ == "__main__":
    unittest.main()
