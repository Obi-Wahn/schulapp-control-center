#!/usr/bin/python3 -I
"""System-Updates für den Raspberry Pi (Debian), ausgelöst aus der Verwaltung.

Diese Datei läuft NICHT aus dem Ordner der Zentrale. pi-einrichten.sh kopiert sie
nach /usr/local/sbin/schulapp-systemupdate (gehört root, nur root darf sie ändern)
und legt den systemd-Dienst schulapp-systemupdate@.service an. Die sudo-Regel
erlaubt der Zentrale nur:

    systemctl start --no-block schulapp-systemupdate@pruefen.service
    systemctl start --no-block schulapp-systemupdate@installieren.service

Das Programm kann also genau zwei Dinge, mehr nicht:

    pruefen        Paketlisten holen (apt-get update) und zählen, was neu ist
    installieren   Paketlisten holen und alles aktualisieren (apt-get full-upgrade)

Den Stand schreibt es nach /var/lib/schulapp-systemupdate/zustand.json, die
Ausgaben von apt nach protokoll.txt daneben. Beides darf jeder lesen; die
Zentrale zeigt es in der Verwaltung an. Nur Python-Standardbibliothek.
"""

import json
import os
import re
import subprocess
import sys
import time

ORDNER = "/var/lib/schulapp-systemupdate"
ZUSTAND = "zustand.json"
PROTOKOLL = "protokoll.txt"
BOOT_ID = "/proc/sys/kernel/random/boot_id"
NEUSTART_DATEI = "/run/reboot-required"

UMGEBUNG = {
    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
    "DEBIAN_FRONTEND": "noninteractive",
    "APT_LISTCHANGES_FRONTEND": "none",
    "NEEDRESTART_MODE": "l",  # needrestart (falls installiert) nur auflisten, nichts fragen
    "LANG": "C.UTF-8",
}
# Wartet bis zu 2 Minuten, falls gerade ein anderes apt läuft (z. B. automatische Updates)
APT = ["apt-get", "-q", "-o", "DPkg::Lock::Timeout=120"]
# Fragen zu geänderten Konfigurationsdateien: Standard nehmen, sonst die alte behalten
UPGRADE = APT + ["-y", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
                 "full-upgrade"]

# Pakete, nach deren Aktualisierung der Pi neu starten muss (Kernel, Firmware, Bootloader)
NEUSTART_PAKETE = re.compile(r"^(linux-image|linux-headers|raspi-firmware|raspberrypi-kernel|raspberrypi-bootloader"
                             r"|rpi-eeprom|firmware-brcm80211|libc6$|systemd$|dbus$)")
INST_ZEILE = re.compile(r"^Inst (\S+) (?:\[(\S+)\] )?\((\S+)")


def boot_id():
    try:
        with open(BOOT_ID) as datei:
            return datei.read().strip()
    except OSError:
        return ""


def pakete_aus_simulation(text):
    """Liest „apt-get -s full-upgrade“: [{"name", "alt", "neu"}, ...]."""
    pakete = []
    for zeile in text.splitlines():
        m = INST_ZEILE.match(zeile)
        if m:
            pakete.append({"name": m.group(1), "alt": m.group(2) or "", "neu": m.group(3)})
    return pakete


def braucht_neustart(pakete):
    return any(NEUSTART_PAKETE.match(p["name"]) for p in pakete)


def gesperrt(text):
    """True, wenn apt nicht lief, weil ein anderes apt/dpkg die Sperre hält."""
    return "Could not get lock" in text or "Unable to acquire the dpkg frontend lock" in text


class Lauf:
    def __init__(self, ordner=ORDNER):
        self.ordner = ordner
        os.makedirs(ordner, mode=0o755, exist_ok=True)
        os.chmod(ordner, 0o755)
        self.alt = self.lesen()
        self.zustand = {}

    def pfad(self, name):
        return os.path.join(self.ordner, name)

    def lesen(self):
        try:
            with open(self.pfad(ZUSTAND), encoding="utf-8") as datei:
                daten = json.load(datei)
            return daten if isinstance(daten, dict) else {}
        except (OSError, ValueError):
            return {}

    def schreiben(self, **werte):
        self.zustand.update(werte)
        tmp = self.pfad(ZUSTAND + ".tmp")
        with open(tmp, "w", encoding="utf-8") as datei:
            json.dump(self.zustand, datei, ensure_ascii=False)
        os.chmod(tmp, 0o644)
        os.replace(tmp, self.pfad(ZUSTAND))

    def apt(self, befehl, protokoll):
        """Führt apt-get aus, hängt die Ausgaben ans Protokoll an. Gibt (Rückgabewert, Text)."""
        protokoll.write(f"\n$ {' '.join(befehl)}\n")
        protokoll.flush()
        teile = []
        prozess = subprocess.Popen(befehl, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, env=UMGEBUNG, text=True, errors="replace")
        eingerichtet = 0
        for zeile in prozess.stdout:
            teile.append(zeile)
            protokoll.write(zeile)
            protokoll.flush()
            if zeile.startswith("Setting up "):
                eingerichtet += 1
                self.schreiben(eingerichtet=eingerichtet)
        return prozess.wait(), "".join(teile)

    def ausfuehren(self, aktion):
        neustart_alt = bool(self.alt.get("neustart_noetig")) and self.alt.get("boot_id") == boot_id()
        self.schreiben(aktion=aktion, beginn=int(time.time()), ende=None, ergebnis="laeuft",
                       meldung="", boot_id=boot_id(), neustart_noetig=neustart_alt,
                       anzahl=self.alt.get("anzahl"), pakete=self.alt.get("pakete", []),
                       geprueft=self.alt.get("geprueft"), eingerichtet=0)
        with open(self.pfad(PROTOKOLL), "w", encoding="utf-8") as protokoll:
            os.chmod(self.pfad(PROTOKOLL), 0o644)
            code, text = self.apt(APT + ["update"], protokoll)
            if code != 0:
                return self.fehler(text, "Die Paketlisten ließen sich nicht laden. Ist der Pi mit dem Internet verbunden?")
            code, text = self.apt(APT + ["-s", "full-upgrade"], protokoll)
            if code != 0:
                return self.fehler(text, "apt konnte nicht berechnen, was neu ist.")
            pakete = pakete_aus_simulation(text)
            self.schreiben(anzahl=len(pakete), pakete=pakete, geprueft=int(time.time()))
            if aktion == "pruefen" or not pakete:
                return self.fertig()
            self.schreiben(installiert=pakete)
            code, text = self.apt(UPGRADE, protokoll)
            if code != 0:
                return self.fehler(text, "Beim Installieren ist ein Fehler aufgetreten. Details im Protokoll.")
            self.apt(APT + ["clean"], protokoll)  # heruntergeladene Pakete löschen, spart Platz auf der SD-Karte
            neustart = neustart_alt or braucht_neustart(pakete) or os.path.exists(NEUSTART_DATEI)
            code, text = self.apt(APT + ["-s", "full-upgrade"], protokoll)
            rest = pakete_aus_simulation(text) if code == 0 else []
            self.schreiben(anzahl=len(rest), pakete=rest, neustart_noetig=neustart)
            return self.fertig()

    def fertig(self):
        self.schreiben(ergebnis="ok", ende=int(time.time()))
        return 0

    def fehler(self, text, meldung):
        if gesperrt(text):
            meldung = "Gerade läuft schon eine andere Aktualisierung auf dem Pi. Bitte später noch einmal versuchen."
        self.schreiben(ergebnis="fehler", meldung=meldung, ende=int(time.time()))
        return 1


def main(argumente):
    if len(argumente) != 1 or argumente[0] not in ("pruefen", "installieren"):
        print("Aufruf: schulapp-systemupdate pruefen|installieren", file=sys.stderr)
        return 2
    if getattr(os, "geteuid", lambda: -1)() != 0:  # unter Windows gibt es kein geteuid
        print("Läuft nur als root (über den Dienst schulapp-systemupdate@…).", file=sys.stderr)
        return 2
    return Lauf().ausfuehren(argumente[0])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
