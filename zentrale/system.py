"""Den Rechner selbst neu starten oder herunterfahren (Raspberry Pi / Linux).

Die Zentrale läuft als normaler Benutzer. pi-einrichten.sh legt dafür eine
sudo-Regel an, die genau zwei Befehle ohne Passwort erlaubt:

    /usr/bin/systemctl poweroff
    /usr/bin/systemctl reboot

Mehr darf die Zentrale nicht. Ohne diese Regel (und unter Windows und macOS)
gibt es die Knöpfe in der Verwaltung nicht.
"""

import os
import shutil
import subprocess
import sys

SYSTEMCTL = "/usr/bin/systemctl"
BEFEHLE = {"herunterfahren": "poweroff", "neustarten": "reboot"}
MODELL_DATEI = "/proc/device-tree/model"


def befehl(aktion):
    """Die Befehlszeile für eine Aktion, genau so, wie sie in der sudo-Regel steht."""
    if aktion not in BEFEHLE:
        raise ValueError("Unbekannte Aktion.")
    return ["sudo", "-n", SYSTEMCTL, BEFEHLE[aktion]]


def verfuegbar():
    """True, wenn sudo beide Befehle ohne Passwort erlaubt (nur unter Linux)."""
    if not sys.platform.startswith("linux") or not os.path.exists(SYSTEMCTL) or not shutil.which("sudo"):
        return False
    for aktion in BEFEHLE:
        # „sudo -n -l befehl“ prüft nur, ob der Befehl erlaubt wäre, und führt nichts aus
        zeile = befehl(aktion)
        try:
            ergebnis = subprocess.run(zeile[:2] + ["-l"] + zeile[2:], stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return False
        if ergebnis.returncode != 0:
            return False
    return True


def geraet():
    """„Pi“ auf einem Raspberry Pi, sonst „Rechner“ (für die Beschriftung der Knöpfe)."""
    try:
        with open(MODELL_DATEI, "rb") as datei:
            if b"Raspberry Pi" in datei.read():
                return "Pi"
    except OSError:
        pass
    return "Rechner"


def ausfuehren(aktion):
    """Fährt herunter oder startet neu. Fehler landen in den Ausgaben der Zentrale."""
    try:
        ergebnis = subprocess.run(befehl(aktion), stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as fehler:
        print(f"  ✗ {aktion} hat nicht geklappt: {fehler}", flush=True)
        return False
    if ergebnis.returncode != 0:
        print(f"  ✗ {aktion} hat nicht geklappt: {(ergebnis.stderr or '').strip()}", flush=True)
        return False
    return True
