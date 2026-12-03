"""End-to-end test of the desktop radio client against a real Mumble server (no GUI, no audio
devices needed). Uses .github/scripts/mumble_bot.py as the other side.

    MUMBLE_PORT=64738 BOT_CMD="python .github/scripts/mumble_bot.py" python desktop/tests/e2e_test.py
"""
import os
import shlex
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["RADIOMESH_PTT_HOME"] = tempfile.mkdtemp(prefix="ptt-e2e-")
os.environ["RADIOMESH_PTT_POLICY"] = os.path.join(os.environ["RADIOMESH_PTT_HOME"], "policy.json")

from radiomesh_ptt import alerts as A  # noqa: E402
from radiomesh_ptt.audio import AudioEngine  # noqa: E402
from radiomesh_ptt.client import ONLINE, OFFLINE, RadioClient  # noqa: E402
from radiomesh_ptt.config import Config, Server  # noqa: E402

PORT = int(os.environ.get("MUMBLE_PORT", "64738"))
HOST = os.environ.get("MUMBLE_HOST", "127.0.0.1")
BOT = shlex.split(os.environ.get("BOT_CMD", "python .github/scripts/mumble_bot.py"))
fails = []


def check(ok, what):
    print(("PASS: " if ok else "FAIL: ") + what, flush=True)
    if not ok:
        fails.append(what)


def wait(pred, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.1)
    return False


def bot(*args, background=False):
    p = subprocess.Popen(BOT + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if background:
        return p
    out = p.communicate(timeout=60)[0]
    return out


def main():
    cfg = Config()
    cfg.set("defaultUsername", "Desk 1")
    audio = AudioEngine()
    audio.test_tone = True
    audio.start()
    print("audio:", audio.error or "devices ok", flush=True)
    radio = RadioClient(cfg, audio)
    srv = cfg.save_user_server(Server(key="", name="CI Mumble", host=HOST, port=PORT))

    # 1. connect; the CI server's self-signed certificate must trigger the trust prompt
    radio.connect(srv)
    problem = None
    end = time.time() + 20
    while time.time() < end and problem is None and radio.snapshot_state() != ONLINE:
        try:
            kind, arg = radio.events.get(timeout=0.2)
            if kind == "untrusted":
                problem = arg
        except Exception:
            pass
    check(problem is not None, "untrusted self-signed certificate reported")
    if problem is not None:
        print("   fingerprint", problem.fingerprint[:16], "reason:", problem.reason)
        radio.trust_and_connect(problem)
    check(wait(lambda: radio.snapshot_state() == ONLINE, 20), "connected after trusting")
    s = radio.snapshot()
    names = [t.name for t in s.talkgroups]
    print("   talkgroups:", names, "current:", s.current and s.current.name)
    for tg in ("Local", "Radio", "Trunk"):
        check(tg in names, f"talkgroup {tg} listed")

    # 2. join Local
    local = next(t for t in s.talkgroups if t.name == "Local")
    radio.select_talkgroup(local)
    check(wait(lambda: (radio.snapshot().current or local).name == "Local" and radio.snapshot().current is not None
               and radio.snapshot().current.name == "Local"), "joined Local")

    # 3. transmit: a monitor bot must hear us
    mon = bot("listen", "Local", "9", background=True)
    time.sleep(4)
    radio.ptt_down()
    check(radio.snapshot().talking_self, "PTT down -> transmitting")
    time.sleep(2.5)
    radio.ptt_up()
    check(not radio.snapshot().talking_self, "PTT up -> stopped")
    out = mon.communicate(timeout=30)[0]
    print("   monitor:", [line for line in out.splitlines() if line.startswith("heard")])
    check("Desk 1" in out and "heard" in out, "server delivered our voice to another client")

    # 4. send a notice and a custom text message; the monitor must receive them in app format
    mon = bot("listen", "Local", "8", background=True)
    time.sleep(3)
    r1 = radio.send_alert("All units return to base", A.NOTICE)
    time.sleep(1.2)
    r2 = radio.send_alert("Gate code 4471", A.TEXT)
    check(r1 == "sent" and r2 == "sent", f"sent notice + text ({r1}, {r2})")
    out = mon.communicate(timeout=30)[0]
    check("rmptt:notice:v1;from=Desk%201" in out and "All units return to base" in out, "notice received by monitor")
    check("rmptt:text:v1;from=Desk%201" in out and "Gate code 4471" in out, "text received by monitor")

    # 5. receive an alarm, a legacy (1.0.16) alert and a plain message
    print(bot("say", "Local", "alarm", "Structure fire at the depot").strip())
    check(wait(lambda: radio.snapshot().alert is not None and radio.snapshot().alert.level == A.ALARM, 8),
          "incoming alarm raised")
    a = radio.snapshot().alert
    check(a is not None and a.sender == "Dispatch" and "Structure fire" in a.text, "alarm shows sender and text")
    check(audio.siren_on, "siren running")
    radio.dismiss_alert()
    check(radio.snapshot().alert is None and not audio.siren_on, "dismissed")
    print(bot("alert", "Local").strip())
    check(wait(lambda: radio.snapshot().alert is not None, 8), "1.0.16 alert still recognised")
    radio.dismiss_alert()
    print(bot("say", "Local", "text", "Radio check").strip())
    check(wait(lambda: any(e.text == "Radio check" for e in radio.snapshot().history), 8), "plain message in history")
    check(radio.snapshot().alert is None, "plain message raised no banner")

    # 6. someone talks: current talker, then last talker
    talk = bot("talk", "Local", "4", background=True)
    seen = wait(lambda: radio.snapshot().talker == "Dispatch", 15)
    check(seen, "current talker shows Dispatch")
    print("   ", radio.debug_state())
    print("   talker bot:", talk.communicate(timeout=60)[0].strip().replace("\n", " | ")[-400:])
    check(wait(lambda: radio.snapshot().talker is None and radio.snapshot().last_talker == "Dispatch", 5),
          "last talker shows Dispatch")

    # 7. disconnect
    radio.disconnect()
    check(wait(lambda: radio.snapshot_state() == OFFLINE, 5), "disconnected")
    radio.shutdown()
    audio.stop()
    print(f"failures: {len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
