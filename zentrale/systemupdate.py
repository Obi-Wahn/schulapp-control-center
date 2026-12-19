"""System-Updates des Raspberry Pi aus der Verwaltung (Seite der Zentrale).

Die eigentliche Arbeit macht /usr/local/sbin/schulapp-systemupdate als root im
systemd-Dienst schulapp-systemupdate@pruefen bzw. @installieren (siehe
pi_systemupdate.py und pi-einrichten.sh). Die Zentrale darf per sudo nur diese
zwei Dienste starten und liest danach den Stand aus /var/lib/schulapp-systemupdate.
Ohne Einrichtung (und unter Windows und macOS) gibt es den Knopf nicht.
"""

import json
import os
import shutil
import subprocess
import sys

from . import pi_systemupdate

SYSTEMCTL = "/usr/bin/systemctl"
HELFER = "/usr/local/sbin/schulapp-systemupdate"
AKTIONEN = ("pruefen", "installieren")
ORDNER = pi_systemupdate.ORDNER
PROTOKOLL_ZEILEN = 60


def dienst(aktion):
    return f"schulapp-systemupdate@{aktion}.service"


def befehl(aktion):
    """Die Befehlszeile, genau so, wie sie in der sudo-Regel steht."""
    if aktion not in AKTIONEN:
        raise ValueError("Unbekannte Aktion.")
    return ["sudo", "-n", SYSTEMCTL, "start", "--no-block", dienst(aktion)]


def verfuegbar():
    """True, wenn das Hilfsprogramm da ist und sudo beide Dienste ohne Passwort starten darf."""
    if not sys.platform.startswith("linux") or not os.path.exists(HELFER) or not shutil.which("sudo"):
        return False
    for aktion in AKTIONEN:
        zeile = befehl(aktion)
        try:
            ergebnis = subprocess.run(zeile[:2] + ["-l"] + zeile[2:], stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return False
        if ergebnis.returncode != 0:
            return False
    return True


def aktiv():
    """Die Aktion, die gerade läuft ("pruefen"/"installieren"), sonst None."""
    for aktion in AKTIONEN:
        try:
            ergebnis = subprocess.run([SYSTEMCTL, "is-active", dienst(aktion)], stdin=subprocess.DEVNULL,
                                      capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            continue
        if ergebnis.stdout.strip() in ("active", "activating", "reloading"):
            return aktion
    return None


def protokoll(ordner=ORDNER, zeilen=PROTOKOLL_ZEILEN):
    try:
        with open(os.path.join(ordner, pi_systemupdate.PROTOKOLL), encoding="utf-8", errors="replace") as datei:
            return "".join(datei.readlines()[-zeilen:])
    except OSError:
        return ""


def zustand(ordner=ORDNER, laeuft=None, boot_id=None):
    """Der Stand für die Verwaltung: läuft etwas, was ist neu, muss der Pi neu starten?"""
    try:
        with open(os.path.join(ordner, pi_systemupdate.ZUSTAND), encoding="utf-8") as datei:
            daten = json.load(datei)
        if not isinstance(daten, dict):
            daten = {}
    except (OSError, ValueError):
        daten = {}
    laeuft = aktiv() if laeuft is None else laeuft
    boot_id = pi_systemupdate.boot_id() if boot_id is None else boot_id
    ergebnis = daten.get("ergebnis")
    if ergebnis == "laeuft" and not laeuft:
        # Der Dienst läuft nicht mehr, hat aber nichts Fertiges geschrieben (Strom weg, abgestürzt)
        ergebnis = "fehler"
        daten["meldung"] = ("Die letzte Aktualisierung wurde unterbrochen. Bitte noch einmal „Installieren“ "
                            "wählen, dann bringt apt das System wieder in Ordnung.")
    return {
        "laeuft": laeuft,
        "aktion": laeuft or daten.get("aktion"),
        "ergebnis": ergebnis,
        "meldung": daten.get("meldung", ""),
        "anzahl": daten.get("anzahl"),
        "pakete": daten.get("pakete") or [],
        "geprueft": daten.get("geprueft"),
        "ende": daten.get("ende"),
        "eingerichtet": daten.get("eingerichtet", 0),
        "zu_installieren": len(daten.get("installiert") or []) if laeuft == "installieren" else 0,
        # Nach einem Neustart hat der Pi eine neue boot_id, dann ist der Hinweis erledigt
        "neustart_noetig": bool(daten.get("neustart_noetig")) and daten.get("boot_id") == boot_id,
        "protokoll": protokoll(ordner),
    }


def starten(aktion):
    """Startet den Dienst (kehrt sofort zurück). Fehler als ValueError mit verständlichem Text."""
    zeile = befehl(aktion)
    try:
        ergebnis = subprocess.run(zeile, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as fehler:
        raise ValueError(f"Die Aktualisierung ließ sich nicht starten: {fehler}")
    if ergebnis.returncode != 0:
        raise ValueError("Die Aktualisierung ließ sich nicht starten: " + (ergebnis.stderr or "").strip())
