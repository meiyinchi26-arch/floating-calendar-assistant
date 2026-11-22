# Multi-event test plan (on Windows)

How to test: copy a text block below **exactly** (each line on its own line), paste it into Notepad, select it,
and press the hotkey. Do not paste the description of the test, only the text block.
Use dates that are still in the future; a date that has already passed is moved to next year and highlighted.
Sign in to Google first.

## Text blocks

**A - lunch inside a meeting (the core case)**
```
12/5
09:00 會議開始
10:00 去拿便當
12:00 會議結束

在 62500
```
Expect: two events. 會議 09:00-12:00 with location 62500 (highlighted: the location was on its own line, so tick
the box) and 拿便當 10:00 without an end time.

**B - one line**
```
12/5 0900 會議開始 1020 休息 1130 end
```
Expect: two events; the end time of 會議 (11:30) is highlighted.

**C - separate locations**
```
12/5
0900 部門會議，在 62500
1030 客戶簡報，在 302 會議室
1300 專案討論，在台北辦公室
```
Expect: three events, each with its own location.

**D - two dates**
```
12/5
0900 部門會議
1030 客戶簡報

12/6
1000 專案討論
1400 主管面談
```
Expect: four events, two per date.

**E - unclear relation**
```
12/5
0900 會議
1000 主管
1200 結束
```
Expect: three events; the last one (12:00 結束) is highlighted with a warning, nothing is paired.

**F - a normal sentence**
```
明天下午三點開會
```
Expect: one event, and the window looks as before (no list).

## What to check

| # | Do this | Expect |
|---|---|---|
| 1 | Text A | A list with two rows |
| 2 | Click the second row | The form shows 拿便當; "From the text" shows its original line |
| 3 | Edit the title of event 1, go to event 2 and back | Each keeps its own edits |
| 4 | Untick event 2 | The button says "Create 1 events"; only event 1 will be sent |
| 5 | Tick it again, empty the date of event 2 | Button disabled; the status names "event 2"; its row shows ✗ |
| 6 | Fix it, tick the highlighted-values box on each event that has one, press **Create 2 events** | "2 events added"; both rows show ✔; both appear in Google Calendar with the right times and location |
| 7 | Press **Open in Google Calendar** | Opens the first created event |
| 8 | Text B, C, D, E | As described above |
| 9 | In event 1 type a guest e-mail, press **Copy guests && color** | Other events get the same guests and color, highlighted so you re-check them |
| 10 | Turn Wi-Fi off, press Create | Failed rows show the reason; button says "Create remaining (n)" |
| 11 | Turn Wi-Fi on, press it again | Only the events not yet created are sent; nothing is duplicated |
| 12 | Text F | The window looks exactly as before |
| 13 | Press **Remove event** on every event | Button disabled, status "no events left" |

If you only get one event, run `python tools\try_parse.py tools\sample_timeline.txt` first: it shows what the parser
makes of the file. Also check `%APPDATA%\FloatingCalendarAssistant\app.log` for the line `Parsed 2 events`.
