"""The radio: a Mumble session (pymumble) that is always push-to-talk, plus what a PTT screen
needs — talkgroups, who is talking now and who talked last, alerts and messages.

The UI polls :meth:`RadioClient.snapshot` and drains :attr:`RadioClient.events`; all pymumble
work happens on the supervisor thread or pymumble's own thread.
"""
from __future__ import annotations

import queue
import re
import threading
import time
from dataclasses import dataclass, field

from . import compat  # noqa: F401  (must precede pymumble)
from . import alerts as A
from .audio import AudioEngine
from .certs import client_certificate
from .config import Config, Server

import pymumble_py3 as pymumble
from pymumble_py3 import messages as pm_messages
from pymumble_py3 import mumble_pb2
from pymumble_py3.constants import (PYMUMBLE_CLBK_SOUNDRECEIVED, PYMUMBLE_CLBK_TEXTMESSAGERECEIVED,
                                    PYMUMBLE_CONN_STATE_CONNECTED, PYMUMBLE_CONN_STATE_FAILED,
                                    PYMUMBLE_MSG_TYPES_TEXTMESSAGE)
from pymumble_py3.errors import ConnectionRejectedError

OFFLINE, CONNECTING, ONLINE, RECONNECTING = "offline", "connecting", "online", "reconnecting"
TALK_HANG = 0.35          # s without voice packets before a talker counts as finished
RECONNECT_DELAYS = (5, 10, 20, 40, 60)  # s; servers auto-ban IPs that fail too often
CONNECT_TIMEOUT = 20.0
BITRATE = 40000
HISTORY_MAX = 100
_TREE_TEXT = "rmptt_tree_text"


class _Mumble(pymumble.Mumble):
    """pymumble with the server's reject reason captured, and tree text messages."""

    reject_reason: str | None = None

    def run(self):
        try:
            super().run()
        except ConnectionRejectedError as e:
            # pymumble uses this for both a real Reject (wrong password, name taken, …) and
            # "couldn't connect"; only the former is the server's reason.
            if "Connection error with the Mumble" not in str(e):
                self.reject_reason = str(e)
        except Exception as e:  # pragma: no cover - keep the thread from printing a traceback
            self.reject_reason = str(e)

    def treat_command(self, cmd):
        if cmd.cmd == _TREE_TEXT:
            tm = mumble_pb2.TextMessage()
            tm.tree_id.append(cmd.parameters["channel_id"])
            tm.message = cmd.parameters["message"]
            self.send_message(PYMUMBLE_MSG_TYPES_TEXTMESSAGE, tm)
            cmd.response = True
            self.commands.answer(cmd)
            return
        super().treat_command(cmd)


class _TreeText(pm_messages.Cmd):
    def __init__(self, channel_id, message):
        super().__init__()
        self.cmd = _TREE_TEXT
        self.parameters = {"channel_id": channel_id, "message": message}


def norm(s) -> str:
    """Channel names compare ignoring case, extra/odd whitespace and surrounding quotes."""
    t = (s or "").replace(" ", " ").replace("​", "").replace("﻿", "").strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        t = t[1:-1].strip()
    return re.sub(r"\s+", " ", t).lower()


@dataclass
class Talkgroup:
    id: int
    name: str
    path: str
    depth: int = 0


@dataclass
class Snapshot:
    state: str = OFFLINE
    server: Server | None = None
    error: str = ""
    talkgroups: list = field(default_factory=list)
    current: Talkgroup | None = None
    talking_self: bool = False
    talker: str | None = None
    talkers: int = 0
    last_talker: str | None = None
    last_talker_time: float = 0.0
    alert: A.Entry | None = None
    history: list = field(default_factory=list)
    unread: int = 0
    cert_problem: object = None


class RadioClient:
    def __init__(self, config: Config, audio: AudioEngine):
        self.cfg = config
        self.audio = audio
        self.audio.on_mic_frame = self._on_mic_frame
        self.events: queue.Queue = queue.Queue()
        self._lock = threading.RLock()
        self._m: _Mumble | None = None
        self._server: Server | None = None
        self._want_connected = False
        self._state = OFFLINE
        self._error = ""
        self._cert_problem = None
        self._next_try = 0.0
        self._failures = 0
        self._started_at = 0.0
        self._connected_once = False
        self._joined_initial = False
        self._talking = False
        self._tx_started = 0.0
        self._rx: dict = {}            # session -> [name, last packet time]
        self._last_talker = None
        self._last_talker_time = 0.0
        self._history: list = []
        self._seen_ids: dict = {}
        self._unread = 0
        self.rx_packets = 0           # diagnostics
        self._alert: A.Entry | None = None
        self._last_sent = 0.0
        self._last_alarm_sent = 0.0
        self._reported_missing = None
        self._cmd: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._supervise, name="radio", daemon=True)
        self._thread.start()

    # ================================================================= public API (any thread)
    def connect(self, server: Server):
        self._cmd.put(("connect", server))

    def disconnect(self):
        self._cmd.put(("disconnect", None))

    def reconnect_now(self):
        self._cmd.put(("retry", None))

    def trust_and_connect(self, problem):
        self.cfg.trust(problem.host, problem.port, problem.fingerprint)
        with self._lock:
            self._cert_problem = None
        self._cmd.put(("retry", None))

    def shutdown(self):
        self._cmd.put(("quit", None))
        self._thread.join(timeout=3)

    def select_talkgroup(self, tg: Talkgroup):
        self._cmd.put(("join", tg))

    def ptt_down(self):
        if self.snapshot_state() != ONLINE:
            self.audio.play("denied")
            return
        if self.cfg.get("togglePtt"):
            self._set_talking(not self._talking)
        elif not self._talking:
            self._set_talking(True)

    def ptt_up(self):
        if not self.cfg.get("togglePtt") and self._talking:
            self._set_talking(False)

    def ptt_toggle(self):
        if self.snapshot_state() == ONLINE:
            self._set_talking(not self._talking)

    def dismiss_alert(self):
        with self._lock:
            self._alert = None
        self.audio.stop_siren()

    def mark_read(self):
        with self._lock:
            self._unread = 0

    def send_alert(self, text: str, level: str, target: str = A.TARGET_CURRENT) -> str:
        """Returns "sent", "offline", "too_soon", "no_target", "empty" or "failed"."""
        text = (text or "").strip()
        if not text:
            return "empty"
        with self._lock:
            m = self._m
            if self._state != ONLINE or m is None:
                return "offline"
            now = time.time()
            if now - self._last_sent < 1.0 or (level == A.ALARM and now - self._last_alarm_sent < 5.0):
                return "too_soon"
            try:
                current = m.users.myself["channel_id"]
            except Exception:
                return "offline"
            tree = False
            if target.lower() == A.TARGET_ALL:
                cid, tree = 0, True
            elif target:
                ch = self._find_channel(m, target)
                if ch is None:
                    return "no_target"
                cid = ch
            else:
                cid = current
            msg_id = A.new_id()
            body = A.format_message(level, text, self.cfg.username, msg_id)
            try:
                if tree:
                    m.execute_command(_TreeText(cid, body), blocking=False)
                else:
                    m.channels[cid].send_text_message(body)
            except Exception as e:
                print("[radio] send failed:", e)
                return "failed"
            self._last_sent = now
            if level == A.ALARM:
                self._last_alarm_sent = now
            self._seen_ids[msg_id] = now
            where = "all channels" if tree else self._channel_name(m, cid)
            self._add_history(A.Entry.now(level, text, self.cfg.username, where, outgoing=True))
        if level != A.TEXT:
            self.audio.play("sent")
        return "sent"

    def snapshot_state(self) -> str:
        with self._lock:
            return self._state

    def snapshot(self) -> Snapshot:
        with self._lock:
            m = self._m
            s = Snapshot(state=self._state, server=self._server, error=self._error,
                         talking_self=self._talking, last_talker=self._last_talker,
                         last_talker_time=self._last_talker_time, alert=self._alert,
                         history=list(self._history), unread=self._unread, cert_problem=self._cert_problem)
            if self._state == ONLINE and m is not None:
                try:
                    s.talkgroups = self._talkgroups(m, include_current=True)
                    cur = m.users.myself["channel_id"]
                    s.current = Talkgroup(cur, self._channel_name(m, cur), self._path(m, cur))
                except Exception:
                    pass
                talkers = [v[0] for v in self._rx.values()]
                s.talkers = len(talkers)
                s.talker = talkers[-1] if talkers else None
            return s

    # ================================================================= supervisor thread
    def _supervise(self):
        while True:
            try:
                cmd, arg = self._cmd.get(timeout=0.1)
            except queue.Empty:
                cmd, arg = None, None
            try:
                if cmd == "quit":
                    self._close()
                    return
                if cmd == "connect":
                    self._close()
                    with self._lock:
                        self._server = arg
                        self._want_connected = True
                        self._error = ""
                        self._cert_problem = None
                        self._joined_initial = False
                        self._reported_missing = None
                    self.cfg.state["last_server"] = arg.key
                    self.cfg.save_state()
                    self._open()
                elif cmd == "disconnect":
                    with self._lock:
                        self._want_connected = False
                    self._close()
                    with self._lock:
                        self._state = OFFLINE
                        self._error = ""
                elif cmd == "retry":
                    with self._lock:
                        self._failures = 0
                        self._want_connected = self._server is not None
                    if self._server is not None:
                        self._close()
                        self._open()
                elif cmd == "join":
                    self._join(arg)
                self._tick()
            except Exception as e:  # never let the radio thread die
                print("[radio] supervisor error:", repr(e))

    def _open(self):
        srv = self._server
        cert, key = client_certificate(self.cfg.dir, self.cfg.username)
        compat.TlsPolicy.host = srv.host
        compat.TlsPolicy.pinned = self.cfg.trusted(srv.host, srv.port)
        from . import __version__
        m = _Mumble(srv.host, srv.username or self.cfg.username, port=srv.port, password=srv.password or "",
                    certfile=cert, keyfile=key, reconnect=False, debug=False)
        m.set_application_string(f"Radiomesh PTT {__version__}")
        m.set_codec_profile("audio")
        m.set_receive_sound(True)
        m.callbacks.set_callback(PYMUMBLE_CLBK_SOUNDRECEIVED, self._on_sound)
        m.callbacks.set_callback(PYMUMBLE_CLBK_TEXTMESSAGERECEIVED, self._on_text)
        cb = m.callbacks

        def in_order(callback, *args, _cb=cb):  # text callbacks on pymumble's thread, in order
            for func in (_cb.get(callback) or []):
                func(*args)
        cb.call_callback = in_order
        with self._lock:
            self._m = m
            self._state = RECONNECTING if self._connected_once else CONNECTING
            self._started_at = time.monotonic()
            self._connected_once = False
            self._rx.clear()
        m.start()

    def _close(self):
        with self._lock:
            m, self._m = self._m, None
            self._rx.clear()
        if self._talking:
            self._set_talking(False, quiet=True)
        if m is not None:
            try:
                m.stop()
            except Exception:
                pass

    def _tick(self):
        now = time.monotonic()
        with self._lock:
            m = self._m
            want = self._want_connected
        if m is not None:
            ready = m.connected == PYMUMBLE_CONN_STATE_CONNECTED and m.is_alive()
            if ready and self._state != ONLINE:
                self._on_connected(m)
            elif not ready:
                failed = (not m.is_alive()) or m.connected == PYMUMBLE_CONN_STATE_FAILED
                lost = self._state == ONLINE
                timed_out = now - self._started_at > CONNECT_TIMEOUT
                if failed or lost or timed_out:
                    self._on_failed(m, "connection lost" if lost else
                                    "timed out" if timed_out and not failed else "")
        elif want and self._server is not None and self._cert_problem is None and now >= self._next_try \
                and self.cfg.get("autoReconnect"):
            self._open()
        # talkers that stopped
        ended = []
        with self._lock:
            for s, (name, last) in list(self._rx.items()):
                if now - last > TALK_HANG:
                    del self._rx[s]
                    ended.append(name)
            if ended:
                self._last_talker, self._last_talker_time = ended[-1], time.time()
            rx_idle = not self._rx
        if ended and rx_idle and self.cfg.get("rx_tones"):
            self.audio.play("rx_end")
        # transmit time limit
        limit = int(self.cfg.get("tx_timeout") or 0)
        if self._talking and limit > 0 and time.monotonic() - self._tx_started > limit:
            self._set_talking(False)
            self.audio.play("denied")
            self.events.put(("message", "Transmit time limit reached"))
        # keep the Opus bitrate sane (pymumble otherwise encodes far above what servers accept)
        if m is not None and self._state == ONLINE:
            enc = getattr(m.sound_output, "encoder", None)
            want_rate = int(self.cfg.get("input_bitrate") or BITRATE)
            if enc is not None and getattr(enc, "bitrate", want_rate) != want_rate:
                try:
                    enc.bitrate = want_rate
                except Exception:
                    pass

    def _on_connected(self, m):
        try:
            m.set_bandwidth(int(self.cfg.get("input_bitrate") or BITRATE) + 20000)
        except Exception:
            pass
        with self._lock:
            self._state = ONLINE
            self._error = ""
            self._connected_once = True
            self._failures = 0
        self._join_initial(m)

    def _on_failed(self, m, why):
        reason = m.reject_reason or why
        try:
            m.stop()
        except Exception:
            pass
        srv = self._server
        problem = None
        if not self._connected_once and srv is not None and not m.reject_reason:
            problem = compat.diagnose_certificate(srv.host, srv.port, self.cfg.trusted(srv.host, srv.port))
        with self._lock:
            self._m = None
            self._rx.clear()
            if self._talking:
                self._talking = False
                self.audio.transmitting = False
            self._cert_problem = problem
            if problem is not None:
                self._error = "untrusted certificate"
                self._state = OFFLINE
            else:
                self._error = reason or "can't reach the server"
                self._state = RECONNECTING if (self._want_connected and self.cfg.get("autoReconnect")) else OFFLINE
            self._next_try = time.monotonic() + RECONNECT_DELAYS[min(self._failures, len(RECONNECT_DELAYS) - 1)]
            self._failures += 1
        if problem is not None:
            self.events.put(("untrusted", problem))

    # ----------------------------------------------------------------- channels
    @staticmethod
    def _channel_name(m, cid) -> str:
        try:
            return m.channels[cid]["name"] or f"#{cid}"
        except Exception:
            return f"#{cid}"

    @staticmethod
    def _path(m, cid) -> str:
        parts = []
        try:
            while cid and cid in m.channels:
                ch = m.channels[cid]
                parts.insert(0, ch["name"])
                cid = ch.get("parent", 0)
        except Exception:
            pass
        return "/".join(parts)

    @staticmethod
    def _children(m, cid) -> list:
        kids = [c for c in m.channels.values() if c.get("channel_id") != 0 and c.get("parent", 0) == cid]
        kids.sort(key=lambda c: (c.get("position", 0), (c.get("name") or "").lower()))
        return kids

    def _find_channel(self, m, path):
        segs = [p for p in str(path).split("/") if norm(p)]
        if not segs:
            return 0
        root_name = m.channels[0]["name"] if 0 in m.channels else ""
        if len(segs) > 1 and norm(segs[0]) == norm(root_name):
            segs = segs[1:]
        cid = 0
        for seg in segs:
            nxt = next((c["channel_id"] for c in self._children(m, cid) if norm(c["name"]) == norm(seg)), None)
            if nxt is None:
                cid = None
                break
            cid = nxt
        if cid is None and len(segs) == 1:
            cid = next((c["channel_id"] for c in m.channels.values()
                        if c.get("channel_id") != 0 and norm(c.get("name")) == norm(segs[0])), None)
        return cid

    def _talkgroups(self, m, include_current: bool) -> list:
        out = []
        srv = self._server
        try:
            current = m.users.myself["channel_id"]
        except Exception:
            current = None
        filtered = False
        if srv is not None and srv.talkgroups:
            missing = []
            for p in srv.talkgroups:
                cid = self._find_channel(m, p)
                if cid is None:
                    missing.append(p)
                elif all(t.id != cid for t in out):
                    out.append(Talkgroup(cid, self._channel_name(m, cid), self._path(m, cid)))
            filtered = bool(out)
            if missing and str(missing) != self._reported_missing:
                self._reported_missing = str(missing)
                names = ", ".join(missing)
                self.events.put(("message", f"None of the configured talkgroups exist on this server ({names}). "
                                 "Showing all channels." if not out else f"Talkgroups not found on this server: {names}"))
        if not filtered:
            kids = self._children(m, 0)
            if not kids:
                out.append(Talkgroup(0, self._channel_name(m, 0), ""))

            def walk(cid, depth):
                for c in self._children(m, cid):
                    out.append(Talkgroup(c["channel_id"], c["name"], self._path(m, c["channel_id"]), depth))
                    walk(c["channel_id"], depth + 1)
            walk(0, 0)
        if include_current and current is not None and all(t.id != current for t in out):
            out.insert(0, Talkgroup(current, self._channel_name(m, current), self._path(m, current)))
        return out

    def _join(self, tg: Talkgroup):
        with self._lock:
            m, srv = self._m, self._server
        if m is None or self._state != ONLINE:
            return
        try:
            m.channels[tg.id].move_in()
        except Exception as e:
            self.events.put(("message", f"Can't join {tg.name}: {e}"))
            return
        if srv is not None:
            self.cfg.set_last_talkgroup(srv.key, tg.path)
        with self._lock:
            self._rx.clear()

    def _join_initial(self, m):
        if self._joined_initial or self._server is None:
            return
        self._joined_initial = True
        srv = self._server
        allowed = self._talkgroups(m, include_current=False)
        target = None
        last = self.cfg.last_talkgroup(srv.key)
        if last is not None:
            target = self._find_channel(m, last)
        if target is not None and srv.talkgroups and all(t.id != target for t in allowed):
            target = None
        if target is None and srv.default_channel:
            target = self._find_channel(m, srv.default_channel)
        try:
            current = m.users.myself["channel_id"]
        except Exception:
            current = None
        if target is None and srv.talkgroups and allowed and all(t.id != current for t in allowed):
            target = allowed[0].id
        if target is not None and target != current:
            try:
                m.channels[target].move_in()
            except Exception as e:
                print("[radio] initial join failed:", e)

    # ----------------------------------------------------------------- talking
    def _set_talking(self, on: bool, quiet: bool = False):
        if on == self._talking:
            return
        self._talking = on
        self.audio.transmitting = on
        if on:
            self._tx_started = time.monotonic()
        if not quiet and self.cfg.get("tx_tones"):
            self.audio.play("talk_permit" if on else "tx_end")

    def _on_mic_frame(self, pcm: bytes):
        m = self._m
        if m is not None and self._talking and self._state == ONLINE:
            try:
                m.sound_output.add_sound(pcm)
            except Exception:
                pass

    # ----------------------------------------------------------------- pymumble callbacks (its thread)
    def _on_sound(self, user, chunk):
        self.rx_packets += 1
        try:
            session, name = user["session"], user["name"]
        except Exception:
            return
        self.audio.add_voice(session, chunk.pcm)
        with self._lock:
            starting = not self._rx
            entry = self._rx.pop(session, None)
            self._rx[session] = [name, time.monotonic()]  # most recent talker last
        if starting and entry is None and self.cfg.get("rx_tones"):
            self.audio.play("rx_start")

    def _on_text(self, msg):
        try:
            actor = msg.actor
            m = self._m
            actor_name = m.users[actor]["name"] if m is not None and actor in m.users else ("Server" if not actor else "?")
            body = msg.message
        except Exception:
            return
        p = A.parse_message(body, actor_name)
        now = time.time()
        with self._lock:
            if p.msg_id:
                if p.msg_id in self._seen_ids:
                    return
                self._seen_ids[p.msg_id] = now
                if len(self._seen_ids) > 500:
                    for k in list(self._seen_ids)[:100]:
                        del self._seen_ids[k]
            if not p.text and p.level == A.TEXT:
                return
            where = None
            try:
                where = self._channel_name(m, m.users.myself["channel_id"])
            except Exception:
                pass
            e = A.Entry.now(p.level, p.text, p.sender, where)
            self._add_history(e)
            if actor or p.level != A.TEXT:
                self._unread += 1
            if p.level == A.ALARM or (p.level == A.NOTICE and (self._alert is None or self._alert.level != A.ALARM)):
                self._alert = e
        if p.level == A.ALARM:
            if self.cfg.get("alert_sound"):
                self.audio.siren(max(1, int(self.cfg.get("alert_duration") or 10)))
        elif p.level == A.NOTICE and not self.audio.siren_on and self.cfg.get("alert_sound"):
            self.audio.play("notice")
        self.events.put(("alert" if p.level != A.TEXT else "text", e))

    def _add_history(self, e):
        self._history.insert(0, e)
        del self._history[HISTORY_MAX:]


    def debug_state(self) -> str:
        """One line for test logs."""
        m = self._m
        try:
            me = m.users.myself
            here = [u["name"] for u in m.users.values() if u.get("channel_id") == me.get("channel_id")]
            return (f"rx_packets={self.rx_packets} my_channel={me.get('channel_id')} users_here={here} "
                    f"receive_sound={m.receive_sound}")
        except Exception as e:
            return f"rx_packets={self.rx_packets} ({e})"
