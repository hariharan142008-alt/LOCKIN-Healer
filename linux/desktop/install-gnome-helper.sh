#!/bin/sh
set -eu
SOURCE=$(CDPATH= cd -- "$(dirname -- "$0")/gnome-extension" && pwd)
TARGET="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/lockin-activity@local"
if [ -e "$TARGET" ]; then
  printf '%s\n' "Helper already exists at $TARGET. Remove or update it manually after inspection."
  exit 1
fi
mkdir -p "$TARGET"
cp "$SOURCE/metadata.json" "$SOURCE/extension.js" "$TARGET/"
printf '%s\n' 'Helper installed. On GNOME Wayland, log out and back in, then run:' '  gnome-extensions enable lockin-activity@local'
