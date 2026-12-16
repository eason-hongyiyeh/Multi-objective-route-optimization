# 混合搜尋開發交接
目標為本機自然語言、快速鍵、進階條件共用入口，提供可查證的單點推薦與互動地圖。完整需求見 DEVELOPMENT_PLAN.md。禁止使用 LLM、改原始資料或覆蓋先前未提交變更。
## Batch 0 已完成
檢查 Git status、diff --stat、檔案與路由。原有修改包含 README、景點、飯店、data 和 walking 說明、itinerary_planner.py、map.html、merge_recommendation_data.py、mrt_map.py、合併測試，另有未追蹤 build_places.py、場域檔案與 walking/place_access.json。保留這些工作。新增兩份 DEVELOPMENT 文件規劃與記錄進度。
現有 map.html + itinerary_query.js 使用 /api/itinerary 做景點配餐廳，保留此模式。單點用 MapAccess 出口步行索引、RoutePlanner.query、opening_status 與 createTransitOverlay。現有索引沒有全路網所有出口對應。尚未執行本輪功能測試，無已知阻塞。
啟動 python mrt_map.py --port 0，測試 python -B -m unittest discover -s tests 和 node tests/test_fare_ui.cjs。中斷後讀兩份文件並核對 git diff、實際檔案與測試，等使用者指令再續作。
## Batch 1 進行中
下一步修改 map.html 和 itinerary_query.js，加入文字入口、快速分類和收合設定。後續 Batch 2 至 5 依計畫處理條件、結果、地圖和驗證。
Batch 1 完成。map.html 改版，itinerary_query.js 加入分類連動和收合。初測提示區變數初始化過早，票價測試及瀏覽器失敗，修正後 node tests/test_fare_ui.cjs 5 例通過，離線 Chrome 驗證收合、十分類、找廁所待補及切換成功。
## Batch 2 進行中
將新增 search.js 本機解析與條件確認，修改 map.html、itinerary_query.js、mrt_map.py 載入並共用條件。下一步測試範例及未支援需求。
Batch 2 完成。本機 search.js 提供 parseRequest、統一條件及手動確認，map.html、mrt_map.py、itinerary_query.js 負責載入及表單。Node 語法和台北車站範例（BL12、14:00、60 分）通過，票價 5 例通過。未指定目的地查出發站，回程未實作並阻擋，日期和未辨識部分須手動核對。
## Batch 3 進行中
下一步修改 mrt_map.py、search.js、itinerary_query.js，利用既有時刻與出口索引做單點搜尋、時段檢查及分組卡片。
Batch 3 完成。新增 place_search.py，mrt_map.py 暴露 /api/places，search.js 與 itinerary_query.js 顯示摘要、分類、前三名和其餘清單。2026-12-15 14:00 BL12 60 分鐘，索引初篩 252 筆含時段可用 48 筆，離線 Chrome 依原有待分類排除後確認 27、待確認 113、前三卡顯示成功。排序函式 comparePlaces。單點僅限制捷運費，未含餐飲門票。
## Batch 4 進行中
接著修改 search.js、map.html、place_search.py 和 mrt_map.py，用獨立圖層連動，點選規劃才取步行路線，保留原圖層。
Batch 4 完成。search.js 和 map.html 新增排名、選取、起點及待確認標記，mrt_map.py 和 place_search.py 新增 /api/place-walk 按需呼叫原 Router。離線 Chrome 第一次在 Leaflet 淡出中讀到兩個 popup，等待動畫後重測通過，確認雙向互動、113 筆待確認切換、分類、路由離線提示及清除。使用替身路由驗證十類各一筆出口與目標皆為 Point。BL07 → BL12 測得 666 秒、25 元，0 元限制及無匹配關鍵字回傳空清單。未實測外部步行服務。
## Batch 5 進行中
接續補上 tests/test_place_search.py、README.md，檢查 search.js、map.html、itinerary_query.js 操作細節與既有測試，核對 Git 差異和 API 使用。
Batch 5 中途檢查。新增 tests/test_place_search.py（時段、距離、費用、未支援需求），更新 README.md 單點與組合操作，收合單點用不到的組合停留欄位。Python 73 項、Node 票價 5 例、兩份 JS 語法、git diff --check 通過（僅換行警告）。檢查新增 fetch 僅使用本機 API，未呼叫模型。瀏覽器組合切換後的空結果檢查曾在 5 秒內逾時，正在獨立驗證。
## Batch 5 完成
單獨及完整 Chrome 操作（延長測試等待上限至 25 秒）重測成功，組合設定切換、空結果、待確認切換、分類、雙向互動、清除、離線步行提示均通過。先前 5 秒逾時未再次重現，未保證搜尋延遲。用本機 HTTP 實測 /api/route 板橋 BL07 到台北車站 BL12，2026-12-15 14:00 往南港展覽館，666 秒、25 元。15 個圖層均無載入錯誤，10 類具 MapAccess。未改原始 CSV、JSON、GeoJSON，未推送 Git，無模型呼叫。
目前沒有正在進行的修改。已完成 0～5 的本機介面，無已知阻塞。未實作全路網、往返、設施資料、完整自然語意與多時段組合。即時路由成功畫線仍待連網驗證，測試僅用離線模式，未驗證外部底圖。原始餐費及門票不計入捷運預算。
下次收到繼續指令後先檢查兩份文件、git status/diff、重跑以上測試。下一個具體驗證為啟動 python mrt_map.py --port 0，輸入板橋到台北車站、選單程、點規劃路線，核對既有 Valhalla 實際路線與索引差距。
## Batch 6 進行中（2026-12-16）
依後續指令延伸開發順序第六、七項。已檢查計畫、交接、Git status 和差異統計，基線 73 項 Python、5 項 Node 通過。先在 map.html、search.js、place_search.py、tests/test_place_search.py 加入可比較的單點多目標排序。固定站點下票價與捷運時間相同，步行和總時間高度相關，因此只權衡類別偏好與步行負擔，保留原時間排序。下一批再加入可選模型解析，測試一律離線。
Batch 6 完成。map.html 提供不限類別下的偏好和權重，search.js 顯示分數、控制排序及同分比較，place_search.py 集中計算加權效用，tests/test_place_search.py 測試權重反轉、缺資料、預設基線和非法值。4 項單點測試與 JS 語法及比較函式斷言通過。
## Batch 7 進行中
下一步新增 iai_parser.py、tests/test_iai_parser.py，修改 mrt_map.py、map.html、search.js、itinerary_query.js 與 README.md。依使用者先前提供的高科 iAI 畫面採 Chat Completions，金鑰僅讀後端環境變數，前端明確選用，失敗回到本機，測試採替身。
Batch 7 程式與替身單元測試完成。iai_parser.py 由環境啟用、限定 HTTPS 主機並核對模型欄位，mrt_map.py 新增同源 POST /api/parse，map.html、search.js、itinerary_query.js 完成選用、確認與失敗回退。tests/test_iai_parser.py 驗證停用、替身成功、401、異常欄位。Python 77、Node 5 例、JS 語法與 diff --check 通過。沒有對外模型請求。下一步確認離線 Chrome 連動及 README 操作說明。
Batch 7 離線整合完成。第一次無頭 Chrome 等卡片 15 秒逾時，重測記錄 /api/parse 與 /api/places 皆 200，替身 BL12 14:00、60 分鐘、便利商店 85% / 步行 15% 顯示前三卡與綜合分，模擬 502 正確回退本機，無前端例外。已於 README 記錄權重公式、啟用與停用。依截圖預設 www.iai.nkust.edu.tw/aihub/v1/chat/completions 及 Furen-std，尚未確認實際模型識別碼及連線，未讀取真實密鑰或消耗額度。未修改原始資料或提交 Git。
目前無進行中的批次。下一步如獲實際測試授權，先核對學校模型代號，由操作者在本機安全輸入密鑰，單次確認實際回應。現有權重僅單站單點使用，先前記載的全路網、回程、多站及步行連線驗證仍待處理。
## 廁所資料批次 1
查核三類既有點位。先從專案 OSM 快照及公開門市資料抓逐店標記，另建 data/toilet_access.csv，不改原始地理資料。有、無、限制、待查分開。後續更新地圖和搜尋。
已核對 OSM、7-ELEVEN 公開門市服務，並比對找門市的全家清單。未列不推定無。

## 廁所批次 2
接入三類地圖彈窗、找廁所單點搜尋及待確認清單，保留 1200 公尺索引限制。
完成。data/toilet_access.csv 共 3203 筆，三類彈窗及搜尋已串接。地圖超商 2488 筆中有 243、無 47、限顧客 3、來源衝突 1、未確認 2194。Python 78 項、票價介面 5 項通過。離線 Chrome 查台北車站顯示全家福安店 308.8 公尺及兩筆待確認，無前端例外。未呼叫 LLM。
廁所標記調整。將加油站、商場及原標示有的 304 間便利商店設為有，其餘設為無，保留原始查核欄位。
已完成二元標記，地圖範圍內有廁所 441 筆，Python 78 項及 search.js 語法檢查通過。
