# EL／PL 量測設備控制程式

本程式控制 RisingCam 相機、Keysight SMU、Relay 與 GSP-4H 光源，支援多通道 EL Matrix、PL-OC／PL-SC、極性確認及 Dark I–V。版本與雙語修改說明統一來自 `gui/__init__.py` 與 [release_history.json](release_history.json)，GUI「關於」及「檢查更新」使用相同來源。

## 目前流程

Recipe 編輯器有五個分頁：基本／樣品、極性與 Dark I–V、EL、PL、輸出。Recipe schema 為 16，保留舊版遷移，匯入前須通過型別、數值及安全驗證。舊版未啟用 PL 時不自動開啟 PL。

1. 選擇有效 Recipe、填寫各通道 sample ID，選擇輸出目錄。
2. Preflight 確認設備、相機 MONO16 驗證、解析度、曝光／Gain 範圍、輸出空間與安全設定；串流重啟後等待新驗證影格。
3. 進行極性確認與各通道 ROI 選擇。低訊號可選接線組別，選擇及沿用均須符合另一項有效 Voc／Jsc 的符號。Manual 的接線只適用本次手動操作。
4. 啟用的步驟依序執行 Dark I–V、EL、PL-OC、PL-SC。SC-only 依操作者確認的設計，先開白光並等待，再建立 SMU 0 V；不是先建立短路再照光。
5. Shared Dark 在對應正式影像前取得：手動條件前置拍攝；AE 新曝光條件解出後，關閉激發與輸出、等待設定的暗安定時間、取得匹配 Dark，再恢復並安定量測條件。已完成的影像不必等待整批結束才有 Dark。
6. 完成或異常均執行安全關閉。Pixel CSV 在已驗證安全關閉後處理；缺檔、損壞或不匹配不能宣告全部完成。

Dark 等待時間可調整，並不保證所有材料的 persistence 已消失。測試使用模擬設備；實際暗安定時間、光照穩定與接線仍需依設備驗收。

V1.14.4 起 metadata 明示前置 Dark 與未校正 persistence，記錄 runner 內極性、AE 及 Dark 移除／恢復激發歷史；逐項核對與限制見 [Muse V4 核對](docs/MUSE_REVIEW_V4.md)。關閉等待前先請求安全 OFF，worker 等待最多 2 秒後拒絕關閉；設定復原存檔保留 `.damaged-*` 原始檔。

V1.14.5 起未啟用模式中的無效 Recipe 參數也需要修正；Dark 實際曝光容許 1 μs 刻度差異，Gain 仍須完全相同。更新 pending 紀錄損壞會阻擋程式啟動，復原失敗保持設備操作停用；請保留 journal，確認相關程序停止後由維護人員復原，勿手動刪除紀錄略過保護。

## 即時畫面旋轉、鏡像與同區域 DN／AE（V1.17.0）

在即時影像右上方「框選 DN ROI」左邊，負角度向左、正角度向右，範圍 −90°～+90°。可輸入一位小數、用欄位箭頭微調 0.1°，或用左右按鈕調整 1°；「0°」恢復原角度。先轉正電池，再以滑鼠框選欲量測的區域。ROI 方框維持水平／垂直；已有方框時改角度，方框位置不隨影像轉動，DN／AE 重新對應當下框內像素。

同一列另有「左右鏡像」及「上下鏡像」按鈕，可獨立開關，也能同時啟用；再次按下取消，啟用時按鈕反白。鏡像作用於目前畫面的左右／上下，ROI 方框不隨影像翻轉；DN／AE 立即改用鏡像後框內對應的原始像素。單軸鏡像會反轉角度欄位的正負號，使後續左右旋轉方向維持一致。「0°」只重設角度，鏡像需各自取消。

DN 與 AE 使用完全相同的原始像素中心集合，不計旋轉後灰邊，也不以顯示插值值計算 DN。原始長方形可用相機原生 AE；任意角度對應的斜四邊形則先核對原生 AE 已關閉，再以該集合的平均有效 DN 回授曝光／Gain。回授優先調整曝光，達上限才調 Gain；沿用設備與目前 AE 上下限，並限制於 5 s／5000% 內。每次寫入核對讀回，只接受帶有效曝光／Gain metadata 且符合上次設定的新影格；單次收斂需兩張相異影格達目標 ±2%（至少 ±2 DN）。資料不足、超限、逾時或讀回失敗時停止並回報，不改用外接大矩形測光。

旋轉及鏡像僅供即時觀看：MONO16、PNG／JPG 存檔與 Recipe 維持原始座標方向。斷線重連保留本次程式的角度及兩個鏡像狀態，解析度改變清除 ROI；重開程式為 0°、鏡像關閉。手動曝光／鎖定、Recipe 接管與斷線取消回授。Metadata 記錄顯示角度、鏡像旗標、所選多邊形、像素數與控制來源，並明示存檔像素未旋轉或鏡像；原生矩形讀回在此模式僅是診斷資料。實機仍需驗證曝光／Gain 影格 metadata 支援與實際收斂；詳見 [兩項修改審閱報告](docs/SMU_LIVE_AND_ROTATION_REVIEW_20261218.md)。

**Live rotation and mirrors (v1.17.0):** Rotate the live display from -90° to +90° next to Select DN ROI; use 0.1° fine steps, 1° buttons or Reset. Toggle horizontal and vertical mirrors independently or together. A single-axis toggle reverses the displayed angle sign so subsequent rotation keeps its left/right direction; Reset affects the angle only. The ROI stays screen-aligned. DN and AE share the same unresampled source-pixel selection. Nonrectangular source regions use bounded exposure feedback with native AE verified off and fresh frame Exposure/Gain metadata checked. Saved pixels retain their original orientation, with display-only orientation recorded in metadata; Recipe keeps its source-coordinate ROI workflow. Verify frame metadata and convergence on the actual camera before acceptance.

## SMU 手動即時調整（V1.16.0）

在「SMU 手動輸出」選好通道、模式、元件面積及初始設定後按「輸出」，完成本次極性確認並進入 OUTPUT ON，即可修改電流密度（CC）／電壓（CV）與 Compliance。鍵盤輸入以 Enter 或離開欄位確認；箭頭連續調整會在停止 0.3 秒後合併套用最新值。面板顯示等待、套用中及已套用狀態，實測 V／J 繼續監控。

即時調整維持輸出 ON、目前通道與本次確認的極性，CC 依固定面積將 mA/cm² 換算 A，CV 的電流 Compliance 同樣依面積換算。通道、CC／CV 模式及面積須先按「停止」再改；重新輸出仍重新確認極性。超出電流／電壓、Compliance 或功率安全上限時不送命令，恢復上次確認值並回報錯誤。硬體讀回或 routing 驗證失敗時執行安全關閉；停止／Emergency／斷線會取消尚未送出的調整。

**Manual SMU live adjustment (v1.16.0):** After starting Manual output and confirming polarity, edit the CC current density or CV voltage and Compliance while OUTPUT stays ON. Press Enter or leave the field to confirm typed input; arrow edits coalesce after a 0.3 s pause. Pending/applying/applied status and measured V/J remain visible. Updates retain the channel, area and session polarity; stop before changing channel, mode or area. Unsafe values restore the last confirmed settings, hardware/routing failures trigger safe shutdown, and Stop/Emergency cancels pending edits. Device testing is still required before on-site acceptance.

## 手動光源與設備讀回（V1.15.2）

手動「開啟／關閉光源」仍作用於全部四個 CH；開啟會在 L 下套用四通道保存值，再驗證 H。滑桿僅修改目前選定的 CH，不切換 H/L。L 常暗下調整強度不會點燈，必須按「開啟光源」。Recipe 保持「目標 CH＝intensity，其餘＝0」，不覆寫手動保存值。

主面板同時顯示四通道最近完成的 PWM 讀回及依模式判定的輸出狀態；滑桿明示為「手動設定（保存值）」，下方另列設備讀回及差異。Recipe、safe-off、斷線重連後不再混淆兩者；未連線或讀回失效顯示「未確認」。H／PWM > 0 表示控制器輸出啟用，H／0 為零輸出，L 為常暗；這不是實測光強，也無法偵測插錯 CH，仍須核對燈具接線。外部手動改動控制盒後可在「光源設定」重新讀取設備。

被拒絕的手動強度調整會在光源通訊紀錄留下 WARN、CH、值與 ready／lock／busy／關燈待辦等原因；不送出命令，不改變保存值或安全狀態。

**Manual light readback (v1.15.2):** On/Off still controls all four channels; On applies all saved levels while dark before verifying H. The slider edits only the selected CH and never switches H/L. In L, use **Turn Light On** to enable output. All four latest PWM readbacks and mode-derived output states are visible alongside the saved manual setting and an explicit difference indicator. Recipe keeps only the target channel at the requested intensity and preserves manual preferences. Disconnect or invalid readback shows **Unconfirmed**; reconnect shows freshly read values. Output states are controller settings, not measured optical output or wiring detection. Refresh in Light Settings after external controller changes. Rejected edits log their reasons without changing device or safety behavior.

## 影像與量測紀錄

- 科學主檔是 MONO16 TIFF，保留原始容器 DN、有效位深與對齊資訊；RGB 預覽／PNG／JPG footer 是顯示用途。
- 每張 capture 保存 TIFF、所選顯示格式、JSON metadata 與 manifest；metadata 包括相機設定、實際讀回、極性決策、ROI、時間與讀值來源。
- 電壓／電流標示 SMU physical 或 device 座標；極性判斷用的 Voc 不冒充 PL-OC 當下 Voc。
- Dark I–V 與 compliance 異常保留已測資料，異常曝光影像標示 compliance；仍停止輸出。
- Dark 配對須符合實際曝光／Gain。未有偏壓、增益與暗電流校準時，不以曝光乘 Gain 任意外推 Dark。
- 像素 CSV 可選 Raw、Dark-corrected、Exposure-normalized，標示 container DN 與曝光正規化單位。單張 Dark 配對不等同 master dark 降噪。
- snapshot 記錄實際 run directory、sample IDs 及設定雜湊；final manifest 包含本次後處理結果。多格式檔案先暫存再取代，metadata 作為 capture 完成標記；跨檔案操作不是作業系統交易。

## 第一次使用

1. 將 ZIP 完整解壓縮到一般資料夾，不在 ZIP 內執行。
2. 連接並開啟相機，雙擊 `setup_and_run.bat` 建立 `.venv` 並安裝依賴。
3. 後續使用 `run.bat`。

主要設備環境為 Windows 10／11 64-bit、Python 3.11／3.12 64-bit、RisingCam USB 3.0、Keysight B2901BL 及對應 VISA 驅動；建議 Keysight IO Libraries Suite。RisingView 已可讀取相機時通常不必重裝驅動，否則可檢查 `drivers/usb_x64`。僅能回覆 `*IDN?` 不代表支援本系統安全控制。

## 安全與故障復原

SMU／Relay／光源的 OFF 必須由設備確認。Emergency 執行期間禁止新操作與重入；一般關閉等待 worker 安全停止後才拆除硬體。無法確認 Relay OFF 或 worker 未停止時，保留程式與診斷，不宣告安全完成。

設定檔損壞會保留原檔及錯誤；恢復預設值後仍須操作者檢查設定並保存，才解除相關操作阻擋。NaN／Inf 不可解除安全上限。

錯誤視窗顯示當次讀回及例外。回報 ZIP 可包含本機路徑、sample ID、log 與使用者選擇的截圖；寄送前檢查清單及內容。程式只準備郵件，不自動寄送。取消截圖／重建會清理舊附件，磁碟保留最近 20 份生成報告，開啟中的附件受保護。`event/at_error.log` 是當下快照，`logs/` 是建立 ZIP 時的有界日誌。

一般 log 匯出只收 `.log` 與編號輪替檔，最多 32 檔、每檔 2 MiB 尾端、合計 8 MiB，遮蔽常見敏感欄位；原始檔不修改。

## 更新與開發驗證

V1.15.0 起主視窗顯示後預設在背景檢查新版。固定查詢 `weihaochiu/Luminescence_System` 的 main commit SHA，再讀該 SHA 的 `release_history.json`；使用數值三段版號比較，無版號提升的 commit 不提醒。這與現行 main／manifest 發佈流程一致，不依賴另建 GitHub Release 或 tag。

「設定 → 一般設定 → 啟動時自動檢查更新」可關閉；開關、固定 `interval_hours=24`、`last_check_utc`（Unix UTC 秒）、快取與稍後提醒時間儲存在 AppData 的 `update_check.ini`（一般設定說明的 tooltip 顯示完整路徑）。每次嘗試包含失敗均計入 24 小時節流，手動檢查不受此限制；啟用於下次啟動生效，關閉立即隱藏提示。讀取設定或保存檢查時間失敗時略過自動檢查並記錄 log。

V1.15.1 起新版通知改為獨立非模態小視窗，不佔用主畫面空間，也不阻擋主視窗操作；顯示目前／新版號，提供「查看更新內容」、「前往更新」與「稍後提醒（24 小時）」。修改說明在通知視窗中展開；按 X、Esc 或「稍後提醒」會延後 24 小時，不會每秒重新跳出。量測、後處理、拍攝、校正、設備忙碌、Emergency latch、更新復原或關閉期間延後提示；待空閒再顯示。稍後提醒與最近查到的版本跨啟動保留。背景每個 HTTP 請求 timeout 為 5 秒，GUI 在 12 秒後忽略尚未返回的結果；DNS／平台網路中斷可能延後背景 thread 結束，但不等待它退出。無網路／限流／逾時只寫 log，不開錯誤視窗。

**Automatic startup update checks (v1.15.0):** after the main window appears, a background thread reads the main commit SHA and its pinned release history. Numeric major/minor/patch comparison ignores commits without a newer version. Disable this under **Settings → General Settings → Automatically check for updates at startup**. AppData `update_check.ini` stores the enabled flag, fixed 24-hour interval, last attempt in Unix UTC seconds, cached metadata and reminder time; hover over the settings explanation for its path. Failed attempts also count toward the interval. Enabling applies at next startup; disabling hides notices immediately. Manual checks remain available.

Since v1.15.1, a separate nonmodal notification window shows installed/latest versions, **View changes**, **Go to update**, and **Remind later (24 hours)** without occupying the main layout or blocking its controls. Changes expand inside that window. Closing it with X or Escape also postpones reminders for 24 hours, preventing repeated popups. It waits until measurement/postprocessing, capture/calibration, hardware work, Emergency, recovery and shutdown no longer block presentation. HTTP requests use a 5-second timeout; the GUI ignores pending results after 12 seconds. Network failures only log, and shutdown never waits for this daemon worker. Checks only read metadata; **Go to update** opens the existing operator-controlled update mechanism and checks again. There is no automatic code download, execution, hardware command or relaxation of safety gates. Existing GitHub/HTTPS trust and the independent-signature/pinning backlog remain unchanged.

「說明 → 檢查更新」下載固定 commit SHA 的套件並驗證 manifest；操作者確認重新啟動、設備安全關閉後才安裝依賴於獨立環境，再安裝程式。啟動驗證失敗會復原；終止新版程序失敗時保留 journal 待復原。損壞更新紀錄會隔離保存，未知 job／interpreter 路徑不執行。

目前信任根是 GitHub 帳戶與 HTTPS，manifest 提供完整性比對，不是獨立發佈簽章。開發 checkout 不使用 GUI 安裝器。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tools/check_release.py --base origin/main --write-manifest
```

交付遵循 [AGENTS.md](AGENTS.md)：完整測試通過、備份最新 origin/main、檢查 backup 未被追蹤、commit／push 後再核對。備份同分鐘遇同名會加序號，仍只保留最新 10 個 `backup_*.zip`。

## 文件與獨立工具

- [需求紀錄（唯一維護來源）](docs/REQUIREMENTS_LOG.md)
- [Muse 64 項核對與批次交付](docs/MUSE_REVIEW_20261214.md)
- [程式架構](docs/PROGRAM_ARCHITECTURE.md)、[錯誤代碼](docs/ERROR_CODE_REFERENCE.md)
- [Recipe AE](docs/RECIPE_AUTO_EXPOSURE.md)、[PL](docs/RECIPE_PL_CAPTURE.md)、[Channel ROI](docs/RECIPE_CHANNEL_ROI.md)
- `run_camera_linearity_qualification.bat`：相機線性驗證。
- `run_light_linearity_qualification.bat`：光源線性驗證。
- `run_hdr_viewer.bat`：離線 HDR 檢視，不作正式量測控制。
- `run_ruler_scale_calibration_tester.bat`：獨立尺規比例驗證。

不同 Gain 的定量合併仍需增益校準；MONO16 檔案本身不代表已完成相機線性、熱像素、光學幾何或樣品響應校準。


V1.14.6 起 Log ZIP 附 `export_inventory.json`，列出截短／省略檔案，文字匯出遮蔽可辨識路徑與樣品／序號。原始 run 目錄仍含完整路徑、sample ID 與 traceback；圖片、檔名及無標籤資訊需要分享前檢查。若看到 `.capture-*.pending.json`，表示發布可能中斷，請保留並核對 metadata／hash，不要把殘留影像當完成資料。詳見 [逐項核對與復原限制](docs/MUSE_REVIEW_V4.md)。
