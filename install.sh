#!/bin/bash
# Install (or update) KDE Time Tracker for the current user. Run with --uninstall to remove.
set -e
cd "$(dirname "$0")"

DAEMON_BIN="$HOME/.local/bin/kde-time-tracker-daemon"
AUTOSTART="$HOME/.config/autostart/kde-time-tracker.desktop"
PLASMOID_ID="org.mrfrederic.timetracker"

# v1 (standalone tray app) leftovers
OLD_BIN="$HOME/.local/bin/kde-time-tracker"
OLD_DESKTOP="$HOME/.local/share/applications/kde-time-tracker.desktop"

if [[ "$1" == "--uninstall" ]]; then
    pkill -f "$DAEMON_BIN" 2>/dev/null || true
    pkill -f "$OLD_BIN" 2>/dev/null || true
    kpackagetool6 -t Plasma/Applet -r "$PLASMOID_ID" 2>/dev/null || true
    rm -f "$DAEMON_BIN" "$AUTOSTART" "$OLD_BIN" "$OLD_DESKTOP"
    echo "Uninstalled. Your data is kept in ~/.local/share/kde-time-tracker/ — delete it manually if unwanted."
    echo "Restart plasmashell (log out/in, or: systemctl --user restart plasma-plasmashell) to drop the widget."
    exit 0
fi

python -c "import PySide6" 2>/dev/null || {
    echo "Missing dependency: PySide6. Install it with:  sudo pacman -S pyside6"
    exit 1
}

# clean up v1 if present
pkill -f "$OLD_BIN" 2>/dev/null || true
rm -f "$OLD_BIN" "$OLD_DESKTOP"

install -Dm755 timetrackerd.py "$DAEMON_BIN"

mkdir -p "$(dirname "$AUTOSTART")"
cat > "$AUTOSTART" <<EOF
[Desktop Entry]
Type=Application
Name=KDE Time Tracker daemon
Comment=Backend for the Time Tracker Plasma widget
Exec=$DAEMON_BIN
Icon=chronometer
NoDisplay=true
EOF

kpackagetool6 -t Plasma/Applet -u plasmoid 2>/dev/null \
    || kpackagetool6 -t Plasma/Applet -i plasmoid

# restart daemon so updates take effect
pkill -f "$DAEMON_BIN" 2>/dev/null && sleep 1 || true
nohup "$DAEMON_BIN" >/dev/null 2>&1 &

# plasmashell only picks up new/updated widgets after a restart
echo "Restarting plasmashell to load the widget (your desktop will blink briefly)..."
systemctl --user restart plasma-plasmashell.service

echo "Installed — the Time Tracker widget is in your system tray."
echo "If it's hidden, click the tray's arrow or enable it under System Tray Settings > Entries."
echo "To update later:  git pull && ./install.sh"
