#!/bin/sh
# Startet die Schulapp-Zentrale unter Linux: im Terminal ./starten-linux.sh
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 wurde nicht gefunden. Unter Debian und Ubuntu: sudo apt install python3"
    exit 1
fi
exec python3 starten.py "$@"
