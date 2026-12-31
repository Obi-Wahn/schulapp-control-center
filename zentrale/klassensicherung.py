"""Klassen sichern, löschen und wieder einspielen (Schuljahreswechsel).

Zu einer Klasse gehört, was die Zentrale über sie weiß (Name, Code, Apps, Lehrkräfte,
Kinderliste mit Codes nur als Hash), und was Apps mit „klassen_daten“ im Katalog für sie
speichern (NetzWerkstatt, Zeitstrahl-Werkstatt).

Läuft eine solche App, macht sie das Sichern, Löschen und Einspielen selbst
(POST /api/zentrale/klasse mit einem Einmal-Schlüssel), denn sie hält die Klassen im
Speicher. Läuft sie nicht, liest und schreibt die Zentrale die Dateien im App-Ordner direkt.
Eine laufende App, die den Aufruf noch nicht kennt (ältere Fassung), bricht den Vorgang ab:
Unter ihr Dateien zu löschen, die sie gleich wieder schreibt, hilft niemandem.

Die Sicherung ist eine ZIP-Datei:

    klassen-sicherung.json             Inhaltsangabe mit den Klassen aus der Zentrale
    klassen/<Klasse>/<App>/<Datei>     die Daten jeder App
"""

import base64
import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import urllib.error
import urllib.request
import zipfile

from . import einstellungen
from .konto import ADMIN

INHALT = "klassen-sicherung.json"
TYP = "klassen-sicherung"
FORMAT = 1
MAX_GROESSE = 1024 * 1024 * 1024   # entpackt, über alle Klassen


class KlassenFehler(ValueError):
    pass


# ---------- Apps mit Daten je Klasse ----------

def apps_mit_klassen(z):
    """Installierte Apps, die Daten je Klasse speichern: [(app, ordner)]."""
    out = []
    for app in z.konfig.alle_apps():
        anmeldung = app.get("zentrale_anmeldung") or {}
        if not anmeldung.get("klassen_daten"):
            continue
        ordner = z.ordner(app)
        if ordner and os.path.isdir(ordner):
            out.append((app, ordner))
    return out


def _pfad(app, ordner, klassen_id):
    rel = app["zentrale_anmeldung"]["klassen_daten"].format(id=klassen_id)
    return os.path.join(ordner, *rel.split("/"))


def _laeuft(z, app):
    """Port der laufenden App, sonst None. Läuft sie ohne Geheimnis der Zentrale, geht es nicht."""
    if not z.prozesse.laeuft(app["id"]):
        return None
    port = einstellungen.port(app, z.ordner(app), z.konfig)
    if not z.schluessel.faehig(app, port):
        raise KlassenFehler(f"{app['name']} läuft noch ohne die Anmeldung der Zentrale. Bitte "
                            f"{app['name']} aktualisieren und neu starten.")
    return port


def _aufruf(z, app, port, pfad, rolle, klasse=None, **mehr):
    """POST an die laufende App. Gibt die Antwort zurück oder wirft KlassenFehler."""
    inhalt = mehr.pop("inhalt", None)
    klassen = [klasse] if klasse else []
    if inhalt is not None:
        mehr["hash"] = hashlib.sha256(inhalt.encode("ascii")).hexdigest()
    schluessel = z.schluessel.bilden(app, rolle, klassen=klassen, **mehr)
    koerper = {"key": schluessel}
    if inhalt is not None:
        koerper["inhalt"] = inhalt
    anfrage = urllib.request.Request(f"http://127.0.0.1:{port}{pfad}", data=json.dumps(koerper).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(anfrage, timeout=120) as antwort:
            return json.loads(antwort.read().decode("utf-8"))
    except urllib.error.HTTPError as fehler:
        if fehler.code == 404:
            raise KlassenFehler(f"{app['name']} kann das in dieser Fassung noch nicht. Bitte zuerst "
                                f"{app['name']} aktualisieren und neu starten.") from None
        try:
            antwort = json.loads(fehler.read().decode("utf-8"))
            text = antwort.get("fehler") or antwort.get("error")
        except (ValueError, AttributeError, OSError):
            text = None
        raise KlassenFehler(f"{app['name']}: {text or 'Fehler ' + str(fehler.code)}") from None
    except (OSError, ValueError) as fehler:
        raise KlassenFehler(f"{app['name']} antwortet nicht ({fehler}).") from None


def _klasse_kurz(klasse):
    return {"id": klasse["id"], "name": klasse["name"]}


# ---------- Dateien direkt (App läuft nicht) ----------

def _dateien_lesen(pfad):
    """{relativer Pfad: bytes} einer Datei oder eines Ordners."""
    if os.path.isfile(pfad):
        with open(pfad, "rb") as datei:
            return {os.path.basename(pfad): datei.read()}
    out = {}
    if os.path.isdir(pfad):
        for wurzel, _, namen in os.walk(pfad):
            for name in namen:
                if name.endswith(".tmp"):
                    continue
                voll = os.path.join(wurzel, name)
                rel = os.path.relpath(voll, pfad).replace(os.sep, "/")
                with open(voll, "rb") as datei:
                    out[rel] = datei.read()
    return out


def _dateien_schreiben(pfad, dateien, ist_datei):
    _entfernen(pfad)
    if ist_datei:
        if dateien:
            (inhalt,) = dateien.values()
            os.makedirs(os.path.dirname(pfad), exist_ok=True)
            with open(pfad + ".neu", "wb") as datei:
                datei.write(inhalt)
            os.replace(pfad + ".neu", pfad)
        return
    for rel, inhalt in dateien.items():
        ziel = os.path.join(pfad, *rel.split("/"))
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        with open(ziel, "wb") as datei:
            datei.write(inhalt)


def _entfernen(pfad):
    if os.path.isdir(pfad):
        shutil.rmtree(pfad)
    elif os.path.exists(pfad):
        os.unlink(pfad)


def _ist_datei(app):
    return app["zentrale_anmeldung"]["klassen_daten"].endswith(".json")


def _anzahl(n, eins, mehr):
    return f"1 {eins}" if n == 1 else f"{n} {mehr}"


def _beschreibung_aus_dateien(app, dateien):
    """Was in den Daten steckt, wenn die App nicht läuft (für den Lösch-Dialog)."""
    if not dateien:
        return ""
    if _ist_datei(app):
        try:
            (roh,) = dateien.values()
            daten = json.loads(roh.decode("utf-8"))
            kinder = sum(1 for s in daten.get("students") or [] if not s.get("teacher"))
            arbeiten = sum(len(v) for v in (daten.get("works") or {}).values())
            teile = [_anzahl(kinder, "Kind", "Kinder"), _anzahl(arbeiten, "Arbeit", "Arbeiten")]
            if daten.get("customTasks"):
                teile.append(_anzahl(len(daten["customTasks"]), "eigene Aufgabe", "eigene Aufgaben"))
            return ", ".join(teile)
        except (ValueError, AttributeError, TypeError):
            return "Daten vorhanden"
    gruppen = sum(1 for rel in dateien if rel.startswith("abgaben/") and rel.endswith(".json"))
    return "1 Zeitstrahl der Gruppen" if gruppen == 1 else f"{gruppen} Zeitstrahlen der Gruppen"


# ---------- Sichern ----------

def _app_sichern(z, app, ordner, klasse):
    """{relativer Pfad: bytes}, Beschreibung"""
    port = _laeuft(z, app)
    if port:
        antwort = _aufruf(z, app, port, "/api/zentrale/klasse", "klasse-sichern", klasse)
        dateien = {rel: base64.b64decode(b64) for rel, b64 in (antwort.get("dateien") or {}).items()}
        return dateien, antwort.get("beschreibung") or ""
    dateien = _dateien_lesen(_pfad(app, ordner, klasse["id"]))
    return dateien, _beschreibung_aus_dateien(app, dateien)


def uebersicht(z, konto, klassen_id):
    """Für den Lösch-Dialog: was wo gelöscht wird. [{app, name, symbol, beschreibung}]"""
    klasse = z.klassen.zum_verwalten(konto, klassen_id)
    out = []
    for app, ordner in apps_mit_klassen(z):
        port = _laeuft(z, app)
        if port:
            try:
                _, beschreibung = _app_sichern(z, app, ordner, _klasse_kurz(klasse))
            except KlassenFehler as fehler:
                beschreibung = str(fehler)
        else:
            beschreibung = _beschreibung_aus_dateien(app, _dateien_lesen(_pfad(app, ordner, klasse["id"])))
        if beschreibung:
            out.append({"app": app["id"], "name": app["name"], "symbol": app.get("symbol", ""),
                        "beschreibung": beschreibung})
    kinder = len(klasse.get("kinder", []))
    return {"klasse": klasse["name"], "kinder": kinder, "apps": out}


def erstellen(z, konto, klassen_ids, ziel):
    """Schreibt die Sicherung der Klassen nach „ziel“ (ZIP)."""
    if not klassen_ids:
        raise KlassenFehler("Bitte mindestens eine Klasse auswählen.")
    klassen = [z.klassen.zum_pflegen(konto, k) for k in dict.fromkeys(klassen_ids)]
    if any(z.klassen.ist_demo(k) for k in klassen):
        raise KlassenFehler("Die Demo-Klasse lässt sich nicht sichern.")
    inhalt = {"typ": TYP, "format": FORMAT, "erstellt": datetime.datetime.now().isoformat(timespec="seconds"),
              "klassen": []}
    with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as zip_:
        for klasse in klassen:
            eintrag = {"klasse": json.loads(json.dumps(klasse)), "apps": {}}
            for app, ordner in apps_mit_klassen(z):
                dateien, beschreibung = _app_sichern(z, app, ordner, _klasse_kurz(klasse))
                if not dateien:
                    continue
                for rel, daten in dateien.items():
                    zip_.writestr(f"klassen/{klasse['id']}/{app['id']}/{rel}", daten)
                eintrag["apps"][app["id"]] = {"name": app["name"], "beschreibung": beschreibung,
                                              "dateien": len(dateien)}
            inhalt["klassen"].append(eintrag)
        zip_.writestr(INHALT, json.dumps(inhalt, ensure_ascii=False, indent=1))


def dateiname(klassen, jetzt=None):
    jetzt = jetzt or datetime.datetime.now()
    if len(klassen) == 1:
        name = "".join(c if c.isalnum() else "-" for c in klassen[0]["name"].lower()).strip("-") or "klasse"
        return f"klasse-{name[:30]}-{jetzt:%Y-%m-%d}.zip"
    return f"klassen-{len(klassen)}-{jetzt:%Y-%m-%d}.zip"


# ---------- Löschen ----------

def loeschen(z, konto, klassen_id):
    """Löscht die Klasse in allen Apps und in der Zentrale."""
    app_daten_loeschen(z, z.klassen.zum_verwalten(konto, klassen_id))
    z.klassen.entfernen(konto, klassen_id)


def app_daten_loeschen(z, klasse):
    """Löscht, was die Apps zu dieser Klasse gespeichert haben."""
    for app, ordner in apps_mit_klassen(z):
        port = _laeuft(z, app)
        if port:
            _aufruf(z, app, port, "/api/zentrale/klasse", "klasse-loeschen", _klasse_kurz(klasse))
        else:
            _entfernen(_pfad(app, ordner, klasse["id"]))


# ---------- Wiederherstellen ----------

def lesen(pfad):
    """Inhaltsangabe einer hochgeladenen Klassen-Sicherung (prüft auch, ob es eine ist)."""
    try:
        with zipfile.ZipFile(pfad) as zip_:
            try:
                inhalt = json.loads(zip_.read(INHALT).decode("utf-8"))
            except KeyError:
                raise KlassenFehler("Das ist keine Klassen-Sicherung der Schulapp-Zentrale.") from None
            groesse = sum(i.file_size for i in zip_.infolist())
            namen = zip_.namelist()
    except (zipfile.BadZipFile, OSError):
        raise KlassenFehler("Die Datei ist keine gültige ZIP-Datei.") from None
    except ValueError:
        raise KlassenFehler("Die Inhaltsangabe der Sicherung ist beschädigt.") from None
    if not isinstance(inhalt, dict) or inhalt.get("typ") != TYP or not isinstance(inhalt.get("klassen"), list):
        raise KlassenFehler("Das ist keine Klassen-Sicherung der Schulapp-Zentrale.")
    if inhalt.get("format", 0) > FORMAT:
        raise KlassenFehler("Diese Sicherung stammt von einer neueren Zentrale. Bitte zuerst die Zentrale aktualisieren.")
    if groesse > MAX_GROESSE:
        raise KlassenFehler("Die Sicherung ist zu groß.")
    for name in namen:
        teile = name.split("/")
        if name != INHALT and (len(teile) < 4 or teile[0] != "klassen" or any(t in ("", ".", "..") for t in teile)
                               or "\\" in name or ":" in name):
            raise KlassenFehler("Die Sicherung enthält ungültige Pfade und wird nicht eingespielt.")
    for eintrag in inhalt["klassen"]:
        k = eintrag.get("klasse") if isinstance(eintrag, dict) else None
        if not isinstance(k, dict) or not isinstance(k.get("id"), str) or not k["id"].isalnum() or not k.get("name"):
            raise KlassenFehler("Die Inhaltsangabe der Sicherung ist beschädigt.")
    return inhalt


def vorschau(z, inhalt):
    """Was in der Sicherung steckt, für die Auswahl beim Einspielen."""
    vorhanden = {k["id"] for k in z.klassen.liste}
    out = []
    for eintrag in inhalt["klassen"]:
        k = eintrag["klasse"]
        try:
            haupt = z.konto.konto(k.get("haupt") or "")
        except LookupError:
            haupt = None
        out.append({"id": k["id"], "name": k["name"], "kinder": len(k.get("kinder") or []),
                    "lehrkraft": haupt["name"] if haupt else None,
                    "apps": [{"name": a.get("name", app_id), "beschreibung": a.get("beschreibung", "")}
                             for app_id, a in (eintrag.get("apps") or {}).items()],
                    "vorhanden": k["id"] in vorhanden})
    return {"erstellt": inhalt.get("erstellt"), "klassen": out}


def wiederherstellen(z, konto, pfad, klassen_ids):
    """Spielt die gewählten Klassen ein. Gibt [{name, code, hinweise}] zurück."""
    if konto["rolle"] != ADMIN:
        raise PermissionError("Das darf nur ein Admin.")
    inhalt = lesen(pfad)
    gewuenscht = set(klassen_ids or [])
    if not gewuenscht:
        raise KlassenFehler("Bitte mindestens eine Klasse auswählen.")
    apps = {app["id"]: (app, ordner) for app, ordner in apps_mit_klassen(z)}
    ergebnis = []
    with zipfile.ZipFile(pfad) as zip_:
        namen = zip_.namelist()
        for eintrag in inhalt["klassen"]:
            gesichert = eintrag["klasse"]
            if gesichert["id"] not in gewuenscht:
                continue
            if any(k["id"] == gesichert["id"] for k in z.klassen.liste):
                raise KlassenFehler(f"Die Klasse „{gesichert['name']}“ gibt es hier noch. "
                                    "Erst löschen, dann wieder einspielen.")
            hinweise = []
            klasse = z.klassen.einspielen(gesichert, konto["id"], hinweise)
            for app_id in eintrag.get("apps") or {}:
                if app_id not in apps:
                    hinweise.append(f"Die Daten für „{(eintrag['apps'][app_id] or {}).get('name', app_id)}“ "
                                    "bleiben in der Sicherung: Die App ist hier nicht installiert.")
                    continue
                app, ordner = apps[app_id]
                praefix = f"klassen/{gesichert['id']}/{app_id}/"
                dateien = {n[len(praefix):]: zip_.read(n) for n in namen if n.startswith(praefix) and not n.endswith("/")}
                port = _laeuft(z, app)
                if port:
                    text = base64.b64encode(json.dumps(
                        {rel: base64.b64encode(d).decode("ascii") for rel, d in dateien.items()}).encode()).decode("ascii")
                    _aufruf(z, app, port, "/api/zentrale/klasse", "klasse-einspielen", _klasse_kurz(klasse), inhalt=text)
                else:
                    _dateien_schreiben(_pfad(app, ordner, klasse["id"]), dateien, _ist_datei(app))
            ergebnis.append({"name": klasse["name"], "code": klasse["code"], "hinweise": hinweise})
    if not ergebnis:
        raise KlassenFehler("Die gewählten Klassen stehen nicht in der Sicherung.")
    return ergebnis


# ---------- Konto gelöscht: eigene Daten an den Nachfolger ----------

def konto_uebergeben(z, alt, neu):
    """Die eigenen Daten von „alt“ gehen an „neu“: Zeitstrahlen („konten_daten“) und
    Wettbewerbe („konten_datenbank“).

    Gibt Hinweise zurück (z. B. wenn eine App das noch nicht kann). Bricht nie ab: Das Konto
    ist in der Zentrale schon gelöscht."""
    hinweise = []
    for app in z.konfig.alle_apps():
        anmeldung = app.get("zentrale_anmeldung") or {}
        if anmeldung.get("konten_nachholen"):
            _konto_spaeter(z, app, alt, neu)
            continue
        if not anmeldung.get("konten_daten") and not anmeldung.get("konten_datenbank"):
            continue
        ordner = z.ordner(app)
        if not ordner or not os.path.isdir(ordner):
            continue
        port = _laeuft(z, app)
        try:
            if port:
                _aufruf(z, app, port, "/api/zentrale/konto", "konto-uebergeben", kennung=alt, an=neu)
            elif anmeldung.get("konten_datenbank"):
                _konto_datenbank_uebergeben(z, app, ordner, alt, neu)
            else:
                _konto_dateien_uebergeben(app, ordner, alt, neu)
        except (KlassenFehler, OSError, sqlite3.Error) as fehler:
            hinweise.append(str(fehler))
    return hinweise


def _konto_spaeter(z, app, alt, neu):
    """Apps, deren Daten die Zentrale nicht selbst ändert (DigiLernbühne): Die Übergabe wird
    gemerkt und gleich oder nach dem nächsten Start geschickt."""
    offen = [list(p) for p in z.konfig.app_werte(app["id"]).get("offene_uebergaben") or []]
    # Wer schon an „alt“ übergeben sollte, gibt jetzt an „neu“
    offen = [[a, neu if n == alt else n] for a, n in offen]
    offen.append([alt, neu])
    z.konfig.app_setzen(app["id"], offene_uebergaben=offen)
    uebergaben_nachholen(z, app)


def uebergaben_nachholen(z, app):
    """Schickt gemerkte Übergaben an die laufende App. Was nicht klappt, bleibt gemerkt."""
    offen = z.konfig.app_werte(app["id"]).get("offene_uebergaben") or []
    if not offen:
        return
    port = z.mit_schluessel(app)
    if not port:
        return
    rest = []
    for alt, neu in offen:
        try:
            _aufruf(z, app, port, "/api/zentrale/konto", "konto-uebergeben", kennung=alt, an=neu)
        except KlassenFehler:
            rest.append([alt, neu])
    z.konfig.app_setzen(app["id"], offene_uebergaben=rest or None)


def _konto_datenbank_uebergeben(z, app, ordner, alt, neu):
    """Wie der Coding-Wettbewerb es selbst täte (plattform/beteiligung.py), direkt in seiner
    Datenbank: Eigene Wettbewerbe gehen an „neu“, Mitbetreuungen fallen weg."""
    pfad = os.path.join(ordner, *app["zentrale_anmeldung"]["konten_datenbank"].split("/"))
    adresse = einstellungen.wert_lesen(app, ordner, z.konfig, ("env", "DATABASE_URL"))
    if adresse:
        if not adresse.startswith("sqlite:///") or not os.path.isabs(adresse[len("sqlite:///"):]):
            raise KlassenFehler(f"{app['name']}: Bitte einmal starten, dann gehen die Wettbewerbe "
                                f"des Kontos an dich.")
        pfad = adresse[len("sqlite:///"):]
    if not os.path.isfile(pfad):
        return
    verbindung = sqlite3.connect(pfad, timeout=10)
    try:
        tabellen = {zeile[0] for zeile in verbindung.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "beteiligungen" not in tabellen:
            return  # alte Fassung ohne Konten: nichts zu übergeben
        with verbindung:
            eintraege = verbindung.execute(
                "SELECT id, challenge_id, besitzer FROM beteiligungen WHERE konto = ?", (alt,)).fetchall()
            for nummer, wettbewerb, besitzer in eintraege:
                schon = verbindung.execute("SELECT id FROM beteiligungen WHERE challenge_id = ? AND konto = ?",
                                           (wettbewerb, neu)).fetchone()
                if besitzer and not schon:
                    verbindung.execute("UPDATE beteiligungen SET konto = ? WHERE id = ?", (neu, nummer))
                    continue
                if besitzer:
                    verbindung.execute("UPDATE beteiligungen SET besitzer = 1 WHERE id = ?", (schon[0],))
                verbindung.execute("DELETE FROM beteiligungen WHERE id = ?", (nummer,))
            if "lehrkraefte" in tabellen:
                verbindung.execute("DELETE FROM lehrkraefte WHERE konto = ?", (alt,))
    finally:
        verbindung.close()


def _konto_dateien_uebergeben(app, ordner, alt, neu):
    """Wie die App es selbst täte: Dateien verschieben, gleiche Namen bekommen einen Zusatz."""
    muster = app["zentrale_anmeldung"]["konten_daten"]
    von = os.path.join(ordner, *muster.format(id=alt).split("/"))
    nach = os.path.join(ordner, *muster.format(id=neu).split("/"))
    if os.path.isdir(von):
        os.makedirs(nach, exist_ok=True)
        for name in sorted(os.listdir(von)):
            if not name.endswith(".json") or name.startswith("_"):
                continue
            ziel, nr = name, 2
            while os.path.exists(os.path.join(nach, ziel)):
                ziel = f"{name[:-5]}-{nr}.json"
                nr += 1
            shutil.move(os.path.join(von, name), os.path.join(nach, ziel))
    konto_ordner = os.path.join(ordner, *muster.format(id=alt).split("/")[:-1])
    if os.path.isdir(konto_ordner):
        shutil.rmtree(konto_ordner)
    # Freigaben in den Klassen zeigen auf das neue Konto
    klassen_muster = app["zentrale_anmeldung"].get("klassen_daten")
    if klassen_muster and not klassen_muster.endswith(".json"):
        basis = os.path.join(ordner, *klassen_muster.split("/")[:-1])
        for klassen_id in os.listdir(basis) if os.path.isdir(basis) else []:
            aufgabe = os.path.join(basis, klassen_id, "aufgabe.json")
            try:
                with open(aufgabe, encoding="utf-8") as datei:
                    daten = json.load(datei)
            except (OSError, ValueError):
                continue
            if isinstance(daten, dict) and daten.get("freigabeVon") == alt:
                daten["freigabeVon"] = neu
                with open(aufgabe + ".neu", "w", encoding="utf-8") as datei:
                    json.dump(daten, datei, ensure_ascii=False)
                os.replace(aufgabe + ".neu", aufgabe)
