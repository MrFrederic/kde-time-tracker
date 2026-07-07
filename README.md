# KDE Time Tracker

A native Plasma system-tray widget for tracking time on ad-hoc jobs, with
automatic recording, idle/lock-aware pausing, a 30-minute attention nudge,
daily reset at 04:00, and per-day history. Follows your Plasma color scheme
and icon theme automatically.

## Architecture

Two thin pieces:

- **`timetrackerd.py`** — a headless backend daemon (PySide6, no GUI) that owns
  all logic: recording, warnings, lock/sleep pausing via DBus, daily reset,
  history, notifications. It exposes everything on the session bus as
  `org.mrfrederic.TimeTracker` (JSON state in/out).
- **`plasmoid/`** — a QML-only Plasma applet that lives in the system tray and
  renders daemon state. All theming is native (Kirigami/PlasmaComponents),
  including the popup and the warning color.

## Install

```sh
git clone https://github.com/MrFrederic/kde-time-tracker.git
cd kde-time-tracker
./install.sh
```

Requires only `pyside6` (`sudo pacman -S pyside6`) and Plasma 6.4+.
The installer sets up the daemon (with autostart), installs the widget, and
restarts plasmashell so it appears in the tray.

## Update

```sh
cd kde-time-tracker
git pull && ./install.sh
```

## Uninstall

```sh
./install.sh --uninstall
```

## Usage

- **Click the tray icon** to open the job list. Click a job's play button to
  start/stop recording it (one job at a time).
- **Adjust** any job with the `-15 / -1 / +1 / +15` minute buttons (never below 0:00).
- While recording, the tray shows the job's time (`H:MM`, rounded to 5 min);
  hover for the job name.
- Every **30 minutes** of continuous recording the tray time turns to your
  theme's warning color — click it to confirm you're still working. Ignore it
  for 10 minutes and recording stops with a notification.
- **Lock/sleep pauses** recording; unlock/wake resumes it (with a notification).
  Shutting down stops recording.
- Timers **reset daily at 04:00**; finished days land in **History**
  (clock button in the popup header).

Data is stored in `~/.local/share/kde-time-tracker/data.json`. The DBus API is
scriptable, e.g.:

```sh
qdbus6 org.mrfrederic.TimeTracker / GetState
qdbus6 org.mrfrederic.TimeTracker / StartJob "some job"
```
