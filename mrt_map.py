"""讀取 data/ 的整合資料，啟動本機互動地圖。"""
import argparse
import http.client
import iai_parser
import re
import csv
from collections import Counter
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
import webbrowser
from calculate_market_walks import fingerprint, MAX_WALK_SECONDS
from restaurant_data import attach_details, read_table
from route_planner import QueryError, RoutePlanner
from itinerary_planner import ItineraryPlanner


ROOT = Path(__file__).resolve().parent
ATTRACTION_FILE = 'AttractionList_with_fee_and_hours.json'
POINT_LIST_FILES = {
    ATTRACTION_FILE: ('Attractions', 'AttractionID'),
    'HotelList.json': ('Hotels', 'HotelID'),
    'RestaurantList.json': ('Restaurants', 'RestaurantID'),
}
HIDDEN_DATA_FILES = set()
TITLES = {
    'mrt_tracks.geojson': '捷運路線與路線節點',
    'mrt_station.geojson': '捷運車站與站名',
    'airportmrt.geojson': '機場捷運路線、軌道與停靠點',
    'nightmarket.geojson': '夜市',
    'mrt_exits.geojson': '捷運出入口',
    'airport_mrt_exits.geojson': '機場捷運出入口',
    ATTRACTION_FILE: '景點',
    'HotelList.json': '住宿',
    'RestaurantList.json': '圈外餐飲',
    'mall_areas.geojson': '大型商場',
    'shopping_districts.geojson': '商圈',
    'old_streets.geojson': '老街',
    'underground_malls.geojson': '地下街',
    'fuel_stations.geojson': '加油站',
    'convenience_stores.geojson': '便利商店',
}
COLORS = ('#247a9a', '#8851b0', '#008675', '#b27a1d', '#d1495b')
LAYER_COLORS = {
    'mrt_station.geojson': '#273f4f',
    'airportmrt.geojson': '#8851b0',
    'mrt_tracks.geojson': '#b27a1d',
    'nightmarket.geojson': '#B42365',
    'mrt_exits.geojson': '#0075BE',
    'airport_mrt_exits.geojson': '#8851B0',
    ATTRACTION_FILE: '#0F766E',
    'HotelList.json': '#4F46E5',
    'RestaurantList.json': '#EA580C',
    'convenience_stores.geojson': '#46576A',
    'mall_areas.geojson': '#9333EA',
    'shopping_districts.geojson': '#0369A1',
    'old_streets.geojson': '#92400E',
    'underground_malls.geojson': '#BE123C',
    'fuel_stations.geojson': '#48710C',
}
# 衍生出口檔保留供資料作業使用，避免與原始出口在一般地圖重複繪製。
DERIVED_EXIT_FILES = {'mrt_exits_clean.geojson', 'airport_mrt_exits_clean.geojson',
                      'mrt_exits_with_station.geojson'}


def valid_geometry(geometry):
    """驗證 WGS84 經度、緯度及幾何結構，不改寫原始座標。"""
    def point(value):
        return (isinstance(value, list) and len(value) >= 2
                and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                        and math.isfinite(v) for v in value)
                and -180 <= value[0] <= 180 and -90 <= value[1] <= 90)

    def line(value):
        return isinstance(value, list) and len(value) >= 2 and all(point(p) for p in value)

    def polygon(value):
        return (isinstance(value, list) and bool(value)
                and all(line(ring) and len(ring) >= 4 and ring[0] == ring[-1] for ring in value))

    if not isinstance(geometry, dict):
        return False
    kind, coordinates = geometry.get('type'), geometry.get('coordinates')
    checks = {'Point': point, 'LineString': line, 'Polygon': polygon}
    if kind in checks:
        return checks[kind](coordinates)
    multi = {'MultiPoint': point, 'MultiLineString': line, 'MultiPolygon': polygon}
    if kind in multi:
        return (isinstance(coordinates, list) and bool(coordinates)
                and all(multi[kind](part) for part in coordinates))
    if kind == 'GeometryCollection':
        parts = geometry.get('geometries')
        return isinstance(parts, list) and bool(parts) and all(valid_geometry(p) for p in parts)
    return False


def load_geojson(path):
    with Path(path).open(encoding='utf-8-sig') as handle:
        source = json.load(handle)
    return filter_geojson(source)


def load_point_list(path):
    """將景點、旅宿或餐廳清單轉成點位，保留原欄位，不改寫來源檔。"""
    path = Path(path)
    array_name, id_field = POINT_LIST_FILES[path.name]
    with Path(path).open(encoding='utf-8-sig') as handle:
        source = json.load(handle)
    if not isinstance(source, dict) or not isinstance(source.get(array_name), list):
        raise ValueError(f'{TITLES[path.name]} JSON 需要包含 {array_name} 陣列。')
    if array_name == 'Restaurants':
        attach_details(path.parent, source[array_name])
    features = []
    for record in source[array_name]:
        if not isinstance(record, dict):
            features.append(None)
            continue
        if array_name == 'Attractions' and not record.get('SourceURL'):
            osm = re.fullmatch(r'Attraction_OSM_(node|way|relation)_([0-9]+)', str(record.get(id_field)))
            if osm:
                record['SourceURL'] = f'https://www.openstreetmap.org/{osm[1]}/{osm[2]}'
        lat, lon = record.get('PositionLat'), record.get('PositionLon')
        geometry = None if lat is None or lon is None else {
            'type': 'Point', 'coordinates': [lon, lat]}
        features.append({'type': 'Feature', 'id': record.get(id_field),
                         'properties': record, 'geometry': geometry})
    return filter_geojson({'type': 'FeatureCollection', 'features': features})


def filter_geojson(source):
    if (not isinstance(source, dict) or source.get('type') != 'FeatureCollection'
            or not isinstance(source.get('features'), list)):
        raise ValueError('需要 GeoJSON FeatureCollection 格式。')
    crs = source.get('crs')
    if crs is not None:
        props = crs.get('properties') if isinstance(crs, dict) else None
        name = str(props.get('name', '')) if isinstance(props, dict) else ''
        if not name.upper().endswith(('CRS84', '4326')):
            raise ValueError('座標系統需為 WGS84 經緯度（CRS84 / EPSG:4326）。')
    kept = []
    counts = {'total': len(source['features']), 'missing_geometry': 0,
              'invalid_geometry': 0, 'displayed': 0}
    for feature in source['features']:
        if not isinstance(feature, dict) or feature.get('type') != 'Feature':
            counts['invalid_geometry'] += 1
            continue
        geometry = feature.get('geometry')
        if geometry is None:
            counts['missing_geometry'] += 1
        elif (not valid_geometry(geometry)
              or not isinstance(feature.get('properties', {}), (dict, type(None)))):
            counts['invalid_geometry'] += 1
        else:
            kept.append(feature)
    counts['displayed'] = len(kept)
    counts['geometry_types'] = dict(Counter(f['geometry']['type'] for f in kept))
    return {**source, 'features': kept}, counts


def store_walks(path, id_column='store_id', limit=1500):
    grouped = {}
    with path.open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            meters = float(row['walk_distance_m'])
            if not 0 <= meters <= limit:
                raise ValueError('店家步行距離超出範圍')
            routes = grouped.setdefault(row[id_column], {})
            key = (meters, row['walk_origin'])
            routes.setdefault(key, []).append(row['station_code'])
    return {store: [{'origin': name, 'codes': codes, 'meters': meters}
                    for (meters, name), codes in sorted(routes.items())]
            for store, routes in grouped.items()}


def apply_access(data, matches, exits, venues, boundaries, reviews):
    kept = []
    for feature in data['features']:
        key = feature.get('id')
        route = matches.get(key)
        if not route or not 0 <= route['meters'] <= 1200:
            continue
        props = dict(feature['properties'])
        props['MapAccess'] = {**route, **exits[route['exit_id']]}
        if key in boundaries:
            props['MapBoundary'] = boundaries[key]
        types = venues.get(key, set())
        review = reviews.get(key)
        if review and props.get('RestaurantName') == review['restaurant_name']:
            venue_type = {'商場內': 'malls', '夜市內': 'night_markets'}.get(review['result'])
            if venue_type:
                types = types | {venue_type}
            elif review['result'] == '待確認':
                props['VenueNote'] = review['reason']
        if types:
            props['VenueTypes'] = sorted(types)
        kept.append({**feature, 'properties': props})
    return {**data, 'features': kept}


def build_resources(data_dir=ROOT / 'data'):
    data_dir = Path(data_dir).resolve()
    if not data_dir.is_dir():
        raise ValueError(f'找不到資料夾：{data_dir}')
    resources, layers = {}, []
    walking_dir = data_dir.parent / 'walking'
    access_path = walking_dir / 'place_access.json'
    access = json.loads(access_path.read_text(encoding='utf-8')) if access_path.exists() else {'places': {}}
    venues = {}
    for link in read_table(data_dir / 'restaurant_venues.csv'):
        venues.setdefault(link['restaurant_id'], set()).add(link['venue_type'])
    toilets = {(r['file'], r['id']): {'status': r['status'], 'source': (
                   r['source'] if r['status'] == r['original_status'] else '依專案規則標記')}
               for r in read_table(data_dir / 'toilet_access.csv')}
    reviews = {row['restaurant_id']: row for row in read_table(data_dir / 'food_court_review.csv')}
    area_path = data_dir / 'night_market_areas.json'
    market_areas = json.loads(area_path.read_text(encoding='utf-8')) if area_path.exists() else {}
    if (data_dir / 'shopping_districts.geojson').exists() and len(access['places']) != 10:
        raise ValueError('十大類步行索引缺漏，請依 walking/README.md 重建 place_access.json。')
    market_fingerprint_input = []
    paths = sorted(p for p in data_dir.rglob('*')
                   if p.is_file() and (p.suffix.lower() == '.geojson' or p.name in POINT_LIST_FILES)
                   and p.name not in HIDDEN_DATA_FILES
                   and p.resolve().is_relative_to(data_dir))
    for index, path in enumerate(paths):
        relative = path.relative_to(data_dir).as_posix()
        info = {'id': relative,
                'name': TITLES.get(path.name, path.stem),
                'url': '/data/' + quote(relative, safe='/'),
                'color': LAYER_COLORS.get(path.name, COLORS[index % len(COLORS)])}
        try:
            loader = load_point_list if path.name in POINT_LIST_FILES else load_geojson
            data, counts = loader(path)
            if relative == 'nightmarket.geojson':
                market_fingerprint_input = data['features']
            if relative in access['places']:
                data = apply_access(data, access['places'][relative], access['exits'], venues,
                                    market_areas if relative == 'nightmarket.geojson' else {}, reviews)
                for feature in data['features']:
                    toilet = toilets.get((relative, feature.get('id')))
                    if toilet:
                        feature['properties']['Toilet'] = toilet
                counts['displayed'] = len(data['features'])
                counts['geometry_types'] = dict(Counter(f['geometry']['type'] for f in data['features']))
            resources[info['url']] = json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
            info.update(counts, error=None)
        except (OSError, UnicodeError, ValueError, RecursionError) as error:
            info.update(error=str(error), total=0, displayed=0, missing_geometry=0, invalid_geometry=0)
        if path.name.lower() not in DERIVED_EXIT_FILES:
            layers.append(info)
    resources['/layers.json'] = json.dumps({'layers': layers}, ensure_ascii=False).encode('utf-8')
    for endpoint, filename, key, limit in (
            ('/store-walks.json', 'station_convenience.csv', 'store_id', 1500),
            ('/restaurant-walks.json', 'station_restaurants.csv', 'restaurant_id', 1200)):
        try:
            stores = store_walks(walking_dir / filename, key, limit)
            source = 'RestaurantList.json' if key == 'restaurant_id' else 'convenience_stores.geojson'
            if source in access['places']:
                filtered = {}
                for place_id, route in access['places'][source].items():
                    origin = access['exits'][route['exit_id']]
                    nearest = {**origin, 'meters': route['meters']}
                    additional = [r for r in stores.get(place_id, []) if r['origin'].endswith(' 出口')
                                  and nearest['meters'] <= r['meters'] <= 1200 and r['origin'] != nearest['origin']]
                    filtered[place_id] = [nearest, *additional]
                stores = filtered
        except (OSError, ValueError, KeyError, TypeError, csv.Error):
            stores = {}
        resources[endpoint] = json.dumps(stores, ensure_ascii=False).encode('utf-8')
    walks = {'results': [], 'status': '步行資料尚未建立。'}
    walking_path = walking_dir / 'market_stations.json'
    if walking_path.exists():
        try:
            document = json.loads(walking_path.read_text(encoding='utf-8'))
            markets = json.loads(resources['/data/nightmarket.geojson'])['features']
            stations = json.loads(resources['/data/mrt_station.geojson'])['features']
            stations = [f for f in stations if f['geometry']['type'] == 'Point'
                        and (f['properties'].get('public_transport') == 'station'
                             or f['properties'].get('railway') == 'station')]
            market_ids = {m['id'] for m in markets}
            if (document['input_fingerprint'] == fingerprint(market_fingerprint_input + stations)
                    and document.get('max_duration_s') == MAX_WALK_SECONDS):
                walks = {**document, 'results': [row for row in document['results']
                         if row['market_id'] in market_ids and 0 <= row['duration_s'] <= MAX_WALK_SECONDS], 'status': ''}
            else:
                walks['status'] = '夜市、捷運站資料或步行條件已更新，請重新計算步行路徑。'
        except (OSError, ValueError, KeyError, TypeError):
            walks['status'] = '步行資料無法讀取，請重新計算。'
    resources['/night-market-walks.json'] = json.dumps(walks, ensure_ascii=False).encode('utf-8')
    return resources


class MapHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, resources, planner=None, recommender=None, **kwargs):
        self.resources = resources
        self.planner = planner
        self.recommender = recommender
        super().__init__(*args, **kwargs)

    def do_POST(self):
        if self.path != '/api/parse':
            self.send_error(404)
            return
        host = f'127.0.0.1:{self.server.server_port}'
        if (self.headers.get('Host') != host or self.headers.get('Origin') != 'http://' + host
                or self.headers.get_content_type() != 'application/json' or not iai_parser.enabled()):
            self.send_json({'error': '未開放模型解析'}, 403)
            return
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not self.planner or not 0 < size <= 4096:
                raise ValueError()
            text = json.loads(self.rfile.read(size))['text']
            changes = iai_parser.parse(text, self.planner.catalog()['stops'])
        except (ValueError, TypeError, IndexError, KeyError, OSError, http.client.HTTPException, RecursionError):
            self.send_json({'error':'模型解析未完成'}, 502)
            return
        self.send_json({'changes':changes})

    def do_GET(self):
        request = urlsplit(self.path)
        path = request.path
        if path == '/api/place-walk':
            from place_search import place_walk
            try:
                if not self.recommender or len(self.path)>1024:
                    raise QueryError('步行服務無法使用。')
                q = parse_qs(request.query, max_num_fields=2)
                self.send_json(place_walk(self.resources, self.recommender.router, q['file'][0], q['id'][0]))
            except (QueryError, OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError):
                self.send_json({'error':'未取得步行線形，僅顯示原步行索引及捷運資訊。'}, 400)
            return
        if path == '/api/places':
            from place_search import search
            try:
                if not self.planner or len(self.path) > 4096:
                    raise QueryError('捷運資料未就緒或條件過長。')
                params = parse_qs(request.query, keep_blank_values=True, max_num_fields=16)
                if any(len(v)!=1 for v in params.values()):
                    raise QueryError('查詢參數不得重複。')
                self.send_json(search(self.planner, self.resources, {k:v[0] for k,v in params.items()}))
            except (QueryError, ValueError, OverflowError) as error:
                self.send_json({'error': str(error)}, 400)
            return
        if path == '/api/itinerary':
            if self.recommender is None:
                self.send_json({'error': '推薦資料尚未成功載入。'}, 503)
                return
            try:
                if len(self.path) > 4096:
                    raise QueryError('查詢內容過長。')
                params = parse_qs(request.query, keep_blank_values=True, max_num_fields=12)
                if any(len(values) != 1 for values in params.values()):
                    raise QueryError('查詢參數不得重複。')
                result = self.recommender.recommend({key: values[0] for key, values in params.items()})
            except (QueryError, ValueError) as error:
                self.send_json({'error': str(error)}, 400)
            else:
                self.send_json(result)
            return
        if path == '/api/route':
            if self.planner is None:
                self.send_json({'error': '捷運 CSV 尚未成功載入，請檢查查詢區的資料訊息。'}, 503)
                return
            try:
                if len(self.path) > 2048:
                    raise QueryError('查詢內容過長。')
                params = parse_qs(request.query, keep_blank_values=True, max_num_fields=10)
                if any(len(values) != 1 for values in params.values()):
                    raise QueryError('查詢參數不得重複。')
                values = {key: rows[0] for key, rows in params.items()}
                if values.get('holiday', '0') not in ('0', '1'):
                    raise QueryError('假日設定無效。')
                result = self.planner.query(values.get('origin', ''), values.get('destination', ''),
                                            values.get('departure_at', ''), values.get('holiday') == '1',
                                            fare_mode=values.get('fare_mode', 'full_fare'))
            except (QueryError, ValueError) as error:
                self.send_json({'error': str(error)}, 400)
            else:
                self.send_json(result)
            return
        if path in ('/', '/map.html'):
            content, mime = (ROOT / 'map.html').read_bytes(), 'text/html; charset=utf-8'
        elif path == '/route_query.js':
            content, mime = (ROOT / 'route_query.js').read_bytes(), 'text/javascript; charset=utf-8'
        elif path == '/search.js':
            content, mime = (ROOT / 'search.js').read_bytes(), 'text/javascript; charset=utf-8'
        elif path == '/itinerary_query.js':
            content, mime = (ROOT / 'itinerary_query.js').read_bytes(), 'text/javascript; charset=utf-8'
        elif path in self.resources:
            content, mime = self.resources[path], 'application/json; charset=utf-8'
        else:
            self.send_error(404)
            return
        self.send_content(content, mime)

    def send_json(self, value, status=200):
        self.send_content(json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8'),
                          'application/json; charset=utf-8', status)

    def send_content(self, content, mime, status=200):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_args):
        pass


def make_server(port=8765, data_dir=ROOT / 'data', csv_dir=ROOT / 'mrt_excel'):
    resources = build_resources(data_dir)
    planner = None
    try:
        planner = RoutePlanner(csv_dir)
        catalog = planner.catalog()
        catalog['iai_enabled'] = iai_parser.enabled()
    except (OSError, ValueError, KeyError) as error:
        catalog = {'error': f'捷運 CSV 讀取失敗：{error}'}
    resources['/api/stations'] = json.dumps(catalog, ensure_ascii=False).encode('utf-8')
    recommender = None
    try:
        if planner is not None:
            recommender = ItineraryPlanner(planner, resources)
        recommendation_catalog = recommender.catalog() if recommender else {'error': '捷運 CSV 尚未成功載入。'}
    except (OSError, ValueError, KeyError) as error:
        recommendation_catalog = {'error': f'推薦資料讀取失敗：{error}'}
    resources['/api/itinerary-options'] = json.dumps(recommendation_catalog, ensure_ascii=False).encode('utf-8')
    return ThreadingHTTPServer(('127.0.0.1', port),
                              partial(MapHandler, resources=resources, planner=planner, recommender=recommender))


def main(argv=None):
    parser = argparse.ArgumentParser(description='顯示捷運及出口步行 1,200 公尺內的十類地點。')
    parser.add_argument('--port', type=int, default=8765, help='本機連接埠（預設 8765；0 為自動選擇）')
    parser.add_argument('--no-browser', action='store_true', help='只啟動服務，不自動開啟瀏覽器')
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error('--port 須介於 0 與 65535。')
    try:
        server = make_server(args.port)
    except (OSError, ValueError) as error:
        print(f'無法啟動地圖：{error}；若連接埠被占用，可加上 --port 0。')
        return 1
    url = f'http://127.0.0.1:{server.server_port}/'
    print(f'捷運資料地圖：{url}', flush=True)
    print('地圖資料來自 data/ 整合清單，捷運查詢來自 mrt_excel/；更新地點後請重建步行索引，再重新啟動。', flush=True)
    print('保持此終端機開啟；按 Ctrl+C 結束。地圖元件與街道底圖需要網路連線。', flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('地圖服務已關閉。')
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
