#!/usr/bin/env bash
set -euo pipefail

APP_ID="local.edifier.W830NB"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET="${XDG_DATA_HOME:-$HOME/.local/share}/applications/$APP_ID.desktop"

if [[ "${1:-}" == "--uninstall" ]]; then
    rm -f "$TARGET"
    echo "removed $TARGET"
    exit 0
fi

mkdir -p "$(dirname "$TARGET")"

# The file name must equal the GTK application_id in w830nb_gui.py, otherwise
# GNOME on Wayland cannot match the running window to this launcher entry.
cat > "$TARGET" <<EOF
[Desktop Entry]
Type=Application
Name=Edifier W830NB
Comment=Battery, firmware and EQ status for the Edifier W830NB
Exec=/usr/bin/python3 "$APP_DIR/w830nb_gui.py"
Path=$APP_DIR
Icon=audio-headphones
Terminal=false
Categories=AudioVideo;Audio;
Keywords=edifier;headphone;bluetooth;battery;eq;
StartupNotify=true
EOF

if command -v desktop-file-validate >/dev/null; then
    desktop-file-validate "$TARGET"
fi
if command -v update-desktop-database >/dev/null; then
    update-desktop-database "$(dirname "$TARGET")"
fi

echo "installed $TARGET"
