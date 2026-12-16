"""單點搜尋使用與地圖相同的出口步行索引。"""
from datetime import datetime, timedelta
import json
from itinerary_planner import opening_status
from route_planner import QueryError

KINDS = {
    'AttractionList_with_fee_and_hours.json': '景點', 'HotelList.json': '住宿',
    'mall_areas.geojson': '大型商場', 'shopping_districts.geojson': '商圈',
    'old_streets.geojson': '老街', 'underground_malls.geojson': '地下街',
    'nightmarket.geojson': '夜市', 'convenience_stores.geojson': '便利商店',
    'fuel_stations.geojson': '加油站', 'RestaurantList.json': '圈外餐飲',
}


def features(resources, file):
    return json.loads(resources.get('/data/' + file, b'{"features":[]}'))['features']


def preference_score(kind, preferred, meters, limit, weight):
    """滿分 100。步行效用依使用者上限正規化，候選集改變時分數仍可比較。"""
    return weight * (kind == preferred) + (100 - weight) * (1 - meters / limit)


def search(planner, resources, q):
    def integer(key, low, high):
        raw = q.get(key, '')
        if not raw.isdecimal() or not low <= int(raw) <= high:
            raise QueryError('請核對時間、距離和預算。')
        return int(raw)

    stay = integer('stay', 1, 720) * 60
    exit_s = integer('exit_min', 0, 30) * 60
    limit = integer('walk', 1, 1200)
    budget = integer('budget_min', 30, 720) * 60
    cost = integer('cost', 0, 999999) if q.get('cost') else None
    holiday = bool(integer('holiday', 0, 1))
    if q.get('back') != '不用返回' or q.get('kind') not in ['不限', '找廁所', *KINDS.values()]:
        raise QueryError('目前僅支援單程與已有資料的分類。')
    preferred = q.get('preferred', '')
    if preferred and (preferred not in KINDS.values() or q['kind'] != '不限'):
        raise QueryError('跨分類偏好須搭配不限類別。')
    weight = integer('weight', 0, 100) if preferred else 0
    origin = q.get('origin', '')
    route = planner.query(origin, q.get('destination') or origin, q.get('departure_at'), holiday, 'stored_value')
    if route['status'] != 'ok':
        raise QueryError('目前時刻表無法確認抵達時間，請調整出發時間。')
    fare = route['fare']['total_twd']
    result = {'route': route, 'items': []}
    if cost is not None and fare is not None and fare > cost:
        return result
    at_exit = datetime.fromisoformat(route['arrival_at']) + timedelta(seconds=exit_s)
    keyword = q.get('keyword', '').casefold().replace('臺', '台')
    restroom = q['kind'] == '找廁所'
    for file, kind in KINDS.items():
        if restroom:
            if kind not in ('大型商場', '便利商店', '加油站'):
                continue
        elif q['kind'] not in ('不限', kind):
            continue
        for f in features(resources, file):
            p = f['properties']
            toilet = p.get('Toilet', {})
            status = toilet.get('status')
            if restroom and status != '有':
                continue
            a = p.get('MapAccess')
            if not a or route['destination']['id'] not in a['codes'] or a['meters'] > limit:
                continue
            if kind == '圈外餐飲' and set(p.get('VenueTypes', [])) - {'districts'}:
                continue
            name = p.get('name') or p.get('RestaurantName') or p.get('AttractionName') or p.get('HotelName')
            category = p.get('Category', '')
            tags = [name, category, p.get('HotelType'), p.get('RestaurantType'), p.get('Cuisine'), p.get('brand')]
            if category.startswith('historic='):
                tags.append('歷史文化')
            if not name or keyword not in ' '.join(filter(None, tags)).casefold().replace('臺', '台'):
                continue
            walk_s = round(a['meters'])
            total = route['total_s'] + exit_s + walk_s + stay
            if total > budget:
                continue
            arrival = at_exit + timedelta(seconds=walk_s)
            hours = p.get('opening_hours') or p.get('ServiceTimeInfo') or ''
            state = opening_status(hours, arrival, stay, holiday or arrival.date()!=at_exit.date())
            if state == 'closed_per_data':
                continue
            point = a.get('target') or p.get('marker') or f['geometry']['coordinates']
            pending = state == 'unknown' or (cost is not None and fare is None)
            result['items'].append(dict(toilet=toilet, id=f['id'], file=file, kind=kind, name=name, xy=point,
                access=a, total=total, pending=pending, hours=hours, hours_status=state,
                score=preference_score(kind, preferred, a['meters'], limit, weight)
                      if preferred and not pending else None,
                arrival=arrival.isoformat(timespec='seconds'), walk_s=walk_s))
    return result


def place_walk(resources, router, file, key):
    if file not in KINDS:
        raise QueryError('未知分類。')
    place = next((f for f in features(resources, file) if f.get('id') == key), None)
    if not place:
        raise QueryError('找不到指定地點。')
    a = place['properties']['MapAccess']
    source, code = a['exit_id'].split(':', 1)
    origin = next((f for f in features(resources, source)
                   if (f.get('id') or f['properties'].get('ExitID')) == code), None)
    if not origin:
        raise QueryError('缺少出口座標。')
    point = a.get('target') or place['properties'].get('marker') or place['geometry']['coordinates']
    target = {**place, 'geometry': {'type':'Point', 'coordinates':point}}
    walk = router.route(origin, target)
    return {'geometry':walk['geometry'], 'meters':walk['distance_m'], 'exit':origin['geometry']['coordinates']}

