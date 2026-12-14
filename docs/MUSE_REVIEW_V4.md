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
