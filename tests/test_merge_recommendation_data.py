"""離線檢查整合保留原欄位、重複執行與地圖單一資料來源。"""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import merge_recommendation_data as merge
import mrt_map


def record(prefix, number, **extra):
    return {prefix+'ID': f'{prefix}_OSM_node_{number}', prefix+'Name': f'Place {number}',
            'PositionLat': 25., 'PositionLon': 121.5, 'ServiceTimeInfo': '', **extra}


class MergeTests(unittest.TestCase):
    def test_attraction_schema_preserves_values_and_does_not_invent_missing_data(self):
        old = record('Attraction', 1, FeeInfo='免費', PostalAddress={'City': '臺北市'})
        incoming = record('Attraction', 2, CoordinateType='osm_bbox_center',
                          ImportSource='imports/test.json', DataIssues=['representative_coordinate'])
        normalized = [merge.normalize_attraction(row) for row in (old, incoming)]
        self.assertEqual(set(normalized[0]), set(normalized[1]))
        self.assertEqual(set(normalized[0]), set(merge.ATTRACTION_DEFAULTS))
        for key, value in old.items():
            self.assertEqual(normalized[0][key], value)
        self.assertEqual(normalized[0]['CoordinateType'], 'osm_node')
        self.assertEqual(normalized[0]['SourceURL'], 'https://www.openstreetmap.org/node/1')
        self.assertEqual(normalized[1]['FeeInfo'], '')
        self.assertIn('missing_opening_hours', normalized[0]['DataIssues'])
        self.assertIn('representative_coordinate', normalized[1]['DataIssues'])
        self.assertNotIn('DataIssues', old)
        self.assertEqual(merge.normalize_attraction(normalized[0]), normalized[0])

    def test_unified_attractions_keep_coordinate_restrictions_for_recommendations(self):
        rows = [record('Attraction', 1),
                record('Attraction', 2, ImportSource='imports/test.json'),
                record('Attraction', 3, AttractionID='Attraction_OSM_way_3'),
                record('Attraction', 4, CoordinateType='osm_bbox_center', ImportSource='imports/test.json')]
        rows = [merge.normalize_attraction(row) for row in rows]
        self.assertEqual(rows[2]['CoordinateType'], 'osm_area_unverified')
        self.assertIn('unverified_area_coordinate', rows[2]['DataIssues'])
        features = [{'type': 'Feature', 'properties': row,
                     'geometry': {'type': 'Point', 'coordinates': [row['PositionLon'], row['PositionLat']]}}
                    for row in rows]
        resources = {'/layers.json': json.dumps({'layers': [{'id': 'attractions', 'url': '/attractions'}]}),
                     '/attractions': json.dumps({'features': features})}
        planner = mrt_map.ItineraryPlanner(SimpleNamespace(stops={}, transfers={}), resources, router=object())
        self.assertEqual([p['id'] for p in planner.places['attraction']],
                         ['Attraction_OSM_node_1', 'Attraction_OSM_node_2'])

    def test_same_id_preserves_original_fields_and_fills_missing_values(self):
        old = record('Attraction', 1, FeeInfo='免費', ServiceTimeInfo='每日開放')
        new = record('Attraction', 1, PositionLat=26., FeeInfo='付費', ServiceTimeInfo='Mo-Fr 10:00-17:00',
                     Category='tourism=museum', CoordinateType='osm_bbox_center')
        rows, duplicates = merge.merge_records([old], [new], 'Attraction', 'imports/test.json', {})
        self.assertEqual(len(rows), 1)
        for field, value in old.items():
            self.assertEqual(rows[0][field], value)
        self.assertEqual(rows[0]['Category'], 'tourism=museum')
        self.assertNotIn('CoordinateType', rows[0])
        self.assertNotIn('ImportSource', rows[0])
        self.assertEqual(duplicates, [old['AttractionID']])

    def test_same_name_different_ids_are_preserved(self):
        old = record('Restaurant', 1, RestaurantName='同名分店')
        new = record('Restaurant', 2, RestaurantName='同名分店', PositionLat=25.2)
        rows, duplicates = merge.merge_records([old], [new], 'Restaurant', 'imports/test.json', {})
        self.assertEqual(len(rows), 2)
        self.assertEqual(duplicates, [])

    def test_floor_category_and_original_opening_hours_survive_without_raw_file(self):
        old = record('Attraction', 1, ServiceTimeInfo='保留原時間')
        new = record('Attraction', 2)
        tags = {'node/1': {'tourism': 'museum', 'opening_hours': 'Mo-Fr 10:00-17:00'},
                'node/2': {'level': '2', 'tourism': 'gallery', 'opening_hours': '24/7'}}
        rows, _ = merge.merge_records([old], [new], 'Attraction', 'imports/test.json', tags)
        self.assertEqual(rows[0]['ServiceTimeInfo'], '保留原時間')
        self.assertEqual(rows[0]['Category'], 'tourism=museum')
        self.assertEqual(rows[1]['OSMLevel'], '2')
        self.assertEqual(rows[1]['ServiceTimeInfo'], '24/7')

    def fixture(self):
        directory = tempfile.TemporaryDirectory(prefix='mrt-merge-test-')
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / 'data').mkdir()
        source = root / 'imports' / 'taipei_places_test'
        source.mkdir(parents=True)
        for filename, candidate, key, prefix in merge.GROUPS:
            (root / 'data' / filename).write_text(json.dumps({key: [record(prefix, 1)], 'ProviderID': 'original'}), encoding='utf-8')
            (source / candidate).write_text(json.dumps({key: [record(prefix, 2)], 'fetch_status': 'complete', 'license': 'ODbL-1.0'}), encoding='utf-8')
        (source / 'overpass_raw.json').write_text('{"elements": []}', encoding='utf-8')
        return root, source

    def test_merge_is_repeatable_and_keeps_original_backup_and_source(self):
        root, source = self.fixture()
        original_bytes = {name: (root / 'data' / name).read_bytes() for name, _, _, _ in merge.GROUPS}
        source_bytes = {p: p.read_bytes() for p in source.iterdir()}
        summary, backup = merge.merge_data(root)
        self.assertTrue(all(s['merged'] == 2 for s in summary.values()))
        attractions = json.loads((root / 'data' / merge.GROUPS[0][0]).read_text(encoding='utf-8'))['Attractions']
        for row in attractions:
            self.assertEqual(row, merge.compact_attraction(merge.normalize_attraction(row)))
            self.assertTrue({'AttractionID', 'AttractionName', 'PositionLat', 'PositionLon'} <= row.keys())
            self.assertFalse({'ImportSource', 'NearbyStationIDs', 'SourceURL'} & row.keys())
        for name, original in original_bytes.items():
            self.assertEqual((backup / name).read_bytes(), original)
        first = {name: (root / 'data' / name).read_bytes() for name in original_bytes}
        repeated, next_backup = merge.merge_data(root)
        self.assertIsNone(next_backup)
        for name, content in first.items():
            self.assertEqual((root / 'data' / name).read_bytes(), content)
        for path, content in source_bytes.items():
            self.assertEqual(path.read_bytes(), content)
        self.assertTrue(all(s['merged'] == 2 for s in repeated.values()))

    def test_invalid_second_group_does_not_partially_modify_first_group(self):
        root, source = self.fixture()
        path = source / 'RestaurantCandidates.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        data['Restaurants'][0]['PositionLat'] = None
        path.write_text(json.dumps(data), encoding='utf-8')
        originals = {p: p.read_bytes() for p in (root / 'data').iterdir()}
        with self.assertRaises(ValueError):
            merge.merge_data(root)
        for path, content in originals.items():
            self.assertEqual(path.read_bytes(), content)
        self.assertFalse((root / 'imports' / 'integration_backups').exists())

    def test_map_uses_only_two_integrated_layers(self):
        root, _source = self.fixture()
        merge.merge_data(root)
        resources = mrt_map.build_resources(root / 'data')
        layers = json.loads(resources['/layers.json'])['layers']
        self.assertEqual(len(layers), 2)
        self.assertTrue(all(layer['displayed'] == 2 and not layer['error'] for layer in layers))
        self.assertTrue(all(layer['url'].startswith('/data/') for layer in layers))
        self.assertTrue(all('candidate_group' not in layer for layer in layers))


if __name__ == '__main__':
    unittest.main()
