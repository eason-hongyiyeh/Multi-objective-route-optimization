# walking：步行路線與快取

這個資料夾存放餐廳與便利商店步行距離、夜市步行路線與道路步行查詢快取。

| 檔案／資料夾 | 內容與用途 | 地圖是否使用 |
| --- | --- | --- |
| [station_restaurants.csv](station_restaurants.csv) | 每個站碼到餐廳點位的最短步行距離，限 1,200 公尺內。 | 是，餐廳彈窗可查看步行起點。 |
| [station_convenience.csv](station_convenience.csv) | 每個站碼到每間便利商店的最短步行距離，限 1,500 公尺內。 | 是，點店家可展開其他步行起點。 |
| [market_stations.json](market_stations.json) | 夜市到捷運車站點位的步行路線、距離、時間與對應車站。目前有 17 筆。 | 是，用來畫「夜市步行路徑」虛線。 |
| `.cache/` | 路網服務回應的快取。裡面以雜湊值命名的 JSON 各保存一組查詢回應，讓重複計算可使用已查過的結果。 | 不直接顯示，供計算程式使用。 |

## 餐廳抽查

以 [餐廳主檔](../data/RestaurantList.json) 的 `RestaurantID` 搜尋 CSV 的 `restaurant_id`，例如 12 Mini 的 `Restaurant_OSM_node_13426535864`。目前 48,520 筆配對，涵蓋 14,311 間餐廳。站端最多接路 35 公尺，餐廳端放寬至 100 公尺。推定商場內的餐廳超過 100 公尺時，最多搜尋 1,200 公尺，接路距離只計 100 公尺。這是單次水平距離估算，可能低估或跨越不可通行的障礙，沒有實測室內路徑。只計算到地圖點位，外框中心可能偏離入口，疑似重複與待分類仍沿用原標記。餐廳樓層移動另計，每層預估 10 秒，勾選走樓梯時每層 120 秒，未記錄樓層時不加時。無法接路或沒有 1,200 公尺內路徑的店家仍留在主檔。

更新餐廳或捷運出口後，安裝 PyOsmium，在專案根目錄執行 `python calculate_restaurant_walks.py 台灣快照.osm.pbf`，將檔名換成實際的 Geofabrik 快照路徑。

## 便利商店抽查

在 [店家檔](../data/convenience_stores.geojson) 找到店家的 `id`，例如全家福安店的 `node/2142306956`，再到 CSV 搜尋相同的 `store_id`。同店的資料相鄰，按距離由近到遠排列。

- `station_code` 對應 [stops.csv](../mrt_excel/stops.csv) 的 `stop_id`。轉乘站共用同一出口時，每個站碼各一列，地圖合併顯示。
- `walk_origin` 是該站最短路徑的起點。若全站無可接上路網的出口，沿用車站點位，僅顯示站名。
- `walk_distance_m` 是依 OSM 可步行路網計算的公尺數，含兩端接路估算距離，每端最多 35 公尺。先篩選再四捨五入至小數一位。表內沒有路線折線。

遊玩推薦仍由 `itinerary_planner.py` 在查詢時驗證捷運出口與景點、餐廳間的道路步行距離。
