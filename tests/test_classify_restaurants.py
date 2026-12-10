"""餐飲分類的衝突、不確定資料、來源保留及重複執行測試。"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from classify_restaurants import CLASSIFICATION_FIELDS, classify_data, classify_restaurant


def place(name, **fields):
    return {'RestaurantID': 'Restaurant_OSM_node_1', 'RestaurantName': name,
            'PositionLat': 25.0, 'PositionLon': 121.5, 'Category': 'amenity=restaurant', **fields}


class ClassificationTests(unittest.TestCase):
    def test_general_restaurant_or_country_cuisine_is_not_enough(self):
        for fields in ({}, {'Cuisine': 'chinese'}, {'Cuisine': 'japanese'}, {'Category': 'amenity=fast_food'}):
            with self.subTest(fields=fields):
                result = classify_restaurant(place('阿明的店', **fields))
                self.assertEqual(result['RestaurantType'], '待分類')
                self.assertEqual(result['ClassificationSource'], 'insufficient_evidence')

    def test_explicit_names_are_classified_with_evidence(self):
        for name, expected in [('阿明豆花', '甜點／烘焙店'), ('阿明早餐', '早餐／早午餐'),
                               ('阿明雪花冰', '冰品店'), ('冰火牛排', '正餐餐廳')]:
            with self.subTest(name=name):
                result = classify_restaurant(place(name))
                self.assertEqual(result['RestaurantType'], expected)
                self.assertEqual(result['ClassificationSource'], 'name_rule')
                self.assertTrue(result['ClassificationEvidence'])

    def test_ambiguous_short_words_do_not_force_a_category(self):
        for name in ('茗香園冰室', '在心蛋餅舖', '小李子燒餅店', '阿明茶', 'Salad Bar', 'ABRAZO Bistro'):
            with self.subTest(name=name):
                self.assertEqual(classify_restaurant(place(name))['RestaurantType'], '待分類')

    def test_clear_raw_shop_tags_can_classify_missing_cuisine(self):
        result = classify_restaurant(place('某某店'), {'shop': 'bakery'})
        self.assertEqual(result['RestaurantType'], '甜點／烘焙店')
        self.assertEqual(result['ClassificationSource'], 'source_tags')
        self.assertIn('OSM shop=bakery', result['ClassificationEvidence'])

    def test_fast_food_tag_does_not_override_breakfast(self):
        result = classify_restaurant(place('某某漢堡', Category='amenity=fast_food', Cuisine='burger;breakfast'))
        self.assertEqual(result['RestaurantType'], '早餐／早午餐')

    def test_source_and_name_conflicts_remain_unknown(self):
        for row, tags in [(place('老酒霸居酒屋', Cuisine='bubble_tea'), {}),
                          (place('Lazy Pasta', Cuisine='dessert'), {}),
                          (place('某某豆花冰店'), {}),
                          (place('某某店', Cuisine='dessert'), {'shop': 'lottery'})]:
            with self.subTest(row=row):
                result = classify_restaurant(row, tags)
                self.assertEqual(result['RestaurantType'], '待分類')
                self.assertEqual(result['ClassificationSource'], 'conflicting_evidence')

    def test_food_souvenir_code_needs_supporting_name(self):
        self.assertEqual(classify_restaurant(place('龍情花生糖', CuisineClasses=[116]))['RestaurantType'], '伴手禮／食品專賣店')
        for name in ('妮可設計工作室', '桃園酒廠'):
            self.assertEqual(classify_restaurant(place(name, CuisineClasses=[116]))['RestaurantType'], '待分類')

    def test_manual_choice_is_preserved(self):
        row = place('某某店', RestaurantType='小吃店／攤販', ClassificationSource='manual',
                    ClassificationEvidence=['使用者確認'])
        self.assertEqual(classify_restaurant(row, {'shop': 'bakery'}),
                         {key: row[key] for key in CLASSIFICATION_FIELDS})

    def test_dry_run_backup_repeatability_and_preservation(self):
        with tempfile.TemporaryDirectory(prefix='mrt-classification-') as folder:
            root = Path(folder)
            data = root / 'data'; data.mkdir()
            source = root / 'imports' / 'test'; source.mkdir(parents=True)
            raw = source / 'overpass_raw.json'
            raw.write_text(json.dumps({'elements': [{'type': 'node', 'id': 1, 'tags': {'shop': 'bakery'}}]}), encoding='utf-8')
            path = data / 'RestaurantList.json'
            original = {'Restaurants': [place('某某店', ServiceTimeInfo='Tu-Su 09:00-17:00',
                                               DataIssues=['possible_duplicate'])],
                        'MergedImports': [{'file': 'imports/test/RestaurantCandidates.json'}]}
            path.write_text(json.dumps(original), encoding='utf-8')
            before, raw_before = path.read_bytes(), raw.read_bytes()
            output, summary, backup, unavailable = classify_data(root, dry_run=True)
            self.assertEqual(path.read_bytes(), before)
            self.assertIsNone(backup)
            self.assertEqual(unavailable, [])
            self.assertEqual(summary['categories']['甜點／烘焙店'], 1)
            self.assertEqual(sum(summary['categories'].values()), summary['total'])
            output, _, backup, _ = classify_data(root)
            self.assertEqual((backup / path.name).read_bytes(), before)
            for key, value in original['Restaurants'][0].items():
                self.assertEqual(output['Restaurants'][0][key], value)
            written = path.read_bytes()
            self.assertIsNone(classify_data(root)[2])
            self.assertEqual(path.read_bytes(), written)
            self.assertEqual(raw.read_bytes(), raw_before)


if __name__ == '__main__':
    unittest.main()
