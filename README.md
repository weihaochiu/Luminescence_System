# EL 量測設備控制程式

## V1.14.2 靜態檢查修正第一批（2026-12-14）

- 獨立核對 Muse 第 5、6、7、9、22、42 項並補回歸測試；完整核對進度見 [檢查紀錄](docs/MUSE_REVIEW_20261214.md)。
- 低訊號接線選擇／沿用必須符合另一項有效 Voc 或 Jsc 方向；矛盾選項停用，後端同樣阻擋。
- Emergency 執行期間阻擋新操作及重入；AE 同時逾時與硬體錯誤時保留硬體錯誤，trigger cleanup 失敗仍可重試。
- 影格 metadata 例外立即回報；初始化輸出目錄／snapshot 失敗仍安全關閉硬體。

## V1.14.1 四張接線圖合併為兩個極性選項

- 圖 1、3（紅接 N／黑接 P）合為一個選項，圖 2、4（紅接 P／黑接 N）合為另一個選項；保留原本四張圖、編號與位置，未選擇組別前不能繼續。
- 保留「適用本通道」與「適用本次量測所有通道」。兩組的電壓／電流係數分別為 −1 與 +1，維持既有安全與取消流程。
- Log 記錄極性組別及涵蓋的兩張圖，不假定使用者選了 N-I-P 或 P-I-N 結構；舊版單圖選擇紀錄仍可讀取。

## V1.14.0 手動接線適用範圍

- 四圖視窗新增「適用本通道」（預設）與「適用本次量測所有通道」。各通道先自動判斷；選擇所有通道後，同次量測其他低訊號通道沿用接法，不再詢問，已成功自動判斷的通道保留其結果。
- 所有通道選項適用於接法相同的通道，EL 定位可延續至同次正式量測。重新開始量測會重設；左側手動輸出每次啟動皆獨立，不跨次保留。
- Log 與極性結果保留適用範圍、最初確認通道、原始確認時間及沿用標記；每個通道保留自己的 Voc／Jsc 樣本。取消、Stop／Emergency 與硬體安全檢查維持有效。

## V1.13.1 極性判斷統一寫入 Log

- 自動判斷與四圖手動判斷皆寫入應用程式資料夾的 `logs/luminescence_system.log`，可搜尋 `POLARITY_DECISION`，並由既有「匯出 Log」功能帶出。
- 每筆包含時間、MANUAL／RECIPE 操作流程、通道、AUTOMATIC／MANUAL_WIRING 判斷來源、結果、極性係數、正向電壓／電流方向、Voc／Jsc 原始資料與門檻；手動判斷另含結構、紅黑線接點及確認時間。
- 低訊號的自動結果保留為 UNDETERMINED，選圖後另記 CONFIRMED；取消不會誤記成功。CONFIRMED 僅代表極性已確認，不代表已啟動輸出。

## V1.13.0 低訊號極性手動接線備援

- Recipe 極性確認、EL 定位及左側手動輸出，先量測 Voc／Jsc；有效樣本的代表值低於門檻時，顯示四張接線圖，單選並確認後繼續原操作。無預選，取消會停止。
- 紅線固定接 SMU HI、黑線接 LO：①／③紅接 N 使用負方向，②／④紅接 P 使用正方向。輸出大小與限制沿用原設定。
- 等待選圖時 SMU 與白光關閉；Stop／Emergency OFF 使待處理選擇失效。原始 Voc／Jsc、門檻、低訊號原因及手動選擇與時間保留於紀錄，選擇不跨操作保存。
- 通訊錯誤、輸出關閉未確認、非有限值、樣本符號不一致與超限波動仍停止，不以手動選擇略過。Recipe 明確停用極性確認時，仍沿用既有指定正向極性的行為。

## V1.12.2 錯誤視窗直接顯示本次失敗項目

- MEAS-101 不再只顯示「一項或多項條件未通過」：直接列出檢查結果。磁碟不足顯示輸出路徑、預估需求、可用量與差額（GiB）；相機超限、SMU 身分及 Relay 對應衝突列出實際值。
- 所有共用錯誤視窗優先呈現實際回覆、例外、操作步驟、設備／檔案路徑、通道、指令與預期值；事件歷史可直接閱讀選取事件的相同資料。
- 通用原因清單僅保留於代碼參考頁，明確標示不是本次診斷。沒有設備回覆時明示診斷缺口，不推定硬體故障；安全停止與既有判斷門檻不變。

## V1.12.1 極性失敗直接顯示實測值

- 手動輸出前若 Voc／Jsc 低於有效門檻，錯誤視窗直接指出是哪一項失敗，顯示有正負號的代表值、單位與本次門檻；Voc 使用 mV，不需開啟 log。
- 此類事件改用精簡排查建議，不再列出全部可能原因；技術細節、錯誤中心事件及複製診斷保留實測資訊。中英文切換同步更新。
- 判定門檻、極性演算法及安全停止流程不變；顯示「未開啟正式輸出」不等同宣稱設備已確認關閉。

## V1.12.0 Recipe PL 拍攝與 AE 備援

- EL 後新增 PL 分頁；EL／PL 各自勾選拍攝，停用區反灰並保留設定，舊 Recipe 預設 PL 關閉。
- PL 使用一個光源 CH1～CH4／強度 0～255，提供開燈與 OC／SC 切換等待。OC 實體斷路，SC 接通當前通道並設定 SMU 0 V。
- EL、PL-OC、PL-SC 曝光設定與 AE 各自獨立，共用 EL 預覽設定的通道 ROI。每通道依 Dark I–V → EL → PL-OC → PL-SC 執行啟用項目。
- 共用 Dark 設定移至輸出分頁，全部拍攝後依實際曝光／Gain 去重、補足所需 Repeat；PL 沿用影像格式與 Pixel CSV 輸出。
- AE 未收斂或逾時且設備／候選影格正常時，使用最接近目標 DN 的曝光／Gain 繼續，並記錄原因與實測 DN；相機／設定／安全異常仍停止。
- 完整操作、電氣狀態與驗收範圍見 [Recipe PL 規格](docs/RECIPE_PL_CAPTURE.md)。

## V1.11.1 錯誤回報收件信箱

- Email 錯誤回報預設寄至 `Weihao.chiu@gmail.com`；未設定或先前收件地址為空白時自動帶入。使用者仍可修改，既有自行保存的其他收件地址會保留。
- 登入及寄送仍由使用者在自己的郵件程式完成。

## V1.11.0 Email 錯誤回報

- 錯誤視窗的「Email 回報錯誤」、錯誤中心的使用紀錄與「設定 → Email 回報最近的錯誤」提供同一筆事件的回報入口。
- 請先在慣用的郵件軟體／網頁信箱登入；回報視窗可編輯收件者、標題、重現步驟與內文，程式不接觸登入密碼、不自動寄送。預設收件地址為 `Weihao.chiu@gmail.com`，可由使用者修改後保存。
- 先檢查截圖預覽，再點「建立／重新建立錯誤 ZIP」。AppData `error_reports/<錯誤代碼>_<時間>_<唯一識別>/錯誤代碼.zip` 包含 `report.json`、`diagnostics.txt`、`logs/at_error.log`、可用的文字 log 與選擇附上的 `screenshot.png`；同代碼不同事件不覆蓋。報告不加入 Git，已建立檔案不自動刪除。
- 截圖限程式視窗，在 Qt 主執行緒接到事件時擷取並記錄實際時間；背景執行緒事件可能有排程延遲，無法保證硬體崩潰瞬間的畫面。事件快取保留最近 20 筆，圖片快取上限約 32 MiB，每筆出錯前 log 最多 262144 字元；已開啟的回報視窗另保留使用者預覽過的截圖。記憶體淘汰、視窗未顯示或程序崩潰時可能無截圖，不以現在的畫面替代。
- 磁碟 log 在建立 ZIP 時另外快照，含收集時間；每檔最多 2 MiB 尾端、共最多 8 MiB／32 檔，截斷／缺失寫入報告。文字遮蔽常見密碼／token，截圖內容仍須使用者確認；原始 log 不修改。
- 可分別「複製收件者／標題／內文／ZIP 附件」，貼至已開啟的郵件；若網頁信箱不支援檔案貼上，從報告資料夾按「附加檔案」選 ZIP。`email.txt` 保留修改後的文字。
- 「開啟郵件程式」透過標準 mailto 帶入收件者／標題／內文，附件須另加；文字長度支援依郵件軟體而異。「開啟含 ZIP 的郵件檔（.eml）」在背景建立內嵌附件的 MIME 郵件並開啟，部分程式會以唯讀方式顯示，可改用複製按鈕。最後由使用者確認寄件帳號並按寄送。
- 回報準備不操作量測硬體；ZIP／.eml 在背景建立。尚未以真實信箱完成各家郵件程式的寄送驗收。

## V1.10.1 Recipe 自動曝光流程對齊

- Recipe 與工具列手動自動曝光共用 SDK 啟動入口。策略／測光模式相同時，啟動及還原都沿用現有串流；需變更策略（例如固定 Gain）時才停止、重啟並重新驗證。
- 保留 Recipe 亮度目標、Channel ROI、曝光／Gain 限制與 SDK 收斂事件要求；隔離前一次排隊中的 AE 結果。metadata 新增 `RecipeAEStreamRestarted` 供實機比對。
- 本次不再延長逾時，也不將逾時影像視為已收斂；仍須以相同樣品、目標與 ROI 比較手動／Recipe 實機結果。

## V1.10.0 GUI 檢查更新與版本修改說明

- 「說明 → 檢查更新…」顯示目前版本、GitHub `main` 最新版本，以及目前版本之後每一版的中英文修改內容；「關於」顯示本版說明。
- 點「下載更新」在背景下載固定 commit 的 ZIP、驗證檔案並準備套件；再點「安裝並重新啟動」，完成設備安全關閉後由獨立程序安裝。更新後首次啟動不自動連接設備，請手動連線並確認功能。
- 量測、拍攝、校正、手動設備操作或 Pixel CSV 後處理中禁止更新；SMU／光源／曾連接的 Relay 無法確認關閉時取消。更新前請關閉同資料夾的其他獨立工具。
- Recipe、設備設定、校正資料、量測資料與 `.venv` 保留；只更新發佈清單中的程式檔。已知本機修改／新增檔案衝突會阻擋更新，不使用全目錄鏡像刪除。
- 套件變更時在 AppData 的獨立環境預先安裝，不改原環境。安裝前備份程式／設定；啟動確認失敗自動復原，中途退出可用 `run.bat` 重啟復原。更新日誌、前版備份及新環境保存於 AppData `updates/`，與開發用 `backup/backup_*.zip` 分開。
- 設備首次取得此功能仍需在此版上傳後，用原本更新 BAT 下載一次。`release_manifest.json` 提供初次安裝基準；Git checkout 僅允許查詢，安裝仍使用 Git 流程。
- 開發交付必須遞增 `gui/__init__.py` 版號，並在 `release_history.json` 新增相同版號的雙語修改說明。完成修改後先執行 `python tools/check_release.py --base origin/main --write-manifest`，測試後再執行不含 `--write-manifest` 的檢查；保留既有歷史。
- 復原備份不自動刪除；需保留更新使用中的 Python 環境。啟動確認只驗證軟體就緒，不取代實機驗收。

## GSP-4H 光源控制

- Sidebar「光源控制」提供連線狀態、自動連線、全機開關、CH1～CH4 選擇及所選通道的 0～255 強度；拍照及曝光／Gain 沿用既有功能。
- 「設定 → 光源設定」提供 PORT、掃描／手動連線、安全斷線、同位檢查、啟動自動連線偏好、設備讀回及通訊紀錄匯出。
- 光源設定可為 CH1～CH4 自訂名稱並自動保存；Sidebar 顯示例如「CH2（藍光光源）」，留白時顯示原 CH 編號。名稱只作識別，不改硬體通道或確認燈具連接。
- 啟動與連線只查詢，不自動點燈。一般關燈保留強度；安全斷線／退出驗證常暗及四通道歸零，但保存的使用者強度仍保留。
- 主程式使用 AppData `light_brightness.json`，首次可匯入原獨立工具設定。獨立工具仍可單獨使用；同一串口一次只由一個程式開啟。
- 量測及手動極性前驗證關燈並鎖住手動調光；Emergency 與退出接入光源安全清理。既有 Relay 白光維持原用途，尚未加入 PL／Recipe 自動光照。
- 自動化驗證使用 fake serial devices，不操作實際 COM PORT；實機仍需確認接線、強度與熄燈。

## Offline Batch HDR Viewer (viewing only)

- 主程式上方工具列「HDR 生成」入口暫時隱藏；仍可雙擊 `run_hdr_viewer.bat` 或 `standalone/hdr_viewer/run.bat` 啟動獨立工具。
- 選擇整個 EL 原始 TIFF 資料夾，自動掃描子資料夾，依批次、樣品、通道、設定電流密度、Gain 分組。同曝光 Repeat 平均；不同批次／Gain 分開。
- 背景生成提供進度、預估剩餘及完成時間、取消；每組至少兩種曝光。輸出新資料夾，保存 float32 未校正 TIFF、16-bit 觀看 TIFF、PNG、有效像素遮罩、來源 JSON 與整批 CSV。
- 僅供觀看；假設線性且無 Dark／Gain／平場校正，各組預覽獨立調整亮度，不能作 EL 定量比較。預留校正介面，未來須從原始照片重新處理。
- 詳細資料與限制見 `standalone/hdr_viewer/README.md`。主程式既有 Recipe／拍攝 HDR 移除規則維持不變。

## Standalone Camera Linearity Qualification

- `run_camera_linearity_qualification.bat` launches an independent PySide6 tool for guided
  Gain × Exposure MONO16 Light/Dark capture, existing-folder analysis, qualification reporting,
  and production-gated `camera_linearity_profile.json` generation.
- It reuses the existing `CameraController` + `CameraCaptureBridge` stream and does not alter
  Recipe, SMU, Relay, EL Matrix, or production image-output behavior.
- See `tools/camera_linearity_qualification/README.md` for the Windows hardware procedure and
  evidence limitations. Synthetic tests never count as RisingCam hardware qualification.

## zh-TW / en-US and centralized error handling

- The application supports persistent `zh-TW` and `en-US` UI language selection with runtime MainWindow retranslation; Recipe, Settings, and measurement data retain canonical machine values.
- User-facing failures are defined by stable subsystem codes in a central registry and presented through a unified Error Dialog and searchable Error Center with bounded Session History.
- Error actions are capability-based: unavailable actions are hidden, Critical errors never expose Ignore/Continue, and SMU reconnect preserves the fail-closed OUTPUT-unknown latch until verified safe shutdown succeeds.
- `docs/USER_MESSAGE_INVENTORY.md` is generated by the repository AST scanner, and `docs/ERROR_CODE_REFERENCE.md` is generated from the executable registry and locale catalogs.

## Current workflow: EL Matrix only

- Recipe schema v10 不含 HDR；舊 Recipe 的 legacy `hdr` key 只在載入時忽略，重新儲存後即消失。
- 正式量測順序固定為：初始化／Preflight → 選配極性確認 → 選配 Shared Dark → 各 Channel 的選配 Dark IV → Current Density → Gain → Exposure → Repeat → 輸出 → Safe Shutdown。
- Dark I–V 在 OUTPUT OFF 時只設定一次 CV mode、Compliance 與 NPLC，掃描期間保持 OUTPUT ON 並只更新 source level；完成、取消、Compliance 或異常都會統一回零並驗證 OUTPUT OFF。
- Gain、Exposure 與 Repeat 完全由 `recipe.el_matrix` 控制；主畫面、Recipe UI、Settings、snapshot、preflight、runner 與輸出均無 HDR 分支。
- Scientific TIFF 使用 NumPy 與 tifffile；PNG/JPEG 視覺化使用 Pillow。正式量測路徑不依賴 OpenCV；獨立式鐵尺校正 tester 使用 headless OpenCV 執行 detection/rectification。

## V1.9.1 Ruler Scale Physical Verification Hardening

- 將 `periodic_pitch_px` 與 `physical_pitch_mm` 分離，明確評估 1/2/5/10 mm hypotheses；只有 tick hierarchy 或相鄰公分 OCR 可驗證的結果才 PASS，避免 every-2/5/10 tick 造成 2×/5×/10× scale alias。
- tester 分離 Live View/Captured frozen frame，分析結果保存 source identity 與 exact MONO16 `raw_input.tiff`；repeatability 改為人工加入、防重並支援 UTF-8 CSV。
- OpenCV 維持 reusable calibration core 的 mandatory dependency；pytesseract 移至 optional OCR requirements，並新增 repository 根目錄 launcher。

## V1.9.0 Standalone Ruler Scale Calibration Tester

- 新增 production-reusable `core/calibration`：任意位置／角度 ruler detection、homography、multi-tick robust fit、OCR geometry cross-validation、original-plane pixels/mm、µm/pixel、quality gate 與 scale-bar selection。
- 新增獨立 PySide6 tester，重用既有 CameraController scientific frame，另支援 PNG/JPEG/TIFF、完整 overlay/debug package、batch regression 與 repeatability N/mean/SD/CV。
- OCR 採 optional pytesseract/Tesseract；外部 executable 不可用時明確診斷，不下載模型或產生假值。正式 Recipe、SMU、Relay、JPG footer 與 TIFF 流程不變。
- 21 項 calibration unit/synthetic tests 與完整 511 項 repository regression 通過；實際相機＋鐵尺辨識率仍待人工 acceptance。

## V1.8.2 Safe Pixel CSV Post-processing

- EL Matrix 硬體量測期間只保存 RAW TIFF、Footer JPG、metadata 與 manifest；SMU OUTPUT ON 期間不再產生任何全解析度 Pixel CSV。
- Runner 完成並驗證 SMU OUTPUT OFF、routing relay 全 OFF、White Light OFF 與 ownership 釋放後，才啟動獨立的 TIFF-based Pixel CSV 後處理。
- `postprocess_status.json`、逐張 metadata 與 Pixel CSV manifest 採 atomic write，記錄來源／Shared Dark／輸出路徑及 SHA-256；重新啟動或重試時會跳過 hash 驗證正確的既有 CSV。
- Progress 視窗區分「硬體量測」與「Pixel CSV 後處理」，顯示檔案進度、百分比、ETA，並可在後處理失敗時重試而不改寫 RAW TIFF 或否定硬體量測完成狀態。
- 正常完成流程直接使用 Runner 的 authoritative safe-shutdown 結果，不再由 GUI 以 `SMUOwnership.RECIPE` 重複呼叫 safe shutdown。

## V1.8.1 Multi-Channel EL Matrix Safety Completion

- Recipe 新增固定 CH1～CH4 的 Logical Channel／Sample ID／Device Area，以及共用 J、Gain、Exposure、Repeat、Compliance 與 J stabilization。
- 正式量測順序固定為：所有啟用 Channel 逐一 routing 並完成 Jsc／Voc polarity → verified SMU／白光／routing OFF → Shared Dark（一次）→ 每 Channel 重新 routing／套用 factor／Dark I–V／verified OUTPUT OFF → Current Density → Gain → Exposure → Repeat。
- 每個啟用 Channel 的 polarity 與 Dark I–V 都是必做；任一 polarity 無法可靠判定或任何安全 readback 失敗時立即停止。
- `Recipe.validate()`、preflight 與 runtime watchdog 共同限制完整 Matrix 時間及單一 Channel/J 的連續 OUTPUT ON 時間；估算包含曝光、repeat、stabilization、polarity、Dark I–V、routing 與 capture/readback/save overhead。
- Summary 確認後建立 SHA-256 content-addressed immutable Measurement Snapshot；worker 只使用 snapshot 的 Recipe、相機／SMU identity、Relay mapping、安全限制及輸出選項。
- 每次 run 保存 `measurement_snapshot.json`、Shared Dark、每 Channel Dark I–V CSV/JSON、RAW TIFF、Footer JPG、逐張 JSON、Pixel CSV 選配、measurement manifest 與含路徑／SHA-256 的 final files manifest。
- Camera capture 以 frame sequence barrier 排除設定 Exposure/Gain 前已進入 queue 的舊 frame，沿用既有 Live View stream，不建立第二條 camera stream。
- 量測沿用既有相機 pull-mode frame；每張正式 frame 同時更新主畫面 Live View、保存 RAW TIFF、建立下方灰底白字三行 Footer JPG 與 metadata/CSV。
- 新增 modeless Progress Window、capture count、純曝光／總時間預估、runtime ETA 與預計完成時間。

## V1.7.0 Camera Temperature Monitoring

- 相機連線後使用 bundled RisingCam `Nncam.get_Temperature()` 每秒讀取一次感測器溫度；SDK 的 0.1 °C 整數會轉為 °C。
- 左側「相機溫度」與狀態列即時顯示目前溫度；「相機 → 相機溫度趨勢圖…」顯示最近 30 分鐘、目前值與本次 session 最低／最高值。
- 每次相機連線在 AppData `logs` 建立 `camera_temperature_YYYYMMDD_HHMMSS.csv`，有效 sample 逐筆 flush；關閉圖表不影響 monitoring 或 logging。
- 一般 TIFF／PNG／JPEG／BMP 可透過同名 JSON sidecar 保存 `CameraTemperature_C` 與 `CameraTemperatureTimestamp`，不改變 pixel data 或 bit depth。
- 影像寫檔只取用 monitor 的最近有效 snapshot，不另查 SDK；超過 3 秒的 stale sample 或 unavailable 值會省略欄位，不偽造 0 °C。
- 暫時讀取失敗為 non-fatal，下一秒繼續嘗試；未宣告 `NNCAM_FLAG_GETTEMPERATURE` 的相機顯示 N/A 並停止重複查詢。

## V1.6.0 Camera Exposure Control

- 曝光控制改為「持續自動曝光／手動曝光」下拉模式，依模式顯示影像亮度目標或可編輯的 Exposure/Gain。
- 相機連線時由 RisingCam SDK 讀取 Exposure/Gain hardware range 與 Auto Exposure allowed range；Manual tooltip 與輸入範圍不再使用固定上限。
- Auto 模式每 300 ms 讀回實際 Exposure/Gain；兩種模式皆顯示目前影像亮度，使用 RGB preview 的全畫面等距取樣 Rec.709 luminance（0–255）。
- Auto → Manual 會保留相機當下實際 Exposure/Gain；Manual → Auto 先套用影像亮度目標再開啟 continuous AE。

## V1.5.2 Keysight B2901BL readback safety hotfix

- B2901BL 實機確認在 OUTPUT OFF 時送出 `:MEAS:VOLT?` 會自動開啟 Source Output；500 ms readback 改為先查 `:OUTP?`。
- OUTPUT OFF 或不合法的 OUTPUT ON 狀態只發布 output 狀態，不送出 voltage/current/compliance measurement； unavailable 數值顯示為 `—`。
- 只有 `MANUAL + OUTPUT_ON` 才允許量測；`IDLE + OUTPUT ON` 仍由既有 `UNEXPECTED_OUTPUT_ON` 安全狀態處理。
- Keysight B2900 連線初始化會設定並讀回確認 `:OUTP:ON:AUTO OFF`，無法確認時 fail closed，不發布 `READY_MANUAL`。

## V1.5.1 SMU Manual Control／State Consistency／Safety Handover Hotfix

- 所有 SMU 畫面狀態統一由不可變的 `SMUUIState` snapshot 驅動；`READY_MANUAL` 僅在 ownership=`IDLE`、operation=`READY` 且 `OUTPUT OFF` 已由儀器明確確認時成立。
- 新增 `MANUAL_OUTPUT_ON` 與 `UNEXPECTED_OUTPUT_ON` 復歸狀態。偵測到未預期輸出時會封鎖編輯與 Output ON，但保留 Output OFF 與 Emergency OFF。
- Manual 模式直接使用 SMU 實體座標，不再依賴 Device Polarity；Recipe 仍使用 Device 座標乘上已確認的 Polarity。
- 安全關閉改為 `:OUTP OFF` → `:OUTP? == False` → source 歸零；查詢未知、仍為 ON 或通訊失敗均進入 FAULT。
- 新增 Manual ↔ Recipe 安全交接，以及 Emergency latch／VISA 佇列行為的明確狀態與訊息。
- Responsive control bar 會在 runtime font、style、screen／DPI 變更時重新計算 metrics；修正 Recipe 重複文字。

V1.8.1 已啟用上述 EL Matrix 正式流程；Keysight／Relay／Camera 組合仍需完成實機 acceptance test。

## V1.5.0 SMU state／安全自動連線／Responsive GUI

- 新增 `InstrumentStateManager`，將連線生命週期與底層 ownership／operation／output 合併為 `DISCONNECTED`、`CONNECTING`、`READY_MANUAL`、`AUTO_RUNNING`、`ERROR`、`EMERGENCY_STOP`；手動面板只套用單一 UI policy，不再自行拼接多份可能過期的狀態。
- SMU driver 綁定會發布完整 READY snapshot，修正新連線仍殘留先前 BUSY／RECIPE／FAULT 狀態而使「SMU 手動輸出」持續反灰的問題。Camera Live View、曝光與拍攝不參與 SMU state，因此不會鎖定手動輸出。
- 啟動時預設自動掃描；依上次成功 serial、上次成功 VISA resource、唯一受支援設備的順序選擇。多台且無法判定時保留手動選擇，不任意連第一台。
- 受支援 SMU 在發布 connected 前先將 voltage/current source 歸零、送出 `OUTPUT OFF` 並查詢確認 OFF；自動連線路徑不會送出 `OUTPUT ON`。可於 `設定 → 啟動時自動連線 SMU` 關閉此行為。
- 新增 `MeasurementControlBar` 與 `ResponsiveLayoutManager`；同一批 widget 依 Qt logical width、available screen geometry、font metrics 與 DPI context 在 WIDE／STANDARD／COMPACT 間即時重排。
- 左側設備區改用可拖曳 `QSplitter`，保留既有垂直 `QScrollArea`；底部 Start／Stop／Emergency Stop 位於 scroll 區外，長路徑保留完整內容並以 tooltip 顯示。
- 新增 state transition、auto-connect safety／selection、responsive mode／widget rearrangement 測試；此處所述 Recipe execution 安全停用是 V1.5.0 歷史狀態，已由 V1.8.1 取代。

## V1.4.1 Manual SMU safety hotfix

- Manual Output 的 busy check、MANUAL ownership acquire 與 command enqueue 改為同一個 lock 內的 transition；重複 request 只會被拒絕，不會清掉第一個 pending operation 的 ownership。
- `SMUControlManager` 新增 authoritative operation state 與 Emergency latch。命令排入佇列後 Manual UI 立即鎖定；Emergency 發生後，normal operation 在真正送出 `OUTPUT ON` 前會再次檢查 latch。
- Polarity 預設改為 `UNKNOWN`，只有明確 `set_confirmed_factor(+1/-1)` 後，Manual／Recipe 的 Device-coordinate output 才能通過 interlock。
- 一般中斷連線改為 fail-closed：只有 output query 明確為 OFF、ownership 為 IDLE 且 control 無 pending I/O 時才關閉 VISA session；unknown readback 一律拒絕。
- `safe_shutdown()` 會區分 safety command 是否完整成功；failure 會進入 `FAULT`、保留錯誤與未確認 OFF 狀態，不再把實體輸出誤報為已安全關閉。
- Manual panel 的 CV／CC range 直接使用 `SMUSafetyLimits`，切換模式時 setpoint 歸零並套用安全 compliance 預設，不跨單位沿用舊值。
- 新增 deterministic fake SMU regression tests，使用 threading Event 驗證 double-request 與 configure／OUTPUT ON 間的 Emergency race；該句描述 V1.4.1 當時狀態，Recipe execution 已由 V1.8.1 正式流程取代。

## V1.4.0 SMU 手動輸出與集中式安全控制

- 左側新增「SMU 手動輸出」，支援固定電流 CC、固定電壓 CV、Compliance、Output ON/OFF、緊急關閉與 500 ms 非阻塞 Readback。
- `SMUControlManager` 是 ownership（IDLE／MANUAL／RECIPE／EMERGENCY）與 output state 的唯一來源；Manual、Recipe lifecycle hook 與監測共用同一個 driver，所有 I/O 由鎖與單執行緒佇列序列化。
- `PolarityService` 以 `physical = requested × factor` 統一座標換算；factor 採明確設定且冪等，不使用累積翻轉。
- `SMUSafetyService` 集中限制正負電壓、正負電流、功率及 compliance；超限命令在送至硬體前拒絕。
- Manual OFF、Recipe 完成／停止／例外、Emergency OFF 與程式關閉都會執行 source 歸零、OUTPUT OFF 與 ownership release。
- V1.4.1 當時只加入 ownership/interlock 與 lifecycle cleanup；其「四階段硬體執行未開放」狀態已由 V1.8.1 取代。
- 新增 fake SMU 測試驗證 CV／CC、± polarity、interlock、安全清理、Emergency、錯誤注入與 I/O serialization；未宣稱 Keysight 實機輸出已驗證。

## Relay 設定與白光群組控制

- `設定 → Relay 設定…` 可重新偵測 USBRelay8（VID `16C0`、PID `05DF`）、設定 CH1～CH8 的名稱／用途並進行維修用單獨 ON/OFF。
- Relay 設定保存為獨立的 `relay_settings.json`；只保存設備識別、Channel 與 Group，不保存 USB port 或 HID path。
- 預設白光群組為 `white_light = CH1 + CH2`（白光－L／白光－N）。主畫面僅透過群組 API 控制白光，並不提供 CH1／CH2 個別按鈕。
- Group ON 若部分失敗，會記錄錯誤並對所有 member 嘗試 rollback OFF；Group OFF 則即使個別 channel 失敗仍會繼續關閉其餘 member。
- 安裝環境需包含 `hidapi`；未偵測到設備或偵測到多個無法安全辨識的 USBRelay8 時，控制會保持停用。
- USBRelay8 使用 HID Feature Report 控制並以 Report `0x00` 最後一個 byte 驗證 controller logical state；CH1／CH2 已完成實機驗證，CH3～CH8 不宣稱已完成硬體驗證。
- 繼電器線圈需要外部 5 V Relay 電源；軟體 readback 無法確認線圈吸合或 COM-NO 實體接點狀態。

## V1.3.6 曝光狀態更新錯誤修正

- 修正 `_format_exposure()` 漏加 `@staticmethod`，使相機曝光訊號更新狀態列時重複拋出 `TypeError` 的問題。
- 相機開啟、手動曝光套用及自動曝光更新後，均可正常顯示 μs、ms 或 s 格式的曝光時間。
- 新增方法綁定回歸測試，檢查 mixin 方法必須具備 `self`／`cls` 或明確宣告為 `@staticmethod`。
- PyVISA 顯示的 `psutil`／`zeroconf` 訊息屬於 TCP/IP 儀器探索範圍警告，並非本次相機錯誤；本版不為非必要掃描功能增加依賴套件。

## V1.3.5 左側手動曝光控制修正

- 修正相機連線後，左側「曝光時間」、「Gain」與「套用手動設定」被共用啟用函式再次反灰，導致無法修改參數的問題。
- 曝光控制現在遵循單一狀態規則：相機已連線且「持續自動曝光」關閉時，手動曝光、Gain 與套用按鈕可用；自動曝光開啟或相機未連線時停用。
- 保留原本的 SDK 單位轉換：介面以 ms 顯示，套用時轉為 μs；套用後由 SDK 讀回實際曝光與 Gain，更新欄位及狀態列。
- 新增曝光控制狀態回歸測試，避免後續 UI 重構再次覆寫手動模式。

## V1.3.4 模組化與需求追蹤

- 依職責拆分原本過大的 `main_window.py`、`recipe_dialog.py` 與 `auto_hdr.py`，保留原有公開入口與操作行為。
- 主視窗分為狀態／Recipe 協調、UI 建構、相機與 SMU 操作；Recipe 對話框分為外殼、八個設定頁、EL 點位／HDR 表格、Recipe 資料邏輯。
- HDR 曝光規劃、過曝判定與定量合成仍集中於 `auto_hdr.py`；只有檔案與 manifest 輸出移至 `hdr_output.py`，避免為了縮短檔案而拆散同一數值流程。
- 新增 `docs/PROGRAM_ARCHITECTURE.md`，記錄分層、模組責任、資料流、安全邊界與擴充位置。
- 新增 `docs/REQUIREMENTS_LOG.md`，記錄已確認、已完成、待實作與暫緩需求；後續每次功能修改都必須同步更新。
- 既有 36 項測試於重構前後均通過；新增模組邊界測試，防止大型檔案重新集中或相容入口失效。

本版只調整程式架構與文件，不開放 SMU 輸出或量測執行層。

## V1.3.3 Recipe 相機設定簡化

- 刪除 Recipe 中未實作且容易誤解的「相機策略」選單；Quantitative、Piecewise、Inspection 不再寫入新版 Recipe JSON。
- HDR 關閉時，量測只使用 EL 點位表每列明確填寫的 Exposure、Gain、Frames 與 Frame interval。
- 原相機全域數值改名為「非 HDR 預設」，只供新增點位、產生點位與批次填入，不作為量測時的隱含 fallback。
- HDR 開啟時，非 HDR 預設值與 EL 表格相機欄位停用；曝光、Gain、Frames 與間隔完全由 `設定 → HDR` 及 T0 Profile 控制。
- 舊 Recipe 內的 `camera.strategy` 與 `use_camera_override` 可繼續載入；新版儲存時會移除這兩個廢棄欄位。Recipe JSON schema 升級至 v6。

## V1.3.2 Recipe HDR 入口整合

- 移除 Recipe 內原本獨立的「5 定量 HDR」頁面。
- 「啟用 HDR」整合到「5 EL 點位」頁面上方。
- 啟用 HDR 後，EL 點位表的 Exposure、Gain、Frames 與 Frame interval 欄位會反灰、停止編輯並顯示「啟用 HDR」，清楚表示拍攝條件改由 `設定 → HDR` 與 T0 Profile 控制。
- 關閉 HDR 後，表格會恢復原本的相機數值及編輯功能；切換模式不會清除使用者先前輸入的逐點設定。
- Recipe JSON 仍只保存 `hdr.enabled`，既有 V1.3.1 Recipe 可直接載入。

## V1.3.1 HDR 設定分層、過曝提前終止與完整快照

- 所有 HDR 詳細參數集中到主選單 `設定 → HDR`；Recipe 的 HDR JSON 僅保存 `enabled`。
- HDR 系統設定包含：自動曝光策略、優先單曝光、最大曝光段數、每段 frames、Gain 鎖定、曝光範圍／級距、SNR、飽和門檻、有效 ROI、熱像素排除、Dark 規則、輸出與 Aging 補充曝光政策。
- 「最大 4 段」代表上限，不是強制拍滿；預掃描判定單曝光足夠時只建立 1 段。
- HDR 固定由短曝光拍到長曝光。每段先拍第一張判斷幀；若有效元件 ROI 的飽和比例達門檻（預設 5%，245 DN），立即：
  - 保存該判斷幀並標記為嚴重過曝／不參與合成；
  - 跳過該段剩餘平均張數；
  - 跳過所有更長曝光；
  - 在 Profile、JSON 與 CSV manifest 記錄 Planned／Captured／Valid／Excluded／Skipped 與原因。
- HDR 關閉時，EL 點位表的 Exposure、Gain、Frames、Frame interval 改為逐列必填；不存在隱含的相機全域 fallback。
- 舊版 Recipe 若使用相機全域值，載入時會把原始條件實體化到每一個 EL 點位；既有 HDR 詳細參數則首次遷移到獨立 `hdr_settings.json`。
- 每次量測快照保存完整 Recipe、當時的 HDR 系統設定雜湊與內容、T0 Profile、實際曝光計畫、每段飽和比例、提前終止結果、相機／SMU 條件與輸出檔案清單。
- Recipe JSON schema 升級至 v5。

## V1.3.0 自動定量 HDR 與 Stability Profile

- 新增獨立 `auto_hdr.py`：自動曝光範圍估算、幾何曝光階梯、Dark 扣除、曝光正規化與線性 float32 HDR 合成。
- 新增獨立 `hdr_profile.py`：建立、保存、讀取及驗證樣品專屬 `*_T0_HDR_Profile.json`。
- 新增獨立 `hdr_workflow.py`：主畫面的 T0／Aging 分流與 Profile 相容性檢查。
- Recipe 的「啟用 HDR」位於 EL 點位頁面（V1.3.2 起不再使用獨立 HDR 頁）；詳細參數仍位於 `設定 → HDR`。
- 主畫面新增「設定 HDR 量測…」：
  - `首次量測（T0）`：正式執行層完成後將進行全域自動預掃描、鎖定 Gain，並在存檔時建立 HDR Profile。
  - `Aging／重複量測`：必須匯入 T0 Profile；不重新自動選曝光，並核對 Sample ID、相機、Recipe、掃描條件、pixel format 與演算法版本。
- Aging 量測沿用 T0 的 Gain、曝光列表、frame 數、飽和／SNR 門檻及合成算法，但每次重新拍攝相同曝光的 Dark frames。
- HDR 啟用時強制保存：
  - 每個曝光條件的全部原始 EL TIFF；
  - 每個曝光條件的全部原始 Dark TIFF；
  - 每個曝光條件的 Master Dark TIFF；
  - `*_HDR_linear_float32.tiff`（DN/s，供 EL–I 與 k mapping）；
  - JSON／CSV 檔案清單與 HDR Profile；
  - 選配的 `*_HDR_preview_8bit.png`（只供顯示，不可定量分析）。
- Recipe JSON schema 在本版為 v5，舊版 Recipe 可繼續讀取，HDR 預設關閉。

V1.3.x 的量測執行層當時尚未開放；此歷史狀態已由 V1.8.1 的非 HDR EL Matrix runner、preflight 與同步擷取取代。

本版將 Recipe 升級為完整的四階段 EL 量測流程：

1. 白光下量測 Jsc／Voc，確認元件極性（目前使用人工開關白光提示）。
2. 關燈並等待暗態穩定後，執行每個 Recipe 必備的 Dark I–V。
3. SMU 回零且 OUTPUT OFF，拍攝該 Recipe 內所有唯一相機條件的 Dark Frames。
4. 以電流／電流密度或電壓模式進行 EL 點位拍攝。

V1.2 當時只完成 Recipe 資料結構與介面；其「開始量測禁用」狀態已由 V1.8.1 取代。

## V1.2.3 介面修正

- 上方工具列的所有按鈕統一為 132 × 36 px，圖示統一為 20 × 20 px。
- 縮短按鈕文字並補上完整 Tooltip，避免文字長度造成按鈕寬度不一致。
- 工具列依操作流程重排為：
  1. 設備：重新偵測、相機連線／中斷連線
  2. Recipe：Recipe 管理
  3. 拍攝：拍攝影像、自動曝光拍攝
  4. 檢視：符合視窗、原始尺寸
- 四個功能群組之間保留分隔線，降低誤按機率。

## V1.2.2 修正內容

- Dark I–V 與 EL scan summary CSV 維持必要輸出。
- 新增獨立的「全解析度像素 CSV」選項，預設關閉。
- 像素 CSV 可分別選擇 Raw DN、Dark-corrected 與 Exposure-normalized（DN/s）。
- 啟用像素 CSV 時至少必須選擇一種輸出內容，否則 Recipe 驗證不通過。
- 勾選全解析度像素 CSV 時會顯示容量警告；使用者可取消啟用。
- 載入已啟用像素 CSV 的 Recipe 時不重複跳出警告。
- 舊 V1.2.1 `save_csv` 會自動遷移為必要的 summary CSV，不會誤啟用像素 CSV。
- Recipe JSON schema 升級至 v3。

## V1.2.1 新增內容

- Recipe 頁面依實際執行順序排列。
- 極性確認與 Dark I–V 設為必做階段。
- 極性確認可設定白光穩定時間、暗態恢復、NPLC、取樣數、Voc／Jsc 合理範圍及失敗處理。
- Dark I–V 可設定 Start／Stop／Step、Forward／Reverse／Bidirectional、Dwell、Current Compliance、NPLC、Repeat 與輪次間隔。
- EL 支援 Source Current 與 Source Voltage。
- 電流模式支援 mA 或 mA/cm²；使用電流密度時由 Active Area 換算實際輸出電流。
- EL 點位表的每一列可設定：啟用、設定值、Dwell、Exposure、Gain、Frames、Frame interval。
- 點位可用線性、對數或自訂列表產生，也可逐列新增、刪除及編輯。
- 程式依所有有效 EL 點位自動整理唯一 Dark Profiles；Exposure、Gain、解析度、Pixel format 或觸發模式不同，即視為不同 Profile。
- 每個 Dark Profile 可設定 Frames、間隔、參數切換等待、Median／Average、Raw／Master Dark，以及 EL 後再次拍攝。
- 不同曝光或 Gain 會顯示定量相容性警告，避免直接進行未校正 EL–I 或 k mapping。
- Recipe 流程摘要顯示 Dark I–V 點數、EL 點位、Dark Profile 數量及預估總時間。
- Recipe JSON schema 升級至 v2；可讀取並遷移前一版單一電流 Recipe。
- Recipe 支援單檔 JSON 匯入與匯出。
- 左側清單只顯示已啟用且驗證通過的 Recipe，並顯示 EL 模式、點位數及 Dark Profile 數。

## Recipe 編輯頁面

### 1 基本／樣品

- 名稱、草稿／啟用／停用、說明
- Active Area
- 預期正向極性
- Device／Pixel ID 要求

### 2 極性確認

- 人工白光提示或預留的自動控制模式
- 白光穩定與關燈後暗態恢復時間
- NPLC、取樣數
- Voc、|Jsc| 合理範圍
- 無法判定時要求人工確認或中止

程式不會因符號異常直接施加反向偏壓；日後實作執行層時仍需操作者確認。

### 3 Dark I–V

- Voltage source 掃描 Start／Stop／Step
- Forward／Reverse／Bidirectional
- Dwell、Current Compliance、NPLC
- Repeat、輪次間隔
- 完成後回零及 OUTPUT OFF
- Compliance 發生時確認或中止

### 4 EL Matrix

- Current Density、Gain、Exposure 與 Repeat 列表
- Voltage Compliance、J Stabilization、Shared Dark 與 Capture timeout

正式拍攝一律使用 EL Matrix 的數值，不存在隱含的全域 fallback。解析度、ROI、Pixel format 與讀出模式不允許逐點改變，以保留 pixel-to-pixel mapping 的一致性。

### 5 Capture order

- Channel → Current Density → Gain → Exposure → Repeat
- 每個 capture 保存科學 TIFF、選定的視覺化輸出、JSON metadata 與 manifest。

不同曝光且 Gain 固定時，後續分析仍須使用匹配 Dark、確認相機線性並做曝光正規化；不同 Gain 在完成 Gain calibration 前不可直接合併成定量 EL–I 或 k mapping。

### 6 Dark Frames

程式先讀取所有有效 EL 點位，再移除重複相機設定。每張 EL 影像日後會以 Profile ID 對應正確的 Master Dark。

### 7 安全／SMU

- 支援任一 B2900 或指定 VISA 位址
- 最大電流、電壓、功率、單次輸出時間及總流程時間
- 相機或 SMU 失敗時停止條件

### 8 輸出

- 樣品 ID 與輸出根目錄
- TIFF／PNG
- Raw Frames、必要 summary CSV、JSON metadata、Recipe snapshot
- 選配的全解析度像素 CSV：Raw DN、Dark-corrected、Exposure-normalized

Dark I–V／EL scan summary CSV、JSON metadata 與 Recipe snapshot 為可啟用 Recipe 的必要輸出。全解析度像素 CSV 預設關閉；勾選時會先顯示檔案容量警告並要求確認。

## 既有功能

- RisingCam USB 3.0 相機偵測、連線與 RGB24 即時影像
- RisingCam 感測器溫度即時顯示、30 分鐘趨勢圖、完整 session CSV 與影像 metadata snapshot
- 手動曝光、Gain、持續自動曝光及單次自動曝光後拍攝
- TIFF、PNG、JPEG、BMP 與同名 JSON 設定紀錄
- VISA 儀器背景掃描、選擇、連線、中斷及身分顯示
- Keysight／Agilent B2900 系列識別，包括 B2901BL
- SMU Output 未明確確認為 OFF、ownership 非 IDLE 或 control busy 時阻止一般中斷連線
- 獨立的 Recipe 清單、樣品 ID、輸出位置、開始量測及停止控制列

## 第一次使用

1. 將 ZIP 完整解壓縮到一般資料夾，不要直接在 ZIP 內執行。
2. 連接並開啟相機電源。
3. 雙擊 `setup_and_run.bat`。
4. 程式會建立 `.venv`、修復／安裝 pip、安裝套件並開啟 GUI。
5. 後續可直接雙擊 `run.bat`。

若 RisingView 已能看到相機，通常不必重裝驅動；否則可在 Windows 裝置管理員指定 `drivers\usb_x64`。

## 系統需求

- Windows 10／11 64-bit
- Python 3.11 或 3.12 64-bit
- RisingCam USB 3.0 相機
- Keysight B2901BL 或其他可回應 `*IDN?` 的 VISA／SCPI 儀器
- 建議安裝 Keysight IO Libraries Suite

## 操作流程

1. 從 `設定 → Recipe 管理` 或工具列進入 Recipe 管理。
2. 新增 Recipe，依 1–8 頁面設定完整流程。
3. 先按「驗證」。草稿可保存未完成設定；啟用狀態必須通過驗證。
4. 關閉 Recipe 管理後，在左側選擇已啟用 Recipe。
5. 主畫面會顯示模式、EL 點數與 Dark Profile 數。

## 本版安全界線

V1.4.1 的歷史範圍只開放 Manual CV／CC；目前已支援 Recipe 的 Jsc／Voc、Shared Dark、每 Channel Dark I–V、EL Matrix 與相機同步。

Emergency latch 能阻止 Emergency request 之後尚未送出的 `OUTPUT ON`；正在執行中的 blocking PyVISA call 無法宣稱可被安全強制 preempt。Keysight B2900 實體輸出、readback 與 failure recovery 仍需以低限制、無敏感 DUT 條件進行實機驗證。

程式不會送出 `*RST`。

## 程式結構

- `main.py`：入口
- `gui/main_window.py`：主視窗狀態、Recipe 協調與生命週期
- `gui/main_window_ui.py`：主畫面、工具列、狀態列與訊號連接
- `gui/main_window_devices.py`：相機／SMU 連線、Live View 與一般拍攝
- `gui/recipe_store.py`：四階段 Recipe schema、驗證、時間估算與 JSON 儲存
- `gui/recipe_dialog.py`：Recipe 管理對話框骨架與頁面導航
- `gui/recipe_dialog_pages.py`：Recipe 設定頁的 UI 建構
- `gui/recipe_dialog_logic.py`：Recipe 表單綁定、CRUD、驗證、摘要及匯入／匯出
- `gui/measurement_snapshot.py`：不可變的完整量測有效設定與執行快照
- `gui/device_panel.py`：相機、SMU、Recipe 左側清單
- `gui/camera_controller.py`：RisingCam SDK 控制
- `gui/camera_temperature_monitor.py`：1 秒 polling、latest snapshot、rolling history 與 dedicated CSV
- `gui/camera_temperature_chart.py`：Camera Temperature vs Time presentation-only 趨勢圖
- `docs/PROGRAM_ARCHITECTURE.md`：架構、依賴方向與擴充規則
- `docs/REQUIREMENTS_LOG.md`：使用者需求、狀態、驗收條件及變更紀錄
- `gui/smu_manager.py`：VISA 掃描與連線生命週期
- `gui/smu_base.py`、`keysight_b2900.py`：SMU 身分與安全狀態介面
- `gui/sdk/`：原廠 Python 封裝與 64-bit DLL
- `drivers/usb_x64/`：原廠 64-bit USB 驅動

## Standalone Ruler Scale Calibration Tester

工程驗證工具位於 `tools/ruler_scale_calibration_tester/`，可用既有 RisingCam
`CameraController` Live View/Capture 或 PNG/JPEG/TIFF 檔案，分析任意位置／角度的
金屬直尺，輸出 robust multi-tick `pixels/mm`、`µm/pixel`、OCR/tick cross-check、
scale-bar preview、debug package、batch regression 與 repeatability 統計。

從 repository 根目錄啟動：

```text
run_ruler_scale_calibration_tester.bat
```

完整操作、coordinate convention、OCR requirement、人工 acceptance sheet 與已知限制請見
`tools/ruler_scale_calibration_tester/README.md`。本工具目前不進入 Recipe、不控制白光／
SMU／Relay，也不修改正式 JPG footer 或 TIFF。尺面 Z height 必須等於未來樣品發光面；
synthetic regression 不能代表實際相機辨識率。

## EL 定量注意事項

目前影像仍為 RGB24 預覽／拍攝路徑。若要正式比較不同樣品、stability 前後、EL–I 或 k mapping，還需要 16-bit RAW／灰階路徑、相機線性與 Gain calibration、Dark correction、hot-pixel correction、固定 ROI／解析度及完整同步紀錄。Recipe 已保存這些分析所需的相機條件與 Dark Profile 關係，但尚不能把目前 TIFF 視為完整的定量原始資料。
