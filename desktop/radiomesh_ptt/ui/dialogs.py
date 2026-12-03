"""Settings, servers and certificate-trust dialogs."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget)

from .. import __version__, audio
from ..compat import pretty_fingerprint
from ..config import Server
from ..hotkey import KEY_CHOICES
from . import style as S

LOCKED_TIP = "Set by your organization"


class SettingsDialog(QDialog):
    def __init__(self, parent, cfg, ctl):
        super().__init__(parent)
        self.cfg, self.ctl = cfg, ctl
        self.setWindowTitle("Settings")
        self.resize(500, 700)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        scroll.setWidget(body)
        self.v = QVBoxLayout(body)
        outer.addWidget(scroll)
        self.widgets = {}

        g = self._group("General")
        self._text(g, "defaultUsername", "Your name")
        self._check(g, "auto_connect_last", "Connect to the last server when the app starts")
        self._check(g, "autoReconnect", "Reconnect after connection loss")
        self._check(g, "start_on_boot", "Start with Windows" if sys.platform == "win32" else "Start at login")
        self._check(g, "minimize_to_tray", "Keep running in the tray when closed")

        g = self._group("Push-to-talk")
        self._combo(g, "ptt_hotkey", "Global PTT key", KEY_CHOICES,
                    "Works while the window is in the background")
        self._check(g, "space_ptt", "Hold Space in the window to talk")
        self._check(g, "togglePtt", "Toggle mode (press to talk, press to stop)")
        self._check(g, "tx_tones", "Talk-permit tones")
        self._check(g, "rx_tones", "Tones when others start/stop talking")
        self._combo(g, "tx_timeout", "Transmit time limit",
                    [(0, "Off"), (30, "30 seconds"), (60, "1 minute"), (120, "2 minutes"), (300, "5 minutes")])

        g = self._group("Audio")
        ins, outs = audio.devices()
        self._combo(g, "input_device", "Microphone", [("", "System default")] + [(n, n) for n in ins])
        self._combo(g, "output_device", "Speaker", [("", "System default")] + [(n, n) for n in outs])
        self._slider(g, "inputVolume", "Microphone volume", 0, 200)
        self._slider(g, "output_volume", "Speaker volume", 0, 200)
        self._combo(g, "input_bitrate", "Voice quality",
                    [(16000, "Low (16 kbit/s)"), (24000, "Medium (24 kbit/s)"), (40000, "Standard (40 kbit/s)"),
                     (64000, "High (64 kbit/s)")])

        g = self._group("Alerts")
        self._check(g, "alerts_tab", "Alerts tab (preset and custom messages)")
        self._check(g, "alert_enabled", "Hold-to-alert button on the Radio tab")
        self._check(g, "alert_sound", "Alarm / chime for incoming alerts")
        self._combo(g, "alert_duration", "Alarm length",
                    [(3, "3 seconds"), (5, "5 seconds"), (10, "10 seconds"), (30, "30 seconds"), (60, "1 minute")])
        self._check(g, "alert_free_text", "Allow custom messages")
        self._combo(g, "alert_free_text_level", "Custom message type",
                    [("choose", "User chooses"), ("alarm", "Always alarm"), ("notice", "Always notice"),
                     ("text", "Always plain text")])

        g = self._group("Bluetooth speaker mic")
        self._check(g, "ble_ptt_enabled", "Use a Bluetooth PTT button / speaker mic")
        self._text(g, "ble_ptt_device_name", "Device names")
        note = QLabel("BTECH BS-22, Inrico B01/B02, PTT-Z01 and other Zello-compatible devices. For the mic's "
                      "audio, pair it in Windows Bluetooth settings and pick it as microphone and speaker above.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{S.MUTED}; font-size:12px;")
        g.addRow(note)

        g = self._group("Advanced")
        b = QPushButton("Forget trusted server certificates")
        b.clicked.connect(self._forget)
        g.addRow(b)
        b = QPushButton("Open data folder")
        b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(cfg.dir)))
        g.addRow(b)
        about = QLabel(f"Radiomesh PTT {__version__}\nMumble push-to-talk client. GPLv3.\n"
                       f"{'Managed by your organization.' if cfg.managed else ''}")
        about.setStyleSheet(f"color:{S.MUTED};")
        g.addRow(about)
        self.v.addStretch(1)

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.accept)
        outer.addWidget(bb)

    # ----------------------------------------------------------------- builders
    def _group(self, title):
        box = QGroupBox(title)
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignLeft)
        self.v.addWidget(box)
        return form

    def _lock(self, w, key):
        if self.cfg.is_locked(key):
            w.setEnabled(False)
            w.setToolTip(LOCKED_TIP)

    def _check(self, form, key, label):
        c = QCheckBox(label)
        c.setChecked(bool(self.cfg.get(key)))
        c.toggled.connect(lambda v: self._set(key, bool(v)))
        self._lock(c, key)
        form.addRow(c)

    def _text(self, form, key, label):
        e = QLineEdit(str(self.cfg.get(key) or ""))
        e.editingFinished.connect(lambda: self._set(key, e.text().strip()))
        self._lock(e, key)
        form.addRow(label, e)

    def _combo(self, form, key, label, choices, tip=None):
        c = QComboBox()
        c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        c.setMinimumContentsLength(14)
        cur = self.cfg.get(key)
        idx = 0
        for i, (val, text) in enumerate(choices):
            c.addItem(text, val)
            if val == cur:
                idx = i
        if cur not in [v for v, _ in choices] and cur not in (None, ""):
            c.addItem(str(cur), cur)
            idx = c.count() - 1
        c.setCurrentIndex(idx)
        c.currentIndexChanged.connect(lambda i: self._set(key, c.itemData(i)))
        if tip:
            c.setToolTip(tip)
        self._lock(c, key)
        form.addRow(label, c)

    def _slider(self, form, key, label, lo, hi):
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(int(self.cfg.get(key) or 100))
        val = QLabel(f"{s.value()} %")
        val.setFixedWidth(52)
        s.valueChanged.connect(lambda v: (val.setText(f"{v} %"), self._set(key, int(v))))
        h.addWidget(s, 1)
        h.addWidget(val)
        self._lock(s, key)
        form.addRow(label, row)

    def _set(self, key, value):
        self.cfg.set(key, value)
        self.ctl.setting_changed(key)

    def _forget(self):
        self.cfg.forget_trusted()
        QMessageBox.information(self, "Settings", "Trusted certificates forgotten.")


class ServerEditDialog(QDialog):
    def __init__(self, parent, server: Server | None):
        super().__init__(parent)
        self.setWindowTitle("Edit server" if server else "Add server")
        self.server = server
        form = QFormLayout(self)
        self.name = QLineEdit(server.name if server else "")
        self.host = QLineEdit(server.host if server else "")
        self.host.setPlaceholderText("mumble.example.com")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(server.port if server else 64738)
        self.user = QLineEdit(server.username if server else "")
        self.user.setPlaceholderText("(your name)")
        self.pw = QLineEdit(server.password if server else "")
        self.pw.setEchoMode(QLineEdit.Password)
        form.addRow("Name", self.name)
        form.addRow("Address", self.host)
        form.addRow("Port", self.port)
        form.addRow("Username", self.user)
        form.addRow("Password", self.pw)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("Save && connect")
        bb.button(QDialogButtonBox.Save).setObjectName("primary")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _ok(self):
        if not self.host.text().strip():
            self.host.setFocus()
            return
        s = self.server or Server(key="", name="", host="")
        s.name, s.host, s.port = self.name.text().strip(), self.host.text().strip(), self.port.value()
        s.username, s.password = self.user.text().strip(), self.pw.text()
        self.server = s
        self.accept()


class ServersDialog(QDialog):
    def __init__(self, parent, cfg, on_connect):
        super().__init__(parent)
        self.cfg, self.on_connect = cfg, on_connect
        self.setWindowTitle("Servers")
        self.resize(420, 420)
        v = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setStyleSheet(f"QListWidget::item{{padding:10px;border-radius:8px;}}"
                                f"QListWidget::item:selected{{background:{S.SURFACE_HIGH};}}")
        self.list.itemDoubleClicked.connect(lambda _: self._connect())
        self.list.currentItemChanged.connect(lambda *_: self._update())
        v.addWidget(self.list, 1)
        self.note = QLabel("")
        self.note.setStyleSheet(f"color:{S.MUTED};")
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        row = QHBoxLayout()
        self.b_add = QPushButton("Add")
        self.b_edit = QPushButton("Edit")
        self.b_del = QPushButton("Delete")
        self.b_conn = QPushButton("Connect")
        self.b_conn.setObjectName("primary")
        for b in (self.b_add, self.b_edit, self.b_del):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.b_conn)
        v.addLayout(row)
        self.b_add.clicked.connect(self._add)
        self.b_edit.clicked.connect(self._edit)
        self.b_del.clicked.connect(self._delete)
        self.b_conn.clicked.connect(self._connect)
        self._fill()

    def _fill(self):
        self.list.clear()
        for s in self.cfg.servers():
            port = "" if s.port == 64738 else f":{s.port}"
            it = QListWidgetItem(S.icon("lock", S.MUTED) if s.managed else S.icon("dns", S.TEXT2),
                                 f"{s.display_name}\n{s.host}{port}")
            it.setData(Qt.UserRole, s)
            self.list.addItem(it)
        allow = self.cfg.allow_user_servers()
        self.b_add.setVisible(allow)
        if not self.cfg.servers():
            self.note.setText("No servers yet. Add one to get started." if allow else
                              "No servers have been assigned to this computer yet. Contact your administrator.")
        else:
            self.note.setText("🔒 = set by your organization" if any(s.managed for s in self.cfg.servers()) else "")
        if self.list.count():
            self.list.setCurrentRow(0)
        self._update()

    def _cur(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _update(self):
        s = self._cur()
        self.b_edit.setEnabled(bool(s and not s.managed))
        self.b_del.setEnabled(bool(s and not s.managed))
        self.b_conn.setEnabled(s is not None)

    def _add(self):
        d = ServerEditDialog(self, None)
        if d.exec():
            srv = self.cfg.save_user_server(d.server)
            self.accept()
            self.on_connect(srv)

    def _edit(self):
        s = self._cur()
        if not s or s.managed:
            return
        d = ServerEditDialog(self, s)
        if d.exec():
            srv = self.cfg.save_user_server(d.server)
            self.accept()
            self.on_connect(srv)

    def _delete(self):
        s = self._cur()
        if s and not s.managed and QMessageBox.question(self, "Servers", f"Delete {s.display_name}?") \
                == QMessageBox.Yes:
            self.cfg.delete_user_server(s.key)
            self._fill()

    def _connect(self):
        s = self._cur()
        if s:
            self.accept()
            self.on_connect(s)


def ask_trust(parent, problem) -> bool:
    text = (f"The certificate of <b>{problem.host}:{problem.port}</b> isn't trusted "
            f"({problem.reason}).<br><br>"
            f"<b>Subject:</b> {problem.subject or '—'}<br><b>Issuer:</b> {problem.issuer or '—'}<br>"
            f"<b>Valid until:</b> {problem.not_after or '—'}<br><b>SHA-256:</b><br>"
            f"<span style='font-family:monospace;font-size:11px'>{pretty_fingerprint(problem.fingerprint)}</span>"
            f"<br><br>Trust it only if you recognise this server.")
    box = QMessageBox(parent)
    box.setWindowTitle("Untrusted server")
    box.setTextFormat(Qt.RichText)
    box.setText(text)
    trust = box.addButton("Trust and connect", QMessageBox.AcceptRole)
    box.addButton(QMessageBox.Cancel)
    box.exec()
    return box.clickedButton() is trust
