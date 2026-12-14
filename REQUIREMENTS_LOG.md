# Requirements Log

## V1.14.2 靜態檢查修正第一批（2026-12-14）

- 獨立核對 Muse 第 5、6、7、9、22、42 項並補回歸測試；完整核對進度見 [檢查紀錄](docs/MUSE_REVIEW_20261214.md)。
- 低訊號接線選擇／沿用必須符合另一項有效 Voc 或 Jsc 方向；矛盾選項停用，後端同樣阻擋。
- Emergency 執行期間阻擋新操作及重入；AE 同時逾時與硬體錯誤時保留硬體錯誤，trigger cleanup 失敗仍可重試。
- 影格 metadata 例外立即回報；初始化輸出目錄／snapshot 失敗仍安全關閉硬體。

## RECIPE-PL-001 — PL-OC／SC 與 AE 最接近 DN 備援（2026-12-14）

- 使用者逐項確認後實作：EL 後新增 PL 分頁，單光源 CH／強度、開燈與切換等待（各預設 1 秒）、OC Relay 全斷開、SC 接通目前通道並以 SMU 輸出 0 V，PL 同頁設定保護。
- EL／PL 有獨立拍攝開關及停用反灰；EL、PL-OC、PL-SC 的曝光參數與 AE 獨立，共用 EL 預覽設定的待測通道 ROI。PL 單獨拍攝仍先用 EL 設定 ROI。
- 舊檔缺少 PL 時關閉 PL，EL 預設維持開啟；schema 15。EL／PL 都關閉時可只執行 Dark I–V／極性量測。
- 每待測通道依啟用項目執行 Dark I–V → EL → PL-OC → PL-SC；PL 完成後關燈。共用 Dark 設定移至輸出分頁，全部影像完成後依實際曝光／Gain 去重，拍足各組最大 Repeat，保留 ROI／解析度／Repeat 匹配。
- AE 未收斂／逾時且設備與候選正常時，使用本次有效影格中最接近目標 DN 的曝光／Gain；記錄 FallbackClosestDN、原因、最佳 DN、候選參數與正式影像 DN，不冒充收斂成功。無有效候選、通訊、設定、復原及安全異常仍停止。
- 本次不開發或修正 HDR。開工既有 HDR／Email 錯誤回報修改保留，原始 staged／unstaged 與未追蹤內容另保存於 local/recipe_pl_20261213 的本機快照；不混入自動提交／推送。
- 詳細規格與硬體驗收範圍：[RECIPE_PL_CAPTURE.md](docs/RECIPE_PL_CAPTURE.md)。完整 `.venv\Scripts\python.exe -m unittest discover -s tests -v`：1051 項中 1050 通過、1 因 Windows symlink 權限略過，0 failed／0 errors，原生 exit 0。紀錄：`local/recipe_pl_20261213/full_tests.log`。版號／歷史／manifest、編譯與差異檢查通過；已檢視 EL／PL 啟用及停用、SC 參數與共用 Dark 六張 Qt 畫面。實機驗收仍待完成。

## ERROR-EMAIL-002 — 設定預設收件信箱（2026-11-23）

- 驗證完成：相關測試 88 項，87 通過、1 略過；完整測試 1026 項，1025 通過、1 因 Windows symlink 權限略過，原生 Python exit 0。紀錄：`local/error_report_recipient_related_20261120.log`、`local/error_report_recipient_full_20261121.log` 與 `local/error_report_recipient_exit_20261121.txt`。

- 使用者指定錯誤回報收件信箱為 `Weihao.chiu@gmail.com`；修正版號 1.11.1。
- 無設定或保存值為空白時自動帶入此地址，保留已保存的其他地址與使用者修改欄位的能力；不登入帳號、不自動寄信。
- 維持既有未提交修改與 staged 狀態，停止自動 commit／push。

## ERROR-EMAIL-001 — 通用 Email 錯誤報告與複製附件（2026-11-20）

- 最終驗證：相關測試 87 項，86 通過、1 因 Windows symlink 權限略過；完整測試 1025 項，1024 通過、1 略過，原生 Python exit 0。紀錄：`local/error_report_related_20261120.log`、`local/error_report_full_verified_20261120.log`、`local/error_report_full_exit_20261120.txt`。中英文視窗已以離線模擬截圖檢查；尚未以真實信箱寄送。新增 GUI 測試在 Qt runtime 存活時清理視窗與剪貼簿，避免退出階段的原生異常。

- 使用者要求以「錯誤編號.zip」打包 log、出錯畫面、錯誤代碼，提供已填好標題／內文／附件的郵件，並支援複製至自行開啟的任意郵件軟體。
- 新功能版號 1.11.0。ErrorEvent 有獨立 event_id；錯誤視窗、錯誤中心 Session History 及設定選單均可準備回報。相同錯誤代碼以獨立時間資料夾隔離，不覆蓋舊 ZIP。
- 回報介面讓使用者先自行登入慣用信箱；收件者可編輯並保存，未猜測私人收件地址。程式不取得密碼、郵件 API 憑證、不呼叫寄送。
- 在 GUI 收到事件時保留應用程式畫面與近期有界 log，捕捉時間與缺失原因明載；不把回報按鈕點擊後的新畫面冒充故障畫面。保留 20 筆／圖片總計 32 MiB；每筆近期 log 最多 262144 字元。磁碟 log 在壓縮時收集、遮蔽常見憑證、每檔 2 MiB／總計 8 MiB／32 檔，記錄截斷與缺失；不修改原始檔。
- 使用者可預覽／排除截圖、編輯訊息、複製收件者／標題／內文／ZIP 檔案、開啟報告資料夾。ZIP 與 email.txt 保存在 AppData error_reports；可另建內含 ZIP 的 email.eml。
- mailto 不保證自動附件；.eml 不保證可編輯。若郵件軟體不支援，使用複製或附加檔案路徑。只表示草稿已準備／開啟，不宣稱已寄送。收集資料／啟動郵件皆不得操作硬體。
- 開工時 main 已有既有 HDR／文件未提交內容，保留 staged 狀態並停止自動 commit／push；本次未建立 branch 或 PR。真實信箱登入、檔案貼上與寄送仍需現場驗收。

## HDR-FOLLOWUP-001 — HDR 相關追蹤暫時關閉（2026-11-19）

- 使用者指示：「關於 HDR 的都先關閉」。所有 HDR 專屬 issue／待辦暫時關閉，移出目前 follow 清單，待使用者明確要求後再重啟。
- 範圍包含 HDR-VIEW-001、真實 EL 資料驗收、HDR 校正／定量升級、主程式 HDR 入口，以及既有 5 個 staged HDR 修改的提交／發佈追蹤；CLQ-001 僅暫緩 HDR 分析相關部分，其餘相機線性驗收繼續追蹤。
- 此狀態代表暫緩，不代表驗收通過；既有實作、測試結果與歷史需求保留。既有 staged 修改保留原狀，本次僅更新需求紀錄。

## RELEASE-REVIEW-001 — Recipe AE／GUI 更新整合推送檢查（2026-11-14）

- 使用者授權重新檢查兩部分程式，確認無問題後推送 GitHub main。複查 native AE 啟動／事件隔離／設定還原，以及更新版本來源、固定 SHA 下載、雜湊驗證、安全關機交接、安裝與失敗復原，未發現需阻擋本次發佈的問題。
- 版本 1.10.1；待提交快照排除既有 5 個 staged HDR 修改，以該快照重建訊息清單及 release manifest，防止未提交內容混入 GUI 更新雜湊。
- 快照相關回歸 216／216 通過；完整 `python -B -X faulthandler -m unittest discover -s tests -v` 共 1003 項，1002 通過、1 因 Windows symlink 權限略過，exit 0。紀錄位於 `local/push_review_related_20261114.log`、`local/push_review_full_20261114.log`。推送前須備份最新 origin/main、確認 backup 不被追蹤，並驗證 Git 封裝的實際套件。
- 未以實機量測或真實網路安裝取代模擬；原 3×3 Recipe 的現場收斂仍需驗收。既有 HDR 修改保留在本機，不納入本次提交。

## RECIPE-AE-ALIGN-001 — 對齊手動自動曝光（2026-11-14）

- 使用者要求先對齊 Recipe 與手動 AE，避免只延長逾時。修正版本 1.10.1，共用 native SDK 啟動入口；策略／測光參數已一致時保留串流，只有差異需要停止配置才重啟，還原採相同原則。
- 保留 Recipe 目標、Stops 衍生範圍、既有 Gain 搜尋範圍與各 Channel ROI；啟動及成功結果皆驗證設定，失敗仍停止。新增 AE operation generation 隔離前次已排隊事件，並記錄 `RecipeAEStreamRestarted`。
- 本次不調整 timeout；硬體發光／目標可達性、原生 SDK 收斂與實機穩定性仍須以相同條件驗收。既有未提交修改保留，不自動 commit／push。
- 驗證：相關回歸 186／186 通過；完整 `python -B -X faulthandler -m unittest discover -s tests -v` 1003 項中 1002 通過、1 因 Windows symlink 權限略過，程序 exit 0。首次完整測試發現關於視窗測試寫死 1.10.0 修改文字，改為驗證當前發佈紀錄的雙語內容後，相關及完整重跑通過；未放寬 AE 收斂條件。版號／歷史／發佈雜湊及 diff 檢查通過。紀錄：`local/recipe_ae_align_related_20261114.log`、`local/recipe_ae_align_full_retry_20261114.log`；非實機驗收。

## UPDATE-001 — GUI 自助更新與每次升版（2026-11-14）

- 實作「說明 → 檢查更新」、目前／遠端版號與各新版修改說明；關於同步顯示本版變更。每次程式交付都必須遞增版號並補齊 `release_history.json` 中英紀錄。
- 下載鎖定 GitHub main commit、驗證發佈清單、依賴預先準備、安全關閉後外部安裝、失敗復原及中斷啟動復原；更新後首次啟動不自動連設備。
- 保存 Recipe／設備設定／校正／量測資料與舊環境，禁止覆蓋已知本機修改；量測／拍攝／校正／後處理阻擋更新。首次取得 GUI 更新版仍使用原 BAT。
- 詳細規格與架構見 docs/REQUIREMENTS_LOG.md、docs/PROGRAM_ARCHITECTURE.md；本次升至 1.10.0。使用者指定保留原 staged HDR 入口隱藏修改，這次不 commit／push。
- 驗證：相關 76／76 通過；完整 `python -B -m unittest discover -s tests -v` 996 項，995 通過、1 因 Windows 不允許建立 symlink 而略過，無 failures／errors。首輪既有 SMU 300 ms debounce／350 ms 固定等待測試失敗；未修改該 SMU 程式或測試，單獨重跑及完整重跑均通過。另已檢視中英文更新視窗及關於畫面，發佈版號／雙語歷史／297 個檔案雜湊檢查通過。測試包含真正外部 installer 程序及中斷復原，但使用模擬程式與設備，不代表實機／真實網路升級已驗收。

## OUTPUT-COLORBAR-001 — 右側直式灰階色階條（2026-11-04）

- 使用者確認需求是像素數值對應顏色的 colorbar，選擇右側直式、沿用目前灰階；以不遮擋影像為原則，不是實體長度比例尺。
- EL／Dark 單色 Footer JPG 在右側增加獨立白色圖例區，上白下黑，刻度對應現有顯示映射；完整 ROI 放在 `(0, 0)`，不縮放、不遮擋。極小 ROI 只增加外部留白，下方保留量測資訊。
- 已知 alignment 使用 Effective DN 與 sensor 完整範圍；未知 alignment 明確標為 Container DN，與原有 16-bit container fallback 一致。各張不依亮度自動拉伸；TIFF、一般 PNG／JPG、Pixel CSV 與量測硬體流程不變。
- `FooterColorbar` 記錄數值域、映射、刻度與幾何資訊；RGB 不套用單一灰階圖例。JPEG 灰階為 8-bit 顯示副本，精確數值保留於 scientific TIFF／CSV。
- 詳細規格見 [Recipe 各 Channel ROI](docs/RECIPE_CHANNEL_ROI.md)。使用者後續授權再次驗證並推送至 GitHub main；只提交本次色階條的 7 個檔案，既有 HDR 工具列隱藏的 5 個 staged 修改保留且不納入提交。推送前依規則備份最新 origin/main。
- 驗證：新增色階條測試 8／8、相關回歸 114／114、完整 `.venv\Scripts\python.exe -m unittest discover -s tests -v` 854／854 通過（0 failures、0 errors、0 skipped）。編譯與 `git diff --check` 通過；已檢視正式輸出函式生成的 640×480、160×900、900×80、2×2 synthetic ROI 圖片，原圖區與外部圖例不重疊。未進行硬體拍攝驗收。

## RECIPE-RELEASE-001 — ROI 與自動曝光整合推送前驗證（2026-11-04）

- 使用者授權將 Recipe 自動曝光／Gain／Stop 與各 Channel ROI 一併更新至 GitHub main；既有 HDR 工具列隱藏的 5 個暫存修改不納入本次提交，保留內容與原暫存狀態。
- 最新相關回歸 **179／179 通過**；完整 `.venv\Scripts\python.exe -m unittest discover -s tests -v` **846／846 通過**（0 failed、0 errors、0 skipped）。先前光源 GUI worker 逾時測試在未修改該工具與測試的情況下，單獨及完整套件重跑均通過。
- `compileall -q gui tests` 與 `git diff --check` 通過。以下各功能的先前失敗紀錄保留作歷史證據，以本節的最新完整回歸結果為準。實際 RisingCam、白光與 SMU／Relay 量測仍需實機驗收。

## RECIPE-ROI-001 — 各 Channel ROI 與裁切輸出（2026-11-04）

- Recipe 開始前開啟 Relay 白光，依啟用 channel 框選，固定 CH1→ROI1 至 CH4→ROI4；非連續 channel 不重新編號，1～4 channel 各選一次。
- ROI 僅屬本次量測並納入不可變 snapshot。每 channel 使用自己的 SDK AE 測光 ROI，驗證失敗停止量測。
- TIFF 保存 ROI 原始 scientific 像素，PNG／JPG／Footer JPG 與延後處理的 Pixel CSV 使用相同範圍；metadata 記錄原圖尺寸、ROI 座標及裁切尺寸。
- Shared Dark 不增加實體拍攝次數，分別輸出各 channel 的 ROI；CSV 暗校正比對 channel 與座標，避免同尺寸不同位置誤配。
- Footer 依 ROI 寬高調整字級、留白、換行與高度，不改變 ROI 像素；極小 ROI 的顯示文字可縮略，JSON 保留完整資訊。
- 流程、欄位與限制見 [Recipe 各 Channel ROI](docs/RECIPE_CHANNEL_ROI.md)。軟體測試與硬體驗收分別記錄；工作區既有修改保留，不自動 commit／push。
- 驗證：新增 ROI 測試 **23／23 通過**；完整 `unittest discover -s tests -v` **846 項中 845 通過、1 失敗**。唯一失敗是既有 `test_cancelling_lux_measurement_turns_off_light_through_worker` 的 `Worker did not complete`，與本次修改前已記錄的光源 GUI worker 逾時相同；未修改該工具或測試。`compileall -q gui tests` 與 `git diff --check` 通過。已產生並檢視 CH2／ROI2 設定視窗及不同長寬比 footer 圖片；白光與 RisingCam 實機驗收待完成。

## RECIPE-AE-001 — Recipe 自動曝光與 Gain 選擇（2026-11-04）

- 使用者最新要求：既有 Recipe 使用「手動曝光／自動曝光」下拉選單，下方動態顯示所選模式的設定表單；未選用表單隱藏並停用，切換時保留兩邊設定。取代原本兩組表單同時顯示、未選用者反灰的設計。
- 自動曝光提供自動 Gain 或指定單一 Gain；指定 Gain 時只調曝光時間。
- 時間預估同步：Recipe 右側即時計算、開始量測確認說明 AE 預算，執行中約每秒更新，按實際收斂曝光／Dark 去重修正；實際拍攝存檔較慢時允許完成時間延後。上方電流／電壓矩陣維持原樣。
- 自動曝光新增自訂 Stop 清單（含正負與小數），按輸入順序、每級 Repeat 拍攝；收斂 Gain 固定，曝光時間為基準 × 2^Stop。0 可省略，拍攝上限涵蓋所有 Stop，SDK 基準範圍會相應縮小；時間與 Dark 預算同步計算。
- 已加入 schema v13 保存；v12 自動曝光預設 Stop `[0]`，更早 Recipe 預設手動。每 Channel／電氣條件單次 AE 收斂後鎖定 Gain、後拍匹配 Shared Dark、上限估算及失敗／逾時／取消處理。
- 詳細操作、資料欄位、執行順序與驗收條件見 [Recipe 自動曝光規格](docs/RECIPE_AUTO_EXPOSURE.md)。
- 流程模擬：14／14 情境符合預期，相關回歸重跑 152／152 通過；雙通道主情境 4 次 AE、40 EL＋16 Dark、136 個 Pixel CSV 數值驗證通過。含取消／逾時、拍攝失敗與安全關閉未確認時阻擋後處理；本輪未改正式硬體程式。[模擬報告與流程圖](docs/RECIPE_AUTO_EXPOSURE_SIMULATION.md)。
- 狀態：已實作軟體流程；實際 RisingCam 收斂、Gain 鎖定與 Dark 拍攝待實機驗收。
- 驗證：自動曝光功能 26／26、時間預估 11／11、自訂 Stop 11／11，最新相關回歸 **152／152 通過**。完整 unittest **823 項中 822 通過、1 失敗**，為既有光源 GUI worker 等待逾時，單獨重跑仍失敗；該光源程式及測試未修改。前一時間預估版本曾達 812／812 通過；詳見規格文件驗證紀錄。本輪保留修改、不 commit／push。

## HDR-VIEW-001 — Offline batch HDR viewer (2026-10-09)

- Current status (2026-11-19): temporarily closed/deferred by user; removed from active follow-up under HDR-FOLLOWUP-001. Real EL dataset acceptance is deferred, not passed.
- Requested: standalone viewing-only HDR generation, launched by a main toolbar button; choose a folder and recursively discover EL TIFF/JSON captures.
- Group by MeasurementRunID, SampleID, Channel, commanded current density and Gain. Average repeats at each exposure; never combine runs or gains. Missing run IDs may use an identifiable original run folder; ambiguous inputs are excluded with reasons.
- Generate one HDR result per eligible condition (at least two distinct exposures), with float32 uncalibrated TIFF, 16-bit tone-mapped TIFF, PNG, JSON provenance and batch CSV. Preserve source files and exclude generated output on subsequent scans.
- Background scan/generation, cancellation, progress, elapsed time, remaining-time estimate and estimated finish. Completed groups remain usable after cancellation/failure.
- Reserve a versioned correction interface; first release has no quantitative mode or production calibration claim. Tone mapping affects viewing copies only. No camera/SMU/Relay operations or Recipe changes.
- Status: software implemented; 20/20 new HDR tests and complete regression 775/775 passed (2026-10-09). Qt visual QA generated three synthetic J groups and verified the viewer/toolbar layout. Real EL dataset acceptance remains separate.

## LIGHT-002 — 光源 CH 自訂名稱

- Requested: 2026-10-07。
- 光源設定新增 CH1～CH4 名稱輸入，名稱自動保存至 QSettings `light/channels/{1..4}/name`；前後空白去除，空白名稱保留 CH 編號顯示。
- Sidebar 下拉選單立即顯示「CH2（藍光光源）」；保留 CH1～CH4 的整數 itemData、目前選取與強度。名稱更新、語言切換不發送串口命令。
- 名稱在重開程式後恢復；使用者輸入的文字不隨 UI 語言翻譯。名稱只用於識別，不作燈具連接偵測，也不加入通道啟用／停用功能。
- Acceptance: 名稱保存／恢復、空白回退、雙語顯示、選取不變與正確實體通道命令的 fake-device regression。

## LIGHT-001 — GSP-4H 主程式整合

- Requested: 2026-10-06。
- Sidebar：同一個可收合「光源控制」區塊包含連線狀態、自動連線按鈕、全機光源開關、CH1～CH4 下拉選單及所選 CH 的 0～255 強度（滑桿／數字）。切換 CH 不寫硬體、不改其他通道。
- 拍照：沿用現有 Sidebar 手動拍照及曝光／Gain 控制，不新增光源專用拍照按鈕或另一相機串流。
- 設定選單：PORT／轉接器資訊、重掃與手動連線、安全斷線、None／Even／Odd 同位檢查、啟動自動連線偏好、上次成功設備、模式及四通道讀回、通訊紀錄匯出。
- 連線不自動點燈；四通道設定自動原子保存、讀回與要求值分離、一般關燈保留強度。主程式首次缺少設定時可匯入有效的獨立工具亮度，保留來源檔。
- 安全：單一背景串口 owner；量測／手動極性前取消開燈與待送亮度、重新驗證 L；量測期間互鎖；Emergency 驗證 L＋四通道歸零；退出驗證關燈與串口釋放後結束執行緒，失敗取消退出。光源讀回異常會保留安全清理責任。
- GSP-4H 為選配；既有 Relay 白光／極性照明維持原流程。未加入 Recipe 調光、PL 自動拍攝、外部觸發或同步。
- Status: 已實作軟體整合；自動化測試使用模擬串口，GSP-4H 實機接線及實際熄燈仍需驗收。

## CLQ-001 — Standalone Camera Linearity Qualification

- Requested: 2026-08-28
- Scope: `tools/camera_linearity_qualification/` and standalone root launcher only.
- Acceptance: Existing CameraController/CameraCaptureBridge MONO16 stream; guided Light/Dark capture;
  fixed ROI; versioned criteria; RAW/dark/exposure/gain/repeatability/compression/transition/HDR analysis;
  PASS/CONDITIONAL PASS/FAIL; gated camera profile; reports; fake/synthetic automated tests.
- Production boundaries: no Recipe, SMU, Relay, EL Matrix runner, or production output integration.
- Status: Implemented in software; real RisingCam + stable flat-field acceptance remains required.
