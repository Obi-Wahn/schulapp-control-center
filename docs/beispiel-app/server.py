"""Beispiel-App: Anmeldung über die Schulapp-Zentrale, und ohne Zentrale mit Passwort.

Nur Python, keine Pakete:  python server.py        (Port über PORT, sonst 8500)

Die Teile zum Übernehmen sind mit „ZENTRALE“ markiert. Die Anleitung dazu steht in
docs/anmeldung-fuer-neue-apps.md.
"""

import base64
import hashlib
import hmac
import html
import http.server
import json
import os
import secrets
import socketserver
import threading
import time
import urllib.parse
from http import cookies

APP = "beispiel-app"  # eigener, fester Name der App
COOKIE = "beispiel-app-sitzung"  # Cookies gelten für alle Ports eines Rechners: Name je App anders wählen
PORT = int(os.environ.get("PORT") or 8500)
SITZUNG_DAUER = 12 * 3600
MAX_KOERPER = 256 * 1024

# ZENTRALE 1: das Geheimnis. Fehlt es, läuft die App allein und kennt keine Schlüssel.
GEHEIMNIS = os.environ.get("ZENTRALE_SCHLUESSEL", "").strip()
if len(GEHEIMNIS) < 32:
    GEHEIMNIS = ""

# Ohne Zentrale (und als Notzugang): ein eigenes Passwort
PASSWORT = os.environ.get("LEHRER_PASSWORT") or secrets.token_hex(4)

sperre = threading.Lock()
benutzt = {}     # Zufallsnummer eines Schlüssels -> Ablauf
sitzungen = {}   # Cookie -> {"rolle", "id", "name", "klassen", "bis"}


# ZENTRALE 2: den Einmal-Schlüssel prüfen
def schluessel_pruefen(schluessel):
    """Der Inhalt eines gültigen Schlüssels, sonst None."""
    if not GEHEIMNIS or not isinstance(schluessel, str):
        return None
    teil, _, unterschrift = schluessel.partition(".")
    erwartet = hmac.new(GEHEIMNIS.encode(), teil.encode(), hashlib.sha256).digest()
    try:
        # Zuerst die Unterschrift, erst danach den Inhalt lesen
        if not hmac.compare_digest(erwartet, b64_lesen(unterschrift)):
            return None
        inhalt = json.loads(b64_lesen(teil))
    except ValueError:
        return None
    if inhalt.get("v") != 1 or inhalt.get("app") != APP:
        return None
    jetzt = time.time()
    if inhalt["exp"] < jetzt:
        return None
    with sperre:
        for nummer in [n for n, bis in benutzt.items() if bis < jetzt]:
            del benutzt[nummer]
        if inhalt["n"] in benutzt:
            return None  # gilt nur einmal
        benutzt[inhalt["n"]] = inhalt["exp"]
    return inhalt


def b64_lesen(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sitzung_anlegen(rolle, kennung="", name="", klassen=()):
    token = secrets.token_urlsafe(24)
    with sperre:
        sitzungen[token] = {"rolle": rolle, "id": kennung, "name": name, "klassen": list(klassen),
                            "bis": time.time() + SITZUNG_DAUER}
    return token


# ZENTRALE 3: Diese Seite nimmt den Schlüssel aus der Adresse (hinter #) und meldet damit an.
# Ohne Schlüssel oder mit einem abgelaufenen geht es mit der normalen Anmeldung weiter.
ANMELDE_SKRIPT = """
<script>
(async () => {
  const key = new URLSearchParams(location.hash.slice(1)).get('zentrale');
  if (!key) return;
  history.replaceState(null, '', location.pathname + location.search);
  const antwort = await fetch('/api/zentrale/anmelden', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ key }),
  });
  if (antwort.ok) location.reload();
  else document.getElementById('meldung').textContent = 'Bitte die App noch einmal aus der Zentrale öffnen.';
})();
</script>
"""

LEHRKRAFT_ANMELDEN = """
<form method="post" action="/lehrkraft/anmelden">
  <label>Passwort <input type="password" name="passwort" autocomplete="current-password"></label>
  <button>Anmelden</button>
</form>
"""


class Anfrage(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        pfad = self.path.split("?")[0]
        if pfad == "/api/info":
            # ZENTRALE 4: sagen, was die App kann. „anmeldung“ liest die Zentrale, um den Admin zu fragen.
            return self.senden(200, {"app": APP, "zentrale": 1, "zentraleAktiv": bool(GEHEIMNIS),
                                     "anmeldung": {"lehrkraft": "/lehrkraft", "schueler": "/", "namensliste": False}})
        ich = self.ich()
        if pfad == "/lehrkraft":
            if not ich or ich["rolle"] not in ("admin", "lehrkraft"):
                return self.seite("Für Lehrkräfte", LEHRKRAFT_ANMELDEN)
            klassen = ", ".join(html.escape(k["name"]) for k in ich["klassen"]) or "keine"
            return self.seite("Für Lehrkräfte", f"<p>Hallo {html.escape(ich['name'])}! Deine Klassen: {klassen}</p>")
        if pfad == "/":
            if ich and ich["rolle"] == "kind":
                text = f"Hallo {html.escape(ich['name'])} aus der {html.escape(ich['klassen'][0]['name'])}!"
            elif ich and ich["rolle"] == "klasse":
                text = f"Hallo {html.escape(ich['klassen'][0]['name'])}! Wie heißt du?"
            else:
                text = "Hallo! Wie heißt du?"
            return self.seite("Beispiel-App", f"<p>{text}</p>")
        return self.senden(404, {"fehler": "Nicht gefunden."})

    def do_POST(self):
        laenge = int(self.headers.get("Content-Length") or 0)
        if laenge > MAX_KOERPER:
            return self.senden(413, {"fehler": "Zu groß."})
        koerper = self.rfile.read(laenge).decode("utf-8", "replace")
        if self.path == "/lehrkraft/anmelden":
            wert = dict(urllib.parse.parse_qsl(koerper)).get("passwort", "")
            if not hmac.compare_digest(wert.encode(), PASSWORT.encode()):
                time.sleep(1)  # bremst das Ausprobieren
                return self.seite("Für Lehrkräfte", LEHRKRAFT_ANMELDEN + "<p>Das Passwort stimmt nicht.</p>")
            return self.senden(303, "", {"Location": "/lehrkraft",
                                         **self.cookie(sitzung_anlegen("admin", name="Lehrkraft"))})
        if self.path in ("/api/zentrale/anmelden", "/api/zentrale/abmelden"):
            try:
                inhalt = schluessel_pruefen(json.loads(koerper).get("key"))
            except (ValueError, AttributeError):
                inhalt = None
            # Der Schlüssel zum Abmelden darf niemanden anmelden und umgekehrt
            rollen = ("abmelden",) if self.path.endswith("abmelden") else ("admin", "lehrkraft", "kind", "klasse")
            if not inhalt or inhalt["rolle"] not in rollen:
                return self.senden(403, {"fehler": "Der Schlüssel gilt nicht (mehr)."})
            if inhalt["rolle"] == "abmelden":
                # ZENTRALE 5: „Alle abmelden“ in der Zentrale beendet die Sitzungen der Klasse
                weg = {k["id"] for k in inhalt["klassen"]}
                with sperre:
                    for token, s in list(sitzungen.items()):
                        if s["rolle"] in ("kind", "klasse") and weg & {k["id"] for k in s["klassen"]}:
                            del sitzungen[token]
                return self.senden(200, {"ok": True})
            token = sitzung_anlegen(inhalt["rolle"], inhalt["id"], inhalt["name"], inhalt["klassen"])
            return self.senden(200, {"ok": True}, self.cookie(token))
        return self.senden(404, {"fehler": "Nicht gefunden."})

    # ---- Hilfen ----

    def ich(self):
        """Wer ist angemeldet? Entscheidet immer der Server, nie die Seite."""
        try:
            eintrag = cookies.SimpleCookie(self.headers.get("Cookie") or "").get(COOKIE)
        except cookies.CookieError:
            return None
        with sperre:
            sitzung = sitzungen.get(eintrag.value) if eintrag else None
            return sitzung if sitzung and sitzung["bis"] > time.time() else None

    def cookie(self, token):
        return {"Set-Cookie": f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SITZUNG_DAUER}"}

    def seite(self, titel, inhalt):
        self.senden(200, f"<!doctype html><html lang='de'><meta charset='utf-8'><meta name='viewport' "
                         f"content='width=device-width'><title>{titel}</title><h1>{titel}</h1>{inhalt}"
                         f"<p id='meldung' role='status'></p>{ANMELDE_SKRIPT}</html>")

    def senden(self, status, inhalt, kopf=None):
        typ = "text/html; charset=utf-8"
        if isinstance(inhalt, dict):
            inhalt, typ = json.dumps(inhalt), "application/json"
        daten = inhalt.encode()
        self.send_response(status)
        for name, wert in {"Content-Type": typ, "Content-Length": str(len(daten)),
                           "Cache-Control": "no-store", **(kopf or {})}.items():
            self.send_header(name, wert)
        self.end_headers()
        self.wfile.write(daten)


class Server(http.server.ThreadingHTTPServer):
    def server_bind(self):
        # Ohne die Namensabfrage aus http.server: Sie kann den Start auf dem Mac lange aufhalten
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]


if __name__ == "__main__":
    print(f"Beispiel-App: http://localhost:{PORT}/  Lehrkraft: http://localhost:{PORT}/lehrkraft")
    if not os.environ.get("LEHRER_PASSWORT"):
        print(f"Passwort: {PASSWORT}")
    Server(("", PORT), Anfrage).serve_forever()
