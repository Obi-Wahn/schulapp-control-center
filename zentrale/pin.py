"""Lehrkraft-PIN selbst ergänzter Server-Programme einrichten und zurücksetzen.

Manche Apps (z. B. die DigiLernbühne) speichern ihre PIN nur als Hash und bieten
dafür Befehle mit maschinenlesbarer Ausgabe an:

    programm -daten <Ordner> -pin-status -json   {"ok":true,"action":"status","pin_set":true}
    programm -daten <Ordner> -neue-pin -json     {"ok":true,"action":"new","pin":"042137"}
    programm -daten <Ordner> -pin-stdin -json    PIN als erste Zeile auf stdin, {"ok":true,"action":"set"}
    Fehler:                                      {"ok":false,"error":"…","error_code":"…"}

Die Zentrale erkennt das an der Hilfe des Programms („-h“), ohne etwas Besonderes
über die App zu wissen. Sie speichert keine PIN und schreibt keine ins Protokoll;
eine eigene PIN geht nur über stdin an die App, nie über die Kommandozeile.
"""

import json
import os
import re
import subprocess
import threading

BEFEHLE = ("-pin-status", "-neue-pin", "-pin-stdin", "-json")
MIN_LAENGE, MAX_LAENGE = 4, 64
VERALTET = ("Diese Version der App kann die PIN noch nicht über die Zentrale zurücksetzen. "
            "Bitte die App aktualisieren (Knopf „Aktualisieren“ auf ihrer Karte).")

_faehig_cache = {}  # (Programm, Änderungszeit) -> "json" | "alt" | None
_sperre = threading.Lock()


class PinFehler(ValueError):
    pass


def _ausfuehren(befehl, ordner, eingabe=None, zeitlimit=20):
    extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
    try:
        return subprocess.run(befehl, cwd=ordner, input=eingabe, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=zeitlimit, check=False,
                              stdin=None if eingabe is not None else subprocess.DEVNULL, **extra)
    except subprocess.TimeoutExpired:
        raise PinFehler("Die App hat nicht rechtzeitig geantwortet.") from None
    except OSError as fehler:
        raise PinFehler(f"Die App ließ sich nicht aufrufen: {fehler}") from None


def _hat_option(text, option):
    return re.search(r"(?<![\w-])-{1,2}" + re.escape(option.lstrip("-")) + r"(?![\w-])", text) is not None


def faehigkeit(programm):
    """„json“, wenn das Programm die PIN-Befehle mit JSON kennt, „alt“ bei nur „-pin“/„-neue-pin“, sonst None."""
    try:
        schluessel = (programm, os.path.getmtime(programm))
    except OSError:
        return None
    with _sperre:
        if schluessel in _faehig_cache:
            return _faehig_cache[schluessel]
    try:
        ergebnis = _ausfuehren([programm, "-h"], os.path.dirname(programm), zeitlimit=5)
        hilfe = (ergebnis.stdout or "") + (ergebnis.stderr or "")
    except PinFehler:
        return None  # nicht merken, später noch einmal fragen
    if all(_hat_option(hilfe, b) for b in BEFEHLE):
        art = "json"
    elif _hat_option(hilfe, "-pin") or _hat_option(hilfe, "-neue-pin"):
        art = "alt"
    else:
        art = None
    with _sperre:
        _faehig_cache[schluessel] = art
    return art


def daten_argumente(befehl):
    """Den Datenordner aus dem Startbefehl übernehmen („-daten X“ oder „-daten=X“), sonst nichts."""
    for i, teil in enumerate(befehl):
        m = re.match(r"^--?daten(?:=(.*))?$", teil)
        if m:
            if m.group(1) is not None:
                return ["-daten", m.group(1)]
            if i + 1 < len(befehl):
                return ["-daten", befehl[i + 1]]
    return []


def _json_befehl(programm, ordner, daten, befehl, eingabe=None):
    ergebnis = _ausfuehren([programm, *daten, befehl, "-json"], ordner, eingabe=eingabe)
    zeilen = [z for z in (ergebnis.stdout or "").splitlines() if z.strip().startswith("{")]
    try:
        antwort = json.loads(zeilen[-1]) if zeilen else None
    except ValueError:
        antwort = None
    if not isinstance(antwort, dict):
        if ergebnis.returncode == 2:
            raise PinFehler(VERALTET)
        raise PinFehler(f"Die App hat unerwartet geantwortet (Code {ergebnis.returncode}).")
    if not antwort.get("ok"):
        raise PinFehler(antwort.get("error") or "Die App hat die PIN nicht übernommen.")
    return antwort


def status(programm, ordner, daten):
    """True/False: Ist eine PIN gesetzt?"""
    return bool(_json_befehl(programm, ordner, daten, "-pin-status").get("pin_set"))


def zufall(programm, ordner, daten):
    """Neue Zufalls-PIN setzen lassen. Gibt sie zurück, damit die Verwaltung sie einmal zeigt."""
    pin = _json_befehl(programm, ordner, daten, "-neue-pin").get("pin")
    if not pin:
        raise PinFehler("Die App hat keine neue PIN genannt.")
    return str(pin)


def pruefen(pin):
    pin = str(pin or "")
    if "\n" in pin or "\r" in pin:
        raise PinFehler("Die PIN darf keinen Zeilenumbruch enthalten.")
    if not MIN_LAENGE <= len(pin) <= MAX_LAENGE:
        raise PinFehler(f"Die PIN muss {MIN_LAENGE} bis {MAX_LAENGE} Zeichen lang sein.")
    return pin


def eigene(programm, ordner, daten, pin):
    """Eigene PIN setzen, nur über stdin (nicht in der Prozessliste)."""
    _json_befehl(programm, ordner, daten, "-pin-stdin", eingabe=pruefen(pin) + "\n")
