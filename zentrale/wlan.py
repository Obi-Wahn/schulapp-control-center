"""WLAN des Raspberry Pi aus der Verwaltung (Seite der Zentrale).

Die eigentliche Arbeit macht /usr/local/sbin/schulapp-wlan als root (siehe
pi_wlan.py und pi-einrichten.sh). Die Zentrale darf per sudo nur dessen vier
Aktionen aufrufen; Name und Passwort gehen über die Standardeingabe.
Ohne Einrichtung (und unter Windows und macOS) gibt es den Knopf nicht.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time

from . import pi_wlan

HELFER = "/usr/local/sbin/schulapp-wlan"
AKTIONEN = pi_wlan.AKTIONEN
ERGEBNIS_ZEIGEN = 600  # Sekunden; wer nach dem Wechsel neu öffnet, soll es noch sehen


def befehl(aktion):
    """Die Befehlszeile, genau so, wie sie in der sudo-Regel steht."""
    if aktion not in AKTIONEN:
        raise ValueError("Unbekannte Aktion.")
    return ["sudo", "-n", HELFER, aktion]


def verfuegbar():
    """True, wenn das Hilfsprogramm da ist und sudo alle Aktionen ohne Passwort erlaubt."""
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


def aufrufen(aktion, daten=None):
    """Ruft das Hilfsprogramm auf. Fehler als ValueError mit verständlichem Text."""
    try:
        ergebnis = subprocess.run(befehl(aktion), input=json.dumps(daten or {}), capture_output=True,
                                  text=True, timeout=180)
        antwort = json.loads(ergebnis.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise ValueError("Das WLAN-Hilfsprogramm antwortet nicht. Auf dem Raspberry Pi hilft es, "
                         "./pi-einrichten.sh noch einmal aufzurufen.")
    if antwort.get("fehler"):
        raise ValueError(antwort["fehler"])
    return antwort


class Wlan:
    """Verbinden dauert bis zu anderthalb Minuten und kann die Verbindung zum Browser
    kappen. Es läuft deshalb im Hintergrund, die Verwaltung fragt das Ergebnis ab."""

    def __init__(self, danach=None):
        self.sperre = threading.Lock()
        self.danach = danach  # wird nach jedem Versuch gerufen (Adresse neu ermitteln)
        self.lauf = None  # {"laeuft", "ssid", "ergebnis": None|"ok"|"fehler", "meldung"}

    def stand(self, suchen=False):
        lauf = dict(self.lauf) if self.lauf else None
        if lauf and lauf.get("ende") and time.time() - lauf["ende"] > ERGEBNIS_ZEIGEN:
            lauf = None
        if lauf and lauf["laeuft"]:
            return {"lauf": lauf}  # währenddessen nicht dazwischenfunken
        return dict(aufrufen("suchen" if suchen else "status"), lauf=lauf)

    def _frei(self):
        if self.lauf and self.lauf["laeuft"]:
            raise ValueError("Es läuft gerade schon ein Verbindungsversuch. Bitte kurz warten.")

    def verbinden(self, daten):
        angaben = {k: daten[k] for k in ("uuid", "ssid", "ssid_hex", "art", "passwort", "versteckt") if k in daten}
        with self.sperre:
            self._frei()
            self.lauf = {"laeuft": True, "ssid": str(daten.get("ssid") or ""), "ergebnis": None, "meldung": ""}
        threading.Thread(target=self._verbinden, args=(angaben,), daemon=True).start()

    def _verbinden(self, angaben):
        ergebnis, meldung = "fehler", "Das hat nicht geklappt."
        try:
            aufrufen("verbinden", angaben)
            ergebnis, meldung = "ok", ""
        except ValueError as fehler:
            meldung = str(fehler)
        finally:
            if self.danach:
                self.danach()
            self.lauf = dict(self.lauf, laeuft=False, ergebnis=ergebnis, meldung=meldung, ende=time.time())

    def entfernen(self, kennung):
        with self.sperre:
            self._frei()
            self.lauf = None
            aufrufen("entfernen", {"uuid": str(kennung or "")})
