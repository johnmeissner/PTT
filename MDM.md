# Managed configuration (MDM / Android Enterprise)

Radiomesh PTT (`me.radiomesh.ptt.mdm`) is configured through Android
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
| `forceTcp` | bool | `false` | Voice over TCP instead of UDP. |
| `togglePtt` | bool | `false` | Press to start, press again to stop. |
| `talkKey` | integer | `-1` | Hardware PTT [keycode](https://developer.android.com/reference/android/view/KeyEvent), `-1` = none. |
| `tx_tones` | bool | `true` | Talk-permit / end-of-transmission tones. |
| `rx_tones` | bool | `true` | Tones when someone starts and finishes talking. |
| `ptt_vibrate` | bool | `true` | Haptic feedback on the on-screen PTT button. |
| `tx_timeout` | integer | `0` | Maximum transmission length in seconds, `0` = none. |
| `half_duplex` | bool | `false` | Mute playback while transmitting. |
| `input_bitrate` | integer | `40000` | Opus bitrate, 8000–96000. |
| `audio_per_packet` | choice | `2` | `1`, `2`, `4`, `6` = 10/20/40/60 ms. |
| `preprocessor_enabled` | bool | `true` | Noise suppression / AGC. |
| `inputVolume` | integer | `100` | Microphone volume %, 0–200. |

### Alerts

Holding the alert button sends an alert to everyone in the current talkgroup:
their phones play an alarm (on the alarm volume), vibrate, show a flashing
banner with who sent it, and post a high-priority notification. The banner
stays until dismissed.

An alert is a channel text message, `🚨 ALERT from <name> [ptt-alert]`, so it
also shows as text in desktop Mumble clients and is carried between nodes by
the mesh's linked-room text bridge. Any message containing `[ptt-alert]` sets
off the alarm, so a dispatcher on a desktop client can raise one by typing it.
Alerts are limited to one every 5 seconds per phone.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `alert_enabled` | bool | `true` | Show the alert button. Incoming alerts always work. |
| `alert_sound` | bool | `true` | Play the alarm for incoming alerts. |
| `alert_vibrate` | bool | `true` | Vibrate for incoming alerts. |
| `alert_duration` | integer | `5` | Alarm length in seconds (1–120). |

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
  "bt_auto_sco": true
}
```

The BS-22 is recognised by its built-in profile; pair it once in Android
Bluetooth settings (with *Phone calls*) so its speaker and mic are used.

## Testing without an MDM

Install Google's [Test DPC](https://github.com/googlesamples/android-testdpc),
make it device or profile owner, then *Manage app restrictions* →
`me.radiomesh.ptt.mdm`.
