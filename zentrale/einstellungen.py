"""Einstellungen der Apps: Ordner finden, Werte lesen und schreiben, Port."""

import hashlib
import os
import secrets
import shutil
import subprocess
import unicodedata

from . import dateien, katalog


def pfad_bereinigen(text):
    """Windows „Als Pfad kopieren“ setzt Anführungszeichen drumherum."""
    text = (text or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return os.path.abspath(os.path.expanduser(text)) if text else ""


def ordner_suchen(app, suchorte):
    """Sucht den Ordner einer eingebauten App in den üblichen Orten.

    Gefunden wird z. B. „zeitstrahl-werkstatt“ oder „zeitstrahl-werkstatt-main“
    (so heißt der Ordner aus „Download ZIP“) neben der Zentrale oder in apps/.
    """
    namen = {n.lower() for n in app.get("ordnernamen", [])}
    for ort in suchorte:
        try:
            eintraege = sorted(os.listdir(ort))
        except OSError:
            continue
        for eintrag in eintraege:
            pfad = os.path.join(ort, eintrag)
            if not os.path.isdir(pfad):
                continue
            klein = eintrag.lower()
            basis = klein[:-5] if klein.endswith("-main") else klein
            basis = basis.split("-v")[0] if basis.split("-v")[0] in namen else basis
            if basis in namen and ist_app_ordner(app, pfad):
                return pfad
    return None


def ist_app_ordner(app, pfad):
    if not pfad or not os.path.isdir(pfad):
        return False
    if app.get("erkennung"):
        return os.path.exists(os.path.join(pfad, app["erkennung"]))
    if app["id"] == "netzwerkstatt":
        return (os.path.exists(os.path.join(pfad, app["programm"]()))
                or os.path.exists(os.path.join(pfad, "go.mod")))
    return True


def app_ordner(app, konfig, suchorte):
    """Der Ordner der App: eingetragen, fest (eigene Apps) oder gesucht."""
    if app.get("ordner_fest"):
        return pfad_bereinigen(app["ordner_fest"])
    werte = konfig.app_werte(app["id"])
    if werte.get("ordner"):
        return os.path.abspath(os.path.expanduser(werte["ordner"]))
    gefunden = ordner_suchen(app, suchorte)
    if gefunden:
        konfig.app_setzen(app["id"], ordner=gefunden)
    return gefunden


def _datei(app, ordner, ort):
    if ort[0] == "env":
        return os.path.join(ordner, ".env")
    return os.path.join(ordner, app["einstellungen_datei"])


def wert_lesen(app, ordner, konfig, ort):
    art = ort[0]
    if art == "zentrale":
        return konfig.app_werte(app["id"]).get(ort[1])
    if art == "fest":
        return ort[1]
    if not ordner:
        return None
    text = dateien.lesen(_datei(app, ordner, ort))
    if text is None:
        return None
    if art == "ini":
        return dateien.ini_lesen(text).get((ort[1], ort[2].lower()))
    if art == "env":
        return dateien.env_lesen(text).get(ort[1])
    if art == "txt":
        return dateien.txt_lesen(text).get(ort[1].lower())
    raise ValueError(art)


def port(app, ordner, konfig):
    if app.get("art") != "server":
        return None
    try:
        return int(wert_lesen(app, ordner, konfig, app["port"]) or app["standard_port"])
    except (TypeError, ValueError):
        return app["standard_port"]


def port_umziehen(app, ordner, konfig):
    """Einmal je App: alten Standardport (oder keinen) auf das neue Schema setzen.

    Die Apps lesen ihren Port selbst aus ihren Einstellungsdateien. Fehlt er dort,
    nehmen sie ihren eigenen Standard (z. B. 8000 beim Wettbewerb), den die
    Zentrale inzwischen selbst nutzt. Deshalb schreibt die Zentrale den Port
    hinein. Ein selbst gewählter anderer Port bleibt, wie er ist.
    Gibt True zurück, wenn etwas geändert wurde.
    """
    if app.get("eigene") or app.get("art") != "server" or app["id"] not in katalog.ALTE_PORTS:
        return False
    if konfig.app_werte(app["id"]).get("port_umgezogen"):
        return False
    if app["port"][0] != "zentrale" and not (ordner and ist_app_ordner(app, ordner)):
        return False  # noch nicht installiert, später nachholen
    alt = wert_lesen(app, ordner, konfig, app["port"])
    geaendert = False
    try:
        alt_zahl = int(alt) if alt not in (None, "") else None
    except (TypeError, ValueError):
        alt_zahl = -1  # unlesbar: nicht anfassen
    if alt_zahl is None or alt_zahl == katalog.ALTE_PORTS[app["id"]]:
        if app["port"][0] == "zentrale":
            konfig.app_setzen(app["id"], port=None)  # dann gilt standard_port
        else:
            speichern(app, ordner, konfig, {"port": app["standard_port"]})
        geaendert = alt_zahl is not None or app["port"][0] != "zentrale"
    konfig.app_setzen(app["id"], port_umgezogen=True)
    return geaendert


def naechster_freier_port(belegt):
    """Vorschlag für eine neue App: 8500, 8600, … der erste freie Hunderter."""
    port = katalog.ERSTER_EIGENER_PORT
    while port in belegt and port + katalog.PORT_SCHRITT <= 65535:
        port += katalog.PORT_SCHRITT
    return port


def zeitstrahl_hash(passwort):
    """Wie crypto.scryptSync(pw.normalize('NFC'), salt, 32) in server.js.

    Node nimmt den Salt als Text, also die Bytes der Hex-Zeichen.
    """
    salt = secrets.token_hex(16)
    passwort = unicodedata.normalize("NFC", passwort)
    if hasattr(hashlib, "scrypt"):
        schluessel = hashlib.scrypt(passwort.encode("utf-8"), salt=salt.encode("ascii"),
                                    n=16384, r=8, p=1, dklen=32).hex()
    else:
        # Das Python von Apple (/usr/bin/python3) kann kein scrypt. Node.js gibt es
        # für die Zeitstrahl-Werkstatt ohnehin, also rechnet Node den Hash aus.
        node = shutil.which("node")
        if not node:
            raise ValueError("Für dieses Passwort wird Node.js gebraucht. " + katalog.node_hinweis())
        js = ("let d='';process.stdin.on('data',c=>d+=c).on('end',()=>process.stdout.write("
              "require('crypto').scryptSync(d,process.argv[1],32).toString('hex')))")
        ergebnis = subprocess.run([node, "-e", js, salt], input=passwort, capture_output=True,
                                  text=True, encoding="utf-8", timeout=30, check=False)
        schluessel = ergebnis.stdout.strip()
        if ergebnis.returncode != 0 or len(schluessel) != 64:
            raise ValueError("Das Passwort konnte nicht gespeichert werden.")
    return f"scrypt:{salt}:{schluessel}"


def formular(app, ordner, konfig):
    """Die Felder fürs Formular mit den aktuellen Werten. Passwörter nie."""
    felder = []
    for feld in app.get("felder", []):
        eintrag = {k: feld[k] for k in ("name", "titel", "art") if k in feld}
        wert = wert_lesen(app, ordner, konfig, feld["ort"])
        if feld["art"] == "passwort":
            eintrag["gesetzt"] = bool(wert) and wert != "aus"
            eintrag["wert"] = ""
        elif feld["art"] == "janein":
            eintrag["wert"] = (wert or "ja").strip().lower() in ("ja", "true", "1", "yes")
        elif feld["name"] == "port" and not wert:
            eintrag["wert"] = app.get("standard_port")
        else:
            eintrag["wert"] = wert or ""
        felder.append(eintrag)
    return felder


def speichern(app, ordner, konfig, eingaben):
    """Schreibt die geänderten Werte in die Dateien der App bzw. zentrale.ini."""
    je_datei = {}
    zentrale = {}
    for feld in app.get("felder", []):
        if feld["name"] not in eingaben:
            continue
        roh = eingaben[feld["name"]]
        art = feld["art"]
        if art == "passwort":
            roh = str(roh or "")
            if not roh:
                continue  # leer = unverändert
            if len(roh) < feld.get("min", 1):
                raise ValueError(f"{feld['titel']}: mindestens {feld.get('min')} Zeichen.")
            wert = zeitstrahl_hash(roh) if feld.get("hash") == "scrypt" else roh
        elif art == "zahl":
            try:
                wert = int(roh)
            except (TypeError, ValueError):
                raise ValueError(f"{feld['titel']}: bitte eine Zahl eintragen.") from None
            if not 1 <= wert <= 65535:
                raise ValueError(f"{feld['titel']}: eine Zahl zwischen 1 und 65535.")
            wert = str(wert)
        elif art == "janein":
            wert = "ja" if roh in (True, "ja", "true", "1", 1) else "nein"
        else:
            wert = str(roh or "").strip()
            if "\n" in wert or "\r" in wert:
                raise ValueError(f"{feld['titel']}: bitte nur eine Zeile.")
        ort = feld["ort"]
        if ort[0] == "zentrale":
            zentrale[ort[1]] = wert if wert != "" else None
            continue
        if not ordner:
            raise ValueError("Der Ordner der App ist nicht eingetragen.")
        if ort[0] == "env":
            if art in ("passwort", "text"):
                wert = dateien.env_wert(wert) if wert else None  # leer = Zeile entfernen
            je_datei.setdefault(("env", _datei(app, ordner, ort)), {})[ort[1]] = wert
        elif ort[0] == "ini":
            je_datei.setdefault(("ini", _datei(app, ordner, ort)), {})[(ort[1], ort[2])] = wert
        else:
            je_datei.setdefault(("txt", _datei(app, ordner, ort)), {})[ort[1]] = wert

    for (format_, pfad), werte in je_datei.items():
        text = dateien.lesen(pfad)
        if format_ == "env" and text is None:
            text = _neue_env(ordner)
        if format_ == "env":
            neu = dateien.env_setzen(text, werte)
        elif format_ == "ini":
            neu = dateien.ini_setzen(text, werte)
        else:
            neu = dateien.txt_setzen(text, werte)
        dateien.sicher_schreiben(pfad, neu)
    if zentrale:
        konfig.app_setzen(app["id"], **zentrale)


def _neue_env(ordner):
    """Eine .env für die Challenge-Plattform wie ihr starter.py sie anlegt."""
    vorlage = dateien.lesen(os.path.join(ordner, ".env.example")) or ""
    return dateien.env_setzen(vorlage, {"SECRET_KEY": secrets.token_hex(32),
                                        "PORT": str(katalog.NACH_ID["challenge-plattform"]["standard_port"])})


def startbereit(app, ordner, konfig):
    """Fehlt noch etwas, das nur die Lehrkraft eintragen kann? Text oder None."""
    if app["id"] == "challenge-plattform":
        werte = dateien.env_lesen(dateien.lesen(os.path.join(ordner, ".env")) or "")
        pw = werte.get("ADMIN_PASSWORD", "")
        if not pw or pw.startswith("change-this") or pw.startswith("dein-"):
            return "Bitte zuerst unter „Einstellungen“ ein Admin-Passwort festlegen."
    if app["id"] == "zeitstrahl-werkstatt":
        werte = dateien.txt_lesen(dateien.lesen(os.path.join(ordner, "einstellungen.txt")) or "")
        if "passwort" not in werte:
            # Sonst fragt der Server im Fenster nach, das es hier nicht gibt.
            text = dateien.lesen(os.path.join(ordner, "einstellungen.txt"))
            if text is None:
                text = ("# Einstellungen für den Klassenserver der Zeitstrahl-Werkstatt\n"
                        f"port = {app['standard_port']}\n")
            dateien.sicher_schreiben(os.path.join(ordner, "einstellungen.txt"),
                                     dateien.txt_setzen(text, {"passwort": "aus"}))
    return None
