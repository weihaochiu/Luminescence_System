# 手動 SMU 即時調整與畫面旋轉／鏡像：程式審閱報告

日期：2026-12-18（Asia/Taipei）。審閱收件人：小邱。目的：請核對下列兩項功能的程式正確性及實機驗收條件；本報告不代表已完成第三方審閱或實機驗收。

## 版本與需求

| 版本 | 修改 | 審閱範圍 |
| --- | --- | --- |
| 1.16.0 | 手動給電流／電壓期間 live 調整參數 | `547c2a46baf3b7aedfca90913b0f47d61294eef3` |
| 1.17.0 | 即時畫面 ±90°、左右／上下鏡像、ROI 保持水平／垂直、DN 與 AE 使用同一區域 | 本報告同一提交版本 |

兩項合併比較基準：[1.15.2 的原始版本](https://github.com/weihaochiu/Luminescence_System/tree/b792e86b406f6652b142248dccb4e6599e85d756)。SMU 修改：[commit 547c2a4](https://github.com/weihaochiu/Luminescence_System/commit/547c2a46baf3b7aedfca90913b0f47d61294eef3)。旋轉修改的固定 commit 連結由交付郵件提供，以避免文件自我引用 SHA。

## 1. 手動 SMU 即時參數

原先 OUTPUT ON 時設定欄位全部鎖住。現在完成極性確認後，CC 可改電流密度與 Voltage Compliance；CV 可改電壓與電流密度 Compliance。面積固定，mA/cm² 依面積轉成 A。鍵盤 Enter／離開欄位確認；箭頭停止 300 ms 合併送最新值。等待、套用中、已套用及拒絕狀態分開顯示。

沿用同一 session channel、source mode、面積、Relay routing 與 polarity factor；通道／模式／面積必須先停止再修改。命令在同一 I/O executor 執行，不切 OUTPUT、不重新量 Voc／Jsc。前後核對 authoritative OUTPUT ON 與 routing；每次寫入前核對 session／Stop／Emergency。

requested 與 physical 參數均通過安全限制。B2900 核對 mode、Compliance 與 source-level；收緊 Compliance 先改限制，放寬先改 level，避免中間組合功率超限。無效輸入恢復最後成功值；通訊／讀回／routing 失敗走既有安全關閉，routing fault 保持 latch。停止、Emergency、斷線取消待送編輯。

主要程式：`gui/smu_manual_panel.py`、`gui/smu_control.py`、`gui/keysight_b2900.py`、`gui/smu_base.py`、`gui/instrument_state_manager.py`、`gui/main_window_devices.py`。測試：`tests/test_manual_smu_live_update.py`。

請重點核對：CC／CV 與正反極性單位換算；不同 Compliance 方向的寫入順序；Stop／Emergency 與正在執行命令的競態；拒絕後復原值與較早命令稍後完成時的 UI 狀態。

## 2. 即時影像角度、鏡像及 ROI

位置在即時影像右上方「框選 DN ROI」左邊。角度 −90°～+90°，欄位微調 0.1°、左右按鈕 1°、0° 重設。只轉影像項目，不轉 View 或 ROI；ROI 外框水平／垂直。已有方框時改角度，保持方框的顯示座標並重新計算原始像素集合。先轉正電池再框選，即可取得螢幕上需要的範圍。

依追加需求，在同一列加入左右鏡像與上下鏡像，可獨立切換及同時啟用，啟用時反白。鏡像目前畫面的左右／上下，方框不跟著翻轉，DN／AE 重新對應框內相同原始像素。單軸鏡像會反轉角度正負號，確保後續左右旋轉仍符合畫面方向；0° 僅重設角度，鏡像各自再次按下取消。方向狀態以 `R(angle) * M(horizontal, vertical)` 表示，逆向幾何同時處理兩個鏡像旗標。

將方框反向投影到原始影像，以像素中心判定是否在區域內，儲存逐列半開 spans；DN 與 AE 用同一集合。原始 DN 不插值，灰邊與外接矩形多出的像素不參與。全灰邊拖曳保留舊 ROI；改角度後已無有效像素則清除並恢復全影像測光。

原生相機 AE 只接受原始長方形。選區本身可表示原始長方形時沿用原生 AE；其餘先寫入並讀回確認 native AE OFF，以精確選區的有效 DN 平均值調整曝光／Gain。native envelope 只供診斷和設定驗證，從不冒充框選測光範圍。直接 DN 回授不套用 SDK target 校正。

曝光優先，單次曝光變化比例限制為 0.5～2 倍；曝光不能再改時才調 Gain（比例 0.25～4）。上下限取設備、官方曝光範圍與目前 AE 限制交集，並沿用 5 s／5000% 上限。每次設定核對實際讀回。只接受不同新影格、有效 FrameExposureUs／FrameGainPercent 且符合上次確認設定的資料，兩張達目標 ±2%（至少 ±2 DN）才算單次收斂；單次 15 s、連續模式距上次收斂 30 s 的期限在新影格處理時檢查。沒有新影格不會繼續調參；單次拍攝另有既有 15 s UI timer。

手動曝光、鎖定、Recipe 接管、解析度切換與斷線取消回授；stream generation 阻擋舊串流結果。Recipe 保留原始座標 ROI 與原生 AE 流程，狀態恢復驗證相同尺寸後可重建預覽選區。曝光／Gain 讀回、native OFF、期限或可達目標失敗時停止，不改用外接大矩形 fallback。

本版旋轉及鏡像僅作用於即時顯示。使用者明確要求的是畫面調整；是否同時轉換衍生存檔的可選問題未收到回答，因此保留原本的 TIFF／PNG／JPG 存檔方向。Metadata 明示 DisplayRotationDegrees、DisplayMirrorHorizontal、DisplayMirrorVertical，以及 DisplayRotationAppliedToSavedPixels=False、DisplayMirroringAppliedToSavedPixels=False；DisplayROI 另包含角度、雙鏡像旗標、原始多邊形、pixel_count、sampling、有效與 SDK 實際 AE 模式。重連保留當次角度及鏡像，重開程式為 0°、鏡像關閉；解析度改變清 ROI。Recipe 恢復時以相同方向旗標重建選區。

主要程式：`gui/preview_rotation.py`、`gui/widgets.py`、`gui/preview_roi.py`、`gui/scientific_dn.py`、`gui/display_roi_ae.py`、`gui/camera_controller.py`、`gui/main_window_devices.py`、`gui/main_window_ui.py`。測試：`tests/test_display_rotation.py`。

請重點核對：±90°／任意小數角度及四種鏡像組合的逆向幾何；單軸鏡像的角度正負號與 Qt 轉換順序；方框固定時像素集合是否正確；左／右 alignment 的有效 DN；沒有 frame 設定 metadata 時是否確實不調參；原生／軟體 AE ownership、停止及 Recipe 恢復路徑；保存影像像素未被翻轉。

## 3. 驗證證據

- 1.16.0：相關測試 164／164；完整測試 1,260 項，其中 1,259 通過、1 項因 Windows symlink 權限略過，342.703 s、exit 0。
- 1.17.0：共新增 40 項幾何、Qt 互動、曝光控制與實際拉取影格的模擬整合測試，其中鏡像追加 8 項。含鏡像及窄視窗排列修正的相關測試 202／202 通過（18.941 s），涵蓋四種鏡像組合、固定方框、Recipe 方向恢復、原始存檔像素、中英文窄視窗與翻譯稽核；紀錄 `local/mirror_validation_20261218/local/mirror_related_final.log`。最終完整 `python -m unittest discover -s tests -v` 共 1,300 項，1,299 通過、1 項因 Windows symlink 權限略過，357.486 s、exit 0；紀錄 `local/mirror_validation_20261218/local/mirror_full.log`。在獨立副本驗證，未混入另案安全修正。
- 追加鏡像前的旋轉驗證：相關 183／183（18.968 s）、翻譯修正閘門 43／43（4.246 s），完整共 1,292 項，1,291 通過、1 項 Windows symlink 權限略過，400.092 s、exit 0；紀錄 `local/display_rotation_full.log`。
- 首次完整測試 1,292 項、363.234 s，唯一失敗為翻譯稽核將固定「0°」按鈕文字判定為未使用語系鍵；已改用 `view.rotation_reset_label` 並補齊雙語鍵。失敗時未 commit／push。原始紀錄保留於 `local/display_rotation_full_before_i18n_fix.log`。
- 幾何測試以 Qt 正向轉換逐點比對獨立 inverse mapping，涵蓋 −90、−45、−33.2、−12.3、0、8.2、12.3、45、90°、跨邊界及全影像，以及無鏡像／左右／上下／雙軸四種組合；DN 測試將選區外設為亮背景，確認不能使用 envelope 平均值。
- 實際 `_pull_live_frame` 模擬整合確認原始陣列未變、AE 讀取精確 DN 100、外圍 DN 4000 不納入且 native AE 維持 OFF。
- 中英文在 800、1024、1500 logical px 下檢視四種鏡像狀態，角度及鏡像控制維持在框選左側，ROI／DN／AE 改列下行。修正英文 800 px 時清除按鈕被擠出的問題；另以長相機名稱測試按鈕完整位於 header 內。語言切換不重送 ROI 命令。合成影像畫面保留於 `local/mirror_validation_20261218/local/mirror_preview/`，不代表實機驗收。
- 自動測試使用模擬 SDK／SMU 與合成影像；尚未接實機驗收。沙箱 Windows 暫存資料夾清理曾遭拒，相關測試改在授權環境執行。

## 4. 實機審閱／驗收建議

1. 以低輸出確認 CC／CV、正常／反向接線各自可修改 setpoint／Compliance，實測 V／J 更新且 OUTPUT 不循環；驗證超限拒絕、Stop 及 Emergency。
2. 用歪斜樣品調整角度後框選其中一格，在選區外放亮區，確認顯示 DN 與 AE 都只跟所選格變化。分別切換左右、上下及雙軸鏡像，檢查方框固定且 DN／AE 對應當下框內區域；確認再按取消與 0° 僅重設角度。檢查 0°、±90° 與跨灰邊，並切換 fit／actual size／zoom。
3. 確認 IUA8300KMB bundled SDK 提供有效 FrameExposureUs 與 FrameGainPercent；如缺少則不能宣告精確選區 AE 已可用，須處理設備 metadata 相容性。核對讀回、低訊號、達上限、快速角度修改與斷線。
4. 在預覽回授期間啟動 Recipe，確認正式 ROI／曝光接管、方向控制鎖定、結束後含鏡像旗標的精確選區恢復；保存 metadata 與原始 TIFF／PNG／JPG，核對原始方向與科學 DN 未被旋轉、鏡像或重採樣。

備份與推送依 AGENTS.md 執行；最終 commit SHA、備份 ZIP 路徑／大小與測試通過數量在交付郵件列出。收到審閱意見前，不將程式測試通過等同於實機正確性已獲核准。
