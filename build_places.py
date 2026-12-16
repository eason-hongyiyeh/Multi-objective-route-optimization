"""Rebuild the ten map categories using the project's Taiwan OSM extract."""
import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from import_convenience_stores import WalkingNetwork, read_extract, station_origins

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
WALK = ROOT / 'walking'
CACHE = WALK / '.cache'
LIMIT = 1200


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def rows(name):
    with (DATA / name).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')



# 臺北市商業處「臺北市商圈介紹」有列明四周道路的區塊。
# 以街道中心線封閉的街廓估計，並非官方測繪界線。
BLOCKS = {
    '後站商圈': '鄭州路 長安西路 重慶北路一段 太原路',
    '圓山商圈': '玉門街 民族西路 酒泉街 承德路三段',
    '中華路影音商圈': '中華路一段 漢口街一段 延平南路 開封街一段',
    '重慶南路書店商圈': '南陽街 襄陽路 重慶南路一段 忠孝西路一段',
    '艋舺商圈': '桂林路 康定路 西園路一段 艋舺大道',
    '條通商圈': '南京東路一段 中山北路一段 長安東路一段 新生北路一段',
    '中山國中捷運站周邊': '民權東路三段 復興北路 民生東路三段 龍江路',
    '南京復興捷運站周邊': '民生東路四段 敦化北路 南京東路三段 復興北路',
    '信義商圈': '信義路五段 松仁路 松高路 市府路',
    '南西商圈': '民生西路 中山北路 長安西路 承德路',
    '東區商圈': '市民大道四段 光復南路 復興南路一段 仁愛路四段',
    '永康商圈': '信義路二段 麗水街 金華街 新生南路二段',
    '景美夜市周邊': '景興路 景中街 羅斯福路六段 景美街',
    '赤峰街商圈': '民生西路 南京西路 南京西路25巷 承德路二段',
    '蘭雅商圈': '中山北路六段 德行東路 忠誠路二段 士東路',
}
STREET_NAMES = {r for streets in BLOCKS.values() for r in streets.split()} | {
    '中山北路二段', '承德路一段', '吳興街', '吳興街220巷', '莊敬路325巷', '吳興街269巷',
    '華陰街', '沅陵街', '博愛路',
}
STREET_BUFFER_M = 20
SITE_MEMBERS = ['way/232968843', 'way/231158153']


def wuxing_address(tags):
    return (tags.get('addr:street') == '吳興街' and tags.get('addr:district') == '信義區'
            and tags.get('addr:housenumber') in ('165', '165號'))


def street_area(main, lanes=(), endpoints=None):
    """在步行路網使用的公尺座標系中向街道兩側各延伸 20 公尺。"""
    from shapely import set_precision
    from shapely.affinity import scale
    from shapely.ops import substring, unary_union
    from import_convenience_stores import LON_SCALE, METERS_PER_DEGREE

    def project(geom):
        return scale(geom, LON_SCALE, METERS_PER_DEGREE, origin=(0, 0))

    road = project(main)
    if endpoints:
        start, end = sorted(road.project(project(pt)) for pt in endpoints)
        # 輸出經緯度保留七位小數，端點預留 1 公分以免捨入後門牌落在邊線外。
        road = substring(road, max(0, start - 0.01), min(road.length, end + 0.01))
    meters = unary_union([road, *map(project, lanes)])
    area = meters.buffer(STREET_BUFFER_M, cap_style='flat')
    return set_precision(scale(area, 1/LON_SCALE, 1/METERS_PER_DEGREE, origin=(0, 0)), 1e-7)


def street_districts(osm, roads, existing, districts):
    from shapely import get_parts, line_merge
    from shapely.geometry import shape, mapping
    from shapely.ops import substring

    for name, scope in [('華陰街', '沿華陰街主要路段。'), ('沅陵街', '沿沅陵街，從博愛路口至重慶南路口。')]:
        if name not in roads:
            continue
        line = line_merge(roads[name])
        if name == '沅陵街':
            start = line.intersection(roads['博愛路'])
            end = line.intersection(roads['重慶南路一段'])
            if start.geom_type != 'Point' or end.geom_type != 'Point':
                raise ValueError('請核對沅陵街兩端的道路交會點。')
            line = substring(line, line.project(start), line.project(end))
        district = venue('taipei/' + name, name + '商圈', street_area(line), point_of(line),
                         streets=[name], buffer_m=STREET_BUFFER_M, scope=scope)
        # 步行目的地沿用路網節點，不能用緩衝區外框的頂點替代。
        district['road_nodes'] = list(line.coords)
        districts.append(district)

    wuxing = existing.get('吳興商圈')
    if not wuxing:
        return
    start = next((shape(g) for t, g in osm.values() if g['type'] == 'Point' and wuxing_address(t)), None)
    end = roads['吳興街'].intersection(roads['吳興街269巷'])
    if start is None or end.geom_type != 'Point':
        raise ValueError('請核對吳興街 165 號與 269 巷口。')
    line = min(get_parts(line_merge(roads['吳興街'])), key=lambda part: part.distance(start))
    lanes = ['吳興街220巷', '莊敬路325巷']
    outline = street_area(line, [roads[name] for name in lanes], (start, end))
    if not all(outline.covers(pt) for pt in (start, end)):
        raise ValueError('吳興商圈範圍未涵蓋起訖點，請核對道路與門牌。')
    wuxing['geometry'] = mapping(outline)
    wuxing['properties'].update(streets=['吳興街', *lanes], buffer_m=STREET_BUFFER_M,
        scope='吳興街 165 至 269 號一帶，含吳興街 220 巷及莊敬路 325 巷。269 號端以 269 巷口估算。')


def city_districts(osm, districts):
    from itertools import combinations
    from shapely.geometry import shape, Point, mapping
    from shapely.ops import polygonize, unary_union
    lines = defaultdict(list)
    for tags, geom in osm.values():
        name = tags.get('name')
        if name in STREET_NAMES and tags.get('highway') and geom['type'] == 'LineString':
            lines[name].append(shape(geom))
    roads = {name: unary_union(parts) for name, parts in lines.items()}
    for name in ('中山北路', '承德路'):
        if name + '一段' in roads and name + '二段' in roads:
            roads[name] = unary_union([roads[name + '一段'], roads[name + '二段']])
    existing = {f['properties']['name']: f for f in districts}
    for name, streets in BLOCKS.items():
        keys = streets.split()
        if not all(k in roads for k in keys):
            continue
        sides = [roads[k] for k in keys]
        blocks = [b for b in polygonize(unary_union(sides)) if b.area > .0000005
                  and all(b.boundary.intersection(side).length > .00005 for side in sides)]
        if blocks:
            block = max(blocks, key=lambda b: b.area)
        elif name in ('東區商圈', '南西商圈'):
            # 雙向分隔道路有時無法封閉。只使用有四組交會點的街廓。
            crossings = [a.intersection(b) for a,b in combinations(sides, 2) if a.intersects(b)]
            if len(crossings) != 4:
                continue
            block = unary_union(crossings).convex_hull
            if block.geom_type != 'Polygon':
                continue
        else:
            continue
        marker = None
        if name in existing:
            old = existing[name]
            if not block.covers(Point(old['properties']['marker'])):
                continue
            if name == '南西商圈':
                old['geometry'] = mapping(block)
                old['properties'].update(streets=keys, scope='民生西路、中山北路、長安西路與承德路所圍的街區。')
                continue
            marker = old['properties']['marker']
            districts.remove(old)
        districts.append(venue('taipei/' + name, name, block, marker, streets=keys))
    street_districts(osm, roads, existing, districts)


def extract(pbf):
    import osmium
    from shapely import from_wkb
    from shapely.geometry import mapping

    names = re.compile('商圈|老街|地下街|夜市|剝皮寮')
    special = {r['mall_id'] for r in rows('malls.csv')}
    special.update(f['id'] for f in read(DATA/'nightmarket.geojson')['features'])
    factory = osmium.geom.WKBFactory()
    proc = osmium.FileProcessor(str(pbf)).with_locations().with_areas()
    proc.with_filter(osmium.filter.KeyFilter('name','name:zh','amenity','ref','entrance','railway','shop','building','alt_name','addr:housenumber'))
    result = {}
    for obj in proc:
        if isinstance(obj, osmium.osm.Node):
            if not obj.location.valid():
                continue
            x, y = obj.lon, obj.lat
            key = f'node/{obj.id}'
        elif isinstance(obj, osmium.osm.Way):
            if not obj.nodes or not obj.nodes[0].location.valid():
                continue
            x, y = obj.nodes[0].lon, obj.nodes[0].lat
            key = f'way/{obj.id}'
        elif isinstance(obj, osmium.osm.Area):
            n = next(iter(next(iter(obj.outer_rings()), ())), None)
            if n is None or not n.location.valid():
                continue
            x, y = n.lon, n.lat
            key = ('way/' if obj.from_way() else 'relation/') + str(obj.orig_id())
        else:
            continue
        if not (121.12 < x < 121.82 and 24.84 < y < 25.25):
            continue
        tags = obj.tags
        if not (key in special or key in SITE_MEMBERS or tags.get('name') in STREET_NAMES or tags.get('amenity') == 'fuel'
                or (isinstance(obj, osmium.osm.Node) and wuxing_address(tags))
                or tags.get('railway') == 'subway_entrance' or tags.get('entrance')
               
                or any(names.search(tags.get(k,'')) for k in ('name','name:zh','alt_name','old_name'))):
            continue
        if isinstance(obj, osmium.osm.Node):
            geometry = {'type':'Point','coordinates':[x,y]}
        elif isinstance(obj, osmium.osm.Way):
            geometry = {'type':'LineString','coordinates':[(n.lon,n.lat) for n in obj.nodes if n.location.valid()]}
            if len(geometry['coordinates']) < 2:
                continue
        else:
            try:
                geometry = mapping(from_wkb(factory.create_multipolygon(obj)))
            except RuntimeError:
                continue
        result[key] = [dict(tags), geometry]
    return result

AREA_FILES = {
    'districts': 'shopping_districts.geojson',
    'streets': 'old_streets.geojson',
    'underground': 'underground_malls.geojson',
    'fuel': 'fuel_stations.geojson',
    'malls': 'mall_areas.geojson',
}
UNDERGROUND = {'台北地下街': 'Y', '站前地下街': 'Z', '中山地下街': 'R',
               '東森廣場K區地下街': 'K', '西門地下街': '', '東區地下街': ''}
CPC_URL = 'https://vipmbr.cpc.com.tw/opendata/getstationinfo'


def point_of(geometry):
    pt = geometry.representative_point()
    return [round(pt.x, 7), round(pt.y, 7)]


def venue(key, name, geometry, point=None, **properties):
    from shapely.geometry import mapping
    return {'type': 'Feature', 'id': key, 'geometry': mapping(geometry),
            'properties': {'name': name, 'marker': point or point_of(geometry), **properties}}


def entrances(osm, name, polygon):
    from shapely.geometry import Point
    result = []
    prefix = UNDERGROUND[name]
    for key, (tags, geom) in osm.items():
        if geom['type'] != 'Point' or not (tags.get('entrance') or tags.get('railway') == 'subway_entrance'):
            continue
        if tags.get('entrance') in ('emergency','no','service') or tags.get('amenity') == 'parking_entrance' or tags.get('access') in ('private','no'):
            continue
        label = tags.get('name', '')
        ref = tags.get('ref') or label
        if prefix:
            if not re.fullmatch(prefix + r'\d+[a-zA-Z]?', ref):
                continue
        elif not (label.startswith(name) and '出入' in label):
            continue
        xy = geom['coordinates']
        if polygon.distance(Point(xy)) > .0012:
            continue
        if tags.get('level') and '0' not in tags['level'].split(';') and tags.get('railway') != 'subway_entrance':
            continue
        if any(entry['ref'] == ref and Point(xy).distance(Point(entry['coordinates'])) < .00003 for entry in result):
            continue
        result.append({'id': key, 'ref': ref, 'coordinates': xy})
    return result


def areas(osm):
    from shapely.geometry import shape
    from shapely.ops import unary_union
    districts, streets, underground = [], {}, []
    segments = defaultdict(list)
    for key, (tags, geom) in osm.items():
        name = tags.get('name', '')
        kind = geom['type']
        if name.endswith('商圈') and kind in ('MultiPolygon', 'Point'):
            if tags.get('tourism') != 'information' and not tags.get('public_transport') and not tags.get('highway'):
                districts.append(venue(key, name, shape(geom)))
        if (name.endswith('老街') or name == '剝皮寮歷史街區') and kind == 'MultiPolygon':
            streets[name] = venue(key, name, shape(geom))
        if kind == 'LineString' and tags.get('highway'):
            alias = tags.get('alt_name', name)
            if alias.endswith('老街'):
                segments[alias].append((key, shape(geom)))
        if kind == 'MultiPolygon' and name in UNDERGROUND:
            area = shape(geom)
            underground.append(venue(key, name, area, entrances=entrances(osm, name, area)))
    city_districts(osm, districts)
    for name, parts in segments.items():
        if name not in streets:
            line = unary_union([part for _, part in parts])
            streets[name] = venue(parts[0][0], name, line, segment_ids=[k for k, _ in parts])
    return {'districts': districts, 'streets': list(streets.values()), 'underground': underground}


# 以台亞加油站公開站名或地址核對，僅在 OSM 營業時間空白時補入。
FORMOSA = {
    'node/12112275930': ('台亞新店中興路站', '新北市新店區中興路三段131號'),
    'way/334130805': ('台亞土城城林橋站', '新北市土城區亞洲路9號'),
    'way/362384505': ('台亞承德站', '臺北市北投區承德路七段303號'),
}


def fuel_stations(osm, cpc):
    from shapely.geometry import Point, shape
    from import_convenience_stores import project
    from math import dist
    stations, positions = [], []
    for row in cpc:
        if row['縣市'] not in ('臺北市','台北市','新北市','桃園市') or row['類別'] not in ('自營站','加盟站'):
            continue
        xy = row['經度'], row['緯度']
        if not all(xy) or row['營業中'] != '1':
            continue
        positions.append(project(xy))
        stations.append(venue('cpc/' + row['站代號'], '中油 ' + row['站名'], Point(xy),
                              opening_hours=row['營業時間'], address=row['縣市'] + row['地址']))
    for key, (t, geom) in osm.items():
        if t.get('amenity') != 'fuel' or t.get('access') in ('no', 'private') or t.get('disused') == 'yes':
            continue
        name = t.get('name') or t.get('brand')
        if not name or '加氣站' in name or re.search('中油|中國石油|CPC', name + t.get('brand',''), re.I):
            continue
        xy = point_of(shape(geom))
        projected = project(xy)
        if any(dist(projected, other) < 45 for other in positions):
            continue
        positions.append(projected)
        branch = t.get('branch','')
        if branch and branch not in name:
            name = branch if branch.startswith(name) else name + ' ' + branch
        address = ''.join(t.get('addr:' + field, '') for field in ('city','district','street','housenumber'))
        hours = t.get('opening_hours','')
        extra = {}
        if not hours and key in FORMOSA:
            name, address = FORMOSA[key]
            hours = '00:00-24:00'
            extra['hours_source'] = '台亞加油站'
        stations.append(venue(key, name, Point(xy), opening_hours=hours, address=address, **extra))
    return stations


def shopping_malls(osm):
    from shapely.geometry import shape
    from shapely.geometry import Point
    doors = [(k, g['coordinates']) for k,(t,g) in osm.items()
             if g['type'] == 'Point' and t.get('entrance') in ('main','yes')
             and t.get('access') not in ('no','private') and '0' in t.get('level','0').split(';')
             and not t.get('railway') and not t.get('amenity')]
    result = []
    for row in rows('malls.csv'):
        key = row['mall_id']
        point = [float(row['lon']), float(row['lat'])]
        if key not in osm:
            continue
        polygon = shape(osm[key][1])
        feature = venue(key, row['mall_name'], polygon, point)
        if polygon.geom_type in ('Polygon', 'MultiPolygon'):
            feature['properties']['doors'] = [xy for _,xy in doors if polygon.boundary.distance(Point(xy)) < .000001]
        result.append(feature)
    return result


def walking_lookup(pbf):
    import osmium
    origins = [s for s in station_origins() if s['kind'] == 'exit']
    network = WalkingNetwork(origins)
    _, timestamp = read_extract(osmium, pbf, network)
    starts = {}
    by_edge = defaultdict(list)
    for i, origin in enumerate(origins):
        snap = network.snap((origin['lon'], origin['lat']))
        if snap:
            starts[i] = snap
            by_edge[snap.edge].append((i, snap))
    if not starts:
        raise ValueError('沒有可接上路網的捷運出口。')
    distances = network.distances(starts, LIMIT)
    print(timestamp, len(starts), 'exits', len(network.edges), 'edges', flush=True)

    from import_convenience_stores import LON_SCALE, METERS_PER_DEGREE
    from shapely import STRtree, points
    nodes = list(distances)
    coordinates = [[round(network.points[k][0]/LON_SCALE, 7), round(network.points[k][1]/METERS_PER_DEGREE, 7)] for k in nodes]
    tree = STRtree(points(coordinates))

    def inside(area):
        # 只有開放街區能以範圍內的道路節點作為步行目的地。
        matches = tree.query(area, predicate='contains')
        if len(matches):
            j = min(matches, key=lambda j: (distances[nodes[j]], nodes[j]))
            meters, i = distances[nodes[j]]
            origin = origins[i]
            return {'meters': round(meters, 1), 'origin': origin['name'], 'codes': origin['station_codes'],
                    'exit_id': origin['id'], 'target': coordinates[j], 'target_type': 'street_node'}

    def lookup(xy, snap_limit=35):
        snap = network.snap(xy, limit=snap_limit)
        if snap:
            meters, i = network.nearest(snap, distances, by_edge)
            if meters <= LIMIT:
                origin = origins[i]
                return {'meters': round(meters, 1), 'origin': origin['name'],
                        'codes': origin['station_codes'], 'exit_id': origin['id']}
        return None

    return lookup, inside


def access_index(lookups, groups, markets):
    from shapely.geometry import shape
    from shapely import get_coordinates
    lookup, inside = lookups
    index = {}
    for group, venues in groups.items():
        access = index[AREA_FILES[group]] = {}
        for feature in venues:
            p = feature['properties']
            if group == 'underground':
                candidates = [(e['coordinates'], e['ref']) for e in p['entrances']]
            elif feature.get('road_nodes'):
                candidates = [(list(xy), '') for xy in feature['road_nodes']]
            elif p.get('doors'):
                candidates = [(xy, '') for xy in p['doors']]
            elif feature['geometry']['type'] in ('LineString', 'MultiLineString'):
                candidates = [(xy.tolist(), '') for xy in get_coordinates(shape(feature['geometry']))]
            else:
                candidates = [(p['marker'], '')]
            choices = []
            for xy, ref in candidates:
                route = lookup(xy, 100 if group == 'malls' and not p.get('doors') else 35)
                if route:
                    if ref:
                        route['entrance'] = ref
                    if ref or p.get('doors'):
                        route['target_type'] = 'entrance'
                    elif xy != p['marker']:
                        route['target_type'] = 'street_node'
                    choices.append(dict(route, target=xy))
            if not choices and group in ('districts','streets') and feature['geometry']['type'].endswith('Polygon'):
                route = inside(shape(feature['geometry']))
                if route:
                    choices.append(route)
            if choices:
                access[feature['id']] = min(choices, key=lambda x: x['meters'])
        print(group, len(access), '/', len(venues), flush=True)
    for file, field in [('AttractionList_with_fee_and_hours.json', 'Attraction'), ('HotelList.json','Hotel'),
                        ('RestaurantList.json','Restaurant'), ('nightmarket.geojson',''), ('convenience_stores.geojson','')]:
        access = index[file] = {}
        records = read(DATA/file)[field + 's' if field else 'features']
        for record in records:
            xy = [record['PositionLon'],record['PositionLat']] if field else record['geometry']['coordinates']
            route = lookup(xy, 100 if field == 'Restaurant' else 35)
            if not route and file == 'nightmarket.geojson' and record['id'] in markets:
                route = inside(shape(markets[record['id']]))
            if route:
                access[record[field+'ID'] if field else record['id']] = route
        print(file, len(access), '/', len(records), flush=True)
    return index


def prepare(osm, cpc):
    groups = areas(osm)
    groups['fuel'] = fuel_stations(osm, cpc)
    groups['malls'] = shopping_malls(osm)
    return groups

def market_shapes(osm):
    from shapely.geometry import shape, mapping
    from shapely.ops import unary_union
    result = {}
    for point in read(DATA/'nightmarket.geojson')['features']:
        key = point['id']
        if key in osm and osm[key][1]['type'].endswith('Polygon'):
            result[key] = osm[key][1]
        elif key == 'relation/12773846' and all(k in osm for k in SITE_MEMBERS):
            result[key] = mapping(unary_union([shape(osm[k][1]) for k in SITE_MEMBERS]))
    return result

def dining_links(groups, markets, access):
    """商圈是附加標記；與地下街平面重疊時還需地下樓層資訊。"""
    from shapely.geometry import shape, Point
    from shapely import STRtree
    from restaurant_data import read_floors
    floors = read_floors(DATA)
    sites = [(group, item['id'], shape(item['geometry']))
             for group in ('malls','districts','streets','underground')
             for item in groups[group] if item['geometry']['type'].endswith('Polygon')
             and (group == 'malls' or item['id'] in access[AREA_FILES[group]])]
    sites += [('night_markets', key, shape(geom)) for key,geom in markets.items() if geom['type'].endswith('Polygon') and key in access['nightmarket.geojson']]
    tree = STRtree([s[2] for s in sites])
    known = {r['restaurant_id']: r['mall_id'] for r in rows('mall_restaurants.csv')}
    links = set()
    for row in read(DATA/'RestaurantList.json')['Restaurants']:
        rid = row['RestaurantID']
        if rid not in access['RestaurantList.json']:
            continue
        # 同一 OSM 夜市的代表點可能落在不規則外框之外。
        osm_id = rid.removeprefix('Restaurant_OSM_').replace('_', '/')
        if osm_id in access['nightmarket.geojson']:
            links.add((rid, 'night_markets', osm_id))
        if rid in known:
            links.add((rid, 'malls', known[rid]))
        loc = Point(row['PositionLon'], row['PositionLat'])
        for j in tree.query(loc, predicate='within'):
            group, sid, _ = sites[j]
            if group == 'underground' and not (re.search(r'(^|;)(-\d+|B\d+)', floors.get(rid,'')) or
                                               '地下街' in row['RestaurantName']):
                continue
            links.add((rid, group, sid))
    return sorted(links)


def publish(groups, markets, access):
    from restaurant_data import write_table
    if not all(access.values()) or len(access) != 10:
        raise ValueError('缺少有效圖層，停止輸出。')
    links = dining_links(groups, markets, access)
    for group, features in groups.items():
        filename = AREA_FILES[group]
        selected = [f for f in features if f['id'] in access[filename]]
        for f in selected:
            f.pop('road_nodes', None)
            p = f['properties']
            p.pop('doors', None)
            if group == 'districts' and p['name'] == '東區商圈':
                p['scope'] = '市民大道、光復南路、仁愛路、復興南路之間。'
        write(DATA/filename, {'type':'FeatureCollection', 'features':selected})
    write(DATA/'night_market_areas.json', {k:v for k,v in markets.items() if k in access['nightmarket.geojson']})
    write_table(DATA/'restaurant_venues.csv', ['restaurant_id','venue_type','venue_id'], links)
    # 只儲存一份出口名稱與站碼，關係表依來源檔和地點 ID 查詢。
    exits, places = {}, {}
    for file, matches in access.items():
        places[file] = {}
        for key, route in matches.items():
            exits[route['exit_id']] = {k:route[k] for k in ('origin','codes')}
            places[file][key] = {k:v for k,v in route.items() if k not in ('origin','codes')}
    write(WALK/'place_access.json', {'max_walk_m':LIMIT, 'exits':exits, 'places':places})
    print('場域內餐飲', len({r[0] for r in links if r[1] != 'districts'}), '各類關聯', Counter(r[1] for r in links))


def main():
    import urllib.request
    parser = argparse.ArgumentParser(description='重建十大類及捷運出口 1,200 公尺步行索引')
    parser.add_argument('pbf', type=Path, help='Taiwan OSM .osm.pbf')
    parser.add_argument('--cpc', type=Path, help='已下載的中油加油站 JSON，省略時自動下載')
    args = parser.parse_args()
    if args.cpc:
        cpc = read(args.cpc)
    else:
        with urllib.request.urlopen(CPC_URL, timeout=45) as response:
            cpc = json.loads(response.read().decode('utf-8-sig'))
    print('正在擷取 OSM 街區、出入口與加油站…', flush=True)
    osm = extract(args.pbf)
    groups = prepare(osm, cpc)
    markets = market_shapes(osm)
    print('正在建立步行路網、計算捷運出口距離…', flush=True)
    access = access_index(walking_lookup(args.pbf), groups, markets)
    publish(groups, markets, access)


if __name__ == '__main__':
    main()
