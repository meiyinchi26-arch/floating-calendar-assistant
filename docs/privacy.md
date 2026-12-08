# Privacy policy - Floating Calendar Assistant

_Last updated: 2026-12-08_

## What the app does
Floating Calendar Assistant is a desktop application that runs on your Windows computer. When you press the hotkey it reads
the text you selected, finds a possible calendar event in it, and, after you confirm, creates that event in your Google Calendar.

The Android app does the same on your phone with text you select, share or paste. See "Android app" below for the differences.

## Data the app accesses
- **Selected text**: copied through the clipboard only when you press the hotkey, then parsed locally on your computer.
  The original clipboard content is restored. The text is not uploaded, stored on any server, or shared.
- **Google account data**: with your permission the app uses these Google API scopes:
  - `calendar.events` - to create the events you confirm;
  - `calendar.calendarlist.readonly` - to list your calendars so you can choose where an event is added.
  The app does not read, change or delete other events, and does not access any other Google data.
- **Guest e-mail addresses** you type are kept in a local file on your computer to offer suggestions. You can clear them
  from the tray menu.

## Where data is stored
Everything is stored locally on your computer: settings, the guest suggestion list, a log file, and the Google sign-in token
(in the Windows credential store). The developer operates no server and receives no data from the app.

## Android app
- It receives only the text you send to it: with "加入行事曆" in the text selection menu, with Share, or with the Paste button.
  The text is parsed on the phone and is not uploaded; only events you confirm are sent to Google.
- It uses the same two Google permissions. Sign-in and tokens are handled by Google Play services on the phone.
- It stores only its settings: default length, reminder, color, time zone and the calendar you chose last. It does not keep guest addresses.
- You can sign out on the app's main screen; uninstalling the app removes its data.

## Sharing
Data is sent only to Google (to create the event you confirmed). It is not sold, shared with third parties, or used for
advertising. The app's use of information received from Google APIs adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the
Limited Use requirements.

## Your control
You can sign out from the tray menu, remove the app's access at https://myaccount.google.com/permissions, and delete the
folder `%APPDATA%\FloatingCalendarAssistant` to remove all local data.

## Contact
Questions: use the support e-mail shown on the Google sign-in screen of this app.
