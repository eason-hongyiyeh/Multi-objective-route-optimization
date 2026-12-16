"""將下載的景點、餐廳整合進 data/；保留原有內容並備份變更前的主檔。"""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import re
import shutil

from fetch_recommendation_data import read_json, valid_coordinate, write_json
from classify_restaurants import classify_restaurant
from restaurant_data import read_floors, write_floors, slim_restaurant


ROOT = Path(__file__).resolve().parent
RETIRED_RESTAURANTS = ('13784533059', '1941188729', '4838087702', '13604832725', '4062833890', '6112308589', '13607223478', '7175334755', '5652745223', '4847249822', '3725707062')
GROUPS = (
    ('AttractionList_with_fee_and_hours.json', 'AttractionCandidates.json', 'Attractions', 'Attraction'),
    ('RestaurantList.json', 'RestaurantCandidates.json', 'Restaurants', 'Restaurant'),
)
RETIRED_ATTRACTIONS = {
    'Attraction_OSM_node_10130475144', 'Attraction_OSM_way_1015391153',
    'Attraction_OSM_node_13979711901', 'Attraction_OSM_way_234857953',
    'Attraction_OSM_node_12717497607',
}
ATTRACTION_DEFAULTS = {
    'AttractionID': '', 'AttractionName': '', 'PositionLat': None, 'PositionLon': None,
    'Category': '', 'PostalAddress': {}, 'ServiceTimeInfo': '', 'FeeInfo': '',
    'CoordinateType': '', 'SourceURL': '', 'DataIssues': [], 'OSMLevel': None,
    'PossibleDuplicateIDs': [],
}


def normalize_attraction(record):
    row = {key: deepcopy(record.get(key, default)) for key, default in ATTRACTION_DEFAULTS.items()}
    row.update({key: deepcopy(value) for key, value in record.items() if key not in row and key not in ('ImportSource', 'NearbyStationIDs')})
    osm = re.fullmatch(r'Attraction_OSM_(node|way|relation)_(\d+)', row['AttractionID'])
    if osm and not row['SourceURL']:
        row['SourceURL'] = f'https://www.openstreetmap.org/{osm[1]}/{osm[2]}'
    if not row['CoordinateType']:
        row['CoordinateType'] = ('osm_node' if osm[1] == 'node' else 'osm_area_unverified') if osm else 'dataset_point'
    issues = list(row['DataIssues'] or [])
    if not str(row['ServiceTimeInfo'] or '').strip() and 'missing_opening_hours' not in issues:
        issues.append('missing_opening_hours')
    if row['CoordinateType'] == 'osm_area_unverified' and 'unverified_area_coordinate' not in issues:
        issues.append('unverified_area_coordinate')
    row['DataIssues'] = list(dict.fromkeys(issues))
    return row


ATTRACTION_FIELDS = ('AttractionID', 'AttractionName', 'PositionLat', 'PositionLon',
                     'Category', 'ServiceTimeInfo', 'FeeInfo')


def compact_attraction(row):
    return {key: row.get(key, ATTRACTION_DEFAULTS[key]) for key in ATTRACTION_FIELDS}


def latest_source(root):
    for folder in sorted((root / 'imports').glob('taipei_places_*'), reverse=True):
        if all((folder / candidate).is_file() for _, candidate, _, _ in GROUPS):
            return folder
    raise ValueError('imports/ 找不到完整的景點及餐廳候選清單。')


def merge_records(original, incoming, prefix, source, raw_tags):
    rows, by_id, duplicates = [], {}, []
    id_field, name_field = prefix+'ID', prefix+'Name'
    protected = {id_field, name_field, 'PositionLat', 'PositionLon', 'CoordinateType', 'ImportSource', 'DataIssues'}
    for imported, records in ((False, original), (True, incoming)):
        for record in records:
            if (not isinstance(record, dict) or not isinstance(record.get(id_field), str)
                    or not record[id_field].strip() or not isinstance(record.get(name_field), str)
                    or not record[name_field].strip()
                    or not valid_coordinate(record.get('PositionLat'), record.get('PositionLon'))):
                raise ValueError(f'{prefix} 清單有缺 ID、名稱或無效座標，尚未修改主檔。')
            row = deepcopy(record)
            record_id = row[id_field]
            if record_id in by_id:
                kept = by_id[record_id]
                for key, value in row.items():
                    if key not in protected and kept.get(key) in (None, '', [], {}):
                        kept[key] = value
                duplicates.append(record_id)
                continue
            if imported:
                row['ImportSource'] = source
            by_id[record_id] = row
            rows.append(row)
    for row in rows:
        record_id = row[id_field]
        tags = raw_tags.get('/'.join(record_id.split('_')[-2:]), {}) if '_OSM_' in record_id else {}
        if not row.get('Category'):
            category = next((f'{key}={tags[key]}' for key in ('tourism', 'leisure', 'amenity') if key in tags), '')
            if category:
                row['Category'] = category
        if not row.get('ServiceTimeInfo') and tags.get('opening_hours'):
            row['ServiceTimeInfo'] = tags['opening_hours']
        if 'OSMLevel' not in row and tags.get('level') is not None:
            row['OSMLevel'] = tags['level']
    return rows, duplicates


def merge_data(root=ROOT, source=None):
    root = Path(root).resolve()
    source = Path(source).resolve() if source else latest_source(root)
    if not source.is_relative_to(root / 'imports'):
        raise ValueError('來源必須位於本專案 imports/ 中。')
    raw = read_json(source / 'overpass_raw.json')
    raw_tags = {f"{r.get('type')}/{r.get('id')}": r.get('tags') or {}
                for r in raw['elements'] if isinstance(r, dict)}
    pending, summary = {}, {}
    folder = root / 'data'
    floor_path = folder / 'restaurant_floors.csv'
    old_floors = read_floors(folder)
    floors = old_floors.copy()
    for filename, candidate, key, prefix in GROUPS:
        path, candidate_path = root / 'data' / filename, source / candidate
        original, incoming = read_json(path), read_json(candidate_path)
        if not isinstance(original.get(key), list) or not isinstance(incoming.get(key), list):
            raise ValueError(f'{filename} 或 {candidate} 缺少 {key} 清單。')
        if incoming.get('fetch_status') not in (None, 'complete'):
            raise ValueError(f'{candidate} 尚未完成下載。')
        relative = candidate_path.relative_to(root).as_posix()
        additions = incoming[key]
        if prefix == 'Attraction':
            additions = [item for item in additions if item.get('AttractionID') not in RETIRED_ATTRACTIONS]
        if prefix == 'Restaurant':
            retired = {'Restaurant_OSM_node_' + value for value in RETIRED_RESTAURANTS}
            additions = [item for item in additions if item.get('RestaurantID') not in retired]
        rows, duplicates = merge_records(original[key], additions, prefix, relative, raw_tags)
        if prefix == 'Restaurant':
            for row in rows:
                osm_id = '/'.join(row['RestaurantID'].split('_')[-2:])
                row.update(classify_restaurant(row, raw_tags.get(osm_id, {})))
                if row.get('OSMLevel') not in (None, ''):
                    floors.setdefault(row['RestaurantID'], str(row['OSMLevel']))
                if row.get('PossibleDuplicateIDs'):
                    others = [value for value in row['PossibleDuplicateIDs'] if value not in retired]
                    if others:
                        row['PossibleDuplicateIDs'] = others
                    else:
                        row.pop('PossibleDuplicateIDs')
                        row['DataIssues'] = [v for v in row.get('DataIssues', []) if v != 'possible_duplicate']
                slim_restaurant(row)
        output = deepcopy(original)
        output[key] = [compact_attraction(normalize_attraction(row)) for row in rows] if prefix == 'Attraction' else rows
        original_metadata = {k: output.pop(k) for k in ('ProviderID', 'UpdateInterval') if k in output}
        if original_metadata:
            output.setdefault('OriginalMetadata', {}).update(original_metadata)
        provenance = {'file': relative, 'sha256': hashlib.sha256(candidate_path.read_bytes()).hexdigest(),
                      'metadata': {k: v for k, v in incoming.items() if k not in (key, 'search_centers')}}
        imports = output.setdefault('MergedImports', [])
        if provenance not in imports:
            imports.append(provenance)
        if output != original:
            pending[path] = output
        summary[key] = {'original': len(original[key]), 'incoming': len(incoming[key]),
                        'merged': len(rows), 'duplicate_ids': duplicates}
    backup = None
    if pending or floors != old_floors:
        stamp = datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d_%H%M%S_%f')
        backup = root / 'imports' / 'integration_backups' / stamp
        backup.mkdir(parents=True, exist_ok=False)
        for path in pending:
            shutil.copy2(path, backup / path.name)
        write_json(backup / 'merge_report.json', {'source': source.relative_to(root).as_posix(),
                                                 'groups': summary, 'status': 'prepared'})
        if floors != old_floors:
            if floor_path.exists():
                shutil.copy2(floor_path, backup / floor_path.name)
            write_floors(folder, floors)
        for path, output in pending.items():
            write_json(path, output)
        write_json(backup / 'merge_report.json', {'source': source.relative_to(root).as_posix(),
                                                 'groups': summary, 'status': 'complete'})
    return summary, backup


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='imports/ 中的候選資料夾，預設最新完整一批')
    args = parser.parse_args(argv)
    try:
        summary, backup = merge_data(source=args.source)
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        print(f'整合失敗：{error}')
        return 1
    for kind, counts in summary.items():
        print(f'{kind}：原有 {counts["original"]}，匯入 {counts["incoming"]}，'
              f'合併相同 ID {len(counts["duplicate_ids"])}，整合後 {counts["merged"]} 筆。')
    print(f'原檔備份與整合紀錄：{backup}' if backup else '資料已整合，無需重複寫入。')
    print('請重新啟動 python mrt_map.py；景點與餐廳統一讀取 data/。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
