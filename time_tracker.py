#!/usr/bin/env python3
"""KDE Time Tracker — Plasma tray app for tracking time on ad-hoc jobs.

Single file, PySide6 only. Data lives in ~/.local/share/kde-time-tracker/data.json.
"""
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

DATA_DIR = Path.home() / ".local/share/kde-time-tracker"
DATA_FILE = DATA_DIR / "data.json"
RESET_HOUR = 4          # daily reset at 04:00 local time
WARN_AFTER = 30 * 60    # attention state after 30 min continuous recording
AUTOSTOP_AFTER = 10 * 60  # auto-stop 10 min after unattended warning
ADJUST_STEPS = (-15, -1, +1, +15)  # minutes


# --- pure helpers (covered by --selftest) ---

def day_key(now=None):
    """Logical day: the date, shifted so days roll over at RESET_HOUR."""
    now = now or datetime.now()
    return (now - timedelta(hours=RESET_HOUR)).strftime("%Y-%m-%d")


def fmt_hm(seconds):
    """H:MM of whole accumulated minutes."""
    m = int(seconds) // 60
    return f"{m // 60}:{m % 60:02d}"


def fmt_hm5(seconds):
    """H:MM rounded to the nearest 5 minutes (tray display)."""
    m = round(seconds / 300) * 5
    return f"{m // 60}:{m % 60:02d}"


def adjust(seconds, minutes):
    """Manual +/- adjustment, clamped at zero."""
    return max(0, seconds + minutes * 60)


def selftest():
    assert day_key(datetime(2026, 7, 7, 3, 59)) == "2026-07-06"
    assert day_key(datetime(2026, 7, 7, 4, 0)) == "2026-07-07"
    assert fmt_hm(0) == "0:00"
    assert fmt_hm(3659) == "1:00"          # 60 whole minutes
    assert fmt_hm(2 * 3600 + 5 * 60) == "2:05"
    assert fmt_hm5(0) == "0:00"
    assert fmt_hm5(4 * 60) == "0:05"       # rounds up to nearest 5
    assert fmt_hm5(65 * 60) == "1:05"
    assert adjust(60, -15) == 0            # cannot go negative
    assert adjust(0, 1) == 60
    print("selftest ok")


if "--selftest" in sys.argv:
    selftest()
    sys.exit(0)


import os

if os.environ.get("XDG_SESSION_TYPE") == "wayland":
    # ponytail: Wayland ignores client-side window positioning; run via Xwayland
    # so the popup can anchor to the tray icon. Theming/SNI tray are unaffected.
    os.environ["QT_QPA_PLATFORM"] = "xcb"

from PySide6.QtCore import QEvent, QLockFile, QSettings, Qt, QTimer, Slot, SLOT
from PySide6.QtDBus import QDBusConnection
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap, QCursor, QAction
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)


def notify(title, body):
    # ponytail: notify-send instead of raw DBus marshalling; libnotify ships with every Plasma install
    subprocess.Popen(["notify-send", "-a", "Time Tracker", "-i", "chronometer", title, body])


def negative_color(fallback):
    """Warning color from the active KDE color scheme, not hardcoded red."""
    v = QSettings(str(Path.home() / ".config/kdeglobals"), QSettings.Format.IniFormat) \
        .value("Colors:Window/ForegroundNegative")
    if v:
        parts = v if isinstance(v, list) else str(v).split(",")
        try:
            return QColor(*(int(p) for p in parts[:3]))
        except ValueError:
            pass
    return fallback


class Tracker(QWidget):
    """Owns state + tray icon; doubles as the QObject needed for DBus slots."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.jobs = {}        # name -> accumulated seconds (float) for current day
        self.history = {}     # "YYYY-MM-DD" -> {name: seconds}
        self.day = day_key()
        self.active = None
        self.paused = False
        self.continuous = 0.0
        self.warning = False
        self.warn_elapsed = 0.0
        self.window = None
        self.last_tick = time.monotonic()
        self.save_countdown = 30
        self.last_icon_state = None
        self.load()

        self.tray = QSystemTrayIcon()
        menu = QMenu()
        menu.addAction(QAction("History", menu, triggered=self.show_history))
        menu.addAction(QAction("Quit", menu, triggered=app.quit))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_tray_activated)
        self.refresh_tray()
        self.tray.show()

        # lock/unlock pauses/resumes recording
        QDBusConnection.sessionBus().connect(
            "org.freedesktop.ScreenSaver", "/ScreenSaver",
            "org.freedesktop.ScreenSaver", "ActiveChanged",
            self, SLOT("onLockChanged(bool)"))
        # sleep/wake likewise
        QDBusConnection.systemBus().connect(
            "org.freedesktop.login1", "/org/freedesktop/login1",
            "org.freedesktop.login1.Manager", "PrepareForSleep",
            self, SLOT("onPrepareForSleep(bool)"))

        self.timer = QTimer(self, interval=1000, timeout=self.tick)
        self.timer.start()
        app.aboutToQuit.connect(self.save)

    # --- persistence ---

    def load(self):
        try:
            d = json.loads(DATA_FILE.read_text())
        except (OSError, ValueError):
            return
        self.jobs = {k: float(v) for k, v in d.get("jobs", {}).items()}
        self.history = d.get("history", {})
        if d.get("day") != self.day:      # app was off across a 04:00 boundary
            self.archive_day(d.get("day"))
        # deliberately no active job on startup: shutdown stops recording

    def save(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        DATA_FILE.write_text(json.dumps({
            "day": self.day,
            "jobs": {k: int(v) for k, v in self.jobs.items()},
            "history": self.history,
        }, indent=1))

    def archive_day(self, old_day=None):
        done = {k: int(v) for k, v in self.jobs.items() if int(v) > 0}
        if done:
            self.history[old_day or self.day] = done
        self.jobs = {k: 0.0 for k in self.jobs}
        self.day = day_key()
        self.save()

    # --- recording ---

    def tick(self):
        now = time.monotonic()
        dt = min(now - self.last_tick, 60)  # ponytail: clamp gaps if a lock/sleep signal was missed
        self.last_tick = now
        if self.day != day_key():
            self.archive_day()
        if self.active and not self.paused:
            self.jobs[self.active] += dt
            self.continuous += dt
            if self.warning:
                self.warn_elapsed += dt
                if self.warn_elapsed >= AUTOSTOP_AFTER:
                    job = self.active
                    self.stop()
                    notify("Recording stopped", f"“{job}” auto-stopped after an unattended warning.")
            elif self.continuous >= WARN_AFTER:
                self.warning = True
                self.warn_elapsed = 0.0
        self.save_countdown -= 1
        if self.save_countdown <= 0:
            self.save_countdown = 30
            self.save()
        self.refresh_tray()
        if self.window and self.window.isVisible():
            self.window.refresh_times()

    def start(self, name):
        self.active = name
        self.paused = False
        self.continuous = 0.0
        self.warning = False
        self.refresh_tray()

    def stop(self):
        self.active = None
        self.paused = False
        self.warning = False
        self.continuous = 0.0
        self.save()
        self.refresh_tray()

    def dismiss_warning(self):
        self.warning = False
        self.continuous = 0.0

    @Slot(bool)
    def onLockChanged(self, locked):
        if locked:
            self.pause_recording()
        else:
            self.resume_recording()

    @Slot(bool)
    def onPrepareForSleep(self, going_down):
        if going_down:
            self.pause_recording()
        else:
            self.resume_recording()

    def pause_recording(self):
        if self.active and not self.paused:
            self.paused = True
            self.save()

    def resume_recording(self):
        if self.active and self.paused:
            self.paused = False
            self.last_tick = time.monotonic()
            notify("Recording resumed", f"“{self.active}” is recording again.")

    # --- tray ---

    def on_tray_activated(self, reason):
        if reason != QSystemTrayIcon.ActivationReason.Trigger:
            return
        if self.warning:
            self.dismiss_warning()
            self.refresh_tray()
            return
        if self.window and self.window.isVisible():
            self.window.close()
        elif not self.window or time.monotonic() - self.window.closed_at > 0.3:
            # the grace period keeps a tray click from closing (focus loss) and instantly reopening
            self.window = JobsWindow(self, self.popup_anchor())
            self.window.show()
            self.window.activateWindow()

    def popup_anchor(self):
        r = self.tray.geometry()
        if not r.isEmpty():
            return r.center()
        # ponytail: SNI reports no icon geometry and Xwayland can't see the Wayland
        # cursor, so assume the tray sits at the work area's bottom-right corner —
        # true for standard panels; revisit if a top/left panel layout ever matters
        return QApplication.primaryScreen().availableGeometry().bottomRight()

    def refresh_tray(self):
        if not self.active:
            state = ("idle",)
            if state != self.last_icon_state:
                self.tray.setIcon(QIcon.fromTheme("chronometer", QIcon.fromTheme("clock")))
                self.tray.setToolTip("Time Tracker — no job recording")
        else:
            text = fmt_hm5(self.jobs[self.active])
            state = (text, self.warning, self.paused)
            if state != self.last_icon_state:
                self.tray.setIcon(self.time_icon(text))
                tip = f"{self.active} — {text}"
                if self.paused:
                    tip += " (paused)"
                if self.warning:
                    tip += " — click to keep recording!"
                self.tray.setToolTip(tip)
        self.last_icon_state = state

    def time_icon(self, text):
        # ponytail: job name lives in the tooltip; a square tray slot only fits H:MM
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        color = self.app.palette().windowText().color()
        if self.warning:
            color = negative_color(color)
        p.setPen(color)
        font = QFont(self.app.font().family(), weight=QFont.Weight.Bold)
        for px in range(34, 10, -2):
            font.setPixelSize(px)
            if QFontMetrics(font).horizontalAdvance(text) <= 62:
                break
        p.setFont(font)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, text)
        p.end()
        return QIcon(pm)

    def show_history(self):
        dlg = QDialog(None)
        dlg.setWindowTitle("Time Tracker — History")
        tree = QTreeWidget()
        tree.setHeaderLabels(["Day / Job", "Time"])
        tree.setRootIsDecorated(True)
        for day in sorted(self.history, reverse=True):
            top = QTreeWidgetItem([day, fmt_hm(sum(self.history[day].values()))])
            for name, secs in self.history[day].items():
                top.addChild(QTreeWidgetItem([name, fmt_hm(secs)]))
            tree.addTopLevelItem(top)
            top.setExpanded(True)
        tree.resizeColumnToContents(0)
        lay = QVBoxLayout(dlg)
        lay.addWidget(tree)
        dlg.resize(420, 480)
        dlg.exec()


class JobsWindow(QFrame):
    """Applet-style popup: frameless, anchored to the tray click, closes on focus loss."""

    def __init__(self, tracker, anchor):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Time Tracker")
        self.setFrameStyle(QFrame.Shape.StyledPanel | QFrame.Shadow.Raised)
        self.t = tracker
        self.closed_at = 0.0
        self.outer = QVBoxLayout(self)
        self.body = None
        self.time_labels = {}
        self.rebuild()
        # clamp into the work area; the panel is excluded, so it sits flush beside it
        avail = (QApplication.screenAt(anchor) or QApplication.primaryScreen()).availableGeometry()
        x = min(max(anchor.x() - self.width() // 2, avail.left() + 4), avail.right() - self.width() - 4)
        y = min(max(anchor.y() - self.height() // 2, avail.top() + 4), avail.bottom() - self.height() - 4)
        self.move(x, y)

    def changeEvent(self, event):
        if (event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow()
                and QApplication.activeModalWidget() is None):
            self.close()
        super().changeEvent(event)

    def closeEvent(self, event):
        self.closed_at = time.monotonic()
        super().closeEvent(event)

    def rebuild(self):
        if self.body:
            self.body.deleteLater()
        self.time_labels = {}
        self.body = QWidget()
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        for name in self.t.jobs:
            lay.addLayout(self.job_row(name))
        if not self.t.jobs:
            lay.addWidget(QLabel("No jobs yet — add one below."))
        bottom = QHBoxLayout()
        new_edit = QLineEdit(placeholderText="New job name…")
        new_edit.returnPressed.connect(lambda: self.add_job(new_edit))
        add_btn = QToolButton(icon=QIcon.fromTheme("list-add"))
        add_btn.clicked.connect(lambda: self.add_job(new_edit))
        hist_btn = QToolButton(icon=QIcon.fromTheme("view-history", QIcon.fromTheme("document-open-recent")),
                               toolTip="History")
        hist_btn.clicked.connect(self.t.show_history)
        bottom.addWidget(new_edit)
        bottom.addWidget(add_btn)
        bottom.addWidget(hist_btn)
        lay.addLayout(bottom)
        self.outer.addWidget(self.body)
        self.adjustSize()

    def job_row(self, name):
        row = QHBoxLayout()
        recording = self.t.active == name
        btn = QPushButton(name, checkable=True, checked=recording)
        btn.setIcon(QIcon.fromTheme("media-playback-stop" if recording else "media-playback-start"))
        btn.clicked.connect(lambda: self.toggle(name))
        btn.setMinimumWidth(140)
        row.addWidget(btn, 1)
        label = QLabel(fmt_hm(self.t.jobs[name]))
        label.setMinimumWidth(44)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.time_labels[name] = label
        row.addWidget(label)
        for step in ADJUST_STEPS:
            b = QToolButton(text=f"{step:+d}m")
            b.clicked.connect(lambda _=False, s=step: self.adjust(name, s))
            row.addWidget(b)
        ren = QToolButton(icon=QIcon.fromTheme("edit-rename", QIcon.fromTheme("document-edit")), toolTip="Rename")
        ren.clicked.connect(lambda: self.rename(name))
        row.addWidget(ren)
        rm = QToolButton(icon=QIcon.fromTheme("edit-delete"), toolTip="Delete")
        rm.clicked.connect(lambda: self.delete(name))
        row.addWidget(rm)
        return row

    def refresh_times(self):
        for name, label in self.time_labels.items():
            if name in self.t.jobs:
                label.setText(fmt_hm(self.t.jobs[name]))

    def toggle(self, name):
        if self.t.active == name:
            self.t.stop()
        else:
            self.t.start(name)
        self.rebuild()

    def adjust(self, name, minutes):
        self.t.jobs[name] = adjust(self.t.jobs[name], minutes)
        self.refresh_times()
        self.t.refresh_tray()
        self.t.save()

    def add_job(self, edit):
        name = edit.text().strip()
        if name and name not in self.t.jobs:
            self.t.jobs[name] = 0.0
            self.t.save()
        edit.clear()
        self.rebuild()

    def rename(self, name):
        new, ok = QInputDialog.getText(self, "Rename job", "New name:", text=name)
        new = new.strip()
        if not ok or not new or new == name or new in self.t.jobs:
            return
        self.t.jobs = {new if k == name else k: v for k, v in self.t.jobs.items()}
        if self.t.active == name:
            self.t.active = new
        self.t.save()
        self.rebuild()

    def delete(self, name):
        if QMessageBox.question(self, "Delete job", f"Delete “{name}” and its time for today?") \
                != QMessageBox.StandardButton.Yes:
            return
        if self.t.active == name:
            self.t.stop()
        del self.t.jobs[name]
        self.t.save()
        self.rebuild()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("kde-time-tracker")
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(str(Path(DATA_DIR) / "app.lock"))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not lock.tryLock(100):
        print("kde-time-tracker is already running")
        return 1
    tracker = Tracker(app)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
