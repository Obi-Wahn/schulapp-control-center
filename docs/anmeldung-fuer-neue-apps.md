# Anmeldung über die Zentrale: Anleitung für neue Apps

Eine App mit eigenem Server kann Lehrkräfte und Kinder schon angemeldet übernehmen. An der Zentrale ist dafür nichts zu ändern. Die App muss vier Dinge können; ein fertiges Beispiel zum Abschauen ist [`beispiel-app/server.py`](beispiel-app/server.py).

**Wichtig:** Jede App muss auch ohne Zentrale laufen. Ohne Geheimnis gilt die eigene Anmeldung der App (Passwort, PIN, Raumcode). Mit Zentrale bleibt sie als Notzugang.

## So läuft es ab

1. Ein Admin fügt die App in der Zentrale hinzu und startet sie.
2. Die Zentrale fragt `/api/info`. Auf der Karte steht dann „Diese App kann Lehrkräfte und Kinder schon angemeldet übernehmen“ mit dem Knopf **Erlauben …**.
3. Nach der Erlaubnis startet die Zentrale die App neu und gibt ihr das Geheimnis mit.
4. Wer die App aus der Zentrale öffnet, bringt einen Einmal-Schlüssel mit.

## 1. Sagen, was die App kann

`GET /api/info` antwortet ohne Anmeldung mit JSON (höchstens 4096 Byte):

```json
{
  "app": "vokabeltrainer",
  "zentrale": 1,
  "zentraleAktiv": false,
  "anmeldung": { "lehrkraft": "/lehrkraft", "schueler": "/", "namensliste": false }
}
```

| Feld | Bedeutung |
| --- | --- |
| `app` | Fester Name der App: Buchstaben ohne Umlaute, Ziffern, `.`, `_`, `-`, höchstens 60 Zeichen. Er steht in jedem Schlüssel. |
| `zentrale` | Immer `1` |
| `zentraleAktiv` | `true`, wenn die App mit Geheimnis läuft, sonst `false` |
| `anmeldung.lehrkraft` | Seite, auf der Lehrkräfte ankommen. Weglassen, wenn die App keine Lehrkräfte übernimmt. |
| `anmeldung.schueler` | Seite, auf der Kinder ankommen. Weglassen, wenn die App keine Kinder übernimmt. |
| `anmeldung.namensliste` | `true` nur, wenn die App die Namen aller Kinder der Klasse braucht, z. B. um Gruppen zu bilden |

Die Seiten beginnen mit `/` und enthalten kein `#`. Verlangt eine neue Fassung mehr als bisher, fragt die Zentrale den Admin noch einmal. Bis dahin gilt der alte Umfang.

## 2. Das Geheimnis lesen

Es steht beim Start in der Umgebungsvariable `ZENTRALE_SCHLUESSEL`. Fehlt sie oder ist sie kürzer als 32 Zeichen, läuft die App ohne Zentrale. Das Geheimnis nie speichern, anzeigen oder ins Protokoll schreiben.

## 3. Den Schlüssel annehmen und prüfen

Die Zentrale öffnet `…/lehrkraft#zentrale=<Schlüssel>`. Was hinter `#` steht, sieht nur der Browser. Die Seite schickt es per `POST` an den eigenen Server und entfernt es aus der Adresse.

Der Schlüssel besteht aus zwei Teilen: `base64url(JSON) "." base64url(HMAC-SHA256(Geheimnis, erster Teil))`, beide ohne `=` am Ende. Das Geheimnis wird als Text verwendet, nicht als Hex umgerechnet. Unterschrieben ist der erste Teil genau so, wie er im Schlüssel steht.

Der Server prüft **alle** Punkte, in dieser Reihenfolge:

1. Die Unterschrift stimmt (Vergleich mit `compare_digest` oder `timingSafeEqual`).
2. `v` ist `1` und `app` ist der eigene Name.
3. `exp` (Sekunden seit 1970) liegt nicht in der Vergangenheit.
4. Die Nummer `n` war noch nicht da. Bis `exp` merken.
5. Die `rolle` passt zu dem, was gerade aufgerufen wird.

Danach legt er eine eigene Sitzung an. Der Name des Cookies muss zur App gehören, denn Cookies gelten für alle Ports eines Rechners.

In Node.js sieht die Prüfung so aus:

```js
const crypto = require('crypto');
const benutzt = new Map();

function schluesselPruefen(schluessel, geheimnis, app) {
  const [teil, unterschrift] = String(schluessel).split('.');
  if (!geheimnis || !teil || !unterschrift) return null;
  const erwartet = crypto.createHmac('sha256', geheimnis).update(teil).digest();
  const bekommen = Buffer.from(unterschrift, 'base64url');
  if (bekommen.length !== erwartet.length || !crypto.timingSafeEqual(bekommen, erwartet)) return null;
  const inhalt = JSON.parse(Buffer.from(teil, 'base64url').toString('utf8'));
  const jetzt = Date.now() / 1000;
  if (inhalt.v !== 1 || inhalt.app !== app || !(inhalt.exp >= jetzt)) return null;
  for (const [n, bis] of benutzt) if (bis < jetzt) benutzt.delete(n);
  if (!inhalt.n || benutzt.has(inhalt.n)) return null;
  benutzt.set(inhalt.n, inhalt.exp);
  return inhalt;
}
```

### Was im Schlüssel steht

| `rolle` | Wer kommt | `id`, `name` | `klassen` |
| --- | --- | --- | --- |
| `admin` | Ein Admin der Zentrale | Konto | alle Klassen |
| `lehrkraft` | Eine Lehrkraft | Konto | ihre Klassen |
| `kind` | Ein angemeldetes Kind | Kind | seine Klasse |
| `klasse` | Jemand aus einer Klasse ohne Kinderliste | leer | die Klasse |
| `abmelden` | Niemand, siehe unten | leer | die Klasse |

`klassen` ist eine Liste aus `{"id": …, "name": …}`. Mit erlaubter Namensliste enthält der Schlüssel eines Kindes zusätzlich `kinder` in derselben Form. Daten immer zur `id` speichern, Namen können sich ändern. Alle Namen vor dem Anzeigen maskieren (HTML).

Sind in der Zentrale keine Klassen angelegt, führt die Kachel ohne Schlüssel auf die normale Schülerseite.

## 4. „Alle abmelden“ befolgen

Hat die App Seiten für Kinder, schickt die Zentrale bei **Alle abmelden** `POST /api/zentrale/abmelden` mit `{"key": "<Schlüssel>"}`, Rolle `abmelden`. Die App beendet dann alle Sitzungen von Kindern dieser Klasse. Ein solcher Schlüssel darf niemanden anmelden.

## Was noch nicht geht

Klassen sichern, Klassen löschen und die Daten gelöschter Konten übergeben kann die Zentrale nur bei den Apps, die sie fest kennt. Speichert eine neue App Daten je Klasse, braucht sie dafür einen eigenen Weg zum Löschen.

## Bisherige Apps umstellen

NetzWerkstatt, Zeitstrahl-Werkstatt, Coding-Wettbewerb, DigiLernbühne und Klassenquiz laufen unverändert weiter. Die Zentrale gibt ihnen das Geheimnis unter dem alten Namen und zusätzlich als `ZENTRALE_SCHLUESSEL`. Sie können also ohne Eile auf den gemeinsamen Namen wechseln: erst den neuen lesen, sonst den alten. `anmeldung` in `/api/info` dürfen sie schon nennen; solange sie in der Zentrale fest eingetragen sind, gelten die Angaben dort. Nur die Namensliste bekommt die DigiLernbühne erst, wenn ihre Fassung dort `"namensliste": true` nennt, und die Listen vorab (beim Öffnen durch die Lehrkraft) nur bei `"namenslisteVorab": true`.

## Ausprobieren

`docs/beispiel-app` in der Zentrale über **＋ App hinzufügen → Eigener Server** eintragen, Startbefehl `python server.py`, dann starten und erlauben.
