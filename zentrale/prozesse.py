"""Apps starten, stoppen und beobachten.

Jede gestartete App läuft als eigener Prozess (unter Linux und Mac in einer
eigenen Prozessgruppe), damit beim Stoppen auch ihre Kindprozesse enden,
etwa der Flask-Server, den der starter.py der Challenge-Plattform startet.
Was die App ausgibt, landet in logs/<app>.log und ist in der Verwaltung
zu sehen.
"""

import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

from . import aktualisieren, einstellungen, katalog, programme


WINDOWS = sys.platform.startswith("win")


def python_finden(mindest=(3, 9)):
    """Ein Python ab Version mindest: das eigene oder eines der installierten.

    Auf dem Mac ist /usr/bin/python3 oft nur 3.9, die Challenge-Plattform
    braucht aber 3.11. Unter Windows hilft der Starter „py“ von python.org.
    """
    if sys.version_info[:2] >= tuple(mindest):
        return [sys.executable]
    kandidaten = []
    for neben in range(14, mindest[1] - 1, -1):
        kandidaten.append([f"python3.{neben}"])
        if WINDOWS:
            kandidaten.append(["py", f"-3.{neben}"])
    kandidaten += [["python3"], ["python"]]
    for kandidat in kandidaten:
        pfad = shutil.which(kandidat[0])
        if not pfad:
            continue
        try:
            ergebnis = subprocess.run([pfad, *kandidat[1:], "-c",
                                       "import sys; print('%d.%d' % sys.version_info[:2])"],
                                      capture_output=True, text=True, timeout=10, **_ohne_fenster())
        except (OSError, subprocess.TimeoutExpired):
            continue
        try:
            version = tuple(int(t) for t in ergebnis.stdout.strip().split("."))
        except ValueError:
            continue
        if version >= tuple(mindest):
            return [pfad, *kandidat[1:]]
    raise ValueError(f"Diese App braucht Python {mindest[0]}.{mindest[1]} oder neuer. "
                     "Bitte die aktuelle Version von python.org installieren.")


def _ohne_fenster():
    """Unter Windows kein schwarzes Konsolenfenster für Hilfsprogramme."""
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if WINDOWS else {}


def _quarantaene_entfernen(pfad):
    """macOS sperrt aus dem Internet geladene Programme („nicht verifizierter Entwickler“).

    Wurde die NetzWerkstatt im Browser heruntergeladen, trägt sie diese Markierung.
    Die Lehrkraft startet sie hier bewusst, darum nimmt die Zentrale sie weg,
    wie es sonst „Rechtsklick → Öffnen“ täte.
    """
    if sys.platform == "darwin" and shutil.which("xattr"):
        subprocess.run(["xattr", "-d", "com.apple.quarantine", pfad],
                       capture_output=True, check=False)


def _befehl_zerlegen(zeile):
    if not WINDOWS:
        return shlex.split(zeile)
    # Windows: Pfade mit Leerzeichen stehen in "…", Backslashes bleiben, wie sie sind
    return [t[1:-1] if len(t) >= 2 and t[0] == t[-1] == '"' else t
            for t in shlex.split(zeile, posix=False)]


def port_belegt(port, host="127.0.0.1"):
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def pid_lebt(pid):
    if WINDOWS:
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        griff = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not griff:
            return False
        code = wintypes.DWORD()
        kernel.GetExitCodeProcess(griff, ctypes.byref(code))
        kernel.CloseHandle(griff)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# Passwörter im Protokoll verdecken: Das Protokoll ist schnell einmal am Beamer zu sehen.
# Nur Zeilen der Form „…Passwort: wert“ bzw. „PASSWORD=wert“ mit genau einem Wert danach,
# damit Sätze wie „Passwort gespeichert (nur als Hash)“ lesbar bleiben.
VERDECKT = "••••••"
_GEHEIM = r"(?:pass(?:wor[dt])?|kennwort|secret|geheim|token|api[_-]?key)"
# Zugangsdaten, die eine App beim Start ausgibt, z. B. „Erster Start: Die PIN für die Lehrkraft
# lautet 080356“ oder „Neue PIN für die Lehrkraft: 123456“. Die Zentrale merkt sich den Wert,
# damit die Verwaltung ihn auf Klick zeigen kann (Knopf „Lehrer-PIN“).
ZUGANG_ZEILE = re.compile(
    r"(?im)^(?!\[Zentrale\])(.*?\b(?:pin|passwort|password|kennwort)\b[^:=\n]{0,40}?"
    r"(?:[:=]|\blautet\b|\bist\b|\bis\b)\s*)([A-Za-z0-9]{4,32})(\s*)$")

_MUSTER = [
    ZUGANG_ZEILE,
    re.compile(r"(?im)^(.*?" + _GEHEIM + r"[\w-]*\s*[:=]\s*)(\S+)(\s*)$"),
    re.compile(r"(?i)([#?&]token=)[^\s&#]+"),
    re.compile(r"(?i)((?:^|\s)--?(?:passwor[dt]|password|token)[=\s]+)(\S+)"),
]


def verdecken(text):
    for muster in _MUSTER:
        text = muster.sub(lambda m: m.group(1) + VERDECKT + (m.group(3) if m.lastindex >= 3 else ""), text)
    return text


def zugang_finden(text):
    """Die zuletzt ausgegebene PIN bzw. das zuletzt ausgegebene Passwort, sonst None."""
    treffer = ZUGANG_ZEILE.findall(text or "")
    return treffer[-1][1] if treffer else None


class _Uebernommen:
    """Eine App, die eine frühere Sitzung der Zentrale gestartet hat.

    Wurde das Fenster der Zentrale geschlossen, laufen ihre Apps evtl. weiter.
    Beim nächsten Start übernimmt die Zentrale sie wieder, damit sie sich
    stoppen lassen. Verhält sich für Prozesse wie ein subprocess.Popen.
    """

    def __init__(self, pid):
        self.pid = pid

    def poll(self):
        return None if pid_lebt(self.pid) else 0

    def wait(self, zeit=None):
        ende = time.time() + (zeit or 0)
        while pid_lebt(self.pid):
            if zeit is not None and time.time() > ende:
                raise subprocess.TimeoutExpired("app", zeit)
            time.sleep(0.1)
        return 0

    def kill(self):
        _beenden(self, 0)


class Prozesse:
    def __init__(self, log_ordner):
        self.log_ordner = log_ordner
        self.laufend = {}
        self.sperre = threading.RLock()
        os.makedirs(log_ordner, exist_ok=True)
        self.liste_pfad = os.path.join(log_ordner, "laufende-apps.json")
        self.mitbeenden = None  # siehe mitbeenden.py, setzt starten.py
        self.uebernommen = []   # Apps, die noch aus einer früheren Sitzung liefen
        self._uebernehmen()

    def mitbeenden_einrichten(self, mitbeenden):
        """Ab jetzt enden alle Apps mit der Zentrale, auch bei Absturz (siehe mitbeenden.py)."""
        self.mitbeenden = mitbeenden
        for eintrag in self.laufend.values():
            mitbeenden.aufnehmen(eintrag["prozess"].pid)

    def _uebernehmen(self):
        try:
            with open(self.liste_pfad, encoding="utf-8") as datei:
                gemerkt = json.load(datei)
        except (OSError, ValueError):
            return
        for app_id, eintrag in gemerkt.items():
            try:
                pid, port = int(eintrag["pid"]), int(eintrag["port"])
            except (KeyError, TypeError, ValueError):
                continue
            # Nur übernehmen, wenn der Prozess lebt und der Port noch belegt ist:
            # So trifft es nicht versehentlich ein fremdes Programm mit derselben PID.
            if pid_lebt(pid) and port_belegt(port):
                log = open(self.log_pfad(app_id), "a", encoding="utf-8", errors="replace")
                log.write(f"\n[Zentrale] {time.strftime('%d.%m.%Y %H:%M:%S')} nach Neustart der Zentrale wieder übernommen.\n")
                log.flush()
                self.laufend[app_id] = {"prozess": _Uebernommen(pid), "log": log,
                                        "seit": eintrag.get("seit", time.time()), "port": port}
                self.uebernommen.append(app_id)
        self._merken()

    def _merken(self):
        daten = {app_id: {"pid": e["prozess"].pid, "port": e["port"], "seit": e["seit"]}
                 for app_id, e in self.laufend.items() if e["prozess"].poll() is None}
        try:
            with open(self.liste_pfad, "w", encoding="utf-8") as datei:
                json.dump(daten, datei)
        except OSError:
            pass

    def log_pfad(self, app_id):
        return os.path.join(self.log_ordner, f"{app_id}.log")

    def befehl(self, app, ordner, konfig, port):
        art = app.get("befehl")
        argumente = list(app.get("argumente", []))
        if art == "python":
            befehl = [*python_finden(app.get("mindest_python", (3, 9))), *argumente]
        elif art == "node":
            node = shutil.which("node")
            if not node:
                raise ValueError("Node.js ist auf diesem Rechner nicht installiert. "
                                 + katalog.node_hinweis())
            befehl = [node, *argumente]
        elif art == "programm":
            programm = os.path.join(ordner, app["programm"]())
            if os.path.exists(programm):
                if not WINDOWS and not os.access(programm, os.X_OK):
                    os.chmod(programm, 0o755)
                _quarantaene_entfernen(programm)
                befehl = [programm, *argumente]
            elif os.path.exists(os.path.join(ordner, "go.mod")) and shutil.which("go"):
                # go run baut in einen Temp-Ordner: Daten deshalb ausdrücklich in den App-Ordner
                befehl = [shutil.which("go"), "run", ".", *argumente,
                          "-daten", os.path.join(ordner, "netzwerkstatt-daten.json")]
            else:
                raise ValueError(f"Das Programm „{app['programm']()}“ für diesen Rechner fehlt im Ordner. "
                                 "Mit „Aktualisieren“ holt die Zentrale das passende Paket von GitHub.")
            befehl += [app["port_argument"], str(port)]
            werte = konfig.app_werte(app["id"])
            for feld in app.get("felder", []):
                wert = werte.get(feld["ort"][1]) if feld.get("argument") else None
                if wert:
                    befehl += [feld["argument"], str(wert)]
        elif art == "eigener":
            befehl = _befehl_zerlegen(app["befehlszeile"])
            if not befehl:
                raise ValueError("Für diese App ist kein Startbefehl eingetragen.")
            programm = None
            if any(programme.PLATZHALTER_PROGRAMM in teil for teil in befehl):
                programm = aktualisieren.programm_pfad(ordner)
                if not programm:
                    raise ValueError("Das Programm der App fehlt im Ordner. Mit „Aktualisieren“ holt die "
                                     "Zentrale das passende für diesen Rechner von GitHub.")
                if not WINDOWS and not os.access(programm, os.X_OK):
                    os.chmod(programm, 0o755)
                _quarantaene_entfernen(programm)
            befehl = programme.befehl_einsetzen(befehl, programm, port, ordner)
            if programm:
                pass  # schon ein vollständiger Pfad
            elif befehl[0].lower() in ("python", "python3", "python.exe", "py"):
                befehl[0:1] = python_finden()
            elif not os.path.isabs(befehl[0]):
                gefunden = shutil.which(befehl[0]) or shutil.which(os.path.join(ordner, befehl[0]))
                if not gefunden:
                    raise ValueError(f"Das Programm „{befehl[0]}“ wurde nicht gefunden.")
                befehl[0] = gefunden
        else:
            raise ValueError("Diese App lässt sich nicht starten.")
        return befehl

    def starten(self, app, ordner, konfig):
        with self.sperre:
            if self.laeuft(app["id"]):
                return
            if not ordner or not os.path.isdir(ordner):
                raise ValueError("Der Ordner der App wurde nicht gefunden.")
            einstellungen.port_umziehen(app, ordner, konfig)
            fehlt = einstellungen.startbereit(app, ordner, konfig)
            if fehlt:
                raise ValueError(fehlt)
            port = einstellungen.port(app, ordner, konfig)
            if port_belegt(port):
                raise ValueError(f"Port {port} ist schon belegt. Läuft die App schon außerhalb "
                                 "der Zentrale, oder nutzt eine andere App denselben Port?")
            befehl = self.befehl(app, ordner, konfig, port)
            umgebung = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
            if app.get("eigene"):
                # Viele Server lesen ihren Port aus PORT; so passt er auch ohne Option im Startbefehl
                umgebung["PORT"] = str(port)
            werte = konfig.app_werte(app["id"])
            for feld in app.get("felder", []):
                wert = werte.get(feld["ort"][1]) if feld.get("umgebung") else None
                if wert:
                    umgebung[feld["umgebung"]] = str(wert)
            log = open(self.log_pfad(app["id"]), "w", encoding="utf-8", errors="replace")
            log.write(f"[Zentrale] {time.strftime('%d.%m.%Y %H:%M:%S')} gestartet: "
                      f"{' '.join(shlex.quote(t) for t in befehl)}\n")
            log.flush()
            extra = {}
            if WINDOWS:
                extra["creationflags"] = (subprocess.CREATE_NEW_PROCESS_GROUP
                                          | getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                extra["start_new_session"] = True
            try:
                prozess = subprocess.Popen(befehl, cwd=ordner, stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=subprocess.STDOUT,
                                           env=umgebung, **extra)
            except OSError as fehler:
                log.close()
                raise ValueError(f"Start fehlgeschlagen: {fehler}") from None
            if self.mitbeenden:
                self.mitbeenden.aufnehmen(prozess.pid)
            self.laufend[app["id"]] = {"prozess": prozess, "log": log, "seit": time.time(),
                                       "port": port}
            self._merken()
            # Einmalige Startoptionen (z. B. neues Passwort) nicht wiederholen
            einmalig = {f["ort"][1]: None for f in app.get("felder", []) if f.get("einmalig")}
            if einmalig and any(konfig.app_werte(app["id"]).get(k) for k in einmalig):
                konfig.app_setzen(app["id"], **einmalig)

    def laeuft(self, app_id):
        eintrag = self.laufend.get(app_id)
        return bool(eintrag) and eintrag["prozess"].poll() is None

    def stoppen(self, app_id, warten=6):
        with self.sperre:
            eintrag = self.laufend.get(app_id)
            if not eintrag or eintrag.get("stoppt"):
                return
            eintrag["stoppt"] = True
        # Ohne Sperre warten, damit „Alle stoppen“ die Apps gleichzeitig beenden kann
        prozess = eintrag["prozess"]
        if prozess.poll() is None:
            _beenden(prozess, warten)
        with self.sperre:
            eintrag["log"].write(f"\n[Zentrale] {time.strftime('%d.%m.%Y %H:%M:%S')} gestoppt.\n")
            eintrag["log"].close()
            if self.laufend.get(app_id) is eintrag:
                del self.laufend[app_id]
            self._merken()

    def alle_stoppen(self):
        """Stoppt alle Apps gleichzeitig, damit es nicht pro App einige Sekunden dauert."""
        faeden = [threading.Thread(target=self.stoppen, args=(app_id,)) for app_id in list(self.laufend)]
        for faden in faeden:
            faden.start()
        for faden in faeden:
            faden.join()
        self.uebernommen = []
        return len(faeden)

    def zustand(self, app, port):
        """„läuft“, „startet“, „extern“, „beendet“ (mit Code) oder „gestoppt“."""
        eintrag = self.laufend.get(app["id"])
        if eintrag:
            code = eintrag["prozess"].poll()
            if code is None:
                if port and not port_belegt(port):
                    return {"zustand": "startet"}
                return {"zustand": "läuft", "seit": eintrag["seit"]}
            return {"zustand": "beendet", "code": code}
        if port and port_belegt(port):
            return {"zustand": "extern"}
        return {"zustand": "gestoppt"}

    def log_ende(self, app_id, zeilen=60, offen=False):
        """Die letzten Zeilen des Protokolls. Passwörter sind verdeckt, außer mit offen=True."""
        text = self._log_lesen(app_id, zeilen)
        return text if offen else verdecken(text)

    def log_anfang(self, app_id, groesse=65536):
        """Der Anfang des Protokolls (dort stehen PINs vom ersten Start)."""
        try:
            with open(self.log_pfad(app_id), encoding="utf-8", errors="replace") as datei:
                return datei.read(groesse)
        except OSError:
            return ""

    def _log_lesen(self, app_id, zeilen):
        try:
            with open(self.log_pfad(app_id), encoding="utf-8", errors="replace") as datei:
                return "".join(datei.readlines()[-zeilen:])
        except OSError:
            return ""


def _beenden(prozess, warten):
    if WINDOWS:
        # /T beendet auch Kindprozesse (z. B. den Flask-Server hinter starter.py)
        subprocess.run(["taskkill", "/PID", str(prozess.pid), "/T", "/F"],
                       capture_output=True, check=False, **_ohne_fenster())
        try:
            prozess.wait(warten)
        except subprocess.TimeoutExpired:
            prozess.kill()
        return
    try:
        os.killpg(prozess.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        prozess.wait(warten)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(prozess.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        prozess.wait(2)
