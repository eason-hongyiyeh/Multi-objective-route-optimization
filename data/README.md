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
| [RestaurantList.json](RestaurantList.json) | 16,885 | 每筆固定 9 欄，包含 ID、名稱、緯度、經度、原始分類、營業時間、缺漏標記、料理及餐飲類型。 |
| [malls.csv](malls.csv) | 65 | 商場 ID、名稱及 WGS84 緯度與經度。[查看完整清單](#商場清單)。 |
| [mall_restaurants.csv](mall_restaurants.csv) | 350 | 用 mall_id 連接商場，用 restaurant_id 連接餐廳。依餐廳點位所在的最小商場外框推定，尚未逐店核對。 |
| [restaurant_floors.csv](restaurant_floors.csv) | 728 | restaurant_id 和 osm_level。0 表示地面層，負數表示地下層。沒有紀錄表示樓層未知。 |
| [restaurant_hours_verified.csv](restaurant_hours_verified.csv) | 56 | 依官方資訊補入主檔的門市時段、官方網址與比對依據。 |
| [restaurant_hours_review.csv](restaurant_hours_review.csv) | 428 | 指定連鎖品牌依店名前綴篩出的缺時段門市，供後續核對。 |

新增或更新資料後，請重新啟動 `python mrt_map.py`，再重新整理網頁。

便利商店每家只存一個點。用 `id` 對應 [步行關係表](../walking/station_convenience.csv) 的 `store_id`，可查到各站的步行起點與距離。營業時間和地址沿用來源提供的內容。`brand` 記錄品牌，`name` 記錄店名，有分店資料時將分店併入店名。地圖依 OSM 物件 ID 判斷是否顯示範圍代表點提示。安裝 PyOsmium 後，在專案根目錄執行 `python import_convenience_stores.py 台灣快照.osm.pbf`，以實際的 [Geofabrik 臺灣 OSM 快照](https://download.geofabrik.de/asia/taiwan/) 路徑取代檔名，即可一併更新店家與步行表。

便利商店的 `food_supply` 記錄簡餐、點心、飲料，`indoor_seating` 記錄內用座位。餐食和座位使用 [全家店舖查詢](https://www.family.com.tw/Marketing/storemap/)、[7-ELEVEN 門市查詢](https://emap.pcsc.com.tw/) 與 OSM 標記核對。官方列出的休憩區或座位區視為有座位，具體位置依分店資料。未確認的欄位使用 `null`。重新匯入時，經緯度與分店資料相同的點位會帶入已補的欄位。

旅宿的 `HotelType` 依 `HotelID` 對照原始清單的 `HotelClasses`，分為國際觀光旅館、一般觀光旅館、一般旅館與民宿。一般旅館的名稱明確時加上 `HotelSubtype`，標示商務旅館、青年旅館／背包客棧或汽車旅館。點地圖上的旅宿可查看這些分類。

餐廳的 `RestaurantType` 是主要類別（含「待分類」），`Cuisine` 是料理標籤。透過 `RestaurantID` 查詢 [餐廳步行表](../walking/station_restaurants.csv) 的 `restaurant_id`。原始下載檔的 `NearbyStationIDs` 只用於直線範圍統計。

[餐飲分類程式](../classify_restaurants.py) 以來源標籤及店名分類，未確認營業狀態與入口。重新分類時會重新判斷類別。

景點、餐廳各只有一份地圖主檔，推薦功能也使用這兩份清單。景點的 `ImportSource` 表示下載來源檔。地圖、推薦與步行程式讀取時透過 `restaurant_data.py` 合併樓層與商場關係。`CoordinateType` 僅景點保留。載入後才加入 OSMLevel、MallName 和 MallID，DataIssues 保留待確認事項。`MergedImports` 記錄下載來源、授權及檔案雜湊；原本主檔的提供者資訊留在 `OriginalMetadata`，不套用到所有 OSM 資料。

景點統一欄位：`AttractionID`（唯一 ID）、`AttractionName`（名稱）、`PositionLat`／`PositionLon`（緯度／經度）、`Category`（分類）、`PostalAddress`（地址）、`ServiceTimeInfo`（開放時間）、`FeeInfo`（費用）、`CoordinateType`（座標類型）、`SourceURL`（來源連結）、`DataIssues`（缺漏或待確認事項）、`OSMLevel`（來源樓層）、`NearbyStationIDs`（來源提供的附近站碼）、`PossibleDuplicateIDs`（疑似重複 ID）、`ImportSource`（匯入來源檔）。缺資料保留空值，不自行補造；原有地址子欄位完整保留。

所有景點採相同圓點與資訊視窗，來源及缺漏仍可點開查看。`osm_bbox_center` 是來源提供的外框中心；`osm_area_unverified` 是原有 OSM 區域物件的點位，無法確認實際入口。兩者均可顯示，但不直接用作推薦步行終點；統一格式不會改寫座標或放寬推薦條件。

以後下載新資料，執行 `python merge_recommendation_data.py` 再重新啟動地圖。程式依 ID 去重，保留原有非空欄位，補上缺少的資訊；同名不同 ID 不直接刪除，避免誤刪分店或不同地點。有新變更時會先備份至 `imports/integration_backups/`；本次已確認整合成功的舊備份已清除，正式資料保持完整。

## 商場清單

只列出已配對餐廳的 OSM 範圍。取外框的面積重心，若重心落在範圍外則改取面內代表點。這些座標供定位使用，實際入口仍待確認。餐廳數包含待分類店家，依本次資料統計。

| 商場 | 緯度 | 經度 | 餐廳數 | OSM ID |
|---|---:|---:|---:|---|
| 微風南山 | 25.0343936 | 121.5662205 | 40 | [way/513491894](https://www.openstreetmap.org/way/513491894) |
| 京站時尚廣場 | 25.0492254 | 121.5175198 | 29 | [way/605982572](https://www.openstreetmap.org/way/605982572) |
| 美麗華百樂園 | 25.0832688 | 121.5574723 | 26 | [way/155816458](https://www.openstreetmap.org/way/155816458) |
| 大遠百 | 25.0138094 | 121.4669391 | 13 | [way/220082958](https://www.openstreetmap.org/way/220082958) |
| CityLink南港店C棟 | 25.0525497 | 121.6049809 | 11 | [way/410390808](https://www.openstreetmap.org/way/410390808) |
| Mitsui Shopping Park LaLaport 南港 | 25.0593297 | 121.6179289 | 11 | [way/1009409905](https://www.openstreetmap.org/way/1009409905) |
| 家樂福 桂林店 | 25.0379045 | 121.5058827 | 11 | [way/239042339](https://www.openstreetmap.org/way/239042339) |
| 誠品生活南西 南西店 | 25.0521187 | 121.520648 | 11 | [way/203799170](https://www.openstreetmap.org/way/203799170) |
| 日月光廣場 | 24.9788605 | 121.4445806 | 10 | [way/543478037](https://www.openstreetmap.org/way/543478037) |
| 遠東SOGO百貨 中壢店 | 24.9627225 | 121.223641 | 10 | [way/109838683](https://www.openstreetmap.org/way/109838683) |
| ATT 4 FUN | 25.0353359 | 121.5660389 | 9 | [way/234589397](https://www.openstreetmap.org/way/234589397) |
| CITYLINK內湖店 | 25.0842236 | 121.5941631 | 9 | [way/557247821](https://www.openstreetmap.org/way/557247821) |
| JC Park食尚廣場 | 25.0493281 | 121.4482862 | 7 | [way/489836459](https://www.openstreetmap.org/way/489836459) |
| 新光三越A9館 | 25.0366163 | 121.5666803 | 7 | [way/269773067](https://www.openstreetmap.org/way/269773067) |
| 環球購物中心 新北中和店 | 25.0071501 | 121.474759 | 7 | [way/230834603](https://www.openstreetmap.org/way/230834603) |
| 家樂福 中原店 | 24.9623601 | 121.2321631 | 6 | [way/110417826](https://www.openstreetmap.org/way/110417826) |
| 遠東SOGO百貨台北敦化館 | 25.0401388 | 121.548318 | 6 | [way/305287664](https://www.openstreetmap.org/way/305287664) |
| 台北101購物中心 | 25.0341192 | 121.564334 | 5 | [way/64566862](https://www.openstreetmap.org/way/64566862) |
| 大江國際購物中心 | 25.0014468 | 121.2284781 | 5 | [way/109836992](https://www.openstreetmap.org/way/109836992) |
| 慶城街1號 | 25.0526809 | 121.5444499 | 5 | [way/155814783](https://www.openstreetmap.org/way/155814783) |
| 新光三越A4館 | 25.0396845 | 121.5666644 | 5 | [way/274647897](https://www.openstreetmap.org/way/274647897) |
| 環球購物中心 林口A9店 | 25.0661858 | 121.3615152 | 5 | [way/503492876](https://www.openstreetmap.org/way/503492876) |
| 萬年商業大樓 | 25.0435215 | 121.5058962 | 5 | [way/222080302](https://www.openstreetmap.org/way/222080302) |
| 遠東SOGO百貨台北復興館 | 25.0410236 | 121.5431477 | 5 | [way/155814892](https://www.openstreetmap.org/way/155814892) |
| 大都會廣場 | 25.1692012 | 121.4450436 | 4 | [way/291852351](https://www.openstreetmap.org/way/291852351) |
| 家樂福 新店店 | 24.976436 | 121.5461371 | 4 | [way/248614424](https://www.openstreetmap.org/way/248614424) |
| 微風南京 | 25.0520783 | 121.548067 | 4 | [way/155814555](https://www.openstreetmap.org/way/155814555) |
| 新光三越A11館 | 25.0366434 | 121.5672464 | 4 | [way/391309615](https://www.openstreetmap.org/way/391309615) |
| 晶冠購物中心 | 25.0639365 | 121.4588198 | 4 | [way/290029862](https://www.openstreetmap.org/way/290029862) |
| 萬家福 重慶 | 25.0590395 | 121.5143804 | 4 | [way/203723648](https://www.openstreetmap.org/way/203723648) |
| Neo 19 商場 | 25.0354047 | 121.5678983 | 3 | [way/139941892](https://www.openstreetmap.org/way/139941892) |
| 中壢大時鐘廣場 | 24.9558142 | 121.2214344 | 3 | [way/110954728](https://www.openstreetmap.org/way/110954728) |
| 大葉高島屋 | 25.1117204 | 121.5316966 | 3 | [relation/6821492](https://www.openstreetmap.org/relation/6821492) |
| 微風廣場 | 25.0459539 | 121.5448509 | 3 | [way/197837188](https://www.openstreetmap.org/way/197837188) |
| 新光三越A8館 | 25.038275 | 121.5667948 | 3 | [way/274647896](https://www.openstreetmap.org/way/274647896) |
| 新光三越台北信義新天地 A9 | 25.0352768 | 121.5672527 | 3 | [way/269773066](https://www.openstreetmap.org/way/269773066) |
| 新光三越百貨台北南西店一館 | 25.0521068 | 121.5210921 | 3 | [way/203799181](https://www.openstreetmap.org/way/203799181) |
| 欣欣百貨 | 25.0541114 | 121.5258046 | 3 | [way/305442025](https://www.openstreetmap.org/way/305442025) |
| 永利廣場 | 25.0054707 | 121.5196204 | 3 | [way/1225447194](https://www.openstreetmap.org/way/1225447194) |
| 鴻金寶麻吉廣場 | 25.0230046 | 121.4248716 | 3 | [way/432112121](https://www.openstreetmap.org/way/432112121) |
| Yes!Life裕隆城 | 24.9781019 | 121.5467756 | 2 | [way/1197004281](https://www.openstreetmap.org/way/1197004281) |
| 三創生活園區 | 25.0452192 | 121.5311145 | 2 | [way/139190958](https://www.openstreetmap.org/way/139190958) |
| 中美村 | 24.9597194 | 121.2239493 | 2 | [way/307694518](https://www.openstreetmap.org/way/307694518) |
| 京站時尚廣場 小碧潭店 | 24.9722893 | 121.5309962 | 2 | [way/817797600](https://www.openstreetmap.org/way/817797600) |
| 佳瑪百貨 | 25.0488245 | 121.4478501 | 2 | [way/256169697](https://www.openstreetmap.org/way/256169697) |
| 大潤發 | 24.9541646 | 121.2345454 | 2 | [way/109840335](https://www.openstreetmap.org/way/109840335) |
| 太平洋SOGO百貨 天母店 | 25.1050038 | 121.5243155 | 2 | [way/252763379](https://www.openstreetmap.org/way/252763379) |
| 宏匯廣場 | 25.059603 | 121.4494571 | 2 | [way/829538860](https://www.openstreetmap.org/way/829538860) |
| 家樂福 天母店 | 25.1055534 | 121.5225237 | 2 | [way/825423763](https://www.openstreetmap.org/way/825423763) |
| 微風松高 | 25.0381903 | 121.5673778 | 2 | [way/309155292](https://www.openstreetmap.org/way/309155292) |
| 愛買 | 25.0017658 | 121.4569157 | 2 | [way/334980062](https://www.openstreetmap.org/way/334980062) |
| 明曜百貨 | 25.0411051 | 121.5521043 | 2 | [way/199264815](https://www.openstreetmap.org/way/199264815) |
| 遠百信義A13 | 25.0368451 | 121.5679002 | 2 | [way/663679150](https://www.openstreetmap.org/way/663679150) |
| CITYLINK松山貳號店 | 25.0496468 | 121.579042 | 1 | [way/459552215](https://www.openstreetmap.org/way/459552215) |
| 南山威力購物廣場 | 25.0015082 | 121.4962605 | 1 | [way/255751643](https://www.openstreetmap.org/way/255751643) |
| 好市多 北投店 | 25.1275626 | 121.4700336 | 1 | [way/546761340](https://www.openstreetmap.org/way/546761340) |
| 好市多內湖店 | 25.0638378 | 121.5758385 | 1 | [way/173002028](https://www.openstreetmap.org/way/173002028) |
| 徐匯廣場 | 25.0804917 | 121.4805758 | 1 | [way/246795485](https://www.openstreetmap.org/way/246795485) |
| 新光三越 台北天母店 | 25.1177673 | 121.5339538 | 1 | [way/258262896](https://www.openstreetmap.org/way/258262896) |
| 新光三越 台北天母店 | 25.1171958 | 121.5338746 | 1 | [way/258262897](https://www.openstreetmap.org/way/258262897) |
| 環球桃園 A19 | 25.0020624 | 121.2024959 | 1 | [way/987304432](https://www.openstreetmap.org/way/987304432) |
| 環球購物中心 桃園A8店 | 25.0601455 | 121.369925 | 1 | [way/364393907](https://www.openstreetmap.org/way/364393907) |
| 誠品生活西門店 | 25.0436745 | 121.5053646 | 1 | [way/232326524](https://www.openstreetmap.org/way/232326524) |
| 迪斯尼購物中心 | 24.9831356 | 121.4585525 | 1 | [way/309028003](https://www.openstreetmap.org/way/309028003) |
| 遠東百貨 板橋中山店 | 25.0108468 | 121.464528 | 1 | [way/127588719](https://www.openstreetmap.org/way/127588719) |
