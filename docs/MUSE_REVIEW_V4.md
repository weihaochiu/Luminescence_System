# Muse V4 獨立核對（基準 1.14.3 / e1400ecc）

本文件依原編號記錄證據、採納範圍與未採納原因。模擬測試不取代設備驗收。

## 第一批：1.14.4

| 項目 | 判定與處理 |
| --- | --- |
| 1 | 成立。worker 等待前先請求 SMU Emergency 及光源／路由 OFF；等待縮為 2 秒，逾時拒絕關閉。仍排除使用者事件並由 close guard 阻止重入，避免開放任意設備操作。相機與服務拆除仍須等 worker 結束。硬體 I/O 本身的阻塞不能由 GUI 中斷保證消除。 |
| 2 | 成立。EmergencyReport 增加 pending 狀態，重入只顯示進行中。 |
| 3 | 成立。Recipe、Relay、Polarity 第一次復原存檔前以唯一 damaged 檔保存原始 bytes 並 fsync；保存失敗不替換原檔、不清除錯誤。 |
| 4 | 部分採納。新增激發歷史及 Dark 移除／恢復紀錄，明示 PRE_ONLY 與未校正 persistence。既有 shared_dark_stabilization_s 可依材料設定。暫不加入後置 bracket：沒有材料衰減曲線、穩定判據或前後 Dark 校正規則，不能宣稱多拍一張即可消除 persistence。前置 Dark 在正式影像前，不保證在極性、ROI 準備、AE 激發前；歷史記錄從 runner 開始，外部 ROI 準備仍以 snapshot/操作記錄為準。 |
| 5 | 成立。SDK callback 直接通知只操作同步狀態的錯誤 slot；GUI/SDK 操作仍排隊。錯誤喚醒 capture、ROI、AE，覆蓋尚未交付的 fallback 結果；cleanup 結束交付前再次檢查。 |
| 28 | 與第 5 項同一 cleanup 路徑提前修正：保留既有 maintenance 標記，拒絕覆寫。 |

## Dark 使用限制

目前 Shared Dark 是對應 Gain／Exposure／Repeat 的單張前置參考，不是 master dark，沒有材料 persistence、暗電流曝光縮放或增益校正。請以實際材料的暗衰減測量選擇暗安定時間；預設 1 秒不是材料規格。自動曝光及極性確認可能已激發樣品；Dark 前移除偏壓及後續重新加偏壓可能改變材料狀態。

## 第二批：1.14.5

| 項目 | 判定與處理 |
| --- | --- |
| 6 | 不採納所述 frame_info 格式檢查：本專案供應商 SDK 的 NncamFrameInfoV3/V4 與 FRAMEINFO_FLAG 沒有 pixel-format 欄位。SDK PullImageV4 的 bits=16 指定 Grey16 轉換；PIXEL_FORMAT 是來源格式（可為 RAW12），不可誤當輸出的 uint16 格式而拒絕合法相機。保留 mono 能力、指定 pull bits、buffer/pitch、實際尺寸及對齊驗證，不憑不存在的 flag 宣稱額外保證。 |
| 7 | 採納曝光容差問題：允許 0.001 ms（SDK 1 μs 刻度）加浮點誤差，Gain 仍須相同，記錄 processing_version=3、容差及單張無縮放方法。不自動平均為 master dark：需先定義跨時間／溫度與 repeat 的可合併規則，不能任意把不同狀態參考平均。 |
| 8 | 成立。保留值不再用預設遮掉型別檢查；所有 EL 軸與 PL 子模式驗證，補 stabilization、timeout、repeat、Dark I–V 等上限。無效 inactive 值須先修正才能匯入／使用；不靜默更改原值。 |
| 9 | 信任限制成立；不擅自新增簽章金鑰。GitHub commit/ZIP 自帶 manifest 並非獨立發布身分驗證。真正外部釘選須由設備管理者建立受信公鑰／固定 hash 發布通道及金鑰輪替／撤銷政策；requirements 的跨平台含傳遞依賴 hash lock 也須另行建立與驗證。保留現行信任邊界，沒有宣稱已加入獨立簽章。 |
| 10 | 成立。Relay 拒絕字串／bool／小數冒充整數、重複與範圍外 channel、錯誤 members／名稱／routing 型別及不合法 VID/PID；保留缺少舊版 routing section 的既有遷移。 |
| 11 | 成立。preflight 額外計入補 Dark 後從 light ON 起算的 light + routing + circuit + capture 區間。 |
| 12 | 部分採納。cached ROI 未驗證時，先讀取及驗證實際舊 ROI，失敗回滾後恢復 AE。若舊 ROI 也無法讀回，不盲目恢復 AE：保持手動／未驗證並記錄失敗，符合 fail-closed。 |
| 13 | 不採納「逾時直接釋放」：已排隊或執行中的 SDK cleanup 仍能改動硬體，釋放會破壞互斥。並非永久跨量測保留：main_window_measurement 每次建立新 bridge。逾時訊息明示未驗證；待 owner 恢復後重新連接、再開始新量測；owner 真正卡死則重啟程式及確認設備 OFF。不得在 owner 仍卡死時假裝復原。 |
| 14 | 成立。quarantine 權限／鎖定錯誤保留原檔、顯示診斷而非未處理 crash；runtime record 可降級使用目前 interpreter。pending 更新另依 21 阻擋。helper 需核對預備時記錄的內容 hash／檔名，拒絕符號連結與多餘 Python 檔；這是完整性檢查，並非第 9 項的獨立簽章。 |
| 15 | fail-closed 取捨正確，UI 錯誤成立。終止新程序失敗時保留 journal、不在活程序下 rollback。result 只有 success／rolled_back 可解鎖；recovery_failed／未知／損壞結果顯示 critical 並維持停用。維護者須先確認所有相關程序已停止再重啟復原；不可把此狀態當更新成功。 |
| 16 | 成立。geometry 存在但缺 active_area_cm2 也新增 import review，明示預設 0.100 cm²。 |
| 17 | 成立。接線選擇的初次／第二次 OFF、light OFF、未知 scope／wiring 與衝突均記錄 FAILED 及原因；既有取消紀錄維持 CANCELLED。 |
| 18 | 成立。提交失敗取消 submission reservation、使 wait 結果為 false，保留輸出 latch；後續 Emergency 可重新排程。 |
| 19 | 成立。submission reservation、latch、done.clear、舊成功狀態清除全部在同一 lock 內；並行呼叫不重複提交。 |
| 20 | 未證實所述鎖循環。runner 的 finally 在硬體方法返回／拋出後呼叫 safe_shutdown；所檢查 _io_lock 區域沒有等待 runner 結束。保留有界等待與未驗證拒絕 gate，避免縮短等待製造正常慢 I/O 的假 fault；native I/O 卡死仍依 13 的設備復原程序處理。 |
| 21 | 成立。pending record 無法驗證時保留原檔並每次啟動都 return 2，不匯入 GUI、不允許操作半套用樹；由維護者復原整套程式／journal 後再啟動。 |

第一批交付：1c85cd0，完整 1186 tests／1185 passed／1 skipped，備份 backup_202612142156.zip（7,894,605 bytes）。


第二批交付：4d31235，完整 1199 tests／1198 passed／1 skipped，備份 backup_202612150503.zip（7,900,507 bytes）。

## 第三批：1.14.6

| 項目 | 判定與處理 |
| --- | --- |
| 22 | 成立。測試中的 rglob 選擇先排序，避免依檔案系統列舉順序決定結果。 |
| 23 | 成立。以去除顯示前綴的內容比較 actual、message、exception，避免重複證據。 |
| 24 | 已執行 Ruff F 全域掃描，清除 44 個未用 import、8 個未用區域變數；保留有副作用的呼叫。自有 core/gui/drivers/tests/tools/scripts/standalone 與入口檢查通過。供應商 gui/sdk/nncam.py 的 8 個 F821、1 個 F841 不直接修改：屬廠商包裝介面，需供應商版本及硬體測試確認，不能宣稱全倉零警告。更新當前 Recipe 操作文件；歷史審查保留並加註已被新版取代的驗證政策。lint 無法證明每個 docstring 的語意，已人工檢查本次相關說明與測試名稱。 |
| 25 | 不成立。現有 _set_combo_data 先 findData，只有查無值才 addItem；重複載入相同未知值不會新增。新增連續十次載入測試，不改 production 邏輯。 |
| 26 | 成立。相同完整來源列只記錄一次；不同 EL／PL-OC／PL-SC、channel／repeat 來源仍須保留，不能只在新 profile 時記錄而丟失共用關係。 |
| 27 | 成立。新 ZIP 先開啟並驗 CRC；失敗走 failed UI，保留先前有效附件，不發布 ready 成功。 |
| 28 | 已在第一批修正 cleanup 不覆寫 maintenance 標記。 |
| 29 | O(n²) 特性成立；暫不變更原子 manifest 格式。逐張完整重寫確保失敗時保留上一份完整 CSV；append 需額外定義截斷尾列／schema 演進／復原格式。尚無量測證據證明是目前 capture 瓶頸，長跑效能仍是已知限制。 |
| 30 | 成立。每個實際輪替刪除加入 REPORT_RETENTION log；仍只清理既有受限報告命名，不擴大刪除範圍。 |
| 31 | 採文件明示。measurement_failure.json、snapshot、metadata、final manifest 是本機原始稽核資料，可能包含 traceback、絕對路徑、sample ID；不可將 run 目錄當匿名匯出。直接遮蔽原檔會破壞追溯與檔案參照，分享前須複製並審查。 |
| 32 | 成立。有 measurement manifest 時僅讀取其中 capture metadata；舊目錄無 manifest 時只把可辨識的 capture sidecar 損壞視為失敗，忽略無關 JSON。真正缺失／損壞 capture 仍拒絕完成。 |
| 33 | 成立。零位元組 CSV 寫入 header；已有 header 則核對欄位集合與唯一性，使用原欄位順序。集合改變在 append 前報錯。 |
| 34 | 成立。sample_ids 含未啟用／未知 channel 明確拒絕，不靜默忽略。 |
| 35 | 成立。ZIP 包含 export_inventory.json，列出截短與省略原因，完成 UI 提示查閱。 |
| 36 | 部分採納。僅匯出邊界擴大遮蔽已標記 sample ID／serial、Windows／UNC／POSIX 絕對路徑、VISA resource；本機診斷保留。無標籤識別字、檔名、截圖中的可辨識資訊不能靠文字規則保證匿名，分享前仍需人工檢查。 |
| 37 | 採納改善但不宣稱多檔交易。發布前寫 .capture-*.pending.json；產品先落盤、metadata 最後，完成才刪 notice。中斷保留清單與復原說明，避免自動刪除證據；POSIX 支援時 fsync 目錄，Windows 沒有可攜目錄 fsync 保證。檢查 metadata/hash 前不可把殘留產品當完成資料。 |
| 38 | 不收緊。現有範圍是 telemetry 離群值濾波而非 interlock；沒有此型號／感測器的校正有效範圍證據，不能憑一般常識縮小而丟掉合法讀值。保留可配置界限與非保護功能說明，待設備規格確認後另行設定。 |

## 分享與中斷復原

Log ZIP／錯誤報告會做文字層級的最佳努力遮蔽，但原始 run 目錄、圖片／截圖、檔名與自由格式描述仍可能含個資、樣品或儀器資訊。不要直接外寄整個 run；在副本上檢查分享內容，保留本機原始稽核資料。

發現 .capture-*.pending.json 或 .capture-* staging 殘留時，先確認量測已停止，保存證據並逐項核對 metadata 與產品 hash。沒有有效 metadata 的產品不得視為完成 capture；由使用者確認後才清理副本／殘留，不自動刪除。此設計不能保證 Windows 斷電時目錄項目已持久化。
