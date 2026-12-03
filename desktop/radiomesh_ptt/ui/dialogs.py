"""Settings, servers and certificate-trust dialogs."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QSlider,
                               QSpinBox, QVBoxLayout, QWidget)

from .. import __version__, audio
from .. import alerts as A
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


LEVEL_NAMES = {A.ALARM: "Alarm", A.NOTICE: "Notice", A.TEXT: "Text"}
LEVEL_COLORS = {A.ALARM: S.TX, A.NOTICE: S.ACCENT, A.TEXT: S.OFFLINE}


class AlertButtonDialog(QDialog):
    """Add or change one quick-message button."""

    def __init__(self, parent, preset: A.Preset | None):
        super().__init__(parent)
        self.setWindowTitle("Edit quick message" if preset else "New quick message")
        self.setMinimumWidth(420)
        self.preset = preset
        form = QFormLayout(self)
        self.label = QLineEdit(preset.label if preset else "")
        self.label.setMaxLength(30)
        self.label.setPlaceholderText("e.g. Need backup")
        self.text = QPlainTextEdit(preset.text if preset else "")
        self.text.setPlaceholderText("The message sent to the other radios")
        self.text.setFixedHeight(72)
        form.addRow("Button label", self.label)
        form.addRow("Message sent", self.text)

        self.level = QComboBox()
        for k in (A.ALARM, A.NOTICE, A.TEXT):
            self.level.addItem({A.ALARM: "Alarm (siren on other radios)", A.NOTICE: "Notice (one chime)",
                                A.TEXT: "Text (silent)"}[k], k)
        lvl = preset.level if preset else A.NOTICE
        self.level.setCurrentIndex(self.level.findData(lvl))
        form.addRow("Type", self.level)

        tw = QWidget()
        tv = QVBoxLayout(tw)
        tv.setContentsMargins(0, 0, 0, 0)
        self.t_group = QButtonGroup(self)
        self.t_cur = QRadioButton("Talkgroup I'm on")
        self.t_all = QRadioButton("All channels on the server")
        self.t_named = QRadioButton("A specific channel:")
        self.t_name = QLineEdit()
        self.t_name.setPlaceholderText("Channel name")
        for i, b in enumerate((self.t_cur, self.t_all, self.t_named)):
            self.t_group.addButton(b, i)
        tv.addWidget(self.t_cur)
        tv.addWidget(self.t_all)
        nr = QHBoxLayout()
        nr.addWidget(self.t_named)
        nr.addWidget(self.t_name, 1)
        tv.addLayout(nr)
        target = preset.target if preset else ""
        if target.lower() == A.TARGET_ALL:
            self.t_all.setChecked(True)
        elif target:
            self.t_named.setChecked(True)
            self.t_name.setText(target)
        else:
            self.t_cur.setChecked(True)
        self.t_group.idToggled.connect(lambda *_: self._targets())
        self._targets()
        form.addRow("Sends to", tw)

        self.confirm = QCheckBox("Ask before sending")
        self.confirm.setChecked(preset.confirm if preset else lvl == A.ALARM)
        self._confirm_touched = preset is not None
        self.confirm.clicked.connect(lambda: setattr(self, "_confirm_touched", True))
        self.level.currentIndexChanged.connect(self._level_changed)
        form.addRow("", self.confirm)

        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setObjectName("primary")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _targets(self):
        self.t_name.setEnabled(self.t_named.isChecked())

    def _level_changed(self):
        if not self._confirm_touched:  # alarms ask first unless the user chose otherwise
            self.confirm.setChecked(self.level.currentData() == A.ALARM)

    def _ok(self):
        text = self.text.toPlainText().strip() or self.label.text().strip()
        if not text:
            self.text.setFocus()
            QMessageBox.information(self, self.windowTitle(), "Enter the message to send.")
            return
        if self.t_named.isChecked():
            target = self.t_name.text().strip()
            if not target:
                self.t_name.setFocus()
                return
        elif self.t_all.isChecked():
            target = A.TARGET_ALL
        else:
            target = A.TARGET_CURRENT
        self.preset = A.Preset(self.label.text().strip() or text, " ".join(text.split()),
                               self.level.currentData(), target, self.confirm.isChecked())
        self.accept()


class AlertButtonsDialog(QDialog):
    """The quick-message buttons, editable when the policy doesn't set ``alert_buttons``.
    Changes are saved as they are made."""

    def __init__(self, parent, cfg, on_change, edit_index: int | None = None):
        super().__init__(parent)
        self.cfg, self.on_change = cfg, on_change
        self.presets = A.load_presets(cfg.policy, cfg.user_alert_buttons())
        self.setWindowTitle("Quick messages")
        self.resize(460, 440)
        v = QVBoxLayout(self)
        hint = QLabel("Double-click a message to change it. Use the arrows to reorder.")
        hint.setStyleSheet(f"color:{S.MUTED};")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.list = QListWidget()
        self.list.setStyleSheet(f"QListWidget::item{{padding:8px;border-radius:8px;}}"
                                f"QListWidget::item:selected{{background:{S.SURFACE_HIGH};}}")
        self.list.itemDoubleClicked.connect(lambda _: self._edit())
        self.list.currentRowChanged.connect(lambda *_: self._update())
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.b_add = QPushButton("Add")
        self.b_edit = QPushButton("Edit")
        self.b_del = QPushButton("Delete")
        self.b_up = QPushButton()
        self.b_up.setIcon(S.icon("up"))
        self.b_up.setToolTip("Move up")
        self.b_down = QPushButton()
        self.b_down.setIcon(S.icon("down"))
        self.b_down.setToolTip("Move down")
        for b in (self.b_add, self.b_edit, self.b_del, self.b_up, self.b_down):
            row.addWidget(b)
        row.addStretch(1)
        self.b_reset = QPushButton("Reset")
        self.b_reset.setToolTip("Go back to the built-in messages")
        row.addWidget(self.b_reset)
        v.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("Done")
        bb.rejected.connect(self.accept)
        v.addWidget(bb)
        self.b_add.clicked.connect(self._add)
        self.b_edit.clicked.connect(self._edit)
        self.b_del.clicked.connect(self._delete)
        self.b_up.clicked.connect(lambda: self._move(-1))
        self.b_down.clicked.connect(lambda: self._move(1))
        self.b_reset.clicked.connect(self._reset)
        self._fill(0)
        if edit_index is not None and 0 <= edit_index < len(self.presets):
            self.list.setCurrentRow(edit_index)

    def _fill(self, select: int = -1):
        self.list.clear()
        for p in self.presets:
            to = ""
            if p.target:
                to = "  → " + ("all channels" if p.target.lower() == A.TARGET_ALL else p.target)
            it = QListWidgetItem(S.icon({A.ALARM: "alert", A.NOTICE: "campaign", A.TEXT: "chat"}[p.level],
                                        LEVEL_COLORS[p.level]),
                                 f"{p.label}\n{LEVEL_NAMES[p.level]}{to} · {p.text}")
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(max(0, min(select, self.list.count() - 1)))
        self._update()

    def _update(self):
        i = self.list.currentRow()
        has = 0 <= i < len(self.presets)
        self.b_edit.setEnabled(has)
        self.b_del.setEnabled(has)
        self.b_up.setEnabled(has and i > 0)
        self.b_down.setEnabled(has and i < len(self.presets) - 1)

    def _save(self, select: int):
        self.cfg.set_user_alert_buttons(A.presets_to_json(self.presets))
        self._fill(select)
        self.on_change()

    def _add(self):
        d = AlertButtonDialog(self, None)
        if d.exec():
            self.presets.append(d.preset)
            self._save(len(self.presets) - 1)

    def edit_row(self, i: int):
        if not 0 <= i < len(self.presets):
            return
        d = AlertButtonDialog(self, self.presets[i])
        if d.exec():
            self.presets[i] = d.preset
            self._save(i)

    def _edit(self):
        self.edit_row(self.list.currentRow())

    def _delete(self):
        i = self.list.currentRow()
        if 0 <= i < len(self.presets) and QMessageBox.question(
                self, "Quick messages", f"Delete \"{self.presets[i].label}\"?") == QMessageBox.Yes:
            del self.presets[i]
            self._save(i)

    def _move(self, delta: int):
        i = self.list.currentRow()
        j = i + delta
        if 0 <= i < len(self.presets) and 0 <= j < len(self.presets):
            self.presets[i], self.presets[j] = self.presets[j], self.presets[i]
            self._save(j)

    def _reset(self):
        if QMessageBox.question(self, "Quick messages",
                                "Replace your quick messages with the built-in ones?") == QMessageBox.Yes:
            self.cfg.set_user_alert_buttons(None)
            self.presets = A.load_presets(self.cfg.policy, None)
            self._fill(0)
            self.on_change()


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
