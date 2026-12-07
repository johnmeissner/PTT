# Changelog

Each GitHub release lists the commits it contains. This file summarises
notable changes by version line.

## Next build

- Fixed (Android): with "Use Bluetooth headset audio" on, radio audio and tones
  came out of the earpiece once the Bluetooth speaker mic/headset was
  disconnected (or if the app connected without it). Audio now plays as a
  voice call only while a Bluetooth headset is connected and switches to the
  loudspeaker as soon as it disconnects, and back when it reconnects. The
  volume keys follow.

## 1.0.32 – 1.0.34

- **Emergency alert from the Samsung Top key:** hold it for 2 seconds to send
  an emergency alarm to your talkgroup, even with the screen off (map the Top
  key to the app like the XCover key). Hold time, message and destination
  (talkgroup or all channels) in Settings → Alerts or MDM
  (`emergency_key_hold`, `emergency_key_text`, `emergency_key_target`,
  `emergency_key`).

## 1.0.31

- Fixed (Android): a talk key above 1000, such as the Samsung XCover key
  (1015), was reset to 1000 every time the app synced its settings.
- **Samsung XCover key works in the background:** map it under Settings →
  Advanced features → XCover key → *Control with app*, or with Knox Service
  Plugin. Works with the screen off. See MDM.md.

## 1.0.29 – 1.0.30

- **Battery (Android):**
  - The microphone is now closed between transmissions. Before, it stayed open
    the whole time the app was connected, keeping the audio hardware awake
    (and the green mic dot on); it now opens when PTT is pressed.
  - With the screen off, the app pings the server over TCP every 15 s instead
    of TCP + UDP every 5 s. On cellular, the old pings kept the phone's radio
    in its high-power state permanently. Incoming voice is carried over TCP
    while the screen is off. Settings → Keepalive with screen off, or MDM
    `keepalive_screen_off` (0 = old behaviour).
  - The connection's wake lock is unchanged: it's what keeps the radio
    reachable with the screen off.

- Fixed (Windows): pressing PTT in quick succession could pop up a
  "Python-CFFI error … operands could not be broadcast" box and kill the
  audio, when two radio tones overlapped. Errors in the audio callbacks are now
  also contained (silence for one block instead of a crash).

## 1.0.27 – 1.0.28

- **Editable quick messages** when MDM/policy doesn't set `alert_buttons`:
  Alerts tab → **Edit** to add, change, reorder, delete or reset them
  (long-press a button on Android, right-click on Windows). Each button has a
  label, message, type (alarm / notice / text), destination (current
  talkgroup, all channels or a named channel) and "ask before sending".
  Buttons pushed by MDM stay locked.
- Alarm length now defaults to **10 seconds** (was 5); "1 minute" added to the
  Android choices. MDM `alert_duration` still overrides it. Windows installs
  that had the old 5-second default move to 10 once.
- Fixed (Android): with an odd number of quick messages the last button was
  squashed to a sliver.

## 1.0.17 – 1.0.26

- **Alerts tab** beside the Radio tab: preset message buttons configurable by
  MDM (`alert_buttons`: label, text, level, target, confirm), a custom message
  box (`alert_free_text`, `alert_free_text_level`), and the recent message
  history with an unread badge.
- Messages have a type: **alarm** (siren until the set time, flashing banner,
  screen wakes), **notice** (one chime, amber banner) or **text** (silent).
- The banner and notification now show the message text.
- Alerts from 1.0.16 are still recognised.

## 1.0 (continued)

- Alert button: hold to alert everyone in the talkgroup (alarm, vibration,
  flashing banner, notification). MDM keys `alert_enabled`, `alert_sound`,
  `alert_vibrate`, `alert_duration`.
- Talkgroup list is never empty when connected; policy talkgroup names match
  more loosely and unknown names are reported.
- Fixed a crash when switching servers.

## 1.0

First release of Radiomesh PTT (`me.radiomesh.ptt.mdm`), a new app built on
the Humla Mumble engine:

- Zello-style radio screen: talkgroup list, talker display (current and last
  talker with time), large PTT button with TX/RX states.
- Always push-to-talk; toggle mode, hardware PTT key, talk-permit and incoming
  tones, haptics, optional transmit time limit.
- MDM managed configuration: servers with password, talkgroup list, default
  talkgroup and auto-connect; lockable settings; hide settings; start at boot.
- Remembers the last talkgroup per server.
- Bluetooth speaker mics and PTT buttons ported from the Radio app: BTECH
  BS-22, Inrico B01/B02, PTT-Z01 style buttons, headset buttons, learn mode,
  Bluetooth headset audio routing.
- Per-device client certificate; prompt to trust self-signed servers.
