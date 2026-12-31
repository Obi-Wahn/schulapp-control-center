"""Sicherung und Wiederherstellung: Einstellungen und Daten als eine ZIP-Datei.

Was je App mitkommt, steht im Katalog unter „sicherung“. Dazu kommen die
Einstellungen der Zentrale selbst. Aufbau der ZIP-Datei:

    sicherung.json                         was drin ist (Teile, Datum, Rechner)
    zentrale/zentrale-einstellungen.json   Einstellungen der Zentrale
    apps/<app-id>/<pfad>                   Dateien aus dem Ordner der App

Beim Wiederherstellen bleiben die Ordner-Pfade und der Port
der Zentrale so, wie sie auf diesem Rechner sind. So lässt sich eine
Sicherung vom Windows-PC auch auf dem Raspberry Pi einspielen.
"""

import copy
import datetime
import json
import os
import platform
import posixpath
import shutil
import sqlite3
import tempfile
import time
import zipfile

from . import dateien, einstellungen

FORMAT = 1
INHALT = "sicherung.json"
ZENTRALE_TEIL = "zentrale"
ZENTRALE_DATEI = "zentrale/zentrale-einstellungen.json"
SQLITE_ENDUNGEN = (".db", ".sqlite", ".sqlite3")
SQLITE_BEGLEITER = ("-wal", "-shm", "-journal")
NIE = {"__pycache__", ".DS_Store", "Thumbs.db"}
VORHER_BEHALTEN = 5  # automatische Sicherungen vor dem Wiederherstellen

# Diese Werte der Zentrale gehören zum Rechner, nicht in die Sicherung
ZENTRALE_BLEIBT = ("passwort", "port", "verwaltung_im_netz", "feste_adresse")
# Je App: Ordner und ob ihre Dateien hier schon auf die neuen Ports umgestellt sind
APP_BLEIBT = ("ordner", "port_umgezogen")


class SicherungFehler(ValueError):
    pass


# ---------- Was gibt es zu sichern? ----------

def _sicherbar(app):
    return bool(app.get("sicherung")) and app["art"] != "link"


def _ist_sqlite(pfad):
    if not pfad.lower().endswith(SQLITE_ENDUNGEN):
        return False
    try:
        with open(pfad, "rb") as datei:
            return datei.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _unter(rel, pfad):
    return rel == pfad or rel.startswith(pfad.rstrip("/") + "/")


def _dateien(ordner, pfad, ohne, schon=None):
    """(absoluter Pfad, Pfad in der App) aller Dateien unter pfad, ohne „ohne“."""
    schon = schon if schon is not None else set()
    start = os.path.join(ordner, *pfad.split("/"))
    if os.path.isfile(start):
        if pfad not in schon:
            schon.add(pfad)
            yield start, pfad
        return
    if not os.path.isdir(start):
        return
    for wurzel, unterordner, namen in os.walk(start):
        unter = os.path.relpath(wurzel, start)
        rel_wurzel = pfad if unter == "." else posixpath.join(pfad, *unter.split(os.sep))
        unterordner[:] = sorted(u for u in unterordner if u not in NIE
                                and not any(_unter(posixpath.join(rel_wurzel, u), o) for o in ohne))
        for name in sorted(namen):
            if name in NIE or name.startswith(".tmp-") or name.endswith(SQLITE_BEGLEITER):
                continue
            rel = posixpath.join(rel_wurzel, name)
            if rel in schon or any(_unter(rel, o) for o in ohne):
                continue
            voll = os.path.join(wurzel, name)
            if os.path.isfile(voll):
                schon.add(rel)
                yield voll, rel


def _groesse(eintraege):
    summe = 0
    for voll, _ in eintraege:
        try:
            summe += os.path.getsize(voll)
        except OSError:
            pass
    return summe


def app_dateien(app, ordner, mit_gross=False):
    """Alle Dateien, die von dieser App in die Sicherung kommen."""
    regel = app["sicherung"]
    ohne = regel.get("ohne", [])
    schon = set()
    for pfad in regel["pfade"]:
        yield from _dateien(ordner, pfad, ohne, schon)
    if mit_gross and regel.get("gross"):
        yield from _dateien(ordner, regel["gross"]["pfad"], ohne, schon)


def teile(zentrale):
    """Die Auswahl für „Sicherung herunterladen“: Zentrale und jede installierte App."""
    liste = [{"id": ZENTRALE_TEIL, "name": "Schulapp-Zentrale", "symbol": "🏫",
              "beschreibung": "Apps, Reihenfolge, Farb-Thema und weitere Einstellungen der Zentrale",
              "groesse": _groesse([(zentrale.konfig.pfad, "")])}]
    for app in zentrale.konfig.alle_apps():
        if not _sicherbar(app):
            continue
        ordner = zentrale.ordner(app)
        if not ordner or not os.path.isdir(ordner):
            continue
        eintrag = {"id": app["id"], "name": app["name"], "symbol": app["symbol"],
                   "beschreibung": ", ".join(app["sicherung"]["pfade"]),
                   "groesse": _groesse(app_dateien(app, ordner))}
        gross = app["sicherung"].get("gross")
        if gross:
            alles = _groesse(app_dateien(app, ordner, mit_gross=True))
            eintrag["gross"] = {"titel": gross["titel"], "groesse": alles - eintrag["groesse"]}
        liste.append(eintrag)
    return liste


# ---------- Sicherung schreiben ----------

def _sqlite_kopie(pfad, ziel):
    """Kopiert eine SQLite-Datenbank stimmig, auch wenn die App gerade hineinschreibt."""
    quelle = sqlite3.connect(f"file:{pfad}?mode=ro", uri=True, timeout=20)
    try:
        kopie = sqlite3.connect(ziel)
        try:
            quelle.backup(kopie)
        finally:
            kopie.close()
    finally:
        quelle.close()


def erstellen(zentrale, ziel, auswahl, gross=()):
    """Schreibt die Sicherung nach ziel. auswahl: IDs der Teile, gross: Apps mit großem Ordner."""
    auswahl = list(dict.fromkeys(auswahl))
    if not auswahl:
        raise SicherungFehler("Bitte mindestens einen Teil zum Sichern auswählen.")
    inhalt = {"format": FORMAT, "erstellt": datetime.datetime.now().isoformat(timespec="seconds"),
              "rechner": platform.node(), "teile": {}}
    with tempfile.TemporaryDirectory() as hilfe, \
            zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zip_:
        for teil in auswahl:
            if teil == ZENTRALE_TEIL:
                with zentrale.konfig.sperre:
                    text = json.dumps(zentrale.konfig.daten, ensure_ascii=False, indent=2) + "\n"
                zip_.writestr(ZENTRALE_DATEI, text)
                inhalt["teile"][teil] = {"name": "Schulapp-Zentrale", "dateien": 1}
                continue
            app = zentrale.konfig.app(teil)
            if not app or not _sicherbar(app):
                raise SicherungFehler(f"Für „{teil}“ gibt es nichts zu sichern.")
            ordner = zentrale.ordner(app)
            if not ordner or not os.path.isdir(ordner):
                raise SicherungFehler(f"{app['name']} ist auf diesem Rechner nicht installiert.")
            mit_gross = teil in gross
            anzahl = 0
            for voll, rel in app_dateien(app, ordner, mit_gross):
                name = f"apps/{teil}/{rel}"
                if _ist_sqlite(voll):
                    kopie = os.path.join(hilfe, f"{teil}-{anzahl}.db")
                    _sqlite_kopie(voll, kopie)
                    zip_.write(kopie, name)
                else:
                    try:
                        zip_.write(voll, name)
                    except FileNotFoundError:
                        continue  # gerade von der App gelöscht
                anzahl += 1
            ordner_im_zip = [p for p in app["sicherung"]["pfade"]
                             if os.path.isdir(os.path.join(ordner, *p.split("/")))]
            inhalt["teile"][teil] = {"name": app["name"], "dateien": anzahl, "ordner": ordner_im_zip,
                                     "gross": mit_gross}
        zip_.writestr(INHALT, json.dumps(inhalt, ensure_ascii=False, indent=2) + "\n")
    return inhalt


def dateiname(jetzt=None):
    jetzt = jetzt or datetime.datetime.now()
    return f"schulapp-sicherung-{jetzt:%Y-%m-%d-%H%M}.zip"


# ---------- Sicherung lesen ----------

def _sauberer_name(name):
    """Pfad in der ZIP-Datei prüfen: nur relative Pfade ohne „..“."""
    if "\\" in name or name.startswith("/") or ":" in name.split("/")[0]:
        return None
    teile_ = name.split("/")
    if any(t in ("", ".", "..") for t in teile_[:-1]) or teile_[-1] in (".", ".."):
        return None
    return name


def lesen(pfad):
    """Was steckt in der Sicherung? Prüft auch, ob es überhaupt eine ist."""
    try:
        with zipfile.ZipFile(pfad) as zip_:
            try:
                inhalt = json.loads(zip_.read(INHALT).decode("utf-8"))
            except KeyError:
                raise SicherungFehler("Das ist keine Sicherung der Schulapp-Zentrale.") from None
            namen = zip_.namelist()
            groesse = sum(i.file_size for i in zip_.infolist())
    except (zipfile.BadZipFile, OSError):
        raise SicherungFehler("Die Datei ist keine gültige ZIP-Datei.") from None
    except ValueError:
        raise SicherungFehler("Die Inhaltsangabe der Sicherung ist beschädigt.") from None
    if not isinstance(inhalt, dict) or not isinstance(inhalt.get("teile"), dict):
        raise SicherungFehler("Die Inhaltsangabe der Sicherung ist beschädigt.")
    if inhalt.get("format", 0) > FORMAT:
        raise SicherungFehler("Diese Sicherung stammt von einer neueren Zentrale. Bitte zuerst die Zentrale aktualisieren.")
    if any(_sauberer_name(n) is None for n in namen):
        raise SicherungFehler("Die Sicherung enthält ungültige Pfade und wird nicht eingespielt.")
    inhalt["groesse"] = groesse
    return inhalt


# ---------- Wiederherstellen ----------

def _klassen_an_konten_anpassen(neu):
    """Klassen und Profile, deren Lehrkraft es nicht (mehr) gibt, gehen an den ersten Admin."""
    konten = [k for k in neu.get("konten", []) if isinstance(k, dict)]
    ids = {k.get("id") for k in konten}
    demo = neu.get("demo") if isinstance(neu.get("demo"), dict) else {}
    if isinstance(demo.get("konto"), dict):
        ids.add(demo["konto"].get("id"))  # Profile der Demo-Lehrkraft (Test-Modus) bleiben bei ihr
    admin = next((k.get("id") for k in konten if k.get("rolle") == "admin" and not k.get("gesperrt")), None)
    klassen = neu.get("klassen") if isinstance(neu.get("klassen"), list) else []
    for klasse in klassen:
        if not isinstance(klasse, dict):
            continue
        if klasse.get("haupt") not in ids and admin:
            klasse["haupt"] = admin
        klasse["zugriff"] = [z for z in klasse.get("zugriff", []) if z in ids and z != klasse.get("haupt")]
    for profil in neu.get("profile", []) if isinstance(neu.get("profile"), list) else []:
        if isinstance(profil, dict) and profil.get("besitzer") and profil["besitzer"] not in ids:
            profil["besitzer"] = None


def zentrale_zusammenfuehren(aktuell, gesichert):
    """Einstellungen und Konten aus der Sicherung, aber Ordner und Port von diesem Rechner."""
    if not isinstance(gesichert, dict):
        raise SicherungFehler("Die Einstellungen der Zentrale in der Sicherung sind beschädigt.")
    neu = copy.deepcopy(gesichert)
    neu.setdefault("zentrale", {})
    neu.setdefault("apps", {})
    neu.setdefault("eigene_apps", [])
    if not isinstance(neu["zentrale"], dict) or not isinstance(neu["apps"], dict):
        raise SicherungFehler("Die Einstellungen der Zentrale in der Sicherung sind beschädigt.")
    # Konten kommen aus der Sicherung (z. B. nach einem SD-Karten-Defekt).
    # Hat die Sicherung keine mit Admin (ältere Fassung), bleiben die von hier,
    # damit sich niemand aussperrt.
    gesicherte = neu.get("konten") if isinstance(neu.get("konten"), list) else []
    if not any(isinstance(k, dict) and k.get("rolle") == "admin" and k.get("passwort") and not k.get("gesperrt")
               for k in gesicherte):
        neu["konten"] = copy.deepcopy(aktuell.get("konten", []))
    _klassen_an_konten_anpassen(neu)
    for schluessel in ZENTRALE_BLEIBT:
        if schluessel in aktuell.get("zentrale", {}):
            neu["zentrale"][schluessel] = aktuell["zentrale"][schluessel]
        else:
            neu["zentrale"].pop(schluessel, None)
    for app_id, werte in list(neu["apps"].items()):
        if not isinstance(werte, dict):
            del neu["apps"][app_id]
            continue
        for schluessel in APP_BLEIBT:
            werte.pop(schluessel, None)
        werte.pop("neues_passwort", None)  # einmalige Startoption, nicht nochmal setzen
    for app_id, werte in aktuell.get("apps", {}).items():
        for schluessel in APP_BLEIBT:
            if werte.get(schluessel):
                neu["apps"].setdefault(app_id, {})[schluessel] = werte[schluessel]
    # Eigene Apps: Ordner von diesem Rechner, wenn es die App hier schon gibt
    hier = {a.get("id"): a for a in aktuell.get("eigene_apps", []) if isinstance(a, dict)}
    for eintrag in neu["eigene_apps"]:
        if isinstance(eintrag, dict) and eintrag.get("id") in hier and hier[eintrag["id"]].get("ordner"):
            eintrag["ordner"] = hier[eintrag["id"]]["ordner"]
    return neu


def _datei_schreiben(zip_, info, ziel):
    os.makedirs(os.path.dirname(ziel), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(ziel))
    try:
        with os.fdopen(fd, "wb") as aus, zip_.open(info) as ein:
            shutil.copyfileobj(ein, aus, 1024 * 1024)
        os.replace(tmp, ziel)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _ordner_leeren(ordner, pfad, ohne):
    """Inhalt eines App-Ordners entfernen, bis auf „ohne“ (z. B. daten/sicherungen)."""
    start = os.path.join(ordner, *pfad.split("/"))
    if not os.path.isdir(start):
        return
    for name in os.listdir(start):
        rel = f"{pfad}/{name}"
        if any(o == rel for o in ohne):
            continue
        voll = os.path.join(start, name)
        if any(_unter(o, rel) for o in ohne) and os.path.isdir(voll) and not os.path.islink(voll):
            _ordner_leeren(ordner, rel, ohne)
        elif os.path.isdir(voll) and not os.path.islink(voll):
            shutil.rmtree(voll)
        else:
            os.unlink(voll)


def _app_einspielen(zip_, app, ordner, teil_info):
    regel = app["sicherung"]
    erlaubt = list(regel["pfade"]) + ([regel["gross"]["pfad"]] if regel.get("gross") else [])
    ohne = regel.get("ohne", [])
    praefix = f"apps/{app['id']}/"
    eintraege = []
    for info in zip_.infolist():
        if not info.filename.startswith(praefix) or info.is_dir():
            continue
        rel = info.filename[len(praefix):]
        if not any(_unter(rel, p) for p in erlaubt) or any(_unter(rel, o) for o in ohne):
            continue  # gehört nicht zu dem, was diese App sichert
        eintraege.append((info, rel))
    # Ordner aus „pfade“ ganz ersetzen, damit kein alter Stand übrig bleibt
    for pfad in teil_info.get("ordner", []):
        if pfad in regel["pfade"]:
            _ordner_leeren(ordner, pfad, ohne)
    # Begleitdateien einer Datenbank (-wal, -shm) gehören zum alten Stand
    for _, rel in eintraege:
        if rel.lower().endswith(SQLITE_ENDUNGEN):
            for endung in SQLITE_BEGLEITER:
                begleiter = os.path.join(ordner, *rel.split("/")) + endung
                if os.path.exists(begleiter):
                    os.unlink(begleiter)
    for info, rel in eintraege:
        _datei_schreiben(zip_, info, os.path.join(ordner, *rel.split("/")))
    return len(eintraege)


def vorher_sichern(zentrale, ordner_sicherungen, auswahl):
    """Automatische Sicherung des jetzigen Stands, bevor etwas überschrieben wird."""
    os.makedirs(ordner_sicherungen, exist_ok=True)
    vorhanden = [t for t in auswahl if t == ZENTRALE_TEIL or (
        zentrale.konfig.app(t) and zentrale.ordner(zentrale.konfig.app(t))
        and os.path.isdir(zentrale.ordner(zentrale.konfig.app(t))))]
    if not vorhanden:
        return None
    name = f"vor-wiederherstellung-{datetime.datetime.now():%Y-%m-%d-%H%M%S}.zip"
    ziel = os.path.join(ordner_sicherungen, name)
    erstellen(zentrale, ziel, vorhanden)
    alte = sorted(n for n in os.listdir(ordner_sicherungen)
                  if n.startswith("vor-wiederherstellung-") and n.endswith(".zip"))
    for alt in alte[:-VORHER_BEHALTEN]:
        try:
            os.unlink(os.path.join(ordner_sicherungen, alt))
        except OSError:
            pass
    return ziel


def wiederherstellen(zentrale, pfad, auswahl, ordner_sicherungen):
    """Spielt die gewählten Teile ein. Laufende Apps werden dafür kurz gestoppt."""
    inhalt = lesen(pfad)
    auswahl = [t for t in dict.fromkeys(auswahl)]
    if not auswahl:
        raise SicherungFehler("Bitte mindestens einen Teil zum Wiederherstellen auswählen.")
    fehlt = [t for t in auswahl if t not in inhalt["teile"]]
    if fehlt:
        raise SicherungFehler("Diese Teile sind nicht in der Sicherung: " + ", ".join(fehlt))
    apps = {}
    for teil in auswahl:
        if teil == ZENTRALE_TEIL:
            continue
        app = zentrale.konfig.app(teil)
        if not app or not _sicherbar(app):
            raise SicherungFehler(f"„{inhalt['teile'][teil].get('name', teil)}“ kennt diese Zentrale nicht.")
        ordner = zentrale.ordner(app)
        if not ordner or not os.path.isdir(ordner):
            raise SicherungFehler(f"{app['name']} ist auf diesem Rechner noch nicht installiert. "
                                  "Bitte zuerst installieren, dann die Daten wiederherstellen.")
        apps[teil] = (app, ordner)
    frei = shutil.disk_usage(ordner_sicherungen if os.path.isdir(ordner_sicherungen)
                             else os.path.dirname(ordner_sicherungen)).free
    if inhalt["groesse"] * 2 > frei:
        raise SicherungFehler("Auf diesem Rechner ist nicht genug Platz frei für die Wiederherstellung.")

    vorher = vorher_sichern(zentrale, ordner_sicherungen, auswahl)
    ergebnis = {"vorher": os.path.basename(vorher) if vorher else None, "teile": []}
    with zipfile.ZipFile(pfad) as zip_:
        if ZENTRALE_TEIL in auswahl:
            try:
                gesichert = json.loads(zip_.read(ZENTRALE_DATEI).decode("utf-8-sig"))
            except (KeyError, ValueError):
                raise SicherungFehler("Die Einstellungen der Zentrale fehlen in der Sicherung.") from None
            with zentrale.konfig.sperre:
                neu = zentrale_zusammenfuehren(zentrale.konfig.daten, gesichert)
                dateien.sicher_schreiben(zentrale.konfig.pfad,
                                         json.dumps(neu, ensure_ascii=False, indent=2) + "\n")
                zentrale.konfig.laden()
            ergebnis["teile"].append("Schulapp-Zentrale")
        for teil, (app, ordner) in apps.items():
            lief = zentrale.prozesse.laeuft(teil)
            if lief:
                zentrale.prozesse.stoppen(teil)
                time.sleep(0.3)  # Windows gibt Dateien manchmal erst kurz danach frei
            try:
                _app_einspielen(zip_, app, ordner, inhalt["teile"][teil])
                # Eine ältere Sicherung kann noch die alten Ports (8000, 8080 …) enthalten
                zentrale.konfig.app_setzen(teil, port_umgezogen=None)
                einstellungen.port_umziehen(app, ordner, zentrale.konfig)
            finally:
                if lief:
                    zentrale.prozesse.starten(app, ordner, zentrale.konfig)
            ergebnis["teile"].append(app["name"])
    return ergebnis
