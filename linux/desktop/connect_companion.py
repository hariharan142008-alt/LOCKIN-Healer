#!/usr/bin/python3
"""Register a native messaging host for a user-provided Chrome extension ID."""
import json
import os
import pathlib
import re
import sys

if len(sys.argv) != 2 or not re.fullmatch('[a-p]{32}', sys.argv[1]):
    sys.exit('Usage: python3 connect_companion.py <32-character Chrome extension ID>')
host = pathlib.Path(__file__).resolve().parent / 'native_host.py'
if not host.is_file() or not os.access(host, os.X_OK):
    sys.exit('Native host missing or not executable.')
target = pathlib.Path.home() / '.config/google-chrome/NativeMessagingHosts/com.lockin.focus.json'
target.parent.mkdir(parents=True, exist_ok=True)
if target.exists():
    sys.exit('LOCKIN native host already exists. Inspect it before changing it: ' + str(target))
manifest = {'name':'com.lockin.focus','description':'LOCKIN local usage companion','path':str(host),'type':'stdio','allowed_origins':['chrome-extension://' + sys.argv[1] + '/']}
target.write_text(json.dumps(manifest, indent=2) + '\n')
print('Connected. Restart Chrome and open a tracked page. Manifest:', target)
