# Muse 量測流程與輸出核對 — 2026-12-14

基準 V1.14.1；以下各項依程式路徑獨立驗證。修正整合於 V1.14.3；#22 初始化安全清理已在 V1.14.2 修正，這次保留。

| 項目 | 判定與證據 | 處理及驗證 |
| --- | --- | --- |
| 1 | 確認。execution plan 原本只產生通道後的 `auto_dark_frame`。 | 手動 profiles 在通道前預拍；AE 解出新 profile 後先停止激發、驗證 OFF、完成可設定 Dark 安定等待、拍缺少的 Repeat，再恢復原通道／極性／EL setpoint 或 PL 光源與電路並重新安定。Dark 成功保存才繼續正式影像；取消不恢復激發。新增第二條件 AE 失敗保留首條件 Dark／EL、Dark 中取消不重新輸出的回歸。 |
| 2 | 確認。原本曝光後 readback 的 compliance exception 使影像未存檔，I-V rows 到掃描完成才寫。 | 與安全模組共用 `SMUComplianceError.readback`，SMU 先安全關閉，runner 再保存影像／`ComplianceTripped=true` 後傳播錯誤。I-V 每個 callback 先寫 CSV、flush／fsync，compliance 當下點亦保存。中止不宣稱掃描完成。三個無效安全設定由安全模組固定為停止／OFF 並移除無效 UI。 |
| 3 | 部分確認。損壞 JSON／缺 `RawTiffPath` 原本靜默忽略；重複 Dark 覆寫與舊 jobs 混入成立。已被引用的缺失 TIFF 原本會在 hash 讀取時失敗，損壞 TIFF 原本亦會失敗，並非所有缺檔都靜默通過。 | 核對 measurement manifest 的預期 metadata、拒絕損壞／缺失記錄與重複 Dark；只保留本次 jobs 且 hash／處理版本／曝光一致的 records。失敗寫 `failed`／`partial`，既有 UI 錯誤路徑顯示。測試涵蓋四種缺損、重複 Dark、重跑減少產品。 |
| 15 | 部分確認。多格式直接寫入與 manifest 半列風險成立；成功後處理原本已有 final manifest 更新，異常途中沒有。 | 同目錄 staging 完成全部產品後逐檔 replace，JSON 最後作為完成記錄；每檔 fsync。measurement manifest 整份暫存寫入、fsync、replace。snapshot／I-V 完成檔亦使用共用 atomic helpers。安全關閉後及後處理失敗後重算 final inventory；測試驗證多格式失敗未發布完成記錄、manifest replace 失敗保留原檔、失敗狀態 hash 更新。跨檔案並非單一交易：斷電可能留下沒有 JSON 完成標記的產品，文件未宣稱整組原子。 |
| 16 | 確認。Measured I/V 是 physical SMU 座標，原本未明示；`Voc` 是較早的 polarity 統計。 | metadata／Footer 明標 physical SMU、曝光後讀回，`VocSource`／`JscSource=polarity_check_statistics`；PL-OC 保持 routing 開路，不另接 SMU 量 Voc，明記 `PLCaptureVocStatus=not_measured_open_routing`。 |
| 17 | 配對缺口確認；不同實際曝光／Gain 無校準線性外推不採納。 | 除 requested profile／Repeat／geometry 外，核對 metadata 的曝光／Gain、bit depth／alignment。暗校正要求兩方都有 `ActualExposureMs` 與 Gain readback 欄位且相符；RAW 匯出保留舊曝光欄位相容。這是 metadata 完整性檢查，並非所有 adapter 都能保證逐影格實測來源，詳見下方限制。以 metadata 曝光毫秒正規化，CSV 明標 `ContainerDN`、`DarkCorrectedContainerDN`、`ContainerDN_per_ms`。保留 single-frame Dark 並記錄方法，不稱 master dark。Master dark 可降低隨機噪聲，但須另定樣本數、溫度／bias／gain 校準與異常值方法；本次未自行更改量測方法。 |
| 18 | 確認。`_shared_dark_frames` 保存完整副本且後續無讀取。 | 移除副本 cache；只記錄每 profile 已完成的 Repeat 計數，回歸檢查無該 cache。 |
| 20 | 確認缺少提醒；不能據此斷言所有重疊／小 ROI 都無效。 | 重疊／相同 ROI 或少於 16 像素時顯示確認警告，預設取消。16 像素是操作提醒，並非科學有效性標準；操作者可確認合法使用情境。 |
| 27 | 使用者於 2026-12-14 明確確認保持先白光／照光、再建立 0 V 的意圖。 | 不改 SC-only 初始順序；文件明確光源 ON／開路等待後才接 Relay、建立 0 V。新增初始及 Dark 後恢復均光先於 0 V 的測試。 |
| 28 | 確認。Dark 原本混用 EL exposure mode 與最後一項來源 AE metadata。 | Dark 一律表達 manual 設定曝光，移除來源 `RecipeAE*` 收斂標籤；`DarkProfileProvenancePath` 指向 `dark_profile_sources.csv`，以 Gain／ExposureMs 連結所有來源 mode／channel／所需 Repeat／AE 診斷。重用 profile 也新增來源列，不覆寫。 |
| 30 | 測試未限定排序成立。 | 本模組 `next(rglob(...))` 改為排序或唯一解構；EL JSON 仍限定 `_J...`／`_V...`，不將 Dark 當正式 EL。其餘全域測試由主代理核對。 |
| 31 | 確認。原 preflight 未比較 watchdog。 | 共用估計器計入 Dark 安定及恢復時間，preflight 顯示總時間與單次輸出區間超限警告，包含 PL 開燈等待。AE 是上界，警告不宣稱每次必然中止；主代理已接入確認摘要。 |
| 34 | 確認。EMERGENCY ownership 被當作未驗證而立刻升級外部 fault。 | background runner 等待 SMU Emergency 的 authoritative 完成訊號與 OFF 結果，再檢查所有關閉條件；逾時仍不當作安全。測試驗證正常 Emergency 不發外部 fault。 |
| 36 | 部分確認。缺長度 preflight；但檔名已有 `N000001` 等序號，六位表示法不會單獨造成覆寫；channel／序號前綴也讓常見 reserved sample ID 不直接成為裝置檔名。 | sanitizer 對 Windows reserved basename 額外加前綴；preflight 預估檔名／路徑長度；曝光／J 改 round-trip 精度，metadata 保留完整值。 |
| 37 | 確認。Timestamp 只有秒與無時區。 | capture Timestamp ISO 8601 毫秒及時區，明記 frame received after exposure；電氣與溫度測量時點分別標示曝光後／收到影格後。I-V 每點也有毫秒時區時間。 |
| 38 | 確認。`device_voltage_v` 原本用 setpoint 代替 missing measured。 | 缺失／無效 measured voltage 不繪製，不把命令當作測量；回歸檢查。 |
| 56 | 確認原文件前後矛盾。 | 更新手動預拍與 AE 解出 profile 後、正式影像前取得 Dark 的說明、流程圖與 PL／ROI 文件。 |
| 59 | 確認。snapshot 只有選取的 output root；未核對外傳 sample IDs。 | runner 將實際 run directory 綁入新的不可變、重新 hash 的 snapshot，保留 preflight snapshot hash／root；外傳 sample IDs 與 snapshot 不一致直接拒絕。 |
| 62（分工部分） | EL／PL 結果驗證確有重複；`qimage_to_pillow` 無呼叫。 | 新增共用 `resolve_capture_profiles`，同樣檢查有限整數曝光／Gain、固定 Gain、SDK 上限與 Stop 可行性；移除未使用轉換函式，保留真正使用的 QImage 型別註記。 |
| 64（整合部分） | runner 原本只挑選 polarity 的數個欄位。 | 每張非 Dark metadata 增加完整 `PolarityDecision`，因此安全模組新增 diagrams／contacts 等資料不再丟失；Dark 不宣稱接線極性。 |

## 驗證與限制

新增 `tests/test_output_review_regressions.py` 20 項，涵蓋前置 Dark、取消／compliance／部分 I-V、SC-only 順序、來源追溯、損毀／重複／重跑、實際參數不符、atomic failure、snapshot、座標、時間與 Emergency 等待。

最新相關執行：101 tests／101 通過，58.657 秒，0 failure／error／skip（輸出異常回歸、Pixel CSV、PL、ROI、Recipe AE、Stop）。早一輪 147 項的兩個舊 ContainerDN 表頭斷言已更新，其餘 inactive validation／diagnostic 問題由安全模組修正並重驗。完整套件由主代理在所有模組凍結後統一執行，不能用相關測試代替。

完整套件另揭露 `test_relay_smu_save_and_cancel_failures_all_use_safe_shutdown` 的既有 mock 問題：非 save 分支錯誤替換 `builtins.id`，讓 constructor 在進入安全保護前因 deepcopy 失敗，並被過寬的 `assertRaises(Exception)` 吞掉。已改成 `nullcontext`、測試類別獨立初始化 Qt，精確核對預期例外與 failure 記錄，保留安全關閉斷言；單項四種異常子情境重跑通過（1.543 秒）。這不是前置 Dark 行為斷言變更。

Dark 安定等待預設 1 秒，可設定 0～3600 秒；它不是任何器件 persistence 已消除的保證。這次採預拍，不增加後拍 bracket／master dark。Dark 在長時間量測中的溫度代表性、真實硬體切換與 AE 後恢復穩定仍需設備驗收。磁碟本身故障時無法保證未完成的最後一次 I-V 寫入，但已 flush／fsync 的點會保留；未完成掃描不輸出成功標記。

曝光來源限制：正式 `CameraCaptureBridge` 先取得設定／實際曝光與 Gain getter readback，再以有效 frame metadata 優先，否則使用觸發前的 readback，並保存 verification source。runner 為相容其他 adapter，在缺少 `ExposureUsedUs`／`FrameExposureUs` 時仍以 requested exposure 填入 `ActualExposureMs`；因此不能宣稱任何缺少實測曝光的輸入都會被拒絕。後處理 RAW 的曝光解析仍相容 `ExposureNormalizationMs`／`Exposure`；暗校正另外要求 `ActualExposureMs` 存在，Gain 則只接受 `ActualGainPercent`／`GainReadback`，不以 requested Gain 代替。舊資料或外部 adapter 的欄位來源必須一併核對，欄位名稱本身不構成逐影格讀回證據。
