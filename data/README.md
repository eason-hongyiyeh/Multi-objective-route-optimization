# data：地圖資料

這個資料夾存放捷運、出口、夜市、景點、飯店與餐廳資料，由專案根目錄的 `mrt_map.py` 讀取。



| 檔案 | 筆數 | 內容與用途 |
| --- | ---: | --- |
| [airport_mrt_exits.geojson](airport_mrt_exits.geojson) | 36 | 機場捷運出入口 |
| [airportmrt.geojson](airportmrt.geojson) | 117 | 機場捷運路線 |
| [AttractionList_with_fee_and_hours.json](AttractionList_with_fee_and_hours.json) | 3,179 | 整合原有 31 筆與下載 3,148 筆景點；檔名沿用舊名，不表示每筆都有票價與營業時間。 |
| [HotelList.json](HotelList.json) | 314 | 飯店／旅宿 |
| [mrt_exits.geojson](mrt_exits.geojson) | 510 | 捷運出入口 |
| [mrt_station.geojson](mrt_station.geojson) | 158 | 捷運車站點 |
| [mrt_tracks.geojson](mrt_tracks.geojson) | 256 | 捷運路線 |
| [nightmarket.geojson](nightmarket.geojson) | 17 | 夜市 |
| [RestaurantList.json](RestaurantList.json) | 16,896 | 整合原有 17 筆與下載 16,879 筆餐廳。 |

新增或更新資料後，請重新啟動 `python mrt_map.py`，再重新整理網頁。

景點、餐廳各只有一份地圖主檔，推薦功能也使用這兩份清單。`ImportSource` 表示下載來源檔；`OSMLevel` 保留來源樓層，供推薦排除非地面位置；`CoordinateType` 與 `DataIssues` 保留原本的座標類型與待確認標記。`MergedImports` 記錄下載來源、授權及檔案雜湊；原本主檔的提供者資訊留在 `OriginalMetadata`，不套用到所有 OSM 資料。

以後下載新資料，執行 `python merge_recommendation_data.py` 再重新啟動地圖。程式依 ID 去重，保留原有非空欄位，補上缺少的資訊；同名不同 ID 不直接刪除，避免誤刪分店或不同地點。有新變更時會先備份至 `imports/integration_backups/`；本次已確認整合成功的舊備份已清除，正式資料保持完整。

