"""The radio window: Radio tab (talkgroups, talker display, PTT) and Alerts tab."""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QBoxLayout, QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton,
                               QScrollArea, QStackedWidget, QTabBar, QToolButton, QVBoxLayout, QWidget,
                               QSystemTrayIcon, QMenu, QInputDialog, QPlainTextEdit, QSizePolicy)

from .. import alerts as A
from .. import __version__
from ..client import CONNECTING, OFFLINE, ONLINE, RECONNECTING
from . import style as S
from .widgets import AlertBanner, Badge, HistoryRow, HoldButton, PttButton, TalkgroupRow, section

STATE_TEXT = {ONLINE: ("Online", "on"), CONNECTING: ("Connecting…", "wait"),
              RECONNECTING: ("Reconnecting…", "wait"), OFFLINE: ("Offline", "off")}


class _SpaceFilter(QObject):
    """Hold Space anywhere in the window (except in text fields) to talk."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.KeyPress, QEvent.KeyRelease) and ev.key() == Qt.Key_Space:
            if not self.win.cfg.get("space_ptt") or not self.win.isActiveWindow():
                return False
            if isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit)):
                return False
            if ev.isAutoRepeat():
                return True
            if ev.type() == QEvent.KeyPress:
                self.win.radio.ptt_down()
            else:
                self.win.radio.ptt_up()
            return True
        return False


class MainWindow(QMainWindow):
    def __init__(self, cfg, radio, audio, app_ctl):
        super().__init__()
        self.cfg, self.radio, self.audio, self.ctl = cfg, radio, audio, app_ctl
        self.setWindowTitle("Radiomesh PTT")
        self.setWindowIcon(S.app_icon())
        self.resize(430, 800)
        self.setMinimumSize(360, 560)
        self._tg_sig = None
        self._rows = {}
        self._hist_sig = None
        self._hist_rows = []
        self._last_state = None
        self._quitting = False

        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # ---- header
        head = QWidget()
        h = QHBoxLayout(head)
        h.setContentsMargins(16, 10, 8, 6)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title = QLabel("Radiomesh PTT")
        self.title.setObjectName("title")
        self.subtitle = QLabel("")
        self.subtitle.setObjectName("subtitle")
        col.addWidget(self.title)
        col.addWidget(self.subtitle)
        h.addLayout(col, 1)
        self.btn_power = self._head_button("power", "Disconnect", self._toggle_connection)
        self.btn_servers = self._head_button("dns", "Servers", self.ctl.show_servers)
        self.btn_settings = self._head_button("settings", "Settings", self.ctl.show_settings)
        for b in (self.btn_power, self.btn_servers, self.btn_settings):
            h.addWidget(b)
        v.addWidget(head)

        # ---- tabs
        self.tabs = QTabBar()
        self.tabs.setExpanding(True)
        self.tabs.setDrawBase(False)
        self.tabs.addTab("Radio")
        self.tabs.addTab("Alerts")
        self.tabs.currentChanged.connect(self._tab_changed)
        v.addWidget(self.tabs)

        # ---- banner
        bw = QWidget()
        bl = QVBoxLayout(bw)
        bl.setContentsMargins(12, 6, 12, 0)
        self.banner = AlertBanner()
        self.banner.dismissed.connect(self.radio.dismiss_alert)
        bl.addWidget(self.banner)
        v.addWidget(bw)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_radio())
        self.pages.addWidget(self._build_alerts())
        v.addWidget(self.pages, 1)

        # ---- footer status
        self.footer = QLabel("")
        self.footer.setStyleSheet(f"color:{S.MUTED}; font-size:12px; padding:4px 14px 8px 14px;")
        self.footer.setWordWrap(True)
        v.addWidget(self.footer)

        QApplication.instance().installEventFilter(_SpaceFilter(self))
        self.timer = QTimer(self, interval=100, timeout=self.refresh)
        self.timer.start()
        self.slow = QTimer(self, interval=30000, timeout=self._refresh_times)
        self.slow.start()
        self.reload_config()

    # ================================================================= building
    def _head_button(self, icon, tip, slot):
        b = QToolButton()
        b.setObjectName("header")
        b.setIcon(S.icon(icon, S.TEXT2))
        b.setIconSize(QSize(22, 22))
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(slot)
        return b

    def _build_radio(self):
        page = QWidget()
        self.radio_layout = QBoxLayout(QBoxLayout.TopToBottom, page)
        self.radio_layout.setContentsMargins(0, 8, 0, 0)
        self.radio_layout.setSpacing(0)
        left = QWidget()
        v = QVBoxLayout(left)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        lab = section("Talkgroups")
        lab.setContentsMargins(20, 0, 20, 6)
        v.addWidget(lab)
        self.tg_list = QListWidget()
        self.tg_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.tg_list.setContentsMargins(10, 0, 10, 0)
        self.tg_list.setStyleSheet("QListWidget{margin-left:10px;margin-right:10px;}")
        self.tg_list.itemClicked.connect(self._tg_clicked)
        self.tg_empty = QPushButton("")
        self.tg_empty.setStyleSheet(f"background:transparent; color:{S.MUTED}; font-weight:400; padding:20px;")
        self.tg_empty.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.tg_empty.clicked.connect(self._empty_clicked)
        tgw = QStackedWidget()
        tgw.addWidget(self.tg_list)
        tgw.addWidget(self.tg_empty)
        self.tg_stack = tgw
        v.addWidget(tgw, 1)

        # LCD talker display
        lcd = QWidget()
        lcd.setObjectName("lcd")
        lcd.setAttribute(Qt.WA_StyledBackground, True)
        lv = QVBoxLayout(lcd)
        lv.setContentsMargins(16, 10, 16, 10)
        lv.setSpacing(2)
        top = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(S.pixmap("group", S.ACCENT, 18))
        top.addWidget(ic)
        self.lcd_tg = QLabel("—")
        self.lcd_tg.setStyleSheet("font-size:17px; font-weight:700;")
        top.addWidget(self.lcd_tg, 1)
        self.lcd_state = Badge("Offline", "off")
        top.addWidget(self.lcd_state)
        lv.addLayout(top)
        self.lcd_label = section("Talking now")
        lv.addSpacing(4)
        lv.addWidget(self.lcd_label)
        self.lcd_talker = QLabel("—")
        self.lcd_talker.setStyleSheet(f"font-size:30px; font-weight:700; color:{S.MUTED};")
        lv.addWidget(self.lcd_talker)
        line = QWidget()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background:{S.LCD_BORDER};")
        lv.addSpacing(4)
        lv.addWidget(line)
        lv.addSpacing(4)
        self.lcd_last = QLabel("Last: —")
        self.lcd_last.setStyleSheet(f"color:{S.TEXT2}; font-size:14px;")
        lv.addWidget(self.lcd_last)
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(12, 6, 12, 0)
        wl.addWidget(lcd)
        v.addWidget(wrap)
        self.radio_layout.addWidget(left, 6)

        # PTT + alert button
        area = QWidget()
        grid = QGridLayout(area)
        grid.setContentsMargins(10, 10, 10, 10)
        self.ptt = PttButton()
        self.ptt.pressed.connect(self.radio.ptt_down)
        self.ptt.released.connect(self.radio.ptt_up)
        grid.addWidget(self.ptt, 0, 0, 2, 3)
        self.alert_btn = HoldButton()
        self.alert_btn.fired.connect(self._alert_fired)
        self.alert_btn.clicked_short.connect(
            lambda: self.toast("Hold the alert button to alert everyone in this talkgroup"))
        abox = QVBoxLayout()
        abox.addStretch(1)
        abox.addWidget(self.alert_btn, 0, Qt.AlignHCenter)
        al = QLabel("ALERT")
        al.setStyleSheet(f"color:{S.TX}; font-size:11px; font-weight:700; letter-spacing:1px;")
        abox.addWidget(al, 0, Qt.AlignHCenter)
        self.alert_box = QWidget()
        self.alert_box.setLayout(abox)
        self.alert_box.setStyleSheet("background:transparent;")
        grid.addWidget(self.alert_box, 1, 0, Qt.AlignLeft | Qt.AlignBottom)
        self.radio_layout.addWidget(area, 4)
        self._wide = False
        return page

    def _build_alerts(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        scroll.setWidget(page)
        v = QVBoxLayout(page)
        v.setContentsMargins(14, 10, 14, 20)
        row = QHBoxLayout()
        row.addWidget(section("Sends to"))
        self.al_target = QLabel("—")
        self.al_target.setStyleSheet(f"color:{S.ACCENT}; font-size:16px; font-weight:700;")
        row.addWidget(self.al_target, 1)
        v.addLayout(row)
        v.addSpacing(10)
        qr = QHBoxLayout()
        qr.addWidget(section("Quick messages"), 1)
        self.preset_edit = QPushButton(" Edit")
        self.preset_edit.setIcon(S.icon("edit", S.ACCENT))
        self.preset_edit.setIconSize(QSize(16, 16))
        self.preset_edit.setCursor(Qt.PointingHandCursor)
        self.preset_edit.setToolTip("Add, change or reorder the quick messages")
        self.preset_edit.setStyleSheet(f"QPushButton{{background:transparent;border:none;color:{S.ACCENT};"
                                       f"font-weight:700;padding:4px 8px;}}"
                                       f"QPushButton:hover{{background:{S.SURFACE_HIGH};border-radius:6px;}}")
        self.preset_edit.clicked.connect(lambda: self._edit_presets())
        qr.addWidget(self.preset_edit)
        v.addLayout(qr)
        self.preset_grid = QGridLayout()
        self.preset_grid.setSpacing(8)
        v.addLayout(self.preset_grid)
        self.preset_empty = QLabel("No preset messages are configured.")
        self.preset_empty.setStyleSheet(f"color:{S.MUTED};")
        v.addWidget(self.preset_empty)

        self.custom = QWidget()
        cv = QVBoxLayout(self.custom)
        cv.setContentsMargins(0, 14, 0, 0)
        cv.addWidget(section("Custom message"))
        self.al_text = QLineEdit()
        self.al_text.setPlaceholderText("Type a message")
        self.al_text.setMaxLength(200)
        self.al_text.returnPressed.connect(self._send_custom)
        cv.addWidget(self.al_text)
        lr = QHBoxLayout()
        self.level_box = QWidget()
        lb = QHBoxLayout(self.level_box)
        lb.setContentsMargins(0, 0, 0, 0)
        lb.setSpacing(0)
        self.level_group = QButtonGroup(self)
        self.level_buttons = {}
        for i, (key, label) in enumerate(((A.ALARM, "Alarm"), (A.NOTICE, "Notice"), (A.TEXT, "Text"))):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.level_group.addButton(b, i)
            self.level_buttons[key] = b
            lb.addWidget(b)
        self.level_buttons[A.NOTICE].setChecked(True)
        self.level_group.buttonToggled.connect(lambda *_: self._style_levels())
        lr.addWidget(self.level_box, 1)
        self.send_btn = QPushButton("  Send")
        self.send_btn.setIcon(S.icon("send", "white"))
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.clicked.connect(self._send_custom)
        lr.addWidget(self.send_btn)
        cv.addLayout(lr)
        v.addWidget(self.custom)
        v.addSpacing(14)
        v.addWidget(section("Recent"))
        self.hist_box = QVBoxLayout()
        self.hist_box.setSpacing(6)
        v.addLayout(self.hist_box)
        self.hist_empty = QLabel("No messages yet.")
        self.hist_empty.setStyleSheet(f"color:{S.MUTED};")
        v.addWidget(self.hist_empty)
        v.addStretch(1)
        self._style_levels()
        return scroll

    # ================================================================= config
    def reload_config(self):
        self.btn_settings.setVisible(not self.cfg.hide_settings())
        alerts_tab = bool(self.cfg.get("alerts_tab"))
        self.tabs.setVisible(alerts_tab)
        if not alerts_tab:
            self.tabs.setCurrentIndex(0)
        self.alert_box.setVisible(bool(self.cfg.get("alert_enabled")))
        self.custom.setVisible(bool(self.cfg.get("alert_free_text")))
        self.level_box.setVisible(self.cfg.get("alert_free_text_level") == "choose")
        self._build_presets()
        self._style_levels()

    def _build_presets(self):
        while self.preset_grid.count():
            w = self.preset_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        managed = self.cfg.alert_buttons_managed()
        presets = A.load_presets(self.cfg.policy, self.cfg.user_alert_buttons())
        self.preset_edit.setVisible(not managed)
        self.preset_empty.setText("No preset messages are configured." if managed else
                                  "No quick messages. Click Edit to add one.")
        self.preset_empty.setVisible(not presets)
        colors = {A.ALARM: S.TX, A.NOTICE: S.ACCENT_DARK, A.TEXT: S.SURFACE_HIGH}
        icons = {A.ALARM: "alert", A.NOTICE: "campaign", A.TEXT: "chat"}
        self.preset_buttons = []
        for i, p in enumerate(presets):
            label = p.label
            if p.target:
                label += "\n→ " + ("all channels" if p.target.lower() == A.TARGET_ALL else p.target)
            b = QPushButton(label)
            b.setIcon(S.icon(icons[p.level], "white"))
            b.setIconSize(QSize(18, 18))
            b.setMinimumHeight(64)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(f"QPushButton{{background:{colors[p.level]};color:white;border-radius:14px;"
                            f"font-size:15px;font-weight:700;padding:8px;}}"
                            f"QPushButton:disabled{{background:{S.SURFACE};color:{S.MUTED};}}")
            b.clicked.connect(lambda _=False, p=p: self._preset(p))
            if not managed:
                b.setContextMenuPolicy(Qt.CustomContextMenu)
                b.customContextMenuRequested.connect(lambda _pos, i=i: self._edit_presets(i))
                b.setToolTip("Right-click to edit")
            self.preset_grid.addWidget(b, i // 2, i % 2)
            self.preset_buttons.append(b)

    def _edit_presets(self, index: int | None = None):
        from .dialogs import AlertButtonsDialog

        if self.cfg.alert_buttons_managed():
            return
        d = AlertButtonsDialog(self, self.cfg, lambda: (self._build_presets(), self.refresh()), index)
        if index is not None:  # right-click on a button: straight to its editor
            QTimer.singleShot(0, lambda: d.edit_row(index))
        d.exec()

    def _custom_level(self):
        fixed = self.cfg.get("alert_free_text_level")
        if fixed != "choose":
            return A.parse_level(fixed, A.NOTICE)
        for k, b in self.level_buttons.items():
            if b.isChecked():
                return k
        return A.NOTICE

    def _style_levels(self):
        colors = {A.ALARM: S.TX, A.NOTICE: S.ACCENT_DARK, A.TEXT: S.OFFLINE}
        keys = list(self.level_buttons)
        for i, k in enumerate(keys):
            b = self.level_buttons[k]
            on = b.isChecked()
            rad = ("border-top-left-radius:10px;border-bottom-left-radius:10px;" if i == 0 else
                   "border-top-right-radius:10px;border-bottom-right-radius:10px;" if i == len(keys) - 1 else "")
            b.setStyleSheet(f"QPushButton{{background:{colors[k] if on else 'transparent'};"
                            f"color:{'white' if on else S.TEXT2};border:1px solid {colors[k] if on else S.DIVIDER};"
                            f"border-radius:0;{rad}padding:8px 6px;}}")
        lvl = self._custom_level()
        bg = {A.ALARM: S.TX, A.NOTICE: S.ACCENT_DARK, A.TEXT: S.ACCENT}[lvl]
        fg = "#1A0F00" if lvl == A.TEXT else "white"
        self.send_btn.setStyleSheet(f"QPushButton{{background:{bg};color:{fg};border-radius:10px;padding:9px 16px;}}"
                                    f"QPushButton:disabled{{background:{S.SURFACE};color:{S.MUTED};}}")
        self.send_btn.setIcon(S.icon("send", fg))

    # ================================================================= actions
    def _toggle_connection(self):
        if self.radio.snapshot_state() == OFFLINE:
            self._empty_clicked()
        else:
            self.radio.disconnect()

    def _empty_clicked(self):
        st = self.radio.snapshot()
        if st.state == RECONNECTING:
            self.radio.reconnect_now()
            return
        if st.state != OFFLINE:
            return
        srv = st.server or self.cfg.auto_connect_server()
        if srv is not None:
            fresh = self.cfg.find_server(srv.key) or srv
            self.radio.connect(fresh)
        else:
            self.ctl.show_servers()

    def _tg_clicked(self, item):
        tg = item.data(Qt.UserRole)
        if tg is not None:
            self.radio.select_talkgroup(tg)

    def _alert_fired(self):
        r = self.radio.send_alert(A.EMERGENCY_TEXT, A.ALARM)
        self._report_send(r, None)

    def _target_name(self, target):
        if target and target.lower() == A.TARGET_ALL:
            return "all channels"
        if target:
            return target
        cur = self.radio.snapshot().current
        return cur.name if cur else "—"

    def _preset(self, p):
        if p.confirm:
            q = ("Sound the alarm on every phone in {}?" if p.level == A.ALARM else "Send to {}?").format(
                self._target_name(p.target))
            if QMessageBox.question(self, "Radiomesh PTT", f"{q}\n\n{p.text}",
                                    QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
                return
        self._report_send(self.radio.send_alert(p.text, p.level, p.target), p.target)

    def _send_custom(self):
        text = self.al_text.text().strip()
        if not text:
            self.toast("Type a message first")
            return
        lvl = self._custom_level()
        if lvl == A.ALARM and QMessageBox.question(
                self, "Radiomesh PTT", f"Sound the alarm on every phone in {self._target_name('')}?\n\n{text}",
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        if self._report_send(self.radio.send_alert(text, lvl), ""):
            self.al_text.clear()

    def _report_send(self, r, target) -> bool:
        msgs = {"sent": f"Sent to {self._target_name(target or '')}",
                "too_soon": "Wait a moment before sending another alert",
                "offline": "Not connected", "no_target": f"Channel “{target}” isn't on this server",
                "empty": "Type a message first"}
        self.toast(msgs.get(r, "Couldn't send the message"))
        return r == "sent"

    def _tab_changed(self, i):
        self.pages.setCurrentIndex(i)
        if i == 1:
            self.radio.mark_read()

    def toast(self, text, ms=4000):
        self.footer.setText(text)
        self._toast_until = time.time() + ms / 1000

    # ================================================================= refresh
    def refresh(self):
        self.ctl.drain_events()
        s = self.radio.snapshot()
        srv = s.server
        self.title.setText(srv.display_name if srv else "Radiomesh PTT")
        st_text, st_kind = STATE_TEXT[s.state]
        self.subtitle.setText(f"{st_text} · {self.cfg.username}")
        online = s.state == ONLINE
        self.btn_power.setIcon(S.icon("power" if s.state != OFFLINE else "link",
                                      S.TEXT2 if s.state != OFFLINE else S.ACCENT))
        self.btn_power.setToolTip("Disconnect" if s.state != OFFLINE else "Connect")

        tx = online and s.talking_self
        rx = online and not tx and s.talker is not None
        badge = "tx" if tx else "rx" if rx else "on"

        # talkgroups
        sig = tuple((t.id, t.name, t.depth) for t in s.talkgroups)
        if sig != self._tg_sig:
            self._tg_sig = sig
            self.tg_list.clear()
            self._rows = {}
            for t in s.talkgroups:
                it = QListWidgetItem()
                it.setData(Qt.UserRole, t)
                row = TalkgroupRow(t.name, t.depth)
                it.setSizeHint(QSize(10, 52))
                self.tg_list.addItem(it)
                self.tg_list.setItemWidget(it, row)
                self._rows[t.id] = (it, row)
        cur_id = s.current.id if s.current else None
        for tid, (it, row) in self._rows.items():
            row.set_state(tid == cur_id, badge if tid == cur_id else "")
        if s.talkgroups:
            self.tg_stack.setCurrentIndex(0)
            if cur_id in self._rows and self._last_state != (cur_id,):
                self.tg_list.scrollToItem(self._rows[cur_id][0])
                self._last_state = (cur_id,)
        else:
            self.tg_stack.setCurrentIndex(1)
            if s.state == OFFLINE:
                if s.cert_problem is not None:
                    t = "Offline: the server's certificate isn't trusted.\n\nClick to review it."
                else:
                    t = f"Offline: {s.error}\n\nClick to try again." if s.error else "Offline. Click to connect."
            elif s.state == RECONNECTING:
                t = f"Connection lost: {s.error}\nRetrying… click to retry now." if s.error else "Reconnecting…"
            elif s.state == CONNECTING:
                t = "Connecting…"
            else:
                t = "No talkgroups on this server."
            self.tg_empty.setText(t)

        # LCD
        self.lcd_tg.setText(s.current.name if s.current else "—")
        if tx:
            self.lcd_state.set("TX", "tx")
            self.lcd_label.setText("YOU ARE TRANSMITTING")
            self._talker(self.cfg.username, S.TX)
        elif rx:
            self.lcd_state.set("RX", "rx")
            self.lcd_label.setText("TALKING NOW" + (f" ({s.talkers})" if s.talkers > 1 else ""))
            self._talker(s.talker, S.RX)
        else:
            self.lcd_state.set(st_text, st_kind)
            self.lcd_label.setText("TALKING NOW")
            self._talker("Channel clear" if online else "—", S.MUTED)
        if s.last_talker:
            ago = int(time.time() - s.last_talker_time)
            ago_s = f"{ago} sec. ago" if ago < 60 else f"{ago // 60} min. ago" if ago < 3600 else f"{ago // 3600} h ago"
            self.lcd_last.setText(f"Last: {s.last_talker} · {time.strftime('%H:%M:%S', time.localtime(s.last_talker_time))}"
                                  f" ({ago_s})")
        else:
            self.lcd_last.setText("Last: —")

        # PTT
        self.ptt.setEnabled(online)
        self.ptt.set_mode(PttButton.TRANSMIT if tx else PttButton.RECEIVE if rx else
                          PttButton.IDLE if online else PttButton.OFFLINE)
        self.alert_btn.setEnabled(online)

        # alerts tab
        self.al_target.setText((s.current.name if s.current else "—") if online else "Offline")
        for b in getattr(self, "preset_buttons", []):
            b.setEnabled(online)
        self.send_btn.setEnabled(online)
        hsig = (len(s.history), id(s.history[0]) if s.history else 0)
        if hsig != self._hist_sig:
            self._hist_sig = hsig
            for r in self._hist_rows:
                r.deleteLater()
            self._hist_rows = []
            for e in s.history[:50]:
                r = HistoryRow(e)
                self.hist_box.addWidget(r)
                self._hist_rows.append(r)
            self.hist_empty.setVisible(not s.history)
        if self.tabs.currentIndex() == 1 and s.unread and self.isActiveWindow():
            self.radio.mark_read()
        self.tabs.setTabText(1, f"Alerts  ●{s.unread}" if s.unread else "Alerts")

        self.banner.show_entry(s.alert)
        # footer: toast, or how to talk
        if time.time() > getattr(self, "_toast_until", 0):
            keys = []
            if self.cfg.get("space_ptt"):
                keys.append("Space")
            hk = self.cfg.get("ptt_hotkey")
            if hk:
                keys.append(self.ctl.hotkey_label(hk))
            hint = ("Hold " + " or ".join(keys) + " to talk") if keys else ""
            extra = self.ctl.status_extra()
            self.footer.setText(" · ".join(x for x in (hint, extra) if x))
        self.ptt.hint = ""
        self.ctl.update_tray(s, tx, rx)

    def _talker(self, text, color):
        self.lcd_talker.setText(text)
        self.lcd_talker.setStyleSheet(f"font-size:30px; font-weight:700; color:{color};")

    def _refresh_times(self):
        for r in self._hist_rows:
            r.refresh()

    # ================================================================= window
    def resizeEvent(self, e):
        super().resizeEvent(e)
        wide = self.width() > self.height() * 1.15
        if wide != getattr(self, "_wide", False):
            self._wide = wide
            self.radio_layout.setDirection(QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom)
            self.radio_layout.setStretch(0, 1 if wide else 6)
            self.radio_layout.setStretch(1, 1 if wide else 4)

    def closeEvent(self, e):
        if not self._quitting and self.cfg.get("minimize_to_tray") and QSystemTrayIcon.isSystemTrayAvailable():
            e.ignore()
            self.hide()
            self.ctl.tray_message("Radiomesh PTT is still running",
                                  "The radio stays connected. Use the tray icon to open or quit.")
            return
        self.ctl.quit()
        e.accept()

