"""Versionen vergleichen und Apps von GitHub aktualisieren oder installieren.

Zwei Wege, je nachdem, wie die App auf den Rechner kam:

- Mit git geholt (Ordner .git vorhanden): „git pull --ff-only“.
- Als ZIP oder Paket: Die Zentrale lädt den neuesten Stand von GitHub
  (Hauptzweig, Release, Release-Paket der NetzWerkstatt oder das passende
  Programm aus dem Release einer selbst ergänzten Server-App) und kopiert die
  Dateien in den Ordner. Dabei gilt:
    * Daten- und Einstellungsdateien der App (siehe „geschuetzt“ im Katalog)
      werden nie überschrieben.
    * Es werden keine Dateien gelöscht, nur neue Fassungen hineinkopiert.
      Unveränderte Dateien bleiben, wie sie sind.
  Welcher Stand installiert ist, merkt sich die Zentrale in .zentrale-stand.json
  im Ordner der App.
"""

import filecmp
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

from . import dateien, programme

API = "https://api.github.com"
STAND_DATEI = ".zentrale-stand.json"
NIE_KOPIEREN = {".git", STAND_DATEI}
CACHE_SEKUNDEN = 15 * 60
_cache = {}


class UpdateFehler(Exception):
    kurz = "Prüfen nicht möglich"


class NichtErreichbar(UpdateFehler):
    """Das Repository ist für diesen Rechner nicht sichtbar, meist weil es privat ist.

    GitHub antwortet bei privaten Repositories ohne Anmeldung mit „404 Not Found“,
    genau wie bei einem gelöschten. Die Zentrale meldet sich bewusst nicht bei
    GitHub an; die Lehrkraft bekommt stattdessen eine Erklärung, was sie tun kann.
    """

    kurz = "Repository nicht erreichbar"

    def __init__(self, repo):
        super().__init__(
            f"Das GitHub-Repository „{repo}“ ist nicht öffentlich erreichbar, wahrscheinlich ist es privat "
            "(oder es wurde umbenannt oder gelöscht). Installieren, Aktualisieren und die Suche nach "
            "Updates gehen deshalb nicht. Eine schon installierte App läuft trotzdem weiter. "
            "Abhilfe: Die Besitzerin oder den Besitzer bitten, das Repository öffentlich zu machen oder "
            "die App als ZIP-Datei weiterzugeben. Den entpackten Ordner dann bei der App eintragen "
            "(„Ordner angeben“, „Einstellungen“ oder bei eigenen Apps „Bearbeiten“).")
        self.repo = repo


class KeinRelease(UpdateFehler):
    kurz = "noch kein Release"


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
            raise _NichtGefunden() from None
        if fehler.code in (403, 429) and fehler.headers.get("X-RateLimit-Remaining") == "0":
            raise UpdateFehler("GitHub lässt von diesem Netz gerade keine weiteren Abfragen zu "
                               "(höchstens 60 pro Stunde). Bitte in einer Stunde noch einmal.") from None
        if fehler.code == 403:
            raise UpdateFehler("GitHub verweigert den Zugriff (Fehler 403). Vielleicht blockiert das "
                               "Schulnetz GitHub, oder die Abfragegrenze ist erreicht.") from None
        raise UpdateFehler(f"GitHub antwortet mit Fehler {fehler.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise UpdateFehler("Keine Verbindung zu GitHub. Ist der Rechner mit dem Internet verbunden?") from None
    return daten if roh else json.loads(daten)


class _NichtGefunden(UpdateFehler):
    """404 von GitHub. Was genau fehlt, entscheidet erst der Aufrufer."""


def _repo_holen(repo, pfad=""):
    """Wie _holen, macht aus einem 404 aber eine verständliche Meldung."""
    try:
        return _holen(f"{API}/repos/{repo}{pfad}")
    except _NichtGefunden:
        if not pfad:
            raise NichtErreichbar(repo) from None
    # Das Repository selbst gibt es vielleicht, nur das Gefragte nicht
    try:
        _holen(f"{API}/repos/{repo}")
    except _NichtGefunden:
        raise NichtErreichbar(repo) from None
    if pfad.startswith("/releases"):
        raise KeinRelease(f"Für „{repo}“ gibt es auf GitHub noch kein Release, das sich installieren ließe.")
    raise UpdateFehler(f"Auf GitHub fehlt etwas in „{repo}“ ({pfad}).")


# Typische Startdateien eines Servers und der Befehl, mit dem die Zentrale ihn startet
SERVER_DATEIEN = (("server.py", "python server.py"), ("app.py", "python app.py"), ("main.py", "python main.py"),
                  ("server.js", "node server.js"), ("app.js", "node app.js"))
HTML_ORDNER = ("docs", "public", "dist", "www", "web")


def _release_holen(repo):
    """Das neueste Release oder None, wenn es keins gibt."""
    try:
        return _holen(f"{API}/repos/{repo}/releases/latest")
    except _NichtGefunden:
        return None


def _readme_holen(namen):
    for name in sorted(namen):
        eintrag = namen[name]
        if name.startswith("readme") and eintrag.get("type") == "file" and eintrag.get("download_url"):
            try:
                return _holen(eintrag["download_url"], roh=True).decode("utf-8", "replace")
            except UpdateFehler:
                return ""
    return ""


def _als_programm_erkennen(ergebnis, release, namen):
    """Server-Programm aus dem Release, z. B. eine Go-App als einzelne Datei je System."""
    readme = _readme_holen(namen)
    befehl, port_erkannt = programme.startbefehl(readme)
    schueler, lehrkraft = programme.seiten(readme)
    system, prozessor = programme.dieser_rechner()
    ergebnis["name"] = programme.titel(readme, ergebnis["name"]) or ergebnis["name"]
    ergebnis.update(art="server", quelle="release", befehl=befehl, pfad=schueler or "/",
                    admin=lehrkraft or "", version=release.get("tag_name") or "")
    hinweise = []
    paket = programme.waehlen(release.get("assets"))
    if paket:
        ergebnis["programm"] = paket["name"]
        ergebnis["groesse_kb"] = (paket.get("size") or 0) // 1024
    else:
        hinweise.append(f"Im neuesten Release ({release.get('tag_name')}) ist kein Programm für diesen "
                        f"Rechner ({programme.SYSTEM_NAMEN[system]}, {prozessor}) dabei.")
    if not port_erkannt:
        hinweise.append("Wie das Programm seinen Port bekommt, steht nicht im README. Die Zentrale übergibt "
                        "ihn als Umgebungsvariable PORT. Hat die App dafür eine Option, bitte im Startbefehl "
                        "ergänzen, z. B. „{programm} --port {port}“.")
    if hinweise:
        ergebnis["hinweis"] = " ".join(hinweise)
    return ergebnis


def repo_erkennen(repo):
    """Schaut in ein öffentliches GitHub-Repository und schlägt vor, wie die App eingebunden wird.

    Ergebnis: repo, name, beschreibung, groesse_kb und
    art = "ordner" (mit startdatei), "server" (mit befehl) oder None (nicht erkannt).
    Bei Programmen aus dem Release zusätzlich quelle="release", programm, pfad und admin.
    """
    info = _repo_holen(repo)
    repo = info.get("full_name") or repo
    zweig = info.get("default_branch") or "main"
    ergebnis = {
        "repo": repo,
        "name": (info.get("name") or repo.split("/")[-1]).replace("_", " "),
        "beschreibung": (info.get("description") or "").strip()[:160],
        "groesse_kb": info.get("size") or 0,
        "art": None,
    }
    inhalt = _repo_holen(repo, f"/contents/?ref={zweig}")
    namen = {e["name"].lower(): e for e in inhalt if isinstance(e, dict)}
    dateinamen = {n for n, e in namen.items() if e.get("type") == "file"}
    # Fertige Programme je Betriebssystem im Release (Go, Rust …): Die braucht kein Node oder Python
    release = _release_holen(repo)
    if release and programme.hat_programme(release.get("assets")):
        return _als_programm_erkennen(ergebnis, release, namen)
    if "package.json" in dateinamen:
        try:
            paket = json.loads(_holen(namen["package.json"]["download_url"], roh=True))
        except (UpdateFehler, ValueError, KeyError, TypeError):
            paket = {}
        if isinstance(paket, dict) and isinstance(paket.get("scripts"), dict) and paket["scripts"].get("start"):
            ergebnis.update(art="server", befehl="npm start")
            if paket.get("dependencies"):
                ergebnis["hinweis"] = ("Die App braucht Node-Pakete: Vor dem ersten Start einmal "
                                       "„npm install“ in ihrem Ordner ausführen.")
            return ergebnis
    # Eine index.html ganz oben ist fast immer eine HTML-App, auch wenn daneben app.js o. ä. liegt
    if "index.html" in dateinamen:
        ergebnis.update(art="ordner", startdatei=namen["index.html"]["name"])
        return ergebnis
    for datei, befehl in SERVER_DATEIEN:
        if datei in dateinamen:
            ergebnis.update(art="server", befehl=befehl)
            if datei.endswith(".py") and "requirements.txt" in dateinamen:
                ergebnis["hinweis"] = ("Die App braucht Python-Pakete: Vor dem ersten Start einmal "
                                       "„pip install -r requirements.txt“ in ihrem Ordner ausführen.")
            return ergebnis
    for ordner in HTML_ORDNER:
        if namen.get(ordner, {}).get("type") == "dir":
            try:
                unten = _repo_holen(repo, f"/contents/{namen[ordner]['name']}?ref={zweig}")
            except UpdateFehler:
                continue
            if any(isinstance(e, dict) and e.get("name", "").lower() == "index.html" for e in unten):
                ergebnis.update(art="ordner", startdatei=f"{namen[ordner]['name']}/index.html")
                return ergebnis
    html = sorted(e["name"] for n, e in namen.items() if e.get("type") == "file" and n.endswith((".html", ".htm")))
    if html:
        ergebnis.update(art="ordner", startdatei=html[0])
    return ergebnis


# ---------- Versionsnummern (Tags wie v1.58.1) ----------

NUMMER = re.compile(r"[vV]?\d+(\.\d+)+([-+.]?[0-9A-Za-z][0-9A-Za-z.+\-]*)?")
# Zeile der git-Antwort: vierstellige Länge, Commit, Name; „^{}“ nennt bei Tags mit Text den Commit dahinter
TAG_ZEILE = re.compile(rb"^[0-9a-f]{4}([0-9a-f]{40,64}) refs/tags/([^\s^]+)(\^\{\})?$", re.MULTILINE)


def _beste_nummer(namen):
    """Die höchste Versionsnummer aus einer Liste von Tags oder None. Fertige Versionen vor „-beta“."""
    nummern = [n for n in namen if NUMMER.fullmatch(n)]

    def rang(name):
        zahlen = re.match(r"[vV]?(\d+(?:\.\d+)+)", name).group(1)
        return [int(z) for z in zahlen.split(".")], "-" not in name, name

    return max(nummern, key=rang, default=None)


def _nummern_holen(repo):
    """Welcher Commit welche Versionsnummer trägt: {sha: "v1.58.1"}. None, wenn GitHub nicht antwortet.

    Fragt wie git selbst. Das ist eine einzige Abfrage für alle Tags und zählt
    nicht zu den 60 Abfragen pro Stunde der GitHub-API.
    """
    try:
        antwort = _holen(f"https://github.com/{repo}.git/info/refs?service=git-upload-pack", roh=True)
    except UpdateFehler:
        return None  # die Nummer ist nur Anzeige, das Prüfen soll daran nicht scheitern
    commits = {}
    for sha, name, dahinter in TAG_ZEILE.findall(antwort):
        name = name.decode("utf-8", "replace")
        if dahinter or name not in commits:
            commits[name] = sha.decode()
    namen = {}
    for name, sha in commits.items():
        namen.setdefault(sha, []).append(name)
    nummern = {sha: _beste_nummer(liste) for sha, liste in namen.items()}
    return {sha: nummer for sha, nummer in nummern.items() if nummer}


def neuester_stand(app, frisch=False):
    """Was auf GitHub der neueste Stand ist: {version, datum, ...}.

    Beim Hauptzweig ist die Version die Versionsnummer, die genau zu diesem
    Commit gehört, sonst die Kurzform des Commits.
    """
    schluessel = (app["repo"], app["update"])
    if not frisch and schluessel in _cache and time.time() - _cache[schluessel][0] < CACHE_SEKUNDEN:
        return _cache[schluessel][1]
    repo = app["repo"]
    if app["update"] == "zweig":
        info = _repo_holen(repo)
        zweig = info.get("default_branch") or "main"
        commit = _repo_holen(repo, f"/commits/{zweig}")
        nummern = _nummern_holen(repo)
        stand = {"version": (nummern or {}).get(commit["sha"]) or commit["sha"][:7], "sha": commit["sha"],
                 "nummern": nummern,
                 "datum": commit["commit"]["committer"]["date"][:10],
                 "download": f"{API}/repos/{repo}/zipball/{commit['sha']}"}
    else:
        release = _repo_holen(repo, "/releases/latest")
        stand = {"version": release["tag_name"], "datum": (release.get("published_at") or "")[:10],
                 "download": release["zipball_url"]}
        if app["update"] == "release_programm":
            paket = programme.waehlen(release.get("assets"))
            if not paket:
                system, prozessor = programme.dieser_rechner()
                raise UpdateFehler(f"Im neuesten Release ({release['tag_name']}) ist kein Programm für "
                                   f"diesen Rechner ({programme.SYSTEM_NAMEN[system]}, {prozessor}) dabei.")
            stand["download"] = paket["browser_download_url"]
            stand["paket"] = paket["name"]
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
    # Nie nach Benutzername oder Passwort fragen (auch kein Anmeldefenster unter Windows):
    # Die Zentrale läuft ohne Konsole, eine Abfrage würde ewig warten.
    umgebung = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    try:
        return subprocess.run(["git", *argumente], cwd=ordner, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=zeitlimit, check=False,
                              env=umgebung, **extra)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(["git"], 1, "", "git hat zu lange gebraucht.")


GIT_KEIN_ZUGANG = ("authentication failed", "could not read username", "repository not found",
                   "terminal prompts disabled", "permission denied", "403")


def _git_fehler(app, ergebnis, was):
    text = (ergebnis.stderr or ergebnis.stdout or "").strip()
    if any(merkmal in text.lower() for merkmal in GIT_KEIN_ZUGANG):
        return NichtErreichbar(app.get("repo") or "?")
    return UpdateFehler(f"{was} hat nicht geklappt:\n{text}")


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
            fehler = _git_fehler(app, abruf, "git fetch")
            if not isinstance(fehler, NichtErreichbar):
                fehler = UpdateFehler("git konnte GitHub nicht erreichen. Ist der Rechner mit dem Internet verbunden?")
            ergebnis["fehler"], ergebnis["fehler_kurz"] = str(fehler), fehler.kurz
            return ergebnis
        fehlend = _git(ordner, "rev-list", "--count", "HEAD..@{u}").stdout.strip()
        ergebnis["aktuell"] = fehlend == "0"
        if fehlend.isdigit() and fehlend != "0":
            nummer = _beste_nummer(_git(ordner, "tag", "--points-at", "@{u}").stdout.split())
            ergebnis["neu"] = {"version": nummer or f"{fehlend} neue Änderung(en)"}
        return ergebnis
    try:
        neu = neuester_stand(app, frisch)
    except UpdateFehler as fehler:
        ergebnis["fehler"], ergebnis["fehler_kurz"] = str(fehler), fehler.kurz
        return ergebnis
    ergebnis["neu"] = {"version": neu["version"], "datum": neu["datum"]}
    installiert = ergebnis["installiert"] or {}
    if installiert.get("sha"):
        ergebnis["aktuell"] = installiert["sha"] == neu.get("sha")
        if neu.get("nummern") is not None:
            # Auch für Apps, die vor den Versionsnummern oder vor dem Release geholt wurden
            installiert["version"] = neu["nummern"].get(installiert["sha"]) or installiert["sha"][:7]
    elif installiert.get("version") not in (None, "unbekannt"):
        ergebnis["aktuell"] = installiert["version"] == neu["version"]
    return ergebnis


def _gleicher_stand(app, ordner, installiert, neu):
    """Ob der installierte Stand (ohne git) schon der neueste von GitHub ist.

    Nur wenn die Zentrale das sicher weiß: Bei unbekanntem Stand oder fehlendem
    Programm wird wie bisher heruntergeladen.
    """
    installiert = installiert or {}
    if installiert.get("sha"):
        gleich = installiert["sha"] == neu.get("sha")
    elif installiert.get("version") not in (None, "", "unbekannt"):
        gleich = installiert["version"] == neu["version"]
    else:
        return False
    if gleich and app.get("update") == "release_programm":
        # Programm für diesen Rechner muss da sein (z. B. nach Umzug auf einen Pi)
        gleich = bool(programm_pfad(ordner)) and installiert.get("paket") in (None, neu.get("paket"))
    return gleich


def schon_aktuell(app, ordner):
    """Fragt GitHub, ob die installierte App schon aktuell ist. Gibt dann ihre Version zurück, sonst None.

    Lädt nichts herunter. Mit git zählt „git fetch“ die fehlenden Änderungen.
    """
    if not app.get("repo") or not app.get("update") or not ordner or not os.path.isdir(ordner):
        return None
    if mit_git(ordner):
        ergebnis = vergleich(app, ordner, frisch=True)
        if ergebnis.get("aktuell"):
            return (ergebnis.get("installiert") or {}).get("version") or "aktuell"
        return None
    try:
        neu = neuester_stand(app, frisch=True)
    except UpdateFehler:
        return None  # den Fehler meldet gleich das Aktualisieren selbst
    if _gleicher_stand(app, ordner, installierter_stand(app, ordner), neu):
        return neu["version"]
    return None


def schon_aktuell_text(version):
    return f"Schon auf dem neuesten Stand ({version}). Es wurde nichts heruntergeladen."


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
    """Kopiert alle Dateien von quelle nach ziel, außer geschützten. Zählt die geänderten.

    Gleiche Dateien werden nicht neu geschrieben. Das schont z. B. die Startdatei
    unter Windows, die während des Updates noch geöffnet ist.
    """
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
            quell_pfad = os.path.join(ordner, name)
            if os.path.isfile(ziel_pfad) and filecmp.cmp(quell_pfad, ziel_pfad, shallow=False):
                continue
            shutil.copy2(quell_pfad, ziel_pfad)
            anzahl += 1
    return anzahl


def _ist_archiv(name, daten):
    return programme.ist_archiv(name) or daten[:2] == b"PK" or daten[:2] == b"\x1f\x8b"


def _programm_einspielen(app, paket, daten, ordner, melden):
    """Ein Programm aus dem Release in den Ordner legen. Gibt (Programm relativ zum Ordner, Anzahl) zurück.

    Ein einzelnes Programm kommt unter seinem Namen aus dem Release in den Ordner.
    Ein Paket (ZIP, tar.gz) wird entpackt; darin sucht die Zentrale das Programm
    für diesen Rechner. Daten der App (alles, was nicht im Paket steckt) bleiben.
    """
    if _ist_archiv(paket, daten):
        with tempfile.TemporaryDirectory(prefix="zentrale-update-") as tmp:
            melden("Entpacke …")
            inhalt = entpacken(daten, tmp)
            programm = programme.im_ordner_finden(inhalt, repo_name=(app.get("repo") or "").split("/")[-1])
            if not programm:
                raise UpdateFehler(f"Im Paket {paket} steckt kein Programm für diesen Rechner.")
            melden("Kopiere die neuen Dateien …")
            anzahl = einspielen(inhalt, ordner, app.get("geschuetzt", []))
    else:
        teile = _sicherer_name(paket)
        if len(teile) != 1:
            raise UpdateFehler(f"Unsicherer Dateiname im Release: {paket}")
        programm = teile[0]
        ziel = os.path.join(ordner, programm)
        neu = ziel + ".neu"
        with open(neu, "wb") as datei:
            datei.write(daten)
        os.replace(neu, ziel)
        anzahl = 1
    pfad = os.path.join(ordner, *programm.split("/"))
    if os.name != "nt":
        os.chmod(pfad, 0o755)
    return programm, anzahl


def programm_pfad(ordner):
    """Das Programm, das die Zentrale zuletzt aus einem Release geholt hat, oder None."""
    gemerkt = dateien.lesen(os.path.join(ordner, STAND_DATEI)) if ordner else None
    try:
        programm = json.loads(gemerkt).get("programm") if gemerkt else None
    except (ValueError, AttributeError):
        return None
    if not programm:
        return None
    pfad = os.path.join(ordner, *_sicherer_name(programm))
    return pfad if os.path.isfile(pfad) else None


def aktualisieren(app, ordner, melden=lambda text: None):
    """Holt den neuesten Stand in den (evtl. noch leeren) Ordner. Gibt einen Text zurück."""
    if not app.get("repo") or not app.get("update"):
        raise UpdateFehler("Für diese App ist kein GitHub-Repository eingetragen.")
    if mit_git(ordner):
        melden("Hole Änderungen mit git …")
        ergebnis = _git(ordner, "pull", "--ff-only", zeitlimit=300)
        if ergebnis.returncode != 0:
            raise _git_fehler(app, ergebnis, "git pull")
        return (ergebnis.stdout.strip().splitlines() or ["Fertig."])[-1]
    melden("Frage GitHub nach dem neuesten Stand …")
    neu = neuester_stand(app, frisch=True)
    if _gleicher_stand(app, ordner, installierter_stand(app, ordner), neu):
        return schon_aktuell_text(neu["version"])
    melden(f"Lade {neu['version']} herunter …")
    daten = _holen(neu["download"], roh=True, zeitlimit=600)
    os.makedirs(ordner, exist_ok=True)
    programm = None
    if app["update"] == "release_programm":
        programm, anzahl = _programm_einspielen(app, neu["paket"], daten, ordner, melden)
    else:
        with tempfile.TemporaryDirectory(prefix="zentrale-update-") as tmp:
            melden("Entpacke …")
            inhalt = entpacken(daten, tmp)
            melden("Kopiere die neuen Dateien …")
            anzahl = einspielen(inhalt, ordner, app.get("geschuetzt", []))
    stand = {"version": neu["version"], "datum": neu["datum"],
             "aktualisiert": time.strftime("%Y-%m-%d %H:%M")}
    if programm:
        stand["programm"] = programm
        stand["paket"] = neu["paket"]
    if neu.get("sha"):
        stand["sha"] = neu["sha"]
    dateien.sicher_schreiben(os.path.join(ordner, STAND_DATEI),
                             json.dumps(stand, ensure_ascii=False, indent=2) + "\n")
    _cache.pop((app["repo"], app["update"]), None)
    if programm:
        return f"{neu['version']} eingespielt (Programm {programm.split('/')[-1]})."
    return f"{neu['version']} eingespielt ({anzahl} Dateien)."
