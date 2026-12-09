"""Server-Programme aus GitHub-Releases (z. B. Go-Apps als einzelne Datei).

Viele Schul-Apps gibt es als fertiges Programm je Betriebssystem im Release,
etwa „app-linux-arm64“, „app-windows-amd64.exe“ oder „App-Mac.zip“. Ohne dass
die App etwas Besonderes mitbringen muss, sucht die Zentrale hier

- das passende Release-Paket für diesen Rechner (Windows, Mac, Linux, Raspberry Pi),
- nach dem Entpacken das Programm darin,
- im README, wie man den Port übergibt und welche Seiten für Klasse und Lehrkraft gedacht sind.

Im Startbefehl stehen Platzhalter, die die Zentrale beim Start einsetzt:
{programm} (das heruntergeladene Programm), {port} und {ordner}.
"""

import os
import platform
import re
import sys

PLATZHALTER_PROGRAMM = "{programm}"

SYSTEM_NAMEN = {"windows": "Windows", "darwin": "Mac", "linux": "Linux"}

# Woran man im Dateinamen Betriebssystem und Prozessor erkennt (Teile zwischen - _ . usw.)
SYSTEME = {
    "windows": {"windows", "win", "win64", "win32", "exe"},
    "darwin": {"darwin", "mac", "macos", "osx", "apple", "macintosh"},
    "linux": {"linux"},
}
PROZESSOREN = {
    "amd64": {"amd64", "x86_64", "x64", "intel", "64bit"},
    "arm64": {"arm64", "aarch64", "apple"},
    "arm": {"arm", "armv7", "armv7l", "armhf", "armv6", "armv6l", "arm32", "armel"},
    "386": {"386", "i386", "i686", "x86", "32bit"},
}
# Universelle Mac-Programme laufen auf beiden Prozessoren
UNIVERSELL = {"universal", "all"}
# Keine Programme: Prüfsummen, Signaturen, Quellen, Installer, Pakete für andere Wege
KEIN_PROGRAMM = (".sha256", ".sha512", ".sha1", ".md5", ".sig", ".asc", ".pem", ".txt", ".md", ".json",
                 ".sbom", ".spdx", ".deb", ".rpm", ".apk", ".msi", ".dmg", ".pkg", ".appimage", ".snap",
                 ".flatpak", ".yml", ".yaml", ".html", ".pdf")
ARCHIVE = (".zip", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tar")
# Dateien in einem entpackten Paket, die sicher nicht das Programm sind
KEINE_PROGRAMMDATEI = KEIN_PROGRAMM + (".sh", ".bat", ".cmd", ".ps1", ".command", ".py", ".js", ".css",
                                       ".ini", ".cfg", ".conf", ".toml", ".png", ".jpg", ".svg", ".ico",
                                       ".db", ".sqlite", ".dll", ".so", ".dylib", ".plist", ".log", ".env",
                                       ".go", ".mod", ".sum", ".lock", ".xml", ".csv")


def dieser_rechner(system=None, prozessor=None):
    """(System, Prozessor) dieses Rechners in den Namen von oben, z. B. ("linux", "arm64") am Pi."""
    system = system or sys.platform
    prozessor = (prozessor or platform.machine() or "").lower()
    if system.startswith("win"):
        system = "windows"
    elif system == "darwin":
        system = "darwin"
    else:
        system = "linux"
    if prozessor in ("aarch64", "arm64", "armv8l", "armv8"):
        prozessor = "arm64"
    elif prozessor.startswith("arm"):
        prozessor = "arm"
    elif prozessor in ("i386", "i686", "x86"):
        prozessor = "386"
    else:
        prozessor = "amd64"
    return system, prozessor


def _teile(name):
    return {t for t in re.split(r"[^a-z0-9]+", name.lower()) if t}


def _merkmale(name):
    """Welche Systeme und Prozessoren der Name nennt."""
    teile = _teile(name)
    systeme = {s for s, woerter in SYSTEME.items() if teile & woerter}
    if name.lower().endswith(".exe"):
        systeme.add("windows")
    prozessoren = {p for p, woerter in PROZESSOREN.items() if teile & woerter}
    return systeme, prozessoren, bool(teile & UNIVERSELL)


def ist_archiv(name):
    return name.lower().endswith(ARCHIVE)


def _bewerten(name, rechner, ist_datei_im_paket=False):
    """Wie gut ein Dateiname zu diesem Rechner passt: None = gar nicht, sonst je höher, desto besser."""
    unten = name.lower()
    if unten.endswith(KEINE_PROGRAMMDATEI if ist_datei_im_paket else KEIN_PROGRAMM):
        return None
    system, prozessor = rechner
    systeme, prozessoren, universell = _merkmale(name)
    if systeme and system not in systeme:
        return None
    if not systeme and not ist_datei_im_paket:
        return None  # Release-Datei ohne Systemangabe: nicht sicher genug
    if system == "windows" and not ist_archiv(name) and not unten.endswith(".exe"):
        return None
    if system != "windows" and unten.endswith(".exe"):
        return None
    punkte = 10
    if prozessor in prozessoren:
        punkte += 10
    elif universell:
        punkte += 8
    elif prozessoren:
        # Ein anderer Prozessor geht nur, wo das System ihn nachbildet
        # (Mac mit Apple-Chip: Intel per Rosetta; Windows auf ARM: Intel-Programme)
        if prozessor == "arm64" and system in ("darwin", "windows") and "amd64" in prozessoren:
            punkte += 2
        else:
            return None
    else:
        punkte += 5  # nennt keinen Prozessor, z. B. „App-Linux.tar.gz“ mit allen Varianten darin
    if not ist_archiv(name):
        punkte += 1  # ein einzelnes Programm ist einfacher als ein Paket
    return punkte


def hat_programme(assets):
    """Liegen im Release überhaupt Programme für bestimmte Betriebssysteme?"""
    for asset in assets or []:
        name = asset.get("name", "")
        if name.lower().endswith(KEIN_PROGRAMM):
            continue
        if _merkmale(name)[0]:
            return True
    return False


def waehlen(assets, rechner=None):
    """Das Release-Paket für diesen Rechner (dict aus der GitHub-Antwort) oder None."""
    rechner = rechner or dieser_rechner()
    beste, beste_punkte = None, None
    for asset in assets or []:
        punkte = _bewerten(asset.get("name", ""), rechner)
        if punkte is not None and (beste_punkte is None or punkte > beste_punkte):
            beste, beste_punkte = asset, punkte
    return beste


def _ausfuehrbar(pfad):
    if sys.platform.startswith("win"):
        return pfad.lower().endswith(".exe")
    try:
        with open(pfad, "rb") as datei:
            anfang = datei.read(4)
    except OSError:
        return False
    # ELF (Linux), Mach-O (Mac, auch universell), PE (Windows)
    return anfang in (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe") \
        or anfang[:2] == b"MZ"


def im_ordner_finden(ordner, rechner=None, repo_name=""):
    """Sucht in einem entpackten Paket das Programm für diesen Rechner. Pfad relativ zum Ordner."""
    rechner = rechner or dieser_rechner()
    kandidaten = []
    for wurzel, unterordner, namen in os.walk(ordner):
        unterordner[:] = [u for u in unterordner if not u.startswith(".") and u not in ("node_modules", "daten")]
        tiefe = os.path.relpath(wurzel, ordner).count(os.sep)
        for name in namen:
            pfad = os.path.join(wurzel, name)
            punkte = _bewerten(name, rechner, ist_datei_im_paket=True)
            if punkte is None or not _ausfuehrbar(pfad):
                continue
            if repo_name and _teile(repo_name) & _teile(name):
                punkte += 3
            kandidaten.append((-punkte, tiefe, len(name), os.path.relpath(pfad, ordner)))
    if not kandidaten:
        return None
    return sorted(kandidaten)[0][3].replace(os.sep, "/")


# ---------- README lesen ----------

_PORT_SCHALTER = re.compile(r"(?<![\w-])(--?(?:http-?)?port)\b(?!-)", re.I)
_ADRESS_SCHALTER = re.compile(r"(?<![\w-])(--?(?:addr|address|listen|bind|http))\b(?!-)[^\n]*?:\d{2,5}", re.I)
_SEITEN_SCHUELER = ("schueler", "schüler", "schuelerinnen", "student", "students", "klasse", "join", "mitmachen")
_SEITEN_LEHRKRAFT = ("lehrkraft", "lehrer", "lehrerin", "admin", "teacher", "verwaltung", "dashboard")


def startbefehl(readme):
    """Vorschlag für den Startbefehl mit Platzhaltern, z. B. „{programm} -addr :{port}“."""
    text = readme or ""
    treffer = _PORT_SCHALTER.search(text)
    if treffer:
        return f"{PLATZHALTER_PROGRAMM} {treffer.group(1)} {{port}}", True
    treffer = _ADRESS_SCHALTER.search(text)
    if treffer:
        return f"{PLATZHALTER_PROGRAMM} {treffer.group(1)} :{{port}}", True
    return PLATZHALTER_PROGRAMM, False


_PIN_SCHALTER = re.compile(r"(?<![\w-])(--?(?:pin|lehrer-?pin|passwort|lehrer-?passwort|password|admin-?password|kennwort))\b(?!-)", re.I)


def pin_option(text):
    """Option, mit der die App eine neue Lehrer-PIN bzw. ein Passwort setzt (z. B. „-pin“), sonst None."""
    treffer = _PIN_SCHALTER.search(text or "")
    return treffer.group(1) if treffer else None


def _seite(text, woerter):
    for wort in woerter:
        if re.search(r"(?<![A-Za-zÄÖÜäöüß/])/" + re.escape(wort) + r"(?![\w/.-])", text, re.I):
            return "/" + wort
    return None


def seiten(readme):
    """(Seite für die Klasse, Seite für die Lehrkraft) laut README, sonst None."""
    text = readme or ""
    return _seite(text, _SEITEN_SCHUELER), _seite(text, _SEITEN_LEHRKRAFT)


def titel(readme, repo_name):
    """Schöner Name aus der ersten Überschrift im README, wenn sie zum Repository passt.

    Aus „digilernbuehne“ wird so „DigiLernbühne“. Eine Überschrift, die etwas ganz
    anderes sagt („Installation“), wird nicht genommen.
    """
    treffer = re.search(r"^#\s+(.+?)\s*#*\s*$", readme or "", re.M)
    if not treffer:
        return None
    kandidat = treffer.group(1).strip()
    def kurz(text):
        text = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
        return re.sub(r"[^a-z0-9]", "", text)
    if 0 < len(kandidat) <= 60 and kurz(kandidat) == kurz(repo_name):
        return kandidat
    return None


def befehl_einsetzen(teile, programm, port, ordner):
    """Platzhalter in den Teilen eines zerlegten Startbefehls ersetzen."""
    werte = {"{programm}": programm or "", "{port}": str(port or ""), "{ordner}": ordner or ""}
    ergebnis = []
    for teil in teile:
        for platzhalter, wert in werte.items():
            teil = teil.replace(platzhalter, wert)
        ergebnis.append(teil)
    return ergebnis

