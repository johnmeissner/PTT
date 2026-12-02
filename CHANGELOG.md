# Changelog

Each GitHub release lists the commits it contains. This file summarises
notable changes by version line.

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
