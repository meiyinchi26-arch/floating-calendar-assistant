# 發行 Calendot 新版本（電腦版與手機版一起）

每次 push，GitHub 都會測試並建置兩個版本（[build.yml](../.github/workflows/build.yml)），結果在 repository 的 **Actions** 頁。
推送版本標籤時，還會建立一個 GitHub Release，裡面有 `FloatingCalendarAssistant-windows.zip` 和 `FloatingCalendarAssistant-android.apk`。
產品名稱是 Calendot（原 Floating Calendar Assistant），下載檔案沿用舊檔名。

## 第一次：手機版的簽章金鑰（只做一次）
手機只接受用同一把金鑰簽章的更新，Google 登入也靠它認得 App。

1. 在專案資料夾執行：

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\tools\make_release_key.ps1
   ```

   金鑰會放在 `%USERPROFILE%\floating-calendar-key`，不在專案裡。**請備份整個資料夾，不要給別人。**
   遺失後就無法更新已安裝的 App，只能移除重裝。
2. 在 GitHub repository 的 **Settings → Secrets and variables → Actions** 新增兩個 secret，內容是資料夾裡同名檔案的全部文字：
   - `ANDROID_KEYSTORE_BASE64`
   - `ANDROID_KEYSTORE_PASSWORD`
3. 用程式顯示的 SHA-1，在 Google Cloud 再建立一個 Android 用戶端，見 [ANDROID_GOOGLE_SETUP.md](ANDROID_GOOGLE_SETUP.md)。
   測試版的用戶端可以留著。

還沒有設定 secret 時，GitHub 仍會測試並建置手機版，但不提供下載；推送版本標籤會失敗並說明原因。

## 每次發行
1. 修改 [core/config.py](../core/config.py) 的 `APP_VERSION`（兩個版本共用，例如 `1.1.0`；後兩個數字最大 99），commit 並 push。
2. 等 Actions 通過後，推送同名的標籤：

   ```powershell
   git tag v1.1.0
   ```

   ```powershell
   git push origin v1.1.0
   ```

標籤和 `APP_VERSION` 不同時，不會發行。

## 安裝更新
- **電腦：** 用 zip 裡的資料夾取代舊的。zip 裡沒有 `credentials.json`；它如果放在程式旁邊，要從舊資料夾複製過來
  （放在 `%APPDATA%\FloatingCalendarAssistant` 的不用）。
- **手機：** 開啟新的 APK 安裝。第一次從測試版換成正式版時簽章不同，要先移除測試版。

## 沒有自動執行的測試
模擬器測試（`android/README.md` 的 `connectedDebugAndroidTest`）要在自己的電腦上執行，GitHub 只確認它能編譯。
