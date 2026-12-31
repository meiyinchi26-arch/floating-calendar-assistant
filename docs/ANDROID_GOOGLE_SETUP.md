# Calendot Android 版的 Google 設定（只需做一次，約 5 分鐘）

Android 版不使用 `credentials.json`。Google 靠「套件名稱＋簽章指紋」認得 App，所以要在**電腦版用的同一個** Google Cloud
專案裡，多建立一個 Android 用戶端。還沒有專案的話，先做 [GOOGLE_SETUP.md](GOOGLE_SETUP.md) 的步驟 1 到 3。

## 1. 建立 Android 用戶端
1. 打開 <https://console.cloud.google.com/auth/clients>，確認上方選的是電腦版用的專案。
2. 點 **建立用戶端**（Create client），應用程式類型選 **Android**。
3. 填入：
   - 名稱：`Calendot Android`（可自訂；改名前建立的用戶端不用修改）
   - 套件名稱（Package name）：`app.floatingcalendar.assistant`（沿用舊名稱，請照填）
   - SHA-1 憑證指紋：建置這個 APK 的電腦的指紋，查法見下一節
4. 按 **建立**。不需要下載任何檔案，也不用改程式。新設定可能要等幾分鐘才生效。

## 2. 查 SHA-1 指紋
在 `android` 資料夾執行，看 `Variant: debug` 的 `SHA1`：

```powershell
.\gradlew.bat :app:signingReport
```

測試版 APK 用這台電腦自動產生的簽章。換一台電腦建置，或刪掉 `debug.keystore`，指紋就會改變，要再建立一個用戶端。
正式版用另一把固定的金鑰（[RELEASE.md](RELEASE.md)），也要為它建立一個用戶端。

## 3. 確認其他設定
- **目標對象**（Audience）：發布狀態是「測試」時，手機上要用的 Google 帳號必須在 **測試使用者** 裡。
- **資料存取權**（Data access）：有 `calendar.events` 和 `calendar.calendarlist.readonly` 兩項。電腦版設定過就不用再加。
- **Google Calendar API** 已啟用。

## 4. 在手機上登入
打開 App 點 **登入 Google**，或直接按 **建立**，它會先請你登入再接著建立。兩項日曆權限都要同意。
出現「Google 尚未驗證這個應用程式」時，點 **進階** → **前往…**。

要用多個帳戶時，在活動下方的 **Google 帳戶** 選 **加入另一個帳戶…**，之後也在同一個地方切換。專案在「測試」狀態時，每個帳戶都要加進
**測試使用者**。用戶端、權限和 App 都不用另外設定。

## 疑難排解
| 狀況 | 處理 |
|---|---|
| 「Google 不認得這個 App」，或選完帳號後顯示「沒有完成 Google 登入」 | 套件名稱或 SHA-1 不符、用戶端建在別的專案，或剛建立還沒生效。 |
| `access_denied` / 403 | 帳號不在測試使用者名單裡。 |
| 「需要同意兩項日曆權限」 | 再登入一次，把兩個選項都勾選。 |
| 「The Google Calendar API is not enabled」 | 在同一個專案啟用 Google Calendar API。 |
| 一段時間後又要登入 | 專案在「測試」狀態時，Google 會讓授權定期失效，重新登入即可。 |
