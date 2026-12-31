"""Anmeldung über die Zentrale für selbst ergänzte Apps: Angaben der App und Freigabe durch den Admin.

Eine App, die Einmal-Schlüssel annimmt, sagt das selbst unter /api/info:

    {"app": "vokabeltrainer", "zentrale": 1, "zentraleAktiv": false,
     "anmeldung": {"lehrkraft": "/lehrkraft", "schueler": "/schueler", "namensliste": false}}

Damit allein bekommt sie noch nichts. Erst wenn ein Admin es auf ihrer Karte erlaubt, gibt die
Zentrale ihr beim Start das Geheimnis mit (Umgebungsvariable ZENTRALE_SCHLUESSEL) und hängt beim
Öffnen Einmal-Schlüssel an. Die Erlaubnis nennt die App (Repository oder Ordner) und den Umfang.
Steht hinter dem Eintrag eine andere App, gilt sie nicht mehr. Will die App mehr als erlaubt,
bleibt es beim erlaubten Umfang, bis ein Admin neu zustimmt.

Wie eine App das einbaut, steht in docs/anmeldung-fuer-neue-apps.md.
"""

import re

UMGEBUNG = "ZENTRALE_SCHLUESSEL"
WERT = "anmeldung_erlaubt"  # in den Werten der App in zentrale-einstellungen.json
UMFANG = ("lehrkraft", "schueler", "namensliste")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,59}")
_PFAD = re.compile(r"/(?![/\\])[^\s#\\\x00-\x1f\x7f]{0,199}")


def kennung(eintrag):
    """Woran die Erlaubnis hängt: am Repository, ohne Repository am Ordner."""
    repo = str(eintrag.get("repo") or "").lower()
    return "repo:" + repo if repo else "ordner:" + str(eintrag.get("ordner") or "")


def angaben(info):
    """Was die App unter /api/info zur Anmeldung nennt, geprüft. None, wenn sie nichts (Gültiges) nennt."""
    if not isinstance(info, dict) or not isinstance(info.get("anmeldung"), dict):
        return None
    name, wunsch = info.get("app"), info["anmeldung"]
    if not isinstance(info.get("zentrale"), int) or info["zentrale"] < 1 or not isinstance(name, str) or not _NAME.fullmatch(name):
        return None
    ergebnis = {"app": name}
    for seite in ("lehrkraft", "schueler"):
        pfad = wunsch.get(seite)
        if pfad is None or pfad == "":
            continue
        if not isinstance(pfad, str) or not _PFAD.fullmatch(pfad):
            return None
        ergebnis[seite] = pfad
    if len(ergebnis) == 1:
        return None
    # Die Namensliste gibt es nur im Schlüssel eines Kindes
    ergebnis["namensliste"] = wunsch.get("namensliste") is True and "schueler" in ergebnis
    return ergebnis


def umfang(wunsch):
    """Der Umfang als Ja/Nein, ohne Adressen: Ändert die App nur eine Adresse, bleibt er gleich."""
    return {u: bool((wunsch or {}).get(u)) for u in UMFANG}


def erlaubt(werte, eintrag):
    """Der erlaubte Umfang für diese App oder None."""
    gemerkt = werte.get(WERT)
    if not isinstance(gemerkt, dict) or gemerkt.get("fuer") != kennung(eintrag):
        return None
    return umfang(gemerkt)


def anmeldung(werte, eintrag):
    """Wie „zentrale_anmeldung“ im Katalog, solange die App noch nicht gefragt ist (ohne Adressen)."""
    umfang_ = erlaubt(werte, eintrag)
    return {"umgebung": UMGEBUNG, "erlaubt": umfang_} if umfang_ else None


def einsetzen(anmeldung_, wunsch):
    """Name und Adressen der laufenden App eintragen, höchstens im erlaubten Umfang."""
    darf = anmeldung_["erlaubt"]
    anmeldung_["app"] = wunsch["app"]
    for seite in ("lehrkraft", "schueler"):
        anmeldung_[seite] = wunsch.get(seite) if darf[seite] else None
    anmeldung_["namensliste"] = wunsch["namensliste"] and darf["namensliste"]


def will_mehr(darf, wunsch):
    return any(wert and not darf[u] for u, wert in umfang(wunsch).items())
