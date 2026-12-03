"""Einstellungsdateien der Apps lesen und ändern, ohne Kommentare zu verlieren.

Die Apps haben drei Formate:
- ini  (Scratch-Anleitungen):   [Abschnitt] und darunter „schluessel = wert“
- env  (Coding-Wettbewerb):     SCHLUESSEL=wert, Werte evtl. in Anführungszeichen
- txt  (Zeitstrahl-Werkstatt):  „schluessel = wert“, # für Kommentare

Geändert werden immer nur die Zeilen der betroffenen Schlüssel. Fehlt ein
Schlüssel, kommt er ans Ende (bei ini ans Ende seines Abschnitts).
"""

import os
import re
import tempfile

UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"})


def ohne_umlaute(text):
    return text.translate(UMLAUTE)


def sicher_schreiben(pfad, text):
    """Schreibt erst in eine Hilfsdatei und tauscht dann aus.

    So bleibt die Datei vollständig, auch wenn mittendrin etwas schiefgeht.
    """
    ordner = os.path.dirname(os.path.abspath(pfad))
    os.makedirs(ordner, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=ordner)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as datei:
            datei.write(text)
        os.replace(tmp, pfad)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def lesen(pfad):
    try:
        with open(pfad, encoding="utf-8-sig") as datei:
            return datei.read()
    except FileNotFoundError:
        return None


def _ohne_anfuehrung(wert):
    wert = wert.strip()
    if len(wert) >= 2 and wert[0] == wert[-1] and wert[0] in "'\"":
        return wert[1:-1]
    return wert


# ---------- ini ----------

_ABSCHNITT = re.compile(r"^\s*\[([^\]]+)\]\s*$")


def ini_lesen(text):
    werte, abschnitt = {}, None
    for zeile in (text or "").splitlines():
        m = _ABSCHNITT.match(zeile)
        if m:
            abschnitt = m.group(1).strip()
            continue
        if abschnitt is None or zeile.lstrip().startswith(("#", ";")) or "=" not in zeile:
            continue
        name, wert = zeile.split("=", 1)
        werte[(abschnitt, name.strip().lower())] = wert.strip()
    return werte


def ini_setzen(text, neue_werte):
    """neue_werte: {(abschnitt, schluessel): wert}"""
    zeilen = (text or "").splitlines()
    offen = dict(neue_werte)
    ergebnis, abschnitt = [], None

    def rest_einfuegen(fuer):
        # Fehlende Schlüssel dieses Abschnitts vor die Leerzeilen am Ende setzen
        neu = [f"{s} = {w}" for (a, s), w in list(offen.items()) if a == fuer]
        if not neu:
            return
        for (a, s) in [k for k in offen if k[0] == fuer]:
            del offen[(a, s)]
        einfuege = len(ergebnis)
        while einfuege > 0 and not ergebnis[einfuege - 1].strip():
            einfuege -= 1
        ergebnis[einfuege:einfuege] = neu

    for zeile in zeilen:
        m = _ABSCHNITT.match(zeile)
        if m:
            rest_einfuegen(abschnitt)
            abschnitt = m.group(1).strip()
        elif abschnitt is not None and "=" in zeile and not zeile.lstrip().startswith(("#", ";")):
            name = zeile.split("=", 1)[0].strip()
            schluessel = (abschnitt, name.lower())
            treffer = [k for k in neue_werte if (k[0], k[1].lower()) == schluessel]
            if treffer:
                zeile = f"{name} = {neue_werte[treffer[0]]}"
                offen.pop(treffer[0], None)
        ergebnis.append(zeile)
    rest_einfuegen(abschnitt)
    for fehlend in sorted({a for a, _ in offen}):
        ergebnis += ["", f"[{fehlend}]"]
        ergebnis += [f"{s} = {w}" for (a, s), w in offen.items() if a == fehlend]
    return "\n".join(ergebnis) + "\n"


# ---------- env ----------

def env_lesen(text):
    werte = {}
    for zeile in (text or "").splitlines():
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#") or "=" not in zeile:
            continue
        name, wert = zeile.split("=", 1)
        werte[name.strip()] = _ohne_anfuehrung(wert)
    return werte


def env_setzen(text, neue_werte):
    """Wert None entfernt die Zeile (dann gilt der Standard der App)."""
    zeilen, gesetzt = [], set()
    for zeile in (text or "").splitlines():
        name = zeile.split("=", 1)[0].strip()
        if "=" in zeile and not zeile.lstrip().startswith("#") and name in neue_werte:
            gesetzt.add(name)
            if neue_werte[name] is None:
                continue
            zeile = f"{name}={neue_werte[name]}"
        zeilen.append(zeile)
    zeilen += [f"{n}={w}" for n, w in neue_werte.items() if n not in gesetzt and w is not None]
    return "\n".join(zeilen) + "\n"


def env_wert(wert):
    """Wert für die .env der Challenge-Plattform (python-dotenv, wörtlich)."""
    if "'" in wert or "${" in wert or "\n" in wert:
        raise ValueError("Der Wert darf kein ' und kein ${ enthalten.")
    return f"'{wert}'"


# ---------- txt ----------

def txt_lesen(text):
    werte = {}
    for zeile in (text or "").splitlines():
        zeile = zeile.split("#", 1)[0]
        if "=" not in zeile:
            continue
        name, wert = zeile.split("=", 1)
        werte[name.strip().lower()] = wert.strip()
    return werte


def txt_setzen(text, neue_werte):
    zeilen, gesetzt = [], set()
    for zeile in (text or "").splitlines():
        inhalt = zeile.split("#", 1)[0]
        name = inhalt.split("=", 1)[0].strip().lower()
        if "=" in inhalt and name in neue_werte:
            zeile = f"{name} = {neue_werte[name]}"
            gesetzt.add(name)
        zeilen.append(zeile)
    zeilen += [f"{n} = {w}" for n, w in neue_werte.items() if n not in gesetzt]
    return "\n".join(zeilen) + "\n"
