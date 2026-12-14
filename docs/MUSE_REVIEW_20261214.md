# Muse V1.14.1 檢查核對與交付紀錄

基準：a2815755，V1.14.1。僅列已獨立核對的結論；未列項目仍待核對，不代表同意或已修正。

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
