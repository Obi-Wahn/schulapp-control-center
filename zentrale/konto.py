"""Konten und Anmeldung für die Verwaltung.

Jede Lehrkraft hat ein eigenes Konto mit Benutzername und Passwort. Es gibt
zwei Rollen: „admin“ richtet die Zentrale ein (Apps, Updates, Pi, Konten),
„lehrkraft“ öffnet und startet Apps. Die Konten stehen in
zentrale-einstellungen.json, Passwörter nur als Hash (PBKDF2).

Angemeldete Browser bekommen ein zufälliges Sitzungs-Cookie, das nur im
Speicher der Zentrale steht: Nach einem Neustart meldet man sich neu an.

Vor den Konten gab es ein einziges Passwort (zentrale.passwort). Daraus wird
beim ersten Laden das Admin-Konto „admin“ mit demselben Passwort.
"""

import hashlib
import hmac
import re
import secrets
import threading
import time

RUNDEN = 200_000
MIN_LAENGE = 8
MAX_LAENGE = 200
SITZUNG_DAUER = 12 * 3600
SPERRE_VERSUCHE = 5
SPERRE_SEKUNDEN = 60
MAX_KONTEN = 200

ADMIN, LEHRKRAFT = "admin", "lehrkraft"
ROLLEN = (ADMIN, LEHRKRAFT)
BENUTZERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
# Für Startpasswörter: ohne Zeichen, die sich leicht verwechseln (0/o, 1/l/i)
ZEICHEN = "abcdefghjkmnpqrstuvwxyz23456789"
FALSCH = "Benutzername oder Passwort stimmt nicht."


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


# Damit eine Anmeldung mit unbekanntem Benutzernamen genauso lange dauert
_ATTRAPPE = hash_bilden(secrets.token_hex(8))


def startpasswort():
    """Ein zufälliges Passwort zum Weitergeben, z. B. „k7mp-x3rt-9wqa“."""
    return "-".join("".join(secrets.choice(ZEICHEN) for _ in range(4)) for _ in range(3))


def passwort_pruefen(passwort):
    if not isinstance(passwort, str) or len(passwort) < MIN_LAENGE:
        raise ValueError(f"Das Passwort braucht mindestens {MIN_LAENGE} Zeichen.")
    if len(passwort) > MAX_LAENGE:
        raise ValueError("Das Passwort ist zu lang.")
    return passwort


def name_pruefen(name):
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("Bitte einen Namen eintragen.")
    if len(name) > 60:
        raise ValueError("Der Name ist zu lang (höchstens 60 Zeichen).")
    return name


def benutzername_pruefen(benutzername):
    benutzername = str(benutzername or "").strip().lower()
    if not BENUTZERNAME.match(benutzername):
        raise ValueError("Der Benutzername braucht 2 bis 32 Zeichen: Kleinbuchstaben, Ziffern, Punkt, "
                         "Minus oder Unterstrich, z. B. „mueller“ oder „a.schmidt“.")
    return benutzername


def oeffentlich(konto):
    """Was die Oberfläche von einem Konto sehen darf (ohne Hash)."""
    return {"id": konto["id"], "name": konto["name"], "benutzername": konto["benutzername"],
            "rolle": konto["rolle"], "gesperrt": bool(konto.get("gesperrt")),
            "muss_aendern": bool(konto.get("muss_aendern")), "demo": bool(konto.get("demo")),
            "erstellt": konto.get("erstellt"), "zuletzt": konto.get("zuletzt")}


class Konto:
    def __init__(self, konfig):
        self.konfig = konfig
        self.sitzungen = {}  # Token -> (Konto-ID, Ablauf)
        self.vertretungen = {}  # Token der Demo-Lehrkraft -> Token des Admins (Test-Modus)
        self.fehlversuche = {}
        self.sperre = threading.Lock()
        self._umziehen()

    # ---------- Speicher ----------

    @property
    def liste(self):
        return self.konfig.daten.setdefault("konten", [])

    def _speichern(self):
        self.konfig.speichern()

    def _umziehen(self):
        """Altes Einzelpasswort → Admin-Konto „admin“."""
        with self.konfig.sperre:
            alt = self.konfig.zentrale.get("passwort")
            if self.liste or not alt:
                return
            self.liste.append(self._neu("Admin", "admin", ADMIN, alt, umzug=True))
            self.konfig.zentrale.pop("passwort", None)
            self._speichern()

    @staticmethod
    def _neu(name, benutzername, rolle, passwort_hash, muss_aendern=False, umzug=False):
        konto = {"id": secrets.token_hex(6), "name": name, "benutzername": benutzername, "rolle": rolle,
                 "passwort": passwort_hash, "erstellt": int(time.time())}
        if muss_aendern:
            konto["muss_aendern"] = True
        if umzug:
            konto["umzug"] = True  # Hinweis auf der Anmeldeseite, bis sich der Admin einmal angemeldet hat
        return konto

    def konto(self, konto_id):
        for konto in self.liste:
            if konto["id"] == konto_id:
                return konto
        raise LookupError("Dieses Konto gibt es nicht.")

    def mit_demo(self, konto_id):
        """Wie konto(), kennt aber bei eingeschaltetem Test-Modus auch die Demo-Lehrkraft (demo.py)."""
        demo = self.konfig.daten.get("demo") or {}
        if demo.get("klasse") and demo["konto"]["id"] == konto_id:
            return demo["konto"]
        return self.konto(konto_id)

    def _nach_name(self, benutzername):
        for konto in self.liste:
            if konto["benutzername"] == benutzername:
                return konto
        return None

    def _aktive_admins(self, ohne=None):
        return [k for k in self.liste if k["rolle"] == ADMIN and not k.get("gesperrt") and k["id"] != ohne]

    def _sitzungen_beenden(self, konto_id, ausser=None):
        with self.sperre:
            for token, (kid, _ablauf) in list(self.sitzungen.items()):
                if kid == konto_id and token != ausser:
                    del self.sitzungen[token]

    # ---------- Zustand ----------

    @property
    def eingerichtet(self):
        return bool(self._aktive_admins())

    @property
    def umzug_hinweis(self):
        """Nach dem Update auf Konten: Benutzername „admin“, Passwort wie bisher."""
        return any(k.get("umzug") for k in self.liste)

    def uebersicht(self):
        return [oeffentlich(k) for k in sorted(self.liste, key=lambda k: (k["rolle"] != ADMIN, k["name"].lower()))]

    # ---------- Anlegen und ändern ----------

    def einrichten(self, name, benutzername, passwort):
        """Das erste Admin-Konto, beim allerersten Start."""
        with self.konfig.sperre:
            if self.eingerichtet:
                raise PermissionError("Die Zentrale ist schon eingerichtet.")
            konto = self._neu(name_pruefen(name or "Admin"), benutzername_pruefen(benutzername or "admin"),
                              ADMIN, hash_bilden(passwort_pruefen(passwort)))
            self.liste[:] = [k for k in self.liste if k["benutzername"] != konto["benutzername"]]
            self.liste.append(konto)
            self._speichern()
            return konto["id"]

    def anlegen(self, name, benutzername, rolle=LEHRKRAFT, passwort=None):
        """Neues Konto mit Startpasswort. Gibt (ID, Startpasswort) zurück."""
        if rolle not in ROLLEN:
            raise ValueError("Unbekannte Rolle.")
        name, benutzername = name_pruefen(name), benutzername_pruefen(benutzername)
        start = passwort_pruefen(passwort) if passwort else startpasswort()
        with self.konfig.sperre:
            if self._nach_name(benutzername):
                raise ValueError(f"Den Benutzernamen „{benutzername}“ gibt es schon.")
            if len(self.liste) >= MAX_KONTEN:
                raise ValueError("Es gibt schon zu viele Konten.")
            konto = self._neu(name, benutzername, rolle, hash_bilden(start), muss_aendern=True)
            self.liste.append(konto)
            self._speichern()
        return konto["id"], start

    def bearbeiten(self, konto_id, durch, name=None, benutzername=None, rolle=None, gesperrt=None):
        neue_rechte = False
        with self.konfig.sperre:
            konto = self.konto(konto_id)
            if name is not None:
                konto["name"] = name_pruefen(name)
            if benutzername is not None:
                benutzername = benutzername_pruefen(benutzername)
                anderes = self._nach_name(benutzername)
                if anderes and anderes is not konto:
                    raise ValueError(f"Den Benutzernamen „{benutzername}“ gibt es schon.")
                konto["benutzername"] = benutzername
            if rolle is not None and rolle != konto["rolle"]:
                if rolle not in ROLLEN:
                    raise ValueError("Unbekannte Rolle.")
                if konto["rolle"] == ADMIN and not self._aktive_admins(ohne=konto_id):
                    raise ValueError("Das ist das letzte Admin-Konto. Erst ein anderes Konto zum Admin machen.")
                konto["rolle"] = rolle
                neue_rechte = True
            if gesperrt is not None and bool(gesperrt) != bool(konto.get("gesperrt")):
                if gesperrt and konto_id == durch:
                    raise ValueError("Das eigene Konto lässt sich nicht sperren.")
                if gesperrt and konto["rolle"] == ADMIN and not self._aktive_admins(ohne=konto_id):
                    raise ValueError("Das ist das letzte Admin-Konto, es lässt sich nicht sperren.")
                neue_rechte = True
                if gesperrt:
                    konto["gesperrt"] = True
                else:
                    konto.pop("gesperrt", None)
            self._speichern()
        if neue_rechte:
            self._sitzungen_beenden(konto_id)  # neue Rechte gelten ab der nächsten Anmeldung
        return oeffentlich(konto)

    def entfernen(self, konto_id, durch):
        with self.konfig.sperre:
            konto = self.konto(konto_id)
            if konto_id == durch:
                raise ValueError("Das eigene Konto lässt sich nicht löschen.")
            if konto["rolle"] == ADMIN and not self._aktive_admins(ohne=konto_id):
                raise ValueError("Das ist das letzte Admin-Konto, es lässt sich nicht löschen.")
            self.liste.remove(konto)
            self._speichern()
        self._sitzungen_beenden(konto_id)

    def zuruecksetzen(self, konto_id):
        """Neues Startpasswort; beim nächsten Anmelden muss ein eigenes her."""
        start = startpasswort()
        with self.konfig.sperre:
            konto = self.konto(konto_id)
            konto["passwort"] = hash_bilden(start)
            konto["muss_aendern"] = True
            konto.pop("umzug", None)
            self._speichern()
        self._sitzungen_beenden(konto_id)
        return start

    def eigenes_passwort(self, konto_id, neues, altes=None, token=None):
        """Die Lehrkraft ändert ihr Passwort. Das alte braucht es nicht, wenn sie es ändern muss."""
        with self.konfig.sperre:
            konto = self.konto(konto_id)
            if not konto.get("muss_aendern") and not hash_pruefen(altes or "", konto["passwort"]):
                raise ValueError("Das bisherige Passwort stimmt nicht.")
            passwort_pruefen(neues)
            if hash_pruefen(neues, konto["passwort"]):
                raise ValueError("Bitte ein anderes Passwort als bisher wählen.")
            konto["passwort"] = hash_bilden(neues)
            konto.pop("muss_aendern", None)
            konto.pop("umzug", None)
            self._speichern()
        self._sitzungen_beenden(konto_id, ausser=token)

    def eigener_name(self, konto_id, name):
        with self.konfig.sperre:
            konto = self.konto(konto_id)
            konto["name"] = name_pruefen(name)
            self._speichern()

    def passwort_setzen(self, passwort):
        """Passwort des Admin-Kontos (z. B. „starten.py --passwort“); legt „admin“ an, wenn es keins gibt."""
        passwort_pruefen(passwort)
        with self.konfig.sperre:
            admins = self._aktive_admins() or [k for k in self.liste if k["rolle"] == ADMIN]
            if admins:
                konto = admins[0]
                konto["passwort"] = hash_bilden(passwort)
                konto.pop("muss_aendern", None)
                konto.pop("gesperrt", None)
            else:
                benutzername = "admin" if not self._nach_name("admin") else f"admin{secrets.randbelow(900) + 100}"
                konto = self._neu("Admin", benutzername, ADMIN, hash_bilden(passwort))
                self.liste.append(konto)
            self._speichern()
        self._sitzungen_beenden(konto["id"])
        return konto["benutzername"]

    # ---------- Anmelden ----------

    def anmelden(self, passwort, adresse, benutzername=None):
        with self.sperre:
            versuche = [t for t in self.fehlversuche.get(adresse, []) if time.time() - t < SPERRE_SEKUNDEN]
            self.fehlversuche[adresse] = versuche
            if len(versuche) >= SPERRE_VERSUCHE:
                raise ValueError("Zu viele Versuche. Bitte eine Minute warten.")
        benutzername = str(benutzername or "").strip().lower()
        if not benutzername and len(self.liste) == 1:
            konto = self.liste[0]  # nur ein Konto: Benutzername darf fehlen (wie vor den Konten)
        else:
            konto = self._nach_name(benutzername)
        if not hash_pruefen(passwort or "", konto["passwort"] if konto else _ATTRAPPE) or not konto:
            with self.sperre:
                self.fehlversuche[adresse].append(time.time())
            raise ValueError(FALSCH)
        if konto.get("gesperrt"):
            raise ValueError("Dieses Konto ist gesperrt. Bitte beim Admin der Zentrale melden.")
        with self.konfig.sperre:
            konto["zuletzt"] = int(time.time())
            konto.pop("umzug", None)
            self._speichern()
        return self.sitzung_neu(konto["id"])

    def sitzung_neu(self, konto_id=None):
        if konto_id is None:
            konto_id = self._aktive_admins()[0]["id"]
        token = secrets.token_urlsafe(32)
        with self.sperre:
            self.sitzungen[token] = (konto_id, time.time() + SITZUNG_DAUER)
        return token

    def vertreten(self, demo_id, admin_token):
        """Sitzung der Demo-Lehrkraft. Sie gilt nur, solange die Sitzung des Admins gilt."""
        token = self.sitzung_neu(demo_id)
        with self.sperre:
            self.vertretungen = {t: a for t, a in self.vertretungen.items() if t in self.sitzungen}
            self.vertretungen[token] = admin_token
        return token

    def zurueck(self, token):
        """Vertretung beenden: gibt das Token des Admins zurück."""
        admin_token = self.vertretungen.get(token)
        if not admin_token or not self.gueltig(admin_token):
            raise PermissionError("Bitte neu anmelden.")
        with self.sperre:
            self.vertretungen.pop(token, None)
            self.sitzungen.pop(token, None)
        return admin_token

    def gueltig(self, token):
        """Das angemeldete Konto zum Token, oder None."""
        if not token:
            return None
        with self.sperre:
            eintrag = self.sitzungen.get(token)
            if not eintrag or eintrag[1] < time.time():
                self.sitzungen.pop(token, None)
                return None
            konto_id = eintrag[0]
        try:
            konto = self.mit_demo(konto_id)
        except LookupError:
            self.abmelden(token)
            return None
        if konto.get("demo"):
            admin = self.gueltig(self.vertretungen.get(token))
            if not admin or admin["rolle"] != ADMIN:
                self.abmelden(token)
                return None
        if konto.get("gesperrt"):
            self.abmelden(token)
            return None
        return konto

    def abmelden(self, token):
        """Meldet ab. In der Ansicht als Demo-Lehrkraft auch den Admin dahinter."""
        with self.sperre:
            self.sitzungen.pop(token, None)
            self.sitzungen.pop(self.vertretungen.pop(token, None), None)
