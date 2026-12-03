"""Versionen vergleichen und Apps von GitHub aktualisieren oder installieren.

Zwei Wege, je nachdem, wie die App auf den Rechner kam:

- Mit git geholt (Ordner .git vorhanden): „git pull --ff-only“.
- Als ZIP oder Paket: Die Zentrale lädt den neuesten Stand von GitHub
  (Hauptzweig, Release oder Release-Paket der NetzWerkstatt) und kopiert die
  Dateien in den Ordner. Dabei gilt:
    * Daten- und Einstellungsdateien der App (siehe „geschuetzt“ im Katalog)
      werden nie überschrieben.
    * Es werden keine Dateien gelöscht, nur neue Fassungen hineinkopiert.
  Welcher Stand installiert ist, merkt sich die Zentrale in .zentrale-stand.json
  im Ordner der App.
"""

import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from . import dateien

API = "https://api.github.com"
STAND_DATEI = ".zentrale-stand.json"
NIE_KOPIEREN = {".git", STAND_DATEI}
CACHE_SEKUNDEN = 15 * 60
_cache = {}


class UpdateFehler(Exception):
    pass


# ---------- GitHub ----------

def _holen(url, roh=False, zeitlimit=30):
    anfrage = urllib.request.Request(url, headers={
        "User-Agent": "Schulapp-Zentrale",
        "Accept": "*/*" if roh else "application/vnd.github+json",
    })
    try:
        with urllib.request.urlopen(anfrage, timeout=zeitlimit) as antwort:
            daten = antwort.read()
    except urllib.error.HTTPError as fehler:
        if fehler.code == 404:
            raise UpdateFehler("Auf GitHub nicht gefunden (Repository privat oder ohne Release?).") from None
        if fehler.code == 403:
            raise UpdateFehler("GitHub lässt gerade keine weiteren Abfragen zu. Bitte später noch einmal.") from None
        raise UpdateFehler(f"GitHub antwortet mit Fehler {fehler.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise UpdateFehler("Keine Verbindung zu GitHub. Ist der Rechner mit dem Internet verbunden?") from None
    return daten if roh else json.loads(daten)


def neuester_stand(app, frisch=False):
    """Was auf GitHub der neueste Stand ist: {version, datum, ...}."""
    schluessel = (app["repo"], app["update"])
    if not frisch and schluessel in _cache and time.time() - _cache[schluessel][0] < CACHE_SEKUNDEN:
        return _cache[schluessel][1]
    repo = app["repo"]
    if app["update"] == "zweig":
        info = _holen(f"{API}/repos/{repo}")
        zweig = info.get("default_branch") or "main"
        commit = _holen(f"{API}/repos/{repo}/commits/{zweig}")
        stand = {"version": commit["sha"][:7], "sha": commit["sha"],
                 "datum": commit["commit"]["committer"]["date"][:10],
                 "download": f"{API}/repos/{repo}/zipball/{commit['sha']}"}
    else:
        release = _holen(f"{API}/repos/{repo}/releases/latest")
        stand = {"version": release["tag_name"], "datum": (release.get("published_at") or "")[:10],
                 "download": release["zipball_url"]}
        if app["update"] == "release_paket":
            name = app["release_paket"]()
            passend = [a for a in release.get("assets", []) if a["name"] == name]
            if not passend:
                raise UpdateFehler(f"Im neuesten Release fehlt das Paket {name}.")
            stand["download"] = passend[0]["browser_download_url"]
            stand["paket"] = name
    _cache[schluessel] = (time.time(), stand)
    return stand


# ---------- installierter Stand ----------

def _git(ordner, *argumente, zeitlimit=60):
    extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
    try:
        return subprocess.run(["git", *argumente], cwd=ordner, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=zeitlimit, check=False, **extra)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(["git"], 1, "", "git hat zu lange gebraucht.")


def mit_git(ordner):
    return bool(ordner) and os.path.isdir(os.path.join(ordner, ".git")) and shutil.which("git")


def installierter_stand(app, ordner):
    if not ordner or not os.path.isdir(ordner):
        return None
    if mit_git(ordner):
        beschreibung = _git(ordner, "describe", "--tags", "--always").stdout.strip()
        datum = _git(ordner, "log", "-1", "--format=%cs").stdout.strip()
        return {"version": beschreibung or "unbekannt", "datum": datum, "quelle": "git"}
    gemerkt = dateien.lesen(os.path.join(ordner, STAND_DATEI))
    if gemerkt:
        try:
            return dict(json.loads(gemerkt), quelle="zentrale")
        except ValueError:
            pass
    stand_txt = dateien.lesen(os.path.join(ordner, "stand.txt")) or ""
    m = re.search(r"beschreibung:\s*(v\d[\w.\-]*)", stand_txt)
    if m:
        datum = re.search(r"datum:\s*(\d{4}-\d{2}-\d{2})", stand_txt)
        return {"version": m.group(1).split("-")[0], "datum": datum.group(1) if datum else "",
                "quelle": "zip"}
    return {"version": "unbekannt", "datum": "", "quelle": "unbekannt"}


def vergleich(app, ordner, frisch=False):
    """Installiert vs. GitHub. Gibt {installiert, neu, aktuell, fehler} zurück."""
    ergebnis = {"installiert": installierter_stand(app, ordner), "neu": None,
                "aktuell": None, "fehler": None}
    if not app.get("repo") or not app.get("update"):
        return ergebnis
    if mit_git(ordner):
        abruf = _git(ordner, "fetch", "--quiet")
        if abruf.returncode != 0:
            ergebnis["fehler"] = "git konnte GitHub nicht erreichen."
            return ergebnis
        fehlend = _git(ordner, "rev-list", "--count", "HEAD..@{u}").stdout.strip()
        ergebnis["aktuell"] = fehlend == "0"
        if fehlend.isdigit() and fehlend != "0":
            ergebnis["neu"] = {"version": f"{fehlend} neue Änderung(en)"}
        return ergebnis
    try:
        neu = neuester_stand(app, frisch)
    except UpdateFehler as fehler:
        ergebnis["fehler"] = str(fehler)
        return ergebnis
    ergebnis["neu"] = {"version": neu["version"], "datum": neu["datum"]}
    installiert = ergebnis["installiert"] or {}
    if installiert.get("sha"):
        ergebnis["aktuell"] = installiert["sha"] == neu.get("sha")
    elif installiert.get("version") not in (None, "unbekannt"):
        ergebnis["aktuell"] = installiert["version"] == neu["version"]
    return ergebnis


# ---------- Herunterladen und einspielen ----------

def _sicherer_name(name):
    name = name.replace("\\", "/")
    teile = [t for t in name.split("/") if t not in ("", ".")]
    if name.startswith("/") or ".." in teile or (teile and ":" in teile[0]):
        raise UpdateFehler(f"Unsicherer Dateiname im Paket: {name}")
    return teile


def entpacken(daten, ziel):
    """Entpackt ZIP oder tar.gz nach ziel. Gibt den Ordner mit dem Inhalt zurück."""
    if daten[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(daten)) as archiv:
            for eintrag in archiv.infolist():
                teile = _sicherer_name(eintrag.filename)
                if not teile:
                    continue
                pfad = os.path.join(ziel, *teile)
                if eintrag.is_dir():
                    os.makedirs(pfad, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(pfad), exist_ok=True)
                with archiv.open(eintrag) as quelle, open(pfad, "wb") as datei:
                    shutil.copyfileobj(quelle, datei)
                rechte = (eintrag.external_attr >> 16) & 0o777
                if rechte & 0o111:
                    os.chmod(pfad, 0o755)
    else:
        try:
            archiv = tarfile.open(fileobj=io.BytesIO(daten), mode="r:*")
        except tarfile.TarError:
            raise UpdateFehler("Das heruntergeladene Paket ist beschädigt.") from None
        with archiv:
            for eintrag in archiv.getmembers():
                teile = _sicherer_name(eintrag.name)
                if not teile or not (eintrag.isfile() or eintrag.isdir()):
                    continue  # keine Links o. Ä.
                pfad = os.path.join(ziel, *teile)
                if eintrag.isdir():
                    os.makedirs(pfad, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(pfad), exist_ok=True)
                with archiv.extractfile(eintrag) as quelle, open(pfad, "wb") as datei:
                    shutil.copyfileobj(quelle, datei)
                if eintrag.mode & 0o111:
                    os.chmod(pfad, 0o755)
    inhalt = os.listdir(ziel)
    if len(inhalt) == 1 and os.path.isdir(os.path.join(ziel, inhalt[0])):
        return os.path.join(ziel, inhalt[0])
    return ziel


def einspielen(quelle, ziel, geschuetzt):
    """Kopiert alle Dateien von quelle nach ziel, außer geschützten. Zählt sie."""
    geschuetzt = {g.strip("/").lower() for g in geschuetzt} | {n.lower() for n in NIE_KOPIEREN}
    anzahl = 0
    for ordner, unterordner, dateinamen in os.walk(quelle):
        relativ = os.path.relpath(ordner, quelle)
        teile = [] if relativ == "." else relativ.replace("\\", "/").split("/")
        if teile and teile[0].lower() in geschuetzt:
            unterordner[:] = []
            continue
        os.makedirs(os.path.join(ziel, *teile), exist_ok=True)
        for name in dateinamen:
            if not teile and name.lower() in geschuetzt:
                continue
            ziel_pfad = os.path.join(ziel, *teile, name)
            shutil.copy2(os.path.join(ordner, name), ziel_pfad)
            anzahl += 1
    return anzahl


def aktualisieren(app, ordner, melden=lambda text: None):
    """Holt den neuesten Stand in den (evtl. noch leeren) Ordner. Gibt einen Text zurück."""
    if not app.get("repo") or not app.get("update"):
        raise UpdateFehler("Für diese App ist kein GitHub-Repository eingetragen.")
    if mit_git(ordner):
        melden("Hole Änderungen mit git …")
        ergebnis = _git(ordner, "pull", "--ff-only", zeitlimit=300)
        if ergebnis.returncode != 0:
            raise UpdateFehler("git pull hat nicht geklappt:\n" + (ergebnis.stderr or ergebnis.stdout).strip())
        return (ergebnis.stdout.strip().splitlines() or ["Fertig."])[-1]
    melden("Frage GitHub nach dem neuesten Stand …")
    neu = neuester_stand(app, frisch=True)
    melden(f"Lade {neu['version']} herunter …")
    daten = _holen(neu["download"], roh=True, zeitlimit=300)
    os.makedirs(ordner, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zentrale-update-") as tmp:
        melden("Entpacke …")
        inhalt = entpacken(daten, tmp)
        melden("Kopiere die neuen Dateien …")
        anzahl = einspielen(inhalt, ordner, app.get("geschuetzt", []))
    stand = {"version": neu["version"], "datum": neu["datum"],
             "aktualisiert": time.strftime("%Y-%m-%d %H:%M")}
    if neu.get("sha"):
        stand["sha"] = neu["sha"]
    dateien.sicher_schreiben(os.path.join(ordner, STAND_DATEI),
                             json.dumps(stand, ensure_ascii=False, indent=2) + "\n")
    _cache.pop((app["repo"], app["update"]), None)
    return f"{neu['version']} eingespielt ({anzahl} Dateien)."
