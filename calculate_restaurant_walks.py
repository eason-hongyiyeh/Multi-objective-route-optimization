"""按站碼計算便利商店與餐廳共用路網上的餐廳步行距離。"""
import argparse
from collections import Counter
from pathlib import Path

from restaurant_data import attach_details
from fetch_recommendation_data import read_json, valid_coordinate
from import_convenience_stores import (
    ROOT, Snap, WalkingNetwork, read_extract, snap_stations, station_origins, station_walks, write_walks,
)

MAX_RESTAURANT_M = 1200


def calculate(network, origins, restaurants):
    stations, _, _ = snap_stations(network, origins)
    destinations = {}
    skipped = Counter()
    for row in restaurants:
        lat, lon = row['PositionLat'], row['PositionLon']
        if not valid_coordinate(lat, lon):
            skipped['invalid_coordinate'] += 1
            continue
        snap = network.snap((lon, lat), limit=100)
        if snap is None and row.get('MallID'):
            # 商場內的代表點可能離道路較遠，室內接路只估到 100 公尺。
            snap = network.snap((lon, lat), limit=MAX_RESTAURANT_M)
            if snap:
                snap = Snap(snap.edge, snap.along_m, 100)
        if snap is None:
            skipped['no_snap'] += 1
            continue
        destinations[row['RestaurantID']] = snap
    walks = station_walks(network, origins, stations, destinations, MAX_RESTAURANT_M)
    skipped['no_route_within_limit'] = len(destinations) - len({row[2] for row in walks})
    return walks, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('extract', type=Path, help='臺灣 OSM PBF 快照')
    parser.add_argument('--output', type=Path, default=ROOT / 'walking' / 'station_restaurants.csv')
    args = parser.parse_args()
    try:
        import osmium
    except ImportError:
        parser.error('請先執行 python -m pip install osmium')
    rows = read_json(ROOT / 'data' / 'RestaurantList.json')['Restaurants']
    attach_details(ROOT / 'data', rows)
    if len({r['RestaurantID'] for r in rows}) != len(rows):
        parser.error('餐廳 ID 重複，請先核對。')
    origins = station_origins()
    bounds = [{'lon': r['PositionLon'], 'lat': r['PositionLat']} for r in rows
              if valid_coordinate(r['PositionLat'], r['PositionLon'])]
    network = WalkingNetwork(origins + bounds)
    _, timestamp = read_extract(osmium, args.extract, network)
    print(f'路網日期 {timestamp}，共 {len(network.edges):,} 個路段。', flush=True)
    walks, skipped = calculate(network, origins, rows)
    if not walks:
        parser.error('找不到步行關係，未更新檔案。')
    write_walks(args.output, walks, 'restaurant_id')
    print(f'共 {len(walks):,} 筆配對，涵蓋 {len({r[2] for r in walks}):,} 間餐廳。', dict(skipped))


if __name__ == '__main__':
    main()
