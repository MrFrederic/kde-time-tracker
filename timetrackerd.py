#!/usr/bin/env python3
"""timetrackerd — backend daemon for KDE Time Tracker.

Owns all tracking logic (recording, warnings, lock/sleep pausing, daily reset,
history, notifications) and exposes it on the session bus as
org.mrfrederic.TimeTracker. The Plasma widget is a thin client over this API.

DBus API (all methods return the full state as a JSON string):
  GetState() / StartJob(name) / StopJob() / AddJob(name) / RemoveJob(name)
  RenameJob(old, new) / AdjustJob(name, minutes) / DismissWarning()
  signal StateChanged(json)
"""
import json
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

DATA_DIR = Path.home() / ".local/share/kde-time-tracker"
DATA_FILE = DATA_DIR / "data.json"
SERVICE = "org.mrfrederic.TimeTracker"
RESET_HOUR = 4            # daily reset at 04:00 local time
WARN_AFTER = 30 * 60      # attention state after 30 min continuous recording
AUTOSTOP_AFTER = 10 * 60  # auto-stop 10 min after unattended warning


# --- pure helpers (covered by --selftest) ---

def day_key(now=None):
    """Logical day: the date, shifted so days roll over at RESET_HOUR."""
    now = now or datetime.now()
    return (now - timedelta(hours=RESET_HOUR)).strftime("%Y-%m-%d")


def adjust(seconds, minutes):
    """Manual +/- adjustment, clamped at zero."""
    return max(0, seconds + minutes * 60)


def selftest():
    assert day_key(datetime(2026, 7, 7, 3, 59)) == "2026-07-06"
    assert day_key(datetime(2026, 7, 7, 4, 0)) == "2026-07-07"
    assert adjust(60, -15) == 0            # cannot go negative
    assert adjust(0, 1) == 60
    print("selftest ok")


if "--selftest" in sys.argv:
    selftest()
    sys.exit(0)


from PySide6.QtCore import (ClassInfo, QCoreApplication, QLockFile, QObject,
                            QTimer, Signal, Slot, SLOT)
from PySide6.QtDBus import QDBusConnection


def notify(title, body):
    # ponytail: notify-send instead of raw DBus marshalling; libnotify ships with every Plasma install
    subprocess.Popen(["notify-send", "-a", "Time Tracker", "-i", "chronometer", title, body])


@ClassInfo({"D-Bus Interface": SERVICE})
class Tracker(QObject):
    StateChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self.jobs = {}        # name -> accumulated seconds (float) for current day
        self.history = {}     # "YYYY-MM-DD" -> {name: seconds}
        self.day = day_key()
        self.active = None
        self.paused = False
        self.continuous = 0.0
        self.warning = False
        self.warn_elapsed = 0.0
        self.last_tick = time.monotonic()
        self.save_countdown = 30
        self.load()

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

    # --- persistence ---

    def load(self):
        try:
            d = json.loads(DATA_FILE.read_text())
        except (OSError, ValueError):
            return
        self.jobs = {k: float(v) for k, v in d.get("jobs", {}).items()}
        self.history = d.get("history", {})
        if d.get("day") != self.day:      # daemon was off across a 04:00 boundary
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
                    self._stop()
                    notify("Recording stopped", f"“{job}” auto-stopped after an unattended warning.")
            elif self.continuous >= WARN_AFTER:
                self.warning = True
                self.warn_elapsed = 0.0
            self.StateChanged.emit(self.state_json())
        self.save_countdown -= 1
        if self.save_countdown <= 0:
            self.save_countdown = 30
            self.save()

    def _stop(self):
        self.active = None
        self.paused = False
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
            self.changed()

    def resume_recording(self):
        if self.active and self.paused:
            self.paused = False
            self.last_tick = time.monotonic()
            notify("Recording resumed", f"“{self.active}” is recording again.")
            self.changed()

    # --- DBus API ---

    def state_json(self):
        return json.dumps({
            "day": self.day,
            "active": self.active or "",
            "paused": self.paused,
            "warning": self.warning,
            "jobs": [{"name": n, "seconds": int(s)} for n, s in self.jobs.items()],
            "history": [{"day": d, "total": sum(js.values()),
                         "jobs": [{"name": n, "seconds": s} for n, s in js.items()]}
                        for d, js in sorted(self.history.items(), reverse=True)],
        })

    def changed(self):
        self.save()
        s = self.state_json()
        self.StateChanged.emit(s)
        return s

    @Slot(result=str)
    def GetState(self):
        return self.state_json()

    @Slot(str, result=str)
    def StartJob(self, name):
        if name in self.jobs:
            self.active = name
            self.paused = False
            self.continuous = 0.0
            self.warning = False
        return self.changed()

    @Slot(result=str)
    def StopJob(self):
        self._stop()
        return self.changed()

    @Slot(str, result=str)
    def AddJob(self, name):
        name = name.strip()
        if name and name not in self.jobs:
            self.jobs[name] = 0.0
        return self.changed()

    @Slot(str, result=str)
    def RemoveJob(self, name):
        if name in self.jobs:
            if self.active == name:
                self._stop()
            del self.jobs[name]
        return self.changed()

    @Slot(str, str, result=str)
    def RenameJob(self, old, new):
        new = new.strip()
        if old in self.jobs and new and new not in self.jobs:
            self.jobs = {new if k == old else k: v for k, v in self.jobs.items()}
            if self.active == old:
                self.active = new
        return self.changed()

    @Slot(str, str, result=str)
    def AdjustJob(self, name, minutes):
        # ponytail: minutes arrives as a string — QML numbers are doubles and
        # QtDBus signature matching would reject them against an int slot
        try:
            delta = int(minutes)
        except ValueError:
            delta = 0
        if name in self.jobs and delta:
            self.jobs[name] = adjust(self.jobs[name], delta)
        return self.changed()

    @Slot(result=str)
    def DismissWarning(self):
        self.warning = False
        self.continuous = 0.0
        return self.changed()


def main():
    app = QCoreApplication(sys.argv)
    app.setApplicationName("timetrackerd")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(DATA_DIR / "daemon.lock"))
    if not lock.tryLock(100):
        print("timetrackerd is already running")
        return 1
    bus = QDBusConnection.sessionBus()
    if not bus.registerService(SERVICE):
        print(f"could not register {SERVICE}: {bus.lastError().message()}")
        return 1
    tracker = Tracker()
    bus.registerObject("/", tracker,
                       QDBusConnection.RegisterOption.ExportAllSlots
                       | QDBusConnection.RegisterOption.ExportAllSignals)
    app.aboutToQuit.connect(tracker.save)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: app.quit())
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
