#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/lockin-focus.desktop"
if [ -e "$AUTOSTART" ]; then
  printf '%s\n' "Autostart entry already exists: $AUTOSTART"
  exit 1
fi
mkdir -p "$(dirname "$AUTOSTART")"
python3 - "$ROOT/lockin.py" "$AUTOSTART" <<'PY'
import pathlib,sys
path=sys.argv[1]
# Desktop Entry Exec escaping: quote paths, escaping backslash and double quote.
quoted='"'+path.replace('\\','\\\\').replace('"','\\"').replace('`','\\`').replace('$','\\$')+'"'
pathlib.Path(sys.argv[2]).write_text('[Desktop Entry]\nType=Application\nName=LOCKIN Companion\nExec=/usr/bin/python3 '+quoted+'\nTerminal=false\nX-GNOME-Autostart-enabled=true\n')
PY
printf '%s\n' "LOCKIN companion will start after login. To undo, delete: $AUTOSTART"
