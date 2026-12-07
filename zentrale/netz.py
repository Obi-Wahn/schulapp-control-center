"""Welche Adresse hat dieser Rechner im Schulnetz?

Die Schüler-Startseite zeigt diese Adresse als QR-Code. Sie darf nie
127.0.0.1 sein, denn das wäre auf jedem Tablet das Tablet selbst.

Erkennung in dieser Reihenfolge, ohne Internet:
1. Das Betriebssystem fragen, über welche Netzwerkkarte es fremde Adressen
   erreichen würde (Standard-Gateway oder private Netzbereiche).
2. Alle Netzwerkkarten durchgehen (Linux: „ip“ bzw. „hostname -I“,
   Mac: „ifconfig“, überall: Adressen zum Rechnernamen).
Private Adressen (192.168.x, 10.x, 172.16–31.x) werden bevorzugt;
127.x und 169.254.x (keine Adresse vom Router bekommen) nie angezeigt.
"""

import ipaddress
import platform
import re
import shutil
import socket
import subprocess
import threading
import time

# Fremde Ziele für die Routen-Frage. Es wird nichts gesendet (UDP ohne Daten).
PRUEFZIELE = ("8.8.8.8", "10.254.254.254", "172.31.255.254", "192.168.255.254", "100.64.0.1")
# Virtuelle Netzwerkkarten (Docker, VMs, VPN), die Schüler nie erreichen
VIRTUELL = re.compile(r"^(lo|docker|br-|veth|virbr|vmnet|vboxnet|tun|tap|wg|zt|tailscale|cni|flannel|podman)")
MERKEN = 30  # Sekunden; die Startseite fragt alle paar Sekunden

_sperre = threading.Lock()
_gemerkt = (0.0, [])


def brauchbar(adresse):
    """Kann ein Tablet im Schulnetz diese Adresse erreichen?"""
    try:
        ip = ipaddress.ip_address(adresse)
    except ValueError:
        return False
    return ip.version == 4 and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified
                                    or ip.is_multicast or ip.is_reserved)


def _rang(adresse):
    ip = ipaddress.ip_address(adresse)
    if ip in ipaddress.ip_network("192.168.0.0/16"):
        return 0
    if ip in ipaddress.ip_network("10.0.0.0/8"):
        return 1
    if ip in ipaddress.ip_network("172.16.0.0/12"):
        return 2
    return 3  # öffentlich oder 100.64.x (Carrier-NAT), nur wenn sonst nichts da ist


def _ueber_route():
    gefunden = []
    for ziel in PRUEFZIELE:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((ziel, 9))
                gefunden.append(s.getsockname()[0])
        except OSError:
            continue  # kein Weg dorthin (z. B. Netz ohne Gateway)
    return gefunden


def _befehl(*teile):
    if not shutil.which(teile[0]):
        return ""
    try:
        return subprocess.run(teile, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _linux_karten():
    ausgabe = _befehl("ip", "-4", "-o", "addr", "show")
    if ausgabe:
        gefunden = []
        for zeile in ausgabe.splitlines():
            # 2: eth0    inet 192.168.1.20/24 brd … scope global eth0
            teile = zeile.split()
            if len(teile) >= 4 and teile[2] == "inet" and not VIRTUELL.match(teile[1]):
                gefunden.append(teile[3].split("/")[0])
        return gefunden
    return _befehl("hostname", "-I").split()


def _mac_karten():
    gefunden, karte = [], ""
    for zeile in _befehl("ifconfig").splitlines():
        if zeile and not zeile[0].isspace():
            karte = zeile.split(":")[0]
        treffer = re.match(r"\s+inet (\d+\.\d+\.\d+\.\d+)", zeile)
        if treffer and not VIRTUELL.match(karte) and not karte.startswith(("utun", "bridge")):
            gefunden.append(treffer.group(1))
    return gefunden


def _ueber_namen():
    try:
        return [eintrag[4][0] for eintrag in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        return []


def _karten():
    system = platform.system()
    if system == "Linux":
        return _linux_karten()
    if system == "Darwin":
        return _mac_karten()
    return []


def suchen():
    """Alle brauchbaren Adressen, die beste zuerst."""
    ueber_route = [a for a in _ueber_route() if brauchbar(a)]
    karten = [a for a in _karten() + _ueber_namen() if brauchbar(a)]
    if ueber_route and karten:
        # Die Routen-Antwort kann ein VPN sein; nur nehmen, was auch eine echte Karte hat
        ueber_route = [a for a in ueber_route if a in karten] or ueber_route
    alle = []
    for adresse in sorted(ueber_route, key=_rang) + sorted(karten, key=_rang):
        if adresse not in alle:
            alle.append(adresse)
    return alle


def adressen(neu=False):
    """Wie suchen(), aber höchstens alle 30 Sekunden neu ermittelt."""
    global _gemerkt
    with _sperre:
        zeit, liste = _gemerkt
        if neu or time.monotonic() - zeit > MERKEN:
            liste = suchen()
            _gemerkt = (time.monotonic(), liste)
        return list(liste)


def beste():
    """Die Adresse für den QR-Code, oder None, wenn keine erkannt wurde."""
    liste = adressen()
    return liste[0] if liste else None


# „pi.local“, „192.168.10.20“, „schule.example:8080“ (ohne http:// und Pfad)
FEST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?(:\d{1,5})?$")


def feste_adresse_pruefen(text):
    """Eingabe der Lehrkraft säubern; leer heißt: automatisch erkennen."""
    text = (text or "").strip()
    text = re.sub(r"^https?://", "", text, flags=re.I).rstrip("/")
    if not text:
        return ""
    if not FEST.match(text):
        raise ValueError("Die feste Adresse sieht nicht richtig aus. Beispiel: 192.168.10.20 oder pi.local")
    rechner = text.rsplit(":", 1)[0] if ":" in text else text
    if rechner.lower() == "localhost" or (re.fullmatch(r"[\d.]+", rechner) and not brauchbar(rechner)):
        raise ValueError("Diese Adresse erreichen die Schüler-Geräte nicht. Bitte die Adresse im Schulnetz eintragen.")
    if ":" in text and not 0 < int(text.rsplit(":", 1)[1]) < 65536:
        raise ValueError("Der Port in der festen Adresse ist ungültig.")
    return text
