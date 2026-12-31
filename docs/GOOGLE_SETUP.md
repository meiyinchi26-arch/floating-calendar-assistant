# Google Calendar setup (one-time, about 10 minutes)

The app never contains Google credentials. You create your own free OAuth "Desktop app" client and give
the app the downloaded file. Nothing is billed: the Calendar API is free.

## 1. Create a Google Cloud project
1. Open <https://console.cloud.google.com/> and sign in with the Google account whose calendar you will use.
2. Top bar, project picker, **New project**. Name it `Calendot` (any name works), then **Create** and select it.

Set up before the app was renamed from Floating Calendar Assistant? Nothing needs to change: your project, its clients and
`credentials.json` keep working. Google's sign-in page shows the name entered in *your* project, so it may still be the old one.

## 2. Enable the Google Calendar API
1. Menu, **APIs & Services**, **Library**.
2. Search **Google Calendar API**, open it, click **Enable**.

## 3. Configure the OAuth consent screen (Google Auth Platform)
The console is now called **Google Auth Platform**; the pages are in the left sidebar
(Chinese UI names in brackets).
1. **Branding** (品牌): app name `Calendot`, your own e-mail as support e-mail and developer
   contact, then **Save**. Homepage and privacy-policy links are only needed if you publish (step 6).
2. **Audience** (目標對象): user type **External** (外部). Choose **Internal** (內部) only if you use a Google
   Workspace organisation and everyone who signs in belongs to it; then step 6 is not needed.
3. **Data access** (資料存取權), **Add or remove scopes** (新增或移除範圍): add exactly these two, the minimum the app needs:
   - `https://www.googleapis.com/auth/calendar.events`
   - `https://www.googleapis.com/auth/calendar.calendarlist.readonly`
4. **Audience** (目標對象), **Test users** (測試使用者), **Add users** (新增使用者): add your own Google address,
   and every other account you want to use in the app.
5. Leave the **Publishing status** (發布狀態) as **Testing** (測試). This is the simplest setup.
   Google expires the sign-in about every **7 days**; then click **Connect** in the app and approve again (one click).
6. *Optional, to avoid the weekly sign-in:* **Publish app** (發布應用程式). Google then requires an app name,
   support e-mail, a **homepage URL** and a **privacy-policy URL** on the Branding page (and sometimes an
   authorised domain for them). For a personal tool these can be two simple web pages you own. If this is
   more trouble than it is worth, stay in Testing. After publishing, the sign-in page shows "Google hasn't
   verified this app": click **Advanced**, then continue. That is expected for your own app.

## 4. Create the desktop credentials
1. **APIs & Services**, **Credentials**, **Create credentials**, **OAuth client ID**.
2. Application type: **Desktop app** / 電腦版應用程式 (not "Web application" / 網頁應用程式). Name: `Calendot Desktop`.
3. **Create**, then **Download JSON**.

## 5. Give the file to the app
1. Rename the downloaded file to exactly `credentials.json`.
2. Put it in `%APPDATA%\FloatingCalendarAssistant\` (paste that into the File Explorer address bar; the folder
   exists after the app has run once).
3. Start the app (`python main.py`). Press **Ctrl+Shift+Space** on some text. In the window click **Connect**
   (or press **Confirm**, which signs in first), approve in the browser, and allow calendar access.

The sign-in token is stored in Windows Credential Manager (one entry per account, `FloatingCalendarAssistant:` and
the address), not in a file. Tray icon, right-click: **Sign out of Google** removes it and revokes the token at Google.

## Troubleshooting
| Message | Cause and fix |
|---|---|
| `credentials.json missing` | The file is not in `%APPDATA%\FloatingCalendarAssistant\` or has another name. |
| `not a Desktop-app OAuth client` | You created a *Web application* client. Create a **Desktop app** client (step 4). |
| `Google Calendar API is not enabled` | Do step 2 in the **same** Cloud project that owns the client. |
| `Error 403: access_denied` in the browser | Your address is not in **Test users** (step 3.4) while the app is in Testing. |
| `Access blocked` for a work or school account | Its administrator does not allow the app; the app cannot change that. |
| Asked to sign in again every week | The app is in **Testing** (step 3.5); click **Connect** again, or publish (step 3.6). |
| `Not all requested permissions were granted` | On the consent screen, tick the calendar permissions, or sign in again. |
