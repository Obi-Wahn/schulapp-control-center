"""Anmeldung der Schülerinnen und Schüler, je Klasse.

Die Lehrkraft trägt die Kinder ihrer Klasse ein (nur Vorname oder Spitzname).
Die Zentrale würfelt je Kind einen vierstelligen Code und eine Anmeldekarte
mit persönlichem QR-Code. Beides steht nur als Hash in den Einstellungen und
wird genau einmal gezeigt (zum Ausdrucken). Code vergessen: „Neuer Code“.

Ein Kind meldet sich auf der Startseite an: Klassencode, eigenen Namen
antippen, vierstelligen Code eintippen. Oder es scannt seine Karte. Die
Zentrale merkt sich das Kind in einem eigenen Cookie (höchstens 12 Stunden).
Kinder-Sitzungen gelten nie für die Verwaltung.

Klassen ohne Kinder bleiben wie vorher: Code eintippen, Apps sehen.
"""

import hashlib
import hmac
import secrets
import threading
import time

from .konto import hash_pruefen

MAX_KINDER = 60
MAX_NAME = 30
PIN_LAENGE = 4
# Ein vierstelliger Code ist kurz. Schutz geben die Sperren, nicht der Hash,
# darum genügen hier weniger Runden (eine ganze Klasse auf dem Pi in Sekunden).
PIN_RUNDEN = 20_000
SITZUNG_DAUER = 12 * 3600
# Falsche Codes je Kind, bevor es kurz warten muss, und je Gerät
KIND_VERSUCHE, KIND_SEKUNDEN = 5, 300
GERAET_VERSUCHE, GERAET_SEKUNDEN = 20, 60
FALSCH = "Der Code stimmt nicht. Schau noch einmal auf deine Karte."


def _pin_hash(pin, salt=None):
    salt = salt or secrets.token_hex(8)
    wert = hashlib.pbkdf2_hmac("sha256", pin.encode("ascii"), salt.encode("ascii"), PIN_RUNDEN)
    return f"pbkdf2:{PIN_RUNDEN}:{salt}:{wert.hex()}"


def _karte_hash(karte):
    return hashlib.sha256(karte.encode("ascii")).hexdigest()


def name_pruefen(name):
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("Bitte einen Namen eintragen.")
    if len(name) > MAX_NAME:
        raise ValueError(f"„{name[:MAX_NAME]}…“ ist zu lang (höchstens {MAX_NAME} Zeichen).")
    return name


class Kinder:
    def __init__(self, konfig, klassen):
        self.konfig = konfig
        self.klassen = klassen
        self.sitzungen = {}  # Token -> (Klassen-ID, Kind-ID, Ablauf)
        self.falsch_kind = {}  # Kind-ID -> Zeitpunkte
        self.falsch_geraet = {}  # Adresse -> Zeitpunkte
        self.sperre = threading.Lock()

    # ---------- Pflegen (Lehrkräfte der Klasse) ----------

    @staticmethod
    def _neu_wuerfeln(kind):
        """Neuer Code und neue Karte. Gibt beides im Klartext zurück, gespeichert wird nur der Hash."""
        pin = "".join(secrets.choice("0123456789") for _ in range(PIN_LAENGE))
        karte = secrets.token_urlsafe(18)
        kind["code"] = _pin_hash(pin)
        kind["karte"] = _karte_hash(karte)
        return {"id": kind["id"], "name": kind["name"], "pin": pin, "karte": karte}

    @classmethod
    def neues_kind(cls, name):
        """(Kind für die Einstellungen, Karte mit Code im Klartext)"""
        kind = {"id": secrets.token_hex(4), "name": name, "erstellt": int(time.time())}
        karte = cls._neu_wuerfeln(kind)
        return kind, karte

    def hinzufuegen(self, konto, klassen_id, namen):
        """Mehrere Kinder auf einmal. Gibt die Karten (mit Code im Klartext) der neuen Kinder zurück."""
        if isinstance(namen, str):
            namen = namen.splitlines()
        if not isinstance(namen, list):
            raise ValueError("Ungültige Liste der Namen.")
        namen = [name_pruefen(n) for n in namen if str(n or "").strip()]
        if not namen:
            raise ValueError("Bitte mindestens einen Namen eintragen, einen pro Zeile.")
        with self.konfig.sperre:
            klasse = self.klassen.zum_pflegen(konto, klassen_id)
            kinder = klasse.setdefault("kinder", [])
            vorhanden = {k["name"].lower() for k in kinder}
            doppelt = []
            for name in namen:
                if name.lower() in vorhanden:
                    doppelt.append(name)
                vorhanden.add(name.lower())
            if doppelt:
                raise ValueError(f"Diesen Namen gibt es in der Klasse schon: {', '.join(doppelt)}. "
                                 "Bei gleichen Vornamen hilft der Anfangsbuchstabe, z. B. „Mia S.“.")
            if len(kinder) + len(namen) > MAX_KINDER:
                raise ValueError(f"Eine Klasse hat höchstens {MAX_KINDER} Kinder.")
            karten = []
            for name in namen:
                kind, karte = self.neues_kind(name)
                karten.append(karte)
                kinder.append(kind)
            self.konfig.speichern()
        return karten

    def _kind(self, klasse, kind_id):
        for kind in klasse.get("kinder", []):
            if kind["id"] == kind_id:
                return kind
        raise LookupError("Dieses Kind gibt es in der Klasse nicht (mehr).")

    def neuer_code(self, konto, klassen_id, kind_ids=None):
        """Neue Codes und Karten für einzelne oder (ohne Auswahl) alle Kinder. Alte Karten gelten nicht mehr."""
        with self.konfig.sperre:
            klasse = self.klassen.zum_pflegen(konto, klassen_id)
            if kind_ids is None:
                kinder = list(klasse.get("kinder", []))
            elif isinstance(kind_ids, list):
                kinder = [self._kind(klasse, str(i)) for i in kind_ids]
            else:
                raise ValueError("Ungültige Auswahl.")
            karten = [self._neu_wuerfeln(kind) for kind in kinder]
            self.konfig.speichern()
        self._abmelden_wo(lambda k_id, kind_id: kind_id in {k["id"] for k in kinder})
        return karten

    def umbenennen(self, konto, klassen_id, kind_id, name):
        name = name_pruefen(name)
        with self.konfig.sperre:
            klasse = self.klassen.zum_pflegen(konto, klassen_id)
            kind = self._kind(klasse, kind_id)
            if any(k is not kind and k["name"].lower() == name.lower() for k in klasse.get("kinder", [])):
                raise ValueError(f"„{name}“ gibt es in der Klasse schon.")
            kind["name"] = name
            self.konfig.speichern()

    def entfernen(self, konto, klassen_id, kind_id):
        with self.konfig.sperre:
            klasse = self.klassen.zum_pflegen(konto, klassen_id)
            klasse["kinder"].remove(self._kind(klasse, kind_id))
            self.konfig.speichern()
        self._abmelden_wo(lambda k_id, k: k == kind_id)

    def alle_abmelden(self, konto, klassen_id):
        self.klassen.zum_pflegen(konto, klassen_id)
        return self.klasse_abmelden(klassen_id)

    def klasse_abmelden(self, klassen_id):
        return self._abmelden_wo(lambda k_id, kind_id: k_id == klassen_id)

    def _abmelden_wo(self, bedingung):
        with self.sperre:
            weg = [t for t, (k_id, kind_id, _) in self.sitzungen.items() if bedingung(k_id, kind_id)]
            for token in weg:
                del self.sitzungen[token]
        return len(weg)

    def angemeldet(self, klassen_id):
        """Die Kinder der Klasse mit gültiger Sitzung (Kind-IDs)."""
        jetzt = time.time()
        with self.sperre:
            return {kind_id for k_id, kind_id, ablauf in self.sitzungen.values() if k_id == klassen_id and ablauf > jetzt}

    def oeffentlich(self, klasse):
        """Für die Lehrkräfte der Klasse: Namen und letzte Anmeldung, nie die Hashes."""
        an = self.angemeldet(klasse["id"])
        return [{"id": k["id"], "name": k["name"], "zuletzt": k.get("zuletzt"), "angemeldet": k["id"] in an}
                for k in sorted(klasse.get("kinder", []), key=lambda k: k["name"].lower())]

    # ---------- Anmelden (Kinder) ----------

    def namen(self, klasse):
        """Für die Startseite (erst nach richtigem Klassencode): nur ID und Name."""
        return [{"id": k["id"], "name": k["name"]} for k in sorted(klasse.get("kinder", []), key=lambda k: k["name"].lower())]

    def _bremse(self, tabelle, schluessel, versuche, sekunden, text):
        jetzt = time.time()
        with self.sperre:
            liste = [t for t in tabelle.get(schluessel, []) if jetzt - t < sekunden]
            tabelle[schluessel] = liste
            if len(liste) >= versuche:
                raise PermissionError(text)

    def _falsch(self, kind_id, adresse):
        jetzt = time.time()
        with self.sperre:
            self.falsch_kind.setdefault(kind_id, []).append(jetzt)
            self.falsch_geraet.setdefault(adresse, []).append(jetzt)

    def anmelden(self, klassen_code, kind_id, pin, adresse):
        """Klassencode + Kind + vierstelliger Code. Gibt das Sitzungs-Token zurück."""
        self._bremse(self.falsch_geraet, adresse, GERAET_VERSUCHE, GERAET_SEKUNDEN,
                     "Zu viele falsche Versuche an diesem Gerät. Bitte eine Minute warten.")
        klasse = self.klassen.nach_code(klassen_code, adresse)
        if not klasse:
            raise ValueError("Diesen Klassencode gibt es nicht.")
        kind = self._kind(klasse, str(kind_id or ""))
        self._bremse(self.falsch_kind, kind["id"], KIND_VERSUCHE, KIND_SEKUNDEN,
                     "Zu viele falsche Codes für diesen Namen. Bitte ein paar Minuten warten oder die Lehrkraft fragen.")
        pin = "".join(z for z in str(pin or "") if z.isdigit())
        if not hash_pruefen(pin, kind.get("code", "")):
            self._falsch(kind["id"], adresse)
            raise ValueError(FALSCH)
        return self._sitzung(klasse, kind)

    def mit_karte(self, karte, adresse):
        """Persönlicher QR-Code der Anmeldekarte. Gibt (Token, Klasse) zurück."""
        self._bremse(self.falsch_geraet, adresse, GERAET_VERSUCHE, GERAET_SEKUNDEN,
                     "Zu viele falsche Versuche an diesem Gerät. Bitte eine Minute warten.")
        gesucht = _karte_hash(str(karte or "")[:64])
        for klasse in self.klassen.alle:
            for kind in klasse.get("kinder", []):
                if hmac.compare_digest(kind.get("karte", ""), gesucht):
                    return self._sitzung(klasse, kind), klasse
        with self.sperre:
            self.falsch_geraet.setdefault(adresse, []).append(time.time())
        raise ValueError("Diese Anmeldekarte gilt nicht mehr. Bitte die Lehrkraft nach einer neuen fragen.")

    def sitzung_ohne_code(self, klasse, kind_id):
        """Für den Test-Modus: ein Admin sieht die Startseite als Kind der Demo-Klasse."""
        if not self.klassen.ist_demo(klasse):
            raise PermissionError("Das geht nur mit der Demo-Klasse.")
        return self._sitzung(klasse, self._kind(klasse, kind_id))

    def _sitzung(self, klasse, kind):
        with self.konfig.sperre:
            kind["zuletzt"] = int(time.time())
            self.konfig.speichern()
        with self.sperre:
            self.falsch_kind.pop(kind["id"], None)
            token = secrets.token_urlsafe(32)
            self.sitzungen[token] = (klasse["id"], kind["id"], time.time() + SITZUNG_DAUER)
        return token

    def gueltig(self, token):
        """(Klasse, Kind) zur Sitzung, oder None."""
        if not token:
            return None
        with self.sperre:
            eintrag = self.sitzungen.get(token)
            if not eintrag or eintrag[2] < time.time():
                self.sitzungen.pop(token, None)
                return None
        try:
            klasse = self.klassen.klasse(eintrag[0])
            return klasse, self._kind(klasse, eintrag[1])
        except LookupError:
            self.abmelden(token)
            return None

    def abmelden(self, token):
        with self.sperre:
            self.sitzungen.pop(token, None)
