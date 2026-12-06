# HABITAT Field (Android)

The phone app surveyors carry into the field. It works fully offline: download a project once, record quadrats all day without signal, and sync when you are back in range.

## What a surveyor does

1. **Sign in** with the server address, email and password the project manager gave them.
2. **Download a project.** The package (project, protocol, plant checklist and plots) is checked against the hash the server sends before it is used.
3. **Walk to a plot.** Plots are listed nearest first, with distance and bearing from the phone's GPS. Only real GPS fixes are used; network location is ignored.
4. **Record the quadrat** with the protocol's own fields. If the phone is too far from the plot or the GPS is not accurate enough, the app asks for a note explaining why before it saves.
5. **Record species.** Search by scientific name, synonym, family or local name. A plant that cannot be named is saved as a morphospecies (`MS-001`, ...) and needs the protocol's set of photos. The same species cannot be recorded twice in one quadrat.
6. **Correct mistakes** by tapping a saved species. The original stays as it was, and the correction is saved as a new dated record with a reason.
7. **Sync.** Records and photos go to the server automatically every 15 minutes when there is a connection, or straight away with *Sync now*. Records the server refuses are listed with the reason.

## Integrity rules the app enforces

- Every record gets a UUIDv7 ID and a SHA-256 hash of its canonical JSON (RFC 8785). The Kotlin and Python implementations are tested against the same vectors in `contracts/test-vectors/`.
- The local SQLite database has triggers that stop records from being edited or deleted, and stop photos from being deleted.
- Syncing never removes anything from the phone.
- The app has no export button. Official exports come from the server after verification.

## Layout

| Module | What it is | Runs on |
|---|---|---|
| `core/` | Plain Kotlin: data model, canonical JSON and hashing, record factory, field QC, revisions, record checker, sync engine, HTTP client | Any JVM; tested without Android |
| `app/` | The Android app: Jetpack Compose screens, SQLite outbox, GPS, camera, WorkManager sync | Android 8.0 (API 26) and newer |

## Building

Needs JDK 17. The app also needs the Android SDK (API 35).

```bash
# Core tests only, no Android SDK needed
HABITAT_CORE_ONLY=1 ./gradlew :core:test

# Also check that Kotlin-made records pass the Python validator
HABITAT_CORE_ONLY=1 ./gradlew :core:test -PkotlinRecordsOut=/tmp/kotlin-records.jsonl
habitat-validate --records /tmp/kotlin-records.jsonl ../contracts/examples/project.example.json

# Debug APK
./gradlew :app:assembleDebug
```

CI (`.github/workflows/android.yml`) runs both jobs and uploads the debug APK as a build artifact.

## Pilot notes

- The pilot server runs on a laptop on the local network, so plain `http://` is allowed (`res/xml/network_security_config.xml`). Turn that off before the app is used with a public server.
- Photos are stored in the app's private storage and shared with the camera through a `FileProvider`.
