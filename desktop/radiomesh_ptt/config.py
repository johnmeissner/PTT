"""Settings, admin policy and server list.

User settings live in ``settings.json`` in the app's data folder. An administrator can set any
of them, plus servers and alert buttons, with a *policy* — the desktop equivalent of the
Android app's MDM managed configuration, using the same key names:

* ``%ProgramData%\\Radiomesh PTT\\policy.json`` (deploy with Intune, GPO, SCCM, …), and/or
* registry ``HKLM\\SOFTWARE\\Policies\\Radiomesh\\PTT``: one value per key (REG_SZ / REG_DWORD),
  or a REG_SZ value ``Policy`` holding the whole JSON document. Registry values win.

Keys present in the policy override the user's settings and are locked in Settings while
``lock_managed_settings`` is true (the default).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import random
from dataclasses import dataclass, field

APP_DIR_NAME = "Radiomesh PTT"


def data_dir() -> str:
    d = os.environ.get("RADIOMESH_PTT_HOME")
    if not d:
        if sys.platform == "win32":
            d = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_DIR_NAME)
        else:
            d = os.path.join(os.path.expanduser("~"), ".config", "radiomesh-ptt")
    os.makedirs(d, exist_ok=True)
    return d


def policy_file() -> str:
    p = os.environ.get("RADIOMESH_PTT_POLICY")
    if p:
        return p
    if sys.platform == "win32":
        return os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), APP_DIR_NAME, "policy.json")
    return "/etc/radiomesh-ptt/policy.json"


DEFAULTS: dict = {
    "defaultUsername": "",
    "auto_connect_last": True,
    "autoReconnect": True,
    "togglePtt": False,
    "space_ptt": True,          # desktop: hold Space in the window to talk
    "ptt_hotkey": "",           # desktop: global hold-to-talk key, e.g. "f8", "ctrl_r", "pause"
    "tx_tones": True,
    "rx_tones": True,
    "tx_timeout": 0,
    "input_bitrate": 40000,
    "inputVolume": 100,
    "output_volume": 100,       # desktop
    "input_device": "",         # desktop: device name, "" = system default
    "output_device": "",
    "start_on_boot": False,     # desktop: start with Windows
    "minimize_to_tray": True,   # desktop: closing the window keeps the radio running
    "alert_enabled": True,
    "alert_sound": True,
    "alert_duration": 10,
    "alerts_tab": True,
    "alert_free_text": True,
    "alert_free_text_level": "choose",
    "ble_ptt_enabled": False,
    "ble_ptt_device_name": "BS-22;B01;B02PTT;PTT-",
}

# Policy-only keys (not user settings)
POLICY_ONLY = ("managed_servers", "alert_buttons", "allow_user_servers", "lock_managed_settings",
               "hide_settings")


def _read_json(path: str):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        print(f"[config] can't read {path}: {e}", file=sys.stderr)
        return None


def _read_registry_policy() -> dict:
    if sys.platform != "win32":
        return {}
    out: dict = {}
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Radiomesh\PTT") as k:
            i = 0
            while True:
                try:
                    name, value, _t = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                if name.lower() == "policy" and isinstance(value, str):
                    try:
                        doc = json.loads(value)
                        if isinstance(doc, dict):
                            out.update(doc)
                    except ValueError:
                        print("[config] registry Policy value is not valid JSON", file=sys.stderr)
                    continue
                if isinstance(value, str) and value[:1] in "[{":
                    try:
                        value = json.loads(value)
                    except ValueError:
                        pass
                out[name] = value
    except OSError:
        pass
    return out


def _coerce(key: str, value):
    """Policy values (registry DWORDs, strings) into the type of the default."""
    d = DEFAULTS.get(key)
    try:
        if isinstance(d, bool):
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on")
            return bool(value)
        if isinstance(d, int):
            return int(value)
    except (TypeError, ValueError):
        return d
    return value


@dataclass
class Server:
    key: str
    name: str
    host: str
    port: int = 64738
    username: str = ""
    password: str = ""
    talkgroups: list = field(default_factory=list)
    default_channel: str = ""
    auto_connect: bool = False
    managed: bool = False

    @property
    def display_name(self) -> str:
        return self.name or self.host


def split_channels(s) -> list:
    """Same rules as the Android app: ';', ',', '|' or new lines; a JSON-style list works too."""
    if isinstance(s, list):
        return [str(x).strip() for x in s if str(x).strip()]
    if not s:
        return []
    s = str(s).strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    import re

    out = []
    for part in re.split(r"[;\n\r|,]+", s):
        t = part.replace("\u00a0", " ").strip().strip('"').strip()
        if t:
            out.append(t)
    return out


class Config:
    """Thread-safe settings + policy + servers."""

    def __init__(self):
        self._lock = threading.RLock()
        self.dir = data_dir()
        self._settings_path = os.path.join(self.dir, "settings.json")
        self._servers_path = os.path.join(self.dir, "servers.json")
        self._state_path = os.path.join(self.dir, "state.json")
        self._trust_path = os.path.join(self.dir, "trusted-servers.json")
        self.settings: dict = dict(DEFAULTS)
        stored = _read_json(self._settings_path) or {}
        self.settings.update(stored)
        if stored and int(stored.get("settings_version") or 1) < 2:
            # 1.0.27: alarm default 5 → 10 s. Older builds saved every default, so a stored 5
            # is almost always the old default rather than a choice.
            if stored.get("alert_duration") == 5:
                self.settings["alert_duration"] = 10
            self.settings["settings_version"] = 2
            _write_json(self._settings_path, self.settings)
        else:
            self.settings.setdefault("settings_version", 2)
        self.state: dict = _read_json(self._state_path) or {}
        self.policy: dict = {}
        self.reload_policy()
        if not self.get("defaultUsername"):
            self.settings["defaultUsername"] = "PC-%04d" % random.randint(0, 9999)
            self.save()

    # ----------------------------------------------------------------- policy
    def reload_policy(self) -> bool:
        """Re-reads the policy; returns True if it changed."""
        p = {}
        doc = _read_json(policy_file())
        if isinstance(doc, dict):
            p.update(doc)
        p.update(_read_registry_policy())
        with self._lock:
            changed = p != self.policy
            self.policy = p
        return changed

    @property
    def managed(self) -> bool:
        return bool(self.policy)

    def is_locked(self, key: str) -> bool:
        return bool(self.policy.get("lock_managed_settings", True)) and key in self.policy

    def get(self, key: str):
        with self._lock:
            if key in self.policy and key in DEFAULTS:
                if key == "defaultUsername" and not self.policy[key]:
                    return self.settings.get(key, "")
                return _coerce(key, self.policy[key])
            return self.settings.get(key, DEFAULTS.get(key))

    def set(self, key: str, value):
        with self._lock:
            if self.is_locked(key):
                return
            self.settings[key] = value
            self.save()

    def save(self):
        with self._lock:
            _write_json(self._settings_path, self.settings)

    def save_state(self):
        with self._lock:
            _write_json(self._state_path, self.state)

    @property
    def username(self) -> str:
        return (self.get("defaultUsername") or "").strip() or "PC"

    def allow_user_servers(self) -> bool:
        return bool(_coerce_bool(self.policy.get("allow_user_servers", True)))

    def hide_settings(self) -> bool:
        return bool(_coerce_bool(self.policy.get("hide_settings", False)))

    # ----------------------------------------------------------------- alert buttons
    def alert_buttons_managed(self) -> bool:
        """True when the policy sets the quick-message buttons (the user can't edit them)."""
        return "alert_buttons" in self.policy

    def user_alert_buttons(self):
        """The user's own quick-message list, or None for the built-in buttons."""
        v = self.settings.get("user_alert_buttons")
        return v if isinstance(v, list) else None

    def set_user_alert_buttons(self, buttons):
        with self._lock:
            if buttons is None:
                self.settings.pop("user_alert_buttons", None)
            else:
                self.settings["user_alert_buttons"] = list(buttons)
            self.save()

    # ----------------------------------------------------------------- servers
    def managed_servers(self) -> list:
        out, seen = [], set()
        for b in self.policy.get("managed_servers") or []:
            if not isinstance(b, dict) or not str(b.get("host", "")).strip():
                continue
            host = str(b["host"]).strip()
            try:
                port = int(b.get("port") or 64738)
            except (TypeError, ValueError):
                port = 64738
            key = str(b.get("key") or f"{host.lower()}:{port}")
            if key in seen:
                continue
            seen.add(key)
            tg = b.get("talkgroups") or b.get("pinned_channels")
            out.append(Server(key="m:" + key, name=str(b.get("name") or ""), host=host, port=port,
                              username=str(b.get("username") or ""), password=str(b.get("password") or ""),
                              talkgroups=split_channels(tg), default_channel=str(b.get("default_channel") or ""),
                              auto_connect=_coerce_bool(b.get("auto_connect", False)), managed=True))
        return out

    def user_servers(self) -> list:
        raw = _read_json(self._servers_path) or []
        out = []
        for d in raw:
            try:
                out.append(Server(key=d["key"], name=d.get("name", ""), host=d["host"], port=int(d.get("port", 64738)),
                                  username=d.get("username", ""), password=d.get("password", "")))
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def servers(self) -> list:
        s = self.managed_servers()
        if self.allow_user_servers():
            s += self.user_servers()
        return s

    def find_server(self, key: str):
        for s in self.servers():
            if s.key == key:
                return s
        return None

    def save_user_server(self, srv: Server):
        with self._lock:
            lst = self.user_servers()
            if not srv.key:
                srv.key = "u:%08x" % random.getrandbits(32)
                lst.append(srv)
            else:
                lst = [srv if s.key == srv.key else s for s in lst]
            _write_json(self._servers_path, [
                {"key": s.key, "name": s.name, "host": s.host, "port": s.port,
                 "username": s.username, "password": s.password} for s in lst])
        return srv

    def delete_user_server(self, key: str):
        with self._lock:
            lst = [s for s in self.user_servers() if s.key != key]
            _write_json(self._servers_path, [
                {"key": s.key, "name": s.name, "host": s.host, "port": s.port,
                 "username": s.username, "password": s.password} for s in lst])

    def auto_connect_server(self):
        for s in self.managed_servers():
            if s.auto_connect:
                return s
        if self.get("auto_connect_last") and self.state.get("last_server"):
            return self.find_server(self.state["last_server"])
        return None

    # ----------------------------------------------------------------- trust
    def trusted(self, host: str, port: int) -> set:
        d = _read_json(self._trust_path) or {}
        return set(d.get(f"{host.lower()}:{port}", []))

    def trust(self, host: str, port: int, fp: str):
        with self._lock:
            d = _read_json(self._trust_path) or {}
            d[f"{host.lower()}:{port}"] = [fp]  # the newest trusted certificate replaces older ones
            _write_json(self._trust_path, d)

    def forget_trusted(self):
        with self._lock:
            _write_json(self._trust_path, {})

    # ----------------------------------------------------------------- talkgroup memory
    def last_talkgroup(self, server_key: str):
        return (self.state.get("last_tg") or {}).get(server_key)

    def set_last_talkgroup(self, server_key: str, path: str):
        with self._lock:
            self.state.setdefault("last_tg", {})[server_key] = path
            self.save_state()


def _coerce_bool(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def _write_json(path: str, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)
