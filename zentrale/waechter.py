"""Wächter für Mac und Linux: stoppt die Apps, wenn die Zentrale verschwindet.

Die Zentrale startet dieses Skript mit einer Leitung (stdin). Solange die
Zentrale lebt, bleibt die Leitung offen. Endet die Zentrale, egal wie (auch
abgestürzt oder hart beendet), schließt das Betriebssystem die Leitung, und
der Wächter stoppt alle Apps, die in logs/laufende-apps.json stehen.
Bei einem normalen Ende hat die Zentrale das schon selbst getan; die Liste
ist dann leer und der Wächter tut nichts.

Aufruf (nur durch die Zentrale):  python waechter.py <pfad zu laufende-apps.json>
"""

import json
import os
import signal
import sys
import time


def stoppen(liste_pfad, warten=6.0):
    try:
        with open(liste_pfad, encoding="utf-8") as datei:
            apps = json.load(datei)
    except (OSError, ValueError):
        return []
    gruppen = []
    for eintrag in apps.values():
        try:
            pid = int(eintrag["pid"])
            os.killpg(pid, signal.SIGTERM)  # jede App hat ihre eigene Prozessgruppe
            gruppen.append(pid)
        except (KeyError, TypeError, ValueError, ProcessLookupError, PermissionError):
            continue
    ende = time.time() + warten
    while gruppen and time.time() < ende:
        gruppen = [g for g in gruppen if _lebt(g)]
        time.sleep(0.2)
    for gruppe in gruppen:
        try:
            os.killpg(gruppe, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        with open(liste_pfad, "w", encoding="utf-8") as datei:
            json.dump({}, datei)
    except OSError:
        pass
    return list(apps)


def _lebt(gruppe):
    try:
        os.killpg(gruppe, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def main():
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        while sys.stdin.buffer.read(1024):
            pass  # die Zentrale schickt nichts; wir warten nur auf das Ende der Leitung
    except OSError:
        pass
    stoppen(sys.argv[1])


if __name__ == "__main__":
    main()
