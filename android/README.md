<img src="../docs/assets/calendot.png" width="88" alt="Calendot">

# Calendot for Android

Kotlin + Jetpack Compose on top of the shared Python code in `../core`, which [Chaquopy](https://chaquo.com/chaquopy/) runs
inside the app. It reads the text, lets you edit and confirm the events, and adds them to Google Calendar.

- Select text in any app -> **加入行事曆** (`CaptureActivity`); or Share; or paste it on the main screen (`MainActivity`).
- Text is read on the phone. The network is used only for Google: to list the calendars and create confirmed events.
- Sign-in is Google's own (`GoogleAccess.kt`); it needs an Android client in Google Cloud, see `../docs/ANDROID_GOOGLE_SETUP.md`.
- Several Google accounts can be signed in; the one for the new events is chosen above the calendar (`core/storage/accounts.py`).
- An event with a similar name can be moved to the new time instead of creating another one (`core/services/similar.py`).
- Events are created by the same `CalendarService` as on Windows, over `core/services/google_rest.py`.

The version number (`APP_VERSION`) and the settings are those of `../core`. Releases: `../docs/RELEASE.md`.

Not there yet: guest suggestions; warnings from the shared code are in English.

## Build

Needs JDK 21, the Android SDK (platform 36, build-tools 36.0.0) and Python 3.15 (the same version the app uses).
Set `JAVA_HOME`, and put the SDK folder in `local.properties` (`sdk.dir=...`) or `ANDROID_HOME`.

```powershell
.\gradlew.bat :app:assembleDebug                  # app\build\outputs\apk\debug\app-debug.apk
.\gradlew.bat :app:connectedDebugAndroidTest      # needs a phone or emulator
```

## Keeping both apps the same

The build copies `../core` into the app, so a parsing rule is changed once. `tests/shared/parse_cases.json` holds texts with their
expected result; the Windows tests and the Android tests both check it. Both also use `tests/shared/fake_google.py`, a local
stand-in for Google Calendar, so the tests need no account. After an intended change run
`python tools/update_golden.py` and review the difference.

Core code must not need `dateparser` (not available on Android): every rule has its own calculation.
