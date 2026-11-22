# Phase 3 manual test plan (needs your Google account)

Do `docs/GOOGLE_SETUP.md` first, then run `python -m pytest` (all must pass) and `python main.py`.
Use a throwaway test calendar if you can (Google Calendar, Other calendars, **+**, Create new calendar).

| # | Do this | Expect |
|---|---|---|
| 1 | Select `明天下午三點到四點在台南高鐵站開會`, press the hotkey | Window shows the event; Google row says **not connected** with a **Connect** button |
| 2 | Click **Connect**, finish the browser consent | Row turns green **connected**; a calendar drop-down appears with your primary calendar first |
| 3 | Press **Confirm** | Status **Creating event…**, then **Event created**; **Open in Google Calendar** appears |
| 4 | Click **Open in Google Calendar** | The event is there: right title, date, 15:00-16:00 (Asia/Taipei), location, a 10-minute popup reminder |
| 5 | Capture the same text again and press **Confirm** | A second event is created (new capture = new event, by design) |
| 6 | In one capture press **Confirm**, then **Close** and reopen only via a new capture; check the calendar | Exactly **one** event per confirmed capture |
| 7 | Turn Wi-Fi off, press **Confirm**, wait | Error "Could not reach Google Calendar" after about 3 s; form still editable |
| 8 | Turn Wi-Fi on, press **Confirm** again (same text, same fields) | One event created, never two |
| 9 | Pick another calendar in the drop-down, confirm an event | It lands in that calendar; restart the app, the choice is remembered |
| 10 | Add guests (`you+test@gmail.com`), tick **Email invitations**, Confirm | Guest is on the event and gets an invitation e-mail; untick the box and the guest is added silently |
| 11 | Tray, **Sign out of Google**, then press **Confirm** on a new capture | The app signs in first, then creates the event |
| 12 | Use `全天研討會 12/3` | All-day event on Dec 3 (it shows as ending the same day) |

## Guest suggestions

Suggestions come from (a) people you invited through the app and (b) guests on your recent calendar events
(read once per app start, read-only, using the permission you already granted). They are stored only in
`%APPDATA%\FloatingCalendarAssistant\guest_book.json`. To turn off reading your events, set
`"suggest_guests_from_calendar": false` in `settings.json`. Tray icon, **Clear guest suggestions** erases the file.

| # | Do this | Expect |
|---|---|---|
| 13 | Sign in, wait a few seconds, then type 2 letters of a colleague's name or address in **Guests** | A popup lists matching people as `Name <address>` |
| 14 | Press Down then Enter (or click a row) | Only the address is inserted, followed by `, ` |
| 15 | Type a second guest after the comma | Only the new entry is matched; people already listed are not offered again |
| 16 | Invite someone new through the app, create the event, capture again, type their first letters | They appear, ranked above people who were only seen on your calendar |
| 17 | Tray icon, **Clear guest suggestions**, type again | No suggestions until you invite someone again |
