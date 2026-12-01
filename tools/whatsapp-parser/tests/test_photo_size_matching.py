import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import photo_library as photos
import parse_daily


class PhotoSizeMatchingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.images = self.root / 'images'
        self.assets = []

    def photo(self, name, path, venue='pate', **fields):
        destination = self.images / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(path.encode())
        self.assets.append(dict(sourceName=name, path=path, venue=venue,
                                kind='product', matchable=True, review=False, **fields))
        self.save()
        return path

    def save(self):
        (self.root / 'photo_catalog.json').write_text(json.dumps({'assets': self.assets}), encoding='utf-8')

    def select(self, name, venue='pate'):
        return photos.select_product_image(name, venue, self.images)

    def test_three_pies_get_three_distinct_photos_with_size(self):
        for title in ('Марсель', 'Версаль', 'Бордо'):
            expected = self.photo(title, 'pate/' + title + '.jpg')
            for suffix in ('мини', 'mini', 'большой', 'большое', '(порция)'):
                self.assertEqual(self.select(title + ' ' + suffix), expected)

    def test_exact_size_photo_has_priority(self):
        self.photo('Тарталетка грушевая', 'pate/general.jpg')
        small = self.photo('Тарталетка грушевая мини', 'pate/mini.jpg')
        large = self.photo('Тарталетка грушевая большая', 'pate/large.jpg')
        self.assertEqual(self.select('Тарталетка грушевая мини'), small)
        self.assertEqual(self.select('Тарталетка грушевая большая'), large)

    def test_size_specific_photo_is_not_reused_for_other_size(self):
        self.photo('Тарталетка грушевая мини', 'pate/mini.jpg')
        self.assertIsNone(self.select('Тарталетка грушевая большая'))

    def test_plural_in_real_messages(self):
        expected = self.photo('Ракушка', 'pate/shell.jpg')
        self.assertEqual(self.select('ракушки'), expected)

    def test_different_ingredient_not_guessed(self):
        self.photo('Киш с курицей', 'pate/chicken.jpg')
        self.assertIsNone(self.select('Киш с семгой мини'))

    def test_never_uses_another_venue(self):
        self.photo('Марсель', 'royalty/pie.jpg', venue='royalty')
        self.assertIsNone(self.select('Марсель мини'))

    def test_size_relaxation_does_not_change_other_partners(self):
        self.photo('Пирог', 'royalty/pie.jpg', venue='royalty')
        self.assertIsNone(self.select('Пирог мини', venue='royalty'))

    def test_review_and_context_assets_stay_excluded(self):
        self.photo('Марсель', 'pate/review.jpg')
        self.assets[-1]['review'] = True
        self.photo('Марсель', 'pate/context.jpg')
        self.assets[-1]['kind'] = 'showcase'
        self.save()
        self.assertIsNone(self.select('Марсель мини'))

    def test_ambiguous_exact_does_not_fall_through(self):
        self.photo('Марсель мини', 'pate/mini1.jpg')
        self.photo('Марсель мини', 'pate/mini2.jpg')
        self.photo('Марсель', 'pate/whole.jpg')
        self.assertIsNone(self.select('Марсель мини'))

    def test_missing_file_not_selected(self):
        self.photo('Марсель', 'pate/missing.jpg')
        (self.images / 'pate/missing.jpg').unlink()
        self.assertIsNone(self.select('Марсель мини'))

    def test_build_card_uses_product_photo_without_changing_price(self):
        expected = self.photo('Марсель', 'pate/marsel.jpg')
        with patch.object(parse_daily, 'IMAGES_DIR', self.images):
            card = parse_daily.build_card('пате толе би', {
                'name': 'марсель мини', 'qty': 2, 'originalPrice': 1000, 'price': 600,
            }, [])
        self.assertEqual(card['images'], [expected])
        self.assertEqual(card['stockQuantity'], 2)
        self.assertEqual(card['price'], 600)
        self.assertEqual(card['originalPrice'], 1000)


if __name__ == '__main__':
    unittest.main()
