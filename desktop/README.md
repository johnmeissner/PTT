# Radiomesh PTT for Windows

The desktop version of the Radiomesh PTT radio: talkgroup list, talker display
(current and last talker), big PTT button, Radio/Alerts tabs with preset and
custom messages, alarms and notices — interoperable with the Android apps.

* **Talk:** hold the on-screen button, hold **Space** in the window, a global
  hold-to-talk key (works in the background, e.g. F8 or a mouse side button), or
  a Bluetooth LE speaker mic (BTECH BS-22, Inrico, PTT-Z01).
* **Runs in the tray:** closing the window keeps the radio connected; the tray
  icon turns red while you transmit and green while receiving.
* **Quick messages:** without a policy, click **Edit** on the Alerts tab (or
  right-click a button) to add, change, reorder or delete them.
* **Policy:** an administrator can push servers, alert buttons and settings with
  `%ProgramData%\Radiomesh PTT\policy.json` or the registry — same keys as the
  Android MDM configuration. See [../MDM.md](../MDM.md#windows).
* **Certificates:** publicly trusted server certificates (e.g. Let's Encrypt)
  are verified; for a self-signed server you're shown its fingerprint and can
  trust it (pinned from then on).

## Run from source

```
cd desktop
pip install -r requirements.txt      # Python 3.12; Windows also needs opus.dll next to the program
python -m radiomesh_ptt
```

## Tests

```
python tests/test_policy.py
MUMBLE_PORT=64738 BOT_CMD="python ../.github/scripts/mumble_bot.py" python tests/e2e_test.py
```

`e2e_test.py` connects to a real Mumble server (CI runs one), trusts its
certificate, joins a talkgroup, transmits, sends and receives alerts and checks
the talker display. `screenshots.py` renders the UI in each state.

## Build (CI does this)

`packaging/`: PyInstaller spec, icon and version scripts, Inno Setup installer.
