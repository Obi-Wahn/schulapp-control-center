#!/usr/bin/python3 -I
"""WLAN des Raspberry Pi verwalten (NetworkManager), ausgelöst aus der Verwaltung.

Diese Datei läuft NICHT aus dem Ordner der Zentrale. pi-einrichten.sh kopiert sie
nach /usr/local/sbin/schulapp-wlan (gehört root, nur root darf sie ändern). Die
sudo-Regel erlaubt der Zentrale nur diese vier Aufrufe:

    schulapp-wlan status       verbundenes Netz und gemerkte Netze
    schulapp-wlan suchen       dazu die Netze in der Nähe
    schulapp-wlan verbinden    mit einem Netz verbinden, sonst zurück ins alte
    schulapp-wlan entfernen    ein gemerktes Netz vergessen

Angaben (Name des Netzes, Passwort) kommen als JSON über die Standardeingabe, damit
das Passwort nie in der Prozessliste oder im Protokoll von sudo steht. Die Antwort
ist JSON auf der Standardausgabe. Nur Python-Standardbibliothek.
"""

import json
import os
import re
import subprocess
import sys
import uuid

NMCLI = "/usr/bin/nmcli"
PROFILE = "/etc/NetworkManager/system-connections"
VORSILBE = "schulapp-"  # so heißen die Dateien der hier angelegten Netze
WARTEN = 45  # Sekunden bis „klappt nicht“
AKTIONEN = ("status", "suchen", "verbinden", "entfernen")
UMGEBUNG = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
UUID = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")


class Fehler(Exception):
    """Fehler mit einem Text für die Lehrkraft."""


def nmcli(*teile, warten=30):
    """Führt nmcli aus. Gibt (Rückgabewert, Ausgabe, Fehlertext)."""
    try:
        lauf = subprocess.run([NMCLI, *teile], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", env=UMGEBUNG, timeout=warten)
    except subprocess.TimeoutExpired:
        return 3, "", "Timeout"
    except OSError as fehler:
        raise Fehler(f"NetworkManager (nmcli) lässt sich nicht aufrufen: {fehler}")
    return lauf.returncode, lauf.stdout, lauf.stderr


def felder(zeile):
    """Eine Zeile von „nmcli -t“ zerlegen: Doppelpunkte in Werten stehen dort als „\\:“."""
    teile, wert, i = [], "", 0
    while i < len(zeile):
        if zeile[i] == "\\" and i + 1 < len(zeile):
            wert += zeile[i + 1]
            i += 2
            continue
        if zeile[i] == ":":
            teile.append(wert)
            wert = ""
        else:
            wert += zeile[i]
        i += 1
    return teile + [wert]


def tabelle(*teile, warten=30):
    code, text, fehler = nmcli("-t", *teile, warten=warten)
    if code != 0:
        raise Fehler("NetworkManager antwortet nicht: " + (fehler.strip() or f"Fehler {code}"))
    return [felder(zeile) for zeile in text.splitlines() if zeile]


# ---------- Ablesen ----------

def art(sicherheit):
    """Aus der Spalte SECURITY: offen, passwort, wpa3 (nur WPA3) oder nicht_moeglich."""
    worte = set(sicherheit.split()) - {"--"}
    if not worte or worte == {"OWE-TM"}:
        return "offen"
    if "802.1X" in worte or "WEP" in worte or "OWE" in worte:
        return "nicht_moeglich"
    if worte & {"WPA1", "WPA2"}:
        return "passwort"
    return "wpa3" if "WPA3" in worte else "nicht_moeglich"


def karten():
    """(WLAN-Karte oder None, True bei angeschlossenem LAN-Kabel mit Verbindung)."""
    wlan, lan = None, False
    for name, typ, zustand in tabelle("-f", "DEVICE,TYPE,STATE", "device", "status"):
        if typ == "wifi" and wlan is None:
            wlan = name
        elif typ == "ethernet" and zustand == "connected":
            lan = True
    return wlan, lan


def eigenschaften(kennung):
    # In dieser Ansicht schützt nmcli Doppelpunkte nicht: „feld:wert“, der Wert steht roh da
    code, text, _ = nmcli("-t", "-f", "connection.id,802-11-wireless.ssid,802-11-wireless.mode", "-e", "no",
                          "connection", "show", "uuid", kennung)
    return dict(z.split(":", 1) for z in text.splitlines() if ":" in z) if code == 0 else {}


def gemerkte():
    """Alle gespeicherten WLANs; „aktiv“ ist das gerade benutzte."""
    netze = []
    for kennung, typ, aktiv in tabelle("-f", "UUID,TYPE,ACTIVE", "connection", "show"):
        if typ != "802-11-wireless":
            continue
        werte = eigenschaften(kennung)
        if werte.get("802-11-wireless.mode") in ("ap", "adhoc", "mesh"):
            continue  # eigener Hotspot, kein Netz zum Beitreten
        netze.append({"uuid": kennung, "name": werte.get("connection.id", ""),
                      "ssid": werte.get("802-11-wireless.ssid", ""), "aktiv": aktiv == "yes"})
    return sorted(netze, key=lambda n: (not n["aktiv"], n["ssid"].lower()))


def adressen(karte):
    zeilen = tabelle("-g", "IP4.ADDRESS", "device", "show", karte)
    return [a.strip().split("/")[0] for zeile in zeilen for a in ":".join(zeile).split("|") if a.strip()]


def status():
    karte, lan = karten()
    if not karte:
        return {"karte": None, "lan": lan, "an": False, "adressen": [], "gemerkt": []}
    an = tabelle("radio", "wifi")[0][0] == "enabled"
    return {"karte": karte, "lan": lan, "an": an, "adressen": adressen(karte), "gemerkt": gemerkte()}


def netze_lesen(zeilen):
    """Je Netzname nur der stärkste Sender, der stärkste zuerst. Versteckte ohne Namen fallen weg."""
    beste = {}
    for in_use, ssid, ssid_hex, signal, sicherheit in zeilen:
        if not ssid or not ssid_hex.strip("0"):
            continue
        netz = {"ssid": ssid, "ssid_hex": ssid_hex, "signal": int(signal or 0), "art": art(sicherheit),
                "aktiv": in_use == "*"}
        alt = beste.get(ssid_hex)
        if alt:
            netz["aktiv"] = netz["aktiv"] or alt["aktiv"]
            if alt["signal"] >= netz["signal"]:
                alt["aktiv"] = netz["aktiv"]
                continue
        beste[ssid_hex] = netz
    return sorted(beste.values(), key=lambda n: (not n["aktiv"], -n["signal"], n["ssid"].lower()))


def suchen():
    stand = status()
    if not stand["karte"] or not stand["an"]:
        return dict(stand, netze=[])
    abfrage = ["-f", "IN-USE,SSID,SSID-HEX,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", stand["karte"], "--rescan"]
    try:
        zeilen = tabelle(*abfrage, "yes", warten=40)
    except Fehler:
        zeilen = tabelle(*abfrage, "no")  # gerade erst gesucht: die bekannte Liste reicht
    return dict(stand, netze=netze_lesen(zeilen))


# ---------- Verbinden ----------

def maskiert(text):
    """Text für eine .nmconnection-Datei (Format GKeyFile)."""
    for zeichen, ersatz in (("\\", "\\\\"), (" ", "\\s"), ("\t", "\\t"), ("\n", "\\n"), ("\r", "\\r")):
        text = text.replace(zeichen, ersatz)
    return text


def profil_text(kennung, karte, ssid, passwort, sicherheit, versteckt, automatisch):
    name = re.sub(r"[\x00-\x1f\x7f]", "", ssid.decode("utf-8", "replace")).strip() or "WLAN"
    zeilen = ["[connection]", f"id={maskiert(name)}", f"uuid={kennung}", "type=wifi", f"interface-name={karte}",
              f"autoconnect={'true' if automatisch else 'false'}", "", "[wifi]", "mode=infrastructure",
              "ssid=" + "".join(f"{b};" for b in ssid)]
    if versteckt:
        zeilen.append("hidden=true")
    if sicherheit != "offen":
        # wpa-psk gilt für WPA2 und gemischte Netze; auf dem Pi 4 lief ein gemischtes Netz nur so
        zeilen += ["", "[wifi-security]", f"key-mgmt={'sae' if sicherheit == 'wpa3' else 'wpa-psk'}",
                   f"psk={maskiert(passwort)}"]
    # may-fail=false: Ohne IPv4-Adresse gilt die Verbindung als gescheitert
    return "\n".join(zeilen + ["", "[ipv4]", "method=auto", "may-fail=false", "", "[ipv6]", "method=auto", ""])


def profil_datei(kennung):
    return os.path.join(PROFILE, f"{VORSILBE}{kennung}.nmconnection")


def profil_schreiben(kennung, text):
    pfad = profil_datei(kennung)
    tmp = os.path.join(PROFILE, f".{VORSILBE}{kennung}.tmp")
    if os.path.exists(tmp):
        os.unlink(tmp)
    # Von Anfang an nur für root lesbar, das Passwort steht darin
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as datei:
        datei.write(text)
    os.replace(tmp, pfad)
    code, _, fehler = nmcli("connection", "load", pfad)
    if code != 0 or "could not load" in fehler.lower():  # dabei meldet nmcli trotzdem 0
        raise Fehler("NetworkManager nimmt das Netz nicht an: " + (fehler.strip() or f"Fehler {code}"))


def profil_loeschen(kennung):
    nmcli("connection", "delete", "uuid", kennung)
    if os.path.exists(profil_datei(kennung)):
        os.unlink(profil_datei(kennung))
        nmcli("connection", "reload")


def grund(code, text):
    """Verständlicher Grund aus der Fehlermeldung von nmcli."""
    klein = text.lower()
    if "secrets were required" in klein or "802.1x supplicant" in klein:
        return "Das Passwort stimmt wahrscheinlich nicht."
    if "network could not be found" in klein or "no network with ssid" in klein or "no suitable" in klein:
        return "Das Netz ist gerade nicht in Reichweite, oder der Name stimmt nicht."
    if "ip configuration" in klein or "dhcp" in klein:
        return "Das Netz hat dem Gerät keine Adresse gegeben."
    if code == 3 or "timeout" in klein:
        return f"Das Netz hat nach {WARTEN} Sekunden nicht geantwortet."
    return "Die Verbindung kam nicht zustande."


def verbunden(kennung):
    return any(n["uuid"] == kennung and n["aktiv"] for n in gemerkte())


def hoch(kennung, karte):
    return nmcli("-w", str(WARTEN), "connection", "up", "uuid", kennung, "ifname", karte, warten=WARTEN + 10)


def ssid_aus(daten):
    if daten.get("ssid_hex"):
        try:
            ssid = bytes.fromhex(str(daten["ssid_hex"]))
        except ValueError:
            raise Fehler("Der Name des Netzes ist ungültig.")
    else:
        ssid = str(daten.get("ssid") or "").encode("utf-8")
    if not 1 <= len(ssid) <= 32:
        raise Fehler("Der Name eines WLANs hat 1 bis 32 Zeichen.")
    return ssid


def passwort_pruefen(passwort):
    if re.fullmatch(r"[0-9A-Fa-f]{64}", passwort) or re.fullmatch(r"[\x20-\x7e]{8,63}", passwort):
        return passwort
    raise Fehler("Ein WLAN-Passwort hat 8 bis 63 Zeichen, ohne Umlaute und Sonderzeichen wie €.")


def verbinden(daten):
    """Neues Netz ({ssid/ssid_hex, art, passwort, versteckt}) oder gemerktes ({uuid})."""
    karte, _ = karten()
    if not karte:
        raise Fehler("Dieses Gerät hat kein WLAN.")
    bekannt = gemerkte()
    vorher = next((n for n in bekannt if n["aktiv"]), None)
    kennung = str(daten.get("uuid") or "")
    neu = not kennung
    if neu:
        ssid = ssid_aus(daten)
        sicherheit = daten.get("art")
        if sicherheit not in ("offen", "passwort", "wpa3"):
            raise Fehler("Mit dieser Art von WLAN kann sich die Zentrale nicht verbinden.")
        passwort = "" if sicherheit == "offen" else passwort_pruefen(str(daten.get("passwort") or ""))
        kennung = str(uuid.uuid4())
        angaben = (kennung, karte, ssid, passwort, sicherheit, bool(daten.get("versteckt")))
    elif kennung not in [n["uuid"] for n in bekannt]:
        raise Fehler("Dieses Netz ist nicht mehr gespeichert.")
    try:
        if neu:
            # Erst wenn es geklappt hat, verbindet sich der Pi künftig von selbst damit
            profil_schreiben(kennung, profil_text(*angaben, automatisch=False))
        code, text, fehler = hoch(kennung, karte)
        if code != 0:
            raise Fehler(grund(code, text + fehler))
        if neu:
            profil_schreiben(kennung, profil_text(*angaben, automatisch=True))
    except Fehler as fehler:
        if neu:
            profil_loeschen(kennung)
        raise Fehler(f"{fehler} {zurueck(vorher, karte)}".strip())
    if neu:
        # Ein früher hier angelegtes Netz gleichen Namens (altes Passwort) ist damit ersetzt.
        # Von Hand angelegte bleiben, sie können eigene Einstellungen haben.
        name = ssid.decode("utf-8", "replace")
        for n in bekannt:
            if n["ssid"] == name and os.path.exists(profil_datei(n["uuid"])):
                profil_loeschen(n["uuid"])
    return status()


def zurueck(vorher, karte):
    """Ins vorherige Netz zurück. Gibt den Satz dazu für die Meldung."""
    if not vorher:
        return ""
    if not verbunden(vorher["uuid"]) and hoch(vorher["uuid"], karte)[0] != 0:
        return f"Auch die Rückkehr ins Netz „{vorher['ssid']}“ hat nicht geklappt."
    return f"Das Gerät ist wieder im Netz „{vorher['ssid']}“."


def entfernen(daten):
    kennung = str(daten.get("uuid") or "")
    netz = next((n for n in gemerkte() if n["uuid"] == kennung), None) if UUID.match(kennung) else None
    if not netz:
        raise Fehler("Dieses Netz ist nicht mehr gespeichert.")
    if netz["aktiv"]:
        raise Fehler("Mit diesem Netz ist das Gerät gerade verbunden. Verbinde es zuerst mit einem anderen.")
    code, _, fehler = nmcli("connection", "delete", "uuid", kennung)
    if code != 0:
        raise Fehler("Das Netz ließ sich nicht entfernen: " + fehler.strip())
    return status()


def main(argumente):
    if len(argumente) != 1 or argumente[0] not in AKTIONEN:
        print("Aufruf: schulapp-wlan " + "|".join(AKTIONEN), file=sys.stderr)
        return 2
    if getattr(os, "geteuid", lambda: -1)() != 0:  # unter Windows gibt es kein geteuid
        print("Läuft nur als root (über die sudo-Regel der Zentrale).", file=sys.stderr)
        return 2
    try:
        if argumente[0] in ("status", "suchen"):
            antwort = status() if argumente[0] == "status" else suchen()
        else:
            try:
                daten = json.loads(sys.stdin.read(10000))
            except ValueError:
                daten = None
            if not isinstance(daten, dict):
                raise Fehler("Ungültige Angaben.")
            antwort = verbinden(daten) if argumente[0] == "verbinden" else entfernen(daten)
    except Fehler as fehler:
        antwort = {"fehler": str(fehler)}
    print(json.dumps(antwort))
    return 1 if "fehler" in antwort else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
