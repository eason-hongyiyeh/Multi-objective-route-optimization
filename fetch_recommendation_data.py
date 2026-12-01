"""下載 OSM 餐廳及景點候選至 imports/，再執行 merge_recommendation_data.py 整合到地圖。"""
import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
ENDPOINT = 'https://overpass-api.de/api/interpreter'
MAX_RESPONSE_BYTES = 25 * 1024 * 1024
RETRY_DELAYS = (30, 60, 60)
WRITE_RETRY_DELAYS = (0.2, 0.5, 1, 2, 4)
FOOD = {'restaurant', 'fast_food', 'food_court'}
TOURISM = {'attraction', 'museum', 'gallery', 'viewpoint', 'zoo', 'theme_park', 'aquarium'}
HISTORIC = {'monument', 'memorial', 'ruins', 'archaeological_site', 'castle', 'building'}
ISSUE_NAMES = {
    'missing_name': '缺名稱',
    'missing_opening_hours': '缺營業／開放時間',
    'representative_coordinate': '座標為物件外框中心，非已確認入口',
    'representative_point_outside_radius': '代表點在搜尋半徑外，需核對物件範圍',
    'possible_duplicate': '疑似與其他 OSM 點重複',
    'existing_project_record': '與專案現有資料 ID 相同',
    'possible_existing_project_record': '疑似與專案現有資料重複',
}


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def valid_coordinate(lat, lon):
    return (all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                for v in (lat, lon)) and -90 <= lat <= 90 and -180 <= lon <= 180)


def distance_m(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    value = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 6371008.8 * 2 * math.asin(min(1, math.sqrt(value)))


def default_center():
    with (ROOT / 'mrt_excel' / 'stops.csv').open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            if row['stop_id'] == 'BL12':
                return float(row['lat']), float(row['lon'])
    raise ValueError('stops.csv 找不到 BL12；請用 --lat 與 --lon 指定搜尋中心。')


def make_query(lat, lon, radius):
    return make_batch_query([(lat, lon)], radius)


def make_batch_query(centers, radius):
    rows = ['[out:json][timeout:40];', '(']
    for lat, lon in centers:
        around = f'(around:{radius},{lat:.7f},{lon:.7f})'
        rows.extend([
            f'  nwr["amenity"~"^({"|".join(sorted(FOOD))})$"]{around};',
            f'  nwr["tourism"~"^({"|".join(sorted(TOURISM))})$"]{around};',
            f'  nwr["leisure"~"^(park|garden)$"]{around};',
            f'  nwr["historic"~"^({"|".join(sorted(HISTORIC))})$"]{around};',
            f'  nwr["amenity"="place_of_worship"]["religion"~"^(buddhist|taoist|chinese_folk)$"]{around};',
        ])
    return '\n'.join([*rows, ');', 'out body center qt;'])


def make_bounded_query(centers, radius):
    # 先取涵蓋所有搜尋圓的外框，合併後再以每站半徑檢查代表座標。
    margin = radius / 110000 + 0.00001
    south = max(-90, min(p[0] for p in centers)-margin)
    north = min(90, max(p[0] for p in centers)+margin)
    longitude_margin = margin / max(0.01, math.cos(math.radians(max(abs(south), abs(north)))))
    west = max(-180, min(p[1] for p in centers)-longitude_margin)
    east = min(180, max(p[1] for p in centers)+longitude_margin)
    bbox = f'({south:.7f},{west:.7f},{north:.7f},{east:.7f})'
    return re.sub(r'\(around:[^)]+\)', bbox, make_query(*centers[0], radius))


def write_json(path, document):
    path = Path(path)
    content = json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False)+'\n'
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n',
                                     dir=path.parent, prefix=path.name+'.', suffix='.tmp',
                                     delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    for attempt in range(len(WRITE_RETRY_DELAYS)+1):
        try:
            temporary.replace(path)
            return
        except PermissionError as error:
            if attempt == len(WRITE_RETRY_DELAYS):
                raise RuntimeError(
                    f'無法更新 {path}：檔案可能被占用或沒有寫入權限。'
                    f'已重試 {len(WRITE_RETRY_DELAYS)} 次，原檔未替換；新內容保留在 {temporary}。'
                    '請關閉占用檔案的程式，確認只有一個下載程序後再用 --resume 接續。'
                ) from error
            delay = WRITE_RETRY_DELAYS[attempt]
            print(f'暫時無法更新 {path.name}；等待 {delay} 秒後重試寫入'
                  f'（{attempt+1}/{len(WRITE_RETRY_DELAYS)}）。', flush=True)
            time.sleep(delay)


def station_batches(stations, batch_size=1):
    remaining = sorted({(s['lat'], s['lon']) for s in stations})
    batches = []
    while remaining:
        anchor = remaining.pop(0)
        nearest = sorted(remaining, key=lambda p: (distance_m(anchor, p), p))[:batch_size-1]
        batch = [anchor, *nearest]
        remaining = [p for p in remaining if p not in nearest]
        batches.append(batch)
    return batches


def prepare_progress(stations, radius, endpoint, stops_sha256, previous=None):
    """把舊版六站一批的成功紀錄，對應到新版逐一中心的工作清單。"""
    centers = station_batches(stations)
    plan = {'stations': stations, 'radius_m': radius, 'endpoint': endpoint,
            'queries': [make_batch_query(batch, radius) for batch in centers],
            'stops_sha256': stops_sha256}
    signature = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    if previous is None:
        return {'format_version': 2, 'signature': signature,
                'started_at': datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
                'status': 'downloading', 'plan': plan, 'batches': {}}
    manifest = json.loads(json.dumps(previous))
    old_plan = manifest.get('plan', {})
    comparable = lambda value: {k: v for k, v in value.items() if k != 'endpoint'}
    if manifest.get('format_version') == 2:
        expected = plan
    elif manifest.get('format_version') is None:
        expected = {**plan, 'queries': [make_batch_query(batch, radius)
                                       for batch in station_batches(stations, 6)]}
    else:
        raise ValueError('無法識別此下載進度版本。')
    if comparable(old_plan) != comparable(expected):
        raise ValueError('站點、半徑或查詢條件與原下載不同，不能混用進度。')
    if manifest.get('format_version') is None:
        legacy = manifest['batches']
        sources = {}
        for index, batch in enumerate(station_batches(stations, 6), 1):
            item = legacy.get(str(index), {})
            if item.get('status') != 'complete':
                continue
            for center in batch:
                sources[center] = {**item, 'cache_file': f'batches/{index:03d}.json',
                                   'legacy_batch': index,
                                   'endpoint': item.get('endpoint', old_plan.get('endpoint'))}
        manifest.update(legacy_plan=old_plan, legacy_batches=legacy,
                        batches={str(i): sources[batch[0]] for i, batch in enumerate(centers, 1)
                                 if batch[0] in sources})
    for item in manifest['batches'].values():
        item.setdefault('endpoint', old_plan.get('endpoint'))
    manifest.update(format_version=2, plan=plan, signature=signature, status='downloading')
    return manifest


def cached_response(folder, item):
    path = (folder / item['cache_file']).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise ValueError('快取路徑超出下載資料夾。')
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != item.get('sha256'):
        raise ValueError('快取內容與下載紀錄不符。')
    document = json.loads(content)
    validate_response(document)
    return document


def fetch_all_stations(args):
    path = ROOT / 'mrt_excel' / 'stops.csv'
    with path.open(encoding='utf-8-sig', newline='') as handle:
        stations = [{'stop_id': r['stop_id'], 'name': r['stop_name'], 'line_id': r['line_id'],
                     'lat': float(r['lat']), 'lon': float(r['lon'])} for r in csv.DictReader(handle)]
    if (not stations or len({s['stop_id'] for s in stations}) != len(stations)
            or any(not valid_coordinate(s['lat'], s['lon']) for s in stations)):
        raise ValueError('stops.csv 站碼重複或座標無效，未開始下載。')
    batches = station_batches(stations)
    stops_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    if args.resume:
        folder = args.resume.resolve()
        if folder.parent != (ROOT / 'imports').resolve() or not folder.name.startswith('taipei_places_'):
            raise ValueError('--resume 必須指定本專案 imports/ 內的 taipei_places_* 資料夾。')
        if any((folder / name).exists() for name in ('RestaurantCandidates.json', 'AttractionCandidates.json')):
            raise ValueError('此批已有候選輸出；請重新執行 --all-stations 建立新批次，避免覆寫。')
        manifest = prepare_progress(stations, args.radius, args.endpoint, stops_sha256,
                                    read_json(folder / 'download_progress.json'))
    else:
        now = datetime.now(timezone(timedelta(hours=8)))
        folder = ROOT / 'imports' / ('taipei_places_' + now.strftime('%Y%m%d_%H%M%S_%f'))
        folder.mkdir(parents=True, exist_ok=False)
        manifest = prepare_progress(stations, args.radius, args.endpoint, stops_sha256)
    cache = folder / 'centers'
    cache.mkdir(exist_ok=True)
    write_json(folder / 'download_progress.json', manifest)
    print(f'全部 {len(stations)} 個站碼、{len(batches)} 個不同座標；每次查詢 1 個中心。', flush=True)
    print(f'進度資料夾：{folder}', flush=True)
    sources, failed = {}, []
    try:
        for index, batch in enumerate(batches, 1):
            key = str(index)
            nearby_stations = [s for s in stations if (s['lat'], s['lon']) == batch[0]]
            label = '／'.join(f"{s['stop_id']} {s['name']}" for s in nearby_stations)
            previous = manifest['batches'].get(key, {})
            document, downloaded = None, False
            if previous.get('status') == 'complete':
                try:
                    source = previous['cache_file']
                    document = sources[source][0] if source in sources else cached_response(folder, previous)
                    sources[source] = (document, previous)
                    print(f'[{index}/{len(batches)}] {label}：沿用已成功資料。', flush=True)
                except (OSError, ValueError, KeyError) as error:
                    print(f'[{index}/{len(batches)}] {label}：舊快取無法驗證，重新查詢（{error}）。', flush=True)
            if document is None:
                print(f'[{index}/{len(batches)}] {label}：查詢 1 個中心…', flush=True)
                request_query = make_bounded_query(batch, args.radius)
                try:
                    document = download(request_query, args.endpoint, args.windows_https)
                except (OSError, ValueError, RuntimeError) as error:
                    item = {'status': 'failed', 'error': str(error), 'endpoint': args.endpoint,
                            'station_codes': [s['stop_id'] for s in nearby_stations]}
                    manifest['batches'][key] = item
                    failed.extend({**s, 'error': str(error)} for s in nearby_stations)
                    manifest['failed_stations'] = failed
                    write_json(folder / 'download_progress.json', manifest)
                    print(f'[{index}/{len(batches)}] {label}：未完成，記錄後繼續下一站（{error}）。', flush=True)
                    continue
                saved = cache / f'{index:03d}.json'
                write_json(saved, document)
                manifest['batches'][key] = {
                    'status': 'complete', 'count': len(document['elements']),
                    'cache_file': saved.relative_to(folder).as_posix(),
                    'station_codes': [s['stop_id'] for s in nearby_stations],
                    'request_query': request_query,
                    'endpoint': args.endpoint,
                    'fetched_at': datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
                    'sha256': hashlib.sha256(saved.read_bytes()).hexdigest(),
                    'osm_base_timestamp': document.get('osm3s', {}).get('timestamp_osm_base'),
                }
                sources[saved.relative_to(folder).as_posix()] = (document, manifest['batches'][key])
                downloaded = True
                print(f'[{index}/{len(batches)}] {label}：完成，原始物件 {len(document["elements"])} 筆。', flush=True)
            if downloaded:
                manifest['failed_stations'] = failed
                write_json(folder / 'download_progress.json', manifest)
                if index < len(batches):
                    time.sleep(2)
    except KeyboardInterrupt:
        manifest['status'] = 'interrupted'
        write_json(folder / 'download_progress.json', manifest)
        raise RuntimeError(f'下載已中斷，成功資料已保留。可用 --all-stations --resume "{folder}" 接續。') from None
    if failed:
        manifest['status'] = 'incomplete'
        write_json(folder / 'download_progress.json', manifest)
        remaining = len(batches)-sum(b.get('status') == 'complete' for b in manifest['batches'].values())
        print('未完成站碼清單：', flush=True)
        for station in failed:
            print(f"  {station['stop_id']} {station['name']}：{station['error']}", flush=True)
        transport = ' --windows-https' if args.windows_https else ''
        raise RuntimeError(f'{remaining} 個中心（{len(failed)} 個站碼）尚未成功，未發布候選檔。接續指令：python fetch_recommendation_data.py --all-stations --radius {args.radius} --endpoint {args.endpoint}{transport} --resume "{folder}"')
    elements, timestamps, total_elements = {}, [], 0
    ordered_sources = sorted(sources.values(), key=lambda item: item[0].get('osm3s', {}).get('timestamp_osm_base') or '')
    for document, _info in ordered_sources:
        total_elements += len(document['elements'])
        stamp = document.get('osm3s', {}).get('timestamp_osm_base')
        if stamp:
            timestamps.append(stamp)
        for element in document['elements']:
            elements[(element.get('type'), element.get('id'))] = element
    merged = {'version': 0.6, 'generator': 'MrtRouteCandidateImport all-station merge',
              'osm3s': {'timestamp_osm_base': min(timestamps) if timestamps else None},
              'elements': list(elements.values())}
    details = {'station_count': len(stations), 'center_count': sum(map(len, batches)),
               'batch_count': len(batches), 'successful_batches': len(batches),
               'overlap_duplicates_removed': total_elements-len(elements),
               'osm_base_timestamp_range': [min(timestamps), max(timestamps)] if timestamps else [],
               'endpoints': sorted({info['endpoint'] for _doc, info in sources.values() if info.get('endpoint')}),
               'raw_response_count': len(sources),
               'reused_legacy_batches': len({info['legacy_batch'] for _doc, info in sources.values() if 'legacy_batch' in info}),
               'stations': stations}
    return merged, folder, details, manifest


def validate_response(document):
    if not isinstance(document, dict) or not isinstance(document.get('elements'), list):
        raise ValueError('Overpass 回傳格式錯誤：缺少 elements 陣列。')
    if document.get('remark'):
        raise ValueError(f'Overpass 未完整完成查詢，未輸出部分結果：{document["remark"]}')
    if any(not isinstance(element, dict) for element in document['elements']):
        raise ValueError('Overpass 原始物件格式錯誤。')


def windows_https_download(query, endpoint):
    """Python 憑證鏈無法驗證時，使用 Windows 正常 HTTPS 驗證；不關閉憑證檢查。"""
    with tempfile.TemporaryDirectory(prefix='mrt-overpass-') as directory:
        request_file = Path(directory) / 'request.txt'
        response_file = Path(directory) / 'response.json'
        request_file.write_text(urlencode({'data': query}), encoding='utf-8')
        env = {**os.environ, 'MRT_IMPORT_ENDPOINT': endpoint,
               'MRT_IMPORT_REQUEST': str(request_file), 'MRT_IMPORT_RESPONSE': str(response_file)}
        script = '''$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
try {
    $body = [System.IO.File]::ReadAllText($env:MRT_IMPORT_REQUEST, [System.Text.Encoding]::UTF8)
    Invoke-WebRequest -UseBasicParsing -Uri $env:MRT_IMPORT_ENDPOINT -Method Post -Body $body -ContentType 'application/x-www-form-urlencoded; charset=utf-8' -UserAgent 'MrtRouteCandidateImport/1.0 (local educational data preparation)' -TimeoutSec 55 -OutFile $env:MRT_IMPORT_RESPONSE
} catch {
    $status = 0
    $retryAfter = ''
    if ($null -ne $_.Exception.Response) {
        $status = [int]$_.Exception.Response.StatusCode
        $retryAfter = [string]$_.Exception.Response.Headers['Retry-After']
    }
    $errorInfo = @{ message = $_.Exception.Message; status = $status; retry_after = $retryAfter }
    [Console]::Error.WriteLine(($errorInfo | ConvertTo-Json -Compress))
    exit 1
}'''
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                                env=env, capture_output=True, timeout=60,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode or not response_file.is_file():
            message = result.stderr.decode('utf-8', errors='replace').strip()
            try:
                details = json.loads(message)
            except ValueError:
                details = {}
            if not isinstance(details, dict):
                details = {}
            code = details.get('status')
            message = str(details.get('message') or message or '未收到回應檔')[:500]
            if isinstance(code, int) and code > 0:
                raise HTTPError(endpoint, code, message, {'Retry-After': str(details.get('retry_after') or '')}, None)
            raise URLError('Windows HTTPS 下載失敗：'+message)
        if response_file.stat().st_size > MAX_RESPONSE_BYTES:
            raise ValueError('回傳超過 25 MB，請縮小 --radius。')
        return response_file.read_bytes()


def download_once(query, endpoint, windows_https=False):
    if windows_https:
        raw = windows_https_download(query, endpoint)
    else:
        request = Request(endpoint, data=urlencode({'data': query}).encode(), headers={
            'User-Agent': 'MrtRouteCandidateImport/1.0 (local educational data preparation)',
            'Content-Type': 'application/x-www-form-urlencoded; charset=utf-8',
            'Accept': 'application/json',
        })
        try:
            with urlopen(request, timeout=55) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except URLError as error:
            if os.name != 'nt' or not isinstance(error.reason, ssl.SSLCertVerificationError):
                raise
            print('Python 憑證鏈驗證失敗，改由 Windows HTTPS 驗證下載。', flush=True)
            raw = windows_https_download(query, endpoint)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError('回傳超過 25 MB，請縮小 --radius。')
    document = json.loads(raw)
    validate_response(document)
    return document


def retry_after_seconds(error):
    if not isinstance(error, HTTPError):
        return 0
    value = str((error.headers or {}).get('Retry-After', '')).strip()
    if value.isdigit():
        return int(value)
    try:
        retry_at = parsedate_to_datetime(value)
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        return max(0, math.ceil((retry_at-datetime.now(timezone.utc)).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        return 0


def download(query, endpoint, windows_https=False):
    for attempt in range(len(RETRY_DELAYS)+1):
        try:
            return download_once(query, endpoint, windows_https)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            description = (f'HTTP {error.code}' if isinstance(error, HTTPError)
                           else '下載逾時' if isinstance(error, (TimeoutError, subprocess.TimeoutExpired))
                           else str(error))
            retryable = (not isinstance(error, HTTPError)
                         or error.code in (406, 408, 429) or 500 <= error.code < 600)
            if not retryable or attempt == len(RETRY_DELAYS):
                raise RuntimeError(f'下載失敗（已嘗試 {attempt+1} 次）：{description}') from error
            delay = max(RETRY_DELAYS[attempt], retry_after_seconds(error))
            print(f'{description}；等待 {delay} 秒後重試（{attempt+1}/{len(RETRY_DELAYS)}）。', flush=True)
            time.sleep(delay)


def category(tags):
    if tags.get('amenity') in FOOD:
        return 'restaurant', f'amenity={tags["amenity"]}'
    if tags.get('tourism') in TOURISM:
        return 'attraction', f'tourism={tags["tourism"]}'
    if tags.get('leisure') in ('park', 'garden'):
        return 'attraction', f'leisure={tags["leisure"]}'
    if tags.get('historic') in HISTORIC:
        return 'attraction', f'historic={tags["historic"]}'
    if tags.get('amenity') == 'place_of_worship' and tags.get('religion') in ('buddhist', 'taoist', 'chinese_folk'):
        return 'attraction', 'amenity=place_of_worship'
    return None, None


def normalize_name(value):
    return re.sub(r'\s+', '', str(value).replace('臺', '台')).casefold()


def existing_records():
    result = {}
    for kind, filename, array, prefix in [
        ('restaurant', 'RestaurantList.json', 'Restaurants', 'Restaurant'),
        ('attraction', 'AttractionList_with_fee_and_hours.json', 'Attractions', 'Attraction'),
    ]:
        path = ROOT / 'data' / filename
        if not path.exists():
            result[kind] = []
            continue
        document = read_json(path)
        if not isinstance(document, dict) or not isinstance(document.get(array), list):
            raise ValueError(f'{path.name} 格式錯誤，無法核對既有資料。')
        result[kind] = [(r.get(prefix+'ID'), normalize_name(r.get(prefix+'Name', '')),
                         r.get('PositionLat'), r.get('PositionLon'))
                        for r in document[array] if isinstance(r, dict)]
    return result


def convert(document, lat, lon, radius, existing, centers=None):
    validate_response(document)
    groups = {'restaurant': [], 'attraction': []}
    removed, seen = [], set()
    for element in document['elements']:
        if not isinstance(element, dict):
            removed.append({'reason': 'invalid_element'}); continue
        kind, number = element.get('type'), element.get('id')
        if kind not in ('node', 'way', 'relation') or type(number) is not int or number <= 0:
            removed.append({'reason': 'invalid_osm_id'}); continue
        osm_id = f'{kind}/{number}'
        if osm_id in seen:
            removed.append({'osm_id': osm_id, 'reason': 'duplicate_osm_id'}); continue
        seen.add(osm_id)
        tags = element.get('tags') or {}
        if not isinstance(tags, dict):
            removed.append({'osm_id': osm_id, 'reason': 'invalid_tags'}); continue
        point = element if kind == 'node' else element.get('center')
        if not isinstance(point, dict) or not valid_coordinate(point.get('lat'), point.get('lon')):
            removed.append({'osm_id': osm_id, 'reason': 'invalid_coordinates'}); continue
        if (tags.get('access') in ('private', 'no')
                or any(tags.get(k) == 'yes' for k in ('disused', 'abandoned', 'demolished', 'construction'))):
            removed.append({'osm_id': osm_id, 'reason': 'restricted_or_inactive'}); continue
        group, subtype = category(tags)
        if group is None:
            removed.append({'osm_id': osm_id, 'reason': 'outside_selected_categories'}); continue
        prefix = 'Restaurant' if group == 'restaurant' else 'Attraction'
        record_id = f'{prefix}_OSM_{kind}_{number}'
        name = next((tags.get(k).strip() for k in ('name:zh-Hant', 'name:zh', 'name', 'name:en')
                     if isinstance(tags.get(k), str) and tags[k].strip()), '')
        hours = str(tags.get('opening_hours') or '').strip()
        issues = []
        if not name: issues.append('missing_name')
        if not hours: issues.append('missing_opening_hours')
        if kind != 'node': issues.append('representative_coordinate')
        radial = min(distance_m(center, (point['lat'], point['lon'])) for center in (centers or [(lat, lon)]))
        if centers and radial > radius:
            removed.append({'osm_id': osm_id, 'reason': 'representative_point_outside_all_station_radii'})
            continue
        if radial > radius + 5: issues.append('representative_point_outside_radius')
        matches = []
        for old_id, old_name, old_lat, old_lon in existing.get(group, []):
            if old_id == record_id:
                matches.append(old_id)
                if 'existing_project_record' not in issues: issues.append('existing_project_record')
            elif name and old_name == normalize_name(name) and valid_coordinate(old_lat, old_lon):
                if distance_m((old_lat, old_lon), (point['lat'], point['lon'])) <= 75:
                    matches.append(old_id)
                    if 'possible_existing_project_record' not in issues: issues.append('possible_existing_project_record')
        record = {prefix+'ID': record_id, prefix+'Name': name,
                  'PositionLat': point['lat'], 'PositionLon': point['lon'],
                  'Category': subtype, 'ServiceTimeInfo': hours,
                  'CoordinateType': 'osm_node' if kind == 'node' else 'osm_bbox_center',
                  'SourceURL': f'https://www.openstreetmap.org/{osm_id}', 'DataIssues': issues}
        if group == 'restaurant': record['Cuisine'] = str(tags.get('cuisine') or '')
        if matches: record['ExistingRecordIDs'] = matches
        groups[group].append(record)
    for group, records in groups.items():
        prefix = 'Restaurant' if group == 'restaurant' else 'Attraction'
        buckets = {}
        for record in records:
            name = normalize_name(record[prefix+'Name'])
            if name: buckets.setdefault(name, []).append(record)
        for bucket in buckets.values():
            for index, record in enumerate(bucket):
                for other in bucket[index+1:]:
                    if distance_m((record['PositionLat'], record['PositionLon']),
                                  (other['PositionLat'], other['PositionLon'])) <= 25:
                        for a, b in ((record, other), (other, record)):
                            if 'possible_duplicate' not in a['DataIssues']: a['DataIssues'].append('possible_duplicate')
                            a.setdefault('PossibleDuplicateIDs', []).append(b[prefix+'ID'])
        records.sort(key=lambda r: (r[prefix+'Name'], r[prefix+'ID']))
    return groups, removed


def clean_candidates(groups, document, existing):
    tags_by_id = {f"{e.get('type')}/{e.get('id')}": e.get('tags', {})
                  for e in document.get('elements', []) if isinstance(e, dict)}
    def tags(record):
        return tags_by_id.get('/'.join(record.get('SourceURL', '').split('/')[-2:]), {})
    def conflict(a, b):
        fields = ('branch', 'level', 'addr:street', 'addr:housenumber', 'addr:unit')
        return any(a.get(k) and b.get(k) and normalize_name(a[k]) != normalize_name(b[k]) for k in fields)
    removed, stats = [], {}
    for kind, records in groups.items():
        prefix = 'Restaurant' if kind == 'restaurant' else 'Attraction'
        id_field, name_field = prefix + 'ID', prefix + 'Name'
        existing_ids = {r[0] for r in existing.get(kind, [])}
        kept, seen, buckets = [], set(), {}
        counts = Counter()
        ordered = sorted(records, key=lambda r: (
            -bool(r.get('ServiceTimeInfo')), -len(tags(r)), str(r.get(id_field, ''))))
        for record in ordered:
            reason, duplicate = None, None
            if not str(record.get(name_field) or '').strip():
                reason = 'missing_name'
            elif not valid_coordinate(record.get('PositionLat'), record.get('PositionLon')):
                reason = 'invalid_coordinates'
            elif record.get(id_field) in existing_ids:
                reason = 'duplicate_existing_id'
            elif record.get(id_field) in seen:
                reason = 'duplicate_id'
            else:
                for old in buckets.get(normalize_name(record[name_field]), []):
                    if (normalize_name(old[name_field]) == normalize_name(record[name_field])
                            and old.get('Category') == record.get('Category')
                            and distance_m((old['PositionLat'], old['PositionLon']),
                                           (record['PositionLat'], record['PositionLon'])) <= 25
                            and not conflict(tags(old), tags(record))):
                        duplicate, reason = old[id_field], 'duplicate_nearby_name'
                        break
            if reason:
                counts[reason] += 1
                removed.append({'id': record.get(id_field), 'name': record.get(name_field),
                                'reason': reason, 'kept_id': duplicate})
            else:
                kept.append(record)
                buckets.setdefault(normalize_name(record[name_field]), []).append(record)
                seen.add(record.get(id_field))
        kept_ids = {r[id_field] for r in kept}
        for record in kept:
            duplicates = [key for key in record.get('PossibleDuplicateIDs', []) if key in kept_ids]
            if duplicates:
                record['PossibleDuplicateIDs'] = duplicates
            else:
                record.pop('PossibleDuplicateIDs', None)
                record['DataIssues'] = [v for v in record.get('DataIssues', []) if v != 'possible_duplicate']
        groups[kind] = sorted(kept, key=lambda r: (r[name_field], r[id_field]))
        stats[kind] = {'before': len(records), 'after': len(kept), 'removed': dict(counts)}
    return groups, {'statistics': stats, 'removed_records': removed,
                    'rule': '移除缺名稱、無效座標、相同 ID；同類同名且 25 公尺內、分店／樓層／街道／門牌無衝突時保留一筆。地址衝突者保留供核對。'}


def clean_latest():
    for folder in sorted((ROOT / 'imports').glob('taipei_places_*'), reverse=True):
        filenames = {'restaurant': ('RestaurantCandidates.json', 'Restaurants'),
                     'attraction': ('AttractionCandidates.json', 'Attractions')}
        if not all((folder / name).is_file() for name, _ in filenames.values()):
            continue
        documents = {kind: read_json(folder / name) for kind, (name, _) in filenames.items()}
        groups = {kind: documents[kind][array] for kind, (_, array) in filenames.items()}
        groups, cleaning = clean_candidates(groups, read_json(folder / 'overpass_raw.json'), existing_records())
        cleaning['cleaned_at'] = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
        for kind, (name, array) in filenames.items():
            documents[kind][array] = groups[kind]
            documents[kind]['cleaned_at'] = cleaning['cleaned_at']
            (folder / name).write_text(json.dumps(documents[kind], ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
        report = read_json(folder / 'fetch_report.json')
        report.setdefault('download_excluded_count', report['excluded_count'])
        report.setdefault('cleaning_history', []).append(cleaning)
        report['excluded_count'] = report['download_excluded_count'] + sum(len(item['removed_records']) for item in report['cleaning_history'])
        report['current_record_count'] = sum(len(records) for records in groups.values())
        for kind, records in groups.items():
            issues = Counter(issue for r in records for issue in r.get('DataIssues', []))
            report['summary'][kind] = {'count': len(records), 'issue_counts': {key: issues[key] for key in ISSUE_NAMES}}
        (folder / 'fetch_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps(cleaning['statistics'], ensure_ascii=False, indent=2))
        print(f'已清理：{folder}；原始下載回應保留供追溯，不載入地圖。')
        return 0
    raise ValueError('imports/ 找不到完整候選資料。')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--radius', type=int, default=2000, help='搜尋半徑，單位公尺（100～5000，預設 2000）；不是步行距離')
    parser.add_argument('--lat', type=float, help='搜尋中心緯度，需與 --lon 一起指定')
    parser.add_argument('--lon', type=float, help='搜尋中心經度，需與 --lat 一起指定')
    parser.add_argument('--endpoint', default=ENDPOINT, help='Overpass HTTPS API 網址')
    parser.add_argument('--input', type=Path, help='改用之前下載的 Overpass JSON，免重新連網')
    parser.add_argument('--clean-latest', action='store_true', help='清理最新候選檔，不重新下載')
    parser.add_argument('--all-stations', action='store_true', help='依 stops.csv 抓取全部車站周邊，合併去重後輸出一批候選')
    parser.add_argument('--resume', type=Path, help='接續 --all-stations 尚未完成的進度資料夾')
    parser.add_argument('--windows-https', action='store_true', help='使用 Windows HTTPS 下載，仍啟用正常憑證驗證')
    args = parser.parse_args(argv)
    if not 100 <= args.radius <= 5000: parser.error('--radius 需介於 100～5000 公尺。')
    if (args.lat is None) != (args.lon is None): parser.error('--lat 與 --lon 必須一起指定。')
    if args.resume and not args.all_stations: parser.error('--resume 需搭配 --all-stations。')
    if args.all_stations and (args.lat is not None or args.input or args.clean_latest):
        parser.error('--all-stations 不能與 --lat、--lon、--input、--clean-latest 混用。')
    if args.windows_https and os.name != 'nt': parser.error('--windows-https 僅適用於 Windows。')
    parsed = urlsplit(args.endpoint)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        parser.error('--endpoint 需為不含帳密與查詢字串的 HTTPS API 網址。')
    try:
        if args.clean_latest:
            if args.input:
                parser.error('--clean-latest 不能與 --input 一起使用。')
            return clean_latest()
        existing = existing_records()
        folder, all_details, manifest, centers = None, None, None, None
        if args.all_stations:
            document, folder, all_details, manifest = fetch_all_stations(args)
            centers = sorted({(s['lat'], s['lon']) for s in all_details['stations']})
            lat, lon = centers[0]
            query = None
        else:
            lat, lon = default_center() if args.lat is None else (args.lat, args.lon)
            if not valid_coordinate(lat, lon): parser.error('搜尋中心經緯度無效。')
            query = make_query(lat, lon, args.radius)
            print(f'搜尋中心：{lat:.7f}, {lon:.7f}；半徑：{args.radius} 公尺（非步行距離）', flush=True)
            print('讀取既有原始回應…' if args.input else '正在向 OpenStreetMap Overpass 下載候選資料…', flush=True)
            document = read_json(args.input) if args.input else download(query, args.endpoint, args.windows_https)
        groups, removed = convert(document, lat, lon, args.radius, existing, centers)
        groups, cleaning = clean_candidates(groups, document, existing)
        station_coverage = []
        if all_details:
            for records in groups.values():
                for record in records:
                    record['NearbyStationIDs'] = [s['stop_id'] for s in all_details['stations']
                        if distance_m((s['lat'], s['lon']), (record['PositionLat'], record['PositionLon'])) <= args.radius]
            for station in all_details['stations']:
                coverage = {**station}
                for kind, records in groups.items():
                    nearby = [r for r in records if station['stop_id'] in r['NearbyStationIDs']]
                    coverage[kind+'_count'] = len(nearby)
                    coverage[kind+'_missing_hours'] = sum(not r['ServiceTimeInfo'] for r in nearby)
                station_coverage.append(coverage)
        now = datetime.now(timezone(timedelta(hours=8)))
        metadata = {
            'source': 'OpenStreetMap contributors', 'source_url': 'https://www.openstreetmap.org',
            'license': 'ODbL-1.0', 'license_url': 'https://opendatacommons.org/licenses/odbl/1-0/',
            'processed_at': now.isoformat(timespec='seconds'),
            'downloaded_at': None if args.input else now.isoformat(timespec='seconds'),
            'osm_base_timestamp': document.get('osm3s', {}).get('timestamp_osm_base'),
            'center': None if args.all_stations else {'lat': lat, 'lon': lon}, 'radius_m': args.radius,
            'walking_status': 'not_calculated', 'opening_hours_status': 'unverified_osm',
        }
        if all_details:
            metadata.update(search_mode='all_stations', search_centers=all_details['stations'],
                            osm_base_timestamp_range=all_details['osm_base_timestamp_range'], fetch_status='complete')
        summary = {}
        for kind, records in groups.items():
            counts = Counter(issue for r in records for issue in r['DataIssues'])
            summary[kind] = {'count': len(records), 'issue_counts': {k: counts[k] for k in ISSUE_NAMES}}
        report = {**metadata, 'raw_element_count': len(document['elements']), 'summary': summary,
                  'cleaning_history': [cleaning],
                  'download_excluded_count': len(removed),
                  'excluded_count': len(removed) + len(cleaning['removed_records']), 'excluded_records': removed,
                  'current_record_count': sum(len(records) for records in groups.values()),
                  'issue_meanings': ISSUE_NAMES, 'endpoint': None if args.input else args.endpoint,
                  'query': None if args.input else query,
                  'input_file': str(args.input.resolve()) if args.input else None,
                  'notes': [
                      '這是餐廳與景點候選資料，可在地圖檢視；未驗證營業狀態、未計算步行路徑。',
                      '營業時間原樣取自 OSM；空值保持空值，不以 LLM 補造。',
                      'way / relation 座標是外框中心，可能不在物件內，也不是已確認的入口。',
                      cleaning['rule'],
                      '依 ID 或同名且 75 公尺內的座標比對專案既有資料；不覆寫也不自動重新加入。',
                      '搜尋半徑用於取得候選，不代表沿道路走路不超過 1200 公尺。',
                      '使用 --input 時只重新整理原始回應，不代表重新抓取或更改原始搜尋範圍。',
                  ]}
        if all_details:
            report.update(all_stations=all_details, station_coverage=station_coverage)
            report['notes'].extend([
                '全部 CSV 站碼都納入搜尋，不表示各線在指定日期均已營運；不自動判定營運狀態。',
                'NearbyStationIDs 與 station_coverage 依代表座標到站點的直線半徑統計，不是出口配對或步行距離。',
                '分批先下載涵蓋搜尋圓的區域外框，再保留代表座標在任一站半徑內的地點；園區中心在範圍外但入口在範圍內的情形仍需補入口資料。',
                '逐站原始回應保存在 centers/，沿用的舊批次保存在 batches/；download_progress.json 記錄查詢條件與進度，全部成功後才輸出候選清單。',
            ])
        else:
            folder = ROOT / 'imports' / ('taipei_places_' + now.strftime('%Y%m%d_%H%M%S_%f'))
            folder.mkdir(parents=True, exist_ok=False)
        outputs = {
            'overpass_raw.json': document,
            'fetch_report.json': report,
            'RestaurantCandidates.json': {**metadata, 'Restaurants': groups['restaurant']},
            'AttractionCandidates.json': {**metadata, 'Attractions': groups['attraction']},
        }
        for filename, data in outputs.items():
            write_json(folder / filename, data)
        if manifest is not None:
            manifest.update(status='complete', completed_at=now.isoformat(timespec='seconds'))
            write_json(folder / 'download_progress.json', manifest)
        print(f'原始物件：{len(document["elements"])}；移除缺名稱／無效／重複／非候選物件：{report["excluded_count"]}')
        for kind, label in [('restaurant', '餐廳'), ('attraction', '景點')]:
            stats = summary[kind]
            print(f'{label}候選：{stats["count"]} 筆')
            for issue, count in stats['issue_counts'].items():
                print(f'  {ISSUE_NAMES[issue]}：{count} 筆')
        print(f'輸出資料夾：{folder}')
        print('請執行 python merge_recommendation_data.py 整合進 data/，再重啟 python mrt_map.py；尚未通過步行 1200 公尺篩選。')
        return 0
    except (OSError, ValueError, RuntimeError, URLError) as error:
        print(f'抓取失敗：{error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
