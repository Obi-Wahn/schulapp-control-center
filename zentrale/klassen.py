"""Klassen der Lehrkräfte, mit Klassencode für die Schülerseite.

Jede Klasse hat genau eine Hauptlehrkraft (wer sie anlegt) und kann weiteren
Lehrkräften Zugriff geben (Teamteaching). Wer Zugriff hat, pflegt die Klasse
mit: Apps auswählen, Profile anwenden, Code neu würfeln, umbenennen. Zugriffe
vergeben, die Hauptrolle übergeben und löschen darf nur die Hauptlehrkraft
oder ein Admin.

Schülerinnen und Schüler tippen auf der Startseite den Klassencode ein und
sehen dann genau die Apps ihrer Klasse. Gibt es keine Klassen, zeigt die
Startseite wie früher alle sichtbaren Apps.

Die Klassen stehen in zentrale-einstellungen.json unter „klassen“.
"""

import secrets
import threading
import time

from .konto import ADMIN

CODE_ZEICHEN = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # ohne 0/O, 1/I/L
CODE_LAENGE = 5
MAX_KLASSEN = 300
MAX_NAME = 40
# Falsche Klassencodes je Gerät, bevor die Startseite kurz bremst
FALSCH_VERSUCHE = 20
FALSCH_SEKUNDEN = 60


def code_bereinigen(text):
    """„k7b 4x“ → „K7B4X“: Groß, ohne Leer- und Bindestriche."""
    return "".join(z for z in str(text or "").upper() if z.isalnum())[:20]


def name_pruefen(name):
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("Bitte einen Namen für die Klasse eintragen, z. B. „7b Informatik“.")
    if len(name) > MAX_NAME:
        raise ValueError(f"Der Name ist zu lang (höchstens {MAX_NAME} Zeichen).")
    return name


class Klassen:
    def __init__(self, konfig, konto):
        self.konfig = konfig
        self.konto = konto
        self.falsch = {}  # Adresse -> Zeitpunkte falscher Codes
        self.sperre = threading.Lock()

    @property
    def liste(self):
        return self.konfig.daten.setdefault("klassen", [])

    @property
    def demo(self):
        """Die Demo-Klasse des Test-Modus (siehe demo.py), oder None. Sie steht nicht in „liste“."""
        return (self.konfig.daten.get("demo") or {}).get("klasse")

    @property
    def alle(self):
        """Alle Klassen samt Demo-Klasse, fürs Anmelden und Nachschlagen."""
        return self.liste + ([self.demo] if self.demo else [])

    def ist_demo(self, klasse):
        return bool(self.demo) and klasse["id"] == self.demo["id"]

    def klasse(self, klassen_id):
        for klasse in self.alle:
            if klasse["id"] == klassen_id:
                return klasse
        raise LookupError("Diese Klasse gibt es nicht (mehr).")

    # ---------- Rechte ----------

    @staticmethod
    def darf_pflegen(konto, klasse):
        return konto["rolle"] == ADMIN or konto["id"] == klasse["haupt"] or konto["id"] in klasse.get("zugriff", [])

    @staticmethod
    def darf_verwalten(konto, klasse):
        return konto["rolle"] == ADMIN or konto["id"] == klasse["haupt"]

    def zum_pflegen(self, konto, klassen_id):
        klasse = self.klasse(klassen_id)
        if not self.darf_pflegen(konto, klasse):
            raise PermissionError("Auf diese Klasse hast du keinen Zugriff.")
        return klasse

    def zum_verwalten(self, konto, klassen_id):
        klasse = self.klasse(klassen_id)
        if self.ist_demo(klasse):
            raise PermissionError("Das geht mit der Demo-Klasse nicht. Sie verschwindet, wenn du den Test-Modus ausschaltest.")
        if not self.darf_verwalten(konto, klasse):
            raise PermissionError("Das darf nur die Hauptlehrkraft der Klasse oder ein Admin.")
        return klasse

    def fuer(self, konto):
        """Die Klassen, die ein Konto sieht: ein Admin alle, sonst die eigenen."""
        return [k for k in self.alle if self.darf_pflegen(konto, k)]

    # ---------- Code ----------

    def neuer_code(self):
        vergeben = {k.get("code") for k in self.alle}
        while True:
            code = "".join(secrets.choice(CODE_ZEICHEN) for _ in range(CODE_LAENGE))
            if code not in vergeben:
                return code

    def nach_code(self, text, adresse):
        """Die Klasse zum eingetippten Code, oder None. Zu viele falsche Codes: PermissionError."""
        code = code_bereinigen(text)
        jetzt = time.time()
        with self.sperre:
            versuche = [t for t in self.falsch.get(adresse, []) if jetzt - t < FALSCH_SEKUNDEN]
            self.falsch[adresse] = versuche
            if len(versuche) >= FALSCH_VERSUCHE:
                raise PermissionError("Zu viele falsche Klassencodes. Bitte eine Minute warten.")
        for klasse in self.alle:
            if code and klasse.get("code") == code:
                return klasse
        with self.sperre:
            self.falsch[adresse].append(jetzt)
        return None

    # ---------- Ändern ----------

    def _lehrkraft_pruefen(self, konto_id):
        konto = self.konto.konto(konto_id)  # LookupError, wenn es das Konto nicht gibt
        return konto["id"]

    def anlegen(self, konto, name, apps=None):
        name = name_pruefen(name)
        with self.konfig.sperre:
            if len(self.liste) >= MAX_KLASSEN:
                raise ValueError("Es gibt schon zu viele Klassen.")
            if any(k["name"].lower() == name.lower() and k["haupt"] == konto["id"] for k in self.liste):
                raise ValueError(f"Eine Klasse „{name}“ hast du schon.")
            if apps is None:  # Start: alles, was die Zentrale anbietet
                apps = [a["id"] for a in self.konfig.alle_apps() if self.konfig.app_werte(a["id"]).get("sichtbar", True)]
            klasse = {"id": secrets.token_hex(5), "name": name, "code": self.neuer_code(),
                      "haupt": konto["id"], "zugriff": [], "apps": self._apps_pruefen(apps),
                      "erstellt": int(time.time())}
            self.liste.append(klasse)
            self.konfig.speichern()
        return klasse

    def _gibt_es(self, konto_id):
        try:
            self.konto.konto(konto_id or "")
            return True
        except LookupError:
            return False

    def einspielen(self, gesichert, admin_id, hinweise):
        """Eine gesicherte Klasse wieder aufnehmen (Klassen-Sicherung). Lehrkräfte, die es hier
        nicht gibt, fallen weg; ohne Hauptlehrkraft gehört die Klasse dem Admin, der einspielt."""
        with self.konfig.sperre:
            if len(self.liste) >= MAX_KLASSEN:
                raise ValueError("Es gibt schon zu viele Klassen.")
            klasse = {k: v for k, v in gesichert.items() if k in (
                "id", "name", "code", "haupt", "zugriff", "apps", "erstellt", "kinder")}
            klasse["name"] = name_pruefen(klasse.get("name"))
            if not self._gibt_es(klasse.get("haupt")):
                klasse["haupt"] = admin_id
                hinweise.append("Die Hauptlehrkraft gibt es hier nicht mehr: Die Klasse gehört jetzt dir.")
            klasse["zugriff"] = [k for k in klasse.get("zugriff") or []
                                 if self._gibt_es(k) and k != klasse["haupt"]]
            if not klasse.get("code") or any(k.get("code") == klasse["code"] for k in self.alle):
                klasse["code"] = self.neuer_code()
                hinweise.append(f"Der Klassencode war vergeben. Neuer Code: {klasse['code']}")
            klasse["apps"] = self._apps_pruefen(klasse.get("apps") or [])
            klasse["kinder"] = [k for k in klasse.get("kinder") or [] if isinstance(k, dict) and k.get("id")]
            klasse.setdefault("erstellt", int(time.time()))
            self.liste.append(klasse)
            self.konfig.speichern()
        return klasse

    def _apps_pruefen(self, apps):
        if not isinstance(apps, list):
            raise ValueError("Ungültige Auswahl der Apps.")
        gewuenscht = {str(a) for a in apps}
        return [a["id"] for a in self.konfig.alle_apps() if a["id"] in gewuenscht]

    def umbenennen(self, konto, klassen_id, name):
        name = name_pruefen(name)
        with self.konfig.sperre:
            self.zum_pflegen(konto, klassen_id)["name"] = name
            self.konfig.speichern()

    def apps_setzen(self, konto, klassen_id, apps):
        with self.konfig.sperre:
            self.zum_pflegen(konto, klassen_id)["apps"] = self._apps_pruefen(apps)
            self.konfig.speichern()

    def code_neu(self, konto, klassen_id):
        with self.konfig.sperre:
            klasse = self.zum_pflegen(konto, klassen_id)
            klasse["code"] = self.neuer_code()
            self.konfig.speichern()
            return klasse["code"]

    def lehrkraefte_setzen(self, konto, klassen_id, zugriff=None, haupt=None):
        """Wer Zugriff hat, und wer die Hauptlehrkraft ist (nur Hauptlehrkraft oder Admin)."""
        with self.konfig.sperre:
            klasse = self.zum_verwalten(konto, klassen_id)
            if haupt is not None:
                klasse["haupt"] = self._lehrkraft_pruefen(str(haupt))
            if zugriff is not None:
                if not isinstance(zugriff, list):
                    raise ValueError("Ungültige Auswahl der Lehrkräfte.")
                neu = []
                for konto_id in zugriff:
                    konto_id = self._lehrkraft_pruefen(str(konto_id))
                    if konto_id not in neu:
                        neu.append(konto_id)
                klasse["zugriff"] = neu
            klasse["zugriff"] = [k for k in klasse["zugriff"] if k != klasse["haupt"]]
            self.konfig.speichern()

    def entfernen(self, konto, klassen_id):
        with self.konfig.sperre:
            klasse = self.zum_verwalten(konto, klassen_id)
            self.liste.remove(klasse)
            self.konfig.speichern()

    def konto_entfernt(self, konto_id, nachfolger):
        """Ein Konto ist gelöscht: Seine Klassen übernimmt „nachfolger“, Zugriffe fallen weg."""
        with self.konfig.sperre:
            for klasse in self.liste:
                if klasse["haupt"] == konto_id:
                    klasse["haupt"] = nachfolger
                klasse["zugriff"] = [k for k in klasse.get("zugriff", []) if k not in (konto_id, klasse["haupt"])]
            self.konfig.daten["profile"] = [p for p in self.konfig.profile if p.get("besitzer") != konto_id]
            self.konfig.speichern()

    # ---------- Anzeige ----------

    def oeffentlich(self, klasse, konto, aktives_profil=None):
        def person(konto_id):
            try:
                return {"id": konto_id, "name": self.konto.mit_demo(konto_id)["name"]}
            except LookupError:
                return {"id": konto_id, "name": "(gelöschtes Konto)"}
        return {"id": klasse["id"], "name": klasse["name"], "code": klasse["code"],
                "haupt": person(klasse["haupt"]), "zugriff": [person(k) for k in klasse.get("zugriff", [])],
                "apps": list(klasse.get("apps", [])), "darf_verwalten": self.darf_verwalten(konto, klasse) and not self.ist_demo(klasse),
                "demo": self.ist_demo(klasse),
                "profil_aktiv": aktives_profil}
