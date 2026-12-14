"""依現有來源標籤及明確店名分類餐飲資料；證據不足或衝突時保留待分類。"""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import shutil
import unicodedata

from restaurant_data import slim_restaurant
from fetch_recommendation_data import read_json, write_json


ROOT = Path(__file__).resolve().parent
CATEGORIES = {
    'restaurant': '正餐餐廳', 'snack': '小吃店／攤販', 'breakfast': '早餐／早午餐',
    'fast_food': '速食店', 'cafe': '咖啡廳／茶館', 'drink': '飲料店',
    'ice': '冰品店', 'dessert': '甜點／烘焙店', 'specialty': '伴手禮／食品專賣店',
    'bar': '酒吧／餐酒館', 'food_court': '美食街', 'unknown': '待分類',
}
CLASSIFICATION_FIELDS = ('RestaurantType', 'ClassificationSource', 'ClassificationEvidence')
CUISINE_TYPES = {
    'breakfast': {'breakfast', 'brunch', '早餐', '早午餐'},
    'snack': {'noodle', 'noodles', 'beef_noodle', 'dumpling', 'dumplings', 'wonton',
              'fried_food', 'taiwanese_snack', '小吃', '牛肉麵', '麵食', '水餃'},
    'restaurant': {'hotpot', 'hot_pot', 'steak', 'steak_house', 'steakhouse', 'sushi',
                   'ramen', 'teppanyaki', 'pasta', 'seafood', 'barbecue', 'bbq',
                   '火鍋', '燒肉', '鐵板燒', '牛排', '日本料理'},
    'cafe': {'coffee_shop', 'coffee', '咖啡'},
    'drink': {'bubble_tea', 'juice', '飲料', '手搖飲'},
    'ice': {'ice_cream', 'shaved_ice', 'gelato', '冰品', '冰淇淋', '剉冰', '挫冰', '刨冰'},
    'dessert': {'donut', 'doughnut', 'cake', 'cakes', 'bakery', 'pancake', 'waffle',
                'tofu_pudding', '豆花', '甜湯', '蛋糕', '甜點'},
}
AMENITY_TYPES = {'cafe': 'cafe', 'bar': 'bar', 'pub': 'bar', 'biergarten': 'bar',
                 'ice_cream': 'ice', 'food_court': 'food_court'}
SHOP_TYPES = {'bakery': 'dessert', 'pastry': 'dessert', 'confectionery': 'dessert',
              'beverages': 'drink', 'tea': 'specialty', 'coffee': 'specialty',
              'wine': 'specialty', 'alcohol': 'specialty'}
NAME_RULES = {
    'restaurant': r'火鍋|涮涮鍋|涮肉|麻辣鍋|酸菜白肉鍋|薑母鴨|羊肉爐|牛排|鐵板燒|燒肉|壽司|拉麵|合菜|海鮮餐廳|料理|\b(?:steakhouse|hotpot|ramen|sushi|pasta)\b',
    'snack': r'小吃|麵店|麵館|麵攤|牛肉麵|陽春麵|乾麵|涼麵|切仔麵|擔仔麵|意麵|米粉湯|河粉|麵線|米苔目|肉羹|肉焿|魷魚羹|滷肉飯|魯肉飯|雞肉飯|排骨飯|便當|自助餐|水餃|餃子|餛飩|鍋貼|臭豆腐|蚵仔煎|肉圓|大腸包小腸|鹽酥雞|鹹酥雞|雞排|蔥抓餅|蔥油餅|菜包|潤餅|生煎包|刈包|割包|滷味|碗粿|飯糰',
    'breakfast': r'早餐|早午餐|豆漿店|豆漿大王|永和豆漿|四海豆漿|\b(?:breakfast|brunch)\b',
    'fast_food': r'速食',
    'cafe': r'咖啡|茶館|茶藝館|\b(?:cafe|café|coffee|teahouse)\b',
    'drink': r'飲料店|飲料專賣|手搖飲|鮮果汁|果汁店|珍珠奶茶|\bbubble\s*tea\b',
    'ice': r'冰店|冰品|冰淇淋|雪花冰|剉冰|挫冰|刨冰|綿綿冰|泡泡冰|冰棒|冰城|冰屋|\b(?:gelato|gelateria|ice\s*cream)\b',
    'dessert': r'甜點|甜品|豆花|甜湯|蛋糕|麵包|烘焙|烘培|甜甜圈|紅豆餅|車輪餅|雞蛋糕|鬆餅|布丁|\b(?:bakery|patisserie|donuts?|doughnuts?)\b',
    'specialty': r'伴手禮|名產店|名產專賣|特產店|特產專賣|食品專賣|咖啡豆專賣|茶葉專賣',
    'bar': r'餐酒館|酒吧|酒館|啤酒屋|酒場|居酒屋|\b(?:pub|cocktail\s*bar|wine\s*bar|beer\s*bar)\b',
    'food_court': r'美食街|美食廣場|美食區|\bfood\s*court\b',
}


def tokens(value):
    return [part.strip().casefold() for part in re.split(r'[;,、；]', str(value or '')) if part.strip()]


def classify_restaurant(record, tags=None):
    if record.get('ClassificationSource') == 'manual' and record.get('RestaurantType') in CATEGORIES.values():
        return {key: deepcopy(record.get(key, [] if key.endswith('Evidence') else '')) for key in CLASSIFICATION_FIELDS}
    tags = tags or {}
    evidence, votes, methods = [], set(), set()

    def add(category, explanation, method):
        votes.add(category)
        methods.add(method)
        if explanation not in evidence:
            evidence.append(explanation)

    name = unicodedata.normalize('NFKC', str(record.get('RestaurantName') or '')).casefold()
    name_votes = {}
    for category, pattern in NAME_RULES.items():
        matches = list(dict.fromkeys(re.findall(pattern, name, flags=re.IGNORECASE)))
        if matches:
            name_votes[category] = matches

    raw_amenities = tokens(tags.get('amenity'))
    amenities = set(raw_amenities)
    category_tag = str(record.get('Category') or '')
    if category_tag.startswith('amenity='):
        amenities.update(tokens(category_tag.split('=', 1)[1]))
    for amenity in sorted(amenities):
        if amenity in AMENITY_TYPES:
            add(AMENITY_TYPES[amenity], f'來源 amenity={amenity}', 'source_tags')
    shops = tokens(tags.get('shop'))
    unrelated_shops = set(shops) - set(SHOP_TYPES) - {'deli', 'food', 'supermarket', 'convenience', 'seafood', 'butcher', 'cheese'}
    for shop in shops:
        if shop in SHOP_TYPES:
            add(SHOP_TYPES[shop], f'OSM shop={shop}', 'source_tags')

    cuisines = set(tokens(record.get('Cuisine'))) | set(tokens(tags.get('cuisine')))
    for category, values in CUISINE_TYPES.items():
        for value in sorted(cuisines & values):
            add(category, f'來源 cuisine={value}', 'source_tags')
    for category, matches in name_votes.items():
        add(category, '店名含「' + '、'.join(matches) + '」', 'name_rule')
    specialty_name = re.search(r'花生糖|鳳梨酥|餅舖|餅鋪', name)
    if 116 in record.get('CuisineClasses', []) and specialty_name:
        add('specialty', '來源 CuisineClasses=116（伴手禮／禮盒）', 'source_tags')
        add('specialty', f'店名含「{specialty_name[0]}」', 'name_rule')

    # 國別料理、一般 restaurant / fast_food 及單字「冰／茶／餅」不足以細分店家。
    if not votes and 'fast_food' in amenities and cuisines & {'burger', 'pizza', 'sandwich', 'chicken', 'fried_chicken'}:
        add('fast_food', '來源 amenity=fast_food，且 cuisine=' + ';'.join(sorted(cuisines)), 'source_tags')
    if 'dessert' in cuisines and 'ice' not in votes:
        add('dessert', '來源 cuisine=dessert', 'source_tags')
    if not votes and re.search(r'餐廳|餐館|飯館|\brestaurant\b', name):
        add('restaurant', '店名明示餐廳／餐館', 'name_rule')

    reason = ''
    if unrelated_shops:
        reason = 'OSM 同時有其他或不明店家類型：shop=' + ';'.join(sorted(unrelated_shops))
    elif re.search(r'觀光工廠|酒廠', name):
        reason = '名稱為工廠／酒廠，無法確認為哪種餐飲店家'
    elif len(votes) > 1:
        reason = '多種分類線索並存，無法判定主要類別：' + '、'.join(CATEGORIES[k] for k in CATEGORIES if k in votes)
    if reason:
        return {'RestaurantType': CATEGORIES['unknown'], 'ClassificationSource': 'conflicting_evidence',
                'ClassificationEvidence': evidence + [reason]}
    if not votes:
        available = [f'來源 Category={category_tag}'] if category_tag else []
        if cuisines:
            available.append('來源 cuisine=' + ';'.join(sorted(cuisines)))
        if record.get('CuisineClasses'):
            available.append(f'來源 CuisineClasses={record["CuisineClasses"]}；料理代碼不足以確認店家型態')
        return {'RestaurantType': CATEGORIES['unknown'], 'ClassificationSource': 'insufficient_evidence',
                'ClassificationEvidence': available + ['缺少足以細分店家類型的明確標籤或名稱']}
    return {'RestaurantType': CATEGORIES[next(iter(votes))],
            'ClassificationSource': 'source_and_name' if len(methods) > 1 else next(iter(methods)),
            'ClassificationEvidence': evidence}


def summarize(rows):
    counts = Counter(row['RestaurantType'] for row in rows)
    return {'total': len(rows), 'categories': {label: counts[label] for label in CATEGORIES.values()},
            'methods': dict(Counter(row['ClassificationSource'] for row in rows))}


def classify_data(root=ROOT, dry_run=False):
    root = Path(root).resolve()
    path = root / 'data' / 'RestaurantList.json'
    document = read_json(path)
    if not isinstance(document.get('Restaurants'), list):
        raise ValueError('主檔缺少 Restaurants 清單。')
    tags, unavailable = {}, []
    for source in document.get('MergedImports', []):
        candidate = (root / source['file']).resolve()
        raw_path = candidate.parent / 'overpass_raw.json'
        if not raw_path.is_relative_to(root / 'imports') or not raw_path.is_file():
            unavailable.append(source['file'])
            continue
        for item in read_json(raw_path).get('elements', []):
            tags[f'{item.get("type")}/{item.get("id")}'] = item.get('tags') or {}
    output = deepcopy(document)
    for row in output['Restaurants']:
        osm_id = '/'.join(str(row['RestaurantID']).split('_')[-2:])
        row.update(classify_restaurant(row, tags.get(osm_id, {})))
    summary = summarize(output['Restaurants'])
    for row in output['Restaurants']:
        slim_restaurant(row)
    backup = None
    if not dry_run and output != document:
        stamp = datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d_%H%M%S_%f')
        backup = root / 'imports' / 'integration_backups' / stamp
        backup.mkdir(parents=True, exist_ok=False)
        shutil.copy2(path, backup / path.name)
        write_json(path, output)
        write_json(backup / 'classification_report.json', summary)
    return output, summary, backup, unavailable


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', help='只預覽分類，不寫入主檔')
    args = parser.parse_args(argv)
    try:
        _, summary, backup, unavailable = classify_data(dry_run=args.dry_run)
    except (OSError, ValueError, KeyError) as error:
        print(f'分類失敗：{error}')
        return 1
    print(f'餐飲資料共 {summary["total"]} 筆：')
    for label, count in summary['categories'].items():
        print(f'{label}：{count} 筆')
    if unavailable:
        print('部分原始下載檔不存在，這些資料僅依主檔欄位分類：' + '、'.join(unavailable))
    print(f'已更新 data/RestaurantList.json；原檔備份：{backup}' if backup else '僅預覽或分類結果未變，未寫入檔案。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
