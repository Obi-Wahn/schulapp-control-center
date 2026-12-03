#!/bin/sh
# Startet die Schulapp-Zentrale auf dem Mac: im Finder doppelklicken
# (beim ersten Mal: Rechtsklick → Öffnen).
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 wurde nicht gefunden."
    echo "Bitte von https://www.python.org/downloads/ installieren und diese Datei danach erneut öffnen."
    read -r _
    exit 1
fi
exec python3 starten.py "$@"
