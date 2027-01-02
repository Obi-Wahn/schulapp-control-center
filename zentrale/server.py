"""Der Webserver der Zentrale: Startseite für Schüler, Verwaltung für Lehrkräfte."""

import email.utils
import gzip
import http.server
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import tempfile
import threading
import time
import urllib.parse
from http import cookies

from . import (aktualisieren, einstellungen, freigabe, katalog, klassensicherung, konfig as konfig_modul, messwerte, netz, pin as pin_modul, sicherung,
               system, systemupdate, wlan, zip_apps)
from .demo import Demo
from .einmalschluessel import Einmalschluessel
from .kinder import Kinder
from .klassen import Klassen, code_bereinigen
from .konto import ADMIN, Konto, oeffentlich
from .prozesse import VERDECKT, Prozesse

COOKIE = "zentrale_sitzung"
KIND_COOKIE = "zentrale_kind"  # Anmeldung eines Kindes, nie für die Verwaltung
THEMEN = ("wald", "ozean", "sonne", "beere", "kirsche", "schiefer", "kontrast")
MODI = ("auto", "hell", "dunkel")
KOPF = "X-Zentrale"  # eigener Kopf: Fremde Webseiten können ihn nicht ohne Rückfrage senden
MAX_KOERPER = 64 * 1024
MAX_SICHERUNG = 8 * 1024 ** 3  # hochgeladene Sicherung (mit PDFs kann sie groß sein)

# Die Zentrale selbst, für „Updates prüfen“ und „Zentrale aktualisieren“.
# Geschützt: eigene Einstellungen, Protokolle und die installierten Apps.
SELBST = {
    "id": "zentrale", "name": "Schulapp-Zentrale", "repo": "Obi-Wahn/schulapp-control-center",
    "update": "zweig", "geschuetzt": ["zentrale-einstellungen.json", "zentrale-geheimnis", "logs", "apps", "sicherungen"],
}
SELBST_AUFTRAG = "_zentrale"  # Schlüssel in auftraege; keine App-ID beginnt mit „_“

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("application/wasm", ".wasm")


def lan_adresse():
    """Die Adresse dieses Rechners im Schulnetz (ohne Internet nötig), notfalls 127.0.0.1."""
    return netz.beste() or "127.0.0.1"


def ist_lokal(adresse):
    try:
        ip = ipaddress.ip_address(adresse)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_loopback


class Zentrale:
    """Hält alles zusammen, was der Server braucht. Ohne HTTP testbar."""

    def __init__(self, basis, konfig_pfad=None, suchorte=None):
        self.basis = basis
        self.web = os.path.join(basis, "web")
        self.konfig = konfig_modul.Konfig(konfig_pfad or os.path.join(basis, "zentrale-einstellungen.json"))
        self.konto = Konto(self.konfig)
        self.klassen = Klassen(self.konfig, self.konto)
        self.kinder = Kinder(self.konfig, self.klassen)
        self.demo = Demo(self)  # Test-Modus mit Demo-Klasse
        self.prozesse = Prozesse(os.path.join(basis, "logs"))
        # Einmal-Schlüssel für Apps, die Lehrkräfte und Kinder angemeldet annehmen
        self.schluessel = Einmalschluessel(os.path.dirname(os.path.abspath(self.konfig.pfad)))
        self.prozesse.umgebung_fuer = self._app_umgebung
        self.apps_ordner = os.path.join(basis, "apps")
        self.sicherungen_ordner = os.path.join(basis, "sicherungen")
        self.hochgeladen = {}  # Kennung -> hochgeladene Sicherung, bis sie eingespielt ist
        self.zip_hochgeladen = {}  # Kennung -> (Pfad, Zeit): hochgeladene ZIP-Datei einer HTML-App
        self.suchorte = suchorte if suchorte is not None else [self.apps_ordner, os.path.dirname(basis)]
        self.versionen = {}
        self.auftraege = {}
        self.sperre = threading.Lock()
        self.port = int(self.konfig.zentrale.get("port", katalog.ZENTRALE_PORT))
        self.beenden_ausloesen = None  # setzt starten.py: hält den Webserver an
        self.neustart_gewuenscht = False  # liest starten.py nach dem Anhalten: neu starten?
        self.gestartet = f"{time.time():.3f}"  # ändert sich bei jedem Start, die Verwaltung merkt so den Neustart
        self.selbst_version = None
        self.pruefung = {"laeuft": False, "start": None, "ende": None}  # „Updates prüfen“
        self.system_befehl = system.ausfuehren  # in Tests ersetzbar
        self.wlan = wlan.Wlan(danach=lambda: netz.adressen(neu=True))
        self._system = None  # Neustart/Herunterfahren erlaubt? Wird beim ersten Bedarf geprüft.
        self._zustand = None  # (Zeit, Messwerte): mehrere offene Verwaltungen messen nicht doppelt
        self.ports_umziehen()

    def ports_umziehen(self):
        """Ältere Installationen einmal auf die neuen Ports (8100, 8200, …) setzen."""
        for app in self.konfig.alle_apps():
            try:
                einstellungen.port_umziehen(app, self.ordner(app), self.konfig)
            except (OSError, ValueError) as fehler:
                print(f"[Zentrale] Port von {app['name']} nicht umgestellt: {fehler}")

    def eigene_adresse(self):
        """Adresse für QR-Code und Anzeige, oder None, wenn keine erkannt wurde (nie 127.0.0.1)."""
        fest = self.konfig.zentrale.get("feste_adresse", "")
        if fest:
            return f"http://{fest}/" if ":" in fest else f"http://{fest}:{self.port}/"
        erkannt = netz.beste()
        return f"http://{erkannt}:{self.port}/" if erkannt else None

    # ---------- Hilfen ----------

    def app(self, app_id):
        app = self.konfig.app(app_id)
        if not app:
            raise LookupError("Diese App gibt es nicht.")
        return app

    def ordner(self, app):
        if app["art"] == "link":
            return None
        return einstellungen.app_ordner(app, self.konfig, self.suchorte)

    def sichtbar(self, app):
        return self.konfig.app_werte(app["id"]).get("sichtbar", True)

    def adresse(self, app, host, fuer="schueler"):
        if app["art"] == "link":
            return app["url"]
        if app["art"] == "statisch":
            return f"/apps/{app['id']}/{urllib.parse.quote(app['startseite'])}"
        port = einstellungen.port(app, self.ordner(app), self.konfig)
        pfad = app["pfad_schueler"] if fuer == "schueler" else app["pfad_lehrkraft"]
        return f"http://{host}:{port}{pfad}"

    def admin_adresse(self, app, host):
        """Wohin „Admin-Bereich“ führt, oder None."""
        admin = app.get("admin")
        if not admin:
            return None
        ziel = admin["pfad"]
        if re.match(r"^https?://", ziel, re.I):
            return ziel
        if app["art"] == "statisch":
            return f"/apps/{app['id']}/{urllib.parse.quote(ziel.lstrip('/'))}"
        if app["art"] != "server":
            return None
        port = einstellungen.port(app, self.ordner(app), self.konfig)
        return f"http://{host}:{port}{ziel if ziel.startswith('/') else '/' + ziel}"

    # ---------- Einmal-Schlüssel ----------

    def _app_umgebung(self, app):
        """Beim Start: das Geheimnis für die Einmal-Schlüssel mitgeben."""
        anmeldung = app.get("zentrale_anmeldung")
        if not anmeldung:
            return {}
        self.schluessel.vergessen(app["id"])
        geheimnis = self.schluessel.geheimnis(app["id"])
        # Unter dem gemeinsamen Namen bekommen es alle, so können auch ältere Apps auf ihn umsteigen
        return {anmeldung["umgebung"]: geheimnis, freigabe.UMGEBUNG: geheimnis}

    def mit_schluessel(self, app):
        """Port der App, wenn sie läuft und Einmal-Schlüssel annimmt, sonst None."""
        if not app.get("zentrale_anmeldung") or app["art"] != "server":
            return None
        ordner = self.ordner(app)
        if not ordner or self.zustand(app, ordner)["zustand"] != "läuft":
            return None
        port = einstellungen.port(app, ordner, self.konfig)
        if not self.schluessel.faehig(app, port):
            return None
        if "erlaubt" in app["zentrale_anmeldung"]:
            # Selbst ergänzte App: Adressen aus ihren eigenen Angaben, höchstens im erlaubten Umfang
            wunsch = freigabe.angaben(self.schluessel.info(app, port))
            if not wunsch:
                return None
            freigabe.einsetzen(app["zentrale_anmeldung"], wunsch)
        return port

    def mit_namensliste(self, app, port):
        """Bekommt die App im Schlüssel eines Kindes die Namen der ganzen Klasse?"""
        wert = app["zentrale_anmeldung"].get("namensliste")
        if wert == "auf_wunsch":  # nur, wenn die laufende Fassung unter /api/info danach fragt
            return bool((freigabe.angaben(self.schluessel.info(app, port)) or {}).get("namensliste"))
        return bool(wert)

    def anmeldung_stand(self, app, zustand):
        """Für die Karte (Admin): Nennt die App eine Anmeldung über die Zentrale, ist sie erlaubt? Sonst None."""
        if not app["eigene"] or app["art"] != "server":
            return None
        eingetragen = app.get("zentrale_anmeldung")
        if eingetragen and "erlaubt" not in eingetragen:
            return None  # steht fest im Katalog
        erlaubt = freigabe.erlaubt(self.konfig.app_werte(app["id"]), app["eintrag"])
        info, wunsch = {}, None
        if zustand == "läuft":
            port = einstellungen.port(app, self.ordner(app), self.konfig)
            info = self.schluessel.info(app, port, warten=False)
            wunsch = freigabe.angaben(info)
        if not erlaubt and not wunsch:
            return None
        return {"erlaubt": erlaubt, "wunsch": freigabe.umfang(wunsch) if wunsch else None,
                "will_mehr": bool(erlaubt and wunsch and freigabe.will_mehr(erlaubt, wunsch)),
                "neustart": bool(erlaubt and wunsch and info.get("zentraleAktiv") is not True)}

    def anmeldung_setzen(self, app_id, daten):
        """Ein Admin erlaubt einer App die Anmeldung über die Zentrale oder nimmt es zurück.

        Danach startet die laufende App neu: Das Geheimnis bekommt (oder verliert) sie nur beim Start."""
        app = self.app(app_id)
        if not app["eigene"] or app["art"] != "server" or "erlaubt" not in app.get("zentrale_anmeldung", {"erlaubt": 1}):
            raise ValueError("Bei dieser App gibt es dafür nichts einzustellen.")
        laeuft = self.zustand(app, self.ordner(app))["zustand"] == "läuft"
        if daten.get("erlauben") is True:
            wunsch = None
            if laeuft:
                port = einstellungen.port(app, self.ordner(app), self.konfig)
                self.schluessel.vergessen(app_id)
                wunsch = freigabe.angaben(self.schluessel.info(app, port))
            if not wunsch:
                raise ValueError("Die App antwortet gerade nicht oder nennt keine Anmeldung. Bitte starten und noch einmal versuchen.")
            umfang = freigabe.umfang(wunsch)
            if daten.get("umfang") != umfang:
                # Erlaubt ist nur, was der Admin im Dialog gesehen hat
                raise ValueError("Die App verlangt inzwischen etwas anderes. Bitte den Dialog neu öffnen.")
            self.konfig.app_setzen(app_id, **{freigabe.WERT: dict(umfang, fuer=freigabe.kennung(app["eintrag"]))})
        elif daten.get("erlauben") is False:
            self.konfig.app_setzen(app_id, **{freigabe.WERT: None})
        else:
            raise ValueError("Bitte erlauben oder zurücknehmen wählen.")
        self.schluessel.vergessen(app_id)
        if self.prozesse.laeuft(app_id):
            self.neustarten(app_id)

    def lehrkraft_ziel(self, app_id, konto, host):
        """Adresse der Lehrkraft-Ansicht mit Einmal-Schlüssel (oder die normale Adresse)."""
        app = self.app(app_id)
        port = self.mit_schluessel(app)
        if not port or not app["zentrale_anmeldung"].get("lehrkraft"):
            return self.admin_adresse(app, host) or self.adresse(app, host, "lehrkraft")
        if self.konfig.app_werte(app_id).get("offene_uebergaben"):
            threading.Thread(target=klassensicherung.uebergaben_nachholen, args=(self, app), daemon=True).start()
        rolle = "admin" if konto["rolle"] == ADMIN else "lehrkraft"
        klassen = self.klassen.fuer(konto)
        self.listen_vorab(app, port, klassen)
        schluessel = self.schluessel.bilden(app, rolle, konto["id"], konto["name"], klassen)
        return f"http://{host}:{port}{app['zentrale_anmeldung']['lehrkraft']}#zentrale={schluessel}"

    def listen_vorab(self, app, port, klassen):
        """Schickt der App die Kinder dieser Klassen, damit die Lehrkraft die Stunde vorbereiten kann,
        bevor ein Kind angemeldet ist. Nur, wenn die laufende Fassung unter /api/info danach fragt."""
        if not app["zentrale_anmeldung"].get("namensliste_vorab"):
            return
        anmeldung = self.schluessel.info(app, port).get("anmeldung")
        if not isinstance(anmeldung, dict) or anmeldung.get("namenslisteVorab") is not True:
            return
        listen = [(k, self.kinder.namen(k)) for k in klassen if k.get("kinder")]
        if listen:
            self.schluessel.listen_schicken(app, port, listen)

    def mit_klassen(self, code, kind_token):
        """Fragt die Startseite nach Klassen? Ja, sobald es echte Klassen gibt. Die Demo-Klasse allein
        ändert für alle anderen nichts: Sie gilt nur mit ihrem Code oder als Demo-Kind."""
        if self.klassen.liste:
            return True
        demo = self.klassen.demo
        if not demo:
            return False
        return code_bereinigen(code) == demo["code"] if code else bool(self.kinder.gueltig(kind_token))

    def schueler_ziel(self, app_id, host, code="", adresse=None, kind_token=None):
        """Wohin eine Kachel führt: angemeldet in die App, wenn sie das kann. None = zurück zur Startseite."""
        app = self.app(app_id)
        if not self.sichtbar(app):
            return None
        if not self.mit_klassen(code, kind_token):
            return self.adresse(app, host)
        sitzung = self.kinder.gueltig(kind_token)
        klasse = sitzung[0] if sitzung else None
        if not klasse and code:
            klasse = self.klassen.nach_code(code, adresse)  # PermissionError bei zu vielen falschen Codes
        if not klasse or app_id not in klasse.get("apps", []):
            return None
        if klasse.get("kinder") and not (sitzung and sitzung[0]["id"] == klasse["id"]):
            return None  # erst anmelden
        port = self.mit_schluessel(app)
        if not port or not app["zentrale_anmeldung"].get("schueler"):
            return self.adresse(app, host)  # auch, wenn die App keine Kinder kennt (Coding-Wettbewerb: Teams)
        ziel = [{"id": klasse["id"], "name": klasse["name"]}]
        if klasse.get("kinder"):
            # Manche Apps (Zeitstrahl-Werkstatt) stellen Gruppen aus der Namensliste zusammen
            kinder = self.kinder.namen(klasse) if self.mit_namensliste(app, port) else None
            schluessel = self.schluessel.bilden(app, "kind", sitzung[1]["id"], sitzung[1]["name"], ziel, kinder)
        else:
            schluessel = self.schluessel.bilden(app, "klasse", klassen=ziel)
        return f"http://{host}:{port}{app['zentrale_anmeldung']['schueler']}#zentrale={schluessel}"

    def apps_abmelden(self, klassen_id):
        """„Alle abmelden“ an die Apps weitergeben, die Einmal-Schlüssel annehmen."""
        klasse = self.klassen.klasse(klassen_id)
        for app in self.konfig.alle_apps():
            port = self.mit_schluessel(app)
            if port and (app.get("zentrale_anmeldung") or {}).get("schueler"):
                self.schluessel.abmelden(app, port, [{"id": klasse["id"], "name": klasse["name"]}])

    def zustand(self, app, ordner):
        if app["art"] == "link":
            return {"zustand": "link"}
        if not ordner or not einstellungen.ist_app_ordner(app, ordner):
            return {"zustand": "fehlt"}
        if app["art"] == "statisch":
            return {"zustand": "bereit"}
        return self.prozesse.zustand(app, einstellungen.port(app, ordner, self.konfig))

    # ---------- Schüler ----------

    def startseite(self, host, code=None, adresse=None, kind_token=None):
        """Die Kacheln für die Schüler. Gibt es Klassen, nur mit Klassencode und nur die Apps der Klasse.

        Hat die Klasse eine Liste der Kinder, erst nach der Anmeldung des Kindes."""
        z = self.konfig.zentrale
        mit_klassen = self.mit_klassen(code, kind_token)
        antwort = {"name": z["name"], "untertitel": z.get("untertitel", ""), "apps": [],
                   "adresse": self.eigene_adresse(), "gestartet": self.gestartet, "thema": z.get("thema", "wald"),
                   "modus": z.get("modus", "auto"), "klassen": mit_klassen, "klasse": None}
        erlaubt = None
        if mit_klassen:
            sitzung = self.kinder.gueltig(kind_token)
            if code:
                klasse = self.klassen.nach_code(code, adresse)  # PermissionError bei zu vielen falschen Codes
            else:
                klasse = sitzung[0] if sitzung else None
                if not klasse:
                    return antwort
            if not klasse:
                antwort["code_falsch"] = True
                return antwort
            antwort["klasse"] = {"name": klasse["name"], "code": klasse["code"]}
            if self.klassen.ist_demo(klasse):
                antwort["klasse"]["demo"] = True
            code = klasse["code"]
            if klasse.get("kinder"):
                antwort["anmeldung"] = True
                if not sitzung or sitzung[0]["id"] != klasse["id"]:
                    antwort["kinder"] = self.kinder.namen(klasse)
                    return antwort
                antwort["kind"] = {"name": sitzung[1]["name"]}
            erlaubt = set(klasse.get("apps", []))
        antwort["apps"] = self._kacheln(host, erlaubt, code if mit_klassen else None)
        return antwort

    def _kacheln(self, host, erlaubt=None, code=None):
        apps = []
        for app in self.konfig.alle_apps():
            if not self.sichtbar(app) or (erlaubt is not None and app["id"] not in erlaubt):
                continue
            zustand = self.zustand(app, self.ordner(app))["zustand"]
            if zustand in ("fehlt", "gestoppt", "beendet"):
                continue
            url = self.adresse(app, host)
            if zustand == "läuft" and self.mit_schluessel(app):
                # über die Zentrale: Die App bekommt einen Einmal-Schlüssel mit Klasse (und Kind)
                url = f"/start/{app['id']}" + (f"?klasse={urllib.parse.quote(code)}" if code else "")
            apps.append({"id": app["id"], "name": app["name"], "symbol": app["symbol"],
                         "beschreibung": app["beschreibung"], "url": url,
                         "bereit": zustand != "startet", "extern": app["art"] == "link"})
        return apps

    # ---------- Lehrkraft ----------

    def uebersicht(self, host, konto=None):
        """Alles für die Verwaltung. Eine Lehrkraft sieht nur, was sie braucht."""
        admin = konto is None or konto["rolle"] == ADMIN
        apps, ports = [], {}
        for app in self.konfig.alle_apps():
            ordner = self.ordner(app)
            installiert = app["art"] == "link" or bool(ordner and einstellungen.ist_app_ordner(app, ordner))
            port = einstellungen.port(app, ordner, self.konfig) if installiert else None
            if port:
                ports.setdefault(port, []).append(app["name"])
            werte = self.konfig.app_werte(app["id"])
            eintrag = {
                "id": app["id"], "name": app["name"], "symbol": app["symbol"],
                "beschreibung": app["beschreibung"], "art": app["art"], "eigene": app["eigene"],
                "repo": app.get("repo"), "ordner": ordner, "installiert": installiert,
                "port": port, "sichtbar": self.sichtbar(app), "mitstarten": werte.get("mitstarten", False),
                "zustand": self.zustand(app, ordner),
                "version": self.versionen.get(app["id"]),
                "auftrag": self.auftraege.get(app["id"]),
                "hat_einstellungen": bool(app.get("felder")) or app["eigene"],
                "hat_passwort": bool(app.get("passwort_datei")) and (admin or bool(werte.get("passwort_fuer_lehrkraefte"))),
                "passwort_fuer_lehrkraefte": bool(werte.get("passwort_fuer_lehrkraefte")),
                "kann_aktualisieren": bool(app.get("repo") and app.get("update")),
                "zip": bool(app.get("zip")),
            }
            if installiert and admin:
                anmeldung = self.anmeldung_stand(app, eintrag["zustand"]["zustand"])
                if anmeldung:
                    eintrag["anmeldung"] = anmeldung
            if installiert and app.get("eigene") and app.get("release"):
                if admin:
                    eintrag["pin"] = True  # Knopf „Lehrer-PIN“
                elif werte.get("passwort_fuer_lehrkraefte"):
                    eintrag["hat_passwort"] = True  # PIN zeigen, aber nicht zurücksetzen
            if installiert:
                eintrag["url_schueler"] = self.adresse(app, host)
                eintrag["url_lehrkraft"] = self.adresse(app, host, "lehrkraft")
                eintrag["url_admin"] = self.admin_adresse(app, host)
                eintrag["admin_hinweis"] = (app.get("admin") or {}).get("hinweis", "")
                if self.mit_schluessel(app) and app["zentrale_anmeldung"].get("lehrkraft"):
                    eintrag["url_admin"] = eintrag["url_lehrkraft"] = f"/lehrkraft/{app['id']}"
                    eintrag["admin_hinweis"] = "Öffnet die Lehrkraft-Ansicht mit deinen Klassen, ohne Passwort."
            apps.append(eintrag)
        for eintrag in apps:
            andere = [n for n in ports.get(eintrag["port"], []) if n != eintrag["name"]]
            if eintrag["port"] == self.port:
                andere.insert(0, "die Schulapp-Zentrale")
            eintrag["portkonflikt"] = andere
        z = self.konfig.zentrale
        uebernommen = [self.konfig.app(a)["name"] for a in self.prozesse.uebernommen
                       if self.konfig.app(a) and self.prozesse.laeuft(a)]
        system_info = self.system_info()
        if not admin:
            uebernommen = []
            system_info = {"verfuegbar": False, "systemupdate": False, "wlan": False, "geraet": system_info.get("geraet")}
        return {
            "ich": oeffentlich(konto) if konto else None,
            "uebernommen": uebernommen,
            "mitbeenden": bool(self.prozesse.mitbeenden and self.prozesse.mitbeenden.aktiv),
            "laufend": sum(1 for a in list(self.prozesse.laufend) if self.prozesse.laeuft(a)),
            "system": system_info,
            "pruefung": dict(self.pruefung),
            "selbst": {"version": self.selbst_version, "auftrag": self.auftraege.get(SELBST_AUFTRAG),
                       "kann_aktualisieren": bool(self.beenden_ausloesen),
                       "neustart": self.neustart_gewuenscht, "gestartet": self.gestartet},
            "zentrale": {"name": z["name"], "untertitel": z.get("untertitel", ""), "port": self.port,
                         "verwaltung_im_netz": z.get("verwaltung_im_netz", False),
                         "thema": z.get("thema", "wald"), "modus": z.get("modus", "auto"),
                         "adresse": self.eigene_adresse(),
                         "feste_adresse": z.get("feste_adresse", ""),
                         "erkannte_adressen": netz.adressen()},
            "apps": apps,
            "naechster_port": self.naechster_port(),
            "profile": self.profile_uebersicht(konto),
            "klassen": self.klassen_uebersicht(konto) if konto else [],
            "gibt_klassen": bool(self.klassen.liste) or bool(konto and konto.get("demo")),
            "demo": self.demo.an if admin else False,
            "lehrkraefte": [{"id": k["id"], "name": k["name"]} for k in self.konto.uebersicht() if not k["gesperrt"]],
        }

    def naechster_port(self):
        """Vorschlag für „App hinzufügen“: der erste freie Hunderter ab 8500."""
        belegt = {self.port}
        for app in self.konfig.alle_apps():
            if app["art"] == "server":
                belegt.add(einstellungen.port(app, self.ordner(app), self.konfig))
        return einstellungen.naechster_freier_port(belegt)

    def auftrag(self, app_id, titel, arbeit):
        """Lange Arbeiten (Aktualisieren, Installieren) im Hintergrund."""
        with self.sperre:
            laufend = self.auftraege.get(app_id)
            if laufend and laufend["laeuft"]:
                raise ValueError("Für diese App läuft schon ein Auftrag.")
            zustand = {"titel": titel, "text": "Beginne …", "laeuft": True, "fehler": False,
                       "zeit": time.time()}
            self.auftraege[app_id] = zustand

        def melden(text):
            zustand["text"] = text

        def ausfuehren():
            try:
                zustand["text"] = arbeit(melden) or "Fertig."
            except (aktualisieren.UpdateFehler, ValueError, OSError) as fehler:
                zustand["text"], zustand["fehler"] = str(fehler), True
            except Exception as fehler:  # noqa: BLE001 – soll in der Verwaltung sichtbar sein
                zustand["text"], zustand["fehler"] = f"Unerwarteter Fehler: {fehler}", True
            zustand["laeuft"] = False
            zustand["zeit"] = time.time()

        threading.Thread(target=ausfuehren, daemon=True).start()

    def starten(self, app_id):
        app = self.app(app_id)
        self._pin_vor_erstem_start(app)
        self.prozesse.starten(app, self.ordner(app), self.konfig)
        if (self.konfig.app_werte(app_id).get("offene_uebergaben")):
            threading.Thread(target=self._uebergaben_nach_start, args=(app,), daemon=True).start()

    def _uebergaben_nach_start(self, app, warten=60):
        """Gelöschte Konten an die gerade gestartete App melden, sobald sie Schlüssel annimmt."""
        ende = time.time() + warten
        while time.time() < ende:
            if self.mit_schluessel(app):
                klassensicherung.uebergaben_nachholen(self, app)
                return
            time.sleep(2)

    def stoppen(self, app_id):
        self.prozesse.stoppen(app_id)

    def neustarten(self, app_id):
        self.stoppen(app_id)
        self.starten(app_id)

    def aktualisieren(self, app_id):
        app = self.app(app_id)
        ordner = self.ordner(app)
        if not ordner:
            raise ValueError("Die App ist noch nicht installiert.")

        def arbeit(melden):
            # Erst nachsehen, ob es überhaupt etwas Neues gibt: Dann muss die App
            # weder gestoppt noch neu heruntergeladen werden.
            melden("Frage GitHub nach dem neuesten Stand …")
            version = aktualisieren.schon_aktuell(app, ordner)
            if version:
                self.versionen[app_id] = dict(aktualisieren.vergleich(app, ordner), geprueft=time.time())
                return aktualisieren.schon_aktuell_text(version)
            lief = self.prozesse.laeuft(app_id)
            if lief:
                melden("Stoppe die App …")
                self.prozesse.stoppen(app_id)
            try:
                text = aktualisieren.aktualisieren(app, ordner, melden)
            finally:
                if lief:
                    melden("Starte die App wieder …")
                    self.prozesse.starten(app, ordner, self.konfig)
            self.versionen[app_id] = aktualisieren.vergleich(app, ordner)
            return text

        self.auftrag(app_id, "Aktualisieren", arbeit)

    def alle_aktualisieren(self):
        """„Alle aktualisieren“: jede installierte App, für die es laut letzter Prüfung Neues gibt."""
        gestartet = []
        for app in self.konfig.alle_apps():
            version = self.versionen.get(app["id"]) or {}
            if version.get("aktuell") is not False or not app.get("repo") or not app.get("update"):
                continue
            ordner = self.ordner(app)
            if not ordner or not einstellungen.ist_app_ordner(app, ordner):
                continue
            try:
                self.aktualisieren(app["id"])
                gestartet.append(app["name"])
            except ValueError:
                pass  # läuft schon ein Auftrag
        return gestartet

    def installieren(self, app_id):
        app = self.app(app_id)
        if self.ordner(app) and einstellungen.ist_app_ordner(app, self.ordner(app)):
            raise ValueError("Die App ist schon installiert.")
        if app.get("ordner_fest"):
            ziel = einstellungen.pfad_bereinigen(app["ordner_fest"])
        else:
            ziel = os.path.join(self.apps_ordner, app["ordnernamen"][0])
        if os.path.isdir(ziel) and os.listdir(ziel):
            raise ValueError(f"Der Ordner {ziel} ist nicht leer.")

        def arbeit(melden):
            text = aktualisieren.aktualisieren(app, ziel, melden)
            if not app.get("ordner_fest"):
                self.konfig.app_setzen(app_id, ordner=ziel)
            self.versionen[app_id] = aktualisieren.vergleich(app, ziel)
            return f"Installiert nach {ziel}. {text}"

        self.auftrag(app_id, "Installieren", arbeit)

    def versionen_pruefen(self, app_ids=None, frisch=True):
        apps = [a for a in self.konfig.alle_apps() if a.get("repo") and a.get("update")]
        if app_ids:
            apps = [a for a in apps if a["id"] in app_ids]

        def pruefen():
            try:
                alles_pruefen()
            except Exception as fehler:  # noqa: BLE001 – die Prüfung soll trotzdem als beendet gelten
                print(f"[Zentrale] Updates prüfen abgebrochen: {fehler}", flush=True)
            finally:
                if not app_ids:
                    self.pruefung = dict(self.pruefung, laeuft=False, ende=time.time())

        def alles_pruefen():
            if not app_ids:
                self.selbst_version = dict(aktualisieren.vergleich(SELBST, self.basis, frisch),
                                           geprueft=time.time())
            for app in apps:
                ordner = self.ordner(app)
                if ordner and einstellungen.ist_app_ordner(app, ordner):
                    self.versionen[app["id"]] = dict(aktualisieren.vergleich(app, ordner, frisch),
                                                     geprueft=time.time())
                else:
                    try:
                        neu = aktualisieren.neuester_stand(app, frisch)
                        self.versionen[app["id"]] = {"neu": {"version": neu["version"], "datum": neu["datum"]},
                                                     "installiert": None, "geprueft": time.time()}
                    except aktualisieren.UpdateFehler as fehler:
                        self.versionen[app["id"]] = {"fehler": str(fehler), "fehler_kurz": fehler.kurz,
                                                     "geprueft": time.time()}

        if not app_ids:
            if self.pruefung["laeuft"]:
                return
            self.pruefung = {"laeuft": True, "start": time.time(), "ende": None}
        threading.Thread(target=pruefen, daemon=True).start()

    def zentrale_aktualisieren(self):
        """„Zentrale aktualisieren“: neuesten Stand holen, dann alle Apps stoppen und neu starten.

        Den Neustart selbst erledigt starten.py, nachdem der Webserver angehalten ist.
        """
        if not self.beenden_ausloesen:
            raise ValueError("Die Zentrale kann sich hier nicht selbst neu starten.")

        def arbeit(melden):
            melden("Frage GitHub nach dem neuesten Stand der Zentrale …")
            vorher = aktualisieren.vergleich(SELBST, self.basis, frisch=True)
            if vorher.get("fehler"):
                raise aktualisieren.UpdateFehler(vorher["fehler"])
            if vorher.get("aktuell"):
                self.selbst_version = dict(vorher, geprueft=time.time())
                return "Die Zentrale ist schon auf dem neuesten Stand."
            git = aktualisieren.mit_git(self.basis)
            stand_vorher = aktualisieren._git(self.basis, "rev-parse", "HEAD").stdout.strip() if git else None
            text = aktualisieren.aktualisieren(SELBST, self.basis, melden)
            if git and aktualisieren._git(self.basis, "rev-parse", "HEAD").stdout.strip() == stand_vorher:
                self.selbst_version = dict(aktualisieren.vergleich(SELBST, self.basis), geprueft=time.time())
                return "Die Zentrale ist schon auf dem neuesten Stand."
            if git:
                text = f"{(vorher.get('neu') or {}).get('version') or 'Neue Fassung'} mit git geholt."
            melden("Stoppe alle Apps und starte die Zentrale neu …")
            print(f"\n  Die Zentrale wurde über die Verwaltung aktualisiert: {text} Sie startet neu.", flush=True)
            self.neustart_gewuenscht = True
            # Kurz warten, damit die Verwaltung den Neustart noch mitbekommt
            threading.Timer(1.5, self.beenden_ausloesen).start()
            return f"{text} Die Zentrale startet neu …"

        self.auftrag(SELBST_AUFTRAG, "Zentrale aktualisieren", arbeit)

    def einstellungen_lesen(self, app_id):
        app = self.app(app_id)
        ordner = self.ordner(app)
        werte = self.konfig.app_werte(app_id)
        return {
            "id": app_id, "name": app["name"], "eigene": app["eigene"],
            "eintrag": app.get("eintrag"),
            "ordner": "" if app["eigene"] else (werte.get("ordner") or ordner or ""),
            "ordner_gefunden": ordner, "art": app["art"],
            "sichtbar": self.sichtbar(app), "mitstarten": werte.get("mitstarten", False),
            "felder": einstellungen.formular(app, ordner, self.konfig) if ordner else [],
            "hinweis": app.get("hinweis_einstellungen", ""),
        }

    def einstellungen_speichern(self, app_id, daten):
        app = self.app(app_id)
        if not app["eigene"] and "ordner" in daten:
            pfad = einstellungen.pfad_bereinigen(daten.get("ordner"))
            if pfad:
                if not einstellungen.ist_app_ordner(app, pfad):
                    raise ValueError(f"In „{pfad}“ liegt nicht die {app['name']}.")
                self.konfig.app_setzen(app_id, ordner=pfad)
            else:
                self.konfig.app_setzen(app_id, ordner=None)
        extra = {}
        if "sichtbar" in daten:
            extra["sichtbar"] = bool(daten["sichtbar"])
        if "mitstarten" in daten and app["art"] == "server":
            extra["mitstarten"] = bool(daten["mitstarten"])
        if "passwort_fuer_lehrkraefte" in daten:
            extra["passwort_fuer_lehrkraefte"] = bool(daten["passwort_fuer_lehrkraefte"])
        if extra:
            self.konfig.app_setzen(app_id, **extra)
        if daten.get("werte"):
            einstellungen.speichern(app, self.ordner(app), self.konfig, daten["werte"])

    # ---------- Unterrichtsprofile ----------

    @staticmethod
    def profil_gehoert(profil, konto):
        """Eigene Profile; Profile aus der Zeit vor den Konten gehören den Admins."""
        if konto is None:
            return True
        besitzer = profil.get("besitzer")
        return besitzer == konto["id"] or (not besitzer and konto["rolle"] == ADMIN)

    def profil_fuer(self, profil_id, konto):
        profil = self.konfig.profil(profil_id)
        if not self.profil_gehoert(profil, konto):
            raise PermissionError("Das ist das Profil einer anderen Lehrkraft.")
        return profil

    def profile_uebersicht(self, konto=None):
        """Die Profile, und welches gerade gilt (die sichtbaren Apps passen genau)."""
        alle = self.konfig.alle_apps()
        sichtbar = {a["id"] for a in alle if self.sichtbar(a)}
        liste = []
        for profil in self.konfig.profile:
            if not self.profil_gehoert(profil, konto):
                continue
            apps = [a for a in profil.get("apps", []) if any(x["id"] == a for x in alle)]
            liste.append({"id": profil["id"], "name": profil["name"], "apps": apps,
                          "starten": profil.get("starten", False), "aktiv": set(apps) == sichtbar})
        return {"liste": liste, "alle_sichtbar": len(sichtbar) == len(alle)}

    def sichtbarkeit_setzen(self, sichtbare):
        """Blendet Apps ein und aus, ohne sie zu starten oder zu stoppen."""
        with self.konfig.sperre:
            for app in self.konfig.alle_apps():
                self.konfig.daten["apps"].setdefault(app["id"], {})["sichtbar"] = app["id"] in sichtbare
            self.konfig.speichern()

    def profil_anwenden(self, profil_id, konto=None, klassen_id=None):
        """Profil auf eine Klasse anwenden, oder ohne Klasse auf die ganze Startseite."""
        profil = self.profil_fuer(profil_id, konto)
        apps = set(profil.get("apps", []))
        if klassen_id:
            with self.konfig.sperre:
                klasse = self.klassen.zum_pflegen(konto, klassen_id)
                klasse["apps"] = [a["id"] for a in self.konfig.alle_apps() if a["id"] in apps]
                self.konfig.speichern()
        else:
            self.sichtbarkeit_setzen(apps)
        gestartet, fehler = [], []
        if profil.get("starten"):
            for app in self.konfig.alle_apps():
                if app["id"] not in apps or app["art"] != "server" or self.prozesse.laeuft(app["id"]):
                    continue
                ordner = self.ordner(app)
                if not ordner or not einstellungen.ist_app_ordner(app, ordner):
                    continue
                if self.zustand(app, ordner)["zustand"] == "extern":
                    continue
                try:
                    self.starten(app["id"])
                    gestartet.append(app["name"])
                except (ValueError, LookupError, OSError) as fehler_:
                    fehler.append(f"{app['name']}: {fehler_}")
        return {"name": profil["name"], "gestartet": gestartet, "fehler": fehler}

    def alle_zeigen(self, konto=None, klassen_id=None):
        if klassen_id:
            self.klassen.apps_setzen(konto, klassen_id, [a["id"] for a in self.konfig.alle_apps() if self.sichtbar(a)])
        else:
            self.sichtbarkeit_setzen({a["id"] for a in self.konfig.alle_apps()})

    def klassen_uebersicht(self, konto):
        """Die Klassen des Kontos, je mit dem Profil, dessen Apps gerade genau passen."""
        angeboten = {a["id"] for a in self.konfig.alle_apps() if self.sichtbar(a)}
        profile = [p for p in self.konfig.profile if self.profil_gehoert(p, konto)]
        liste = []
        for klasse in self.klassen.fuer(konto):
            apps = set(klasse.get("apps", [])) & angeboten
            aktiv = "alle" if apps == angeboten else next(
                (p["id"] for p in profile if set(p.get("apps", [])) & angeboten == apps), None)
            eintrag = self.klassen.oeffentlich(klasse, konto, aktiv)
            eintrag["kinder"] = self.kinder.oeffentlich(klasse)
            liste.append(eintrag)
        return liste

    def eigene_app_speichern(self, daten):
        neu = not daten.get("id")
        zip_pfad = None
        if daten.get("zip"):
            if not neu or daten.get("art") != "ordner":
                raise ValueError("Eine ZIP-Datei geht nur beim Hinzufügen einer HTML-App.")
            zip_pfad = self._zip_holen(daten["zip"])
            daten = dict(daten, quelle="zip", ordner="", repo="")
        app_id = self.konfig.eigene_app_speichern(daten)
        eintrag = next(a for a in self.konfig.daten["eigene_apps"] if a["id"] == app_id)
        if eintrag.get("art") != "link" and not eintrag.get("ordner"):
            # Von GitHub ohne eigenen Ordner: in den Ordner „apps“ der Zentrale
            with self.konfig.sperre:
                eintrag["ordner"] = os.path.join(self.apps_ordner, app_id)
                self.konfig.speichern()
        if neu:
            self.konfig.app_setzen(app_id, sichtbar=True)
        if zip_pfad:
            try:
                zip_apps.entpacken(zip_pfad, eintrag["ordner"])
            except (ValueError, OSError) as fehler:
                self.konfig.eigene_app_entfernen(app_id)
                raise ValueError(f"Entpacken nicht möglich: {fehler}") from None
            self._zip_wegwerfen(daten["zip"])
        if daten.get("installieren") and eintrag.get("repo"):
            try:
                self.installieren(app_id)
            except ValueError:
                if neu:
                    self.konfig.eigene_app_entfernen(app_id)
                raise
        return app_id

    def github_pruefen(self, text):
        """Für „App hinzufügen → Von GitHub“: Was steckt im Repository?"""
        repo = konfig_modul.repo_aus_text(text)
        if not repo:
            raise ValueError("Bitte den Link zum GitHub-Repository einfügen.")
        for app in katalog.APPS:
            if (app.get("repo") or "").lower() == repo.lower():
                raise ValueError(f"„{app['name']}“ ist schon eingebaut. Installieren geht auf ihrer Karte.")
        try:
            ergebnis = aktualisieren.repo_erkennen(repo)
        except aktualisieren.UpdateFehler as fehler:
            raise ValueError(str(fehler)) from None
        ergebnis["id"] = konfig_modul.freie_id(ergebnis["name"], {a["id"] for a in self.konfig.alle_apps()})
        ergebnis["ordner"] = os.path.join(self.apps_ordner, ergebnis["id"])
        if os.path.isdir(ergebnis["ordner"]) and os.listdir(ergebnis["ordner"]):
            ergebnis["ordner_belegt"] = True
        ergebnis["port"] = self.naechster_port()
        return ergebnis

    def eigene_app_entfernen(self, app_id):
        self.prozesse.stoppen(app_id)
        ordner = self._zip_ordner(self.app(app_id)) if self.konfig.app(app_id) else None
        self.konfig.eigene_app_entfernen(app_id)
        if ordner and os.path.isdir(ordner):
            shutil.rmtree(ordner, ignore_errors=True)

    # ---------- HTML-Apps aus ZIP-Dateien ----------

    def _zip_ordner(self, app):
        """Der Ordner, den die Zentrale für eine ZIP-App selbst angelegt hat, sonst None.

        Nur genau apps/<id>: Einen Ordner, den jemand von Hand eingetragen hat, löscht
        oder ersetzt die Zentrale nie.
        """
        if not app.get("zip") or not app.get("ordner_fest"):
            return None
        eigener = os.path.join(self.apps_ordner, app["id"])
        ordner = einstellungen.pfad_bereinigen(app["ordner_fest"])
        if os.path.normcase(os.path.abspath(ordner)) != os.path.normcase(os.path.abspath(eigener)):
            return None
        return eigener

    def _zip_holen(self, kennung):
        eintrag = self.zip_hochgeladen.get(str(kennung or ""))
        if not eintrag or not os.path.isfile(eintrag[0]):
            raise ValueError("Die hochgeladene ZIP-Datei ist nicht mehr da. Bitte noch einmal auswählen.")
        return eintrag[0]

    def _zip_wegwerfen(self, kennung):
        eintrag = self.zip_hochgeladen.pop(str(kennung or ""), None)
        if eintrag:
            try:
                os.unlink(eintrag[0])
            except OSError:
                pass

    def zip_hochladen(self, quelle, laenge, dateiname=""):
        """Nimmt die ZIP-Datei einer HTML-App an und sagt, was drin ist."""
        if laenge <= 0:
            raise ValueError("Bitte eine ZIP-Datei auswählen.")
        if laenge > zip_apps.MAX_HOCHLADEN:
            raise ValueError("Die ZIP-Datei ist zu groß (mehr als 2 GB).")
        os.makedirs(self.sicherungen_ordner, exist_ok=True)
        if shutil.disk_usage(self.sicherungen_ordner).free < laenge * 3:
            raise ValueError("Auf diesem Rechner ist nicht genug Platz frei für diese ZIP-Datei.")
        self._alte_uploads_entfernen()
        fd, pfad = tempfile.mkstemp(prefix=".tmp-zip-app-", suffix=".zip", dir=self.sicherungen_ordner)
        try:
            with os.fdopen(fd, "wb") as aus:
                rest = laenge
                while rest > 0:
                    stueck = quelle.read(min(rest, 1024 * 1024))
                    if not stueck:
                        raise ValueError("Das Hochladen wurde abgebrochen.")
                    aus.write(stueck)
                    rest -= len(stueck)
            ergebnis = zip_apps.pruefen(pfad)
        except BaseException:
            os.unlink(pfad)
            raise
        kennung = secrets.token_urlsafe(16)
        self.zip_hochgeladen[kennung] = (pfad, time.time())
        name = os.path.splitext(os.path.basename(str(dateiname or "").replace("\\", "/")))[0]
        name = re.sub(r"[-_]+", " ", name).strip()[:60] or "Neue App"
        ergebnis.update(kennung=kennung, name=name,
                        id=konfig_modul.freie_id(name, {a["id"] for a in self.konfig.alle_apps()}))
        ergebnis["ordner"] = os.path.join(self.apps_ordner, ergebnis["id"])
        return ergebnis

    def zip_ersetzen(self, app_id, kennung):
        """„Neue ZIP-Datei hochladen“ auf der Karte: Inhalt austauschen, Einstellungen behalten."""
        app = self.app(app_id)
        ordner = self._zip_ordner(app)
        if not ordner:
            raise ValueError("Nur Apps, die aus einer ZIP-Datei angelegt wurden, lassen sich so ersetzen.")
        pfad = self._zip_holen(kennung)
        inhalt = zip_apps.pruefen(pfad)
        with self.sperre:
            try:
                zip_apps.ersetzen(pfad, ordner)
            except OSError as fehler:
                raise ValueError(f"Ersetzen nicht möglich: {fehler}") from None
        self._zip_wegwerfen(kennung)
        # Gibt es die bisherige Startdatei nicht mehr, gilt die neu erkannte
        start = app.get("startseite") or "index.html"
        if not os.path.isfile(os.path.join(ordner, *start.split("/"))):
            eintrag = dict(app["eintrag"], startdatei=inhalt["startdatei"])
            self.konfig.eigene_app_speichern(eintrag)
            start = inhalt["startdatei"]
        return {"startdatei": start, "dateien": inhalt["dateien"]}

    def zentrale_speichern(self, daten):
        werte = {}
        if "name" in daten:
            name = str(daten["name"]).strip()[:80]
            if not name:
                raise ValueError("Bitte einen Namen für die Startseite eintragen.")
            werte["name"] = name
        if "untertitel" in daten:
            werte["untertitel"] = str(daten["untertitel"]).strip()[:160]
        if "thema" in daten:
            if daten["thema"] not in THEMEN:
                raise ValueError("Unbekanntes Farb-Thema.")
            werte["thema"] = daten["thema"]
        if "modus" in daten:
            if daten["modus"] not in MODI:
                raise ValueError("Unbekannte Helligkeit.")
            werte["modus"] = daten["modus"]
        if "verwaltung_im_netz" in daten:
            werte["verwaltung_im_netz"] = bool(daten["verwaltung_im_netz"])
        if "feste_adresse" in daten:
            werte["feste_adresse"] = netz.feste_adresse_pruefen(str(daten["feste_adresse"]))
        if "reihenfolge" in daten and isinstance(daten["reihenfolge"], list):
            werte["reihenfolge"] = [str(x) for x in daten["reihenfolge"]][:100]
        if werte:
            self.konfig.zentrale_setzen(**werte)

    def alle_stoppen(self):
        return self.prozesse.alle_stoppen()

    def app_passwort(self, app_id):
        """Das Passwort, das die App selbst gespeichert hat (z. B. Lehrer-Passwort der NetzWerkstatt),
        bzw. die PIN, die die Zentrale für ein Programm aus einem Release gesetzt hat."""
        app = self.app(app_id)
        if app.get("eigene") and app.get("release"):
            pin = self.konfig.app_werte(app_id).get("lehrer_pin")
            if not pin:
                raise LookupError("Die Zentrale kennt die PIN nicht. Mit „PIN zurücksetzen“ eine neue vergeben.")
            return pin
        ort = app.get("passwort_datei")
        ordner = self.ordner(app)
        if not ort or not ordner:
            raise LookupError("Für diese App kennt die Zentrale kein Passwort.")
        try:
            with open(os.path.join(ordner, ort[0]), encoding="utf-8") as datei:
                wert = json.load(datei).get(ort[1])
        except (OSError, ValueError, AttributeError):
            wert = None
        if not wert:
            raise LookupError("Das Passwort entsteht beim ersten Start der App. Bitte einmal starten.")
        return wert

    # ---------- Lehrkraft-PIN selbst ergänzter Server-Programme ----------
    #
    # Siehe zentrale/pin.py. Jede PIN, die die Zentrale setzt, merkt sie sich in ihren
    # Einstellungen (wie das Passwort der Verwaltung), damit die Verwaltung sie auf Klick
    # zeigen kann. Ins Protokoll kommt sie nie; eine eigene PIN geht nur über stdin an die App.

    def _pin_programm(self, app):
        """(Programm, Ordner, Datenordner-Argumente) einer App aus einem Release, sonst None."""
        if not app.get("eigene") or not app.get("release"):
            return None
        ordner = self.ordner(app)
        programm = aktualisieren.programm_pfad(ordner)
        if not programm:
            return None
        port = einstellungen.port(app, ordner, self.konfig)
        try:
            befehl = self.prozesse.befehl(app, ordner, self.konfig, port)
        except ValueError:
            befehl = []
        return programm, ordner, pin_modul.daten_argumente(befehl)

    def _pin_vor_erstem_start(self, app):
        """Ohne PIN vergibt sonst die App beim Start selbst eine und schreibt sie in ihre Ausgabe.

        Kennt das Programm die PIN-Befehle, setzt die Zentrale vorher eine Zufalls-PIN und merkt
        sie sich. Klappt das nicht, startet die App trotzdem wie bisher.
        """
        teile = self._pin_programm(app)
        if not teile or self.prozesse.laeuft(app["id"]):
            return
        programm, ordner, daten = teile
        try:
            if pin_modul.faehigkeit(programm) != "json" or pin_modul.status(programm, ordner, daten):
                return
            self.konfig.app_setzen(app["id"], lehrer_pin=pin_modul.zufall(programm, ordner, daten))
        except pin_modul.PinFehler:
            pass

    def pin_info(self, app_id):
        """{faehig: "json" | "alt" | None, pin_set: True/False/None, laeuft}"""
        app = self.app(app_id)
        teile = self._pin_programm(app)
        info = {"faehig": None, "pin_set": None, "laeuft": self.prozesse.laeuft(app_id),
                "bekannt": bool(self.konfig.app_werte(app_id).get("lehrer_pin"))}
        if not teile:
            return info
        programm, ordner, daten = teile
        info["faehig"] = pin_modul.faehigkeit(programm)
        if info["faehig"] == "json":
            try:
                info["pin_set"] = pin_modul.status(programm, ordner, daten)
            except pin_modul.PinFehler as fehler:
                info["fehler"] = str(fehler)
        if info["faehig"] == "alt":
            info["hinweis"] = pin_modul.VERALTET
        return info

    def pin_setzen(self, app_id, daten):
        """PIN zurücksetzen oder einrichten: art "zufall" oder "eigene" (mit pin), optional neu_starten."""
        app = self.app(app_id)
        teile = self._pin_programm(app)
        if not teile:
            raise ValueError("Für diese App kann die Zentrale keine PIN setzen.")
        programm, ordner, daten_arg = teile
        if pin_modul.faehigkeit(programm) != "json":
            raise ValueError(pin_modul.VERALTET)
        art = daten.get("art")
        if art == "zufall":
            neu = pin_modul.zufall(programm, ordner, daten_arg)
        elif art == "eigene":
            neu = pin_modul.pruefen(daten.get("pin"))
            pin_modul.eigene(programm, ordner, daten_arg, neu)
        else:
            raise ValueError("Bitte „Zufällige PIN“ oder „Eigene PIN“ wählen.")
        self.konfig.app_setzen(app_id, lehrer_pin=neu)
        ergebnis = {"pin": neu}
        if daten.get("neu_starten") and self.prozesse.laeuft(app_id):
            self.neustarten(app_id)
            ergebnis["neu_gestartet"] = True
        return ergebnis

    def beenden(self):
        """„Zentrale beenden“: erst alle Apps stoppen, dann den Webserver anhalten."""
        if not self.beenden_ausloesen:
            raise ValueError("Die Zentrale lässt sich hier nicht beenden.")
        anzahl = self.alle_stoppen()
        self.beenden_ausloesen()
        return anzahl

    def system_info(self):
        """Ob die Verwaltung den Rechner neu starten/herunterfahren darf, und wie er heißt."""
        if self._system is None:
            self._system = {"verfuegbar": system.verfuegbar(), "geraet": system.geraet(),
                            "systemupdate": systemupdate.verfuegbar(), "wlan": wlan.verfuegbar()}
        return self._system

    def geraet_zustand(self):
        """Temperatur, Auslastung, Speicher, Laufzeit für die Zeile oben in der Verwaltung."""
        with self.sperre:
            if self._zustand and time.time() - self._zustand[0] < 2:
                return self._zustand[1]
        daten = {"geraet": self.system_info()["geraet"], "werte": messwerte.messen(self.basis),
                 "zentrale_seit": int(time.time() - float(self.gestartet))}
        with self.sperre:
            self._zustand = (time.time(), daten)
        return daten

    def system_ausschalten(self, aktion):
        """„Pi neu starten“ / „Pi herunterfahren“: erst alle Apps stoppen, dann den Befehl geben."""
        system.befehl(aktion)  # prüft die Aktion
        if not self.system_info()["verfuegbar"]:
            raise ValueError("Neustart und Herunterfahren sind auf diesem Rechner nicht eingerichtet "
                             "(auf dem Raspberry Pi: ./pi-einrichten.sh).")
        anzahl = self.alle_stoppen()
        print(f"\n  {'Herunterfahren' if aktion == 'herunterfahren' else 'Neustart'} über die Verwaltung, "
              f"{anzahl} App(s) gestoppt.", flush=True)
        # Kurz warten, damit die Antwort noch beim Browser ankommt
        threading.Timer(1.0, self.system_befehl, [aktion]).start()
        return anzahl

    def systemupdate_zustand(self):
        if not self.system_info().get("systemupdate"):
            raise ValueError("System-Updates sind auf diesem Rechner nicht eingerichtet (auf dem Raspberry Pi: ./pi-einrichten.sh).")
        return systemupdate.zustand()

    def systemupdate_starten(self, aktion):
        """„Prüfen“ oder „Installieren“: startet den Dienst, die Verwaltung fragt danach den Stand ab."""
        systemupdate.befehl(aktion)  # prüft die Aktion
        if not self.system_info().get("systemupdate"):
            raise ValueError("System-Updates sind auf diesem Rechner nicht eingerichtet (auf dem Raspberry Pi: ./pi-einrichten.sh).")
        laeuft = systemupdate.aktiv()
        if laeuft:
            raise ValueError("Es läuft schon eine Prüfung oder Installation. Bitte warten, bis sie fertig ist.")
        print(f"\n  System-Update über die Verwaltung: {'Installieren' if aktion == 'installieren' else 'Prüfen'}.", flush=True)
        systemupdate.starten(aktion)

    def wlan_bereit(self):
        if not self.system_info().get("wlan"):
            raise ValueError("Das WLAN ist auf diesem Rechner nicht eingerichtet (auf dem Raspberry Pi: ./pi-einrichten.sh).")
        return self.wlan

    def wlan_stand(self, eigene_seite, suchen=False):
        """Netze und letzter Versuch. „eigene_seite“: Adresse, über die der Browser gerade hier ist."""
        stand = self.wlan_bereit().stand(suchen)
        stand["ueber_wlan"] = eigene_seite in stand.get("adressen", [])
        stand["adresse"] = self.eigene_adresse()
        return stand

    # ---------- Sicherung ----------

    def sicherung_teile(self):
        return {"teile": sicherung.teile(self), "ordner": self.sicherungen_ordner}

    def sicherung_erstellen(self, auswahl, gross=()):
        """Schreibt die Sicherung in eine Hilfsdatei und gibt deren Pfad zurück."""
        os.makedirs(self.sicherungen_ordner, exist_ok=True)
        fd, pfad = tempfile.mkstemp(prefix=".tmp-sicherung-", suffix=".zip", dir=self.sicherungen_ordner)
        os.close(fd)
        try:
            sicherung.erstellen(self, pfad, auswahl, gross)
        except BaseException:
            os.unlink(pfad)
            raise
        return pfad

    def klassen_sicherung_erstellen(self, konto, klassen_ids):
        """Klassen-Sicherung in eine Hilfsdatei; gibt (Pfad, Dateiname) zurück."""
        os.makedirs(self.sicherungen_ordner, exist_ok=True)
        fd, pfad = tempfile.mkstemp(prefix=".tmp-klassen-", suffix=".zip", dir=self.sicherungen_ordner)
        os.close(fd)
        try:
            klassensicherung.erstellen(self, konto, klassen_ids, pfad)
            klassen = [self.klassen.klasse(k) for k in dict.fromkeys(klassen_ids)]
        except BaseException:
            os.unlink(pfad)
            raise
        return pfad, klassensicherung.dateiname(klassen)

    def klassen_sicherung_hochladen(self, quelle, laenge):
        """Nimmt eine hochgeladene Klassen-Sicherung an und sagt, welche Klassen drin sind."""
        if laenge <= 0:
            raise ValueError("Bitte eine Sicherungsdatei auswählen.")
        if laenge > MAX_SICHERUNG:
            raise ValueError("Die Datei ist zu groß.")
        os.makedirs(self.sicherungen_ordner, exist_ok=True)
        self._alte_uploads_entfernen()
        fd, pfad = tempfile.mkstemp(prefix=".tmp-klassen-hochgeladen-", suffix=".zip", dir=self.sicherungen_ordner)
        try:
            with os.fdopen(fd, "wb") as aus:
                rest = laenge
                while rest > 0:
                    stueck = quelle.read(min(rest, 1024 * 1024))
                    if not stueck:
                        raise ValueError("Das Hochladen wurde abgebrochen.")
                    aus.write(stueck)
                    rest -= len(stueck)
            vorschau = klassensicherung.vorschau(self, klassensicherung.lesen(pfad))
        except BaseException:
            os.unlink(pfad)
            raise
        kennung = secrets.token_urlsafe(16)
        self.hochgeladen[kennung] = (pfad, time.time())
        return {"kennung": kennung, **vorschau}

    def klassen_einspielen(self, konto, kennung, klassen_ids):
        eintrag = self.hochgeladen.get(str(kennung or ""))
        if not eintrag:
            raise ValueError("Die hochgeladene Sicherung ist nicht mehr da. Bitte noch einmal hochladen.")
        if not isinstance(klassen_ids, list):
            raise ValueError("Ungültige Auswahl.")
        with self.sperre:
            ergebnis = klassensicherung.wiederherstellen(self, konto, eintrag[0], [str(k) for k in klassen_ids])
        self.hochgeladen.pop(kennung, None)
        try:
            os.unlink(eintrag[0])
        except OSError:
            pass
        return {"klassen": ergebnis}

    def _alte_uploads_entfernen(self):
        for ablage in (self.hochgeladen, self.zip_hochgeladen):
            for kennung, (pfad, zeit) in list(ablage.items()):
                if time.time() - zeit > 3600:
                    ablage.pop(kennung, None)
                    try:
                        os.unlink(pfad)
                    except OSError:
                        pass

    def sicherung_hochladen(self, quelle, laenge):
        """Nimmt eine hochgeladene Sicherung an und sagt, was drin ist."""
        if laenge <= 0:
            raise ValueError("Bitte eine Sicherungsdatei auswählen.")
        if laenge > MAX_SICHERUNG:
            raise ValueError("Die Datei ist zu groß.")
        os.makedirs(self.sicherungen_ordner, exist_ok=True)
        if shutil.disk_usage(self.sicherungen_ordner).free < laenge * 3:
            raise ValueError("Auf diesem Rechner ist nicht genug Platz frei für diese Sicherung.")
        self._alte_uploads_entfernen()
        fd, pfad = tempfile.mkstemp(prefix=".tmp-hochgeladen-", suffix=".zip", dir=self.sicherungen_ordner)
        try:
            with os.fdopen(fd, "wb") as aus:
                rest = laenge
                while rest > 0:
                    stueck = quelle.read(min(rest, 1024 * 1024))
                    if not stueck:
                        raise ValueError("Das Hochladen wurde abgebrochen.")
                    aus.write(stueck)
                    rest -= len(stueck)
            inhalt = sicherung.lesen(pfad)
        except BaseException:
            os.unlink(pfad)
            raise
        kennung = secrets.token_urlsafe(16)
        self.hochgeladen[kennung] = (pfad, time.time())
        teile = []
        for teil_id, info in inhalt["teile"].items():
            app = None if teil_id == sicherung.ZENTRALE_TEIL else self.konfig.app(teil_id)
            eintrag = {"id": teil_id, "name": info.get("name", teil_id), "dateien": info.get("dateien", 0),
                       "gross": bool(info.get("gross")), "symbol": "🏫" if app is None else app["symbol"]}
            if teil_id != sicherung.ZENTRALE_TEIL:
                ordner = self.ordner(app) if app else None
                if not app:
                    eintrag["problem"] = "Diese App kennt die Zentrale hier nicht."
                elif not ordner or not os.path.isdir(ordner):
                    eintrag["problem"] = "Auf diesem Rechner noch nicht installiert. Bitte zuerst installieren."
                eintrag["laeuft"] = bool(app) and self.prozesse.laeuft(teil_id)
            teile.append(eintrag)
        return {"kennung": kennung, "erstellt": inhalt.get("erstellt"), "rechner": inhalt.get("rechner"),
                "groesse": inhalt["groesse"], "teile": teile}

    def sicherung_wiederherstellen(self, kennung, auswahl):
        eintrag = self.hochgeladen.get(str(kennung or ""))
        if not eintrag:
            raise ValueError("Die hochgeladene Sicherung ist nicht mehr da. Bitte noch einmal hochladen.")
        if not isinstance(auswahl, list):
            raise ValueError("Ungültige Auswahl.")
        with self.sperre:
            ergebnis = sicherung.wiederherstellen(self, eintrag[0], [str(t) for t in auswahl],
                                                  self.sicherungen_ordner)
        self.hochgeladen.pop(kennung, None)
        try:
            os.unlink(eintrag[0])
        except OSError:
            pass
        self.port = int(self.konfig.zentrale.get("port", self.port))
        return ergebnis

    def mitstarten(self):
        for app in self.konfig.alle_apps():
            if app["art"] == "server" and self.konfig.app_werte(app["id"]).get("mitstarten"):
                try:
                    self.starten(app["id"])
                    print(f"  ✓ {app['name']} gestartet")
                except (ValueError, LookupError) as fehler:
                    print(f"  ✗ {app['name']}: {fehler}")

    def statische_datei(self, app_id, pfad):
        """Pfad einer Datei einer statischen App, oder None."""
        try:
            app = self.app(app_id)
        except LookupError:
            return None
        if app["art"] != "statisch":
            return None
        ordner = self.ordner(app)
        if not ordner:
            return None
        return _sicher_im_ordner(ordner, pfad)


def _sicher_im_ordner(ordner, pfad):
    ordner = os.path.realpath(ordner)
    ziel = os.path.realpath(os.path.join(ordner, *[t for t in pfad.split("/") if t]))
    basis, kandidat = os.path.normcase(ordner), os.path.normcase(ziel)
    if kandidat != basis and not kandidat.startswith(basis.rstrip(os.sep) + os.sep):
        return None
    if os.path.isdir(ziel):
        ziel = os.path.join(ziel, "index.html")
    return ziel if os.path.isfile(ziel) else None


# ---------- Gepackte Dateien für HTML-Ordner-Apps ----------

PACKBARE_TYPEN = ("application/javascript", "application/json", "image/svg+xml",
                  "application/xml", "application/xhtml+xml", "application/wasm")
PACKEN_AB = 1024            # kleinere Dateien gehen ungepackt
GEPACKT_HOECHSTENS = 128 * 1024 * 1024  # so viel gepackter Inhalt bleibt im Speicher
_gepackt_speicher = {}      # pfad -> (etag, bytes)
_gepackt_sperre = threading.Lock()


def _nimmt_gzip(kopf):
    """Versteht der Browser gzip? (Accept-Encoding, q=0 heißt nein.)"""
    for teil in (kopf or "").lower().split(","):
        name, *werte = [t.strip() for t in teil.split(";")]
        if name == "gzip":
            for wert in werte:
                if wert.startswith("q="):
                    try:
                        return float(wert[2:]) > 0
                    except ValueError:
                        return False
            return True
    return False


def _unveraendert(kopf, etag, geaendert):
    """Hat das Gerät diese Fassung schon? (Antwort 304.)

    Der Server antwortet mit HTTP/1.0. Chrome und Edge fragen dann nur mit
    If-Modified-Since nach, Safari und Firefox auch mit If-None-Match.
    """
    angefragt = kopf.get("If-None-Match")
    if angefragt:
        return etag in [t.strip().removeprefix("W/") for t in angefragt.split(",")]
    seit = kopf.get("If-Modified-Since")
    if not seit:
        return False
    try:
        seit = email.utils.parsedate_to_datetime(seit).timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        return False
    return int(geaendert) <= seit


def _gepackt(pfad, etag):
    """Gepackter Inhalt einer Datei. Wird je Fassung nur einmal gepackt.

    Kommen zu Stundenbeginn viele Geräte gleichzeitig, packt nur eins, die
    anderen warten kurz und bekommen dasselbe Ergebnis.
    """
    with _gepackt_sperre:
        gemerkt = _gepackt_speicher.get(pfad)
        if gemerkt and gemerkt[0] == etag:
            return gemerkt[1]
        with open(pfad, "rb") as d:
            daten = gzip.compress(d.read(), compresslevel=6, mtime=0)
        _gepackt_speicher[pfad] = (etag, daten)
        while sum(len(v[1]) for v in _gepackt_speicher.values()) > GEPACKT_HOECHSTENS \
                and len(_gepackt_speicher) > 1:
            _gepackt_speicher.pop(next(k for k in _gepackt_speicher if k != pfad))
        return daten


# ---------- HTTP ----------

AKTIONEN = {
    "starten": "starten", "stoppen": "stoppen", "neustarten": "neustarten",
    "aktualisieren": "aktualisieren", "installieren": "installieren",
}


# Was eine Lehrkraft (Rolle „lehrkraft“) in der Verwaltung darf. Alles andere
# nur ein Admin. Geprüft wird bei jeder Anfrage, nicht nur in der Oberfläche.
LEHRKRAFT_DARF = {
    "GET": (r"/api/verwaltung", r"/api/zustand", r"/api/ich", r"/api/apps/[a-z0-9-]+/passwort",
            r"/api/klassen-sicherung", r"/api/klassen/[0-9a-f]+/loeschen-vorschau"),
    "POST": (r"/api/abmelden", r"/api/ich", r"/api/ich/passwort", r"/api/alle-zeigen",
             r"/api/apps/[a-z0-9-]+/starten", r"/api/profile", r"/api/profile/[a-z0-9-]+/(anwenden|entfernen)",
             r"/api/demo/zurueck", r"/api/klassen", r"/api/klassen/[0-9a-f]+/[a-z-]+", r"/api/klassen/[0-9a-f]+/kinder/[0-9a-f]+/[a-z-]+"),
}
# Solange ein Startpasswort gilt, nur das eigene Passwort ändern oder abmelden
MUSS_AENDERN_DARF = {("GET", "/api/ich"), ("POST", "/api/ich/passwort"), ("POST", "/api/abmelden")}
# Die Demo-Lehrkraft (Test-Modus) hat kein echtes Konto und nur ihre Demo-Klasse
DEMO_DARF_NICHT = {("POST", "/api/ich"), ("POST", "/api/ich/passwort"), ("POST", "/api/klassen")}


def darf(konto, methode, pfad):
    """None, wenn das Konto die Anfrage stellen darf, sonst der Grund."""
    if konto.get("muss_aendern") and (methode, pfad) not in MUSS_AENDERN_DARF:
        return "Bitte zuerst ein eigenes Passwort festlegen."
    if konto.get("demo") and (methode, pfad) in DEMO_DARF_NICHT:
        return "Das geht im Test-Modus nicht."
    if konto["rolle"] == ADMIN:
        return None
    if any(re.fullmatch(muster, pfad) for muster in LEHRKRAFT_DARF.get(methode, ())):
        return None
    return "Das darf nur ein Admin der Zentrale."


class Anfrage(http.server.BaseHTTPRequestHandler):
    zentrale = None  # wird in erstellen() gesetzt
    server_version = "Schulapp-Zentrale"
    sys_version = ""

    def log_message(self, format, *args):  # noqa: A002 – Name aus der Basisklasse
        pass

    # ---- Antworten ----

    def senden(self, status, inhalt, typ="application/json; charset=utf-8", kopf=None):
        if isinstance(inhalt, (dict, list)):
            inhalt = json.dumps(inhalt, ensure_ascii=False).encode("utf-8")
        elif isinstance(inhalt, str):
            inhalt = inhalt.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(inhalt)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, wert in (kopf or {}).items():
            self.send_header(name, wert)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(inhalt)

    def fehler(self, status, text):
        self.senden(status, {"fehler": text})

    def datei(self, pfad, rahmen=True):
        if not pfad or not os.path.isfile(pfad):
            return self.fehler(404, "Nicht gefunden.")
        typ = mimetypes.guess_type(pfad)[0] or "application/octet-stream"
        if typ.startswith("text/") or typ in ("application/json", "image/svg+xml"):
            typ += "; charset=utf-8"
        with open(pfad, "rb") as d:
            inhalt = d.read()
        kopf = {"X-Frame-Options": "DENY"} if rahmen else {}
        self.senden(200, inhalt, typ, kopf)

    def app_datei(self, pfad):
        """Datei einer HTML-Ordner-App, mit Zwischenspeicher im Browser.

        Die Geräte dürfen die Datei behalten und fragen bei jedem Öffnen nur
        kurz nach, ob sie noch stimmt (ETag, Antwort 304 ohne Inhalt). Große
        Textdateien gehen gepackt (gzip) über das WLAN.
        """
        if not pfad or not os.path.isfile(pfad):
            return self.fehler(404, "Nicht gefunden.")
        info = os.stat(pfad)
        etag = f'"{info.st_size:x}-{info.st_mtime_ns:x}"'
        typ = mimetypes.guess_type(pfad)[0] or "application/octet-stream"
        packbar = typ.startswith("text/") or typ in PACKBARE_TYPEN
        if typ.startswith("text/") or typ in ("application/json", "image/svg+xml"):
            typ += "; charset=utf-8"
        kopf = {"ETag": etag, "Last-Modified": email.utils.formatdate(info.st_mtime, usegmt=True),
                "Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer"}
        if packbar:
            kopf["Vary"] = "Accept-Encoding"
        if _unveraendert(self.headers, etag, info.st_mtime):
            self.send_response(304)
            for name, wert in kopf.items():
                self.send_header(name, wert)
            self.end_headers()
            return
        gepackt = None
        if packbar and info.st_size >= PACKEN_AB and _nimmt_gzip(self.headers.get("Accept-Encoding")):
            gepackt = _gepackt(pfad, etag)
        self.send_response(200)
        self.send_header("Content-Type", typ)
        if gepackt is not None:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(gepackt) if gepackt is not None else info.st_size))
        for name, wert in kopf.items():
            self.send_header(name, wert)
        self.end_headers()
        if self.command == "HEAD":
            return
        if gepackt is not None:
            self.wfile.write(gepackt)
        else:
            with open(pfad, "rb") as d:
                shutil.copyfileobj(d, self.wfile, 256 * 1024)

    def umleiten(self, ziel, kopf=None):
        self.send_response(303)
        self.send_header("Location", ziel)
        for name, wert in (kopf or {}).items():
            self.send_header(name, wert)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- Wer fragt? ----

    @property
    def lokal(self):
        return ist_lokal(self.client_address[0])

    @property
    def host(self):
        host = (self.headers.get("Host") or "").strip()
        if host.startswith("["):
            host = host.split("]")[0] + "]"
        else:
            host = host.split(":")[0]
        if not re.match(r"^[\w.\-\[\]:]+$", host):
            return lan_adresse()
        return host

    def sitzung(self, name=COOKIE):
        roh = self.headers.get("Cookie")
        if not roh:
            return None
        try:
            keks = cookies.SimpleCookie(roh)
        except cookies.CookieError:
            return None
        return keks[name].value if name in keks else None

    def verwaltung_erlaubt(self):
        return self.lokal or self.zentrale.konfig.zentrale.get("verwaltung_im_netz", False)

    def ich(self):
        """Das angemeldete Konto, oder None."""
        if not self.verwaltung_erlaubt():
            return None
        return self.zentrale.konto.gueltig(self.sitzung())

    def angemeldet(self):
        return self.ich() is not None

    def ist_admin(self):
        konto = self.ich()
        return bool(konto and konto["rolle"] == ADMIN and not konto.get("muss_aendern"))

    def verboten(self, methode, pfad):
        """Antwortet 401/403 und gibt True zurück, wenn das Konto das nicht darf."""
        konto = self.ich()
        if not konto:
            self.fehler(401, "Bitte anmelden.")
            return True
        grund = darf(konto, methode, pfad)
        if grund:
            self.fehler(403, grund)
            return True
        return False

    def koerper(self):
        laenge = int(self.headers.get("Content-Length") or 0)
        if laenge > MAX_KOERPER:
            raise ValueError("Anfrage zu groß.")
        roh = self.rfile.read(laenge) if laenge else b"{}"
        daten = json.loads(roh.decode("utf-8") or "{}")
        if not isinstance(daten, dict):
            raise ValueError("Ungültige Anfrage.")
        return daten

    def schueler_post(self, pfad):
        """Anmelden und Abmelden der Kinder, von jedem Gerät im Schulnetz."""
        z = self.zentrale
        try:
            daten = self.koerper()
        except ValueError:
            return self.fehler(400, "Ungültige Anfrage.")
        keks = self.kind_keks
        try:
            if pfad == "/api/schueler/anmelden":
                token = z.kinder.anmelden(daten.get("klasse"), daten.get("kind"), daten.get("code"), self.client_address[0])
                return self.senden(200, {"ok": True}, kopf=keks(token, 43200))
            if pfad == "/api/schueler/karte":
                token, klasse = z.kinder.mit_karte(daten.get("karte"), self.client_address[0])
                return self.senden(200, {"klasse": klasse["code"]}, kopf=keks(token, 43200))
            if pfad == "/api/schueler/abmelden":
                z.kinder.abmelden(self.sitzung(KIND_COOKIE))
                return self.senden(200, {"ok": True}, kopf=keks("", 0))
        except PermissionError as fehler:
            return self.fehler(429, str(fehler))
        except (ValueError, LookupError) as fehler:
            return self.fehler(400, str(fehler))
        return self.fehler(404, "Unbekannte Adresse.")

    @staticmethod
    def kind_keks(token, dauer=43200):
        return {"Set-Cookie": f"{KIND_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={dauer}"}

    def demo_post(self, aktion, daten, ich):
        """Test-Modus. Außer „zurueck“ alles nur für Admins (siehe darf())."""
        demo = self.zentrale.demo
        if aktion == "zurueck":
            return self.senden(200, {"ok": True}, kopf=self.keks_setzen(self.zentrale.konto.zurueck(self.sitzung())))
        if aktion == "lehrkraft":
            return self.senden(200, {"ok": True}, kopf=self.keks_setzen(demo.als_lehrkraft(ich, self.sitzung())))
        if aktion == "kind":
            token, code = demo.als_kind(daten.get("kind"))
            return self.senden(200, {"klasse": code}, kopf=self.kind_keks(token))
        {"einschalten": demo.einschalten, "zuruecksetzen": demo.zuruecksetzen,
         "ausschalten": demo.ausschalten}[aktion]()
        return self.senden(200, {"ok": True})

    def keks_setzen(self, token):
        return {"Set-Cookie": f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200"}

    # ---- GET ----

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        pfad = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        z = self.zentrale
        if pfad in ("/", "/index.html"):
            return self.datei(os.path.join(z.web, "index.html"))
        if pfad == "/api/startseite":
            abfrage = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            try:
                return self.senden(200, z.startseite(self.host, (abfrage.get("klasse") or [""])[0],
                                                     self.client_address[0], self.sitzung(KIND_COOKIE)))
            except PermissionError as fehler:
                return self.fehler(429, str(fehler))
        if pfad in ("/verwaltung", "/verwaltung/"):
            if not self.verwaltung_erlaubt():
                return self.datei(os.path.join(z.web, "nur-am-lehrer-pc.html"))
            if not z.konto.eingerichtet:
                seite = "einrichten.html" if self.lokal else "nur-am-lehrer-pc.html"
                return self.datei(os.path.join(z.web, seite))
            konto = self.ich()
            if not konto:
                return self.datei(os.path.join(z.web, "anmelden.html"))
            if konto.get("muss_aendern"):
                return self.datei(os.path.join(z.web, "passwort-aendern.html"))
            return self.datei(os.path.join(z.web, "verwaltung.html"))
        m = re.match(r"^/apps/([a-z0-9-]+)(/.*)?$", pfad)
        if m:
            if not m.group(2):
                return self.umleiten(f"/apps/{m.group(1)}/")
            return self.app_datei(z.statische_datei(m.group(1), m.group(2)))
        m = re.match(r"^/(start|lehrkraft)/([a-z0-9-]+)$", pfad)
        if m:
            return self.app_oeffnen(*m.groups())
        if pfad == "/api/anmelde-info":
            return self.senden(200, {"umzug": z.konto.umzug_hinweis} if self.verwaltung_erlaubt() else {})
        if pfad.startswith("/api/"):
            if self.verboten("GET", pfad):
                return None
            return self.api_get(pfad)
        if re.match(r"^/(css|js|bilder)/[\w.\-/]+$", pfad) or pfad == "/favicon.svg":
            return self.datei(_sicher_im_ordner(z.web, pfad))
        return self.fehler(404, "Nicht gefunden.")

    def app_oeffnen(self, wer, app_id):
        """Eine App angemeldet öffnen (Kachel bzw. Knopf in der Verwaltung)."""
        z = self.zentrale
        try:
            if wer == "lehrkraft":
                konto = self.ich()
                if not konto or konto.get("muss_aendern"):
                    return self.umleiten("/verwaltung")
                ziel = z.lehrkraft_ziel(app_id, konto, self.host)
            else:
                abfrage = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                ziel = z.schueler_ziel(app_id, self.host, (abfrage.get("klasse") or [""])[0],
                                       self.client_address[0], self.sitzung(KIND_COOKIE))
        except LookupError:
            return self.fehler(404, "Diese App gibt es nicht.")
        except PermissionError as fehler:
            return self.fehler(429, str(fehler))
        # Der Schlüssel steht hinter # und gilt nur einmal; trotzdem nicht zwischenspeichern
        return self.umleiten(ziel or "/", {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    def api_get(self, pfad):
        z = self.zentrale
        try:
            if pfad == "/api/verwaltung":
                return self.senden(200, z.uebersicht(self.host, self.ich()))
            if pfad == "/api/ich":
                return self.senden(200, oeffentlich(self.ich()))
            if pfad == "/api/konten":
                return self.senden(200, {"konten": z.konto.uebersicht(), "ich": self.ich()["id"]})
            if pfad == "/api/zustand":
                return self.senden(200, z.geraet_zustand())
            if pfad == "/api/systemupdate":
                return self.senden(200, z.systemupdate_zustand())
            if pfad in ("/api/wlan", "/api/wlan/suchen"):
                return self.senden(200, z.wlan_stand(self.connection.getsockname()[0], pfad.endswith("suchen")))
            if pfad == "/api/sicherung/teile":
                return self.senden(200, z.sicherung_teile())
            if pfad == "/api/sicherung/herunterladen":
                return self.sicherung_senden()
            if pfad == "/api/klassen-sicherung":
                return self.klassen_sicherung_senden()
            m = re.match(r"^/api/klassen/([0-9a-f]+)/loeschen-vorschau$", pfad)
            if m:
                return self.senden(200, klassensicherung.uebersicht(z, self.ich(), m.group(1)))
            m = re.match(r"^/api/apps/([a-z0-9-]+)/(einstellungen|protokoll|protokoll-offen|passwort|pin)$", pfad)
            if m:
                if m.group(2) in ("protokoll", "protokoll-offen"):
                    z.app(m.group(1))
                    offen = m.group(2) == "protokoll-offen"
                    text = z.prozesse.log_ende(m.group(1), 200, offen=offen)
                    verdeckt = not offen and VERDECKT in text
                    return self.senden(200, {"text": text, "verdeckt": verdeckt})
                if m.group(2) == "pin":
                    return self.senden(200, z.pin_info(m.group(1)))
                if m.group(2) == "passwort":
                    if not self.ist_admin() and not z.konfig.app_werte(m.group(1)).get("passwort_fuer_lehrkraefte"):
                        return self.fehler(403, "Dieses Passwort sieht nur ein Admin der Zentrale.")
                    return self.senden(200, {"passwort": z.app_passwort(m.group(1))})
                return self.senden(200, z.einstellungen_lesen(m.group(1)))
        except PermissionError as fehler:
            return self.fehler(403, str(fehler))
        except LookupError as fehler:
            return self.fehler(404, str(fehler))
        except ValueError as fehler:
            return self.fehler(400, str(fehler))
        return self.fehler(404, "Nicht gefunden.")

    def klassen_sicherung_senden(self):
        """Sicherung einer oder mehrerer Klassen als Download."""
        abfrage = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        klassen_ids = [k for k in ",".join(abfrage.get("klassen", [])).split(",") if k]
        pfad, name = self.zentrale.klassen_sicherung_erstellen(self.ich(), klassen_ids)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(os.path.getsize(pfad)))
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                with open(pfad, "rb") as datei:
                    shutil.copyfileobj(datei, self.wfile, 1024 * 1024)
        finally:
            os.unlink(pfad)

    def sicherung_senden(self):
        """Die Sicherung als Download, Stück für Stück (mit PDFs kann sie groß sein)."""
        abfrage = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        auswahl = [t for t in ",".join(abfrage.get("teile", [])).split(",") if t]
        gross = [t for t in ",".join(abfrage.get("gross", [])).split(",") if t]
        pfad = self.zentrale.sicherung_erstellen(auswahl, gross)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(os.path.getsize(pfad)))
            self.send_header("Content-Disposition", f'attachment; filename="{sicherung.dateiname()}"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                with open(pfad, "rb") as datei:
                    shutil.copyfileobj(datei, self.wfile, 1024 * 1024)
        finally:
            os.unlink(pfad)

    # ---- POST ----

    def do_POST(self):
        pfad = urllib.parse.urlsplit(self.path).path
        z = self.zentrale
        if self.headers.get(KOPF) != "1":
            return self.fehler(403, "Anfrage abgelehnt.")
        if pfad.startswith("/api/schueler/"):
            return self.schueler_post(pfad)
        if not self.verwaltung_erlaubt():
            return self.fehler(403, "Die Verwaltung geht nur am Lehrer-PC.")
        if pfad == "/api/sicherung/hochladen":
            return self.sicherung_annehmen()
        if pfad == "/api/klassen-sicherung/hochladen":
            return self.sicherung_annehmen(klassen=True)
        if pfad == "/api/zip/hochladen":
            return self.sicherung_annehmen(zip_app=True)
        try:
            daten = self.koerper()
        except ValueError:
            return self.fehler(400, "Ungültige Anfrage.")
        try:
            if pfad == "/api/einrichten":
                if z.konto.eingerichtet or not self.lokal:
                    return self.fehler(403, "Die Zentrale ist schon eingerichtet.")
                konto_id = z.konto.einrichten(daten.get("name"), daten.get("benutzername"), daten.get("passwort", ""))
                return self.senden(200, {"ok": True}, kopf=self.keks_setzen(z.konto.sitzung_neu(konto_id)))
            if pfad == "/api/anmelden":
                token = z.konto.anmelden(daten.get("passwort", ""), self.client_address[0], daten.get("benutzername"))
                return self.senden(200, {"ok": True}, kopf=self.keks_setzen(token))
            if self.verboten("POST", pfad):
                return None
            ich = self.ich()
            if pfad == "/api/ich":
                z.konto.eigener_name(ich["id"], daten.get("name"))
                return self.senden(200, {"ok": True})
            if pfad == "/api/ich/passwort":
                z.konto.eigenes_passwort(ich["id"], daten.get("neues", ""), daten.get("altes"), token=self.sitzung())
                return self.senden(200, {"ok": True})
            if pfad == "/api/konten":
                konto_id, start = z.konto.anlegen(daten.get("name"), daten.get("benutzername"),
                                                  daten.get("rolle") or "lehrkraft")
                return self.senden(200, {"id": konto_id, "startpasswort": start})
            m = re.match(r"^/api/konten/([0-9a-f]+)/(bearbeiten|zuruecksetzen|entfernen)$", pfad)
            if m:
                konto_id, aktion = m.groups()
                if aktion == "zuruecksetzen":
                    return self.senden(200, {"startpasswort": z.konto.zuruecksetzen(konto_id)})
                if aktion == "entfernen":
                    z.konto.entfernen(konto_id, ich["id"])
                    z.klassen.konto_entfernt(konto_id, ich["id"])
                    return self.senden(200, {"ok": True, "hinweise": klassensicherung.konto_uebergeben(z, konto_id, ich["id"])})
                felder = {k: daten[k] for k in ("name", "benutzername", "rolle", "gesperrt") if k in daten}
                return self.senden(200, z.konto.bearbeiten(konto_id, ich["id"], **felder))
            if pfad == "/api/abmelden":
                z.konto.abmelden(self.sitzung())
                return self.senden(200, {"ok": True}, kopf={"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0"})
            m = re.match(r"^/api/demo/(einschalten|zuruecksetzen|ausschalten|kind|lehrkraft|zurueck)$", pfad)
            if m:
                return self.demo_post(m.group(1), daten, ich)
            if pfad == "/api/zentrale":
                z.zentrale_speichern(daten)
                return self.senden(200, {"ok": True})
            if pfad == "/api/alle-stoppen":
                return self.senden(200, {"gestoppt": z.alle_stoppen()})
            if pfad == "/api/uebernommen-ok":
                z.prozesse.uebernommen = []
                return self.senden(200, {"ok": True})
            if pfad == "/api/beenden":
                return self.senden(200, {"gestoppt": z.beenden()})
            m = re.match(r"^/api/system/(herunterfahren|neustarten)$", pfad)
            if m:
                return self.senden(200, {"gestoppt": z.system_ausschalten(m.group(1))})
            m = re.match(r"^/api/systemupdate/(pruefen|installieren)$", pfad)
            if m:
                z.systemupdate_starten(m.group(1))
                return self.senden(200, {"ok": True})
            if pfad == "/api/wlan/verbinden":
                z.wlan_bereit().verbinden(daten)
                return self.senden(200, {"ok": True})
            if pfad == "/api/wlan/entfernen":
                z.wlan_bereit().entfernen(daten.get("uuid"))
                return self.senden(200, {"ok": True})
            if pfad == "/api/zentrale-aktualisieren":
                z.zentrale_aktualisieren()
                return self.senden(200, {"ok": True})
            if pfad == "/api/alle-aktualisieren":
                return self.senden(200, {"gestartet": z.alle_aktualisieren()})
            if pfad == "/api/versionen":
                z.versionen_pruefen()
                return self.senden(200, {"ok": True, "pruefung": dict(z.pruefung)})
            if pfad == "/api/sicherung/wiederherstellen":
                return self.senden(200, z.sicherung_wiederherstellen(daten.get("kennung"), daten.get("teile")))
            klassen_id = str(daten.get("klasse") or "") or None
            if pfad in ("/api/alle-zeigen",) or re.match(r"^/api/profile/[a-z0-9-]+/anwenden$", pfad):
                # Ohne Klasse gilt es für die ganze Startseite: das darf eine Lehrkraft nur, solange es keine Klassen gibt
                if not klassen_id and not self.ist_admin() and (z.klassen.liste or ich.get("demo")):
                    return self.fehler(403, "Bitte eine Klasse wählen.")
            if pfad == "/api/profile":
                if daten.get("id"):
                    besitzer = z.profil_fuer(str(daten["id"]), ich).get("besitzer")
                else:
                    besitzer = ich["id"]
                return self.senden(200, {"id": z.konfig.profil_speichern(daten, besitzer)})
            if pfad == "/api/alle-zeigen":
                z.alle_zeigen(ich, klassen_id)
                return self.senden(200, {"ok": True})
            m = re.match(r"^/api/profile/([a-z0-9-]+)/(anwenden|entfernen)$", pfad)
            if m:
                if m.group(2) == "anwenden":
                    return self.senden(200, z.profil_anwenden(m.group(1), ich, klassen_id))
                z.profil_fuer(m.group(1), ich)
                z.konfig.profil_entfernen(m.group(1))
                return self.senden(200, {"ok": True})
            if pfad == "/api/klassen-sicherung/einspielen":
                return self.senden(200, z.klassen_einspielen(ich, daten.get("kennung"), daten.get("klassen")))
            if pfad == "/api/klassen":
                klasse = z.klassen.anlegen(ich, daten.get("name"))
                return self.senden(200, {"id": klasse["id"], "code": klasse["code"]})
            m = re.match(r"^/api/klassen/([0-9a-f]+)/kinder/([0-9a-f]+)/(code|umbenennen|entfernen)$", pfad)
            if m:
                klassen_id, kind_id, aktion = m.groups()
                if aktion == "code":
                    return self.senden(200, {"karten": z.kinder.neuer_code(ich, klassen_id, [kind_id])})
                if aktion == "umbenennen":
                    z.kinder.umbenennen(ich, klassen_id, kind_id, daten.get("name"))
                else:
                    z.kinder.entfernen(ich, klassen_id, kind_id)
                return self.senden(200, {"ok": True})
            m = re.match(r"^/api/klassen/([0-9a-f]+)/(kinder|kinder-codes|kinder-abmelden)$", pfad)
            if m:
                klassen_id, aktion = m.groups()
                if aktion == "kinder":
                    return self.senden(200, {"karten": z.kinder.hinzufuegen(ich, klassen_id, daten.get("namen"))})
                if aktion == "kinder-codes":
                    return self.senden(200, {"karten": z.kinder.neuer_code(ich, klassen_id)})
                abgemeldet = z.kinder.alle_abmelden(ich, klassen_id)
                z.apps_abmelden(klassen_id)
                return self.senden(200, {"abgemeldet": abgemeldet})
            m = re.match(r"^/api/klassen/([0-9a-f]+)/(umbenennen|apps|code|lehrkraefte|entfernen)$", pfad)
            if m:
                klassen_id, aktion = m.groups()
                if aktion == "umbenennen":
                    z.klassen.umbenennen(ich, klassen_id, daten.get("name"))
                elif aktion == "apps":
                    z.klassen.apps_setzen(ich, klassen_id, daten.get("apps"))
                elif aktion == "code":
                    return self.senden(200, {"code": z.klassen.code_neu(ich, klassen_id)})
                elif aktion == "lehrkraefte":
                    z.klassen.lehrkraefte_setzen(ich, klassen_id, daten.get("zugriff"), daten.get("haupt"))
                else:
                    klassensicherung.loeschen(z, ich, klassen_id)
                return self.senden(200, {"ok": True})
            if pfad == "/api/github-pruefen":
                return self.senden(200, z.github_pruefen(daten.get("repo")))
            if pfad == "/api/eigene-apps":
                return self.senden(200, {"id": z.eigene_app_speichern(daten)})
            m = re.match(r"^/api/apps/([a-z0-9-]+)/([a-z]+)$", pfad)
            if m:
                app_id, aktion = m.groups()
                if aktion in AKTIONEN:
                    getattr(z, AKTIONEN[aktion])(app_id)
                elif aktion == "einstellungen":
                    z.einstellungen_speichern(app_id, daten)
                elif aktion == "entfernen":
                    z.eigene_app_entfernen(app_id)
                elif aktion == "anmeldung":
                    z.anmeldung_setzen(app_id, daten)
                elif aktion == "pin":
                    return self.senden(200, z.pin_setzen(app_id, daten))
                elif aktion == "zip":
                    return self.senden(200, z.zip_ersetzen(app_id, daten.get("kennung")))
                else:
                    return self.fehler(404, "Unbekannte Aktion.")
                return self.senden(200, {"ok": True})
        except PermissionError as fehler:
            return self.fehler(403, str(fehler))
        except LookupError as fehler:
            return self.fehler(404, str(fehler))
        except ValueError as fehler:
            return self.fehler(400, str(fehler))
        return self.fehler(404, "Nicht gefunden.")


    def sicherung_annehmen(self, zip_app=False, klassen=False):
        """Hochgeladene Sicherung oder ZIP-Datei einer HTML-App: Der Körper ist die ZIP-Datei selbst."""
        try:
            laenge = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.fehler(400, "Ungültige Anfrage.")
        if self.verboten("POST", urllib.parse.urlsplit(self.path).path):
            self.close_connection = True
            return None
        try:
            if klassen:
                return self.senden(200, self.zentrale.klassen_sicherung_hochladen(self.rfile, laenge))
            if zip_app:
                name = urllib.parse.unquote(self.headers.get("X-Dateiname") or "")
                return self.senden(200, self.zentrale.zip_hochladen(self.rfile, laenge, name))
            return self.senden(200, self.zentrale.sicherung_hochladen(self.rfile, laenge))
        except ValueError as fehler:
            self.close_connection = True
            return self.fehler(400, str(fehler))


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # Unter Windows hieße SO_REUSEADDR: Ein zweites Programm darf denselben Port
    # belegen. Dann liefe die Zentrale doppelt, ohne Fehlermeldung.
    allow_reuse_address = os.name != "nt"


def erstellen(zentrale, port, host="0.0.0.0"):
    handler = type("ZentraleAnfrage", (Anfrage,), {"zentrale": zentrale})
    return Server((host, port), handler)
