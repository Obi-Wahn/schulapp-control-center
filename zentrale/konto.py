"""Passwort und Anmeldung für die Verwaltung.

Das Passwort steht nur als Hash (PBKDF2) in zentrale-einstellungen.json.
Angemeldete Browser bekommen ein zufälliges Sitzungs-Cookie, das nur im
Speicher der Zentrale steht: Nach einem Neustart meldet man sich neu an.
"""

import hashlib
import hmac
import secrets
import threading
import time

RUNDEN = 200_000
MIN_LAENGE = 6
SITZUNG_DAUER = 12 * 3600
SPERRE_VERSUCHE = 5
SPERRE_SEKUNDEN = 60


def hash_bilden(passwort, salt=None):
    salt = salt or secrets.token_hex(16)
    wert = hashlib.pbkdf2_hmac("sha256", passwort.encode("utf-8"), salt.encode("ascii"), RUNDEN)
    return f"pbkdf2:{RUNDEN}:{salt}:{wert.hex()}"


def hash_pruefen(passwort, gespeichert):
    try:
        art, runden, salt, wert = gespeichert.split(":")
        runden = int(runden)
    except (AttributeError, ValueError):
        return False
    if art != "pbkdf2":
        return False
    neu = hashlib.pbkdf2_hmac("sha256", passwort.encode("utf-8"), salt.encode("ascii"), runden)
    return hmac.compare_digest(neu.hex(), wert)


class Konto:
    def __init__(self, konfig):
        self.konfig = konfig
        self.sitzungen = {}
        self.fehlversuche = {}
        self.sperre = threading.Lock()

    @property
    def eingerichtet(self):
        return bool(self.konfig.zentrale.get("passwort"))

    def passwort_setzen(self, passwort):
        if len(passwort or "") < MIN_LAENGE:
            raise ValueError(f"Das Passwort braucht mindestens {MIN_LAENGE} Zeichen.")
        self.konfig.zentrale_setzen(passwort=hash_bilden(passwort))
        with self.sperre:
            self.sitzungen.clear()

    def anmelden(self, passwort, adresse):
        with self.sperre:
            versuche = [t for t in self.fehlversuche.get(adresse, []) if time.time() - t < SPERRE_SEKUNDEN]
            self.fehlversuche[adresse] = versuche
            if len(versuche) >= SPERRE_VERSUCHE:
                raise ValueError("Zu viele Versuche. Bitte eine Minute warten.")
        if not hash_pruefen(passwort or "", self.konfig.zentrale.get("passwort", "")):
            with self.sperre:
                self.fehlversuche[adresse].append(time.time())
            raise ValueError("Das Passwort stimmt nicht.")
        return self.sitzung_neu()

    def sitzung_neu(self):
        token = secrets.token_urlsafe(32)
        with self.sperre:
            self.sitzungen[token] = time.time() + SITZUNG_DAUER
        return token

    def gueltig(self, token):
        if not token:
            return False
        with self.sperre:
            ablauf = self.sitzungen.get(token)
            if not ablauf or ablauf < time.time():
                self.sitzungen.pop(token, None)
                return False
            return True

    def abmelden(self, token):
        with self.sperre:
            self.sitzungen.pop(token, None)
