# Privacy policy - Calendot

_Last updated: 2026-12-31_

## What the app does
Calendot (formerly Floating Calendar Assistant) is a desktop application that runs on your Windows computer. When you press the hotkey it reads
the text you selected, finds a possible calendar event in it, and, after you confirm, creates that event in your Google Calendar or,
if you choose so, moves an event that is already there.

The Android app does the same on your phone with text you select, share or paste. See "Android app" below for the differences.

## Data the app accesses
- **Selected text**: copied through the clipboard only when you press the hotkey, then parsed locally on your computer.
  The original clipboard content is restored. The text is not uploaded, stored on any server, or shared.
- **Google account data**: with your permission the app uses these Google API scopes:
  - `calendar.events` - to create the events you confirm, to read the events around them, and to move an existing event
    when you choose that;
  - `calendar.calendarlist.readonly` - to list your calendars so you can choose where an event is added.
- **Several accounts**: you can sign in with more than one Google account; each one is asked for the same two
  permissions. The app shows the address of each account, which it takes from the list of its calendars, and reads and changes
  only the calendars of the account that is selected (on Windows, "Account"; on Android, "Google 帳戶"). It never copies anything from one account to another.
- **What it reads in your calendars**: titles, times, number of guests, and whether you organize or take part in an event, to
  point out events at the same time and events with a similar name; each can be switched off in the settings;
  and the guests of recent events, to suggest addresses (Windows; can be switched off in Settings). What is read is used on
  your device only and is not sent anywhere else.
- **What it changes**: only an event you chose to move, only after you press the button, and only its time and (if one is
  filled in) its location. The app never deletes events and never changes one by itself. It accesses no other Google data.
- **Guest e-mail addresses** you type are kept in a local file on your computer to offer suggestions, a separate one for
  each account. They stay after you sign out; you can clear them from the tray menu.

## Where data is stored
Everything is stored locally on your computer: settings (with the addresses of your accounts), the guest suggestion
lists, a log file, and one Google sign-in token per account (in the Windows credential store). The developer operates no server and receives no data from the app.

## Android app
- It receives only the text you send to it: with "加入行事曆" in the text selection menu, with Share, or with the Paste button.
  The text is parsed on the phone and is not uploaded; only events you confirm are sent to Google.
- It uses the same two Google permissions. Sign-in and tokens are handled by Google Play services on the phone.
- You choose an account on Android's own screen. The app learns the address of the account you choose, not which other accounts
  are on the phone.
- It reads your events to point out those at the same time and those with a similar name. As on Windows, it changes an existing
  event only if you choose to move it and press the button, and then only its time and (if one is filled in) its location.
  If that event has guests, you choose whether Google e-mails them about the change.
- It stores only its settings: default length, reminder, color, time zone, the addresses of your accounts, the calendar you chose last with each, and whether to look for
  events at the same time or with a similar name. It does not keep guest addresses.
- You can sign out of each account on the app's main screen; uninstalling the app removes its data.

## Sharing
Data is sent only to Google (to create or move the event you confirmed). It is not sold, shared with third parties, or used for
advertising. The app's use of information received from Google APIs adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the
Limited Use requirements.

## Your control
You can sign out of each account from the tray menu, remove the app's access at https://myaccount.google.com/permissions, and delete the
folder `%APPDATA%\FloatingCalendarAssistant` to remove all local data.

## Contact
Questions: use the support e-mail shown on the Google sign-in screen of this app.
