# Recipe EL／PL 拍攝與 AE 備援

程式版本：1.12.0；需求確認日期：2026-12-14（Asia/Taipei）。

## 操作

- Recipe 依序為基本資料、極性／Dark I–V、EL、PL、輸出五個分頁。
- EL、PL 各自有拍攝開關。取消勾選後該分頁的下方參數反灰、保留設定且不參與正式拍攝的驗證。
- PL 預設關閉。舊 Recipe 缺少 `pl` 時關閉 PL、缺少 `el_matrix.enabled` 時維持 EL 開啟；schema 升為 15。
- PL 選一個 GSP-4H 光源 CH1～CH4，強度 0～255；同時將其他光源通道設為 0。Recipe 不覆寫使用者保存的手動亮度。
- 提供開燈等待與 OC／SC 切換等待，預設各 1 秒，可各自調整。
- OC、SC 可以擇一或同時啟用；PL 開啟但兩者都未選時，無法驗證成為可執行 Recipe。
- EL、PL-OC、PL-SC 各自保存目標亮度、Gain 模式／固定 Gain、最大曝光、AE 逾時、Stop、Repeat 與拍攝逾時。EL 保留既有手動曝光模式。
- 先使用 EL 通電預覽設定各待測通道 ROI，三種拍攝共用。取消正式 EL 拍攝時仍允許 EL ROI 預覽；EL、PL 都關閉時略過 ROI，允許僅執行 Dark I–V／極性量測。
- 電壓、電流保護放在 PL 分頁。SC 使用 SMU 0 V 的電流 compliance，並檢查量測電壓未超過 PL 電壓保護值；OC 實體斷開，不以 SMU 0 A 模擬開路。

## 電氣與光源流程

沿用系統設定的待測通道至 SMU Relay 對應，不增加另一套 Relay mapping。

1. 各待測通道完成既有極性確認／ROI 設定。
2. 正式量測逐待測通道執行：選配 Dark I–V → 選配 EL → 選配 PL-OC → 選配 PL-SC。
3. PL 開燈前先確認 SMU OFF、routing 全斷開與白光 OFF。
4. PL-OC：全部 SMU routing Relay 斷開，SMU OUTPUT OFF；開啟所選光源並等待。
5. PL-SC：先確認 SMU OFF，再接通目前待測通道的 Relay，SMU 設定 0 V 並啟用輸出；其他待測通道保持斷開。
6. 每個啟用的 PL 模式先等待電路穩定、執行獨立 AE，再依 Stop／Repeat 拍攝；正式拍攝前再次驗證 Relay、光源及 SC 讀值／保護。
7. OC → SC 期間保持光源。該待測通道 PL 完成、取消或失敗時，嘗試 SMU OFF、routing 全 OFF、光源 OFF；保留原始錯誤與關閉錯誤。
8. 全部待測通道拍完後補拍共用 Dark，再完成既有 verified safe shutdown。Pixel CSV 只能在安全關閉驗證通過後執行。

`LightService.recipe_illumination()` 使用既有單一串口 worker，透過 Qt owner thread 排程，不另開 serial session。只接受 Recipe ownership 的光源操作；手動控制仍被鎖住。ON／讀回失敗、取消或 emergency 會排入 OFF，不允許晚到的 ON 在取消後重新啟動。

## 共用 Dark 與輸出

- 共用 Dark 勾選框位於輸出分頁，EL 關閉時仍可設定。
- 依本次實際使用的 Gain／曝光時間去重。同組合拍足所有來源所需的最大 Repeat，避免 PL Repeat 大於 EL 時缺少匹配 Dark。
- 既有解析度、影像大小、ROI／通道及 Repeat 配對維持有效；不同曝光／Gain 不混用。
- 正式影像類型與資料夾為 `EL`、`PL_OC`、`PL_SC`、`DARK`。PL 檔名包含模式、光源 CH、強度、Gain、曝光及 Repeat。
- 影像格式沿用輸出分頁，PL 也支援 TIFF、PNG、JPG、Footer JPG、Raw／DarkCorrected／ExposureNormalized Pixel CSV。
- JSON、measurement manifest 與 summary 保留光源設定、電路模式、AE 結果／備援及正式影像的 ROI 平均 DN。
- CSV 欄位依實際 metadata 擴充，既有列及欄位順序保留，避免 EL／PL／Dark 的不同欄位造成資料錯位。

## AE 未收斂／逾時備援

正常仍以 SDK 收斂事件及 ROI／設定讀回確認成功。AE 搜尋基準沿用目前 bundled SDK 的 5 秒上限；Stop 的正式拍攝上限不變。

- 每次 AE 只收集本次串流、ROI 及範圍內的有效 scientific frame。
- 候選的曝光／Gain 必須來自該影格有效的內嵌 metadata，不把目前 SDK getter 值冒充舊影格的參數。
- 比較 ROI 平均 Effective DN 與 Recipe 目標 DN 的絕對差，保留最接近的一組；同差距時使用較新的影格。
- SDK `CONVFAIL` 或 AE 逾時時，若有候選且相機／ROI／設定驗證正常，關閉 AE、套用並讀回候選曝光／Gain，完成 Stop／Repeat 後繼續流程。
- 記錄 `RecipeAEStatus=FallbackClosestDN`、`RecipeAEConverged=false`、原因、目標／最佳 DN、DN 誤差、候選影格時間與序號、曝光／Gain、樣本數及首末亮度。正式影像另記 `CaptureROIMeanDN`／`CaptureROIMeanPercent`。
- 亮度持續下降時，重新拍攝不保證重現先前 DN；以正式影像實測值記錄，不宣稱達標。
- 不因單張變暗就提前停止 AE；備援由未收斂或逾時觸發。
- 無有效候選、相機錯誤／斷線、ROI／參數漂移、AE OFF／設定復原失敗、取消或安全 watchdog 仍停止，不繞過既有安全限制。

## 驗證範圍

完整 `.venv\Scripts\python.exe -m unittest discover -s tests -v`：1051 項中 1050 通過、1 因 Windows symlink 權限略過，0 failed／0 errors，原生 exit 0。紀錄：`local/recipe_pl_20261213/full_tests.log`。版號／歷史／manifest、編譯與差異檢查通過；已檢視 EL／PL 啟用及停用、SC 參數與共用 Dark 六張 Qt 畫面。實機驗收仍待完成。

單元及整合測試使用模擬相機、Relay、SMU 與 GSP-4H 串口，涵蓋三組曝光、舊檔、頁面停用、OC／SC 順序、取消、單光源、共用 ROI、Dark 去重／Repeat 配對與 Pixel CSV。

真實 Relay 開路、SMU 短路狀態、光源穩定時間、RisingCam 影格曝光／Gain metadata 及亮度衰退條件下的 AE 備援仍須實機驗收。模擬測試不代表硬體驗收完成。
