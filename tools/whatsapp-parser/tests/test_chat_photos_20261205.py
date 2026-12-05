# -*- coding: utf-8 -*-
"""Photos Tomiris shared in December 2026: synnabons (Pâté), Tortikipirogi wording, Summer."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from parse_daily import process  # noqa: E402

CATALOG = json.loads((ROOT / "catalog_paste.json").read_text(encoding="utf-8"))
IMAGES = ROOT / "images"
TORTIKI_ARCHIVE = IMAGES / "tortiki" / "archive" / "16_medovik_kusok.jpg"   # lives on the server, not in git


def photo(text, store=None):
    return process(text, CATALOG, default_store=store)[0]["images"]


class Synnabon(unittest.TestCase):
    def test_each_flavour_gets_its_own_photo(self):
        for line, path in [
            ("Синнабон с маком 960 вместо 1600", "pate/archive/sinnabon_s_makom.jpg"),
            ("синнабон черника 4 шт 1140 вместо 1900", "pate/archive/sinnabon_s_chernikoj.jpg"),
            ("Синнабон корицей 960 вместо 1600", "pate/archive/sinnabon_s_koritsej.jpg"),
            ("Синнабон ореховая 960 вместо 1600", "pate/archive/sinnabon_s_orekhom.jpg"),
            ("Синнабон клубника 960 вместо 1600", "pate/archive/sinnabon_s_klubnikoj.jpg"),
        ]:
            for store in ("Пате Туран", "Пате Бухар жырау 28б"):
                self.assertEqual(photo(f"{store}\n{line}"), [path], (store, line))

    def test_lazy_filling_line_also_gets_the_photo(self):
        out = process("Толе би\nСиннабон с маком 960 вместо 1600\nС черникой 1140 вместо 1900", CATALOG)
        self.assertEqual([c["images"] for c in out], [["pate/archive/sinnabon_s_makom.jpg"],
                                                      ["pate/archive/sinnabon_s_chernikoj.jpg"]])


class Summer(unittest.TestCase):
    def test_summer_wording_resolves_to_partner_photos(self):
        for line, path in [
            ("Мини баннофипай 1500 вместо 2500", "summer/archive/mini_bannofipaj.jpg"),
            ("Мини тарт баннофипай 1500 вместо 2500 4шт", "summer/archive/mini_bannofipaj.jpg"),
            ("Spicy cherry торт 6000 вместо 9000", "summer/archive/tort_spicy_cherry.jpg"),
            ("Шу мак 1шт 500 вместо 900", "summer/archive/shu_karamel_i_shu_mak.jpg"),
            ("Кексы матча-ваниль-шоколад 700 вместо 1000", "summer/archive/keksy_vanil_matcha_shokolad.jpg"),
        ]:
            self.assertEqual(photo(line, "summer"), [path], line)

    def test_unknown_summer_item_has_no_photo(self):
        self.assertEqual(photo("Яблочный пирог 900 вместо 1500", "summer"), [])


@unittest.skipUnless(TORTIKI_ARCHIVE.exists(), "Tortiki archive photos are only on the server")
class Tortiki(unittest.TestCase):
    def test_chat_wording_resolves_to_labelled_photos(self):
        for line, path in [
            ("Медовик, кусок 1200 вместо 1500", "tortiki/archive/16_medovik_kusok.jpg"),
            ("Медовик пирожное 1200 вместо 1500", "tortiki/archive/16_medovik_kusok.jpg"),
            ("Самса с курицей 400 вместо 500", "tortiki/archive/35_samsa_s_myasom_ili_kuritsej.jpg"),
            ("Баннофи пай мини 1500 вместо 1900", "tortiki/archive/25_banofi_paj_mini.jpg"),
            ("Наполеон 900 вместо 1200", "tortiki/archive/17_napoleon_kusok.jpg"),
        ]:
            self.assertEqual(photo(line, "tortikipirogi"), [path], line)

    def test_unclear_tortiki_names_get_no_product_photo(self):
        # "шоколад пломбир" could be 04 (dessert) or 09 (Шок-пломбир): no product photo is picked;
        # the partner's general showcase photo (existing behaviour) may still be used.
        images = photo("Пирожное шоколад пломбир 900 вместо 1200", "tortikipirogi")
        self.assertFalse(any("/archive/" in path for path in images), images)


if __name__ == "__main__":
    unittest.main()
