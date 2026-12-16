# walking：步行路線與快取

這個資料夾存放餐廳與便利商店步行距離、夜市步行路線與道路步行查詢快取。

| 檔案／資料夾 | 內容與用途 | 地圖是否使用 |
| --- | --- | --- |
| [place_access.json](place_access.json) | 十個分類共用的出口步行索引。按主檔名稱和地點 ID 查 `places`，再以 `exit_id` 查 `exits` 的出口名稱和站碼。 | 是，據此限制在 1,200 公尺內。 |
| [station_restaurants.csv](station_restaurants.csv) | 每個站碼到餐廳點位的最短步行距離，限 1,200 公尺內。 | 是，餐廳彈窗可查看步行起點。 |
| [station_convenience.csv](station_convenience.csv) | 每個站碼到每間便利商店的最短步行距離，限 1,500 公尺內。 | 是，點店家可展開其他步行起點。 |
| [market_stations.json](market_stations.json) | 夜市到捷運車站點位的步行路線、距離、時間與對應車站。目前有 17 筆。 | 是，用來畫「夜市步行路徑」虛線。 |
| `.cache/` | 路網服務回應的快取。裡面以雜湊值命名的 JSON 各保存一組查詢回應，讓重複計算可使用已查過的結果。 | 不直接顯示，供計算程式使用。 |

## 重建十大類

平時直接執行 `python mrt_map.py`。只有更新位置、出入口、商場對照或 OSM 路網時才需從專案根目錄重新產生資料。使用 [Geofabrik 臺灣快照](https://download.geofabrik.de/asia/taiwan.html)，將第一個參數換成本機的 PBF 路徑。

```powershell
python -m pip install osmium "shapely>=2"
python build_places.py walking/.cache/convenience_import/taiwan-261211.osm.pbf
```

預設下載[台灣中油加油站服務資訊](https://data.gov.tw/dataset/6065)。已有快照可以附加 `--cpc walking/.cache/cpc_stations.json` 在本機重建。重建會更新本索引和 [data 說明](../data/README.md) 列出的場域及餐飲關聯檔。重新啟動地圖才會讀取更新。

- 目前的 OSM 快照為 2026-12-11。沿用專案出口配對條件，428 個可配對出口有 425 個在 35 公尺內接上可步行道路。從這些出口同時執行 Dijkstra，遵循道路步行方向限制，保留至少一個出口可達的地點。本站篩選不以站中心補缺。
- 距離計入兩端接路估計，一般點位及出口最多接路 35 公尺，餐飲及商場代表點最多 100 公尺。可能受牆面、圍欄、樓層、營業時間等影響。索引不含站內、垂直移動與等候時間。
- 優先以已收錄的地下街或商場入口計算。街區採代表點或路段，代表點無法接路時可改採區域內可達的道路節點。`target` 是目的座標，`target_type` 標明入口或街區道路節點。門檻套用於到達地點所用的目標，地圖會畫出通過篩選的完整場域。
- 既有各站 CSV 為其他可選步行起點。地圖只列出口且距離不超過 1,200 公尺的結果。夜市桃紅虛線仍是原本的夜市到車站中心路線，和本索引所示的出口步行距離分別標示。

## 餐廳抽查

以 [餐廳主檔](../data/RestaurantList.json) 的 `RestaurantID` 搜尋 CSV 的 `restaurant_id`，例如 12 Mini 的 `Restaurant_OSM_node_13426535864`。目前 48,520 筆配對，涵蓋 14,311 間餐廳。站端最多接路 35 公尺，餐廳端放寬至 100 公尺。推定商場內的餐廳超過 100 公尺時，最多搜尋 1,200 公尺，接路距離只計 100 公尺。這是單次水平距離估算，可能低估或跨越不可通行的障礙，沒有實測室內路徑。只計算到地圖點位，外框中心可能偏離入口，疑似重複與待分類仍沿用原標記。餐廳樓層移動另計，每層預估 10 秒，勾選走樓梯時每層 120 秒，未記錄樓層時不加時。無法接路或沒有 1,200 公尺內路徑的店家仍留在主檔。

更新餐廳或捷運出口後，安裝 PyOsmium，在專案根目錄執行 `python calculate_restaurant_walks.py 台灣快照.osm.pbf`，將檔名換成實際的 Geofabrik 快照路徑。

## 便利商店抽查

在 [店家檔](../data/convenience_stores.geojson) 找到店家的 `id`，例如全家福安店的 `node/2142306956`，再到 CSV 搜尋相同的 `store_id`。同店的資料相鄰，按距離由近到遠排列。

- `station_code` 對應 [stops.csv](../mrt_excel/stops.csv) 的 `stop_id`。轉乘站共用同一出口時，每個站碼各一列，地圖合併顯示。
- `walk_origin` 是該站最短路徑的起點。若全站無可接上路網的出口，沿用車站點位，僅顯示站名。
- `walk_distance_m` 是依 OSM 可步行路網計算的公尺數，含兩端接路估算距離，每端最多 35 公尺。先篩選再四捨五入至小數一位。表內沒有路線折線。

遊玩推薦仍由 `itinerary_planner.py` 在查詢時驗證捷運出口與景點、餐廳間的道路步行距離。
