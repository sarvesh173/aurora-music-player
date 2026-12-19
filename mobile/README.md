# Aurora Mobile (Android / iOS scaffold)

BeeWare Briefcase + Toga shell over the shared `aurora_core`.
**Honest status:** library scan/search, the playback *state machine*
and the multimodal agent run today. Native audio output and
background playback do **not** yet — the Android/iOS backends are
stubs that report `native=False` with the remaining work in `todo`.
Nothing in this folder fakes audible or background playback.

## Layout

| File | What |
|---|---|
| `src/aurora_mobile/playback.py` | `PlaybackEngine`: play/pause/resume/stop/seek/seek_by/seek_fraction, queue (enqueue/remove/clear), next/previous, repeat off/all/one, shuffle, volume, position from an injectable clock, transition listeners. Manual next ignores repeat-one; previous restarts if >3s in; `on_track_ended()` is the future decoder callback. |
| `src/aurora_mobile/background_audio.py` | Background-audio contract (`start/pause/resume/stop/seek/update_now_playing/on_remote_command/state`), platform detection, `AndroidMediaSessionBackend` / `IOSAVAudioSessionBackend` honest stubs, per-platform `PERMISSIONS`. |
| `src/aurora_mobile/app.py` | `MobilePlayer` (headless-testable) wiring engine ⇄ background contract ⇄ remote commands, plus the Toga UI. |

Platform detection order: explicit arg → `AURORA_PLATFORM` env →
Android runtime markers (`ANDROID_ARGUMENT`/`ANDROID_PRIVATE`) →
`sys.platform` (`android`/`ios` on CPython 3.13+ mobile builds).
`darwin` is reported as `macos`, never guessed as iOS.

## Permissions

Request lazily, only when the feature is used; denial must degrade
(no library / no notification controls), never crash playback of
already-imported files.

### Android (`AndroidManifest.xml`, via Briefcase `permission` config)

```xml
<!-- Library: scoped storage. API 33+ granular audio permission;
     maxSdkVersion keeps the legacy one off modern devices. -->
<uses-permission android:name="android.permission.READ_MEDIA_AUDIO"/>
<uses-permission android:name="android.permission.READ_EXTERNAL_STORAGE"
                 android:maxSdkVersion="32"/>
<!-- Background playback: foreground service, mediaPlayback type (API 34+). -->
<uses-permission android:name="android.permission.FOREGROUND_SERVICE"/>
<uses-permission android:name="android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK"/>
<!-- Media notification transport controls (API 33+, runtime prompt).
     Optional: if denied, playback continues without the notification. -->
<uses-permission android:name="android.permission.POST_NOTIFICATIONS"/>
<!-- Only if voice commands/STT capture ship. NOT for playback/import. -->
<!-- <uses-permission android:name="android.permission.RECORD_AUDIO"/> -->
```

Also required for the future native backend: a `MediaSession`
(+ `MediaStyle` notification), audio-focus handling
(duck/pause on calls & other apps), and
`android:foregroundServiceType="mediaPlayback"` on the service.

### iOS (`Info.plist`, via Briefcase config)

```xml
<key>UIBackgroundModes</key>
<array><string>audio</string></array>
<!-- Only if the matching feature ships; unused keys risk review rejection. -->
<!-- <key>NSAppleMusicUsageDescription</key><string>…</string> -->
<!-- <key>NSMicrophoneUsageDescription</key><string>…</string> -->
```

Future native backend: `AVAudioSession` category `.playback`,
`MPNowPlayingInfoCenter`, `MPRemoteCommandCenter`, interruption /
route-change observers (calls, headphone unplug → pause).

## Importing / accessing music files

- **Android:** prefer the system picker (Storage Access Framework,
  `ACTION_OPEN_DOCUMENT`, `audio/*`) or MediaStore queries under
  `READ_MEDIA_AUDIO`. Do **not** request all-files access
  (`MANAGE_EXTERNAL_STORAGE`) — Play policy rejects it for music
  players. Persist access with `takePersistableUriPermission`;
  store content URIs, not raw paths (scoped storage may revoke paths).
- **iOS:** use the document picker (`UIDocumentPickerViewController`)
  / Files; the picker needs no photo/music permission. Copy imports
  into the app sandbox or keep security-scoped bookmarks
  (`startAccessingSecurityScopedResource`) — raw paths outside the
  sandbox stop working after relaunch. Apple Music library access is
  a separate entitlement + `NSAppleMusicUsageDescription`.
- **Both:** imported files land in app-private storage, so
  `aurora_core.library.scan_library()` works unchanged on that folder.
  Metadata (mutagen) is optional/lazy on mobile; filename-derived
  title/artist is the fallback.

## Multimodal agent on mobile

`MobilePlayer.agent(text=…, image_path=…, audio_path=…)` forwards to
`aurora_core.agent.handle_multimodal`. Vision/OCR/STT have provider
interfaces but **no bundled model**: without an injected provider the
result is structured `status="not_configured"`, never a fake caption
or transcript. Image filenames still work offline as search hints.

## Tests

```sh
python3 -m unittest tests.test_mobile_multimodal -v
```
