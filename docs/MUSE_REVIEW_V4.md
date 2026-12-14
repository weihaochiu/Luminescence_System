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
