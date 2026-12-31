"""Test-Modus: eine Demo-Klasse zum gefahrlosen Ausprobieren (nur für Admins).

Eingeschaltet gibt es eine Klasse „Demo-Klasse“ mit erfundenen Kindern und einer erfundenen
Lehrkraft. Der Admin öffnet die Startseite mit einem Klick als eines der Kinder oder sieht die
Verwaltung und die Apps als diese Lehrkraft.

Beides steht in zentrale-einstellungen.json unter „demo“, getrennt von „klassen“ und „konten“:
Die Demo-Klasse taucht deshalb bei keiner anderen Lehrkraft, in keiner Klassen-Sicherung und
nicht beim Schuljahreswechsel auf, und sie allein schaltet die Startseite nicht auf Klassencodes
um. Die Demo-Lehrkraft hat kein Passwort, niemand kann sich als sie anmelden: Nur ein
angemeldeter Admin wechselt in ihre Ansicht, und ohne seine Sitzung endet auch diese.

Die Kennung der Demo-Lehrkraft bleibt nach dem Ausschalten erhalten. Sonst käme in Apps mit
eigenen Konten (DigiLernbühne, Coding-Wettbewerb) bei jedem Einschalten eine weitere dazu.
"""

import secrets
import threading
import time

from . import klassensicherung
from .konto import ADMIN, LEHRKRAFT

KLASSE = "Demo-Klasse"
KINDER = ("Aylin", "Ben", "Emre", "Jonas", "Lena", "Mia", "Noah", "Sofia")
LEHRKRAFT_NAME = "Kim Sommer"  # mit Absicht ohne Anrede


class Demo:
    def __init__(self, zentrale):
        self.z = zentrale
        # Eigene Sperre: Beim Löschen antworten die Apps vielleicht langsam, so lange sollen sich
        # echte Klassen weiter anmelden können (dafür braucht es die Sperre der Einstellungen)
        self.sperre = threading.Lock()

    @property
    def an(self):
        return bool(self.z.klassen.demo)

    @property
    def _daten(self):
        return self.z.konfig.daten.setdefault("demo", {})

    def _klasse_oder_fehler(self):
        klasse = self.z.klassen.demo
        if not klasse:
            raise ValueError("Der Test-Modus ist nicht eingeschaltet.")
        return klasse

    def _neue_klasse(self, code=None):
        """Frische Klasse mit neuen Kennungen: Alte Anmeldungen und Karten gelten nicht mehr."""
        z = self.z
        apps = [a["id"] for a in z.konfig.alle_apps() if z.sichtbar(a)]
        self._daten["klasse"] = {
            "id": secrets.token_hex(5), "name": KLASSE, "code": code or z.klassen.neuer_code(),
            "haupt": self._daten["konto"]["id"], "zugriff": [], "apps": apps,
            "erstellt": int(time.time()), "kinder": [z.kinder.neues_kind(name)[0] for name in KINDER]}

    def einschalten(self):
        with self.sperre, self.z.konfig.sperre:
            if self.an:
                return
            if not self._daten.get("konto"):
                self._daten["konto"] = {"id": secrets.token_hex(6), "name": LEHRKRAFT_NAME,
                                        "benutzername": "kim.sommer", "rolle": LEHRKRAFT, "demo": True}
            self._neue_klasse()
            self.z.konfig.speichern()

    def _aufraeumen(self):
        """Was in den Apps zur Demo-Klasse entstanden ist, und die Anmeldungen der Demo-Kinder."""
        z, klasse = self.z, self._klasse_oder_fehler()
        z.apps_abmelden(klasse["id"])
        klassensicherung.app_daten_loeschen(z, klasse)  # KlassenFehler: dann bleibt die Klasse, wie sie ist
        z.kinder.klasse_abmelden(klasse["id"])

    def _profile_weg(self):
        konto_id = self._daten["konto"]["id"]
        self.z.konfig.daten["profile"] = [p for p in self.z.konfig.profile if p.get("besitzer") != konto_id]

    def zuruecksetzen(self):
        with self.sperre:
            self._aufraeumen()
            with self.z.konfig.sperre:
                self._profile_weg()
                self._neue_klasse(self._daten["klasse"]["code"])  # Code bleibt, damit Test-Geräte ihn behalten
                self.z.konfig.speichern()

    def ausschalten(self):
        with self.sperre:
            self._aufraeumen()
            with self.z.konfig.sperre:
                self._profile_weg()
                self._daten.pop("klasse")
                self.z.konfig.speichern()

    def als_kind(self, kind_id):
        """Sitzung eines Demo-Kindes, ohne Code. Gibt (Token, Klassencode) zurück."""
        klasse = self._klasse_oder_fehler()
        return self.z.kinder.sitzung_ohne_code(klasse, str(kind_id or "")), klasse["code"]

    def als_lehrkraft(self, konto, token):
        """Sitzung als Demo-Lehrkraft, die an der Sitzung des Admins hängt."""
        if konto["rolle"] != ADMIN:
            raise PermissionError("Das darf nur ein Admin der Zentrale.")
        self._klasse_oder_fehler()
        return self.z.konto.vertreten(self._daten["konto"]["id"], token)
