# Muse V1.14.1 檢查核對與交付紀錄

基準：a2815755，V1.14.1。每項依實際程式及失敗路徑核對，並非將建議全數視為已確認缺陷。以下保留第一批交付證據，第二批逐項結論分列於模組報告。

| 項目 | 獨立核對結果 | 處理 |
| --- | --- | --- |
| 5 | deadline fallback 後先檢查 result，會以 TimeoutError 遮蔽 pending.error；兩個 SDK 事件未分派。成立。 | V1.14.2 優先傳播 pending.error；處理 TRIGGERFAIL／NOPACKETTIMEOUT，補同時發生測試。 |
| 6 | 手選與 session 沿用都未交叉核對有效的另一個讀值。成立。 | V1.14.2 停用／阻擋矛盾選擇，沿用逐通道重新核對。 |
| 7 | begin_operator_operation 於 trigger 的巢狀事件循環內可清除 latch。成立。 | V1.14.2 新增獨立 in-progress guard，阻擋新 token 與重入。 |
| 9 | finally 無條件清除 active，失敗後重試直接 return。成立。 | V1.14.2 只有清理全部成功後釋放 active。 |
| 22 | 目錄／snapshot 建立位於 try 前。成立。 | V1.14.2 移入保護；診斷檔無法寫入時仍 log 並 safe shutdown，不宣稱磁碟故障時一定能留下 failure 檔。 |
| 42 | frame／capture metadata getter 例外未完成 pending。成立。 | V1.14.2 立即帶原例外完成 pending，避免等待 capture timeout。 |
| 27 | 現有實作為先開燈再切換 circuit；操作者確認維持先開白光，再建立 0 V。 | 保留行為，後續補文件及 SC-only 順序測試。 |

第一批相關測試：82 項通過，另 6 項極性紀錄測試通過。完整套件：1,094 項，1,093 通過、1 項略過，303.817 秒。Windows sandbox 暫存目錄拒絕存取屬環境限制，經批准在 sandbox 外重跑。原有極性紀錄測試使用與強訊號矛盾的接線，已調整測試資料符合各接線符號；另有專用測試確認矛盾選擇及沿用皆被阻擋。

第一批已交付：V1.14.2，commit `336fa91`（`Guard camera and polarity failure paths during shutdown`），20 個檔案；已推送 main 並核對遠端無 backup 追蹤、工作樹乾淨。舊版備份 `backup/backup_202612142007.zip`，7,847,111 bytes，ZIP 來源 a281575583422fbfc368d0f30814fa415b30ce04，ZIP 完整性驗證通過。

第二批 V1.14.3 整合其餘模組。最終凍結版完整 `python -m unittest discover -s tests -v` 執行 1,181 項，1,180 通過、1 項 Windows symlink 權限略過，346.702 秒，0 failures／errors。版本／雙語歷史／manifest 與 `git diff --check` 驗證通過。Git 交付及舊版備份資訊由交付回覆列出。

第二批首次整合測試執行 1,181 項（379.164 秒），有 8 個失敗及 1 項 symlink 權限略過：三個相機舊斷言未容許必要 Stop、兩個舊 compliance 遷移斷言仍預期無效 confirm 選項、三個異常子情境的測試意外 mock 全域 `id()`，在建構 snapshot 前即失敗。修正均限測試契約／mock，保留不得 Start、安全關閉及 failure 紀錄的斷言；各模組重跑通過後，再以凍結版重跑完整套件。

## 64 項查閱索引

| 報告 | 逐項編號 |
| --- | --- |
| 本頁第一批 | 5、6、7、9、22、42 |
| [相機、AE、溫度](MUSE_CAMERA_REVIEW.md) | 4、10、11、12、13、14、19、39、40、41、43、44、55、60、61（相機部分）、62（AE 部分） |
| [硬體安全、Recipe、極性](MUSE_SAFETY_REVIEW.md) | 8、21、25、32、33、35、49、50、51、53、54、57、63、64、62（對話框部分） |
| [量測輸出、Dark、後處理](MUSE_OUTPUT_REVIEW.md) | 1、2、3、15、16、17、18、20、27、28、31、34、36、37、38、56、59、30（量測測試）、62（共用驗證與死碼） |
| [更新、診斷與交付工具](MUSE_CORE_REVIEW.md) | 23、24、26、29、30、45、46、47、48、52、58、61（錯誤中心部分）、62（測試與工具部分） |

## 未直接採用原建議的理由

- 第 3、15 項：部分敘述不成立；已引用的缺 TIFF／損壞 TIFF 原先會失敗，成功後處理也已有 final manifest 更新。修正的是被靜默跳過的 metadata、重複 Dark、舊 jobs 與異常時 inventory 等實際缺口。
- 第 11 項：SDK 實際影格尺寸檢查成立並補上；RGB fallback 原已依 readback 區分，這一子項不成立。
- 第 17 項：沒有偏壓／增益／暗電流校準，不能直接以曝光乘 Gain 比例外推 Dark；改為要求實際設定匹配並清楚標示單張 Dark 與容器 DN。master dark 屬另需驗證的科學方法，未擅自引入。
- 第 24 項：既有 commit SHA 釘選不是獨立簽章；本次將 pip 延至確認後，未宣稱已建立簽章信任或完整 wheel hash 發佈管線。
- 第 20、21 項：ROI 重疊及小面積是警告，並非一律無效；未啟用模式的參數保持獨立，匯入型別與 finite 仍嚴格檢查。
- 第 27 項：使用者確認維持先開白光、再建立 0 V，保留行為並補文件及順序測試。
- 第 36 項：原有 capture 序號已避免單憑六位數字格式造成覆寫；仍補精度、Windows 名稱與路徑長度處理。
- 第 48 項：terminate 逾時會 kill 並繼續 rollback；若仍不能停止新版程序，保留 journal／pending 並報復原失敗，不冒險覆寫執行中的檔案。
- 第 60 項：溫度範圍收緊為可配置的遙測合理性過濾，並非廠商安全規格或過溫保護。
- 第 62 項：保留 Windows 無 symlink 權限的一項合理 skip；其餘 Qt 初始化問題改為測試失敗，避免整組略過。

上述測試以模擬硬體及故障注入驗證，並不取代實機驗收。暗安定等待不能保證所有樣品 persistence 均消失，AE DN 容差及溫度合理範圍均有明確記錄；原始資料與限制保留於 metadata／核對報告。
