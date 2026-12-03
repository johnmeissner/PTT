"""Renders the desktop UI (offscreen) in its main states against a Mumble server, for review.

    QT_QPA_PLATFORM=offscreen MUMBLE_PORT=64738 BOT_CMD="python .github/scripts/mumble_bot.py" \
        python desktop/tests/screenshots.py out_dir
"""
import os
import shlex
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["RADIOMESH_PTT_HOME"] = tempfile.mkdtemp(prefix="ptt-shots-")
os.environ["RADIOMESH_PTT_POLICY"] = os.path.join(os.environ["RADIOMESH_PTT_HOME"], "policy.json")

from PySide6.QtWidgets import QApplication  # noqa: E402

from radiomesh_ptt import compat  # noqa: E402
from radiomesh_ptt.app import AppController  # noqa: E402
from radiomesh_ptt.config import Server  # noqa: E402
from radiomesh_ptt.ui import style as S  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else "shots"
PORT = int(os.environ.get("MUMBLE_PORT", "64738"))
BOT = shlex.split(os.environ.get("BOT_CMD", "python .github/scripts/mumble_bot.py"))
os.makedirs(OUT, exist_ok=True)

app = QApplication(sys.argv)
app.setStyleSheet(S.stylesheet())


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def shot(ctl, name):
    pump(0.4)
    ctl.window.grab().save(os.path.join(OUT, name + ".png"))
    print("saved", name)


from radiomesh_ptt.config import Config  # noqa: E402

cfg0 = Config()
cfg0.set("defaultUsername", "Desk 1")
cfg0.set("ptt_hotkey", "")
cfg0.state["name_confirmed"] = True
cfg0.save_state()
srv = cfg0.save_user_server(Server(key="", name="CI Mumble", host="127.0.0.1", port=PORT))
p = compat.diagnose_certificate("127.0.0.1", PORT, set())
if p:
    cfg0.trust("127.0.0.1", PORT, p.fingerprint)
cfg0.state["last_server"] = srv.key
cfg0.save_state()

ctl = AppController(app)
ctl.window.resize(430, 820)
pump(1)
shot(ctl, "0-offline")
for _ in range(100):
    pump(0.1)
    if ctl.radio.snapshot().state == "online":
        break
s = ctl.radio.snapshot()
loc = next((t for t in s.talkgroups if t.name == "Local"), None)
if loc:
    ctl.radio.select_talkgroup(loc)
pump(1.5)
shot(ctl, "1-online")
ctl.radio.ptt_down()
pump(0.6)
shot(ctl, "2-transmitting")
ctl.radio.ptt_up()
pump(0.5)
talk = subprocess.Popen(BOT + ["talk", "Local", "4"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(150):
    pump(0.1)
    if ctl.radio.snapshot().talker:
        break
pump(0.5)
shot(ctl, "3-receiving")
talk.wait(timeout=60)
pump(1)
shot(ctl, "4-last-talker")
subprocess.run(BOT + ["say", "Local", "alarm", "Structure fire at the depot"], capture_output=True, timeout=60)
pump(1.5)
shot(ctl, "5-alarm")
ctl.radio.dismiss_alert()
subprocess.run(BOT + ["say", "Local", "text", "Radio check"], capture_output=True, timeout=60)
ctl.radio.send_alert("All units return to base", "notice")
pump(1)
ctl.window.tabs.setCurrentIndex(1)
pump(0.5)
shot(ctl, "6-alerts-tab")
ctl.window.resize(900, 560)
ctl.window.tabs.setCurrentIndex(0)
pump(0.5)
shot(ctl, "7-wide")
from radiomesh_ptt.ui.dialogs import SettingsDialog  # noqa: E402

d = SettingsDialog(ctl.window, ctl.cfg, ctl)
d.show()
pump(0.5)
d.grab().save(os.path.join(OUT, "8-settings.png"))
d.close()
from radiomesh_ptt.ui.dialogs import AlertButtonDialog, AlertButtonsDialog  # noqa: E402

d = AlertButtonsDialog(ctl.window, ctl.cfg, lambda: None)
d.show()
pump(0.4)
d.grab().save(os.path.join(OUT, "9-edit-quick-messages.png"))
e = AlertButtonDialog(d, d.presets[0])
e.show()
pump(0.4)
e.grab().save(os.path.join(OUT, "10-edit-one-message.png"))
e.close()
d.close()
ctl.quit()
print("done")
