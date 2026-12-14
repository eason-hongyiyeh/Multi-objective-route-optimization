# 捷運與周邊地點地圖

| 資料夾／檔案 | 用途 |
| --- | --- |
| [data/](data/README.md) | 存放捷運車站、路線、出口，以及夜市、景點、飯店和餐廳資料。 |
| [walking/](walking/README.md) | 存放夜市步行路線、距離、時間及仍供路線計算使用的快取。 |
| [mrt_excel/](mrt_excel/README.md) | 捷運站名、路段時間、轉乘步行、票價及發車班表等 CSV，查詢時直接讀取。 |
| [imports/](imports/README.md) | 保留最新完整下載的景點、餐廳、合併原始回應及缺漏報告，供資料更新與核對；地圖統一讀取 data/ 主檔。 |
| [tests/](tests/) | 檢查票價、下載重試、資料整合及顯示功能，協助確認修改沒有破壞功能。 |
| [docs/](docs/full_fare.md) | 票價規則與計算案例。 |
| [fetch_recommendation_data.py](fetch_recommendation_data.py) | 抓取並清理 OSM 餐廳與景點；`--all-stations` 逐站查詢、失敗重試並保留進度，`--resume` 沿用成功資料並補未完成車站，`--clean-latest` 清理最新資料。 |
| [merge_recommendation_data.py](merge_recommendation_data.py) | 將下載資料整合到 data/ 的景點、餐廳主檔；相同 ID 只留一筆，景點統一欄位格式，保留原有內容，先備份再寫入。 |
| [calculate_restaurant_walks.py](calculate_restaurant_walks.py) | 使用 OSM 路網重算各站到餐廳 1,200 公尺內的最短步行距離。 |
| [restaurant_data.py](restaurant_data.py) | 統一餐廳欄位，載入商場和樓層資料。 |
| [classify_restaurants.py](classify_restaurants.py) | 用現有來源標籤及明確店名分類餐飲資料，將類別寫入餐廳主檔；資訊不足或衝突時保留待分類。 |
| [calculate_market_walks.py](calculate_market_walks.py) | 計算夜市到最近捷運站點的道路步行路徑，保留 20 分鐘（1,200 公尺）內的結果。 |
| [map.html](map.html) | 網頁地圖、遊玩行程推薦表單、圖層勾選與地點資訊。 |
| [itinerary_query.js](itinerary_query.js) | 遊玩推薦表單送出、行程卡片及道路步行路徑顯示。 |
| [itinerary_planner.py](itinerary_planner.py) | 本機條件推薦所選捷運站周邊 1 個景點＋1 間餐廳，整合捷運班表、出口配對及道路步行。 |
| [route_query.js](route_query.js) | 繪製推薦行程中的捷運路線；已移除獨立捷運查詢介面。 |
| [route_planner.py](route_planner.py) | 整合 CSV，以 Dijkstra 比較班次，計算預估最早抵達路線與票價。 |
| [fare_calculator.py](fare_calculator.py) | 全票與一般電子票證計費：北捷／環狀線依轉乘條件併計，機捷及三鶯線分段收費，符合條件的三鶯線轉乘減 8 元。 |
| [mrt_map.py](mrt_map.py) | 啟動本機網站，讀取 data/ 的整合資料，提供地圖資料與路線查詢 API。 |

在 `mrt-route` 資料夾執行 `python mrt_map.py`，開啟終端機顯示的網址。左側只保留遊玩行程推薦，捷運搭乘方式、時間與票價會整合在推薦結果中。同名出發站請選搭乘路線；國定假日需手動勾選。修改 CSV 後請重啟程式。

左側「遊玩行程推薦」可選出發站、目的地捷運站、時間、景點偏好、餐廳關鍵字與可用總時間。目的地可輸入站名、站碼或從建議清單選擇，預設台北車站；同站北捷轉乘路線會比較抵達時間，機捷與環狀線分開處理。欄位下方顯示當地出口、景點與餐廳候選數量，資料不足會說明缺少項目。可先執行 `python fetch_recommendation_data.py --all-stations` 補抓全部站點周邊 2 公里的候選，完成後執行 `python merge_recommendation_data.py` 整合，再重啟地圖；選目的地時不會自動下載或改推其他區域。資料存在不代表營業時間、實際入口與步行距離均已核對。

採本機規則，尚未連接學校 LLM；餐廳關鍵字比對店名、商場名與料理標籤。先找目的地站點 1,300 公尺內候選，再以道路路徑檢查每段步行最多 1,200 公尺、每秒 1 公尺，另外驗證所選出口到餐廳也在 1,200 公尺內。候選數量不代表已通過步行與營業時間檢查，未提供分類的既有景點僅列入「不限」。最多比對 3 組可行組合，不宣稱全區最佳解；首次查詢可能需約 40 秒，路網查詢失敗不改用直線距離。

營業時間僅判讀基本 OSM 時段，無法判讀就顯示待確認；出站、遊玩、用餐時間為表單設定的估計值。票價只包含捷運，不含門票、餐費與回程。建物外框中心、已知非地面樓層與疑似重複點不作為步行目的地。步行由 [Valhalla](https://valhalla.github.io/valhalla/) 查詢並快取於 `walking/.cache/`。

票卡選單預設「一般電子票證」，也可改選不折扣的「一般全票」。北捷與環狀線站內轉乘併計；板橋、新埔／新埔民生指定站外轉乘以 20 分鐘為界，超時分開計費。機捷、三鶯線各自分段收費；同一張悠遊卡／一卡通／icash 一般卡於 1 小時內北捷與三鶯線直接轉乘可減 8 元，例如永寧到鶯桃福德為 20＋35－8＝47 元，全票或不符合優惠條件時為 55 元。機捷不適用這筆 8 元折扣。網站以預估步行時間判斷，實際依出入閘門時間及票卡使用規定；尚未實作其他優待票或定期票。推薦結果顯示全票、折扣及合計；詳見[票價規則與案例](docs/full_fare.md)。測試：`python -B -m unittest discover -s tests -v`。

出口座標沿用原始 GeoJSON，不改寫資料、不用車站中心代替出口。優先使用來源站碼／站名；台北車站 M1～M8 保留既有[北捷官方出口表](https://web.metro.taipei/pages2026/WebStation/051/1)配對。缺所屬站的一般出口，僅在距最近車站不超過 300 公尺、與第二近車站至少相差 50 公尺時配對，結果會標明為座標推定。缺編號、地下街、緊急／禁止通行、待確認座標及歸屬不明的出口不納入；有明確歸屬但距車站超過 600 公尺也不使用。

左側以「景點」「餐廳」統一控制原有及下載的地點。景點主檔內每筆都使用相同 15 欄，地圖與推薦共同讀取；景點採相同圓點與資訊視窗，不再按下載來源區分樣式。餐廳統一顯示橘色實心圓。點擊可看時間、來源與缺漏；整合不代表已核對營業時間或篩選步行 1,200 公尺。最新合併原始回應留在 imports/。整合程式有新變更時會先備份至 imports/integration_backups/。以後下載新一批資料後，先執行 `python merge_recommendation_data.py`，再重啟地圖。

餐飲分類可執行 `python classify_restaurants.py`，加上 `--dry-run` 只預覽統計。主檔僅記錄分類結果 `RestaurantType`。更新餐廳點位後，請依 [walking 說明](walking/README.md) 重算步行表，再重啟地圖。

機捷平假日使用相同班表。文湖線使用 `BR-EST-1`、`BR-EST-2` 班距估算表：平日尖峰 3 分鐘、離峰與假日 7 分鐘、23:00 後 12 分鐘，兩端 06:00 首班、次日 00:00 末班；沿途依路段時間推算，查詢會標示「班距估算」，不是官方逐班時刻。估算不含資料未提供的途中停站或中途站始發列車；票價缺漏會標示「資料待補」。
