# Radiomesh PTT

A push-to-talk radio app for [Mumble](https://www.mumble.info/) servers, for
MDM-managed Android phones and Windows PCs:

| | |
|---|---|
| **PTT (Managed)** | Android, app ID `me.radiomesh.ptt.mdm` |
| **PTT (User)** | Android, app ID `me.radiomesh.ptt.user` |
| **Radiomesh PTT for Windows** | installer or portable zip ([desktop/](desktop/)) |

The two Android apps are identical and install side by side, each with its own
MDM managed configuration (like the Radio app's User/Managed editions). The
Windows app has the same radio screen, alerts and policy keys.

- **Talkgroups**: once connected, the server's channels are listed as
  talkgroups (or just the ones the MDM policy names). Tap one to switch.
- **Big PTT button** with talk-permit tones, toggle mode, hardware PTT keys and
  an optional transmit time limit.
- **Alert button**: hold it to set off an alarm, vibration and a flashing
  banner on every phone in the talkgroup.
- **Alerts tab**: preset message buttons and a custom message box. MDM can set
  the buttons; without that, users add, change, reorder and delete their own
  (**Edit**, or long-press a button).
  Messages go out as Mumble text messages; other Radiomesh PTT phones sound a
  siren (alarm) or a chime (notice) and show a banner. Plus a message history.
- **Talker display** showing who is talking now and who talked last (and when).
  No user lists — it behaves like a radio.
- **MDM managed configuration**: servers with passwords, talkgroup lists,
  default talkgroup, auto-connect, start at boot, and every setting. See
  [MDM.md](MDM.md). Compatible with Radio (Mumla fork) policies.
- **Bluetooth speaker mics / PTT buttons**: BTECH BS-22, Inrico B01/B02,
  PTT-Z01 and other Zello-compatible devices, plus headset buttons and a
  "learn button" mode for anything else.

## Releases

Every push to `main` is built by GitHub Actions and published on the
[Releases](../../releases) page with a changelog of the commits since the
previous release: `radiomesh-ptt-mdm-<version>.apk`,
`radiomesh-ptt-user-<version>.apk` (signed with the repository's release key),
`RadiomeshPTT-Setup-<version>.exe` and `RadiomeshPTT-<version>-portable.zip`. Versions are `<VERSION file>.<build number>`, so each
release installs as an update over the last.

## Building

```
git clone --recursive https://github.com/johnmeissner/PTT
cd PTT
(cd libraries/humla/libs/humla-spongycastle && ../../gradlew jar)
./gradlew :libraries:humla:ndkBuild :app:assembleDebug
```

Needs JDK 21, Android SDK 36 and NDK 25.1.8937393. CI signs release builds
with the `SIGNING_KEYSTORE_BASE64`, `SIGNING_KEYSTORE_PASSWORD`,
`SIGNING_KEY_ALIAS` and `SIGNING_KEY_PASSWORD` repository secrets.

## Credits & license

GPLv3. Voice/protocol engine: [Humla](https://github.com/quite/humla)
(submodule). Bluetooth PTT support and the MDM approach come from the Radio
fork of [Mumla](https://github.com/quite/mumla).
