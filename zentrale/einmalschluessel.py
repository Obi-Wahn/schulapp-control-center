"""Einmal-Schlüssel: Lehrkräfte und Kinder kommen angemeldet in den Apps an.

Eine App, die das kann, steht im Katalog mit „zentrale_anmeldung“ oder nennt ihre Angaben
selbst, und ein Admin hat es erlaubt (freigabe.py). Die Zentrale gibt ihr
beim Start ein eigenes Geheimnis mit (Umgebungsvariable). Öffnet jemand die App aus der
Zentrale, hängt die Zentrale einen Schlüssel an die Adresse (hinter #, damit er in keinem
Protokoll landet):

    base64url(JSON) "." base64url(HMAC-SHA256(Geheimnis, base64url(JSON)))

Der Inhalt sagt, wer kommt (Rolle, Konto oder Kind, Name) und für welche Klassen. Der
Schlüssel gilt 60 Sekunden und nur einmal (Zufallsnummer „n“).

Das Hauptgeheimnis liegt in einer eigenen Datei neben den Einstellungen der Zentrale, nicht in
der Sicherung. Jede App bekommt ein daraus abgeleitetes Geheimnis: Wer eine App ausliest,
kann damit keine Schlüssel für eine andere bauen. Auf einem neuen Gerät entsteht ein neues
Geheimnis; die Apps bekommen es beim nächsten Start.
"""

import base64
import hashlib
import hmac
import http.client
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request

from . import dateien

DATEI = "zentrale-geheimnis"
GUELTIG = 60          # Sekunden
VERSION = 1
INFO_PRUEFEN = 20     # Sekunden, so lange gilt eine Antwort von /api/info
LISTEN_WARTEN = 2     # Sekunden, so lange wartet die Lehrkraft höchstens auf die Klassenlisten


class Einmalschluessel:
    def __init__(self, ordner):
        self.pfad = os.path.join(ordner, DATEI)
        self.sperre = threading.Lock()
        self._geheim = None
        self._faehig = {}   # App-ID -> (Zeitpunkt, Port, Antwort von /api/info oder {})
        self._fragt = set()  # App-IDs, die gerade im Hintergrund gefragt werden

    def hauptgeheimnis(self):
        with self.sperre:
            if self._geheim:
                return self._geheim
            text = (dateien.lesen(self.pfad) or "").strip()
            if len(text) < 40:
                text = secrets.token_urlsafe(48)
                dateien.sicher_schreiben(self.pfad, text + "\n")
                try:
                    os.chmod(self.pfad, 0o600)
                except OSError:
                    pass
            self._geheim = text
            return text

    def geheimnis(self, app_id):
        """Das Geheimnis einer App (aus dem Hauptgeheimnis abgeleitet)."""
        return hmac.new(self.hauptgeheimnis().encode(), ("app:" + app_id).encode(), hashlib.sha256).hexdigest()

    def bilden(self, app, rolle, kennung="", name="", klassen=(), kinder=None, **mehr):
        """Ein Schlüssel für die App. klassen: [{id, name}, …].

        kinder: die Namensliste der Klasse ([{id, name}, …]), nur für Apps mit „namensliste“.
        mehr: weitere Felder, z. B. „hash“ beim Einspielen einer Klasse oder „an“ bei der
        Übergabe eines Kontos."""
        anmeldung = app["zentrale_anmeldung"]
        inhalt = {"v": VERSION, "app": anmeldung["app"], "rolle": rolle, "id": kennung, "name": name,
                  "klassen": [{"id": k["id"], "name": k["name"]} for k in klassen],
                  "exp": int(time.time()) + GUELTIG, "n": secrets.token_urlsafe(12)}
        if kinder is not None:
            inhalt["kinder"] = [{"id": k["id"], "name": k["name"]} for k in kinder]
        for feld, wert in mehr.items():
            if feld not in inhalt:
                inhalt[feld] = wert
        teil = _b64(json.dumps(inhalt, ensure_ascii=False, separators=(",", ":")).encode())
        sig = hmac.new(self.geheimnis(app["id"]).encode(), teil.encode(), hashlib.sha256).digest()
        return teil + "." + _b64(sig)

    # ---------- Kann die laufende App das? ----------

    def info(self, app, port, warten=True):
        """Was die laufende App unter /api/info sagt ({}: nichts). Die Antwort gilt eine Weile.

        warten=False: nie auf die App warten. Ist nichts bekannt, fragt die Zentrale im
        Hintergrund, die Antwort gibt es beim nächsten Mal."""
        jetzt = time.time()
        with self.sperre:
            alt = self._faehig.get(app["id"])
            if alt and alt[1] == port:
                if jetzt - alt[0] < INFO_PRUEFEN:
                    return alt[2]
            else:
                alt = None
            if not warten:
                if app["id"] not in self._fragt:
                    self._fragt.add(app["id"])
                    threading.Thread(target=self._info_holen, args=(app["id"], port), daemon=True).start()
                return alt[2] if alt else {}
        return self._info_holen(app["id"], port)

    def _info_holen(self, app_id, port):
        info = {}
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info", timeout=1.5) as antwort:
                gelesen = json.loads(antwort.read(4096).decode("utf-8"))
            if isinstance(gelesen, dict):
                info = gelesen
        except (OSError, ValueError, http.client.HTTPException):
            pass
        with self.sperre:
            self._faehig[app_id] = (time.time(), port, info)
            self._fragt.discard(app_id)
        return info

    def faehig(self, app, port):
        """True, wenn die laufende App Schlüssel annimmt (neue Fassung, mit Geheimnis gestartet)."""
        if not app.get("zentrale_anmeldung") or not port:
            return False
        info = self.info(app, port)
        try:
            return int(info.get("zentrale") or 0) >= VERSION and info.get("zentraleAktiv") is True
        except (ValueError, TypeError):
            return False

    def vergessen(self, app_id):
        """Nach Start/Stopp neu fragen."""
        with self.sperre:
            self._faehig.pop(app_id, None)

    def abmelden(self, app, port, klassen):
        """„Alle abmelden“ an die App weitergeben (im Hintergrund, Fehler egal)."""
        schluessel = self.bilden(app, "abmelden", klassen=klassen)
        pfad = app["zentrale_anmeldung"].get("abmelden", "/api/zentrale/abmelden")
        threading.Thread(target=_senden, args=(port, pfad, schluessel), daemon=True).start()

    def listen_schicken(self, app, port, listen):
        """Klassenlisten vorab an die App, je Klasse ein Schlüssel: [(Klasse, Kinder), …].

        Kommt in LISTEN_WARTEN Sekunden keine Antwort, geht es ohne weiter. Fehler sind egal: Die
        Liste kommt dann wie bisher mit dem ersten Kind."""
        pfad = app["zentrale_anmeldung"]["namensliste_vorab"]
        ende = time.monotonic() + LISTEN_WARTEN

        def senden():
            for klasse, kinder in listen:
                rest = ende - time.monotonic()
                if rest <= 0 or not _senden(port, pfad, self.bilden(app, "klassenliste", klassen=[klasse], kinder=kinder), rest):
                    return

        faden = threading.Thread(target=senden, daemon=True)
        faden.start()
        faden.join(LISTEN_WARTEN)


def _senden(port, pfad, schluessel, warten=5):
    """Ein Schlüssel an die App auf diesem Rechner. False: keine Antwort, weitere lohnen nicht."""
    anfrage = urllib.request.Request(f"http://127.0.0.1:{port}{pfad}", data=json.dumps({"key": schluessel}).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(anfrage, timeout=warten).close()
    except urllib.error.HTTPError as fehler:
        fehler.close()  # nur dieser Schlüssel wurde abgelehnt
    except (OSError, http.client.HTTPException):
        return False
    return True


def _b64(daten):
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode("ascii")
