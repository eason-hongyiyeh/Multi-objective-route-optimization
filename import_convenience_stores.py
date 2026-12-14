"""從臺灣 OSM 快照匯入可由捷運步行抵達的便利商店。"""

import argparse
import csv
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from heapq import heappop, heappush
import json
import math
from pathlib import Path

from fetch_recommendation_data import write_json
from itinerary_planner import ItineraryPlanner
from mrt_map import ROOT, load_geojson
from route_planner import RoutePlanner


MAX_WALK_M = 1500
SNAP_LIMIT_M = 35
CELL_M = 64
METERS_PER_DEGREE = math.pi * 6371000 / 180
LON_SCALE = METERS_PER_DEGREE * math.cos(math.radians(25.05))
WALKABLE = {
    'footway', 'pedestrian', 'path', 'steps', 'corridor', 'living_street',
    'residential', 'service', 'unclassified', 'road', 'track',
    'primary', 'secondary', 'tertiary', 'primary_link', 'secondary_link', 'tertiary_link',
}
FOOT_ALLOWED = {'yes', 'designated', 'permissive', 'official'}
RESTRICTED = {'no', 'private', 'customers', 'permit', 'military'}
EXIT_FILES = ('mrt_exits.geojson', 'airport_mrt_exits.geojson')
OTHER_STORE_NAMES = ('蝦皮店到店', '蝦皮智取', '家樂福超市', '家樂福便利購', '樂家康',
                     '美廉社', '義美食品', '台鹽生技', '台灣菸酒', '臺灣菸酒')


def project(point):
    return point[0] * LON_SCALE, point[1] * METERS_PER_DEGREE


def walk_directions(tags):
    foot = tags.get('foot')
    highway = tags.get('highway')
    if foot in RESTRICTED or foot == 'use_sidepath':
        return None
    if tags.get('access') in RESTRICTED and foot not in FOOT_ALLOWED:
        return None
    if highway not in WALKABLE:
        if highway not in {'cycleway', 'bridleway', 'trunk', 'trunk_link'} or foot not in FOOT_ALLOWED:
            return None
    oneway = tags.get('oneway:foot')
    forward = oneway != '-1' and tags.get('foot:forward') not in RESTRICTED
    backward = oneway not in ('yes', '1', 'true') and tags.get('foot:backward') not in RESTRICTED
    return (forward, backward) if forward or backward else None


@dataclass(frozen=True, slots=True)
class Snap:
    edge: int
    along_m: float
    offset_m: float


class WalkingNetwork:
    def __init__(self, origins):
        xs, ys = zip(*(project((origin['lon'], origin['lat'])) for origin in origins))
        margin = MAX_WALK_M + 2 * SNAP_LIMIT_M
        self.bounds = (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin)
        self.points = {}
        self.edges = []
        self.neighbors = defaultdict(list)
        self.cells = defaultdict(list)

    def contains(self, point):
        x, y = project(point)
        west, south, east, north = self.bounds
        return west <= x <= east and south <= y <= north

    def add_edge(self, a, b, directions):
        start, x1, y1 = a
        end, x2, y2 = b
        west, south, east, north = self.bounds
        left, right = sorted((x1, x2))
        bottom, top = sorted((y1, y2))
        if right < west or left > east or top < south or bottom > north:
            return
        length = math.hypot(x2 - x1, y2 - y1)
        if not length or start == end:
            return
        forward, backward = directions
        self.points[start] = (x1, y1)
        self.points[end] = (x2, y2)
        if forward:
            self.neighbors[start].append((end, length))
        if backward:
            self.neighbors[end].append((start, length))
        index = len(self.edges)
        self.edges.append((start, end, length, forward, backward))
        for col in range(math.floor(left / CELL_M), math.floor(right / CELL_M) + 1):
            for row in range(math.floor(bottom / CELL_M), math.floor(top / CELL_M) + 1):
                self.cells[col, row].append(index)

    def snap(self, point, limit=SNAP_LIMIT_M):
        x, y = project(point)
        extent = (range(math.floor((x - limit) / CELL_M),
                        math.floor((x + limit) / CELL_M) + 1),
                  range(math.floor((y - limit) / CELL_M),
                        math.floor((y + limit) / CELL_M) + 1))
        edges = {edge for col in extent[0] for row in extent[1] for edge in self.cells.get((col, row), ())}
        best = None
        for index in edges:
            start, end, length, _, _ = self.edges[index]
            x1, y1 = self.points[start]
            x2, y2 = self.points[end]
            dx, dy = x2 - x1, y2 - y1
            fraction = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / (length * length)))
            offset = math.hypot(x - (x1 + fraction * dx), y - (y1 + fraction * dy))
            if offset <= limit and (best is None or (offset, index) < (best.offset_m, best.edge)):
                best = Snap(index, fraction * length, offset)
        return best

    def endpoints(self, snap, from_origin):
        start, end, length, forward, backward = self.edges[snap.edge]
        if (backward if from_origin else forward) or snap.along_m == 0:
            yield start, snap.offset_m + snap.along_m
        if (forward if from_origin else backward) or snap.along_m == length:
            yield end, snap.offset_m + length - snap.along_m

    def distances(self, origins, limit=MAX_WALK_M):
        best, queue = {}, []

        def visit(node, meters, source):
            if meters <= limit and (meters, source) < best.get(node, (math.inf, -1)):
                best[node] = (meters, source)
                heappush(queue, (meters, source, node))

        for source, snap in origins.items():
            for node, meters in self.endpoints(snap, from_origin=True):
                visit(node, meters, source)
        while queue:
            meters, source, node = heappop(queue)
            if (meters, source) == best[node]:
                for other, length in self.neighbors.get(node, ()):
                    visit(other, meters + length, source)
        return best

    def nearest(self, snap, distances, origins_by_edge):
        matches = []
        for node, length in self.endpoints(snap, from_origin=False):
            if node in distances:
                meters, source = distances[node]
                matches.append((meters + length, source))
        # 起訖點落在同一路段時，也可直接走路段的一部分。
        _, _, _, forward, backward = self.edges[snap.edge]
        for source, origin in origins_by_edge.get(snap.edge, ()):
            delta = snap.along_m - origin.along_m
            if delta == 0 or (delta > 0 and forward) or (delta < 0 and backward):
                matches.append((abs(delta) + snap.offset_m + origin.offset_m, source))
        return min(matches, default=(math.inf, -1))


def station_origins():
    planner = RoutePlanner(ROOT / 'mrt_excel')
    resources, layers = {}, []
    for name in EXIT_FILES:
        data, _ = load_geojson(ROOT / 'data' / name)
        url = '/data/' + name
        resources[url] = json.dumps(data).encode()
        layers.append({'id': name, 'url': url})
    resources['/layers.json'] = json.dumps({'layers': layers}).encode()
    exits = ItineraryPlanner(planner, resources).exits
    origins = [{**exit_point, 'kind': 'exit'} for exit_point in exits]
    origins.extend({**stop, 'kind': 'station', 'station_codes': [code]}
                   for code, stop in planner.stops.items())
    return origins


def center(points):
    xs, ys = zip(*points)
    return round((min(xs) + max(xs)) / 2, 7), round((min(ys) + max(ys)) / 2, 7)


def read_extract(osmium, path, network):
    processor = osmium.FileProcessor(str(path)).with_locations()
    processor.with_areas(osmium.filter.TagFilter(('shop', 'convenience')))
    processor.with_filter(osmium.filter.KeyFilter('highway', 'shop', 'barrier'))
    timestamp = processor.header.get('osmosis_replication_timestamp')
    stores, barriers = {}, set()

    def add_store(osm_id, point, tags):
        if network.contains(point) and tags.get('access') not in {'no', 'private', 'permit', 'military'}:
            if not any(tags.get(key) == 'yes' for key in ('disused', 'abandoned', 'construction')):
                stores[osm_id] = (point, dict(tags))

    def coordinates(nodes):
        return [(node.lon, node.lat) for node in nodes if node.location.valid()]

    for obj in processor:
        tags = obj.tags
        store = tags.get('shop') == 'convenience'
        if isinstance(obj, osmium.osm.Node) and obj.location.valid():
            point = (obj.lon, obj.lat)
            if tags.get('barrier') and (tags.get('foot') in RESTRICTED or (
                    tags.get('access') in RESTRICTED and tags.get('foot') not in FOOT_ALLOWED)):
                barriers.add(obj.id)
            if store:
                add_store(f'node/{obj.id}', point, tags)
        elif isinstance(obj, osmium.osm.Way):
            if store:
                points = coordinates(obj.nodes)
                if points:
                    add_store(f'way/{obj.id}', center(points), tags)
            directions = walk_directions(tags)
            if directions:
                previous = None
                for node in obj.nodes:
                    current = None
                    if node.location.valid() and node.ref not in barriers:
                        current = (node.ref, *project((node.lon, node.lat)))
                    if previous and current:
                        network.add_edge(previous, current, directions)
                    previous = current
        elif store and isinstance(obj, osmium.osm.Area) and not obj.from_way():
            points = [point for ring in obj.outer_rings() for point in coordinates(ring)]
            if points:
                add_store(f'relation/{obj.orig_id()}', center(points), tags)
    return stores, timestamp


def full_store_name(name, branch):
    if not branch or branch.casefold() in name.casefold():
        return name
    prefix = '全家' if name == '全家便利商店' else name
    if branch.casefold().startswith(prefix.casefold()):
        return branch
    separator = ' ' if prefix.isascii() else ''
    return prefix + separator + branch


def snap_stations(network, origins):
    snapped, origin_codes, exit_codes = {}, set(), set()
    for index, origin in enumerate(origins):
        codes = origin['station_codes']
        if origin['kind'] == 'station' and exit_codes.issuperset(codes):
            continue
        attachment = network.snap((origin['lon'], origin['lat']))
        if attachment:
            snapped[index] = attachment
            origin_codes.update(codes)
            if origin['kind'] == 'exit':
                exit_codes.update(codes)
    if not snapped:
        raise ValueError('捷運出口和車站都無法接上步行路網。')
    station_snaps = defaultdict(dict)
    for index, snap in snapped.items():
        station_snaps[tuple(origins[index]['station_codes'])][index] = snap

    return station_snaps, origin_codes, exit_codes


def station_walks(network, origins, station_snaps, store_snaps, limit):
    walks = []
    for codes, starts in station_snaps.items():
        distances = network.distances(starts, limit)
        origins_by_edge = defaultdict(list)
        for index, snap in starts.items():
            origins_by_edge[snap.edge].append((index, snap))
        for store_id, snap in store_snaps.items():
            meters, source = network.nearest(snap, distances, origins_by_edge)
            if meters <= limit:
                for code in codes:
                    walks.append((code, origins[source]['name'], store_id, round(meters, 1)))
    return walks


def build_features(network, origins, stores):
    station_snaps, origin_codes, exit_codes = snap_stations(network, origins)
    store_snaps = {}
    features, excluded, exact_points = [], Counter(), set()
    for osm_id, (point, tags) in sorted(stores.items(), key=lambda item: item[0]):
        brand = (tags.get('brand:zh-Hant') or tags.get('brand:zh') or tags.get('brand', '')).strip()
        name = (tags.get('name:zh-Hant') or tags.get('name:zh') or tags.get('name', '')).strip() or brand
        if not name:
            excluded['missing_name_and_brand'] += 1
            continue
        if brand.startswith(OTHER_STORE_NAMES) or name.startswith(OTHER_STORE_NAMES):
            excluded['different_retail_or_pickup_type'] += 1
            continue
        levels = tags.get('level', '0').split(';')
        if not any(level.strip() in ('0', '0.0', '') for level in levels):
            excluded['nonground_level'] += 1
            continue
        snap = network.snap(point)
        if not snap:
            excluded['no_nearby_walkable_road'] += 1
            continue
        branch = tags.get('branch', '').strip()
        signature = (point, name.casefold(), branch.casefold())
        if signature in exact_points:
            excluded['duplicate_name_and_position'] += 1
            continue
        exact_points.add(signature)
        address = tags.get('addr:full') or ''.join(tags.get(key, '') for key in (
            'addr:city', 'addr:district', 'addr:street', 'addr:housenumber'))
        properties = {
            'name': full_store_name(name, branch),
            'brand': brand,
            'address': address,
            'opening_hours': tags.get('opening_hours', ''),
            'food_supply': {'meal': None, 'snack': None, 'drink': None},
            'indoor_seating': None,
        }
        store_snaps[osm_id] = snap
        features.append({'type': 'Feature', 'id': osm_id, 'properties': properties,
                         'geometry': {'type': 'Point', 'coordinates': point}})
    walks = station_walks(network, origins, station_snaps, store_snaps, MAX_WALK_M)
    reachable = {row[2] for row in walks}
    excluded['no_route_within_1500_m'] = len(features) - len(reachable)
    features = [f for f in features if f['id'] in reachable]
    all_codes = {code for origin in origins for code in origin['station_codes']}
    report = {'candidate_count': len(stores), 'excluded': dict(excluded),
              'station_codes_with_exit': len(exit_codes),
              'station_codes_with_walk_origin': len(origin_codes),
              'station_codes_without_walk_origin': sorted(all_codes - origin_codes)}
    return features, report, walks


def write_walks(path, walks, id_column='store_id'):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8-sig', newline='',
                                     dir=path.parent, delete=False) as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(('station_code', 'walk_origin', id_column, 'walk_distance_m'))
        writer.writerows(sorted(walks, key=lambda row: (row[2], row[3], row[0])))
    Path(handle.name).replace(path)


def retain_store_services(features, output):
    try:
        previous, _ = load_geojson(output)
    except (OSError, ValueError):
        return {}
    by_id = {feature.get('id'): feature for feature in previous['features']}
    service_fields = ('food_supply', 'indoor_seating')
    retained = False
    for feature in features:
        older = by_id.get(feature['id'])
        if (older is None or older['geometry']['type'] != 'Point'
                or tuple(older['geometry']['coordinates']) != tuple(feature['geometry']['coordinates'])):
            continue
        properties = feature['properties']
        old_properties = older.get('properties') or {}
        old_name = full_store_name(old_properties.get('name') or '', old_properties.get('branch') or '')
        if properties.get('brand') != old_properties.get('brand') or properties.get('name') != old_name:
            continue
        service_data = {key: old_properties[key] for key in service_fields if key in old_properties}
        properties.update(service_data)
        retained = retained or bool(service_data)
    metadata = previous.get('metadata')
    source = metadata.get('store_services') if isinstance(metadata, dict) else None
    if retained and isinstance(source, dict):
        return {key: source[key] for key in ('checked_on', 'sources', 'method') if key in source}
    return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('extract', type=Path, help='Geofabrik 臺灣 OSM PBF 快照')
    parser.add_argument('--output', type=Path, default=ROOT / 'data' / 'convenience_stores.geojson')
    parser.add_argument('--walks-output', type=Path, help='車站與便利商店步行關係 CSV')
    args = parser.parse_args()
    walks_path = args.walks_output or (ROOT / 'walking' / 'station_convenience.csv'
        if args.output.resolve() == ROOT / 'data' / 'convenience_stores.geojson'
        else args.output.with_suffix('.csv'))
    if walks_path.resolve() == args.output.resolve():
        parser.error('步行表和店家檔案需使用不同路徑。')
    try:
        import osmium
    except ImportError:
        parser.error('請先安裝 PyOsmium：python -m pip install osmium')
    if not args.extract.is_file():
        parser.error(f'找不到快照：{args.extract}')

    origins = station_origins()
    network = WalkingNetwork(origins)
    print(f'讀取 OSM 路網與店家：{args.extract.name}', flush=True)
    stores, timestamp = read_extract(osmium, args.extract, network)
    print(f'已載入 {len(network.edges):,} 條步行路段、{len(stores):,} 筆便利商店候選。', flush=True)
    features, report, walks = build_features(network, origins, stores)
    if not features:
        raise ValueError('未找到符合步行距離的便利商店，未寫入地圖資料。')
    store_services = retain_store_services(features, args.output)
    data = {
        'type': 'FeatureCollection',
        'name': 'convenience_stores',
        'metadata': {
            'attribution': '© OpenStreetMap contributors',
            'license': 'ODbL 1.0',
            'license_url': 'https://www.openstreetmap.org/copyright',
            'source': 'https://download.geofabrik.de/asia/taiwan/',
            'extract': args.extract.name,
            'osm_timestamp': timestamp,
            'max_walk_m': MAX_WALK_M,
            'endpoint_snap_limit_m': SNAP_LIMIT_M,
            'method': '可步行道路最短路徑，含兩端接路距離。優先使用出口；無可用出口的站使用車站點位。',
            **report,
        },
        'features': features,
    }
    if store_services:
        data['metadata']['store_services'] = store_services
    write_walks(walks_path, walks)
    write_json(args.output, data)
    print(f'已輸出 {len(walks):,} 筆步行關係：{walks_path}', flush=True)
    print(f'已輸出 {len(features):,} 筆：{args.output}', flush=True)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
