#!/bin/bash
# Install (or update) KDE Time Tracker for the current user. Run with --uninstall to remove.
set -e
cd "$(dirname "$0")"

BIN="$HOME/.local/bin/kde-time-tracker"
DESKTOP="$HOME/.local/share/applications/kde-time-tracker.desktop"
AUTOSTART="$HOME/.config/autostart/kde-time-tracker.desktop"

if [[ "$1" == "--uninstall" ]]; then
    pkill -f "$BIN" 2>/dev/null || true
    rm -f "$BIN" "$DESKTOP" "$AUTOSTART"
    echo "Uninstalled. Your data is kept in ~/.local/share/kde-time-tracker/ — delete it manually if unwanted."
    exit 0
fi

python -c "import PySide6" 2>/dev/null || {
    echo "Missing dependency: PySide6. Install it with:  sudo pacman -S pyside6"
    exit 1
}

install -Dm755 time_tracker.py "$BIN"

mkdir -p "$(dirname "$DESKTOP")" "$(dirname "$AUTOSTART")"
cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=KDE Time Tracker
Comment=Track time spent on ad-hoc jobs from the system tray
Exec=$BIN
Icon=chronometer
Categories=Utility;
EOF
cp "$DESKTOP" "$AUTOSTART"

# restart if already running, so updates take effect
pkill -f "$BIN" 2>/dev/null && sleep 1 || true
nohup "$BIN" >/dev/null 2>&1 &

echo "Installed and running — look for the stopwatch icon in your system tray."
echo "It will auto-start on login. To update later:  git pull && ./install.sh"
