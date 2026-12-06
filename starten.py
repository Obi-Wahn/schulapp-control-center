"""Startet die Schulapp-Zentrale.

    python3 starten.py                 starten und die Verwaltung im Browser öffnen
    python3 starten.py --port 8071     anderer Port (Standard: 8070 bzw. zentrale-einstellungen.json)
    python3 starten.py --kein-browser  keinen Browser öffnen
    python3 starten.py --passwort      Passwort der Verwaltung im Terminal festlegen (z. B. am
                                       Raspberry Pi ohne Bildschirm) und beenden
    python3 starten.py --verwaltung-im-netz
                                       Verwaltung dauerhaft auch an anderen Geräten im Schulnetz
                                       erlauben (wie der Schalter in der Verwaltung)

Nur Standardbibliothek: Es muss nichts installiert werden außer Python 3.9 oder neuer.
"""

import argparse
import getpass
import os
import signal
import sys
import threading
import webbrowser

if sys.version_info < (3, 9):
    print("Die Zentrale braucht Python 3.9 oder neuer. Bitte von python.org installieren.")
    sys.exit(1)

BASIS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASIS)

from zentrale import server  # noqa: E402
from zentrale.konto import MIN_LAENGE  # noqa: E402
from zentrale.mitbeenden import Mitbeenden  # noqa: E402


def passwort_festlegen(zentrale, eingabe=None):
    """Fragt das Passwort der Verwaltung im Terminal ab. Gibt True zurück, wenn es gesetzt ist."""
    eingabe = eingabe or getpass.getpass
    print(f"\n  Neues Passwort für die Verwaltung (mindestens {MIN_LAENGE} Zeichen).")
    print("  Beim Tippen erscheint nichts, das ist so gewollt.\n")
    for _ in range(3):
        try:
            erstes = eingabe("  Passwort: ")
            zweites = eingabe("  Noch einmal: ")
        except (EOFError, KeyboardInterrupt):
            print("\n  Abgebrochen, das Passwort bleibt unverändert.")
            return False
        if erstes != zweites:
            print("  Die beiden Eingaben sind verschieden. Bitte noch einmal.\n")
            continue
        try:
            zentrale.konto.passwort_setzen(erstes)
        except ValueError as fehler:
            print(f"  {fehler}\n")
            continue
        print("  Das Passwort ist gespeichert.\n")
        return True
    print("  Das Passwort bleibt unverändert.")
    return False


def main(argumente=None):
    # Windows-Konsolen können nicht jedes Zeichen (✓, Umlaute in alten Codepages):
    # lieber ein Ersatzzeichen als ein Absturz.
    for strom in (sys.stdout, sys.stderr):
        if strom and hasattr(strom, "reconfigure"):
            strom.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Schulapp-Zentrale")
    parser.add_argument("--port", type=int, help="Port der Zentrale")
    parser.add_argument("--kein-browser", action="store_true", help="keinen Browser öffnen")
    parser.add_argument("--passwort", action="store_true",
                        help="Passwort der Verwaltung im Terminal festlegen und beenden")
    parser.add_argument("--verwaltung-im-netz", action="store_true",
                        help="Verwaltung dauerhaft auch an anderen Geräten im Schulnetz erlauben")
    args = parser.parse_args(argumente)

    zentrale = server.Zentrale(BASIS)
    if args.verwaltung_im_netz:
        zentrale.konfig.zentrale_setzen(verwaltung_im_netz=True)
        print("\n  Die Verwaltung ist jetzt auch an anderen Geräten im Schulnetz erreichbar.")
        print("  Abschalten lässt sich das in der Verwaltung unter „Zentrale“.")
    if args.passwort:
        sys.exit(0 if passwort_festlegen(zentrale) else 1)
    port = zentrale.port = args.port or zentrale.port
    try:
        httpd = server.erstellen(zentrale, port)
    except OSError:
        print(f"\nPort {port} ist schon belegt. Läuft die Zentrale schon in einem anderen Fenster?")
        print(f"Sonst mit einem anderen Port starten:  python3 starten.py --port {port + 1}\n")
        sys.exit(1)

    adresse = server.lan_adresse()
    print()
    print("  Schulapp-Zentrale läuft.")
    print(f"  Für die Schülerinnen und Schüler:  http://{adresse}:{port}/")
    if zentrale.konfig.zentrale.get("verwaltung_im_netz", False):
        print(f"  Verwaltung (auch im Schulnetz):    http://{adresse}:{port}/verwaltung")
        if not zentrale.konto.eingerichtet:
            print("  Noch kein Passwort festgelegt: erst  python3 starten.py --passwort  aufrufen.")
    else:
        print(f"  Verwaltung (nur an diesem PC):     http://localhost:{port}/verwaltung")
    print("  Dieses Fenster während des Unterrichts offen lassen. Beenden mit Strg+C.")
    print()
    # Zweite Sicherung: Apps enden auch, wenn die Zentrale abstürzt oder das Fenster zugeht
    mitbeenden = Mitbeenden().einrichten(zentrale.prozesse.liste_pfad)
    zentrale.prozesse.mitbeenden_einrichten(mitbeenden)
    zentrale.beenden_ausloesen = lambda: threading.Thread(target=httpd.shutdown, daemon=True).start()
    zentrale.mitstarten()
    zentrale.versionen_pruefen(frisch=False)
    def beenden(*_):
        raise KeyboardInterrupt

    # Terminal-Fenster geschlossen (Mac/Linux) oder Dienst gestoppt: Apps mitbeenden
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), beenden)
    if not args.kein_browser:
        threading.Timer(0.8, webbrowser.open, [f"http://localhost:{port}/verwaltung"]).start()
    try:
        httpd.serve_forever()
        print("\n  Die Zentrale wurde über die Verwaltung beendet.")
    except KeyboardInterrupt:
        print("\n  Beende die Zentrale und alle von ihr gestarteten Apps …")
    finally:
        zentrale.prozesse.alle_stoppen()
        mitbeenden.beenden()
        httpd.server_close()
        print("  Alle Apps sind gestoppt. Dieses Fenster kann geschlossen werden.\n")


if __name__ == "__main__":
    main()
