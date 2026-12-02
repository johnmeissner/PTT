#!/usr/bin/env python3
"""CI helper: a Mumble client that creates talkgroups and talks into one.

  mumble_bot.py setup              -> as SuperUser, create channels Local, Radio, Trunk
  mumble_bot.py talk <channel> <s> -> as "Dispatch", join <channel>, send <s> seconds of tone
"""
import math
import os
import struct
import sys
import time

import pymumble_py3 as pymumble

HOST = os.environ.get("MUMBLE_HOST", "127.0.0.1")
PORT = int(os.environ.get("MUMBLE_PORT", "64738"))
CHANNELS = ["Local", "Radio", "Trunk"]


def connect(user, password=""):
    m = pymumble.Mumble(HOST, user, port=PORT, password=password, reconnect=False)
    m.set_receive_sound(False)
    m.start()
    m.is_ready()
    return m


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


def talk(channel, seconds):
    m = connect("Dispatch")
    m.channels.find_by_name(channel).move_in()
    time.sleep(1.5)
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


if __name__ == "__main__":
    if sys.argv[1] == "setup":
        setup()
    else:
        talk(sys.argv[2], float(sys.argv[3]))
