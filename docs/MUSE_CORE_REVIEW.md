# Muse 核對：更新、診斷與交付工具

基準為 V1.14.1；以下結論逐項檢查實際程式後形成。整合版完整測試結果記於主核對紀錄。

| 項目 | 核對與處置 |
| --- | --- |
| 23 | 成立。一般 log 匯出改為 .log／編號輪替檔；重用每檔 2 MiB、總計 8 MiB、32 檔上限及文字遮蔽。只在 flush 時持 handler lock，複製／壓縮不持鎖；輪替競態的不可讀檔記入收集 inventory。 |
| 24 | 部分成立。原本已使用 GitHub commit SHA 釘選下載，且 pip 安裝於獨立環境，不會提前修改舊環境；但 pip 可執行套件程式碼，仍延到確認重新啟動及安全交接後才執行，執行前重驗 requirements hash。信任根仍是 GitHub 帳戶及 HTTPS；ZIP 內 manifest 是完整性清單，不是獨立簽章。沒有既存離線簽章金鑰／發佈管線，本次不虛構簽章保證，也不把同來源 hash 稱為獨立信任。跨 Windows/Python wheel 的 requirements 全 hash lock 需要另建發佈產物管線。 |
| 26 | 成立。活動主 log、其他 .log、輪替 log 優先，再依新到舊處理輔助檔。事件當下 log 改置 event/at_error.log，避免與磁碟 logs/at_error.log 重名；回報視窗列出 ZIP 成員。 |
| 29 | 成立。遮蔽含前後綴的 secret/token/password/private_key 欄位；message_args 限量、字串限長並遮蔽，保留數值型別以支援數值格式。UI 明示路徑及 sample ID 可能包含在附件中。 |
| 30 | 成立。第一筆 glob 的測試依明確條件選擇或排序，避免依賴檔案系統遍歷順序。 |
| 45 | 成立。關閉對話框移除 controller 索引，背景工作完成再釋放視窗；重新建立／取消截圖會移除該對話框的舊 ZIP 及包含舊附件的 .eml。只保留最近 20 個已生成 bundle，開啟中附件受保護；不遞迴刪除資料夾或無關檔案。 |
| 46 | 成立。解壓縮時逐 chunk 計數，寫入前檢查實際總量及每檔宣告長度。 |
| 47 | 成立。JSON 型別／大小／路徑／安裝根／token 先驗證，限制 helper 在應用程式 updates/<UUID>、runtime 在受管理環境。損壞紀錄保留為唯一 .invalid-*，回用原 interpreter 且停用自動硬體連線；若有效 journal 復原失敗則保留並阻擋啟動。損壞 journal 無法證明檔案已完整回復，不能承諾已恢復舊版所有檔案。 |
| 48 | 成立。terminate wait 逾時改用 kill 並再次等待，成功停止後仍執行 rollback 與 pending 清理。若 kill 仍失敗，不同意直接清除 pending／回復執行中的檔案；保留 journal、明確 recovery_failed，供下次復原。 |
| 52 | 成立。README 改為目前流程說明；歷史版號與舊功能敘述改由 release_history 及需求歷史查閱。需求紀錄合併為單一來源，另一位置保留連結。 |
| 58 | 成立。相同主文／actual／exception 只列一次，fallback 與最終呈現一律 sanitize；不嘗試把不同語言的不同證據憑語意猜成相同錯誤。 |
| 61 | 成立。隱藏 ErrorCenter 只標記 dirty，開啟時刷新；error action handler 例外記錄 traceback。相機診斷部分由相機核對紀錄列出。 |
| 62 | 部分成立。Qt 非 GUI app 的條件 skip 改為明確失敗，避免測試初始化錯誤被算作成功；Windows 無 symlink 權限的測試略過合理，保留。qualification criteria from_dict 增加型別、finite、範圍與跨欄位驗證；備份同分鐘命名衝突改加序號，仍只輪替 backup_*.zip。相機 AE／設定對話框／量測輸出清理由各模組核對紀錄補充。 |

新增回歸案例包含：33 個溫度檔不擠掉主 log、ZIP 名稱唯一、遮蔽前綴密鑰、log 大小上限、隱藏視窗不重建、報告保留策略不刪使用者檔案、損壞／越界更新紀錄、解壓串流超限、terminate 逾時後 rollback、criteria 非法值。
