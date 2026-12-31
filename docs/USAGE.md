# Using Calendot

Calendot was called Floating Calendar Assistant before.

1. **Select text** in any program (browser, Word, Outlook, PDF reader, LINE...).
2. Press **Ctrl+Shift+Space** (change it in Settings). A small window appears next to your work.
3. **Check the preview.** Fields with an amber border are guesses; red means a problem you must fix.
   - Dashed amber = a default the app filled in (for example the 60-minute duration). A missing time is never invented.
   - Tick **I've checked the highlighted values** when something is flagged.
4. Optionally pick the Google account and calendar, add **Guests** (type a few letters for suggestions; separate with commas),
   and choose whether to e-mail invitations.
5. Click **Confirm**. The event is created in Google Calendar; use **Open in Google Calendar** to see it.
   Retrying the same capture never creates a duplicate.

Your clipboard is restored after the text is captured.

## Several events in one text
If the selected text contains a timetable (lines such as `0900 會議開始`, `1000 去拿便當`, `1200 會議結束`, or
`0900-1030 部門會議`), the window lists every event it found.
- Tick = create, untick = skip; **Remove event** deletes one; click a row to edit it.
- The line "From the text" shows where the selected event came from.
- `開始`/`結束` lines are paired only when they name the same thing; an unnamed `結束` is paired with a single open
  event and highlighted. A location on its own line goes to the line above it, or (after a blank line) to the one event
  that has a start and an end, highlighted. Anything unclear is highlighted, never guessed.
- **Copy guests && color** copies the guests and color of the event on screen to the others.
- **Create N events** sends them one by one. If some fail (offline, quota...), the others are still created; press the
  button again to send only the rest. Events already created are never duplicated.
- At most 30 events are taken from one capture.

## When a meeting was moved
Notices such as `管理會議由 12/29 14:00 改到 12/30 10:00` or `原時間：... 新時間：...` give the new time; the old one is not
taken for a second day. If your calendar already has an event with a similar name within about a month of the new date,
the window shows it and asks whether it was moved:
- **Create a new event** (the default) leaves the existing one alone.
- **Move ...** changes the time of the existing event, and its location if one is filled in. Its title, details, guests,
  reminder and color stay. If the text has no end time, the event keeps its length. The button becomes **Update event**;
  nothing changes before you press it.
- If the event has guests, you choose whether Google e-mails them about the change.
- Of a repeating event only that one occurrence is moved.
- Events someone else organizes are pointed out, but only they can move them.
- If the event was changed in Google Calendar in the meantime, it is left as it is and shown again for you to check.

Names must be alike: `第3次` and `第4次` are different meetings, and a bare `會議` matches only `會議`.
Switch this off with **Offer to move an event with a similar name** in Settings.

## Several Google accounts (Windows)
Choose **Add another account...** in the **Account** list of the window, or **Add Google account...** in the tray menu.
- The events go to the account shown in the window. The next capture starts with the account you used last.
- Each account remembers its own calendar and guest suggestions.
- Events at the same time and events with a similar name are looked for only in the account that is selected.
- With more than one account, the program asks before it sends invitations: the guests see the address they come from.
- An account whose sign-in expired stays in the list; press **Connect** to sign in again.

## Tray menu
- **Settings...** hotkey, time zone, default duration and reminder, guest suggestions, start with Windows.
- **Add Google account...** and **Sign out of Google**, for each account
- **Clear guest suggestions** (of all accounts)
- **Quit**

## What the parser understands
Traditional Chinese (Taiwan) and English: 今天/明天/後天, 下週三, 11/26, 11月26日, 週四, 下午3點, 晚上八點, 9:15~9:20,
"next Friday at 3pm", "tomorrow 14:00-15:30", locations after 地點/在/到..., URLs and e-mail addresses.

Also: four-digit times without a colon (`0900`, `1330`, `0900-1030`) when the context says time (start of a line,
after 時間/開始/at, before 開會/會議...). Codes such as `會議室 0900`, `專案編號 1030` or `在 1030 會議室` are treated as
room/ID numbers, and invalid values like `2460` give a warning. Room codes (`在 62500`, `302 會議室`, `Room 62500`)
become the location. `月底前`, `月初`, `下個月中` create an all-day event on that day and ask you to confirm.

## Known limitations
- ROC years (民國/115年) are not converted.
- Recurring events ("每週一") are only warned about; one event is created.
- When a sentence has both origin and destination, only the destination is used as location.
- Everything runs offline; there is no AI, so unusual phrasing may need a manual fix in the preview.
- Windows only.
