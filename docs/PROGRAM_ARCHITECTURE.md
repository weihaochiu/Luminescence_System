# EL 量測設備控制程式架構

## 顯示旋轉、鏡像與精確框選測光（1.17.0）

- `PreviewRotationControl` 發角度及獨立雙鏡像 signal，`ImageView` 只轉換 `QGraphicsPixmapItem`；View transform 保持縮放／平移，獨立 scene ROI 維持水平／垂直。角度／鏡像變更重新投影固定 display rectangle 並更新既有 ROI signal；原始 QImage／scientific frame 不重採樣、不改寫。
- 方向狀態以原始中心為基準，正向矩陣為 `R(angle) * M(horizontal, vertical)`。UI 鏡像當前畫面的左右／上下；切換單一軸時反轉儲存角度的正負號，讓後續角度增減維持畫面左右旋轉方向。Qt base transform 在 item rotation 之後套用，因此 item rotation 使用 `sx * sy * angle`；兩個鏡像狀態、角度與按鈕由 signals 同步，blocker 防止重複 ROI 命令。0° 只重設角度。
- `preview_roi.display_roi_selection()` 反向套用旋轉及鏡像到四角，按原始像素中心以半開 scanline 產生 row spans。記憶體 O(image height)，無全幅 mask 或 float frame。`source_bounds` 僅是 envelope，`row_spans` 才是精確像素集合；`mean_effective_dn_selection()` 按位深／alignment 計算整數和與像素數，主視窗 DN 與 controller metering 共用。
- 旋轉後選區為原始長方形時使用原有 native AE；其餘由 `CameraController.set_display_auto_exposure_roi()` 先核對 SDK AE OFF，再安裝精確選區。寫入／讀回 native envelope 僅保留診斷與設備設定驗證，絕不以 envelope 驅動曝光。`_enable_sdk_auto_exposure()` 阻擋 mask 啟用期間的 native AE，防止雙控制器競爭。
- 純資料 `DisplayROIExposure` 處理 Exposure Preferred、有界比例步進、兩張相異新影格收斂與期限；controller 在拉取原始影格並保存 FrameExposureUs／FrameGainPercent 後驅動。缺失、舊設定或舊 stream 的影格不調參，所有寫入再讀回；讀回、限制或收斂失敗明確停止，禁止 native／外接矩形 fallback。
- 中央 `_disable_sdk_auto_exposure()` 同時取消回授。Recipe 正式接管清除 display mask，沿用原生原始矩形流程；`capture_metadata()`／`restore_exposure_state()` 可保存、驗證原尺寸並重建含雙鏡像旗標的 display selection 與模式。串流、解析度與關閉清除選區／回授，UI 角度及鏡像在當次程式保留。
- Metadata 分別標示有效 AutoExposureController／Mode 與 SDK 實際 Mode，包含 DisplayROI 的螢幕矩形、角度、mirror_horizontal／mirror_vertical、原始四角、envelope、pixel_count 及 sampling 規則；SDK calibration applied 在 display mask 下固定 False。存檔另記錄 DisplayRotationDegrees／DisplayMirrorHorizontal／DisplayMirrorVertical，明示 DisplayRotationAppliedToSavedPixels=False 與 DisplayMirroringAppliedToSavedPixels=False。
- 角度與鏡像控制置於框選左側，測光數值另列於下一行以保留窄視窗可讀性。語言切換只重畫標籤／tooltip，不能重新套用 ROI／啟動曝光。Recipe ownership 鎖定角度、鏡像與 ROI，取消進行中拖曳；逐張影格刷新不能重新啟用。正式量測結束恢復預覽時，`_clear_measurement_worker()` 依精確選區恢復，禁止僅恢復 envelope。

## SMU 手動即時參數更新（1.16.0）

- `SMUUIState.manual_live_editable` 獨立於輸出 OFF 時的 `manual_editable`，只開放已確認 Manual ON 的設定值與 Compliance。`ManualSMUPanel` 用單次 300 ms timer 合併已確認輸入；Enter／focus-out 立即送出。面板不接觸硬體，`live_update_requested` 由 `MainWindowDeviceMixin.request_manual_smu_update()` 路由到控制器；I/O 忙碌回 False 時合併重試最新值。
- `SMUControlManager.request_manual_update()` 使用既有單一 executor／I/O lock，沿用 session generation、已驗證 channel／relay、source mode 及 manual polarity factor。送出前驗證 requested／physical safety；worker 前後驗證 routing／authoritative OUTPUT ON，不改 ownership 或 OUTPUT、不重新執行極性流程。Stop／Emergency latch 在每次硬體寫入前重新檢查，failure 沿用 `_submit` 的 safe-shutdown；routing mismatch 保留 external-interlock fault。
- `SMUDriver.update_*_source_parameters()` 明確要求不切模式、不切 OUTPUT，基底拒絕不支援的 driver，禁止 fallback 到 configure。B2900 驗證模式、Compliance 與 level 讀回，降低 Compliance 時先限流／限壓、增加時先改 level，限制中間功率組合；既有 configure 與 Recipe sweep API 保持原行為。
- `command_applied` 代表硬體讀回確認後的最新成功值，供面板套用狀態與拒絕復原使用；實測 V／J 維持原監測來源。UI pending timer 在離開 Manual ON 及按停止時取消，舊 session 不會重送或重新開輸出。雙語提示及版本／更新說明沿用共用來源。

## V1.14.3 模組責任與失敗處理

- main_window_measurement 以獨立 preflight guard 防止驗證等待中的重入；camera_preflight_wait 允許排隊影格完成驗證，並核對 Emergency generation。
- configuration_recovery 集中設定復原提示與啟動 gate；Relay rescan 另有 operation lock 及 ownership guard。
- runner 在對應正式影像前取得 Dark；輸出檔先 staging，metadata 為完成標記。postprocessor 只追蹤本次 jobs、核對實際配對，失敗亦更新最終檔案清單。
- error_report_bundle 提供有界、遮蔽、主 log 優先的收集；handler lock 只用於 flush。對話框管理生成附件的失效與保留，不遞迴清除任意目錄。
- prepare_update 僅下載／驗證及準備 job；更新已授權且舊 GUI 安全退出後，update_runner 才安裝依賴、備份／替換與啟動驗證。update_launcher 限制 job／interpreter 範圍，損壞紀錄隔離保存。

## 異常路徑與安全閘門（1.14.2）

EmergencyManager 的執行中旗標獨立於 abort latch 與 generation，直到所有關閉動作及 completed signal 完成才釋放；期間 begin_operator_operation 拒絕建立新 token，重入 trigger 回傳 pending report。一般完成後仍由操作者明確開始下一次操作。

PolarityMeasurementResult.wiring_conflicts 交叉驗證達門檻的 Voc／Jsc 符號。GUI 停用矛盾組別，SMU 控制器對新選擇與沿用都再次核對，避免 UI 或舊選擇繞過檢查。

CameraCaptureBridge 在 deadline fallback 後先傳播 pending error；SDK TRIGGERFAIL／NOPACKETTIMEOUT 送入既有錯誤路徑。影格 metadata 例外立即完成 pending 並保留原例外。trigger capture active 直到 video mode 與 ROI 清理成功才清除。Runner 將目錄與 snapshot 初始化納入 safe_shutdown 的 finally 範圍。

## 事件證據優先的錯誤呈現（1.12.2）

`core/error_presentation.py` 將已清理的 `ErrorContext` 組成 `ErrorEvent.operator_summary` 與精簡行動說明，供 ErrorDialog 及 ErrorCenter 歷史共用。message_key 專用數值訊息優先；actual／exception 為觀測值，不用字串猜測硬體根因。operation 以雙語標籤配原始識別碼，未知識別碼保留原文。actual 清單於 ErrorContext 建構時逐項展開，最多 12,000 字元，超限明示截斷；其他欄位與密碼遮蔽沿用原有規則。

原始診斷匯出與 registry 代碼定義保留；通用 causes／solutions 只在標示用途的參考頁供查閱。事件歷史以 event_id 保留選取，刷新與語言切換不替換同代碼事件。GUI 呈現使用 PlainText，設備回覆不作 HTML 解譯。

`el_matrix_preflight.py` 在失敗發生時保留磁碟 GiB 比較、輸出路徑、相機超限值與 Relay 衝突資訊；不重新查詢硬體、不改動判斷／安全動作。主視窗關閉訊息補足既有失敗回覆，控制流程不變。

## 極性失敗數值訊息（1.12.1）

- `PolarityMeasurementResult.failure_translation()` 依量測快照的有效門檻產生低 Voc、低 Jsc 或兩者皆低的翻譯 key／數值參數；保留有正負號的讀值，Voc 換算為 mV。
- 手動 `SMUControlManager` 透過既有 `PolarityMeasurementError` → `SMUErrorEvent` → `ErrorReporter` 傳遞訊息，診斷附上當次設定快照。數值不從英文 exception 或序列化 log 反向解析。
- `ErrorEvent` 對這三種 MEAS-202 事件提供精簡建議並省略通用原因；`ErrorDialog` 隱藏空原因區。錯誤中心與複製診斷使用相同事件訊息，其他錯誤與安全清理不變。

## Recipe PL 與 AE 備援（1.12.0）

- Recipe schema 15 新增 `el_matrix.enabled` 與巢狀 `pl.oc`／`pl.sc`，舊檔 EL 開、PL 關。`recipe_pl.py` 管理 PL 模型與驗證，`recipe_pl_dialog.py` 建立獨立 PL 頁面。
- `recipe_pl_runner.py` 共用既有 runner 的相機、ROI、輸出與安全關閉。每通道 Dark I–V → EL → PL-OC → PL-SC；全部完成後收集實際 Gain／Exposure profiles，以各 profile 所需最大 Repeat 拍攝 Shared Dark。
- `LightService.recipe_illumination()` 將 Recipe 的單通道 ON／refresh 經 Qt owner 排至既有唯一串口 worker；保持手動設定、Recipe 鎖、取消／Emergency 優先與 fresh readback。PL-OC 驗證 SMU OFF／routing 全 OFF，PL-SC 只連目前通道並設 0 V／電流 compliance，檢查 PL 電壓與電流保護。
- `recipe_ae_fallback.py` 只接受影格有效 Exposure／Gain metadata，依 ROI Effective DN 與目標差選候選。bridge 在 CONVFAIL／timeout 時驗證並套用候選；硬體／ROI／設定錯誤及取消仍中止。正式輸出另計算實際 ROI DN。
- 共用 Dark 勾選框位於輸出分頁。Pixel CSV 支援 PL_OC／PL_SC，維持匹配 Dark 與 safe-shutdown gate；CSV manifest 以欄位聯集保存 EL／PL／備援紀錄。
- 規格與實機驗收限制見 [RECIPE_PL_CAPTURE.md](RECIPE_PL_CAPTURE.md)。

## Email 錯誤回報（1.11.0）

1.11.1：`ErrorReportDialog` 先讀取非空白的 `error_report/recipient`，否則使用 `DEFAULT_REPORT_RECIPIENT = Weihao.chiu@gmail.com`；不覆蓋已保存的其他地址，欄位維持可編輯。

- `ErrorEvent.event_id` 分辨同代碼不同事件，並加入既有 ERROR_EVENT log。`gui/error_report.py` 的 `ErrorReportController` 在 `reported` signal 上用 Qt AutoConnection 於 GUI thread 擷取應用程式視窗，錯誤展示前保存最近 log／immutable QImage copy，維持有界快取。無圖時明載原因，不重新拍攝冒充舊畫面；背景事件捕捉時間可能晚於事件時間。
- ErrorDialog 只在 controller 提供 callback 時顯示回報；Error Center 保留 exact event reference，不以 code 回查最近事件。設定選單提供最新事件入口；不修改既有硬體復原 actions。
- `core/error_report_bundle.py` 負責有界且遮蔽常見憑證的文字 log 快照、原子 ZIP 發佈、mailto 編碼與 MIME .eml／email.txt；`gui/error_report.py` 負責預覽、編輯、檔案剪貼簿與桌面程式開啟。ZIP／MIME／Git 版本查詢走 QRunnable；不讀郵件、不保存登入憑證、不自動寄送、不操作設備。
- 每筆 ZIP 在 AppData error_reports 的獨立時間資料夾內，檔名固定 code.zip。report.json 分別記錄事件時間、實際截圖時間、log 收集時間、版本／安裝 commit／工作目錄狀態與缺失／截斷；截圖可排除。磁碟 logs 可比事件更新，另附當時的近期 log。
- mailto 只帶文字；.eml 內嵌 ZIP、X-Unsent 僅為編輯提示。所有郵件客戶端都保留文字複製、檔案 URL 剪貼簿及手動附檔替代；UI 不把開啟草稿當寄送成功。語言切換更新介面，不覆蓋使用者編輯內容。

文件版本：1.12.2
對應程式版本：V1.12.2
最後更新：2026-12-14（UTC+8）

## Recipe 與手動自動曝光對齊（1.10.1）

`CameraController._start_native_auto_exposure` 是工具列、連續預覽及 Recipe 的共用 native 入口。Recipe 先驗證自己的目標／範圍／測光 ROI，再以 `configure_parameters=False` 啟動，避免被預覽參數覆寫。`camera_recipe_ae` 比對策略與測光百分比，已一致時 setup／restore 保留現有串流並略過相同選項寫入；只有選項需變更才停止配置及重啟。範圍一律在運行中寫入，必要重啟後重新套用 ROI 並驗證所有設定。

native callback 的 AE 成功／失敗通知帶有串流世代與 AE 操作世代，Qt owner thread 只處理當前操作的通知。每次 enable／disable 失效舊操作，防止沿用串流時誤收前次排隊事件。`RecipeAEStreamRestarted` 記錄是否重啟，方便與手動實機比對；正式拍攝仍須原生成功事件與設定驗證，timeout／CONVFAIL 不接受為收斂。

## GUI 軟體更新（1.10.0）

- 1.15.0 `gui/auto_update.py` 是獨立的唯讀啟動檢查與提示協調器。`gui.app` 在 show 後以 singleShot 啟動；daemon Python thread 只呼叫既有 `check_latest(timeout=5)`，透過 bounded Queue 回到 GUI timer，無 Qt／硬體引用，關閉不 join。12 秒期限隔離過晚結果。HTTP 中繼資料上限仍為 2 MiB。
- `update_check.ini` 使用 QSettings INI，記錄固定 24 小時節流、最後嘗試 UTC、快取與稍後提醒；在發出網路請求前保存時間，保存失敗不檢查。快取再次驗證 SHA／release schema，僅作提示；手動更新重新查詢，快取不能授權安裝。
- 1.15.1 提示改用 parent-owned 非模態 QDialog（show/setVisible，不呼叫 exec/open），不插入主畫面 layout；WA_ShowWithoutActivating 避免自動取得焦點。更新說明以 plain text 在通知視窗內展開。X／Esc 的 rejected 及「稍後提醒」均保存 24 小時延後；忙碌狀態只 hide 不延後，空閒再顯示；前往更新先延後提醒，避免手動更新視窗開啟期間重現。提示 gate 沿用 `operation_active()` 並加上視窗停用／隱藏、Emergency latch、光源忙碌、關閉與 pending update；未知狀態 fail closed。僅讀取 gate，不取得／釋放硬體 ownership、不清除 Emergency latch。既有更新器、下載、安全關機與安裝授權均不變。
- `core/release_info.py` 讀取 `release_history.json`，驗證遞減且不重複的三段版號、日期與雙語說明；主標題、關於及更新視窗均與 `gui.__version__` 對應。
- `gui/software_update.py` 擁有 modal 更新視窗、Qt thread-pool 工作、目前任務阻擋及 safe-exit handoff。網路／解壓／pip 不在主 Qt thread 執行。量測與後處理以 thread／worker 存在判定，不只檢查 hardware-active。
- `core/software_update.py` 固定 repository/main；先查 SHA，再讀取該 SHA 的版本歷史並下載相同 commit ZIP。限制下載／解壓大小，拒絕 traversal、Windows alias、symlink、重複路徑，檢查必要檔案、Python 語法及發佈清單雜湊。文字 SHA-256 正規化 CRLF/LF，支援 Windows Git 換行轉換。
- `release_manifest.json` 記錄本版受管理檔案。首次 BAT 安裝用它辨識本機修改；更新後 `.luminescence-install.json` 記錄實際 commit 與安裝檔案。只刪除前次安裝清單內且內容未變的舊檔；不觸碰未知使用者檔案／protected directories。Git checkout 禁止 GUI 安裝。
- `core/update_runner.py` 與所需純標準庫模組先複製到 AppData job/helper，等待已驗證關閉的 GUI process 真正退出；以 preimage＋持久化 journal 更換程式、更新環境指標、啟動新版。前置衝突／雜湊再次檢查，失敗還原程式與設定；未完成交易保留待復原標記。
- 只有正常 close 的 SMU、光源與 Relay 安全關閉通過才可啟動 installer；不允許透過強制關閉繞過。未曾連接 Relay 時視為不適用；曾有 session 而不能讀回關閉則阻擋。
- `main.py`／`run.bat`／`setup_and_run.bat` 進入純標準庫 `core/update_launcher.py`，先處理中斷復原及環境指標，再以 module 啟動 `gui.app`。app 用 QLockFile 防止同路徑的重複主視窗。
- 新版首次啟動停用所有設備自動連線，GUI 建構完成後寫帶 job token 的健康確認，並等待 installer 提交交易才解鎖；成功／復原訊息包含修改說明。這項健康確認不代表已完成硬體驗收。
- requirements 有差異時，在 AppData updates/environments 的永久路徑建立新 venv、安裝新版 requirements，舊環境保留。不能搬移已建立的 venv；`.luminescence-runtime.json` 指定啟動環境。
- `tools/check_release.py` 比較 origin/main 版號，禁止重寫已發佈歷史，建立／驗證發佈清單；依 AGENTS.md 每次程式交付必須執行。AppData 更新備份不受 repository 的 backup ZIP 輪替規則管理。

## GSP-4H 整合補充（2026-10-06）

資料流為 `LightPanel / LightSettingsDialog → LightService → ControllerWorker → LightController → QtSerialTransport → GSP-4H`。

- `gui/light_service.py` 管理主程式唯一的光源 session、延遲建立的 QThread、每通道最新值合併、原子亮度保存、安全命令優先排程與有界驗證等待。協定／探索／驅動直接共用 `tools/gsp4h_controller/`，不複製另一套硬體邏輯，也不建立獨立工具視窗。
- `gui/light_panel.py` 提供精簡 Sidebar 光源面板和設定選單的進階對話框；兩者共用服務。CH selection 只選擇編輯對象；重新翻譯與讀回更新採 QSignalBlocker，不送硬體命令。設定視窗關閉不關燈、不斷線。
- V1.15.2 主面板保留全機 enable／off，明示與單 CH 滑桿的範圍差別；四列同時呈現 state.brightness 與 mode 推得的輸出狀態，非光學量測。ready=False（包括斷線）一律標未確認；連線中顯示最近完成操作的讀回，無新增輪詢。滑桿繼續使用 levels，但名稱標保存值，另列所選 CH 的讀回／不一致提示，不在 Recipe 或重新連線時覆寫偏好。H/L 操作說明與既有錯誤／lock hint 並列。
- `LightService.set_level()` 拒絕時只透過既有 `_trace`／1500 行 deque 記錄 WARN 與 gate 狀態，不發 notice／failed／fault，不改排程、硬體命令及互斥／Emergency／shutdown/recovery 語意。
- `gui/main_window_light.py` 負責主視窗的初始化、設定視窗生命週期、SMU／Emergency policy 及中央錯誤 routing。光源錯誤使用 COMM-201／COMM-203；輸入／保存失敗沿用 CFG-101／FILE-201。
- 主程式保存至 AppData `light_brightness.json`；首次沒有設定時匯入 GenericConfigLocation 下 `Luminescence_GSP4H/brightness.json`，不改來源。QSettings 保存 canonical parity、啟動偏好、上次成功 PORT／轉接器序號，不保存自動 ON 命令。
- CH 自訂名稱以 QSettings `light/channels/{1..4}/name` 持久化，由 LightService 存取並發布 changed。LightSettingsDialog 的名稱欄位自動保存；LightPanel 透過 QSignalBlocker 原地更新顯示文字及 tooltip，保留選取及整數 itemData。名稱不參與串口命令、亮度 schema 或燈具連接判定。
- 普通 OFF 驗證模式 L 並保留四通道設定；Emergency OFF／退出驗證 L＋四通道 0；退出還須釋放串口並結束 worker。設定保存失敗不跳過硬體關燈，但取消退出以便重試保存。
- `verify_dark()` 在主 Qt thread 以有界事件迴圈等待新讀回，量測 thread 則以 signal＋Event marshaling；呼叫者不直接操作 controller。回傳 True 代表已驗證完成；未建立 session 是選配設備不適用，已有 session 斷線則不能以未連線當作安全成功。
- Recipe 啟動及 Manual polarity sequence 先鎖住光源、丟棄待送亮度／取消 ON，再驗證 L。Shared Dark／Dark I-V 與最終 safe-shutdown 再次驗證。量測中光源故障觸發 Emergency；UI 鎖住開燈、調光、連線及換設備，保留 OFF 路徑。
- Production safe-shutdown 增加 `gsp4h_light_off`，Runner／Pixel CSV gate 拒絕明確 False；未包含此欄位的歷史結果與既有 fake adapters 保持相容。既有 Relay 白光仍獨立用於 polarity，PL／Recipe 調光經專用 Recipe ownership 路徑操作同一光源服務。
- 共用原相機拍照入口、曝光／Gain 及影像輸出；一般影像 sidecar 增加 GSP4H requested/readback 診斷值，這些是設備設定而不是實測光強。

## 0. 雙語與中央錯誤架構

`core/i18n.py` 是所有 user-facing 文字的單一入口，從 `resources/locales/` 載入 `zh-TW`／`en-US` namespaced catalogs，以 `ui/language` 持久化並用 `language_changed` 通知可即時重譯的視窗。Recipe、Settings 與 ComboBox persistence 只使用 canonical data，不依賴顯示文字。

錯誤依賴方向為 `hardware/workflow failure → GUI/controller boundary → ErrorReporter → structured log + bounded session history + presentation`。`resources/errors/error_registry.json` 只保存穩定 code、subsystem、severity、recoverability、translation key 與 actions；`core/error_context.py` 建立有界且可序列化的 diagnostics；`gui/dialogs/error_dialog.py` 與 `gui/error_center/` 負責 UI。硬體層不匯入 PySide dialog，Critical definitions 不得包含 Ignore／Continue。

Registry action 不是裝飾性 metadata：Dialog 只有在 MainWindow/controller 提供該事件的真實 handler 時才顯示按鈕。沒有通用 Retry；Camera、Relay、SMU reconnect 各自 dispatch。Handler 回傳 True 只表示 request accepted／action started，不代表非同步硬體復原已成功。量測進行中不提供 reconnect。

SMU safety faults are identity-bound. An OUTPUT UNKNOWN fault can only be recovered by the same physical SMU that generated the fault. `SMUFaultIdentity` 保存 VISA resource、serial、manufacturer、model 與完整 IDN；serial 是強 identity，並要求 manufacturer/model 相符。同 serial/model 在重新插拔後允許 VISA resource 改變；同 resource 但 serial 不同必須拒絕。serial 不可取得時，只接受相同 resource 與完整非空 IDN 的保守 fallback。fault identity 在第一次 UNKNOWN/fault latch 後不可由後續錯誤覆寫，跨 transport unbind/disconnect 保留，且 `bind_driver()`、connection manager、pending reconnect target、connected callback 與 `recover_safety_fault()` 都各自重新驗證。

Runtime 語言切換由 `language_changed` 觸發集中 retranslation。所有 ComboBox 以 `QSignalBlocker` 保留 canonical `itemData()` 與 selection，retranslation 不送硬體命令、不改 Recipe／Settings／metadata。`InstrumentStateManager` 只發布 canonical state 派生的當前語言 snapshot，不保存長期翻譯狀態。

## 1. 文件目的

本文件是程式結構的主要依據，說明模組責任、依賴方向、資料流、安全邊界與新功能應放置的位置。修改程式架構時必須同步更新本文件；新增或變更使用者需求時必須同步更新 `REQUIREMENTS_LOG.md`。

本專案採「依職責拆分、避免過度零碎」原則。檔案大小是需要檢視的訊號，不是機械式拆分門檻。只有當功能具備獨立責任、生命週期、I/O 邊界或可單獨測試的介面時，才建立新模組。

## 2. 啟動與主要資料流

1. `main.py` 呼叫標準庫 bootstrap `core.update_launcher.main()`，處理更新復原／環境選擇後啟動 `gui.app.main()`。
2. `app.py` 建立 Qt Application 與 `MainWindow`。
3. `MainWindow` 建立相機控制器、SMU 連線／控制／監測服務與 Recipe Store。
4. 主畫面從 Store 載入通過驗證的 Recipe；EL Matrix 的 Sample ID 與 Area 由各 Logical Channel 保存。
5. 使用者確認無硬體動作的量測摘要後建立 immutable Measurement Snapshot，完整 preflight 在任何 OUTPUT ON／routing／capture 前彙整執行；worker 只讀 snapshot，主執行緒持續處理 Live View、Progress 與安全停止。
6. worker 依序執行全 Channel polarity、verified all-off、逐 Channel 執行 Dark I–V、EL Matrix 與 PL，再拍攝匹配的 Shared Dark；所有 exit path 共用 verified safe shutdown。
7. 只有 Runner 回傳 SMU OUTPUT OFF、routing OFF、White Light OFF、ownership released 全部成功後，才由 `pixel_csv_postprocessor.py` 從 RAW TIFF 產生 Pixel CSV；CSV 失敗不回寫或刪除硬體量測資料。

## 3. 分層與依賴方向

依賴方向固定為：

`GUI／協調層 → 應用服務與資料模型 → 硬體介面／檔案 I/O → 原廠 SDK`

下層不可反向匯入主視窗或 Recipe 對話框。數值分析模組不可依賴 Qt、相機 SDK 或 SMU，確保可在無硬體環境測試。

## 4. 模組責任

### 4.1 應用入口與主視窗

| 模組 | 單一責任 | 不應包含 |
| --- | --- | --- |
| `main.py` | 最小啟動入口 | UI、硬體或資料邏輯 |
| `app.py` | Qt Application 初始化 | 量測流程 |
| `main_window.py` | 主狀態、Recipe 協調、應用生命週期 | 大量 widget 建構、相機 SDK 細節 |
| `main_window_ui.py` | 主畫面、選單、工具列、狀態列、訊號連接 | Recipe JSON、相機 SDK 命令 |
| `main_window_devices.py` | 相機／SMU 連線、UI request routing、Live View、曝光拍攝、一般影像存檔 | SCPI、ownership、safety、polarity |
| `main_window_measurement.py` | Recipe worker 生命週期、Manual 啟動確認與 finally safety cleanup 接線 | SCPI、polarity calculation |
| `device_panel.py` | 左側相機、SMU 與有效 Recipe 清單 | 設備驅動與檔案儲存 |

`MainWindow` 使用少量 mixin 組合完整行為。Mixin 只用來分離大型 UI 類別的明確職責，不應再拆成每個按鈕或每個事件一個檔案。

曝光控制的 widget 狀態統一由 `main_window_devices.py::_update_exposure_control_state()` 決定。`ExposureMode` 與影像亮度目標驗證位於 `camera_exposure.py`；目前影像亮度的 0–255 preview 計算位於 `image_brightness.py`。`CameraController` 負責 SDK capability/status query 與 300 ms refresh，GUI 只呈現狀態並 routing 使用者命令。共用的相機連線／中斷函式不可直接覆寫 Exposure、Gain、影像亮度目標或套用按鈕的個別狀態，避免連線狀態與自動／手動模式互相衝突。

Live View Scientific DN／SDK AE Metering ROI 的資料流固定為：

```text
ImageView image-pixel ROI
 ├─→ scientific_frame_ready uint16 H×W frame
 │    → scientific_dn.mean_effective_dn_roi()
 │    → Live View ROI Mean Effective DN
 │
 └─→ CameraController public API
      → put_AEAuxRect(x, y, width, height)
      → get_AEAuxRect() exact readback verification
      → RisingCam SDK Continuous / Once Auto Exposure
```

- `ImageView` 只管理 scene overlay 與 viewport／scene／原始 image-pixel 座標轉換；overlay 不修改 QImage、scientific ndarray、capture pixels 或輸出檔案。
- MainWindow 只保存 controller 已建立的最新 scientific ndarray reference，不為每幀複製 full frame；ROI calculation 只建立 slice view，Effective DN 的 bit depth／right-left alignment interpretation 沿用 `scientific_dn.py`。
- `scientific_frame_ready` 與 `effective_dn_status_changed` 都會觸發 ROI refresh，以處理同一 frame 中 alignment status 較晚更新的 signal ordering；alignment unknown 時 fail closed 顯示無法判定。
- GUI 不得存取 private camera handle；AE rectangle requested／readback／mode／verification state 的 single source of truth 是 `CameraController`。只有 requested 與 `get_AEAuxRect()` readback 完全一致時才是 verified；write/readback/mismatch 失敗不影響 Scientific ROI overlay 與 DN 顯示，但 SDK AE 維持關閉並顯示失敗狀態。
- `NNCAM_OPTION_AUTOEXPOSURE_PERCENT=100` 固定代表 full active AE ROI average；active rectangle 是完整影像時才等同 full-frame average。Camera open、Clear ROI 與 resolution change 都明確設定並驗證 `(0, 0, current_width, current_height)`，且必須在重新啟用 AE 前完成。
- Whole-frame `MeanEffectiveDN` 保持 diagnostic 語意；`MeteringMeanEffectiveDN` 在 verified custom ROI 使用相同 Effective-DN ROI interpretation，在 full-image mode 等於 whole-frame mean。AE calibration、stability fallback 與 convergence record 只使用 metering mean，calibration schema 以 camera／resolution／alignment／AE ROI geometry 隔離 profile。
- 相同解析度保留 ROI；解析度變更、image clear 或 camera disconnect 清除 GUI ROI。ROI 不保存至 QSettings／Recipe／metadata，也不裁切 acquisition、正式量測或影像輸出。

Camera Temperature Monitoring 的依賴與資料流固定為：

`Nncam.get_Temperature() → CameraController.read_temperature_c() → CameraTemperatureMonitor → GUI / Chart / CSV / image metadata`

- Bundled SDK 回傳 signed 0.1 °C；`CameraController` 在相機 owner Qt thread 內除以 10 轉為 °C，其他模組不得直接 query SDK handle。
- 相機成功連線後以固定 1 秒 `QTimer` polling。`camera_closing` direct signal 必須先停止 timer、flush/close CSV、清除 latest sample，再關閉 SDK handle。
- Chart 只保留最近 30 分鐘（1800 samples）的顯示資料，但 session CSV 保存全部有效 samples。關閉 Chart 只隱藏 presentation，不停止 monitoring 或 logging。
- CSV 位於 AppData `logs/camera_temperature_YYYYMMDD_HHMMSS.csv`，欄位為 `timestamp,temperature_c`，timestamp 使用含 milliseconds 與 timezone 的 ISO 8601。
- 寫圖時只消費 `CameraTemperatureMonitor.metadata_fields()`。最近有效 sample 超過 3 秒即視為 stale；unavailable/stale 時省略 `CameraTemperature_C` 與 `CameraTemperatureTimestamp`，不寫 0 或 `None`。
- 一般 TIFF／PNG／JPEG／BMP 沿用既有同名 JSON sidecar；metadata I/O 不改變 image pixels 或 bit depth。
- 暫時 SDK error、invalid value 或 unavailable 為 non-fatal，當次 sample 跳過並在下一 interval 重試；缺少 `NNCAM_FLAG_GETTEMPERATURE` 時記錄一次 unsupported、顯示 N/A 並停止無意義查詢。

類別內不需要 instance 狀態的格式化 helper 必須明確使用 `@staticmethod`；其餘方法必須保留 `self`／`cls` 參數。`_format_exposure()` 由相機開啟、手動套用與自動曝光訊號共同呼叫，測試需驗證其 descriptor 綁定方式，不能只檢查函式內容。

### 4.2 Recipe

| 模組 | 單一責任 |
| --- | --- |
| `recipe_store.py` | Recipe dataclass、schema v15、Channel／Matrix／PL、明確舊版遷移／future rejection、Matrix safety 驗證與 Store |
| `recipe_dialog.py` | Recipe 管理對話框外殼、頁面導航與穩定公開入口 |
| `recipe_dialog_pages.py` | EL 等既有頁面與 widget 建構；PL 頁面由 recipe_pl_dialog.py 提供 |
| `recipe_dialog_logic.py` | 表單與 Recipe 雙向綁定、CRUD、驗證、摘要、JSON 匯入／匯出 |

`recipe_store.py` 即使較長仍維持單檔，因為 schema、遷移、驗證及時間估算共享相同資料不變條件。只有日後出現第二種獨立量測類型或 schema 遷移顯著增加時，才重新評估拆分。

### 4.3 相機、SMU 與輸出

| 模組 | 單一責任 |
| --- | --- |
| `camera_controller.py` | RisingCam SDK 包裝、相機事件、曝光／Gain、溫度安全存取與影像串流 |
| `camera_temperature_monitor.py` | 1 秒溫度 polling、latest snapshot、30 分鐘 rolling history、CSV session 與 non-fatal 錯誤處理 |
| `camera_temperature_chart.py` | Camera Temperature vs Time 呈現、目前值與 session min/max；不控制 monitor 生命週期 |
| `smu_base.py` | SMU 裝置與驅動抽象 |
| `keysight_b2900.py` | Keysight B2900 系列識別與連線驅動 |
| `smu_manager.py` | 背景 VISA 掃描、連線、狀態與安全中斷 |
| `smu_control.py` | ownership/output single source of truth、Manual/Recipe interlock、polarity、安全驗證與序列化命令 |
| `instrument_state_manager.py` | 合併 connection／ownership／operation／output，產生唯一的 GUI enablement policy |
| `smu_monitor.py` | 500 ms 非阻塞 readback 排程；Recipe ownership 時略過 polling |
| `smu_manual_panel.py` | CV/CC、setpoint、compliance、輸出按鈕與 readback 顯示；不匯入 driver／VISA |
| `measurement_control_bar.py` | 底部 context/actions 的單一 widget set 與 WIDE／STANDARD／COMPACT 重排 |
| `el_matrix_plan.py` | 無硬體依賴的固定順序、capture count、純曝光與 pre-run ETA |
| `el_matrix_preflight.py` | SMU identity/VISA、Relay mapping、Camera capability/format、輸出與磁碟空間的聚合式 preflight |
| `measurement_snapshot.py` | 遞迴 immutable Measurement Snapshot、canonical SHA-256 與原子落盤 |
| `el_matrix_runner.py` | 全 Channel polarity → 每 Channel Dark I–V → EL／PL 拍攝 → 匹配 Shared Dark；runtime watchdog 與共用 safe shutdown |
| `measurement_output.py` | RAW TIFF、Footer JPG、逐張 JSON，以及 atomic Pixel CSV writer |
| `pixel_csv_postprocessor.py` | verified safe-shutdown 後的 TIFF-based Pixel CSV、Shared Dark 配對、SHA-256 manifest、atomic status 與續作 |
| `el_matrix_hardware.py` | runner 到既有 SMU／Relay／Polarity／Camera authority 的安全轉接 |
| `camera_capture_bridge.py` | worker 等待既有 pull-mode stream 的下一張正式 frame；不建立第二 camera stream |
| `measurement_progress_dialog.py` | modeless progress presentation；不自行重算 measurement state |
| `measurement_output.py` | RAW TIFF、下方 Footer JPG、metadata／CSV 與安全檔名 |
| `responsive_layout.py` | logical width、available geometry、font metrics 與 DPI context 的 breakpoint 判定 |
| `image_io.py` | 一般影像與同名 JSON metadata 儲存；metadata 不修改 image pixels |
| `widgets.py` | 可重用的影像顯示與可收合區塊 |

原廠 `sdk/nncam.py` 與 DLL 視為 vendor code，不進行一般格式化或重構。

### 4.4 Standalone Ruler Scale Calibration

Ruler calibration 的依賴方向固定為：

```text
Standalone tester GUI / batch CLI
                 ↓
core.calibration.CalibrationService
                 ↓
ruler detector → rectifier → tick detector + digit recognizer → scale solver → overlay
```

- `core/calibration/` 是無 Qt、無相機 SDK、無 SMU／Relay／Recipe 依賴的 production-reusable 數值核心；正式整合只能呼叫相同 service，不可從 tester GUI copy/paste 演算法。
- `tools/ruler_scale_calibration_tester/` 負責 CameraController 接線、Image File I/O、diagnostic GUI、debug package、batch regression 與 repeatability presentation，不修改正式 Recipe sequence。
- Camera mode 只使用既有 `CameraController` 的 MONO16 `scientific_frame_ready`；tester 不直接存取 private SDK handle，也不建立第二 camera wrapper。
- Rectified `(u,v)` 只供 detection/OCR。所有 accepted tick center 以 inverse homography 回到 original image，再沿 original ruler axis fitting；`pixels/mm` 明確屬於 original stored image plane。
- Solver 先估計無單位的 `periodic_pitch_px`，再以 tick position/length/hierarchy 與 OCR 評估 1/2/5/10 mm `PhysicalPitchHypothesis`；只有 `tick_hierarchy_verified` 或 `ocr_verified` 才建立 `pixels_per_mm` 並 PASS，periodic geometry 單獨不得假定為 1 mm。
- OCR backend 是可替換 `DigitRecognizer`。pytesseract 是 tester optional dependency；Tesseract unavailable 時明確回報 diagnostic，不下載模型、不產生假值。OpenCV 因 reusable calibration core 直接 import，仍是 root mandatory dependency。
- quality score 是已定義的 engineering score，不宣稱 probability，且不得越過 physical-pitch correctness gate。GUI 的 Live View 與 frozen Captured input 分離；repeatability 僅由人工加入、使用 source identity 防重並可匯出 UTF-8 CSV。
- `local/generated/`、`local/datasets/`、`local/ocr_cache/` 是本機 evidence/data/cache boundary，必須維持 Git ignored。

### 4.5 Relay 控制邊界

| 模組 | 責任 |
| --- | --- |
| `relay_controller.py` | USB HID discovery／runtime connection、8-channel command、Group operation rollback 與 audit log |
| `relay_settings.py` | Device identity、Channel／Group schema、JSON persistence、Group channel conflict validation |
| `relay_settings_dialog.py` | `設定 → Relay 設定…`，提供 Channel／Group 編輯與維修用手動控制 |

### 4.6 Standalone Camera Linearity Qualification

`tools/camera_linearity_qualification/` 是獨立 GUI 與分析邊界。Camera mode 只透過既有
`CameraController`、`CameraCaptureBridge` 接收 MONO16 scientific frame；不得直接存取 private
SDK handle，也不得建立第二條 stream。`capture_plan`/`capture_runner` 負責 ordered Gain × Exposure、
setting readback、settling、frame-sequence barrier、guided LIGHT/DARK、safe cancellation/state restore 與
atomic TIFF/JSON/manifest。`image_loader`/`analysis`/`regression` 是離線數值層，`report`/`profile` 負責
CSV/PNG/Markdown 與 production-gated versioned profile。

此工具不得匯入或改寫 Recipe、SMU、Relay、EL Matrix runner、production output pipeline。
Pilot、Quick、synthetic/fake、缺 Dark/repeats 或非完整 PASS 的 profile 均維持
`profile_usable_for_production=false`；真實 RisingCam/平場光源驗證屬硬體 acceptance，不能由 CI 宣稱完成。

HID path 僅供當次連線使用，設定檔不保存 USB port、Windows location 或 path。主畫面白光控制只能呼叫 `RelayService.group_on/off("white_light")`；CH1／CH2 的單獨控制僅位於設定視窗。Group ON 部分失敗會對全部 member 嘗試 OFF rollback，Group OFF 則累積失敗但繼續操作後續 member。

### 4.7 Offline viewing-only batch HDR

`standalone/hdr_viewer/` 為獨立離線工具。`gui/offline_tools.py` 使用專案目前 Python 的
`QProcess.startDetached` 啟動 module，主工具列的啟動入口暫時隱藏。主程式不載入 HDR
數值層、不取得離線工具的相機／SMU／Relay ownership。仍支援根目錄與 standalone BAT。

- `scan.py`：TIFF/JSON inventory、metadata 驗證、MeasurementRunID／原量測資料夾辨識與
  run/sample/channel/commanded-J/Gain grouping；requested exposure 用於 Repeat bucket，actual exposure 用於逐張正規化。
- `processing.py`：逐曝光累積 Repeat、RAW alignment、未驗證線性假設的浮點加權合成、有效像素遮罩；
  `Correction` protocol 預留 dark/gain/flat-field seam；`tone_map` 只作用於顯示副本。
- `batch.py`：唯一新輸出目錄、逐組暫存／發布、版本及來源 SHA-256、JSON／CSV checkpoint，取消保留完成組別。
- `window.py`：獨立 QThread scan/generate、每 500 ms elapsed/ETA heartbeat、可取消的 lifecycle。

第一版始終 `quantitative=false`。後續校正介面實作不能自行提升此標記，須另有正式校正相容性、
數值驗證與定量輸出契約。各組觀看圖獨立映射，不能據顯示亮度比較電流密度／樣品。
主程式已移除的 `gui/auto_hdr.py` 等 acquisition HDR 模組仍不恢復。

## 5. Recipe 與 EL Matrix 邊界

- Recipe 的 `el_matrix.current_density_ma_cm2`、`gains_percent`、`exposures_ms` 與 `repeat` 是正式 capture sequence 的唯一來源。
- Recipe schema 不含 HDR；legacy `hdr` key 僅在讀取時忽略，重新儲存後不再存在。
- Execution Plan 與 runtime 都固定使用 Channel → Current Density → Gain → Exposure → Repeat。
- 量測快照保存當次完整 Recipe、相機／SMU／Relay 條件、正式執行順序與輸出設定。

## 6. SMU 架構與安全邊界

```text
MainWindow / signal wiring
├─ InstrumentStateManager → immutable SMUUIState
│  └─ ManualSMUPanel / DevicePanel (presentation only)
└─ Recipe worker lifecycle
              │
              ▼
SMUControlManager  ← ownership/output/operation state Single Source of Truth
├─ PolarityService ← UNKNOWN / confirmed factor Single Source of Truth
├─ SMUSafetyService
├─ SMUMonitor (500 ms request; skips RECIPE/busy)
└─ serialized I/O lock + one-worker queue
              │
              ▼
SMUDriver interface
              │
              ▼
KeysightB2900Driver ← instrument-specific SCPI
              │
              ▼
shared VISA resource / physical SMU
```

Manual 與 Recipe 在 `SMUControlManager` 互鎖。所有高階 output transition 經此層；Manual panel 不保存另一份 output/ownership state，也不建立 VISA connection。Manual Output 的 busy check、MANUAL acquire 與 enqueue 在同一個 state lock 內完成，busy rejection 不得 release 既有 ownership。`operation_state_changed` 將 READY、BUSY、OUTPUT_ON、RECIPE_LOCKED、EMERGENCY／SHUTTING_DOWN 與 FAULT 同步到 UI，控制層仍是唯一 authoritative state。

`InstrumentStateManager` 不取代底層 interlock，而是唯一負責 GUI policy：它把非同步連線生命週期與 control 的 ownership／operation／output／`output_confirmed_off` 合併成不可變 `SMUUIState`。`READY_MANUAL` 僅允許 `IDLE + READY + output_enabled=False + output_confirmed_off=True`；Manual 正常輸出使用 `MANUAL_OUTPUT_ON`，`IDLE + READY + OUTPUT ON` 等矛盾組合進入 `UNEXPECTED_OUTPUT_ON`，只開放安全 OFF／Emergency。`SMUControlManager.bind_driver()` 每次綁定或解除都發布完整 snapshot，避免 UI 保留上一個 session 的 BUSY、RECIPE 或 FAULT。Camera state 不輸入此 manager，因此 Live View、曝光或拍攝不會鎖定 SMU Manual。

啟動自動連線只選擇上次成功 serial、上次成功 VISA resource，或掃描結果中唯一受支援的 SMU；多台且無法判定時 fail closed，交由使用者手動選擇。受支援 B2900 driver 必須依序送出 `OUTPUT OFF`、以 `:OUTP?` 明確確認 False、設定並讀回確認 `:OUTP:ON:AUTO OFF`、將 source voltage/current 歸零，再次確認 OUTPUT OFF，才可發布 connected／READY_MANUAL；任何 driver bind／初始化失敗均關閉 resource 與 resource manager、清空所有 session 欄位並進入 connection ERROR。

`PolarityService` 預設為 `UNKNOWN`（factor `None`）。Manual setpoint 是 SMU 實體座標，直接送至儀器且不依賴 Polarity；Recipe setpoint 才是 Device 座標。EL Matrix 會先對每個 Channel 完成 Jsc／Voc determination 並保存結果，之後 Channel 重入時只在 verified OUTPUT OFF 狀態重套該 Channel 的明確 `+1` 或 `-1`。`set_confirmed_factor()` 為 idempotent assignment 而非 toggle；不得略過或沿用上一 Channel factor。

Dark I–V 使用專用的連續 Recipe sweep：必須在 confirmed OUTPUT OFF 時套用 NPLC 並完成一次 CV mode／Compliance 設定，然後只透過 verified source-level update 改變每點電壓，不得在掃描點之間重新 configure source mode 或 cycle OUTPUT。NPLC 在掃描後復原，所有完成與異常路徑均會驗證 OUTPUT OFF，且整段 Dark I–V 受連續輸出 watchdog 約束。

Emergency request 先設定 threading Event latch，再排入相同 single-worker queue 做 `safe_shutdown()`。Normal operation 會在 configure 前及真正送出 `OUTPUT ON` 前檢查 latch；最後一段 check／OUTPUT ON 與 Emergency latch transition 有明確同步邊界，因此 Emergency 之後尚未送出的 normal output 不會開啟。已在執行中的 blocking PyVISA call 不宣稱可被 preempt。Emergency shutdown 完整成功且 OUTPUT OFF 後才回到 IDLE 並清除 latch；failure 則保留 latch/錯誤並進入 FAULT。

Manual → Recipe 交接必須先完成 verified shutdown，釋放至 IDLE 後才允許 Recipe acquire。Recipe → Manual 交接先設 cancel latch 封鎖新 Recipe output、通知 worker cancel、關閉白光，再等待目前 I/O safe point 執行 verified shutdown；只有 `OUTPUT OFF` 明確確認後才回到可手動狀態。EL Matrix 的 Channel transition 使用 `recipe_output_off()` 保留 Recipe ownership，但仍要求 OUTPUT OFF readback 後才允許 routing break-before-make。

一般 disconnect 只有在 hardware query 明確回傳 OFF、ownership 為 IDLE 且 control 無 pending I/O 時才允許；True 或 `None` 均 fail-closed。`safe_shutdown()` 的固定順序為 `:OUTP OFF` → `:OUTP? == False` → source 歸零，並以 `output_confirmed_off`／`last_shutdown_ok` 區分完整成功與失敗；query 為 ON、UNKNOWN、exception 或任何 `safe_stop()` failure 都不得宣告安全，必須進入 FAULT。

Identity-bound recovery 的唯一成功路徑為 `UNKNOWN detected → identity latched → transport disconnected → reconnect same physical SMU → OUTPUT OFF readback → Relay routing OFF verification → White Light OFF verification → clear fault identity/latches → IDLE/READY`。找不到 target、掃描結果為零或多個、serial/model mismatch、reconnect failure、OUTPUT 非 OFF、Relay verification failure、White Light verification failure，任何一項都保留原 fault identity、FAULT ownership 與 global output lock。普通 connect／startup auto-connect 不可選擇另一台 SMU；pending reconnect request 失敗時只清除 pending operation，不清除 persistent fault。

目前 fault identity 與 UNKNOWN latch 僅存在 process memory。Repository 尚無可沿用的 atomic persistent hardware-fault journal，因此本次不以 QSettings 草率新增 crash-recovery state；若 application 在 unresolved fault 時被強制終止或斷電，重新啟動後不會恢復該 latch。這是已知 remaining risk，實體設備仍須由 operator 面板確認 OUTPUT OFF。

Readback 由 `SMUMonitor` 的 Qt timer 觸發，但實際 query 在控制層的單一 worker 執行；I/O lock 同時涵蓋 Manual、Recipe、readback 與 shutdown。Recipe ownership 或 busy 時不排入 readback，避免 critical command 中插入 query。B2901BL 實機已確認 OUTPUT OFF 時送出 `:MEAS:VOLT?` 會自動開啟 Source Output，因此 periodic readback 採 OUTP-first：先查 `:OUTP?`，OFF 時禁止 voltage/current/compliance measurement；只有 `MANUAL + OUTPUT_ON` 才量測。其他 OUTPUT ON 組合只發布 output 狀態，保留既有 `UNEXPECTED_OUTPUT_ON` 復歸流程。

V1.5.2 修正 B2901BL readback auto-output：OUTP-first、OUTPUT OFF 禁止 `MEAS:*` polling、B2900 auto-output 明確停用並讀回確認；Recipe、Polarity 與 `UNEXPECTED_OUTPUT_ON` 安全狀態不變。
V1.5.1 修正 Manual 實體座標、矛盾 readback 復歸、verified shutdown、雙向安全交接與單一 UI snapshot；V1.8.1 完成 EL Matrix polarity、Dark I–V、snapshot、preflight、watchdog 與輸出閉環。

## 6.1 Responsive GUI 邊界

- `MeasurementControlBar` 只建立一批 widget；layout mode 變更時只重新配置 grid row／column，不複製 signal 或資料狀態。
- breakpoint 集中在 `responsive_layout.py`，輸入為 Qt logical window/content width、screen available geometry、font metrics；`devicePixelRatioF()` 保留為目前 DPI context，不以 physical resolution 硬編碼條件。
- runtime FontChange／ApplicationFontChange／StyleChange／screenChanged 會呼叫 `MeasurementControlBar.refresh_metrics()` 並重新選擇 layout mode。
- WIDE 以單列為主，STANDARD 分離 context/path/actions，COMPACT 採逐列 context 加固定可見 actions。Browse、Start、Stop、Emergency Stop 在所有模式均存在且不進入 scroll area。
- Device Sidebar 與 Live View 使用 `QSplitter`；sidebar 只有 minimum/default width，沒有 fixed width。Sidebar 本身沿用 `QScrollArea` 以支援低高度視窗。
- Save Path 的實際 `QLineEdit.text()` 永遠保存完整字串；顯示空間不足時由 QLineEdit 水平捲動，tooltip 同步完整路徑。

## 7. 新功能放置準則

1. 先在 `REQUIREMENTS_LOG.md` 建立需求 ID、驗收條件與狀態。
2. 判斷功能屬於 UI、協調、資料模型、硬體、數值算法或輸出 I/O。
3. 優先擴充既有高內聚模組；只有責任與生命週期明確獨立時才新增檔案。
4. 若既有檔案接近 500–600 行，需人工檢視是否混合兩個以上職責，但不可只因行數拆分。
5. 新模組名稱必須反映功能職責，不使用 `utils2.py`、`misc.py` 或無語意名稱。
6. 公開匯入路徑如需搬移，應保留相容轉接，避免既有測試與外部呼叫立即失效。
7. 完成後更新架構文件、需求狀態、README 版本紀錄及測試。

## 8. 相機溫度功能預定位置

尚待實作的溫度監控應採一個獨立但完整的 `camera_temperature.py`（名稱可在實作時確認），負責：SDK 溫度讀取、固定週期採樣、時間序列緩衝、CSV／log 寫入與對外訊號。Trend chart 的 widget 可放在同一功能模組或現有 UI 模組中，取決於是否可獨立顯示；不得把 SDK polling、圖表與 metadata 寫入全部塞回 `main_window.py`。

溫度資料對外提供後，由一般影像存檔與未來量測快照模組寫入每張影像 metadata，避免多個模組各自重複查詢 SDK。

## 9. 驗證策略

- `python -m compileall -q gui tests`：所有 Python 檔案語法檢查。
- `python -m unittest discover -s tests -v`：EL Matrix、Recipe schema、量測快照、UI 結構、輸出與模組邊界。
- Windows 實機驗證：RisingCam 連線、Live View、曝光／Gain、一般拍攝、VISA 掃描與 B2900 安全連線。
- Ruler calibration：scale/scale-bar math、missing/false/noisy tick robust fit、OCR sequence outlier、0/30/90/135/180/270° synthetic ruler、no-ruler/no-tick/OCR-unavailable failure regression；synthetic 結果不可替代實際相機＋鐵尺 acceptance。
- 涉及 SMU 輸出的版本必須另建硬體模擬、錯誤注入與緊急停止測試；race test 使用 Event／Barrier 控制 timing，不以 sleep 猜測 configure 與 OUTPUT ON 的時序，也不能只依賴 GUI 手動測試。


### 低訊號極性接線備援（V1.13.0）

`SMUControlManager._resolve_low_signal_polarity()` 同時供 Manual worker 與 Recipe polarity 使用，僅在有效樣本代表值低於門檻時呼叫 `PolarityWiringBridge.select()`。主執行緒建立四圖單選視窗，工作執行緒透過 Event 等待並每 50 ms 檢查取消；等待不持有 I/O lock，Stop／Emergency 可立即使請求失效。GUI 不直接操作儀器。

四張圖以 QPainter 繪製，與 WiringChoice 的層序、線色及 factor 共用資料來源。確認前後驗證 OUTPUT OFF 與 operation owner，Manual／Recipe adapter 再驗證 routing；取消 Recipe 使用 MeasurementCancelled，Manual 走既有安全停止。原始 Jsc／Voc／settings／failure_reason 保留，手動選擇及確認時間附加在結果；來源標記 MANUAL_WIRING，automatic_validity_result 保持 INVALID，不將低訊號宣稱成有效自動量測。


### 極性判斷檔案紀錄（V1.13.1）

`SMUControlManager._log_polarity_decision()` 統一輸出 POLARITY_DECISION 單行 JSON，沿用 gui.app 設定的 INFO RotatingFileHandler（logs/luminescence_system.log）。共用解析入口先記錄自動結果；僅在手動選擇通過取消／輸出／白光檢查後另記手動結果。workflow 區分 Manual／Recipe 操作，polarity_source 區分自動／手動判斷，不將兩者混用。CONFIRMED 是判斷狀態而非輸出狀態；未判定方向為 null。沿用既有原始量測與輸出紀錄、檔案輪替及 Log ZIP 匯出，無另建檔案路徑。


### 接線選擇的量測範圍（V1.14.0）

`WiringSelection` 將接法與 CHANNEL／MEASUREMENT 範圍一起由 GUI bridge 傳回控制層，單純字串回呼保留 CHANNEL 相容行為。`PolarityWiringSession` 由每次新建的 ELMatrixHardwareAdapter 擁有，僅保存成功確認且範圍為 MEASUREMENT 的接法、來源通道與確認時間；不存入共用 SMU manager、Recipe 設定或跨次全域狀態。Manual 每次解析使用獨立 session。

各通道仍執行自動量測，只有 needs_wiring_selection 時才沿用 session；確認與沿用都通過取消、owner、OUTPUT OFF 與白光關閉檢查。每次產生的新結果保留本通道樣本，附上 manual_wiring_scope／manual_wiring_origin_channel／manual_wiring_reused，統一寫入 Log。自動成功保持原方向，其他品質與硬體失敗仍中止。

ROI adapter 在定位期間共享 session。正式量測建立全新 adapter，再從同次不可變 snapshot 的 ROISelection.polarity 內已完成之 MEASUREMENT 結果還原 session，使未準備通道亦可沿用。下一次量測重建 adapter 與快照，舊 session 不再被使用；取消或失敗不啟動正式量測。


### 相同極性的接線圖分組（V1.14.1）

`WIRING_CHOICES` 及 WiringDiagram 繪圖維持原本四圖資料。`WIRING_GROUPS` 依 diagram_indices 將 (0, 2) 與 (1, 3) 分組，接點與 factor 由原圖資料取得；GUI 每組只提供一個 radio，選取回傳 red_n 或 red_p，scope 獨立保留。控制層接受群組 key 並相容舊版單圖 key，沿用原方向、安全驗證與 session 生命週期。

群組選擇無法區分 N-I-P 與 P-I-N，因此 Log 的 wiring.structure 明確為 null，另寫 group、diagrams 與 structures 列表；舊單圖 key 維持既有 structure 紀錄。結果與同次 ROI 快照使用 group key，後續通道沿用仍逐通道保留實測資料。
# 1.14.4 安全邊界補充

- 原生相機 callback 的硬體錯誤直接送入 CameraCaptureBridge 的鎖定 request 狀態，不執行 SDK 或 widget 操作；GUI 訊號仍排隊。交付結果在 cleanup 後再次檢查錯誤。
- 關閉 worker 前先設 SMU Emergency latch 並嘗試光源與路由 OFF；短等待與 close guard 避免等待 30 秒才提出安全要求。
- 復原設定存檔先保存原始 bytes；無法備份時拒絕替換。詳細判定見 MUSE_REVIEW_V4.md。
# 1.14.5 更新與控制復原

- SMU Emergency 以同一 lock 預留 submission、設定 latch 並清除 completion／舊成功狀態；提交失敗釋放 reservation 但保留輸出禁止，可重試。
- 更新 bootstrap 在 pending 資料不可信時阻擋 GUI；helper hash 只驗內容一致性，不等同獨立簽章。recovery_failed UI 維持停用，不以 rolled_back 顯示。
- 相機 maintenance 逾時不釋放排隊的 SDK 工作；每次新量測建立新 bridge，重新連接前必須讓 owner 工作結束，卡死需重啟。


### V1.14.6 輸出與分享邊界

- `output_atomic` 驗證 append CSV 欄位並處理空檔；支援的 POSIX 系統同步 rename 後目錄。capture 以 pending notice 記錄發布清單，metadata 最後發布，完成才移除 notice；仍不是多檔交易，Windows 不宣稱目錄 fsync 保證。
- Pixel CSV 以 measurement manifest 的 capture 清單為準。Dark provenance 去除完全相同列但保留不同用途；manifest 保留原子全檔重寫，O(n²) 為已知長跑限制。
- `core.export_redaction` 僅用於分享輸出，本機與量測原始稽核資料不變；文字規則不保證截圖、檔名與無標籤識別資訊匿名。Log ZIP 含完整省略 inventory，報告輪替寫入 log。
