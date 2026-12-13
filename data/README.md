# data：地圖資料

這個資料夾存放捷運、出口、夜市、景點、飯店、餐廳與便利商店資料，由專案根目錄的 `mrt_map.py` 讀取。



| 檔案 | 筆數 | 內容與用途 |
| --- | ---: | --- |
| [airport_mrt_exits.geojson](airport_mrt_exits.geojson) | 36 | 機場捷運出入口 |
| [airportmrt.geojson](airportmrt.geojson) | 117 | 機場捷運路線 |
| [AttractionList_with_fee_and_hours.json](AttractionList_with_fee_and_hours.json) | 3,179 | 原有 31 筆與下載 3,148 筆景點已統一為同一份、相同 15 欄的資料，供地圖與推薦共同使用；檔名不表示每筆都有票價與營業時間。 |
| [convenience_stores.geojson](convenience_stores.geojson) | 3,005 | OpenStreetMap 便利商店點位與來源資料，沿捷運站周邊步行路網篩選到 1,500 公尺內。 |
| [HotelList.json](HotelList.json) | 314 | 旅宿點位、住宿類型、星級與參考房價 |
| [mrt_exits.geojson](mrt_exits.geojson) | 510 | 捷運出入口 |
| [mrt_station.geojson](mrt_station.geojson) | 158 | 捷運車站點 |
| [mrt_tracks.geojson](mrt_tracks.geojson) | 256 | 捷運路線 |
| [nightmarket.geojson](nightmarket.geojson) | 17 | 夜市 |
| [RestaurantList.json](RestaurantList.json) | 16,896 | 整合原有 17 筆與下載 16,879 筆餐廳。 |

新增或更新資料後，請重新啟動 `python mrt_map.py`，再重新整理網頁。

便利商店使用 [Geofabrik 的臺灣 OSM 快照](https://download.geofabrik.de/asia/taiwan/) 篩選與計算。距離包含兩端接上道路的估算距離，每端最多 35 公尺。無可用出口的站使用現有車站點位，資訊視窗會標明起點。營業時間、地址和電話沿用來源提供的內容。更新資料可使用 [import_convenience_stores.py](../import_convenience_stores.py) 讀取新版 PBF，匯入時需安裝 PyOsmium。

便利商店的 `food_supply` 記錄簡餐、點心、飲料，`indoor_seating` 記錄內用座位，`service_evidence` 保留分店服務與來源連結。餐食和座位使用 [全家店舖查詢](https://www.family.com.tw/Marketing/storemap/)、[7-ELEVEN 門市查詢](https://emap.pcsc.com.tw/) 與 OSM 標記核對。官方列出的休憩區或座位區視為有座位，具體位置依分店資料。未確認的欄位使用 `null`。重新匯入時，經緯度與分店資料相同的點位會帶入已補的欄位。

旅宿的 `HotelType` 依 `HotelID` 對照原始清單的 `HotelClasses`，分為國際觀光旅館、一般觀光旅館、一般旅館與民宿。一般旅館的名稱明確時加上 `HotelSubtype`，標示商務旅館、青年旅館／背包客棧或汽車旅館。點地圖上的旅宿可查看這些分類。

餐飲主檔另外有三個分類欄位：`RestaurantType` 是主要類別（含「待分類」）；`ClassificationSource` 是判定方式；`ClassificationEvidence` 列出來源標籤、店名命中詞語或無法分類的原因。分類不會刪除店家，也不會改寫料理、名稱、座標與營業時間。

判定方式：`source_tags`＝依來源標籤、`name_rule`＝依名稱推定、`source_and_name`＝兩者共同支持、`insufficient_evidence`＝資訊不足、`conflicting_evidence`＝線索衝突或型態不明、`manual`＝人工指定。規則與執行方式見 `../classify_restaurants.py`；手動確認後可將 `ClassificationSource` 設為 `manual` 並記下依據，後續分類會保留有效的人工類別。這些分類不代表營業狀態或可步行抵達位置已確認。

景點、餐廳各只有一份地圖主檔，推薦功能也使用這兩份清單。`ImportSource` 表示下載來源檔；`OSMLevel` 保留來源樓層，供推薦排除非地面位置；`CoordinateType` 與 `DataIssues` 保留原本的座標類型與待確認標記。`MergedImports` 記錄下載來源、授權及檔案雜湊；原本主檔的提供者資訊留在 `OriginalMetadata`，不套用到所有 OSM 資料。

景點統一欄位：`AttractionID`（唯一 ID）、`AttractionName`（名稱）、`PositionLat`／`PositionLon`（緯度／經度）、`Category`（分類）、`PostalAddress`（地址）、`ServiceTimeInfo`（開放時間）、`FeeInfo`（費用）、`CoordinateType`（座標類型）、`SourceURL`（來源連結）、`DataIssues`（缺漏或待確認事項）、`OSMLevel`（來源樓層）、`NearbyStationIDs`（來源提供的附近站碼）、`PossibleDuplicateIDs`（疑似重複 ID）、`ImportSource`（匯入來源檔）。缺資料保留空值，不自行補造；原有地址子欄位完整保留。

所有景點採相同圓點與資訊視窗，來源及缺漏仍可點開查看。`osm_bbox_center` 是來源提供的外框中心；`osm_area_unverified` 是原有 OSM 區域物件的點位，無法確認實際入口。兩者均可顯示，但不直接用作推薦步行終點；統一格式不會改寫座標或放寬推薦條件。

以後下載新資料，執行 `python merge_recommendation_data.py` 再重新啟動地圖。程式依 ID 去重，保留原有非空欄位，補上缺少的資訊；同名不同 ID 不直接刪除，避免誤刪分店或不同地點。有新變更時會先備份至 `imports/integration_backups/`；本次已確認整合成功的舊備份已清除，正式資料保持完整。

