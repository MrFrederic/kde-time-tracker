# KDE Time Tracker

A tiny system-tray time tracker for KDE Plasma. Track time on ad-hoc jobs with
automatic recording, idle/lock-aware pausing, a 30-minute attention nudge,
daily reset at 04:00, and per-day history. Follows your Plasma color scheme
and icon theme automatically.

## Install

```sh
git clone https://github.com/MrFrederic/kde-time-tracker.git
cd kde-time-tracker
./install.sh
```

Requires only `pyside6` (`sudo pacman -S pyside6`). The app installs to
`~/.local/bin`, starts immediately, and auto-starts on login.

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

- **Click the tray icon** to open the job list. Click a job to start/stop
  recording it (one job at a time).
- **Adjust** any job with the `-15m / -1m / +1m / +15m` buttons (never below 0:00).
- While recording, the tray shows the job's time (`H:MM`, rounded to 5 min);
  hover for the job name.
- Every **30 minutes** of continuous recording the tray time turns to your
  theme's warning color — click it to confirm you're still working. Ignore it
  for 10 minutes and recording stops with a notification.
- **Lock/sleep pauses** recording; unlock/wake resumes it (with a notification).
  Shutting down stops recording.
- Timers **reset daily at 04:00**; finished days land in **History**
  (right-click the tray icon, or the clock button in the job list).

Data is stored in `~/.local/share/kde-time-tracker/data.json`.
