"""餐廳主檔、樓層及商場關聯的共用讀寫。"""
import csv
from pathlib import Path
from tempfile import NamedTemporaryFile

FIELDS = ('RestaurantID', 'RestaurantName', 'PositionLat', 'PositionLon', 'Category',
          'ServiceTimeInfo', 'DataIssues', 'Cuisine', 'RestaurantType')
CUISINES = {2: '中式料理', 99: '其他異國料理', 100: '夜市小吃', 116: '伴手禮／禮盒', 254: '其他'}


def slim_restaurant(row):
    if not row.get('Cuisine'):
        row['Cuisine'] = '、'.join(CUISINES.get(code, f'代碼 {code}') for code in row.get('CuisineClasses', []))
    row.setdefault('DataIssues', [])
    if not row.get('ServiceTimeInfo') and 'missing_opening_hours' not in row['DataIssues']:
        row['DataIssues'].append('missing_opening_hours')
    result = {key: row.get(key, '') for key in FIELDS}
    row.clear()
    row.update(result)


def read_table(path):
    if not path.is_file():
        return []
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def write_table(path, fields, rows):
    with NamedTemporaryFile('w', encoding='utf-8-sig', newline='', dir=path.parent, delete=False) as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        writer.writerows(rows)
    Path(f.name).replace(path)


def read_floors(folder):
    return {r['restaurant_id']: r['osm_level'] for r in read_table(folder / 'restaurant_floors.csv')}


def write_floors(folder, floors):
    write_table(folder / 'restaurant_floors.csv', ['restaurant_id', 'osm_level'], sorted(floors.items()))


def attach_details(folder, rows):
    floors = read_floors(folder)
    malls = {m['mall_id']: m for m in read_table(folder / 'malls.csv')}
    links = {r['restaurant_id']: r['mall_id'] for r in read_table(folder / 'mall_restaurants.csv')}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = row.get('RestaurantID')
        if key in floors:
            row['OSMLevel'] = floors[key]
        if key in links:
            mall = malls[links[key]]
            row.update(MallID=mall['mall_id'], MallName=mall['mall_name'])
