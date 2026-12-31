"""Die eigenen Einstellungen der Zentrale in zentrale-einstellungen.json.

Die Datei liegt im Ordner der Zentrale, ist nicht im Repository und wird
von keinem Update angefasst. Darin stehen:

- Name der Startseite, Port
- Konten der Lehrkräfte (Passwörter nur als Hash, siehe konto.py)
- je App: Ordner, für Schüler sichtbar, beim Start mitstarten,
  und die Werte, die nur die Zentrale kennt (z. B. Port der NetzWerkstatt)
- selbst ergänzte Apps
- Unterrichtsprofile: welche Apps die Klasse in einer Stunde sieht (je Lehrkraft)
- Klassen mit Klassencode (siehe klassen.py)
"""

import copy
import json
import os
import re
import threading

from . import aktualisieren, dateien, einstellungen, freigabe, katalog

STANDARD = {
    "zentrale": {
        "name": "Unsere Schul-Apps",
        "untertitel": "Tippe auf eine App, um sie zu öffnen.",
        "port": katalog.ZENTRALE_PORT,
        # 2 = Ports in Hunderterschritten (8000, 8100, …), siehe katalog.py
        "port_schema": 2,
    },
    "apps": {},
    "eigene_apps": [],
    "profile": [],
    "konten": [],  # siehe konto.py
    "klassen": [],  # siehe klassen.py
    "demo": {},  # Test-Modus, siehe demo.py
}
MAX_PROFILE = 30  # je Lehrkraft
MAX_PROFILE_GESAMT = 600

EIGENE_ARTEN = ("link", "ordner", "server")
ID_MUSTER = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


class Konfig:
    def __init__(self, pfad):
        self.pfad = pfad
        self.sperre = threading.RLock()
        self.daten = copy.deepcopy(STANDARD)
        self.laden()

    def laden(self):
        with self.sperre:
            if not os.path.exists(self.pfad):
                self.speichern()
                return
            with open(self.pfad, encoding="utf-8-sig") as datei:
                gelesen = json.load(datei)
            daten = copy.deepcopy(STANDARD)
            for bereich in ("zentrale", "apps"):
                if isinstance(gelesen.get(bereich), dict):
                    daten[bereich].update(gelesen[bereich])
            if isinstance(gelesen.get("eigene_apps"), list):
                daten["eigene_apps"] = [a for a in gelesen["eigene_apps"] if isinstance(a, dict)]
            if isinstance(gelesen.get("profile"), list):
                daten["profile"] = [p for p in gelesen["profile"] if isinstance(p, dict) and p.get("id")]
            if isinstance(gelesen.get("klassen"), list):
                daten["klassen"] = [k for k in gelesen["klassen"] if isinstance(k, dict) and k.get("id")
                                    and k.get("code") and k.get("haupt")]
            if isinstance(gelesen.get("konten"), list):
                daten["konten"] = [k for k in gelesen["konten"] if isinstance(k, dict) and k.get("id")
                                   and k.get("benutzername") and k.get("passwort") and k.get("rolle") in ("admin", "lehrkraft")]
            daten["demo"] = self._demo_pruefen(gelesen.get("demo"))
            self.daten = daten
            geaendert = self._ports_umziehen(gelesen)
            geaendert = self._alte_pin_optionen(daten) or geaendert
            geaendert = self._ersetzte_umziehen(daten) or geaendert
            geaendert = self._eingebaute_uebernehmen(daten) or geaendert
            if geaendert:
                self.speichern()

    @staticmethod
    def _demo_pruefen(demo):
        """Test-Modus: Lehrkraft und Klasse nur, wenn sie vollständig sind."""
        demo = demo if isinstance(demo, dict) else {}
        konto, klasse = demo.get("konto"), demo.get("klasse")
        if not (isinstance(konto, dict) and konto.get("id") and konto.get("name") and konto.get("benutzername")):
            return {}
        # Nie mehr Rechte als eine Lehrkraft, auch wenn die Datei etwas anderes sagt
        gut = {"konto": {"id": konto["id"], "name": konto["name"], "benutzername": konto["benutzername"],
                         "rolle": "lehrkraft", "demo": True}}
        if isinstance(klasse, dict) and klasse.get("id") and klasse.get("name") and klasse.get("code"):
            gut["klasse"] = {**klasse, "haupt": konto["id"]}
        return gut

    @staticmethod
    def _alte_pin_optionen(daten):
        """Eine Zwischenfassung merkte sich die PIN-Option („-pin“) je App; die wird nicht mehr gebraucht."""
        geaendert = False
        for werte in list(daten["apps"].values()) + daten["eigene_apps"]:
            if isinstance(werte, dict) and "pin_option" in werte:
                del werte["pin_option"]
                geaendert = True
        return geaendert

    @staticmethod
    def _ersetzte_umziehen(daten):
        """Früher eingebaute Apps, die in einer neuen aufgegangen sind (katalog.ERSETZT).

        Z. B. Maus-Training und Tastatur-Training → Maus- und Tastatur-Training.
        Sichtbar bleibt die neue App, wenn eine der alten sichtbar war; Platz in
        der Reihenfolge und Profile gehen über. Den alten Ordner übernimmt sie
        nicht, die neue App wird auf ihrer Karte neu installiert. Selbst
        ergänzte Apps mit einem der alten Repositories verschwinden ebenso;
        eine selbst ergänzte App, die nur zufällig eine alte ID trägt, bleibt.
        """
        umbenannt, alte_werte, behalten = {}, [], []
        for eigene in daten["eigene_apps"]:
            neu_id = katalog.ERSETZTE_REPOS.get(str(eigene.get("repo") or "").lower())
            if neu_id and eigene.get("id") not in katalog.NACH_ID:
                umbenannt[eigene.get("id")] = neu_id
                alte_werte.append(daten["apps"].pop(eigene.get("id"), None))
            else:
                behalten.append(eigene)
        eigene_ids = {a.get("id") for a in behalten}
        listen = [daten["zentrale"].get("reihenfolge")] + [p.get("apps") for p in daten["profile"]]
        genannt = {a for liste in listen if isinstance(liste, list) for a in liste if isinstance(a, str)}
        for alt_id, neu_id in katalog.ERSETZT.items():
            if alt_id in eigene_ids or alt_id in umbenannt:
                continue  # eine selbst ergänzte App mit derselben ID bleibt, wie sie ist
            if alt_id in daten["apps"]:
                alte_werte.append(daten["apps"].pop(alt_id))
            elif alt_id not in genannt:
                continue
            umbenannt[alt_id] = neu_id
        if not umbenannt:
            return False
        daten["eigene_apps"] = behalten
        alte_werte = [w for w in alte_werte if isinstance(w, dict)]
        for neu_id in set(umbenannt.values()):
            werte = daten["apps"].get(neu_id)
            werte = dict(werte) if isinstance(werte, dict) else {}
            if alte_werte and "sichtbar" not in werte:
                werte["sichtbar"] = any(w.get("sichtbar", True) for w in alte_werte)
            daten["apps"][neu_id] = werte
        Konfig._ids_ersetzen(daten, umbenannt)
        return True

    @staticmethod
    def _ids_ersetzen(daten, umbenannt):
        """Alte IDs in Reihenfolge und Profilen durch neue ersetzen, ohne Doppelte."""
        def ersetzen(liste):
            neu = []
            for app_id in liste:
                app_id = umbenannt.get(app_id, app_id)
                if app_id not in neu:
                    neu.append(app_id)
            return neu

        if isinstance(daten["zentrale"].get("reihenfolge"), list):
            daten["zentrale"]["reihenfolge"] = ersetzen(daten["zentrale"]["reihenfolge"])
        for profil in daten["profile"]:
            if isinstance(profil.get("apps"), list):
                profil["apps"] = ersetzen(profil["apps"])

    @staticmethod
    def _eingebaute_uebernehmen(daten):
        """Selbst ergänzte Apps, die inzwischen eingebaut sind, gehen in der eingebauten auf.

        Erkannt an der ID oder am GitHub-Repository (z. B. eine App, die vorher
        über „App hinzufügen“ kam). Ordner, Sichtbarkeit, Mitstarten,
        Reihenfolge und Profile gehen auf die eingebaute App über.
        """
        nach_repo = {a["repo"].lower(): a for a in katalog.APPS if a.get("repo")}
        behalten, umbenannt = [], {}
        for eigene in daten["eigene_apps"]:
            eingebaut = katalog.NACH_ID.get(eigene.get("id")) or nach_repo.get(str(eigene.get("repo") or "").lower())
            if not eingebaut:
                behalten.append(eigene)
                continue
            alt_id, neu_id = eigene.get("id"), eingebaut["id"]
            werte = daten["apps"].pop(alt_id, None) if alt_id != neu_id else daten["apps"].get(neu_id)
            werte = dict(werte) if isinstance(werte, dict) else {}
            ordner = eigene.get("ordner")
            if ordner and not werte.get("ordner") and einstellungen.ist_app_ordner(eingebaut, ordner):
                werte["ordner"] = ordner
            vorhandene = daten["apps"].get(neu_id) if alt_id != neu_id else None
            if isinstance(vorhandene, dict):
                werte = dict(werte, **vorhandene)
            daten["apps"][neu_id] = werte
            umbenannt[alt_id] = neu_id
        if not umbenannt:
            return False
        daten["eigene_apps"] = behalten
        Konfig._ids_ersetzen(daten, umbenannt)
        return True

    def _ports_umziehen(self, gelesen):
        """Ältere Einstellungen: Port der Zentrale von 8070 auf 8000.

        Die Ports der Apps zieht einstellungen.port_umziehen() je App um,
        weil dafür ihre Ordner gebraucht werden.
        """
        alt = gelesen.get("zentrale") if isinstance(gelesen.get("zentrale"), dict) else {}
        if alt.get("port_schema", 1) >= 2:
            return False
        zentrale = self.daten["zentrale"]
        if _als_zahl(alt.get("port")) in (None, katalog.ALTER_ZENTRALE_PORT):
            zentrale["port"] = katalog.ZENTRALE_PORT
        zentrale["port_schema"] = 2
        return True

    def speichern(self):
        with self.sperre:
            text = json.dumps(self.daten, ensure_ascii=False, indent=2) + "\n"
            dateien.sicher_schreiben(self.pfad, text)

    # ---- Zentrale ----
    @property
    def zentrale(self):
        return self.daten["zentrale"]

    def zentrale_setzen(self, **werte):
        with self.sperre:
            self.daten["zentrale"].update(werte)
            self.speichern()

    # ---- Apps ----
    def app_werte(self, app_id):
        with self.sperre:
            return self.daten["apps"].setdefault(app_id, {})

    def app_setzen(self, app_id, **werte):
        with self.sperre:
            eintrag = self.daten["apps"].setdefault(app_id, {})
            for schluessel, wert in werte.items():
                if wert is None:
                    eintrag.pop(schluessel, None)
                else:
                    eintrag[schluessel] = wert
            self.speichern()

    def alle_apps(self):
        """Eingebaute und selbst ergänzte Apps, in der Reihenfolge der Seite."""
        apps = [dict(a, eigene=False) for a in katalog.APPS]
        for eintrag in self.daten["eigene_apps"]:
            app = eigene_app_beschreibung(eintrag)
            if app["art"] == "server" and "zentrale_anmeldung" not in app:
                # Nennt die App ihre Anmeldung selbst, gilt, was ein Admin erlaubt hat
                erlaubt = freigabe.anmeldung(self.daten["apps"].get(app["id"]) or {}, eintrag)
                if erlaubt:
                    app["zentrale_anmeldung"] = erlaubt
            apps.append(app)
        reihenfolge = self.zentrale.get("reihenfolge") or []
        rang = {app_id: i for i, app_id in enumerate(reihenfolge)}
        apps.sort(key=lambda a: rang.get(a["id"], len(rang)))
        return apps

    def app(self, app_id):
        for app in self.alle_apps():
            if app["id"] == app_id:
                return app
        return None

    def eigene_app_speichern(self, eintrag):
        """Neue eigene App anlegen oder vorhandene ändern. Gibt die ID zurück."""
        with self.sperre:
            eintrag = eigene_app_pruefen(eintrag)
            vorhandene = self.daten["eigene_apps"]
            if not eintrag.get("id"):
                eintrag["id"] = freie_id(eintrag["name"], {a["id"] for a in self.alle_apps()})
                vorhandene.append(eintrag)
            else:
                for i, alt in enumerate(vorhandene):
                    if alt["id"] == eintrag["id"]:
                        vorhandene[i] = eintrag
                        break
                else:
                    raise ValueError("Diese App gibt es nicht (mehr).")
            self.speichern()
            return eintrag["id"]

    def eigene_app_entfernen(self, app_id):
        with self.sperre:
            vorher = len(self.daten["eigene_apps"])
            self.daten["eigene_apps"] = [a for a in self.daten["eigene_apps"] if a["id"] != app_id]
            if len(self.daten["eigene_apps"]) == vorher:
                raise ValueError("Nur selbst ergänzte Apps lassen sich entfernen.")
            self.daten["apps"].pop(app_id, None)
            self.speichern()

    # ---- Unterrichtsprofile ----
    @property
    def profile(self):
        return self.daten["profile"]

    def profil(self, profil_id):
        for profil in self.profile:
            if profil["id"] == profil_id:
                return profil
        raise LookupError("Dieses Profil gibt es nicht (mehr).")

    def profil_speichern(self, eintrag, besitzer=None):
        """Neues Profil anlegen oder vorhandenes ändern. Gibt die ID zurück.

        „besitzer“ ist das Konto, dem das Profil gehört (None: Profil von vor den Konten).
        """
        name = _text(eintrag, "name", pflicht=True, laenge=40)
        apps = eintrag.get("apps")
        if not isinstance(apps, list):
            raise ValueError("Ungültige Auswahl der Apps.")
        bekannt = [a["id"] for a in self.alle_apps()]
        apps = [a for a in bekannt if a in {str(x) for x in apps}]
        with self.sperre:
            eigene = [p for p in self.profile if p.get("besitzer") == besitzer]
            if any(p["name"].lower() == name.lower() and p["id"] != eintrag.get("id") for p in eigene):
                raise ValueError(f"Ein Profil „{name}“ gibt es schon.")
            neu = {"name": name, "apps": apps, "starten": bool(eintrag.get("starten"))}
            if besitzer:
                neu["besitzer"] = besitzer
            if eintrag.get("id"):
                profil = self.profil(str(eintrag["id"]))
                profil.update(neu)
            else:
                if len(eigene) >= MAX_PROFILE or len(self.profile) >= MAX_PROFILE_GESAMT:
                    raise ValueError(f"Mehr als {MAX_PROFILE} Profile gehen nicht.")
                neu["id"] = freie_id(name, {p["id"] for p in self.profile})
                self.profile.append(neu)
                profil = neu
            self.speichern()
            return profil["id"]

    def profil_entfernen(self, profil_id):
        with self.sperre:
            self.profil(profil_id)
            self.daten["profile"] = [p for p in self.profile if p["id"] != profil_id]
            self.speichern()


def _als_zahl(wert):
    try:
        return int(wert)
    except (TypeError, ValueError):
        return None


def freie_id(name, vergeben):
    basis = re.sub(r"[^a-z0-9]+", "-", dateien.ohne_umlaute(name).lower()).strip("-")[:30] or "app"
    kandidat, n = basis, 2
    # IDs früher eingebauter Apps bleiben frei, sonst zöge _ersetzte_umziehen() alte Werte herüber.
    while kandidat in vergeben or kandidat in katalog.ERSETZT:
        kandidat, n = f"{basis}-{n}", n + 1
    return kandidat


def _text(eintrag, schluessel, pflicht=False, laenge=200):
    wert = str(eintrag.get(schluessel) or "").strip()
    if pflicht and not wert:
        raise ValueError(f"Bitte „{schluessel}“ ausfüllen.")
    if len(wert) > laenge:
        raise ValueError(f"„{schluessel}“ ist zu lang (höchstens {laenge} Zeichen).")
    return wert


def repo_aus_text(text):
    """„Name/Projekt“ aus allem, was man aus dem Browser kopiert: Link, Link mit /tree/main, .git …"""
    repo = str(text or "").strip()
    repo = re.sub(r"^(https?://)?(www\.)?github\.com/", "", repo, flags=re.I)
    repo = "/".join(repo.split("?")[0].split("#")[0].strip("/").split("/")[:2])
    repo = re.sub(r"\.git$", "", repo)
    if repo and not re.match(r"^[\w.-]+/[\w.-]+$", repo):
        raise ValueError("GitHub-Repository bitte als Link (https://github.com/Name/Projekt) "
                         "oder als „Name/Projekt“ angeben.")
    return repo


def eigene_app_pruefen(eintrag):
    """Prüft eine selbst ergänzte App und gibt nur bekannte Felder zurück."""
    art = eintrag.get("art")
    if art not in EIGENE_ARTEN:
        raise ValueError("Bitte eine Art wählen: Link, HTML-Ordner oder eigener Server.")
    sauber = {
        "art": art,
        "name": _text(eintrag, "name", pflicht=True, laenge=60),
        "symbol": _text(eintrag, "symbol", laenge=8) or "⭐",
        "beschreibung": _text(eintrag, "beschreibung", laenge=160),
    }
    if eintrag.get("id"):
        if not ID_MUSTER.match(str(eintrag["id"])):
            raise ValueError("Ungültige App-ID.")
        sauber["id"] = eintrag["id"]
    admin = _text(eintrag, "admin", laenge=500)
    if admin:
        if re.match(r"^[a-z][a-z0-9+.-]*:", admin, re.I) and not re.match(r"^https?://", admin, re.I):
            raise ValueError("Der Admin-Bereich muss ein Link (http/https) oder eine Seite wie /admin sein.")
        if art == "link" and not re.match(r"^https?://", admin, re.I):
            raise ValueError("Bei einem Link muss auch der Admin-Bereich ein vollständiger Link sein.")
        if ".." in admin.replace("\\", "/").split("/"):
            raise ValueError("Der Admin-Bereich muss in der App liegen.")
        sauber["admin"] = admin
    if art == "link":
        url = _text(eintrag, "url", pflicht=True, laenge=500)
        if not re.match(r"^https?://", url, re.I):
            raise ValueError("Der Link muss mit http:// oder https:// beginnen.")
        sauber["url"] = url
        return sauber
    repo = repo_aus_text(_text(eintrag, "repo", laenge=300))
    sauber["repo"] = repo
    # Aus einer hochgeladenen ZIP-Datei (nur HTML-Apps): Die Zentrale verwaltet den Ordner selbst
    zip_app = art == "ordner" and eintrag.get("quelle") == "zip"
    if zip_app:
        sauber["quelle"] = "zip"
    # Ohne Ordner, aber mit Repository oder ZIP-Datei: Die Zentrale legt die App in ihren Ordner „apps“
    ordner = _text(eintrag, "ordner", pflicht=not (repo or zip_app), laenge=500)
    sauber["ordner"] = einstellungen.pfad_bereinigen(ordner) if ordner else ""
    if art == "ordner":
        startdatei = _text(eintrag, "startdatei", laenge=200) or "index.html"
        if startdatei.startswith(("/", "\\")) or ".." in startdatei.replace("\\", "/").split("/"):
            raise ValueError("Die Startdatei muss im Ordner liegen.")
        sauber["startdatei"] = startdatei
        return sauber
    befehl = _text(eintrag, "befehl", pflicht=True, laenge=300)
    sauber["befehl"] = befehl
    # Programm aus dem GitHub-Release: Die Zentrale lädt das passende für diesen Rechner
    if eintrag.get("quelle") == "release":
        if not repo:
            raise ValueError("Ein Programm aus einem Release braucht das GitHub-Repository.")
        sauber["quelle"] = "release"
    try:
        port = int(eintrag.get("port"))
    except (TypeError, ValueError):
        raise ValueError("Bitte den Port angeben, unter dem der Server läuft.") from None
    if not 1 <= port <= 65535:
        raise ValueError("Der Port muss zwischen 1 und 65535 liegen.")
    sauber["port"] = port
    pfad = _text(eintrag, "pfad", laenge=200) or "/"
    sauber["pfad"] = pfad if pfad.startswith("/") else "/" + pfad
    return sauber


def eigene_app_beschreibung(eintrag):
    """Aus einem gespeicherten Eintrag eine App-Beschreibung wie im Katalog."""
    app = {
        "id": eintrag["id"],
        "name": eintrag.get("name", eintrag["id"]),
        "symbol": eintrag.get("symbol") or "⭐",
        "beschreibung": eintrag.get("beschreibung", ""),
        "eigene": True,
        "eintrag": eintrag,
        "repo": eintrag.get("repo") or None,
        "ordnernamen": [],
        "erkennung": None,
        "geschuetzt": [],
        "felder": [],
        "update": "zweig" if eintrag.get("repo") else None,
    }
    if eintrag.get("admin"):
        app["admin"] = {"pfad": eintrag["admin"], "hinweis": ""}
    art = eintrag.get("art")
    if art == "link":
        app.update(art="link", url=eintrag.get("url", ""), update=None)
    elif art == "ordner":
        app.update(art="statisch", startseite=eintrag.get("startdatei") or "index.html",
                   ordner_fest=eintrag.get("ordner"), zip=eintrag.get("quelle") == "zip")
    else:
        if eintrag.get("quelle") == "release":
            # Installiert ist sie erst, wenn die Zentrale das Programm geholt hat
            app.update(update="release_programm", erkennung=aktualisieren.STAND_DATEI, release=True)
        app.update(art="server", befehl="eigener", befehlszeile=eintrag.get("befehl", ""),
                   argumente=[], port=("fest", eintrag.get("port")),
                   standard_port=eintrag.get("port"), pfad_schueler=eintrag.get("pfad") or "/",
                   pfad_lehrkraft=eintrag.get("pfad") or "/", ordner_fest=eintrag.get("ordner"))
        anmeldung = katalog.ZENTRALE_ANMELDUNG_NACH_REPO.get(str(eintrag.get("repo") or "").lower())
        if anmeldung:
            app["zentrale_anmeldung"] = dict(anmeldung)
    return app
