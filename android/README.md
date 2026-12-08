# Android app

Kotlin + Jetpack Compose on top of the shared Python code in `../core`, which [Chaquopy](https://chaquo.com/chaquopy/) runs
inside the app. Current state: read text and show the events found. Signing in, editing and creating events are not there yet.

- Select text in any app -> **加入行事曆** (`CaptureActivity`); or Share; or paste it on the main screen (`MainActivity`).
- No permissions, not even network access: the text is read on the phone.

## Build

Needs JDK 21, the Android SDK (platform 36, build-tools 36.0.0) and Python 3.15 (the same version the app uses).
Set `JAVA_HOME`, and put the SDK folder in `local.properties` (`sdk.dir=...`) or `ANDROID_HOME`.

```powershell
.\gradlew.bat :app:assembleDebug                  # app\build\outputs\apk\debug\app-debug.apk
.\gradlew.bat :app:connectedDebugAndroidTest      # needs a phone or emulator
```

## Keeping both apps the same

The build copies `../core` into the app, so a parsing rule is changed once. `tests/golden/parse_cases.json` holds texts with their
expected result; the Windows tests and the Android tests both check it. After an intended change run
`python tools/update_golden.py` and review the difference.

Core code must not need `dateparser` (not available on Android): every rule has its own calculation.
