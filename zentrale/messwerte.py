"""Zustand des Rechners für die Verwaltung: Temperatur, Auslastung, Speicher, Laufzeit.

Auf dem Raspberry Pi (und unter Linux allgemein) gibt es alles, unter Windows
und macOS nur das, was ohne Zusatzprogramme geht. Fehlt ein Wert, bleibt er
weg; die Verwaltung zeigt dann einfach weniger an.
"""

import ctypes
import glob
import os
import re
import shutil
import subprocess
import sys
import threading
import time

TEMPERATUR_WARM = 70.0  # °C, ab hier wird der Pi langsamer (ab 80 °C deutlich)
TEMPERATUR_HEISS = 80.0
PLATTE_KNAPP = 1024 ** 3  # unter 1 GB frei
PLATTE_VOLL = 300 * 1024 ** 2
SPEICHER_KNAPP = 0.10  # unter 10 % frei
AUSLASTUNG_HOCH = 90.0

# Bits aus „get_throttled“ der Pi-Firmware
UNTERSPANNUNG_JETZT = 0x1
GEDROSSELT_JETZT = 0x4
UNTERSPANNUNG_SEIT_START = 0x10000
GEDROSSELT_SEIT_START = 0x40000
THROTTLED_DATEIEN = ("/sys/devices/platform/soc/soc:firmware/get_throttled",)


def _lesen(pfad):
    try:
        with open(pfad, encoding="ascii", errors="replace") as datei:
            return datei.read()
    except OSError:
        return None


def _ausfuehren(*befehl):
    try:
        ergebnis = subprocess.run(list(befehl), capture_output=True, text=True, timeout=5,
                                  stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return ergebnis.stdout if ergebnis.returncode == 0 else None


# ---------- Temperatur ----------

def temperatur():
    """CPU-Temperatur in °C (Linux, Raspberry Pi), sonst None."""
    if not sys.platform.startswith("linux"):
        return None
    zonen = sorted(glob.glob("/sys/class/thermal/thermal_zone*"))
    # Auf dem Pi heißt die Zone „cpu-thermal“; auf PCs z. B. „x86_pkg_temp“
    # Pfade unter /sys immer mit „/“ (auch wenn die Tests unter Windows laufen)
    bevorzugt = [z for z in zonen if re.search(r"cpu|soc|pkg", _lesen(f"{z}/type") or "")]
    for zone in bevorzugt + zonen:
        roh = _lesen(f"{zone}/temp")
        try:
            wert = int(roh.strip()) / 1000
        except (AttributeError, ValueError):
            continue
        if 0 < wert < 150:
            return round(wert, 1)
    return None


# ---------- Auslastung ----------

class _Auslastung:
    """Prozent der CPU-Zeit seit der letzten Abfrage (wie im Task-Manager)."""

    def __init__(self):
        self.sperre = threading.Lock()
        self.vorher = None

    @staticmethod
    def _zeiten():
        """(beschäftigt, gesamt) in beliebigen Einheiten, oder None."""
        if sys.platform.startswith("linux"):
            zeile = (_lesen("/proc/stat") or "").split("\n", 1)[0].split()
            if not zeile or zeile[0] != "cpu":
                return None
            werte = [int(x) for x in zeile[1:]]
            leerlauf = werte[3] + (werte[4] if len(werte) > 4 else 0)  # idle + iowait
            gesamt = sum(werte[:8])
            return gesamt - leerlauf, gesamt
        if sys.platform.startswith("win"):
            class FILETIME(ctypes.Structure):
                _fields_ = [("niedrig", ctypes.c_uint32), ("hoch", ctypes.c_uint32)]
            leer, kern, nutzer = FILETIME(), FILETIME(), FILETIME()
            if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(leer), ctypes.byref(kern), ctypes.byref(nutzer)):
                return None
            zahl = lambda f: (f.hoch << 32) | f.niedrig  # noqa: E731
            gesamt = zahl(kern) + zahl(nutzer)  # Kernzeit enthält die Leerlaufzeit
            return gesamt - zahl(leer), gesamt
        return None

    def prozent(self):
        try:
            jetzt = self._zeiten()
        except (OSError, ValueError, AttributeError):
            jetzt = None
        if jetzt is None:
            # macOS: Durchschnittslast der letzten Minute im Verhältnis zu den Kernen
            if hasattr(os, "getloadavg"):
                try:
                    return round(min(100.0, os.getloadavg()[0] / (os.cpu_count() or 1) * 100))
                except OSError:
                    return None
            return None
        with self.sperre:
            vorher, self.vorher = self.vorher, jetzt
        if vorher is None:
            time.sleep(0.2)
            return self.prozent()
        beschaeftigt, gesamt = jetzt[0] - vorher[0], jetzt[1] - vorher[1]
        if gesamt <= 0:
            return None
        return round(max(0.0, min(100.0, beschaeftigt / gesamt * 100)))


_auslastung = _Auslastung()


# ---------- Arbeitsspeicher ----------

def speicher():
    """(frei, gesamt) in Bytes, oder None."""
    if sys.platform.startswith("linux"):
        werte = {}
        for zeile in (_lesen("/proc/meminfo") or "").splitlines():
            teile = zeile.split()
            if len(teile) >= 2 and teile[1].isdigit():
                werte[teile[0].rstrip(":")] = int(teile[1]) * 1024
        if "MemTotal" in werte and "MemAvailable" in werte:
            return werte["MemAvailable"], werte["MemTotal"]
        return None
    if sys.platform.startswith("win"):
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                        ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                        ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                        ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                        ("ullAvailExtendedVirtual", ctypes.c_uint64)]
        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.ullAvailPhys, status.ullTotalPhys
        return None
    if sys.platform == "darwin":
        gesamt = _ausfuehren("/usr/sbin/sysctl", "-n", "hw.memsize")
        vm = _ausfuehren("/usr/bin/vm_stat")
        if not gesamt or not vm:
            return None
        seite = re.search(r"page size of (\d+)", vm)
        seiten = {m.group(1): int(m.group(2)) for m in re.finditer(r"Pages (\w[\w ]*?):\s+(\d+)", vm)}
        frei = sum(seiten.get(k, 0) for k in ("free", "inactive", "speculative"))
        try:
            return frei * int(seite.group(1) if seite else 4096), int(gesamt.strip())
        except ValueError:
            return None
    return None


# ---------- Laufzeit ----------

def laufzeit():
    """Sekunden seit dem Einschalten des Rechners, oder None."""
    if sys.platform.startswith("linux"):
        try:
            return int(float((_lesen("/proc/uptime") or "").split()[0]))
        except (IndexError, ValueError):
            return None
    if sys.platform.startswith("win"):
        try:
            ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_uint64
            return int(ctypes.windll.kernel32.GetTickCount64() // 1000)
        except (OSError, AttributeError):
            return None
    if sys.platform == "darwin":
        roh = _ausfuehren("/usr/sbin/sysctl", "-n", "kern.boottime") or ""
        m = re.search(r"sec = (\d+)", roh)
        return int(time.time()) - int(m.group(1)) if m else None
    return None


# ---------- Stromversorgung (nur Raspberry Pi) ----------

def drosselung():
    """Bits von „get_throttled“ (Unterspannung, Drosselung) oder None, wenn unbekannt."""
    if not sys.platform.startswith("linux"):
        return None
    for pfad in THROTTLED_DATEIEN:
        roh = _lesen(pfad)
        if roh:
            try:
                return int(roh.strip(), 16)
            except ValueError:
                pass
    if shutil.which("vcgencmd"):
        roh = _ausfuehren("vcgencmd", "get_throttled") or ""
        m = re.search(r"throttled=(0x[0-9a-fA-F]+)", roh)
        if m:
            return int(m.group(1), 16)
    return None


# ---------- Zusammen ----------

def _stufe(wert, warn, schlimm, umgekehrt=False):
    if wert is None:
        return ""
    if umgekehrt:
        return "fehler" if wert < schlimm else "warn" if wert < warn else ""
    return "fehler" if wert >= schlimm else "warn" if wert >= warn else ""


def messen(ordner):
    """Alle verfügbaren Werte, je mit „stufe“ ("", "warn", "fehler") für die Farbe."""
    werte = {}
    grad = temperatur()
    if grad is not None:
        werte["temperatur"] = {"wert": grad, "stufe": _stufe(grad, TEMPERATUR_WARM, TEMPERATUR_HEISS)}
    prozent = _auslastung.prozent()
    if prozent is not None:
        werte["auslastung"] = {"wert": prozent, "stufe": "warn" if prozent >= AUSLASTUNG_HOCH else ""}
    try:
        ram = speicher()
    except (OSError, ValueError, AttributeError):
        ram = None
    if ram and ram[1]:
        werte["speicher"] = {"frei": ram[0], "gesamt": ram[1],
                             "stufe": "warn" if ram[0] / ram[1] < SPEICHER_KNAPP else ""}
    try:
        platte = shutil.disk_usage(ordner)
        werte["platte"] = {"frei": platte.free, "gesamt": platte.total,
                           "stufe": _stufe(platte.free, PLATTE_KNAPP, PLATTE_VOLL, umgekehrt=True)}
    except OSError:
        pass
    sekunden = laufzeit()
    if sekunden is not None:
        werte["laufzeit"] = {"sekunden": sekunden}
    bits = drosselung()
    if bits is not None:
        if bits & UNTERSPANNUNG_JETZT:
            werte["strom"] = {"text": "Netzteil zu schwach (Unterspannung)", "stufe": "fehler"}
        elif bits & UNTERSPANNUNG_SEIT_START:
            werte["strom"] = {"text": "seit dem Start zeitweise zu wenig Spannung", "stufe": "warn"}
        elif bits & (GEDROSSELT_JETZT | GEDROSSELT_SEIT_START):
            werte["strom"] = {"text": "Pi wurde gedrosselt", "stufe": "warn"}
        else:
            werte["strom"] = {"text": "Stromversorgung in Ordnung", "stufe": ""}
    return werte
