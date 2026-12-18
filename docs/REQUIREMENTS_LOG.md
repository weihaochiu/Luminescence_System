# EL／PL 量測設備控制程式需求紀錄

## VIEW-ROTATE-001 — 即時影像旋轉、鏡像與相同 DN／AE 框選範圍（1.17.0，2026-12-18）

- 使用者要求在右上方「框選 DN ROI」左側增加左右最多 90° 的畫面角度調整，解決電池手動擺放歪斜。後續明確確認 ROI 不隨影像旋轉，而且 DN 與 AE 都必須使用框選的區域，並追加左右鏡像及上下鏡像。
- 角度範圍 −90°～+90°，一位小數，欄位箭頭 0.1°、左右按鈕 1°、0° 重設。影像項目繞原始中心旋轉；方框獨立於影像，維持螢幕水平／垂直。縮放、平移、符合視窗、原始尺寸及同尺寸連續影格保留角度。
- 左右／上下鏡像各有獨立切換按鈕，可同時啟用，啟用狀態反白。鏡像當前畫面，方框顯示位置保持不變並重新計算 DN／AE 同一精確選區；單軸切換反轉角度正負號以維持後續左右旋轉方向。「0°」只重設角度，各鏡像再次按下取消。
- 反向投影螢幕方框，按原始像素中心建立逐列選取區間；DN 與 AE 共用此集合。灰邊、外接矩形額外像素與顯示插值不納入；完全未選到原始像素的拖曳不取代舊 ROI。改角度重新投影已有固定方框，無有效像素時清除。
- 原始選區可表示長方形時沿用 native AE。否則先確認 native AE OFF，使用相同像素集合的平均有效 DN 回授 Exposure／Gain；曝光優先，限於設備／目前 AE 範圍交集及 5 s／5000% 上限，核對每次讀回。帶有效設定 metadata 的新影格才可驅動，兩張相異影格達 ±2%（至少 ±2 DN）才算單次收斂；單次 15 s、連續模式距上次收斂 30 s 未收斂則回報失敗。
- 手動曝光、鎖定、Recipe 接管、解析度切換、斷線及 stream 變更停止回授；Recipe 使用獨立原始座標 ROI，恢復預覽狀態時可重建原像素選區。SDK AE 校正不套用於直接 DN 回授；在此選區下禁止啟動原生 target 校正。
- 僅旋轉／鏡像即時顯示，MONO16 及 PNG／JPG 存檔方向保持原始方向。此項為先前可選範圍問題未收到回答後採取的顯示功能預設；metadata 明示角度、兩個鏡像旗標及沒有轉換存檔像素。重連保留本次方向狀態，重新開啟為 0°、鏡像關閉；解析度改變清 ROI。Recipe 恢復曝光狀態保留鏡像旗標並重建相同像素集合。
- 右上操作下方另列 ROI／DN／AE，避免窄視窗讀值被擠掉；中英文即時切換不得發硬體設定命令。測試與實機驗收範圍詳見 [兩項修改審閱報告](SMU_LIVE_AND_ROTATION_REVIEW_20261218.md)。
- 交付驗證：本功能共新增 40 項測試（原旋轉 32 項及追加鏡像 8 項）；含鏡像及窄視窗排列修正的相關測試 202／202 通過（18.941 s），涵蓋所有鏡像組合、Qt 正向幾何、固定 ROI、DN／AE、Recipe 恢復、原始存檔像素與翻譯。最終完整 `python -m unittest discover -s tests -v` 共 1,300 項，1,299 通過、1 項因 Windows symlink 權限略過，357.486 s、exit 0。使用獨立副本驗證，未混入另案安全修正；紀錄在 `local/mirror_validation_20261218/local/mirror_related_final.log` 與 `local/mirror_validation_20261218/local/mirror_full.log`。中英文 800／1024／1500 logical px 四種鏡像狀態已檢視，版號／歷史／manifest 檢查通過；尚待實機驗收。
- 前一階段旋轉驗證保留：相關 183／183（18.968 s）、翻譯閘門 43／43（4.246 s），完整 1,292 項中 1,291 通過、1 項 Windows symlink 權限略過（400.092 s、exit 0）。首次完整測試曾因「0°」固定文字未使用語系鍵失敗，已修正後重跑，失敗期間未 commit／push。紀錄保留在 `local/display_rotation_*`；尚待實機驗收。

## SMU-LIVE-001 — 手動輸出期間即時調整參數（1.16.0，2026-12-17）

- 使用者回報手動給電流／電壓後參數全部反灰，要求在手動輸出狀態 live 修改。
- 僅在已連線、支援、MANUAL ownership、OUTPUT_ON 且 authoritative OUTPUT ON 時，開放設定值與 Compliance；通道、模式、面積保留停止後修改。Recipe、極性確認、切換、Emergency、Fault、UNKNOWN、斷線仍鎖定。
- 鍵盤 Enter／離開欄位即套用；箭頭 300 ms 合併，遇監測 I/O 忙碌只重試最新值。即時套用維持 ON、不切 Relay、不開白光、不重新量 Jsc／Voc，沿用當次極性並保留面積換算。
- requested／physical 兩者均驗證安全限制，拒絕時恢復最後成功值。B2900 核對 source mode、Compliance 與 source-level 讀回；收緊 Compliance 優先，放寬則先改 level，避免中間 level × Compliance 超過前後組合。
- 控制器核對 session generation、routing 及前後 OUTPUT ON；停止／Emergency 取消尚未完成的寫入，從不經 live update 發出 OUTPUT ON。通訊／讀回失敗安全關閉，接線錯誤保留 fault latch。
- 驗收涵蓋 CC／CV、正常／反向、單位換算、合併／重試、超限拒絕、讀回／routing 失敗及停止／Emergency；設備行為使用模擬驗證，現場仍需實機驗收。
- 補驗連續編輯改回原值、拒絕後前一筆命令才成功，以及滑鼠按停止造成 focus-out 時不得先送出未確認輸入。相關測試 164／164 通過；完整 `python -m unittest discover -s tests -v` 共 1,260 項，1,259 通過、1 因 Windows symlink 權限略過，342.703 秒、exit 0。已檢視中英文面板與完成版號／歷史／manifest 檢查；測試紀錄為 `local/manual_smu_live_related.log`、`local/manual_smu_live_full.log`。相關測試最初受沙箱暫存檔權限阻擋，改在授權的沙箱外環境通過。

## LIGHT-REVIEW-001 — 手動控制範圍與設備讀回修正（1.15.2，2026-12-16）

- 逐項獨立核對 V1.15.1／2a02751：滑桿 → 80 ms 合併 → brightness 寫入／讀回正常，Recipe 單通道與序列化亦正常；問題在手動全機開關、單 CH 調整與保存值顯示的操作歧義。
- 第 1 項採保留全機開關、主面板同時顯示四通道讀回／輸出狀態。H/L 是全機模式，單 CH 開關需額外管理零值與恢復，且無法在 L 下只開一個 CH 又維持其他 CH 完整狀態；不採此方案以避免擴大硬體／安全狀態改動。原 enable／off 測試與 Recipe 目標 CH＝intensity、其餘＝0 規格保持。
- 第 2 項採保留滑桿手動保存值、明確標示與設備讀回的差異，以免讀回延遲讓連續拖曳跳回舊值。四通道表格只用 state.brightness；斷線／失效顯示未確認，重連使用新讀回。Recipe 不覆寫手動偏好。
- 第 3 項補雙語 L 模式「調整不點燈／開啟才套用四通道並切 H」與 H／零值語意，鎖定訊息旁仍顯示模式說明。
- 第 4 項只增加拒絕調光的有界通訊 WARN，列 CH、值與各 gate 狀態，不發 failed／fault、不改 notice、pending、保存值或 fail-closed。
- 輸出標示由控制器 H/L 與 PWM 推得，不是光強感測，也不能自動識別燈具插錯 CH。SMU／光源／relay 互斥、Emergency、shutdown/recovery 完全沿用。
- 驗收包含四通道全開關、連續拖曳、Recipe 後顯示、safe-off、斷線重連、失聯、雙語 hint，以及各拒絕 gate 不產生副作用；實體接線與發光仍需現場驗收。
- 驗證：相關測試 136／136 通過（光源整合 44、共用控制器 76、Recipe PL 16）。完整套件 1,237 項，1,236 通過、1 因 Windows symlink 權限略過，373.476 秒、exit 0；已檢視中英文主視窗側欄。首次完整執行在既有更新器外部程序測試清理 startup.log 時發生 WinError 32，單項及完整重跑均通過，未修改更新／recovery 程式。紀錄：`local/light_review_full_first_attempt.log`、`local/light_review_full.log`。

## UPDATE-002 修正 — 獨立更新通知視窗（1.15.1，2026-12-15）

- 依使用者回饋，移除主畫面常駐橫幅，改為獨立非模態 QDialog；不佔中央 layout，不阻擋主畫面操作，不自動取得焦點。
- 視窗內保留版本、修改說明、前往更新及稍後提醒。X／Esc／稍後提醒統一延後 24 小時並持久化，避免 timer 立即重新顯示；前往更新先收起並延後通知，再沿用手動流程。
- 量測／後處理、Emergency、未知狀態與既有 busy gate 保持；忙碌時隱藏，空閒後再提示。背景檢查、逾時、節流與硬體安全流程不變。
- 驗收增加非模態獨立視窗／主畫面 layout 不變、X／Esc 不重複跳出、顯示中轉忙碌與恢復測試，並同步雙語 README／release_history 與 manifest。
- 驗證：相關 74／74 通過；完整 `python -m unittest discover -s tests -v` 1,229 項，1,228 通過、1 因 Windows symlink 權限略過，393.420 秒、exit 0。已檢視中英獨立視窗與無橫幅的主畫面，發佈檢查通過。

## UPDATE-002 — 啟動時背景版本檢查（1.15.0，2026-12-15）

- 採用既有固定 GitHub repository/main → SHA → 雙語 release_history 來源，與版號／manifest 發佈一致；不增加 Releases／tags 維護依賴，commit 未升版不提醒。
- 主視窗顯示後由 daemon thread 只讀中繼資料，Qt timer 接收結果；5 秒單次 HTTP timeout／12 秒 GUI 結果等待期限，退出不 join 網路 thread。網路失敗僅 log。
- 非 modal 橫幅顯示新舊版號及 inline 修改說明；延後到量測、後處理、拍攝、校正、手動工作、Emergency、復原與關閉阻擋解除。未知狀態不提示／不交接。
- 一般設定提供開關；AppData update_check.ini 保存 enabled、固定 24 小時間隔、UTC 上次嘗試（含失敗）、快取及 24 小時稍後提醒。關閉立即隱藏；啟用下次啟動檢查，手動檢查不受節流影響。
- 「前往更新」只呼叫既有手動更新入口並重新查詢。檢查不下載／執行程式、不控制 SMU／光源／relay、不更動 fail-closed、Emergency 或 safe-exit。簽章／獨立釘選維持待辦。
- 驗收涵蓋版號順序、新版／最新、失敗、停用、節流與重啟、稍後提醒、雙語、各種忙碌狀態、設定取消／儲存、背景執行與關閉、無效快取及逾時結果隔離。相關測試 71／71；完整 `python -m unittest discover -s tests -v` 1,226 項，1,225 通過、1 因 Windows symlink 權限略過，350.216 秒、exit 0。首次相關測試受沙箱暫存檔權限阻擋，允許沙箱外執行後通過。紀錄：`local/auto_update_related.log`、`local/auto_update_full.log`。完成中英橫幅／一般設定畫面檢視、版號／歷史／manifest 驗證；網路情境及設備使用模擬測試，未宣告實機或現場網路驗收。

## V1.14.3 — Muse 模組核對與修正（2026-12-14）

- 核對原始 64 項，保留部分不成立及科學方法取捨理由；各批測試與交付詳見 [核對紀錄](MUSE_REVIEW_20261214.md)。
- 前置匹配 Dark、compliance 資料保全、相機狀態驗證、設定復原、關閉等待與後處理完整性。
- SC-only 依使用者確認保留先白光再 0 V；schema 16 增加暗安定等待，無效安全選項遷移為固定安全行為。
- 更新復原、日誌遮蔽與檔案上限、錯誤報告保留策略、測試與備份防同名覆寫；完整測試 1,181 項：1,180 通過、1 項 Windows symlink 權限略過，346.702 秒。

此處為唯一維護來源；以下為歷史需求，當前行為請以 README 及最新版本說明為準。

## V1.14.2 靜態檢查修正第一批（2026-12-14）

- 獨立核對 Muse 第 5、6、7、9、22、42 項並補回歸測試；完整核對進度見 [檢查紀錄](MUSE_REVIEW_20261214.md)。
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
- 詳細規格與硬體驗收範圍：[RECIPE_PL_CAPTURE.md](RECIPE_PL_CAPTURE.md)。完整 `.venv\Scripts\python.exe -m unittest discover -s tests -v`：1051 項中 1050 通過、1 因 Windows symlink 權限略過，0 failed／0 errors，原生 exit 0。紀錄：`local/recipe_pl_20261213/full_tests.log`。版號／歷史／manifest、編譯與差異檢查通過；已檢視 EL／PL 啟用及停用、SC 參數與共用 Dark 六張 Qt 畫面。實機驗收仍待完成。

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
- 詳細規格見 [Recipe 各 Channel ROI](RECIPE_CHANNEL_ROI.md)。使用者後續授權再次驗證並推送至 GitHub main；只提交本次色階條的 7 個檔案，既有 HDR 工具列隱藏的 5 個 staged 修改保留且不納入提交。推送前依規則備份最新 origin/main。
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
- 流程、欄位與限制見 [Recipe 各 Channel ROI](RECIPE_CHANNEL_ROI.md)。軟體測試與硬體驗收分別記錄；工作區既有修改保留，不自動 commit／push。
- 驗證：新增 ROI 測試 **23／23 通過**；完整 `unittest discover -s tests -v` **846 項中 845 通過、1 失敗**。唯一失敗是既有 `test_cancelling_lux_measurement_turns_off_light_through_worker` 的 `Worker did not complete`，與本次修改前已記錄的光源 GUI worker 逾時相同；未修改該工具或測試。`compileall -q gui tests` 與 `git diff --check` 通過。已產生並檢視 CH2／ROI2 設定視窗及不同長寬比 footer 圖片；白光與 RisingCam 實機驗收待完成。

## RECIPE-AE-001 — Recipe 自動曝光與 Gain 選擇（2026-11-04）

- 使用者最新要求：既有 Recipe 使用「手動曝光／自動曝光」下拉選單，下方動態顯示所選模式的設定表單；未選用表單隱藏並停用，切換時保留兩邊設定。取代原本兩組表單同時顯示、未選用者反灰的設計。
- 自動曝光提供自動 Gain 或指定單一 Gain；指定 Gain 時只調曝光時間。
- 時間預估同步：Recipe 右側即時計算、開始量測確認說明 AE 預算，執行中約每秒更新，按實際收斂曝光／Dark 去重修正；實際拍攝存檔較慢時允許完成時間延後。上方電流／電壓矩陣維持原樣。
- 自動曝光新增自訂 Stop 清單（含正負與小數），按輸入順序、每級 Repeat 拍攝；收斂 Gain 固定，曝光時間為基準 × 2^Stop。0 可省略，拍攝上限涵蓋所有 Stop，SDK 基準範圍會相應縮小；時間與 Dark 預算同步計算。
- 已加入 schema v13 保存；v12 自動曝光預設 Stop `[0]`，更早 Recipe 預設手動。每 Channel／電氣條件單次 AE 收斂後鎖定 Gain、後拍匹配 Shared Dark、上限估算及失敗／逾時／取消處理。
- 詳細操作、資料欄位、執行順序與驗收條件見 [Recipe 自動曝光規格](RECIPE_AUTO_EXPOSURE.md)。
- 流程模擬：14／14 情境符合預期，相關回歸重跑 152／152 通過；雙通道主情境 4 次 AE、40 EL＋16 Dark、136 個 Pixel CSV 數值驗證通過。含取消／逾時、拍攝失敗與安全關閉未確認時阻擋後處理；本輪未改正式硬體程式。[模擬報告與流程圖](RECIPE_AUTO_EXPOSURE_SIMULATION.md)。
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

## ERROR-EVENT-EVIDENCE-001 — 錯誤說明全面顯示事件證據（2026-12-14）

- 使用者要求 MEAS-101 及其他相關說明不得只有泛用原因／要求閱讀 log，必須直接指出本次失敗位置與已知值。版本 1.12.2。
- 檢查範圍：26 個 registry 代碼的共用 ErrorDialog、ErrorCenter 歷史與參考頁，以及 Recipe／設定、相機、SMU、Relay、光源、檔案、更新關閉與離線工具的錯誤回報入口。
- 共用呈現層優先顯示 actual 清單與 exception，再列 operation、channel、instrument、resource、recipe、sample ID、command、expected、setpoint／compliance；極性低訊號保留專用雙語數值訊息，取樣異常顯示已有 raw_samples 和單位。已知關閉結果一併顯示。
- MEAS-101 的磁碟需求／可用量／差額、相機超限值、SMU 廠商型號、Relay 對應及衝突通道直接呈現；缺少樣品 ID 列出全部受影響通道。
- CFG／REC／FILE 的例外訊息不再藏在細節；Relay 操作附目標通道與 ON／OFF；更新關閉指出 SMU／Relay 失敗步驟，設定儲存與交接例外可見；離線啟動顯示執行檔、模組及工作目錄。
- 獨立量測進度、光源狀態、log 匯出、更新下載與 Email ZIP 建立原已傳遞 reason／detail；維持其具體回覆。系統僅回傳 false 或缺少設備回覆時，明示未確認或 API 限制，不推斷線材、樣品損壞等物理根因。
- 實際事件隱藏推測原因清單；參考頁標明「不是本次診斷」。歷史選取依 event_id 保留，避免同代碼不同事件混淆；所有事件主文使用純文字並套用現有敏感資料遮蔽。
- 驗證涵蓋全部代碼主畫面、原始 log 磁碟數值的預檢→事件→視窗流程、缺少診斷、雙語切換、歷史事件及安全關閉回歸。無需也不執行實機通電驗證。

## ERROR-POLARITY-VALUES-001 — 極性失敗顯示本次數值（2026-12-14）

- 使用者指出 MEAS-202 僅列通用原因，必須查原始 log 才能知道 Voc 過低。手動輸出前的低訊號失敗須直接顯示 Voc／Jsc 代表值、單位、失敗項目與當次有效門檻。
- 分別處理 Voc 過低、Jsc 過低、兩者皆過低；保留讀值正負號，門檻以絕對值比較，等於門檻仍通過。使用量測時 settings snapshot，避免事後設定改動造成訊息不符。
- 低訊號事件隱藏通用可能原因清單，保留精簡檢查建議；原始取樣與設定快照仍在技術細節／診斷中。其他種類失敗保持原說明。
- 版本 1.12.1；以假儀器驗證事件傳遞、安全關閉及雙語視窗，不變更硬體控制或放寬門檻。

## RELEASE-REVIEW-001 — 曝光與 GUI 更新的發佈複查（2026-11-14）

- 使用者授權複查 Recipe 曝光與 GUI 更新後推送 main；版本 1.10.1，保留既有 5 個 HDR staged 修改，獨立快照只包含本次發佈內容。
- 複查 AE 共用啟動／舊事件隔離／設定恢復，以及更新版本／雙語紀錄、固定 SHA 套件驗證、安全退出交接、外部安裝與復原。相關測試 216／216；完整 1003 項中 1002 通過、1 因 Windows symlink 權限略過，程序 exit 0，無 failures／errors。
- 訊息清單與 manifest 依待推送內容生成；發佈前另驗證 Git 封裝套件及 origin/main 備份。本次軟體複查不代表實機收斂或現場升級已驗收。

## RECIPE-AE-ALIGN-001 — Recipe／手動 AE 共用啟動流程（2026-11-14）

- 1.10.1 將手動、連續及 Recipe AE 導向同一 native 啟動入口；Recipe 已經驗證自己的 target／policy／range／ROI，因此不重套預覽參數。
- 策略及測光百分比一致時，Recipe setup／restore 不停止串流、不重寫相同選項；需要改策略（如固定 Gain）才停止配置，重啟後重設範圍與 Channel ROI 並讀回驗證。
- 以 AE 操作世代及串流世代過濾 native callback 排入 Qt 的舊收斂／失敗事件；本次收斂失敗仍回報失敗，不將近似亮度或 timeout 視為成功。
- 保留既有 Recipe 目標、曝光 Stops／Gain 約束與 timeout；metadata 記錄 `RecipeAEStreamRestarted`。軟體測試與實機驗收分開，不保證所有樣品皆可收斂。
- 驗證：AE／更新介面相關 186 項全部通過；完整測試 1003 項，1002 通過、1 因 Windows symlink 權限略過，exit 0，無 failures／errors。升版後關於視窗測試改為核對當前中英發佈紀錄，修正首次完整測試的舊版文字假設；未修改 GUI 更新功能行為。版號／歷史／發佈雜湊檢查與 diff 檢查通過。量測設備與原失敗 Recipe 的收斂仍待實機驗收。

## UPDATE-001 — GUI 自助更新、每次升版與修改說明（2026-11-14）

- 使用者要求將既有 BAT 的 GitHub main 更新流程整合 GUI，讓設備使用者自行檢查／下載／安裝；每次程式交付必須變動版號，發現新版時除版號外必須說明具體修改。
- 入口為「說明 → 檢查更新」，顯示目前版號／commit、遠端新版、所有較新版本的雙語修改紀錄；關於顯示本版內容。正式紀錄為 `release_history.json`，交付檢查與 AGENTS.md 同步規範。
- 下載固定 SHA、驗證 package／manifest、背景處理；安全退出後外部程序備份與安裝。量測、拍攝、校正、手動設備工作及資料後處理時禁止更新；強制退出不能授權更新。
- 保留使用者資料、設定、舊 Python 環境；僅管理已知發佈檔案，local changes 阻擋。首次 BAT 部署以發佈清單建立基準，Git 開發工作區只查詢不套用。
- 安裝失敗／啟動未確認復原；中斷後由 bootstrap 恢復；成功及復原後不自動連設備。測試使用模擬下載、臨時安裝目錄與 fake hardware；實機與真實網路部署仍需另行驗收。
- 本次版號 1.10.0；使用者當次要求保留既有 staged 修改，不 commit、不 push。
- 驗證：相關測試 76／76；完整測試 996 項，995 通過、1 因 Windows symlink 權限略過，無失敗。首次既有 SMU debounce 測試失敗，未更動該程式／測試，單獨與完整重跑均通過。完成雙語更新視窗／關於畫面檢視，以及真實外部程序的模擬安裝、啟動確認及中斷復原驗證；設備／網路部署另行驗收。

文件版本：1.6
最後更新：2026-10-07（UTC+8）

## HDR-VIEW-001 — 獨立離線批次 HDR 觀看工具（2026-10-09）

- 目前狀態（2026-11-19）：依 HDR-FOLLOWUP-001 暫時關閉／暫緩，移出目前 follow 清單；實際 EL 資料驗收暫緩，未標記為通過。以下保留原始需求及歷史驗證紀錄。
- 使用者確認：選取完整資料夾，自動依量測批次、樣品、通道、設定電流密度、Gain 分組；同曝光 Repeat 先平均，每組至少兩種曝光才生成 HDR。不同批次與 Gain 不混合。
- 入口：主程式上方工具列按鈕啟動獨立 process，亦提供 standalone BAT；不操作相機、SMU、Relay，不更改 Recipe/runtime。
- 輸出：未校正 float32 TIFF、觀看用 16-bit TIFF／PNG、逐組 JSON 與整批 CSV；原檔保留，新建輸出資料夾，後續掃描排除已生成結果。
- 生成於背景執行，提供進度、已用時間、預估剩餘時間與完成時間、取消及失敗原因。缺失或矛盾 metadata 不自行猜測；完成組別保留。
- 校正升級：預留校正介面及處理版本；第一版僅供觀看、假設線性、不可用於 EL 定量比較。既有 HDR removal 仍適用主程式的拍攝／Recipe，不禁止本次明確要求的離線觀看工具。
- 狀態：軟體實作完成（2026-10-09）；新增 HDR tests 20/20、完整 regression 775/775 通過。Qt 視覺 QA 已生成三個 synthetic J 組別並檢查工具列／視窗版面；實際 EL 資料验收需另行確認。

## LIGHT-002 — 光源 CH 自訂名稱（2026-10-07）

- 「設定 → 光源設定」提供 CH1～CH4 使用者命名欄位，自動保存並恢復；Sidebar CH 下拉選單顯示 CH 編號及名稱，例如「CH2（藍光光源）」。
- 留白回退至 CH 編號，改名／重譯保留選取、強度與整數硬體身份，不送控制命令。名稱不代表已確認接燈，這次不增加通道停用或自動偵測。

## LIGHT-001 — GSP-4H 光源整合（2026-10-06）

- 確認的 UI：單一 Sidebar「光源控制」，包含連線狀態／自動連線、全機開關、CH 下拉選單及該 CH 強度；共用現有手動拍照，不增加另一組拍照控制。
- 進階配置置於「設定 → 光源設定」：串口與轉接器資訊、掃描／手動連線／安全斷線、同位檢查、啟動自動連線偏好、上次成功設備、全機／四通道讀回及紀錄匯出。
- 強度 0～255 為 PWM 設定，四通道獨立保留；切換選單不操作硬體；連線不自動點亮，讀回不覆蓋保存值。
- 量測啟動與手動極性流程先取得光源互鎖及新關燈讀回；未知狀態禁止暗環境量測。Emergency、關閉程式及量測 safe-shutdown 接入光源清理及驗證。
- 無 GSP-4H session 可正常使用原 EL 功能；保留既有 Relay 白光。Recipe／PL 自動光照整合列為後續功能。
- 完整需求與驗收條件同步記於根目錄 `REQUIREMENTS_LOG.md`。

## Current requirement — I18N-ERROR-001

- 狀態：已完成（2026-08-25）。
- 支援語言：`zh-TW`、`en-US`；語言設定獨立持久化並支援 runtime signal/retranslation。
- canonical compatibility：Recipe／Settings／Manual SMU 不保存翻譯文字；legacy 中文值在讀取時映射，原始檔不做破壞式覆寫。
- error architecture：中央 Registry／Reporter／Context、統一 Error Dialog、可搜尋與篩選 Error Center、500 筆 bounded Session History、diagnostics copy 與 exact-code deep link。
- safety：沿用既有 SMU OUTPUT OFF、Relay routing、Emergency、close safety 與 measurement abort 流程；Critical 無 Ignore／Continue。
- 文件與測試：`USER_MESSAGE_INVENTORY.md`、由 registry 生成的 `ERROR_CODE_REFERENCE.md`、migration audit，以及 i18n/error GUI/canonical/safety automated regression。

### I18N-ERROR-002－第二輪雙語與錯誤復歸稽核

- 狀態：已完成（2026-08-25）。
- 使用者原意：依實際程式碼逐項確認 Error action 真實可執行、SMU reconnect 不破壞 OUTPUT safety latch、MainWindow runtime retranslation 完整、inventory 能發現間接動態文字、diagnostics 不外洩敏感值，並修正 Recipe legacy 預設回歸。
- 驗收條件：無 handler 不顯示 action；無 generic Retry；measurement 中不 reconnect；SMU 僅 reconnect 明確選定 resource 並重新執行 verified OUTPUT OFF；MainWindow 代表性 UI 雙向即時切換且 canonical data/signal 不變；scanner 涵蓋 IfExp、nested signals 與 indirect presentation；registry action 白名單；敏感 context/exception/traceback 在 log/history/copy 前遮蔽；缺少 compliance action 維持 confirm。
- 影響模組：`core/error_*`、`gui/main_window_*`、`gui/dialogs/error_dialog.py`、Device／SMU／state presentation、locale/registry resources、Recipe migration、inventory generator、tests 與 i18n/error docs。
- 相容性／資料遷移：不改 Recipe schema；舊中文值仍只在讀取時映射，新資料持續寫 canonical value。語言設定不進入 Recipe、measurement metadata 或 hardware workflow。
- 安全風險：只重接既有 recovery boundary，不更改 measurement sequence、SCPI protocol、Relay protocol 或 Emergency precedence。任何未知 OUTPUT 狀態均 fail closed。
- 測試與驗證：新增 Error action/mapping、MainWindow runtime i18n、inventory scanner、diagnostics redaction 與 Recipe default regressions；完整命令與結果記錄於 `I18N_ERROR_SYSTEM_MIGRATION.md` 及本次 Git 報告。
- 取代或關聯需求：補強 `I18N-ERROR-001`，不取代既有 SMU／Relay／Emergency／close safety requirements。

### I18N-ERROR-003－SMU safety fault 實體 identity 綁定

- 狀態：已完成（2026-08-25）。
- P0 原因：舊版只保存 OUTPUT UNKNOWN boolean；A disconnect 後，任何新 driver 都可能繼承 latch，導致 B 的 OUTPUT OFF readback 錯誤清除 A 的 fault。
- 驗收：第一次 fault 保存 immutable VISA/serial/manufacturer/model/IDN；serial 為強 identity；同 resource／不同 serial 拒絕，同 serial/model／新 resource 可受控復原；identity 跨 unbind 保留且不可覆寫；所有 normal/auto/reconnect/bind/recovery path fail closed。
- 復原成功條件：相同實體 SMU、authoritative OUTPUT OFF、Relay routing OFF、White Light OFF 全部驗證成功後，才清除 identity、UNKNOWN/fault latch 並回到 IDLE/READY。
- Error boundary：SMU-203/205 context 優先使用 fault target；OUTPUT OFF unconfirmed、unexpected output、compliance、generic failure 改由 canonical `SMUErrorKind` 決定 code，不解析翻譯文字。
- Diagnostics/i18n：補強 JSON credential、access/refresh token、Authorization schemes、URL query redaction；AE metering list-joined tooltip 完成雙語並納入 scanner regression。
- Persistence assessment：unresolved fault 尚不跨 process restart；現行沒有 atomic hardware-fault journal，本次保留為明確 remaining risk，不以非原子 QSettings 草率擴張。

註：版本摘要中的「Recipe 停用／暫緩」只描述當時版本，現行狀態一律以 FLOW-ELM-001 與 V1.8.2 為準。

## Current requirement — CAL-RULER-001

- 狀態：軟體實作完成（V1.9.0）；實際相機＋鐵尺大量辨識 acceptance 待執行。
- 使用者原意：先以 standalone engineering tester 驗證任意 XY／0–360° 鐵尺 detection、旋正／mild perspective rectification、1 mm/5 mm/10 mm tick、尺上單／雙位數 OCR、geometry/OCR cross-validation、robust long-span pixels/mm、µm/pixel、scale bar preview、debug evidence、batch regression 與 random-placement repeatability，再決定是否整合正式 Recipe。
- 架構：新增無 Qt／硬體依賴的 `core/calibration/` 與只向下呼叫 service 的 `tools/ruler_scale_calibration_tester/`；Camera mode 重用既有 `CameraController`，不複製 SDK wrapper。
- Coordinate gate：rectified image 只供 detection/OCR；accepted references inverse-transform 回 original frame，最後 `pixels/mm` fitting 對應 original stored image plane。ruler marking surface Z 必須等於未來 sample emission surface Z。
- OCR：可替換 interface；第一版採 optional pytesseract＋使用者明確安裝的 Windows Tesseract executable；unavailable 時顯示原因、不自動下載、不回傳假值。OCR outlier 可由 geometry 拒絕／提出 correction，但 raw 與 correction 均保存。
- Quality：min usable intervals 10、min span 10 mm、positive finite scale 與 fit consistency 為必要 gate；quality_score 是 documented engineering score，不宣稱 probability。
- Evidence：Original/rectified/threshold/edges/ticks/OCR/final overlay 與 result JSON；`local/generated`、dataset、OCR cache 不進 Git。Batch 回報 detection/OCR/calibration counts、mean/SD/CV/failure reasons；GUI 累積 repeatability N/mean/SD/CV/min/max/max deviation，不先宣稱門檻。
- 明確排除：不修改 Recipe、polarity、measurement runner、SMU output、relay safety、正式 JPG footer 或 TIFF；不自動控制白光。
- 驗證：21 項 unit/synthetic tests 涵蓋 scale math、scale bar、perfect/missing/false/noisy tick、OCR sequence/outlier、0/30/90/135/180/270°、mild perspective、no ruler/no ticks/insufficient ticks/OCR unavailable/debug package/batch；完整 repository regression 511/511 通過。實際辨識率不得由 synthetic tests 推論。

### CAL-RULER-002－Physical pitch、evidence 與 repeatability 強化

- 狀態：已完成（V1.9.1）；實際相機＋鐵尺 acceptance 仍待執行。
- Correctness gate：`periodic_pitch_px` 不再直接當作 px/mm；評估 1/2/5/10 mm hypotheses，只有完整 tick hierarchy 或已 association 的相鄰公分 OCR 能產生 `tick_hierarchy_verified`／`ocr_verified` PASS。ambiguous physical pitch 一律 FAIL，不受 quality score 影響。
- Evidence：`CalibrationService` 保存 exact raw ndarray copy；debug package 以 tifffile 寫出 exact `raw_input.tiff`，另存 preview/intermediate overlays 與包含 dtype/min/max/source/pitch hypotheses 的 JSON，不把 pixels 塞進 JSON。
- Source/UI：Live View 與 Captured 分離；camera identity 綁 device、scientific frame sequence、capture timestamp，file identity 綁 absolute path、mtime、size。結果顯示實際 analyzed frame/source。
- Repeatability：Analyze 不自動新增 run；只有 physically verified success 可人工加入，同 source identity 防重，並輸出逐 run 與 N/mean/SD/CV/min/max/max deviation 的 UTF-8 CSV。
- Dependency/launcher：OpenCV 因 reusable core 直接使用維持 mandatory；pytesseract 改放 tester `requirements-ocr.txt`，Tesseract executable 由使用者另行安裝且有雙語診斷。根目錄 BAT 使用既有 `.venv`，不自動安裝。

## Current superseding requirement — HDR removal

- 狀態：已完成（2026-08-14）。
- 現行產品不包含 HDR UI、設定、Recipe schema、runtime、snapshot、preflight、output、Profile 或專用模組。
- 舊 Recipe 的 legacy `hdr` key 只在載入時忽略，重新儲存後移除。
- 本文件後續所有 HDR 條目只保留為歷史需求紀錄，不代表現行功能或相容性承諾。

## 1. 強制維護規則

本文件是後續使用者需求的正式追蹤紀錄。每次新增、修改、取消或延後功能時，開發者必須：

1. 在修改程式前新增或更新需求項目，記錄使用者原意、必要細節、驗收條件與影響模組。
2. 不確定之處標記為「待確認」，不可自行推測成已確認需求。
3. 實作完成後將狀態改為「已完成」，記錄版本與測試；未實作不得標示完成。
4. 若使用者改變決定，保留原紀錄並新增「取代／取消」說明，避免歷史需求消失。
5. 同步更新 `PROGRAM_ARCHITECTURE.md`（若架構有變）及 README 版本紀錄。

狀態定義：

- `已完成`：程式與測試已包含此需求。
- `已確認／待實作`：需求已明確，但目前版本尚未完成。
- `暫緩`：刻意不在目前階段實作，需保留原因。
- `待確認`：仍需使用者決定關鍵行為。
- `已取消／已取代`：不再適用，並指向新的需求 ID。

## 2. 架構與維護性

### RELAY-001－通用 USBRelay8 設定與白光群組

- 狀態：已完成（2026-08-10）
- 使用者要求：以通用 8-channel USB HID Relay Controller 支援 USBRelay8（VID `0x16C0`、PID `0x05DF`），將白光建模為 `white_light` Group（CH1 + CH2），而非在主畫面硬編碼 channel。
- 驗收：設定頁可編輯／保存 CH1～CH8 與 Group；啟用群組之間不得重複使用 channel；主畫面只使用 `group_on/off("white_light")`；ON 失敗 rollback，OFF 繼續嘗試全部 member；多個無序號相同設備不自動連線。
- 測試：`tests/test_relay.py` 涵蓋 Channel、Group、rollback、OFF 容錯、設定 round-trip 與裝置歧義。

### ARCH-001－功能模組化

- 狀態：已完成（V1.3.4）
- 使用者要求：將程式各項功能模組化，避免單一 Python 檔案過大，降低後續維護困難。
- 驗收條件：
  - 主視窗的 UI 建構、設備操作與 Recipe/HDR 協調具清楚邊界。
  - Recipe 對話框的頁面建構、EL 點位邏輯與資料管理分離。
  - HDR 數值處理與檔案輸出分離。
  - 原有公開入口及功能行為保持相容。
- 影響模組：`main_window*`、`recipe_dialog*`、`auto_hdr.py`、`hdr_output.py`。
- 驗證：重構前後 36 項既有測試通過；另增模組結構測試。

### ARCH-002－禁止為拆分而拆分

- 狀態：已完成並持續適用。
- 使用者要求：不可為了縮短檔案而造成檔案過度零碎。
- 驗收條件：
  - 以責任、生命週期、I/O 邊界與可測試性決定是否拆檔，不以固定行數機械判斷。
  - `recipe_store.py` 保留 schema、遷移、驗證及時間估算的完整性。
  - `auto_hdr.py` 保留曝光規劃、過曝判定與合成的完整數值流程。
  - 不建立只有單一小函式、無獨立責任的模組。

### DOC-001－程式架構文件

- 狀態：已完成（V1.3.4）
- 使用者要求：建立記錄程式架構的 Markdown 檔案。
- 驗收條件：`docs/PROGRAM_ARCHITECTURE.md` 必須包含模組責任、依賴方向、安全邊界、資料流、擴充準則及測試策略。

### DOC-002－後續需求必須詳細記錄

- 狀態：已完成並持續適用。
- 使用者要求：後續所有要求都詳細記錄在檔案中。
- 驗收條件：每項要求必須有 ID、狀態、使用者原意、驗收條件、影響範圍與版本／驗證結果；修改或取消時保留歷史。

## 3. Recipe 與量測流程

### FLOW-001－四階段 EL Recipe

- 狀態：已由 FLOW-ELM-001 的 EL Matrix 執行模式部分取代；Legacy 設定保留相容讀取。
- 流程：
  1. 白光下量測 Jsc／Voc 並確認極性。
  2. 關燈、等待暗態穩定、執行 Dark I–V。
  3. SMU 回零且 OUTPUT OFF 後，拍攝所有唯一相機條件的 Dark Frames。
  4. 依電流／電流密度或電壓點位拍攝 EL。
- 執行狀態：Legacy `el_sweep` 只作相容讀取；正式硬體執行由 FLOW-ELM-001 的 snapshot-driven EL Matrix 流程取代。

### FLOW-ELM-001－多 Channel EL Matrix 自動量測

- 狀態：已完成並補強（V1.8.1）。
- 提出日期：2026-08-14（UTC+8）。
- 使用者原意：將已驗證的 Camera Gain／Exposure Matrix 正式整合至 Recipe，依序量測固定 CH1～CH4 中已啟用者。
- 詳細行為：先對全部啟用 Channel 逐一 route 並完成 polarity；verified SMU／白光／routing OFF 後拍一次 Shared Dark。再逐 Channel break-before-make route、重套該 Channel factor、暗態穩定、Dark I–V、verified OUTPUT OFF，最後執行 J → Gain → Exposure → Repeat。同一 J 內 SMU OUTPUT 保持 ON，stabilization 只執行一次。
- 驗收條件：Logical Channel 不保存 physical relay；Area 逐 Channel 計算 Source Current；Channel transition 必須先 verified OUTPUT OFF 再使用既有專用 routing API；任何 stop/error 走共用安全關閉。
- 影響模組：`recipe_store.py`、`recipe_dialog*`、`el_matrix_plan.py`、`el_matrix_runner.py`、`el_matrix_hardware.py`、`smu_control.py`。
- 相容性／資料遷移：schema v8；已知舊版明確 migration，缺少重要欄位維持 draft 並列出人工確認項目，future schema 及未知新版欄位拒絕匯入。
- 測試與驗證：`tests/test_el_matrix.py` 與完整 unittest suite。

### OUTPUT-ELM-001－RAW TIFF 與下方 Footer JPG

- 狀態：已完成並補強（V1.8.1）。
- 詳細行為：同一次正式 capture 的 RAW frame 保存 TIFF、更新既有 Live View，並從 copy 建立原圖下方中性灰底／白字三行 Footer JPG；Sample ID 僅在 filename 使用 sanitized 版本。
- 驗收條件：TIFF 尺寸與 pixel bytes 不變；Footer 不覆蓋相機有效畫面；Dark 不顯示 J=0／I／V；正式 metadata 與 manifest 持續保存高精度數值。
- 影響模組：`camera_capture_bridge.py`、`measurement_output.py`、`el_matrix_runner.py`。

### UI-ELM-001－Modeless Progress、Runtime ETA 與 Live View

- 狀態：已完成並補強（V1.8.1）。
- 詳細行為：Summary 在任何 SMU/routing 操作前確認；runtime window modeless，由 worker progress single source of truth 更新 overall monotonic progress、剩餘張數、時間與 finish time。關閉 X 只隱藏視窗，不停止 worker。
- 驗收條件：正式 frame 仍由既有 CameraController pull-mode signal 更新主畫面；bridge 不啟動第二 stream、不插入 preview exposure；Progress Stop 呼叫既有 safe stop。

### FLOW-002－Start／Stop 必須獨立

- 狀態：已完成介面。
- 要求：開始量測與停止按鈕必須位於獨立操作列，不可放在 Recipe 選擇區內。
- 安全限制：Start 只有在 Recipe、設備與輸出 preflight 全部通過時可用；worker 存在期間只保留 Stop 與 Emergency 等安全控制。

### RECIPE-001－Recipe 相機策略選單移除

- 狀態：已完成（V1.3.3）。
- 要求：移除未實作且容易誤解的 Quantitative／Piecewise／Inspection 相機策略；新版 JSON 不再保存 `camera.strategy` 與 `use_camera_override`。
- 相容性：舊 Recipe 可以載入，重新儲存時移除廢棄欄位。

### RECIPE-002－非 HDR 逐點相機條件

- 狀態：已完成（V1.3.3）。
- 要求：HDR 關閉時，每個 EL 點位的 Exposure、Gain、Frames、Frame interval 都必須明確填寫；相機頁數值只供新增、產生及批次填入，不可作為隱含 fallback。

### RECIPE-003－HDR 開關整合到 EL 點位頁

- 狀態：已完成（V1.3.2）。
- 要求：刪除獨立 HDR Recipe 頁；`啟用 HDR` 位於 `5 EL 點位` 頁。
- 行為：啟用後相機欄位反灰並顯示「啟用 HDR」；關閉後恢復先前逐點值。

### RECIPE-004－完整量測快照

- 狀態：已完成資料契約；待執行層實際呼叫。
- 必須保存：完整 Recipe、HDR 系統設定及雜湊、T0 Profile、實際曝光計畫、每段飽和判定、提前終止結果、相機／SMU 條件與輸出檔案清單。

## 4. HDR

### HDR-001－詳細設定集中於「設定 → HDR」

- 狀態：已完成（V1.3.1）。
- 要求：Recipe 僅保存是否啟用 HDR；曝光策略、Gain、frames、門檻、ROI、Dark、輸出與 Aging 規則集中於系統設定。

### HDR-002－T0 與 Aging／重複量測

- 狀態：已完成介面、Profile 與相容性檢查；待量測執行層。
- T0：執行全域預掃描、固定 Gain、決定曝光段並建立樣品專屬 Profile。
- Aging：必須匯入相容 T0 Profile，不重新自動選曝光；核對 Sample ID、相機、Recipe、掃描條件、pixel format 與算法版本。
- 每次 Aging 仍需重新拍攝相同曝光條件的 Dark frames。

### HDR-003－嚴重過曝提前終止

- 狀態：已完成數值與輸出模組。
- 要求：曝光由短至長；每段先拍第一張判斷。若有效 ROI 飽和比例達門檻，保存該判斷幀、排除該段合成、跳過該段剩餘 frames 與所有更長曝光。
- 稽核：manifest 與快照記錄 Planned／Captured／Valid／Excluded／Skipped 及原因。

### HDR-004－HDR 強制輸出

- 狀態：已完成輸出模組；待執行層接線。
- 強制保存：每曝光全部原始 EL TIFF、全部原始 Dark TIFF、Master Dark、`HDR_linear_float32.tiff`、JSON／CSV manifest 與 T0 Profile。
- 選配：8-bit preview PNG，只供顯示，不可用於定量分析。

## 5. 資料輸出與 UI

### OUTPUT-001－全解析度像素 CSV 為選配

- 狀態：已完成（V1.2.2）。
- 要求：Dark I–V 與 EL scan summary CSV 維持必要；全解析度 Raw／Dark-corrected／DN/s CSV 預設關閉。
- UI：勾選時先顯示可能達數百 MB／點的容量警告，使用者可取消。
- 可回溯性：關閉時仍可由保留像素值的 TIFF、Master Dark 與 metadata 日後產生。

### CAMERA-TEMP-001－Camera Temperature Monitoring V1

- 狀態：已完成（V1.7.0）。
- 提出日期：2026-08-13（UTC+8）。
- 使用者原意：可靠讀取 RisingCam 感測器溫度，提供 GUI 即時顯示、單純趨勢圖、完整 dedicated CSV，並把 capture 當下最近有效溫度 snapshot 寫入所有正式影像 metadata；telemetry failure 不得影響相機、EL 或 HDR。
- SDK 契約：只使用 repository bundled `gui/sdk/nncam.py` 的 `Nncam.get_Temperature()` 與 `NNCAM_FLAG_GETTEMPERATURE`；原始 signed integer 單位為 0.1 °C，controller 除以 10。
- 生命週期：camera connect 後固定 1 秒 polling；disconnect/shutdown 必須先 stop timer、flush/close CSV、清除 latest sample，才可關閉 SDK handle；disconnect 後不推算 cooling curve。
- GUI／Chart：繁體中文顯示 `xx.x °C` 或 N/A；QtCharts 顯示時間、溫度、目前值與 session min/max，rolling buffer 30 分鐘；關閉 chart 不停止 monitor/log。
- Log：AppData `logs/camera_temperature_YYYYMMDD_HHMMSS.csv`，欄位 `timestamp,temperature_c`，ISO 8601 timestamp 含 milliseconds/timezone；disk 保存全 session 有效資料。
- Metadata：使用 `CameraTemperature_C`、`CameraTemperatureTimestamp`；只消費 monitor latest snapshot，不同步 query SDK；sample age 超過 3 秒視為 stale，unavailable/stale 時省略欄位，不偽造 0 °C 或 `None`。
- 輸出：一般 TIFF／PNG／JPEG／BMP 使用既有同名 JSON sidecar；HDR raw EL、Dark、Master Dark、linear float32 TIFF 與 preview PNG 各自使用 sidecar，pixel data/bit depth 不變。
- Non-fatal：temporary error/invalid/unavailable 跳過當次 sample 並繼續 polling；unsupported 相機顯示 N/A、停止重複 query/error spam，其他相機功能保持正常。
- 明確排除：Camera state machine、event marker、TEC/PID/fan、warning/alarm、over-temperature shutdown、自動停止量測與可調 sampling interval。
- 影響模組：`camera_controller.py`、`camera_temperature_monitor.py`、`camera_temperature_chart.py`、`main_window*`、`image_io.py`、`hdr_output.py`。
- 驗證：`tests/test_camera_temperature.py` 25 項專門測試與完整 suite 239 項全部通過；`python -m compileall .`、`git diff --check` 通過。

### UI-CAM-DNROI-001－Live View Scientific DN ROI／SDK AE Metering ROI

- 狀態：已完成（2026-08-19 AE metering scope correction）。
- 提出日期：2026-08-19（UTC+8）。
- 使用者原意：EL Live View 真正關注的通常是中央元件區域；whole-frame Mean DN 會包含大量黑色背景，因此使用者需要直接在 Live View 框選關注區域，並即時查看該區域的 Scientific Effective DN 平均值。
- 詳細行為：只實作 `Live View → User ROI → Scientific Effective DN Mean → 即時顯示`。ROI 使用原始 image-pixel coordinates；相同解析度的新 frame 保留 ROI，解析度變更、影像清除或相機中斷時清除 ROI。數值只取自既有 `scientific_frame_ready` 的 `uint16 H×W` scientific frame，並沿用既有 Effective DN alignment interpretation。
- 驗收條件：一般模式保留 ScrollHandDrag／wheel zoom／Fit to Window／Actual Size；選取模式完成後自動恢復平移。ROI overlay 只存在於 scene，不修改 QImage、scientific ndarray 或輸出像素。Alignment unknown 時顯示無法判定；左側 whole-frame MeanEffectiveDN 語意保持不變。
- ROI coordinate contract：`(x, y, width, height)` 一律是原始 image-pixel integer coordinates，採 `scientific[y:y + height, x:x + width]`；負值、零尺寸與超界 ROI 明確拒絕。Fit／100%／zoom／pan 只改變 view transform，不改變 ROI 座標。
- Scientific DN source：唯一來源是既有 `CameraController.scientific_frame_ready` 的 `uint16 H×W` scientific ndarray；MainWindow 只保留 latest frame reference，不 copy full frame，不使用 QImage／QPixmap／preview RGB／`equivalent_brightness_8bit()`。
- Auto Exposure 修正需求：同一個 user DN ROI 必須同時作為 Scientific Effective DN analysis ROI 與 RisingCam SDK Auto Exposure metering ROI；GUI 只能透過 `CameraController` public API 呼叫 `put_AEAuxRect()` 並以 `get_AEAuxRect()` 完整 readback 驗證。Clear、camera open 與 resolution change 必須明確恢復 `(0, 0, current_width, current_height)`。
- SDK percent 語意：`NNCAM_OPTION_AUTOEXPOSURE_PERCENT=100` 必須保持不變；依 bundled SDK 定義，其語意為 full active AE ROI average。只有 active AE ROI 等於完整影像時，才等同 full-frame average。
- Calibration／convergence 邊界：whole-frame `_latest_mean_effective_dn`、`_latest_effective_dn_fraction` 保持 diagnostic 語意；代表 SDK AE metering feedback 的判斷必須另用與 verified active AE ROI 一致的 Metering Mean Effective DN。Calibration profile 必須以 ROI geometry 隔離，禁止 full-image profile 無察覺地套用 custom ROI。
- 實際修改檔案：本階段修改 `docs/REQUIREMENTS_LOG.md`、`docs/PROGRAM_ARCHITECTURE.md`、`gui/camera_ae_calibration.py`、`gui/camera_controller.py`、`gui/main_window_ui.py`、`gui/main_window_devices.py`、`tests/test_camera_ae_roi.py`、`tests/test_camera_ae_calibration.py`、`tests/test_camera_exposure.py`、`tests/test_camera_scientific.py`、`tests/test_live_view_dn_roi.py`；沿用前一階段未改寫的 `gui/scientific_dn.py::mean_effective_dn_roi()` 與 `gui/widgets.py::ImageView` image-pixel ROI／overlay。
- 相容性／資料遷移：不保存 ROI；不變更 Recipe、measurement、metadata、影像輸出或 capture dimensions。
- 安全風險：只設定 AE metering rectangle，不得使用 acquisition/crop ROI，不得改變 full-resolution capture、輸出 pixels、Recipe、metadata 或正式量測流程。SDK write/readback failure 必須 fail closed 顯示驗證失敗，不可 silent fallback。
- 測試與驗證：新增 `tests/test_camera_ae_roi.py` 14 項 controller／SDK AE ROI 專門測試，並擴充 `tests/test_live_view_dn_roi.py`、`tests/test_camera_ae_calibration.py`、`tests/test_camera_exposure.py`、`tests/test_camera_scientific.py`。Related suite 111 項通過；`python -m unittest discover -s tests -v` 共 352 項通過（0 failed、0 errors、0 skipped）；`python -m compileall .` 與 `git diff --check` 通過。RisingCam hardware validation：PENDING，未宣稱實機完成。
- 完成版本：`Wire DN ROI to RisingCam AE metering`。
- 取代或關聯需求：與 whole-frame Effective DN／SDK AE 分離，未取代既有曝光需求。

### UI-001－工具列一致性

- 狀態：已完成（V1.2.3）。
- 要求：主要工具按鈕固定 132 × 36 px、圖示 20 × 20 px，順序為設備 → Recipe → 拍攝 → 檢視。

### UI-002－左側手動曝光控制可操作

- 狀態：已完成（V1.3.5）。
- 提出日期：2026-08-06（UTC+8）。
- 使用者原意：修正左側曝光控制無法改變參數的問題。
- 詳細行為：
  - 相機已連線且「持續自動曝光」關閉時，Exposure、Gain 與「套用手動設定」必須啟用。
  - 「持續自動曝光」開啟時，手動欄位反灰，只開放曝光目標。
  - 相機未連線時，曝光控制全部停用。
  - 介面曝光單位為 ms；送入 RisingCam SDK 時轉為 μs，套用後讀回實際值並更新畫面。
- 驗收條件：共用相機控制狀態函式不得在連線後無條件停用手動欄位；自動／手動模式切換使用單一狀態計算來源。
- 影響模組：`gui/main_window_devices.py`。
- 相容性／資料遷移：不變更 Recipe schema、相機 metadata 或既有設定檔。
- 安全風險：只影響相機曝光與 Gain；不啟用任何 SMU source、compliance 或 OUTPUT 命令。
- 測試與驗證：新增 `tests/test_manual_exposure_controls.py`；完整測試套件通過。
- 完成版本：V1.3.5。

### UI-003－曝光狀態列更新不得拋出方法綁定錯誤

- 狀態：已完成（V1.3.6）。
- 提出日期：2026-08-06（UTC+8）。
- 使用者原意：相機連線與曝光值更新時，不應持續出現 `_format_exposure()` 參數數量錯誤。
- 詳細行為：相機開啟、SDK 曝光訊號、手動曝光套用與自動曝光更新後，狀態列必須依數值顯示 μs、ms 或 s，且不得中斷其他 UI 更新。
- 驗收條件：`_format_exposure()` 必須以 `@staticmethod` 宣告，或改為具 `self` 的 instance method；所有 mixin 方法都必須具備有效的 descriptor 綁定方式。
- 影響模組：`gui/main_window_devices.py`。
- 相容性／資料遷移：不變更 Recipe schema、相機 SDK 參數、影像 metadata 或既有設定檔。
- 安全風險：僅修正曝光文字格式化；不新增 SMU 或相機控制命令。
- 測試與驗證：擴充 `tests/test_manual_exposure_controls.py`，加入 formatter decorator 與 mixin 方法綁定檢查；完整測試套件通過。
- 完成版本：V1.3.6。

### UI-004－相機曝光模式、硬體範圍與即時亮度

- 狀態：已完成（V1.6.0；待 RisingCam 實機驗收）。
- 提出日期：2026-08-12（UTC+8）。
- 使用者原意：曝光控制改為持續自動／手動下拉模式，清楚分離硬體 range 與 AE allowed range，並顯示相機實際 Exposure/Gain 與目前影像亮度。
- 詳細行為：Auto 顯示可修改的影像亮度目標 `/255` 及唯讀實際值；Manual 顯示依 SDK hardware range 建立的 Exposure/Gain 欄位；兩種模式皆顯示 0–255 目前影像亮度。
- 驗收條件：Auto → Manual 保留相機當下值；Manual → Auto 先送 target 再開 AE；非法 target 顯示錯誤並保留上一個有效值；未連線或 SDK query 失敗不 crash。
- 影響模組：`camera_controller.py`、`camera_exposure.py`、`image_brightness.py`、`main_window_ui.py`、`main_window_devices.py`。
- 相容性／資料遷移：Recipe、HDR、SMU、溫度、影像 metadata schema 不變；既有單次自動曝光拍攝流程保留。
- 安全風險：僅讀寫相機曝光、Gain 與原廠 AE；不改變 AE limit/policy，不觸發 SMU output。
- 測試與驗證：新增 capability、mode ordering、亮度與 UI 用語測試；更新既有曝光 UI 結構測試，並執行無頭 UI smoke test。RisingCam 實機數值仍需連線驗收。
- 完成版本：V1.6.0。

## 6. 相機溫度監控

### TEMP-001－確認 SDK 溫度讀取能力

- 狀態：已確認／待實作。
- 要求：使用目前 RisingCam SDK 可用的溫度查詢能力，確認支援機型、單位、無感測器時的回傳與讀取頻率限制。
- 不可假設：若特定相機／SDK 不支援，UI 必須顯示不可用，不可寫入虛構數值。

### TEMP-002－相機溫度 Trend Chart

- 狀態：已確認／待實作。
- 要求：提供可手動開啟的相機溫度趨勢圖；開始擷取影像後自動開啟並開始採樣。
- 建議行為：時間為 X 軸、攝氏溫度為 Y 軸；顯示目前值、最小值、最大值與採樣狀態；相機中斷時保留已取得曲線並停止 polling。
- 待確認：預設採樣間隔、趨勢圖是否可停駐／獨立視窗、保留的最大顯示時間。

### TEMP-003－影像 metadata 溫度

- 狀態：已確認／待實作。
- 要求：每張拍攝影像的 metadata 記錄與該影像最接近的相機溫度、採樣時間、與影像拍攝時間差及是否有效。
- 驗收：沒有有效讀值時寫入 `null` 與原因，不可沿用過舊數值而不標示。

### TEMP-004－程式 log／時間序列紀錄

- 狀態：已確認／待實作。
- 要求：程式 log 資料夾保存隨時間變化的溫度資料，供後續回溯曝光與相機熱狀態。
- 最低欄位：timestamp、elapsed time、camera model／serial、temperature °C、read status、measurement／capture context。
- 檔案應採可由 Origin／Excel 讀取的 CSV，並在一般 log 記錄啟動、停止與讀取錯誤。

### TEMP-005－溫度功能獨立模組

- 狀態：已確認／待實作。
- 要求：溫度 polling、資料緩衝、趨勢訊號與 log 寫入由獨立 Python 模組管理，不回填成 `main_window.py` 的大型方法集合。
- 架構限制：保持單一完整溫度模組，除非未來圖表或資料庫具獨立生命週期，否則不再細拆。

## 7. 安全與暫緩項目

### SMU-001－手動 CV／CC 與集中式 SMU control

- 狀態：已完成（V1.4.0；fake SMU 驗證，實機輸出待驗證）。
- 提出日期：2026-08-11（UTC+8）。
- 使用者原意：左側新增固定 CV／CC 手動輸出，共用 Recipe polarity factor、driver 與 connection，並建立底層 ownership/interlock、安全限制、非阻塞 readback、Emergency OFF 及完整 cleanup。
- 驗收條件：IDLE/MANUAL/RECIPE/EMERGENCY；Manual/Recipe 不可並行；physical=requested×factor；500 ms polling 不阻塞 UI 且不與 command race；Manual OFF、Recipe return/stop/exception、Emergency 與 app close 均歸零及 OUTPUT OFF。
- 影響模組：`smu_control.py`、`smu_monitor.py`、`smu_manual_panel.py`、`smu_base.py`、`keysight_b2900.py`、`smu_manager.py`、`main_window*`、文件與測試。
- 相容性／資料遷移：當時不改 Recipe schema、Camera/HDR、影像與量測輸出格式；當時的 Recipe 停用邊界已由 FLOW-ELM-001 取代。
- 安全風險：Keysight SCPI 手動輸出尚未以實體 SMU 驗證；首次硬體使用必須在低限制、無敏感 DUT 條件下確認命令與前面板狀態。
- 測試與驗證：fake SMU 涵蓋 CV/CC、± factor、idempotence、interlock、shutdown、Emergency、錯誤注入、safety 與 I/O serialization；完整 regression suite 通過。
- 完成版本：V1.4.0。

### SMU-002－Manual SMU safety／state consistency hotfix

- 狀態：已完成（V1.4.1；fake SMU 驗證，Keysight B2900 實機待驗證）。
- 提出日期：2026-08-11（UTC+8）。
- 使用者原意：只修正 V1.4.0 code review 發現的 Manual pending race、Emergency queue race、未確認 polarity、disconnect 與 shutdown safety consistency，不重寫既有架構或啟用 Recipe execution。
- 詳細行為：busy check／MANUAL acquire／enqueue 為單一 lock transition；Emergency latch 在 OUTPUT ON 前重查；polarity 預設 UNKNOWN；UI 使用 manager operation state 與 authoritative limits；disconnect 對 unknown output fail-closed；shutdown failure 進入 FAULT 且不宣告 confirmed OFF。
- 驗收條件：double request 不改變第一個 ownership；configure 與 OUTPUT ON 間的 Emergency 不得送出 ON；UNKNOWN polarity 的 Manual／Recipe 不得送出 configure/output；只有明確 OFF＋IDLE＋not busy 可一般 disconnect；`safe_stop()` failure 保留未確認安全狀態。
- 影響模組：`smu_control.py`、`smu_manager.py`、`smu_manual_panel.py`、`main_window_ui.py`、SMU tests、README 與架構／需求文件。
- 相容性／資料遷移：不改 Recipe schema、Camera/HDR/Relay 邏輯或輸出格式；Manual 與 Recipe 繼續共用既有 `SMUControlManager`、PolarityService、SafetyService 與 driver。
- 安全風險：threading Event 可阻止 latch 後尚未送出的 OUTPUT ON，但不可 preempt 已在執行的 blocking PyVISA call；Keysight B2900 的 SCPI response、實體 output 與故障恢復仍需實機確認。
- 測試與驗證：FakeSMU 以 Event 控制 configure timing，涵蓋 double request、Emergency race、UNKNOWN／confirmed polarity、idempotent factor、mode reset、limits injection、unknown disconnect、shutdown failure 與原有 serialization。
- 完成版本：V1.4.1。
- 取代或關聯需求：補強 SMU-001；當時的 SAFE-001 暫緩狀態已由 FLOW-ELM-001 取代。

### SMU-003－統一狀態與安全自動連線

- 狀態：已完成（V1.5.0；fake VISA／SMU 驗證，Keysight B2901BL 實機待驗證）。
- 提出日期：2026-08-12（UTC+8）。
- 使用者原意：修正 SMU 已連線但 Manual panel 仍反灰，並在掃描到已知設備後安全自動連線。
- 詳細行為：高階狀態至少包含 DISCONNECTED／CONNECTING／READY_MANUAL／AUTO_RUNNING／ERROR／EMERGENCY_STOP；Manual UI 只讀取單一 policy；Camera 操作不鎖 SMU；啟動 auto-connect 依上次成功 serial、上次成功 resource、唯一受支援設備選擇，多台不明時不得猜測。
- 驗收條件：connected＋IDLE＋READY＋OUTPUT OFF 立即開放 Manual；Recipe ownership 鎖定並於完成後恢復；auto-connect 先將兩種 source 歸零、OUTPUT OFF 且 query 明確確認 OFF；不得送出 OUTPUT ON。
- 影響模組：`instrument_state_manager.py`、`smu_manager.py`、`smu_control.py`、`smu_manual_panel.py`、`device_panel.py`、`main_window_devices.py`、`main_window_ui.py`、測試與文件。
- 相容性／資料遷移：沿用 `QSettings` 並新增 auto-connect、last successful serial/resource key；不改 Recipe schema、Camera/HDR/Relay 或資料格式。
- 安全風險：SCPI safety initialization 與 `:OUTP?` response 仍需以實體 Keysight B2901BL、低限制且無敏感 DUT 條件驗證。
- 測試與驗證：狀態轉換、bind reset、選擇優先序、多設備 ambiguity、OUTPUT OFF 確認成功／失敗與禁止 OUTPUT ON。
- 完成版本：V1.5.0。
- 取代或關聯需求：補強 SMU-001、SMU-002；當時的 SAFE-001 暫緩狀態已由 FLOW-ELM-001 取代。

### UI-001－Responsive measurement workspace

- 狀態：已完成（V1.5.0；Qt offscreen 幾何驗證，Windows 多螢幕 DPI 實機待驗證）。
- 提出日期：2026-08-12（UTC+8）。
- 使用者原意：底部 context/actions、Sidebar 與 Live View 必須適應 1024×768 到 4K、Windows 100–200% DPI 與即時 resize，不能以固定解析度或單純兩列處理。
- 詳細行為：同一 widget set 依 logical available width 與 font metrics 切換 WIDE／STANDARD／COMPACT；Save Path 擴展且保留完整資料；Sidebar／Live View 使用 QSplitter；低高度 Sidebar 使用 QScrollArea；Emergency Stop 永遠位於直接可見的底部 actions。
- 驗收條件：1024／1366／1920 logical geometry 無控制項重疊；Browse／Start／Stop／Emergency 直接可見；resize 即時重排；Sidebar 不把 Live View 壓到低於 minimum；不依 physical resolution 寫條件。
- 影響模組：`measurement_control_bar.py`、`responsive_layout.py`、`main_window_ui.py`、`widgets.py`、responsive tests 與文件。
- 相容性／資料遷移：重用原 signal handler 與 widget aliases；不改 Camera、Recipe、HDR、White Light、measurement backend 或輸出資料。
- 安全風險：Qt offscreen 無法代表所有 Windows 顯示卡、字型與多螢幕切換，仍需 Windows 125／150／200% 實機視覺驗收。
- 測試與驗證：mode breakpoint、同一 widget identity/rearrangement、path/tooltip、QSizePolicy、主視窗 1024×768／1366×768／1920×1080 offscreen 幾何檢查。
- 完成版本：V1.5.0。
- 取代或關聯需求：不改 SAFE-001。

### SMU-003－Manual state consistency／safe recovery／handover hotfix

- 狀態：已完成（V1.5.1；fake VISA／SMU 驗證，Keysight B2901BL 實機待驗證）。
- 提出日期：2026-08-12（UTC+8）。
- 使用者原意：修正已連線但 Manual 反灰、畫面同時顯示 OUT ON／OFF、Polarity UNKNOWN 阻擋手動輸出，以及關閉／交接／Emergency 缺少一致安全確認的問題。
- 詳細行為：所有 GUI 使用同一不可變 `SMUUIState`；`READY_MANUAL` 必須是 IDLE／READY／OUTPUT OFF confirmed；矛盾 readback 進入 `UNEXPECTED_OUTPUT_ON`；Manual 使用 physical SMU coordinate，Recipe 才套用 confirmed Polarity；OFF-first shutdown 明確查詢；Manual ↔ Recipe 交接 fail closed；Emergency 先 latch 並誠實顯示 VISA 序列化限制。
- 驗收條件：未預期 ON 時只開放 OFF／Emergency；OFF query 為 ON／UNKNOWN／exception 時保留 fault/latch；Recipe ownership 不得被一般 recovery OFF 偷走；bind 失敗不得留下 zombie connection；device label 可換行。
- 影響模組：`smu_control.py`、`smu_base.py`、`smu_manager.py`、`instrument_state_manager.py`、Manual／Device／Main Window GUI、SMU tests 與文件。
- 相容性／資料遷移：當時不改 Recipe schema、Camera、HDR、Relay 或輸出資料；當時的 Recipe 停用邊界已由 FLOW-ELM-001 取代。
- 安全風險：fake driver 無法驗證實機韌體對 `:OUTP?` 的 timing；B2901BL 實機需驗證 OFF query、VISA timeout 與前面板狀態。
- 測試與驗證：Manual UNKNOWN polarity、Recipe polarity、unexpected ON、shutdown query failure、雙向 handover、Emergency race、bind cleanup、single-snapshot UI policy。
- 完成版本：V1.5.1。
- 取代或關聯需求：補強 SMU-001、SMU-002；當時的 SAFE-001 暫緩狀態已由 FLOW-ELM-001 取代。

### SMU-004－B2901BL OUTPUT OFF readback auto-output hotfix

- 狀態：已完成（V1.5.2；Keysight B2901BL 實機 root cause 已驗證，修正版待實機驗收）。
- 提出日期：2026-08-12（UTC+8）。
- 使用者原意：修正 periodic readback 在 OUTPUT OFF 時送出 `:MEAS:VOLT?`，造成 B2901BL 自動開啟 Source Output 並進入 `UNEXPECTED_OUTPUT_ON` 的問題。
- 詳細行為：readback 採 OUTP-first；OFF 時只查 output 並將量測值標成 unavailable；只有合法 `MANUAL + OUTPUT_ON` 才查 voltage/current/compliance；B2900 初始化設定並讀回確認 `:OUTP:ON:AUTO OFF`。
- 驗收條件：IDLE／OFF 連續 polling 不送 `MEAS:*` 且保持 `READY_MANUAL`；IDLE／ON 不量測並進入既有 `UNEXPECTED_OUTPUT_ON`；auto-output 無法確認 OFF 時不得發布 connected／READY_MANUAL。
- 影響模組：`smu_control.py`、`keysight_b2900.py`、`smu_manager.py`、`smu_manual_panel.py`、SMU tests、版本與文件。
- 相容性／資料遷移：不改 Recipe、Polarity、InstrumentStateManager、Camera/HDR/Relay 或資料格式。
- 安全風險：修正版仍須使用 B2901BL 驗證啟動後等待至少 10 秒保持 OUTPUT OFF，並驗證 Manual ON／readback／OFF 循環。
- 測試與驗證：fake B2901BL auto-enable regression、readback call order、unexpected ON state、startup repeated ticks、Manual ON→OFF、auto-output initialization order／fail-closed。
- 完成版本：V1.5.2。
- 取代或關聯需求：補強 SMU-002、SMU-003；當時的 SAFE-001 暫緩狀態已由 FLOW-ELM-001 取代。

### UI-002－Runtime responsive metrics 與 Recipe 顯示修正

- 狀態：已完成（V1.5.1；Qt offscreen 驗證，Windows 多螢幕 DPI 實機待驗證）。
- 提出日期：2026-08-12（UTC+8）。
- 使用者原意：測試必須真的 resize 並呼叫 responsive manager，不可直接指定 mode；runtime DPI／screen／font／style 變更須重新計算；Recipe 標題不可重複。
- 詳細行為：`refresh_metrics()` 更新 runtime minimum widths，event filter 與 `screenChanged` 重新判定；Recipe label 與 value 分離。
- 驗收條件：1024／1366／1920 resize 後由 `update_now()` 自動得到 COMPACT／STANDARD／WIDE；Emergency 永遠可見；Recipe 只顯示一次。
- 影響模組：`measurement_control_bar.py`、`responsive_layout.py`、`main_window.py` 與 responsive tests。
- 相容性／資料遷移：不改 signal handlers 或使用者設定。
- 安全風險：offscreen screen geometry 與實機 Windows scaling 仍可能不同。
- 測試與驗證：自動 mode integration test、runtime FontChange metrics test、既有 geometry／widget identity tests。
- 完成版本：V1.5.1。
- 取代或關聯需求：補強 UI-001。

### REPO-001－Python cache 與本機備份排除

- 狀態：已完成（V1.5.1）。
- 提出日期：2026-08-12（UTC+8）。
- 詳細行為：從 Git index 移除既有 `__pycache__`／`.pyc`，並忽略 Python cache、pytest cache、virtual environments 與 `backup/*.zip`。
- 驗收條件：遠端不得追蹤 cache 或 backup ZIP；source 不刪除；push 前 backup 仍依專案規則建立於本機。
- 完成版本：V1.5.1。

### SAFE-001－SMU 輸出保持停用

- 狀態：已由 SMU-001 與 FLOW-ELM-001 取代（V1.8.1）。
- 要求：Manual 與 Recipe 只能經 authoritative ownership/interlock 輸出；EL Matrix 必須完成每 Channel polarity、Dark I–V、相機 frame generation barrier、資料落盤及 verified safe shutdown。

### SCOPE-001－Door 功能

- 狀態：暫緩。
- 原因：暗箱門硬體尚未 ready；現階段不加入 Door interlock 或感測器流程。

### SCOPE-002－VDE c-Si 缺陷分類

- 狀態：暫緩。
- 原因：主要針對 c-Si cell／module，與目前鈣鈦礦 EL 軟體優先目標不一致。

## 8. 後續需求新增模板

複製下列區塊並使用不重複 ID：

```markdown
### AREA-NNN－需求名稱

- 狀態：待確認／已確認／已完成／暫緩／已取消
- 提出日期：YYYY-MM-DD（UTC+8）
- 使用者原意：
- 詳細行為：
- 驗收條件：
- 影響模組：
- 相容性／資料遷移：
- 安全風險：
- 測試與驗證：
- 完成版本：
- 取代或關聯需求：
```

## 9. 版本變更摘要

### V1.8.2－2026-08-14

- Pixel CSV 從 EL Matrix 擷取熱路徑移至 verified safe shutdown 後的獨立後處理，禁止在 SMU OUTPUT ON 期間產生 CSV。
- 新增 TIFF-based Shared Dark 配對（Gain／Exposure／Repeat）、atomic metadata/manifest/status、SHA-256 驗證續作與 GUI 重試。
- GUI 改用 Runner 已完成的 safe-shutdown 結果，避免正常完成後重複以 Recipe ownership 關機而誤判 FAULT。

### V1.8.1－2026-08-14

- Recipe safety 改以實際 EL Matrix 計算完整流程、單一 Channel/J OUTPUT ON、最壞功率與最大曝光；新增 runtime watchdog。
- 正式順序改為全 Channel polarity → verified all-off → Shared Dark 一次 → 每 Channel Dark I–V → verified OFF → EL Matrix；禁止略過 polarity。
- 新增 immutable Measurement Snapshot/SHA-256、聚合式 hardware preflight、量測中控制鎖定及 frame sequence barrier。
- 完成 Pixel CSV 選配、逐張 metadata 實際路徑、Dark I–V CSV/JSON 與 final files SHA-256 manifest。
- Recipe schema v8 強化 untrusted JSON 結構、known migration、draft review items、unknown field 與 future schema rejection。
- 驗證結果：targeted 74/74、完整 unittest suite 274/274、compileall 與 `git diff --check` 通過；實機 acceptance test 待執行。

### V1.8.0－2026-08-14

- Recipe schema v7 新增固定 CH1～CH4 與共用 EL Matrix，舊 Recipe 缺少 Sample ID 時要求人工確認。
- 新增 Shared Dark 一次、多 Channel routing/per-channel polarity、J-level stabilization 與同 J OUTPUT persistence runner。
- 新增 RAW TIFF／Footer JPG／metadata manifest、modeless Progress、pre-run/runtime ETA 與既有 Live View frame reuse。
- 新增 EL Matrix ordering、capture counts、ETA、failure cleanup、RAW pixel integrity、Footer 與 filename tests；完整 suite 通過。

### V1.6.0－2026-08-12

- 曝光控制改為持續自動／手動下拉模式與固定 `QStackedWidget` 頁面；統一使用影像亮度、影像亮度目標、曝光時間與 Gain。
- Manual Exposure/Gain range 與 tooltip 由 SDK hardware range 產生；AE allowed range 分開查詢與記錄，不再混用 350 ms／500%。
- 新增 300 ms SDK Exposure/Gain status refresh 與獨立的 0–255 preview brightness helper；相機中斷與查詢失敗顯示 `--`。
- Auto ↔ Manual 切換依指定順序保留相機實際 Exposure/Gain 並套用既有影像亮度目標；新增 capability、亮度、模式順序與 UI 結構測試。

### V1.5.2－2026-08-12

- B2901BL 實機確認 OUTPUT OFF 時 `:MEAS:VOLT?` 會自動開啟 Source Output；readback 改為 OUTP-first，OFF 時禁止 `MEAS:*` polling。
- 只有合法 Manual OUTPUT ON 才取得 voltage/current/compliance；其他 ON 狀態保留 `UNEXPECTED_OUTPUT_ON` 安全復歸。
- B2900 初始化新增 `:OUTP:ON:AUTO OFF` 與 query confirmation；無法確認時連線 fail closed。
- Output OFF 的量測欄位顯示 unavailable；該版 Recipe 停用邊界其後已由 FLOW-ELM-001 取代。

### V1.5.1－2026-08-12

- 將 SMU GUI 收斂至含 `output_confirmed_off` 的 immutable snapshot，新增 Manual ON、未預期 ON 與安全復歸狀態。
- Manual 改用 physical SMU coordinate；Recipe 保留 Device coordinate × confirmed Polarity。
- 安全關閉改為 OUTPUT OFF／明確 query／source zero，新增雙向交接、Emergency latch 說明與 bind failure 全面清理。
- Responsive 測試改為真實 resize + manager update，新增 runtime metrics 重新計算並修正 Recipe 重複文字。
- 清理 Git index 中 Python cache 並擴充 `.gitignore`；該版 Recipe 停用邊界其後已由 FLOW-ELM-001 取代。

### V1.5.0－2026-08-12

- 統一 SMU connection／ownership／operation／output 的 GUI state，修正已連線但 Manual panel 因過期狀態反灰。
- 新增 fail-closed 啟動自動連線；依上次成功 identity 或唯一受支援設備選擇，連線發布前確認 source=0 與 OUTPUT OFF。
- 新增 WIDE／STANDARD／COMPACT control bar、font-metric breakpoint、QSplitter sidebar 與長路徑 tooltip。
- 新增 state、auto-connect safety 與 responsive GUI 測試；Camera、Recipe、HDR、Relay、資料格式與 Recipe execution 安全邊界不變。

### V1.4.1－2026-08-11

- 修正 Manual pending ownership race，新增 authoritative operation state 與 UI immediate lock。
- 新增 Emergency latch、UNKNOWN polarity interlock、fail-closed disconnect 與 shutdown confirmation／FAULT。
- Manual UI 改用 authoritative safety limits，CV／CC 切換時 setpoint 歸零；新增 deterministic fake SMU regression tests。
- 完整 Recipe execution、Camera/HDR 與 Relay 行為維持不變。

### V1.4.0－2026-08-11

- 新增 Manual CV／CC panel、central ownership/interlock、共用 polarity、安全限制、序列化 readback、Emergency 與 lifecycle cleanup。
- 新增 fake SMU control regression tests；該版 Recipe 停用邊界其後已由 FLOW-ELM-001 取代。

### V1.3.6－2026-08-06

- 修正 `_format_exposure()` 在類別內缺少 `@staticmethod`，導致 instance 呼叫時自動多傳入 `self` 的 `TypeError`。
- 新增格式化方法與 mixin descriptor 綁定回歸測試。
- PyVISA 的 `psutil`／`zeroconf` 警告確認與本次錯誤無關，未加入非必要依賴。

### V1.3.5－2026-08-06

- 修正相機連線共用函式覆寫手動曝光控制狀態，導致 Exposure、Gain 與套用按鈕反灰的問題。
- 統一由自動／手動曝光狀態函式管理相關 widget，並新增回歸測試。

### V1.3.4－2026-08-06

- 完成職責導向模組化；未改變量測安全邊界。
- 建立架構文件與本需求紀錄。
- 將相機溫度趨勢、metadata、log 與獨立模組列為已確認待實作需求。


### SMU-LOW-SIGNAL-001－低訊號四圖接線備援（V1.13.0）

- 使用者需求：Recipe、自動 EL 定位與左側手動輸出先自動判極性，Voc／Jsc 過低時四圖單選後接續原操作。
- 實作：共用控制層在成功完成安全關閉且僅低代表值造成無極性結果時，透過 GUI bridge 顯示四圖；紅接 N 對應 −1、紅接 P 對應 +1（紅 HI／黑 LO）。
- 驗收：四種接線對 CV／CC 的方向一致；原輸出大小與 compliance 不變；選圖未確認不輸出，取消／Stop／Emergency OFF 不接受過期選擇。每通道獨立、每次操作重測；自動成功不彈窗，其他異常不開放選圖。
- 原始自動量測結果保持可查，新增 polarity_source、manual_wiring、manual_confirmed_at、automatic_validity_result。既有 polarity.enabled=false 行為保留。


### SMU-POLARITY-LOG-001－自動／手動極性結果寫入 Log（V1.13.1）

- 使用者需求：不論自動或手動判斷，結果均須寫入 Log 檔案。
- 實作：共用控制層使用 POLARITY_DECISION 單行 JSON 格式，透過既有 INFO rotating file handler 寫入 luminescence_system.log；記錄流程／通道／來源／時間／結果／方向／實測值／門檻及手動接線資訊。
- 驗收：Manual 與 Recipe 的自動正反極性及四種手動接法均可從實際 Log 檔讀回；失敗自動判斷與手動確認分開保留，取消不得產生手動成功紀錄；Log ZIP 匯出完整包含上述紀錄。


### SMU-WIRING-SCOPE-001－接線選擇適用範圍（V1.14.0，2026-12-14）

- 使用者需求：四圖接線視窗新增「適用本通道」及「適用本次量測所有通道」。
- 實作：預設本通道；所有通道選擇限本次 run 的低訊號備援，各通道仍先自動判斷，已判定或其他品質／硬體錯誤不得被覆寫或略過。EL ROI 與正式量測透過當次快照延續；新 run 或新 Manual 啟動使用全新 session。
- 紀錄：manual_wiring_scope（CHANNEL／MEASUREMENT）、manual_wiring_origin_channel、manual_wiring_reused 及原始 manual_confirmed_at 寫入結果與 POLARITY_DECISION Log；沿用時保留目標通道自己的實測值。
- 驗收：單通道逐次詢問、四種接法跨通道沿用且 CV／CC 方向正確、自動成功優先、異常仍停止、取消不保存、新量測不沿用、ROI 延續與實際檔案 Log 可追溯；GUI 範圍預設與 bridge 傳遞測試。


### SMU-WIRING-GROUP-001－四圖兩種極性選項（V1.14.1，2026-12-14）

- 使用者需求：圖 1、3 極性相同；圖 2、4 極性相同，因此只提供兩個選項，四張圖片不變。
- 實作：四圖依原編號與位置分為左右兩欄，分別選 red_n（圖 1／3、factor −1）或 red_p（圖 2／4、factor +1），無預選。既有適用範圍及同次量測沿用行為不變。
- 紀錄：manual_wiring 保存組別 key，POLARITY_DECISION.wiring 保存 group、diagrams、structures 與紅黑線接點；structure 為 null，避免虛構已知層序。舊單圖 key 保留相容。
- 驗收：GUI 僅兩個接線選項且四圖完整保留，中英文無裁切；Manual／Recipe 的 CV／CC 方向及範圍沿用正確；Log 記錄群組且不宣稱特定結構。
# 2026-12-14 — Muse V4 第一批（1.14.4）

- 獨立核對第 1–5 項及相關第 28 項，結果見 [MUSE_REVIEW_V4.md](MUSE_REVIEW_V4.md)。
- 關閉提前安全 OFF、PENDING 顯示、復原存檔原始備份、原生相機錯誤同步喚醒及激發歷史。
- 不在缺乏材料驗證下假設固定等待或新增 bracket 能校正 persistence。
# 2026-12-15 — Muse V4 第二批（1.14.5）

- 第 6–21 項已逐項獨立核對，採納與不採納原因見 MUSE_REVIEW_V4.md。
- 改善 Emergency 原子提交／失敗重試、極性失敗稽核、Recipe／Relay 驗證、Dark 容差與 watchdog、ROI 恢復及更新失敗封鎖。
- 未建立缺乏受信金鑰政策的簽章；未任意解除逾時 SDK 操作的互斥或捏造 frame_info 欄位。


# 2026-12-15 — Muse V4 第三批（1.14.6）

- 核對第 22–38 項（28 已於第一批處理），逐項結論見 MUSE_REVIEW_V4.md。
- 修正 CSV/header、metadata 範圍、Dark 來源去重、sample channel 驗證、ZIP 失敗及診斷去重；匯出 inventory／遮蔽、殘留發布提示與可用系統的目錄同步。
- 清理自有程式 lint 並更新保留參數驗證說明；既有 enum 去重不改，manifest 效能與感測器範圍保留已驗證邊界。
