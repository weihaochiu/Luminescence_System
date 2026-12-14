# Muse 2026-12-14：安全、設定與極性逐項驗證

核對基準為 V1.14.1；本批接續 V1.14.2 的六項修正，不回退強訊號接線交叉核對。下列編號對應使用者原始 64 項。

| 項目 | 獨立驗證與處置 |
| --- | --- |
| 8 | 成立。原先 cancel 後直接拆除硬體。現在先等量測 QThread 結束，期間處理必要的 Qt cleanup 事件但排除使用者輸入；最長 30 秒，逾時取消關閉並要求 SMU Emergency OFF。ROI/preflight 準備仍在進行時也拒絕 teardown。 |
| 21 | 成立於使用中的設定及匯入邊界。新增遞迴型別／有限值檢查，拒絕字串布林、非有限數、超大整數及不合法清單；使用中的軸禁止重複、Gain 禁止 0，估時值與 Dark I-V 點數／repeat 設上限。匯入先 validate，再執行交易寫入。**未啟用的電氣或 AE 參數不應阻止另一模式執行**，保留既有模式獨立語意；JSON 匯入仍須有合法型別與有限值。原本已有的 PL finite/range 驗證保留。 |
| 25 | 成立。三個 Store 新增明確 recover 模式，保留損壞原檔、記錄 load_error，直到成功儲存才清除此狀態。主視窗已由整合端接入啟動提示與 Manual/Recipe gate；Relay ON 與 routing 亦有底層 gate。QSettings 的非法、非有限或超出 UI 支援範圍值恢復有限安全預設，並記錄錯誤。 |
| 32 | 成立。一般關閉及強制 SMU 關閉分支均檢查已連接 relay 的 OFF 驗證，失敗取消關閉；RelayService 不再於驗證失敗時 disconnect，保留重試能力。 |
| 33 | 成立。refresh/rescan 納入 operation lock；主視窗透過 configuration guard 阻擋 Manual／Recipe／busy 期間 rescan 與設定變更。唯讀狀態刷新同樣序列化。 |
| 35 | 成立。真實 control signals 改為重新讀取同一把 lock 下的 authoritative snapshot，而非套用可能排隊過時的 signal payload；公開展示更新 API 保留相容。 |
| 49 | 成立。極性設定所有型別、finite、上下限與整數計數先驗證，範圍與設定對話框一致。save(candidate) 完成檔案 replace 後才發布記憶體設定；失敗清除暫存檔並保留舊記憶體／原檔。 |
| 50 | 成立。未知 enum 顯示為待修正項目並保留原 data，不再改成 index 0；未知極性方向不能通過驗證。複製與匯出的表單解析／寫入錯誤進入原有錯誤回報。 |
| 51 | 成立。拒絕 schema < 1、缺少 recipes、重複 recipe_id。匯入 review 納入缺少 geometry；也修正原有缺欄路徑 tr(key, key=...) 的參數衝突。 |
| 53 | 成立。prepared manual wiring 驗證 wiring、scope、origin、含時區的時間、完成狀態及 factor；跨通道 MEASUREMENT 選擇若 factor 矛盾即拒絕，明確提示重新做 ROI／極性確認。主視窗已在進度視窗開啟前捕獲並呈現。 |
| 54 | 成立。Manual 對話框停用並隱藏 MEASUREMENT scope，提示只適用本次手動輸出；控制層即使收到自訂 selector 的 MEASUREMENT 也規範為 CHANNEL，metadata 不再誤示沿用。 |
| 57 | 成立。Recipe 的非低訊號無效極性採與 Manual 同一 failure_translation 及 PolarityMeasurementError，保留具體訊息／參數。 |
| 63 | 成立。完整 payload 集中於 POLARITY_DECISION；舊採樣與 Manual 摘要不再重複完整 payload。取消對話框、選擇後失去 ownership／generation 或取消時新增 CANCELLED decision，不記為 CONFIRMED。 |
| 64 | 成立。to_dict 新增 manual_wiring_details，包含實際 diagrams、structures、red/black contacts 與 factor；個別舊圖與雙圖群組皆可重建。資料輸出整合端保存完整 PolarityDecision 至每張影像 metadata。 |
| 62（設定 UI 部分） | 補 GeneralSettingsDialog 取消／套用語言、PolaritySettingsDialog 保存失敗交易與重試、SMUSafetyDialog 保存後 service／下一次載入一致性直接測試；Recipe manager docstring 改為五頁。其他第 62 項子項由主代理處理。 |

協作介面：第 2 項新增 SMUComplianceError.readback（沿用 SMUReadback），觸發 compliance 先 safe_shutdown，再帶讀值拋出；輸出代理保存影像／部分曲線。三個原本無效的 Dark I-V 選項改為固定安全停止，保留欄位以讀取舊資料，移除可操作 UI，遷移時產生 review 提示。第 34 項提供 wait_for_emergency_shutdown，只有 shutdown 完成且 authoritative OFF 已驗證才回傳 True。第 1 項新增 schema 16 的 shared_dark_stabilization_s（預設 1 秒，0–3600 秒），及獨立可編輯欄位；實際 Dark 拍攝順序由輸出代理整合。

## 驗證

- 新增 `tests/test_safety_review_regressions.py`：24 項通過，涵蓋破損／非法匯入不覆寫、設定交易、UI、QThread 關閉順序、relay 重試、舊 signal、prepared wiring、取消稽核與 compliance 讀值保存介面。
- 安全／設定／Recipe／SMU 的 10 個相關模組合計 193 項通過（含上述 24 項）。
- Recipe workflow 另跑 12 項通過；inactive mode 與 AE Stop 相容性另跑 3 項通過。
- 完整 unittest discover、版號／manifest／備份與 Git 交付由主代理統一執行。以上是 mock／offscreen 驗證，硬體安全停止仍依實機 readback 回報，不把逾時或 UNKNOWN 當作成功。


後續政策更新：上述歷史第 21 項「未啟用參數不阻止執行」已由 V1.14.5 取代。保留在 Recipe 的值也必須有效；GUI 未啟用欄位的未保存文字仍沿用最後有效值。詳見 MUSE_REVIEW_V4.md 第 8 項。
