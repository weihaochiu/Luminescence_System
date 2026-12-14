# Muse 相機項目獨立核對（2026-12-14）

核對基準為第一批 V1.14.2（336fa91）之後的程式。修改限定相機控制、worker bridge、校準資料、溫度記錄及相關測試；版號、發布資訊與全套測試由主代理整合。

| 項目 | 獨立核對結果與處理 | 驗證與限制 |
|---|---|---|
| 4 | 成立：`_start_stream` 清除 ScientificFrameValidated，而開始量測立即取 snapshot。新增 `camera_preflight_wait.wait_for_camera_validation`，有界等待新影格、排除使用者輸入事件、禁止重入；主流程由主代理接入兩次並檢查 Emergency generation。 | 覆蓋重啟後立即等待、期限、取消及重入。預設等待 5 秒；錯誤或逾時仍由 preflight 阻擋，不捏造 ready。 |
| 10 | 成立：Stop/解析度設定失敗可能保留前一 stream 的驗證狀態。Stop 前先清掉驗證；解析度或串流啟動失敗清除 buffer、ROI 與 frame readiness、停止串流並顯示重新連線狀態。 | 選擇明確 fail-closed，不自動推測 SDK 半配置狀態可回復。故障注入測試驗證無舊 ready。 |
| 11 | 部分成立：RGB=4 fallback 已依 readback 區分，保留現有實作。真正缺口是 PullImageV4 的 SDK frame_info width/height 未比對。現在先核對 SDK 回報尺寸再解讀 buffer。 | 不以 buffer reshape 自證格式。V4 frame_info 無獨立像素格式欄位，格式仍依既有 MONO capability、16-bit pull 與 option negotiation；尺寸不符立即拒絕並通知 hardware-error signal。 |
| 12 | 成立：AE setter 後回讀失敗或不符會留下舊軟體 mode。所有 mode 寫入經共用 readback 同步；未知值/讀取失敗使用 Unknown，已知 0/1/2 反映真實 Manual/Continuous/Once，同步連續 AE 意圖。 | 覆蓋啟用實際為 0、停用實際為 1、getter 失敗。啟動期間保留使用者原先希望開啟 Continuous 的選擇，避免初始化暫時停用改掉預設。 |
| 13 | 成立：校準 identity 預期 policy=1、metering=100。一般套用校準 target 前會讀回並強制核對；校準 target mismatch 拋錯。fixed-gain Recipe 使用 policy=0，明確不套用 policy=1 的校準。 | 未校準預覽仍保留既有 non-blocking option 相容性；有校準時不可默默套錯。覆蓋 policy/target 不符與 fixed-gain 校準排除。 |
| 14 | 成立：手動設定的 UI 入口吞錯，bridge 可能拿既有等值繼續。新增會傳播原始錯誤的 verified 入口；手動、trigger、restore 驗證 gain 正整數與硬體範圍，Exposure/Gain 寫後核對。 | 覆蓋舊值等於要求但 SDK setter 失敗、Gain 越界、restore readback 不符。原 UI 入口保留顯示錯誤的契約。 |
| 19 | 成立：SDK CONV 事件不等於影格 DN 達標。bridge 鎖定 getter 後等待下一張相同曝光/Gain、同 stream/ROI 且具有效嵌入 metadata 的影格，以 Effective DN 的 ROI 均值驗證 target。 | 應用判定容差為滿刻度 5 個百分點，非宣稱 SDK 規格；記錄實際 DN、target、誤差、容差、sequence、timestamp。超差轉明示 FallbackClosestDN / SDK_CONVERGED_DN_MISMATCH；無新有效 frame 由既有總 timeout 決定。未假設 Gain 線性。 |
| 39 | 成立：ROI 寫入/回讀失敗後 AE mode 未恢復，另 AE 恢復失敗會抹掉已成功 ROI readback。失敗時嘗試回寫並核對原 ROI 後恢復 AE；成功 ROI 與 AE 恢復失敗分開記為 VerifiedAERestoreFailed。 | 無法驗證原 ROI 時不冒險恢復 AE；維持明確錯誤。覆蓋成功 rollback 及 ROI 成功、AE 失敗兩路。 |
| 40 | 成立：Close 前未 Stop、未廢止 generation、Close 例外吞掉。現在先失效 stream/AE generation、停止計時與 acquisition，再 Close；停止及 Close 例外記錄。 | 覆蓋 Stop→Close 順序與 generation 增加。若 native Stop 本身無法返回，Python 無法安全強制終止 SDK；不宣稱可恢復這類驅動死鎖。 |
| 41 | 成立：任意 UI error 都被當硬體錯誤、restore 未預約互斥。新增硬體錯誤專用 signal；disconnected、SDK timeout/trigger/error、拉幀失敗均終止 AE，單純 UI 設定提示不會。restore、trigger cleanup、AE cleanup 的 reservation 保留到 owner callback 完成，超時亦不讓新 capture 超車。 | 覆蓋一般 UI error 不取消、硬體錯誤取消、capture/restore 互斥與 cleanup timeout 後持續預約。內部 cleanup 允許原請求持有 ownership，無新增第二條 acquisition。 |
| 43 | 成立：根 JSON 非 dict、profile 型別/ROI/finite 不完整。新增 profile 結構、數值範圍、ROI、DN、布林、target mapping 與單調性驗證；跳過壞 profile，保留其他有效項。 | 覆蓋 root list/null、profiles null、壞 ROI、NaN 以及好壞混合；不覆寫損壞來源檔。 |
| 44 | 成立：CSV 開啟/flush/close 例外可中斷 session。I/O 錯誤後清掉 writer/stream 並嘗試 close；本 session 關閉 CSV logging，telemetry 仍可顯示、下次連線可重新建檔。 | 覆蓋 open 失敗可重啟、write/flush 失敗仍 close；錯誤沿用節流 logger。缺失 CSV 不被說成成功寫入。 |
| 55 | 成立：不同曝光/Gain 的 DN 差不能直接推論亮度衰退。欄位改為 RecipeAERawDNDeclined，另存 RecipeAEDNComparisonMeaning，明示未正規化且不等於照明衰退。 | 保留原始樣本與 DN；未以未驗證的線性 Gain 模型假造正規化輻射量。 |
| 60 | 成立：原 -273.15～1000°C 對本系統 telemetry 太寬。新增可設定 valid_range_c，預設 -100～150°C，metadata 記錄界限與 Application telemetry plausibility configuration 來源。 | repository SDK 只給 signed short 與 0.1°C，無 sensor 有效範圍；本界限明確是應用資料合理性篩選，非硬體額定操作範圍、TEC 設定或過熱安全控制。測試預設拒絕 200°C、可配置範圍允許。 |
| 61 相機部分 | 成立：startup getter 明細和 capability summary 重複，HRESULT 格式化遺失原訊息，frame-rate query 例外吞掉。明細降 debug，原始訊息保留，frame-rate 首次失敗記錄、恢復後才重啟記錄週期。 | 覆蓋原始 HRESULT 訊息保留、連續 frame-rate 失敗不洗版。error-center UI 由主代理處理。 |
| 62 AE 驗證部分 | 需區分：EL UI 先 constrained range、PL 直接傳硬體 range 看似不同，但兩者 `native_baseline_range_us → baseline_range_us` 都再次套官方限制，這部分不成立，不盲目重構。實際 EL/PL runner 結果驗證分歧由 output 代理新增共用 `resolve_capture_profiles` 修正。 | 相機 bridge、`begin_recipe_ae` 與 `verify_recipe_ae_configuration` 本來即共用；本次收斂 frame 驗證也是同一路徑，EL/PL 不各自複製。 |

相機新增回歸測試位於 `tests/test_camera_review_regressions.py`。既有 fake 的 PullImageV4 現在提供 SDK 尺寸，成功 AE fixture 提供事件後的有效影格；要求 500 ms 的 trigger fixture 原先宣告硬體上限僅 10 ms，已修正 fixture 的能力範圍，不放寬正式檢查。

測試：新增相機回歸 28 項通過；連同 timeout/ROI lifecycle/第一批安全回歸共 56 項通過。較廣泛相機相關套件執行 242 項，239 項通過，3 項 row-order 舊斷言因新增必要 Stop 清理而失敗；改為直接確認不得新增 Start 後，row-order 模組 6 項重跑全通過。repository 全套結果由主代理最終交付報告記錄。無實機相機連線測試，SDK 異常以可控制 fake 重現。
