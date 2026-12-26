#!/bin/sh
# Copyright 2026 Rayyan Ansari
# SPDX-License-Identifier: Apache-2.0
# Usage: ./install.sh [--uninstall]
set -eu
bin="$HOME/.local/bin/claude-restore"
entry="$HOME/.config/autostart/claude-restore.desktop"
if [ "${1:-}" = "--uninstall" ]; then
    rm -f "$bin" "$entry"
    echo "Removed."
    exit 0
fi
mkdir -p "${bin%/*}" "${entry%/*}"
install -m 755 "$(dirname "$0")/claude-restore" "$bin"
cat > "$entry" <<EOF
[Desktop Entry]
Type=Application
Name=Claude Restore
Comment=Reopen Claude Code chats cut off by a crash or power loss
Exec="$bin"
EOF
echo "Installed. It runs at your next login."
