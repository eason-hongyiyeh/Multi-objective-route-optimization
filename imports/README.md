# 餐廳與景點候選資料

目前只保留 `taipei_places_20261201_080148_132244/` 的四個完整輸出檔：餐廳候選、景點候選、合併原始回應與清理報告。這些仍供整合程式、來源核對及重新整理使用。

2026-12-01 確認整合成功後，已清除舊下載批次、失敗批次、整合前備份，以及本批的 `batches/`、`centers/`、進度檔與暫存檔。127 份分站回應已核對完整合併至 `overpass_raw.json`。本批已完成，不需要再用 `--resume`；未來新下載仍會正常保存進度供接續。

在 `mrt-route` 資料夾執行：

```powershell
python fetch_recommendation_data.py
```

僅使用 Python 標準函式庫，不需安裝套件或提供 API Key。預設讀取 `mrt_excel/stops.csv` 的台北車站 `BL12` 座標，查詢周邊 2 公里內的 OpenStreetMap 物件。每次執行另建時間命名的子資料夾，保留之前的結果。

抓取目前 CSV **全部車站**周邊，請改用：

```powershell
python fetch_recommendation_data.py --all-stations
```

全站模式依 `stops.csv` 的每個站碼搜尋，合併相同座標，**每次只查 1 個中心**、依序查詢。先下載涵蓋搜尋圓的區域外框，再保留代表座標距任一站 2,000 公尺內的地點，可用 `--radius` 調整半徑。園區中心在範圍外但入口在範圍內的情形，仍需另補入口資料。跨站重疊資料依 OSM ID 合併，來源時間不同時保留較新的版本，再執行缺名稱、座標與重複檢查；全部中心成功後，才輸出一組餐廳與景點候選，整合進 data/ 後供地圖與推薦程式載入。涵蓋 CSV 站碼不表示已確認各線營運狀態，也不保證 OSM 收錄了所有實際地點。

若部分批次失敗，成功資料保留在該批資料夾，原有地圖資料繼續使用。使用終端機提供的路徑接續，成功批次不重抓：

```powershell
python fetch_recommendation_data.py --all-stations --resume imports/taipei_places_時間
```

下載尚未完成時，接續必須使用相同站點、半徑及類別條件；可加 `--endpoint` 更換公開服務，已成功批次保留原來源。`download_progress.json` 記錄各中心成功／失敗、實際 API 網址、查詢條件和時間，`failed_stations` 列出未完成的站碼、站名與原因。`centers/` 保存新版逐站原始回應；`batches/` 保存舊版六站一批的原始回應。接續舊版進度時會自動對應至各中心，驗證快取後沿用，不重抓成功資料，也不改寫舊原始回應。同一舊批次涵蓋多個中心，合併時只讀取一次。

`overpass_raw.json` 是全部完成後合併的原始物件。`fetch_report.json` 的 `station_coverage` 列出每個站碼附近的候選數與缺營業時間數。候選的 `NearbyStationIDs` 也是依**站點到代表座標的直線半徑**標示，均不能代替出口配對或 1,200 公尺道路步行檢查。

網路逾時、HTTP 502 等可重試錯誤，第一次失敗後最多重試 3 次（最多共 4 次請求），分別等候 30、60、60 秒；服務提供 `Retry-After` 時會遵守更長的等待時間。一般 Python 與 `--windows-https` 使用相同規則；HTTP 400 等查詢錯誤不反覆重試。仍失敗就記錄該站並繼續其他站，不因連續 3 站失敗而停止。最後列出未完成站碼，再以 `--resume` 只補未完成部分。這能減少中斷，但不能保證公開服務每次成功。

進度與結果先寫入同資料夾的獨立暫存檔，再替換正式檔。遇到 Windows 暫時拒絕替換時，等候 0.2、0.5、1、2、4 秒重試；沿用快取時不重複寫入未改變的進度。持續無法寫入會停止，保留原檔及新的暫存檔，終端機會顯示位置。請確認沒有其他下載程序或程式占用該檔案，再接續；不會用直接清空原檔的方式繞過錯誤。

公開端點忙碌時，可參考 [OSM 公開 Overpass 服務清單](https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances)選擇其他服務接續。若 Windows 上 Python 的 HTTPS 連線或憑證鏈有問題，可加 `--windows-https`，透過 Windows HTTPS 正常驗證憑證，不關閉驗證。例如：

```powershell
python fetch_recommendation_data.py --all-stations --endpoint https://maps.mail.ru/osm/tools/overpass/api/interpreter --windows-https
```

下載完成後，執行 `python merge_recommendation_data.py`，將最新完整候選整合到 data/ 的景點、餐廳主檔。原有非空內容保留，相同 ID 只留一筆；同名不同 ID 不直接刪除，避免誤刪不同地點。單一中心的新下載也只會合併到主檔，不會取代其他地區。全站下載失敗請使用 `--resume`；`--input` 仍只用於單一中心原始回應。

抓取後自動移除缺名稱、無效座標、相同 ID，以及同類同名且 25 公尺內、沒有分店／樓層／街道／門牌衝突的重複點。地址不同者保留待核對，避免誤刪分店；缺營業時間不刪。原始 `overpass_raw.json` 保留追溯，地圖使用整合後的 data/ 主檔。清理統計與移除 ID 在 `fetch_report.json` 的 `cleaning_history`。

只清理已下載候選：`python fetch_recommendation_data.py --clean-latest`。這不會刪除已整合進 data/ 的資料；當清理條件需要套用主檔時，應另外檢查主檔內容。

| 輸出檔案 | 內容 |
| --- | --- |
| `overpass_raw.json` | Overpass 原始回應，保留原始標籤，供日後核對或免連網重新整理。 |
| `RestaurantCandidates.json` | 餐廳、速食及美食街候選；包含名稱、座標、料理標籤、原始營業時間、來源及缺漏標記。 |
| `AttractionCandidates.json` | 博物館、公園、花園、觀景點、古蹟、寺廟等候選；包含名稱、座標、原始開放時間、來源及缺漏標記。 |
| `fetch_report.json` | 筆數、缺漏統計、移除原因、查詢條件與資料限制。 |

修改搜尋半徑或中心：

```powershell
python fetch_recommendation_data.py --radius 1500
python fetch_recommendation_data.py --lat 25.04631 --lon 121.517415 --radius 2000
```

免重新下載，以某次的原始回應重新整理（路徑請換成實際的時間資料夾）：

```powershell
python fetch_recommendation_data.py --input imports/taipei_places_時間/overpass_raw.json
```

重新整理時，`--lat`、`--lon`、`--radius` 應與該次查詢一致。參數只用於統計代表點的位置，不會擴大、縮小或補抓原始資料的範圍。

整合指令預設使用名稱排序最新、同時有兩份候選 JSON 的 `taipei_places_*` 資料夾，也可用 `--source imports/taipei_places_時間` 指定。有新變更時會先將整合前主檔及紀錄備份至 `integration_backups/時間/`，原始下載不改寫；確認整合完整後可清除該次備份。重複執行不會重複新增相同 ID。

目前已整合 2026-12-01 全站下載：data/ 景點共 3,179 筆、餐廳共 16,896 筆。執行 `python mrt_map.py` 後，左側勾選「景點」「餐廳」統一控制新舊資料，按「查看景點與餐廳範圍」定位。空心點仍為待核對的 OSM 地點，滑鼠移入顯示名稱，點擊顯示時間、座標、來源與缺漏。

營業時間缺漏與待核對情況標記在 `DataIssues`；沒有查到的營業時間保持空白。有時間標籤也不代表已由店家確認。推薦功能會再篩選點位，依每次需求查詢步行路徑；整份資料尚未全部通過 1,200 公尺步行篩選。

`CoordinateType=osm_node` 表示 OSM 節點座標；`osm_bbox_center` 表示物件外框中心，可能不在建物或園區內，也不代表入口。匯入推薦系統前仍需核對可步行抵達的位置與營業時間。

搜尋半徑只是候選查詢條件，**不是步行距離**。之後需以道路步行路徑確認是否符合捷運出口 1,200 公尺範圍，以及景點與餐廳間能否步行串接。

資料來源：[OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，授權為 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)。查詢使用 [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API/Overpass_QL)。下載後使用本機檔案，不在每次開啟地圖時重新大量查詢。
