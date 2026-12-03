#!/usr/bin/env python3
"""CI helper: a Mumble client that creates talkgroups and talks into one.

  mumble_bot.py setup              -> as SuperUser, create channels Local, Radio, Trunk
  mumble_bot.py talk <channel> <s> -> as "Dispatch", join <channel>, send <s> seconds of tone
  mumble_bot.py listen <channel> <s> -> as "Monitor", join <channel>, report who it heard + texts
  mumble_bot.py alert <channel>    -> as "Dispatch", send a 1.0.16-style alert to <channel>
  mumble_bot.py say <channel> <alarm|notice|text> <message> -> as "Dispatch", send in the app's format
"""
import math
import os
import struct
import sys
import time

import pymumble_py3 as pymumble
from pymumble_py3.constants import PYMUMBLE_CLBK_SOUNDRECEIVED, PYMUMBLE_CLBK_TEXTMESSAGERECEIVED

HOST = os.environ.get("MUMBLE_HOST", "127.0.0.1")
PORT = int(os.environ.get("MUMBLE_PORT", "64738"))  # read at import
CHANNELS = ["Local", "Radio", "Trunk"]


def connect(user, password="", debug=False):
    # Retry: right after a bot with the same name left, the server may still hold its session
    # ("username already in use") for a moment.
    from pymumble_py3.constants import PYMUMBLE_CONN_STATE_CONNECTED
    for attempt in range(8):
        m = pymumble.Mumble(HOST, user, port=PORT, password=password, reconnect=False, debug=debug)
        m.set_receive_sound(False)
        m.start()
        m.is_ready()
        if m.connected == PYMUMBLE_CONN_STATE_CONNECTED:
            return m
        print(f"connect as {user} failed (attempt {attempt + 1}); retrying", flush=True)
        time.sleep(2)
    raise SystemExit(f"could not connect as {user}")


def setup():
    m = connect("SuperUser", os.environ["MUMBLE_SUPERUSER_PASSWORD"])
    for name in CHANNELS:
        try:
            m.channels.find_by_name(name)
            print("exists:", name)
        except Exception:
            m.channels.new_channel(0, name, temporary=False)
            print("created:", name)
            time.sleep(0.5)
    time.sleep(2)
    print("channels:", sorted(c["name"] for c in m.channels.values()))
    m.stop()


def describe(m):
    me = m.users.myself
    ch = m.channels[me["channel_id"]]["name"] if "channel_id" in me else "root"
    flags = {k: me.get(k) for k in ("mute", "deaf", "suppress", "self_mute", "self_deaf") if k in me}
    print("raw user state:", {k: v for k, v in me.items() if k not in ("texture", "comment")}, flush=True)
    print("me:", me["name"], "in", ch, flags, "codec opus:", getattr(m.sound_output, "encoder", None) is not None,
          flush=True)


def listen(channel, seconds):
    m = connect("Monitor")
    m.set_receive_sound(True)
    heard = {}

    def on_sound(user, chunk):
        heard[user["name"]] = heard.get(user["name"], 0) + 1

    m.callbacks.set_callback(PYMUMBLE_CLBK_SOUNDRECEIVED, on_sound)
    texts = []
    m.callbacks.set_callback(PYMUMBLE_CLBK_TEXTMESSAGERECEIVED, lambda msg: texts.append(msg.message))
    m.channels.find_by_name(channel).move_in()
    time.sleep(1.0)
    describe(m)
    time.sleep(seconds)
    print("heard:", heard, flush=True)
    print("texts:", texts, flush=True)
    m.stop()


def talk(channel, seconds):
    m = connect("Dispatch", debug=os.environ.get("BOT_DEBUG") == "1")
    m.channels.find_by_name(channel).move_in()
    time.sleep(1.5)
    # pymumble's encoder otherwise runs at Opus' maximum (~1.3 kB per 20 ms), which the server
    # drops as over its bandwidth limit.
    m.set_bandwidth(40000)
    m.sound_output.encoder.bitrate = 24000
    describe(m)
    rate = 48000
    frames = []
    for i in range(int(rate * seconds)):
        v = int(8000 * math.sin(2 * math.pi * 440 * i / rate))
        frames.append(struct.pack("<h", v))
    pcm = b"".join(frames)
    chunk = rate * 2 // 50  # 20 ms
    for off in range(0, len(pcm), chunk):
        m.sound_output.add_sound(pcm[off:off + chunk])
    while m.sound_output.get_buffer_size() > 0:
        time.sleep(0.05)
    time.sleep(1.0)
    print("talked", seconds, "s in", channel)
    m.stop()


def say(channel, level, text):
    """Same wire format as AlertMessage.format() in the app."""
    import html as _html
    import secrets
    marker = "<!--rmptt:%s:v1;from=Dispatch;id=%s-->" % (level, secrets.token_hex(4))
    esc = _html.escape(text)
    if level == "alarm":
        body = marker + '<b><span style="color:#e53935">\U0001F6A8 ALERT:</span> ' + esc + "</b>"
    elif level == "notice":
        body = marker + '<b><span style="color:#ff8f00">\U0001F4E2 NOTICE:</span></b> ' + esc
    else:
        body = marker + esc
    m = connect("Dispatch")
    ch = m.channels.find_by_name(channel)
    ch.move_in()
    time.sleep(1.0)
    ch.send_text_message(body)
    time.sleep(1.0)
    print("said", level, repr(text), "in", channel)
    m.stop()


def alert(channel):
    m = connect("Dispatch")
    ch = m.channels.find_by_name(channel)
    ch.move_in()
    time.sleep(1.0)
    ch.send_text_message("\U0001F6A8 ALERT from Dispatch [ptt-alert]")
    time.sleep(1.0)
    print("alert sent to", channel)
    m.stop()


if __name__ == "__main__":
    if sys.argv[1] == "setup":
        setup()
    elif sys.argv[1] == "alert":
        alert(sys.argv[2])
    elif sys.argv[1] == "say":
        say(sys.argv[2], sys.argv[3], sys.argv[4])
    elif sys.argv[1] == "listen":
        listen(sys.argv[2], float(sys.argv[3]))
    else:
        talk(sys.argv[2], float(sys.argv[3]))
