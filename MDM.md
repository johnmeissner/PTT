# Managed configuration (MDM / Android Enterprise, Windows policy)

Radiomesh PTT comes as two Android apps that install side by side, each with
its own managed configuration, and a Windows app:

| App | ID / install | Name |
|---|---|---|
| Android | `me.radiomesh.ptt.mdm` | PTT (Managed) |
| Android | `me.radiomesh.ptt.user` | PTT (User) |
| Windows | `RadiomeshPTT-Setup-<version>.exe` or portable zip | Radiomesh PTT |

Both Android apps are identical; assign each its own policy (for example the
Managed one locked down, the User one open). The Windows app reads the same
keys from a policy file or the registry (see *Windows* at the end).

The Android apps are configured through Android
[managed configurations](https://developer.android.com/work/managed-configurations).
The schema is published by the app (`res/xml/app_restrictions.xml`), so consoles
such as Google AMAPI, Intune, Workspace ONE or Headwind MDM render a form for it.

Keys are the same as the **Radio** app (`me.radiomesh.mumla[.mdm]`), so an
existing Radio policy works here too (its `pinned_channels` is read as
`talkgroups`; keys this app doesn't use are ignored).

## Servers

| Key | Type | Default | Meaning |
|---|---|---|---|
| `managed_servers` | bundle_array | – | Servers (see below). Shown with a lock; users can't edit or delete them. |
| `allow_user_servers` | bool | `true` | `false`: only managed servers are listed and *Add server* is hidden. |

Each `managed_servers` entry:

| Key | Type | Meaning |
|---|---|---|
| `key` | string | Stable ID. Defaults to `host:port`. The last-used talkgroup is remembered per key. |
| `name` | string | Display name (defaults to host). |
| `host` | string | **Required.** Hostname or IP. |
| `port` | integer | Default `64738`. |
| `username` | string | Empty = the app's user name (`defaultUsername`). |
| `password` | string | Server password. |
| `talkgroups` | string | Channels to list as talkgroups, separated by `;` or new lines, in display order. Names or paths (`Sites/De Pere`). Empty = every channel on the server. |
| `default_channel` | string | Talkgroup joined on first connect, or when the remembered one no longer exists. |
| `auto_connect` | bool | Connect when the app opens. The first entry with it wins. |

After connecting, the app rejoins the talkgroup the user last picked on that
server; otherwise `default_channel`; otherwise, if `talkgroups` is set and the
user isn't in one of them, the first one.

Policy changes apply immediately: if the connected server's host, port,
username or password changes, the app reconnects; if the server is removed, it
disconnects.

## Settings

Only keys present in the policy are applied. With `lock_managed_settings`
(default `true`) they're greyed out in Settings.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `lock_managed_settings` | bool | `true` | Grey out settings set by policy. |
| `hide_settings` | bool | `false` | Remove the Settings button. |
| `defaultUsername` | string | `Radio-NNNN` | Name others see. Empty = user chooses. |
| `auto_connect_last` | bool | `true` | Reconnect to the last server at start (when no server has `auto_connect`). |
| `autoReconnect` | bool | `true` | Reconnect after connection loss. |
| `stay_awake` | bool | `false` | Keep the screen on while connected. |
| `start_on_boot` | bool | `false` | Open the app after boot / app update (see below). |
| `keepalive_screen_off` | integer | `15` | While the screen is off, ping the server over TCP only, every this many seconds (instead of TCP + UDP every 5 s), so the phone's radio can rest between pings. Voice is carried over TCP until the user next talks. `0` = always 5 s TCP + UDP. Keep it under half the Mumble server's `timeout` (default 30 s); for 30 s or 60 s, raise the server timeout to 60 / 120. |
| `forceTcp` | bool | `false` | Voice over TCP instead of UDP. |
| `togglePtt` | bool | `false` | Press to start, press again to stop. |
| `talkKey` | integer | `-1` | Hardware PTT [keycode](https://developer.android.com/reference/android/view/KeyEvent) (vendor keys allowed, e.g. Samsung XCover key `1015`), `-1` = none. Key events only reach the app while it's on screen; see *Samsung XCover key* below for background use. |
| `tx_tones` | bool | `true` | Talk-permit / end-of-transmission tones. |
| `rx_tones` | bool | `true` | Tones when someone starts and finishes talking. |
| `ptt_vibrate` | bool | `true` | Haptic feedback on the on-screen PTT button. |
| `tx_timeout` | integer | `0` | Maximum transmission length in seconds, `0` = none. |
| `half_duplex` | bool | `false` | Mute playback while transmitting. |
| `input_bitrate` | integer | `40000` | Opus bitrate, 8000–96000. |
| `audio_per_packet` | choice | `2` | `1`, `2`, `4`, `6` = 10/20/40/60 ms. |
| `preprocessor_enabled` | bool | `true` | Noise suppression / AGC. |
| `inputVolume` | integer | `100` | Microphone volume %, 0–200. |

### Alerts and messages

The **Alerts** tab (next to **Radio**) has preset message buttons, a custom
message box and the recent message history. The red button on the Radio tab
(hold it) sends the emergency alarm without opening the tab. Every message has
a type:

| Type | On the other phones |
|---|---|
| `alarm` | Siren on the alarm volume (sounds in silent/vibrate mode), vibration, a flashing red banner that stays until dismissed, a high-priority notification, and the screen wakes. |
| `notice` | One chime, a short buzz, an amber banner and a notification. |
| `text` | Silent: only listed in the history (the Alerts tab shows an unread count). |

Messages are ordinary Mumble channel text messages, so desktop Mumble clients
show them (as "🚨 ALERT: …" / "📢 NOTICE: …"), and the mesh's linked-room text
bridge carries them between nodes. A hidden marker carries the type, the real
sender and an id (so a relayed copy is ignored). A dispatcher on a desktop
client can raise an alarm by typing a message starting with `🚨 ALERT:`, or a
notice with `📢 NOTICE:`; alerts from Radiomesh PTT 1.0.16 (`[ptt-alert]`) are
still recognised. Each phone can send one alarm every 5 seconds.

**Preset buttons — `alert_buttons`** (bundle array). If the policy sets it,
even to an empty list, it replaces the built-in buttons (Emergency, Need
backup, Return to base, All clear) and users can't change them. If it isn't
set, users can edit the buttons themselves (Alerts tab → **Edit**, long-press
on Android, right-click on Windows); setting it later overrides their edits.

| Key | Type | Meaning |
|---|---|---|
| `label` | string | Button text. Defaults to `text`. |
| `text` | string | Message sent. Defaults to `label`. |
| `level` | choice | `alarm`, `notice` (default) or `text`. |
| `target` | string | Empty = the talkgroup the user is on; `all` = every channel on the server (that node only: the mesh bridge relays linked rooms, not the server root); or a channel name/path, e.g. `All Call`. |
| `confirm` | bool | Ask before sending. Default: on for alarms, off otherwise. |

Custom messages always go to the talkgroup the user is on.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `alerts_tab` | bool | `true` | Show the Alerts tab. Incoming messages still sound and show a banner without it. |
| `alert_free_text` | bool | `true` | Show the custom message box. |
| `alert_free_text_level` | choice | `choose` | `choose` (user picks Alarm / Notice / Text), or always `alarm`, `notice` or `text`. |
| `alert_enabled` | bool | `true` | Show the hold-to-alert button on the Radio tab. |
| `alert_sound` | bool | `true` | Play the alarm/chime for incoming alerts and notices. |
| `alert_vibrate` | bool | `true` | Vibrate for incoming alerts and notices. |
| `emergency_key_hold` | integer | `2` | Hold the emergency key this many seconds to send an emergency alarm (0 = off). A shorter press does nothing. |
| `emergency_key` | integer | `1079` | Key code of the emergency key: Samsung XCover Top key by default, `-1` = none. Ignored if it is also the `talkKey`. |
| `emergency_key_text` | string | *(empty)* | Message the emergency key sends; empty = "Emergency — need immediate assistance". |
| `emergency_key_target` | choice | `current` | `current` (talkgroup the user is on) or `all` (every channel on the server). |
| `alert_duration` | integer | `10` | Alarm length in seconds (1–120). The banner stays until dismissed. |

### Bluetooth speaker mics and PTT buttons

Ported from the Radio app; same keys and the same device support.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `ble_ptt_enabled` | bool | `false` | Use a Zello-compatible speaker mic / PTT button. |
| `ble_ptt_device_name` | string | `BS-22;B01;B02PTT;PTT-` | Device-name substrings to connect to. |
| `ble_ptt_characteristic` | string | – | Learned PTT characteristic UUID. Empty = built-in profiles. |
| `ble_ptt_press_value` | string | – | Learned hex value on press (trailing `*` = prefix match). |
| `ble_ptt_release_value` | string | – | Learned hex value on release. Empty = each press toggles. |
| `bt_auto_sco` | bool | `false` | Route audio through the paired speaker mic (pair it with *Phone calls* on). |
| `bt_sco_on_demand` | bool | `false` | With `bt_auto_sco`: open the headset link only while someone talks. |
| `bt_media_button_ptt` | bool | `false` | Headset play/pause/call button is PTT, also with the screen off. |
| `bt_media_button_mode` | choice | `toggle` | `toggle` or `hold`. |

Built-in profiles (no learning needed):

| Path | Protocol | Devices |
|---|---|---|
| BLE GAIA char `00001102-d102-11e1-9b23-00025b00a5a5` | `100a01011010` down / `100a01011011` up | **BTECH BS-22** |
| BLE char `894c8042-e841-461c-a5c9-5a73d25db08e` | `01` / `00` | Inrico B02/BT02 |
| BLE char `FFE1` | `01` / `00` | PTT-Z01, Pryme BT-PTT-Z, HM-10 style |
| BLE or classic SPP | ASCII `+PTT=P` / `+PTT=R` | Inrico |
| HFP vendor event | `+XEVENT: TALK,1` / `TALK,0` | Inrico |

BLE devices need no pairing (Android 12+ asks for *Nearby devices*). For the
mic's speaker and microphone, pair it in Android Bluetooth settings with *Phone
calls* allowed and turn on `bt_auto_sco`. Device-owner MDMs can pre-grant
`RECORD_AUDIO`, `BLUETOOTH_CONNECT`, `BLUETOOTH_SCAN` and `POST_NOTIFICATIONS`.

## Starting at boot

With `start_on_boot` and a server with `auto_connect`, a phone comes back on
the air after a reboot or an MDM-pushed update without anyone touching it.
Android 10+ only lets an app open itself from the background if it has
**Display over other apps** (`SYSTEM_ALERT_WINDOW`, grantable by most
device-owner MDMs, or use the MDM's kiosk/"launch on boot"). Without it a
"tap to start" notification is shown.

## Example (AMAPI managed configuration JSON)

```json
{
  "managed_servers": [
    {
      "key": "radiomesh",
      "name": "Radiomesh",
      "host": "mumble.radiomesh.me",
      "password": "s3cret",
      "talkgroups": "Local;Radio;Trunk;All Call;Crivitz;De Pere",
      "default_channel": "Local",
      "auto_connect": true
    }
  ],
  "allow_user_servers": false,
  "start_on_boot": true,
  "stay_awake": true,
  "ble_ptt_enabled": true,
  "bt_auto_sco": true,
  "alert_buttons": [
    { "label": "Emergency", "text": "Emergency - need immediate assistance", "level": "alarm" },
    { "label": "Structure fire", "text": "Structure fire reported", "level": "alarm", "target": "All Call" },
    { "label": "Return to base", "level": "notice" },
    { "label": "On scene", "text": "On scene", "level": "text" }
  ],
  "alert_free_text_level": "choose"
}
```

The BS-22 is recognised by its built-in profile; pair it once in Android
Bluetooth settings (with *Phone calls*) so its speaker and mic are used.

## Testing without an MDM

Install Google's [Test DPC](https://github.com/googlesamples/android-testdpc),
make it device or profile owner, then *Manage app restrictions* →
`me.radiomesh.ptt.mdm`.


## Windows

The Windows app takes the same keys (servers, alert buttons and settings) from

* `%ProgramData%\Radiomesh PTT\policy.json` — a JSON document like the example
  above (deploy with Intune, GPO or SCCM; users can't write to it), and/or
* the registry key `HKLM\SOFTWARE\Policies\Radiomesh\PTT`: one value per key
  (`REG_SZ` or `REG_DWORD`; lists such as `managed_servers` as JSON text), or a
  `REG_SZ` value named `Policy` holding the whole JSON document. Registry values
  win over the file.

The policy is re-read every 30 seconds; changes to the connected server
reconnect, a removed server disconnects. Locked settings are greyed out.

Windows-only settings (policy keys too):

| Key | Type | Default | Meaning |
|---|---|---|---|
| `ptt_hotkey` | string | – | Global hold-to-talk key, also in the background: `f8`…`f24`, `pause`, `scroll_lock`, `insert`, `ctrl_r`, `alt_r`, `shift_r`, `caps_lock`, `menu`, a single character, or `mouse_x1` / `mouse_x2` (mouse side buttons). |
| `space_ptt` | bool | `true` | Hold Space in the window to talk. |
| `start_on_boot` | bool | `false` | Start (minimised to the tray) when the user signs in. |
| `minimize_to_tray` | bool | `true` | Closing the window keeps the radio connected. |
| `input_device`, `output_device` | string | system default | Audio device names. |
| `output_volume` | integer | `100` | Speaker volume %, 0–200. |

`ble_ptt_enabled` / `ble_ptt_device_name` work as on Android (BS-22, Inrico,
PTT-Z01 over Bluetooth LE). The mic's speaker and microphone are used through
Windows' own Bluetooth audio: pair it and pick it as the audio devices.

Silent install for all users: `RadiomeshPTT-Setup-<version>.exe /VERYSILENT /ALLUSERS`
(add `/TASKS="startup"` to start it at sign-in). Example `policy.json`:

```json
{
  "managed_servers": [
    { "key": "radiomesh", "name": "Radiomesh", "host": "mumble.radiomesh.me", "password": "s3cret",
      "talkgroups": "Local;Radio;Trunk;All Call;Crivitz;De Pere", "default_channel": "Local",
      "auto_connect": true }
  ],
  "allow_user_servers": false,
  "defaultUsername": "Dispatch",
  "ptt_hotkey": "f8",
  "start_on_boot": true
}
```

## Samsung XCover key

The XCover (side PTT) key reports key code **1015**. Setting `talkKey` to 1015
makes it work while the app is on screen. To use it with the screen off or the
app in the background, map the key to the app:

- **On the phone:** Settings → Advanced features → XCover key → turn on
  *Control XCover key with app* and pick **PTT (Managed)** / **PTT (User)**.
  The app then receives Samsung's `HARD_KEY_REPORT` broadcast for the key
  (1015 always means PTT).
- **Top key = emergency:** also map the **Top key** to the app the same way.
  Holding it for 2 s (`emergency_key_hold`) sends an emergency alarm (siren on
  the other radios), with the screen off too; the phone vibrates/chimes to
  confirm, or plays the "denied" tone if it couldn't send (offline, or another
  alarm in the last 5 s). Set `talkKey` to 1079 instead to make it a PTT key.
- **With Knox Service Plugin (managed key mapping):** set the package name to
  `me.radiomesh.ptt.mdm`, *Use Samsung Intent* = true, or custom intents
  `me.radiomesh.ptt.action.PTT_PRESS` / `me.radiomesh.ptt.action.PTT_RELEASE`.

