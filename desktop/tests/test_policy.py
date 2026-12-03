"""Admin policy (desktop equivalent of the Android MDM managed configuration)."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
home = tempfile.mkdtemp()
os.environ["RADIOMESH_PTT_HOME"] = home
os.environ["RADIOMESH_PTT_POLICY"] = os.path.join(home, "policy.json")

from radiomesh_ptt import alerts as A  # noqa: E402
from radiomesh_ptt.config import Config, Server  # noqa: E402

with open(os.environ["RADIOMESH_PTT_POLICY"], "w") as f:
    json.dump({
        "managed_servers": [{"key": "mesh", "name": "Radiomesh", "host": "mumble.radiomesh.me", "password": "pw",
                             "talkgroups": "Local, Radio | All Call", "default_channel": "Local",
                             "auto_connect": True},
                            {"host": "backup.example.com", "port": "64739"}],
        "allow_user_servers": False,
        "defaultUsername": "Dispatch Desk",
        "tx_tones": "false",
        "alert_duration": "10",
        "alert_buttons": [{"label": "Structure fire", "level": "alarm", "target": "All Call"},
                          {"label": "On scene", "level": "text"}],
    }, f)

cfg = Config()
fails = 0


def check(ok, what):
    global fails
    print(("PASS: " if ok else "FAIL: ") + what)
    fails += 0 if ok else 1


srv = cfg.servers()
check(len(srv) == 2 and all(s.managed for s in srv), "two managed servers, user servers hidden")
check(srv[0].talkgroups == ["Local", "Radio", "All Call"], f"talkgroup list parsed: {srv[0].talkgroups}")
check(srv[1].port == 64739 and srv[1].key == "m:backup.example.com:64739", "port + default key")
check(cfg.auto_connect_server().key == "m:mesh", "auto-connect server")
check(cfg.username == "Dispatch Desk" and cfg.is_locked("defaultUsername"), "username set and locked")
check(cfg.get("tx_tones") is False and cfg.get("alert_duration") == 10, "typed values from strings")
cfg.set("tx_tones", True)
check(cfg.get("tx_tones") is False, "locked setting can't be changed")
check(cfg.get("rx_tones") is True and not cfg.is_locked("rx_tones"), "unmanaged setting keeps default")
p = A.load_presets(cfg.policy)
check([(x.label, x.level, x.target, x.confirm) for x in p] ==
      [("Structure fire", "alarm", "All Call", True), ("On scene", "text", "", False)], "alert buttons")
check(not cfg.allow_user_servers(), "allow_user_servers false")
check(cfg.alert_buttons_managed(), "policy buttons are not editable")
check(A.load_presets(cfg.policy, [{"label": "Mine", "text": "x"}])[0].label == "Structure fire",
      "policy buttons win over the user's own list")

# Without a policy: the user's own buttons, and the alarm default
os.remove(os.environ["RADIOMESH_PTT_POLICY"])
cfg.reload_policy()
check(not cfg.alert_buttons_managed() and cfg.user_alert_buttons() is None, "unmanaged: built-in buttons")
check(cfg.get("alert_duration") == 10, "alarm length defaults to 10 s")
check([x.label for x in A.load_presets(cfg.policy, cfg.user_alert_buttons())] ==
      [x.label for x in A.DEFAULT_PRESETS], "defaults when the user hasn't edited")
mine = [A.Preset("Medic", "Need a medic", A.ALARM, "All Call", True), A.Preset("10-4", "Copy", A.TEXT)]
cfg.set_user_alert_buttons(A.presets_to_json(mine))
cfg2 = Config()
got = A.load_presets(cfg2.policy, cfg2.user_alert_buttons())
check(got == mine, f"user buttons saved and reloaded: {got}")
cfg2.set_user_alert_buttons([])
check(A.load_presets(Config().policy, Config().user_alert_buttons()) == [], "empty user list = no buttons")
cfg2.set_user_alert_buttons(None)
check(len(A.load_presets({}, Config().user_alert_buttons())) == 4, "reset to built-in buttons")

# Settings saved by 1.0.26 and older (every default written, alarm 5 s) move to 10 s once
with open(os.path.join(home, "settings.json"), "w") as f:
    json.dump({"defaultUsername": "Old", "alert_duration": 5, "tx_tones": True}, f)
c3 = Config()
check(c3.get("alert_duration") == 10 and c3.settings.get("settings_version") == 2, "old 5 s default migrated")
c3.set("alert_duration", 5)
check(Config().get("alert_duration") == 5, "a 5 s choice made after the update sticks")
print(f"failures: {fails}")
sys.exit(1 if fails else 0)
