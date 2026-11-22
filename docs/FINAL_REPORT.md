# 最終報告:Floating Calendar Assistant 優化(S0–S10)

## 1. 結果總覽

| 項目 | 優化前 | 優化後 | 來源 |
|---|---|---|---|
| .exe 資料夾大小 | 198.6 MB(2282 檔) | 89.9 MB | 使用者在 Windows 實測 |
| 啟動到就緒 | 0.75 / 0.44 / 0.44 s | 約 0.4 s | 使用者在 Windows 實測 |
| 閒置私有記憶體 | 約 47 MB | 約 47 MB(不變) | 使用者在 Windows 實測 |
| 解析單次耗時 | 未量測 | 約 0.2–0.8 ms | 僅沙箱(Linux),Windows 未量測 |
| 自動化測試數 | 未記錄 | 537 項全部通過 | 沙箱 |
| 多事件辨識 | 不支援(只產生 1 個事件) | 支援(上限 30 個/次) | 使用者實測 + 測試 |
| HHMM 四碼時間(0900) | 不支援 | 支援,含上下文判斷 | 測試 36 項 |
| 純數字地點(62500) | 會被當成時間/數字 | 可辨識為地點 | 測試 17 項 |
| 「12/5」類月日日期、星期不符 | 部分誤判 | 標示需確認 | 測試 |
| 月初/月中/月底 | 不支援 | 整天事件並標示 | 測試 18 項 |

說明:原需求要求的「80+ 測資分類(單句中文 20、英文 10、模糊 10…)」我沒有依該分類逐項整理成獨立檔案;實際測試依功能拆在各測試檔,見第 3 節。「優化前」的解析正確率沒有留下可比較的數字,因此不列正確率對照。

## 2. 修改內容

- **解析**:`services/time_parser.py`(HHMM)、`location_parser.py`(數字房號)、`date_parser.py`(月份位置、星期不符、月初/月底)、`event_parser.py`。
- **多事件(新增)**:`services/timeline_parser.py`——分段、分類(事項行/日期行/地點行/其他)、開始/結束配對、地點歸屬、備註併入說明。
- **Google Calendar**:`calendar_service.py` 的批次建立、固定事件 ID(重試不會重複)、部分成功續傳、內建 discovery 文件。
- **介面**:`ui/floating_widget.py` 雙欄版面、事件清單、四邊四角縮放、高度隨事件數;`event_preview.py`、`styles.py`、`desktop/window_manager.py`。
- **架構**:`app_controller.py`(從 main.py 抽出,可在無 Windows 的環境測試)、`models/calendar_event.py`、`config.py`。
- **打包**:`packaging/FloatingCalendarAssistant.spec`、`build_exe.ps1`、`requirements*.txt`、`tools/measure.ps1`、`tools/try_parse.py`。

## 3. 測試報告(537 項)

| 範圍 | 項數 |
|---|---|
| 事件解析 / 日期 / 時間 / 地點 / 標題 | 86 / 82 / 53 / 49 / 20 |
| HHMM / 數字地點 / 月初月底 | 36 / 17 / 18 |
| 多事件解析(含版面變體、單行切分、隨機輸入、反引號) | 41 |
| 多事件介面與流程 | 17 |
| Google 日曆服務、授權 | 36 / 8 |
| 其餘(設定、自動啟動、剪貼簿、快捷鍵、驗證器…) | 其餘 |

限制:介面測試在無畫面模式執行,快捷鍵、剪貼簿、單一執行個體、.exe 行為只能由你在 Windows 驗證。

## 4. 實測過程中發現並修正的問題

| 問題 | 原因 | 處理 |
|---|---|---|
| .exe 仍是 198.6 MB | PyInstaller 內建 hook 又把 108 MB 的 API 描述檔加回來 | 打包後過濾,改用內建單一檔 |
| build 時 PermissionError | OneDrive 或執行中的 exe 佔用 dist | 腳本先關閉程式並重試;建議專案移出 OneDrive |
| 一直開瀏覽器 | 路徑非絕對 / keyring 後端未打包 | 補 keyring metadata |
| 「11/20,0900」日期被當時間 | HHMM 前後文判斷 | 調整規則 |
| 「在 62500」地點遺失 | 關鍵字後的空白 | 略過空白 |
| 空行資訊被吃掉 | 全文先正規化 | 改為逐行正規化 |
| 單行「0900 … 1020 … 1130」只得 1 個事件 | 沒有切分點 | 依數位時間切分 |
| 結束時只有 1 個事件 | 貼入的是測試表格的說明文字(含反引號、舊日期) | 忽略反引號,測試計畫改成可直接複製的區塊 |
| 結束時偶發記憶體錯誤 | Qt 物件解構順序 | 測試收尾時有序釋放 |
| 視窗太高、按鈕看不到、無法縮放 | 固定寬、無捲動 | 雙欄、高度隨事件數、四邊縮放 |

## 5. 套件調整

- `PySide6` → `PySide6-Essentials`:不裝 WebEngine、PDF 等未使用模組。
- Google API 描述檔:改為內建只含 Calendar v3 的單一檔。
- 保留 `dateparser`:日期解析主力,體積換準確度。
- 不使用任何付費或本機大型語言模型。

## 6. 重新建置

1. 關閉執行中的程式。
2. 在專案資料夾執行 `powershell -ExecutionPolicy Bypass -File .\build_exe.ps1`(會安裝開發套件、跑測試、打包)。
3. 成品在 `dist\FloatingCalendarAssistant\`。
4. 量測:`powershell -ExecutionPolicy Bypass -File .\tools\measure.ps1`。

## 7. 已知限制

- 不支援民國年(115年)。
- 週期事件(每週…)只警告,不建立重複規則。
- 「從A到B」只保留目的地。
- 同一行有兩個時間、卻沒有冒號或四碼格式、也沒有分隔符時不會切開。
- 中文「點」格式的時間不作為切分點。
- 規則式解析無法涵蓋所有說法;不確定的欄位會標示並要求勾選確認,不會靜默猜測。
- 只能在 Windows 使用;.exe、快捷鍵、剪貼簿只能由你實機驗證。
