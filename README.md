# Schulapp-Zentrale

**Eine Startseite für die Klasse und eine Verwaltung für die Lehrkraft, für alle Schul-Apps auf einem Rechner.**

Die Zentrale läuft auf dem Rechner der Lehrkraft. Sie startet und stoppt die Apps, holt neue Versionen von GitHub, ändert ihre Einstellungen und zeigt den Schülerinnen und Schülern eine Startseite mit allen freigegebenen Apps. Die Apps selbst bleiben unverändert und lassen sich weiter auch ohne Zentrale nutzen.

Eingebaut sind:

| App | Art | Port |
| --- | --- | --- |
| Schulapp-Zentrale (Startseite und Verwaltung) | Python | 8000 |
| [Maus- und Tastatur-Training](https://github.com/Obi-Wahn/maus-und-tastatur-training) | HTML-Dateien, zeigt die Zentrale selbst an | – |
| [Scratch-Anleitungen](https://github.com/Obi-Wahn/Scratch-Anleitungen-Website) | Python-Server | 8100 |
| [Coding-Wettbewerb](https://github.com/Obi-Wahn/challenge_plattform) | Python/Flask | 8200 |
| [NetzWerkstatt](https://github.com/Obi-Wahn/NetzWerkstatt) | Programm aus den Releases | 8300 |
| [Zeitstrahl-Werkstatt](https://github.com/Obi-Wahn/zeitstrahl-werkstatt) | Node.js | 8400 |

Die Ports gehen in Hunderterschritten, die zweite Ziffer ist die Nummer der App. Selbst ergänzte Apps bekommen 8500, 8600 usw. vorgeschlagen. Ein Tippfehler wie 8101 landet so bei keiner App. Die Zentrale trägt die Ports in die Einstellungsdateien der Apps ein, die Apps selbst müssen dafür nicht geändert werden. Ohne Zentrale gestartet nutzen sie weiter ihre eigenen Standardports.

**Umstellung von älteren Versionen:** Bis Dezember 2026 lief die Zentrale auf 8070 und die Apps auf 8001, 8000, 8081 und 8080. Beim ersten Start nach dem Update stellt die Zentrale diese alten Standardports einmalig auf die neuen um. Selbst gewählte andere Ports bleiben. Danach ist die Zentrale unter `…:8000` erreichbar, Lesezeichen und ausgedruckte QR-Codes also bitte erneuern.

Weitere Apps lassen sich in der Verwaltung mit **＋ App hinzufügen** ergänzen, ohne Programmieren (siehe unten).

![Verwaltung: oben die Adresse für die Klasse mit Knopf „Kopieren“ und ein Kasten mit den Werten des Raspberry Pi und den Aus-Knöpfen. Darunter Unterrichtsprofile und je App Zustand, Version und die wichtigsten Knöpfe, der Rest im Menü „Mehr“. Rechts die Schalter „Für Schüler sichtbar“ und „Mitstarten“.](docs/bilder/verwaltung.png)

*Die Verwaltung am Lehrer-PC: jede App mit Zustand, Version und allen Knöpfen an einem Ort.*

| Startseite für die Klasse | Thema „Kontrast“ für den Beamer |
| --- | --- |
| ![Startseite mit Kacheln für Schul-Apps wie NetzWerkstatt, Zeitstrahl-Werkstatt und weitere Apps](docs/bilder/startseite.png) | ![Dieselbe Startseite in Schwarz mit gelben Akzenten](docs/bilder/startseite-kontrast.png) |

## Inhalt

1. [Schnellstart](#schnellstart)
2. [Einrichten (einmalig)](#einrichten-einmalig)
3. [Starten](#starten) und [Beenden](#beenden)
4. [Für die Klasse](#für-die-klasse)
5. [Die Verwaltung](#die-verwaltung) und [Konten der Lehrkräfte](#konten-der-lehrkräfte)
6. [Sicherung und Wiederherstellung](#sicherung-und-wiederherstellung)
7. [Neue Apps ergänzen](#neue-apps-ergänzen)
8. [Raspberry Pi](#raspberry-pi)
9. [Wenn etwas nicht klappt](#wenn-etwas-nicht-klappt)
10. [Dateien](#dateien) und [Lizenz](#lizenz)

## Schnellstart

1. [Python](https://www.python.org/downloads/) installieren.
2. Auf dieser Seite **Code → Download ZIP**, entpacken, am besten in denselben Ordner wie die Schul-Apps.
3. `starten-windows.bat` (Windows) bzw. `starten-mac.command` (Mac) doppelklicken, Admin-Konto anlegen, Apps starten.
4. Die Startseite für die Klasse (Adresse oben in der Verwaltung) an den Beamer und dort **▦ QR-Code** aufklappen: Die Klasse sieht alle freigegebenen Apps.

## Einrichten (einmalig)

1. **Python installieren**, falls noch nicht vorhanden: [python.org/downloads](https://www.python.org/downloads/). Python braucht auch der Coding-Wettbewerb. Für die Zeitstrahl-Werkstatt zusätzlich [Node.js](https://nodejs.org) (Version „LTS“). Unter Linux geht beides mit `sudo apt install python3 python3-venv nodejs`, auf dem Raspberry Pi erledigt das `pi-einrichten.sh` (siehe [Raspberry Pi](#raspberry-pi)).
2. **Zentrale herunterladen:** auf GitHub **Code → Download ZIP**, entpacken, z. B. nach „Dokumente“.
3. **Apps:** Liegen die Apps schon auf dem Rechner, am besten im selben Ordner wie die Zentrale (z. B. `Dokumente/zeitstrahl-werkstatt`, `Dokumente/schulapp-control-center`), findet die Zentrale sie von selbst. Fehlende Apps installiert sie per Knopfdruck von GitHub in ihren Unterordner `apps/`.

## Starten

Doppelklick auf

- Windows: `starten-windows.bat`
- Mac: `starten-mac.command` (beim ersten Mal: Rechtsklick → Öffnen)
- Linux: `starten-linux.sh`

oder in der Konsole `python3 starten.py` (Windows: `py starten.py`).

**Windows:** Beim ersten Start fragt die Windows-Firewall, ob Python im Netzwerk erreichbar sein darf: **„Zugriff zulassen“**, sonst sehen die Schüler-Geräte die Startseite nicht. Dieselbe Frage kommt einmal für jede App (Node.js, NetzWerkstatt). Die Apps laufen ohne eigenes Konsolenfenster, ihre Ausgaben stehen im **Protokoll**.

**Mac:** Beim ersten Mal Rechtsklick auf `starten-mac.command` → „Öffnen“ → „Öffnen“. Ab macOS 15 stattdessen in den Systemeinstellungen unter „Datenschutz & Sicherheit“ auf „Dennoch öffnen“ klicken. Beim ersten Start fragt macOS, ob Python eingehende Verbindungen annehmen darf: **„Erlauben“**. Die NetzWerkstatt muss nicht mehr extra per Rechtsklick geöffnet werden; das übernimmt die Zentrale.

Es öffnet sich ein Fenster mit den Adressen, und der Browser zeigt die Verwaltung unter `http://localhost:8000/verwaltung`. Beim ersten Mal legt man dort das Admin-Konto an (Name, Benutzername, Passwort). **Das Fenster während des Unterrichts offen lassen.**

## Beenden

Die Apps enden immer zusammen mit der Zentrale:

- **⏻ Zentrale beenden** in der Verwaltung stoppt alle Apps und dann die Zentrale. **■ Alle stoppen** stoppt nur die Apps, die Zentrale läuft weiter.
- **Strg+C** im Fenster oder **Fenster schließen** stoppt ebenfalls alle Apps.
- Auch wenn die Zentrale abstürzt oder der Rechner sie hart beendet, enden die Apps: Unter Windows hängen sie an einem Job-Objekt, das Windows mit der Zentrale schließt. Auf Mac und Linux wacht ein kleiner Hilfsprozess (`zentrale/waechter.py`) und stoppt die Apps, sobald die Zentrale weg ist.

Laufen beim Start trotzdem noch Apps aus einer früheren Sitzung (z. B. nach einem Stromausfall mitten im Herunterfahren), übernimmt die Zentrale sie und zeigt oben einen Hinweis mit **Alle stoppen** oder **Weiterlaufen lassen**.

<img src="docs/bilder/alle-stoppen-und-beenden.png" width="70%" alt="Verwaltung mit den Knöpfen „Alle stoppen“ und „Zentrale beenden“ und dem Hinweis auf eine übernommene App">

## Für die Klasse

Die Schülerinnen und Schüler öffnen die Adresse aus dem Fenster, z. B. `http://192.168.178.23:8000`. In der Verwaltung steht sie oben. Auf der Startseite klappt der Knopf **▦ QR-Code** oben rechts eine Fläche mit QR-Code und Adresse auf; die Kacheln rutschen dabei nur nach unten. Am Beamer können die Tablets so direkt scannen.

Die Startseite zeigt eine Kachel für jede App, die läuft und für Schüler sichtbar ist. Sie aktualisiert sich von selbst: Startet die Lehrkraft eine App, erscheint die Kachel nach wenigen Sekunden. Einstellen lässt sich auf der Startseite nichts.

Gibt es [Klassen](#klassen), fragt die Startseite zuerst nach dem **Klassencode** und zeigt danach nur die Apps dieser Klasse. Das Gerät merkt sich den Code, **Klasse wechseln** fragt neu. Der QR-Code einer Klasse führt direkt hinein (`…/?klasse=CODE`).

## Die Verwaltung

Oben in der Kopfleiste stehen **Schüleransicht**, **Updates prüfen** und **＋ App hinzufügen**. Seltener Gebrauchtes liegt im Menü **☰ Mehr**: **Konten der Lehrkräfte**, **Einstellungen der Zentrale**, **Sicherung**, **Mein Konto** und **Abmelden**. Daneben steht, wer gerade angemeldet ist.

Darunter steht in einer schmalen Zeile die Adresse der **Startseite für die Klasse** mit dem Knopf **⧉ Kopieren**. Es folgt ein Kasten für das Gerät (auf dem Pi „Raspberry Pi“) mit seinem **Zustand** (alle 10 Sekunden frisch) und den Knöpfen **Alle stoppen**, **Zentrale beenden** und, wo erlaubt, **Pi neu starten** und **Pi herunterfahren**. Zum Zustand gehören CPU-Temperatur, Auslastung, freier Arbeitsspeicher, freier Platz (auf dem Pi: SD-Karte) und wie lange das Gerät schon läuft. Auf dem Raspberry Pi kommt die Stromversorgung dazu. Wird es kritisch, färbt sich der Wert orange oder rot: ab 70 °C (ab 80 °C rot), unter 1 GB freiem Platz, bei weniger als 10 % freiem Arbeitsspeicher und wenn das Netzteil zu wenig Strom liefert. Unter Windows und macOS fehlt die Temperatur, weil sie dort nur mit Zusatzprogrammen lesbar ist.

Danach folgen Meldungen (z. B. von **Updates prüfen**; Erfolgsmeldungen verschwinden nach ein paar Sekunden von selbst), die Unterrichtsprofile und die Apps.

Je App gibt es die wichtigsten Knöpfe direkt auf der Karte (Starten oder Stoppen, Admin-Bereich, Lehrer-Passwort bzw. Lehrer-PIN und **Aktualisieren**, sobald es etwas Neues gibt). Alles andere steht im Menü **⋯ Mehr** der Karte, immer in derselben Reihenfolge: Neu starten, Aktualisieren, Einstellungen, Protokoll, bei selbst ergänzten Apps Bearbeiten und Entfernen. Im Einzelnen:

- **Zustand:** läuft, gestoppt, abgebrochen, nicht installiert. „Läuft, aber nicht über die Zentrale gestartet“ heißt: Die App wurde von Hand gestartet. Sie erscheint trotzdem auf der Startseite, lässt sich aber nur in ihrem eigenen Fenster beenden.
- **Starten, Stoppen, Neu starten.**
- **Version und Updates:** installierte Version und ob es auf GitHub eine neuere gibt. Hat der installierte Stand auf GitHub eine Versionsnummer (Release oder Tag wie `v1.2.0`), steht sie da, sonst die Kurzform des Commits (z. B. `9c8cbf0`). **Updates prüfen** oben fragt GitHub sofort.
- **Aktualisieren:** holt den neuesten Stand. Läuft die App, stoppt die Zentrale sie dafür und startet sie danach wieder.
  - Mit git geholte Apps: `git pull --ff-only`.
  - Als ZIP geholte Apps: Die Zentrale lädt den neuesten Stand (Hauptzweig, beim Coding-Wettbewerb das neueste Release, bei der NetzWerkstatt das Release-Paket für dieses System) und kopiert die Dateien in den Ordner. Daten und Einstellungsdateien der App werden dabei nie überschrieben, und es wird nichts gelöscht.
- **Die Zentrale selbst aktualisieren:** **Updates prüfen** schaut auch nach einer neuen Version der Zentrale. Gibt es eine, erscheint über den Apps ein Hinweis mit dem Knopf **Zentrale aktualisieren**. Die Zentrale holt dann den neuesten Stand (mit git per `git pull --ff-only`, sonst als ZIP vom Hauptzweig auf GitHub), stoppt alle Apps und startet sich mit denselben Startoptionen neu. Apps mit „Mitstarten“ laufen danach von selbst wieder. Die Verwaltung lädt sich neu, sobald die Zentrale wieder da ist; danach einmal neu anmelden. `zentrale-einstellungen.json` (Passwort, Thema, eigene Apps), `logs/` und `apps/` bleiben dabei unangetastet. Gab es nichts Neues, startet sie nicht neu.
- **Einstellungen:** Port, Name, Passwörter usw. Die Zentrale schreibt sie in die Datei, die die App selbst liest (`einstellungen.ini`, `.env`, `einstellungen.txt`). Bei der NetzWerkstatt gibt sie Port und Raumcode beim Start mit, ein neues Lehrer-Passwort über eine Umgebungsvariable, damit es nicht in der Prozessliste des Rechners steht.
- **🔑 Admin-Bereich:** öffnet die Lehrkraft-Seite der App in einem neuen Tab: `/admin` beim Coding-Wettbewerb (mit Admin-Passwort), `/lehrer` bei der NetzWerkstatt (mit dem Lehrer-Passwort) und `/lehrkraft` bei der Zeitstrahl-Werkstatt (an diesem PC ohne Passwort), bei den Scratch-Anleitungen die Seite zum Markieren. Bei selbst ergänzten Apps lässt sich die Admin-Seite eintragen.
- **🔑 Lehrer-Passwort** (NetzWerkstatt): zeigt das Lehrer-Passwort erst auf Klick, z. B. zum Anmelden an einem anderen Gerät.
- **Protokoll:** was die App ausgibt, z. B. den Raumcode der NetzWerkstatt oder Fehlermeldungen. Passwörter sind darin verdeckt (••••••), damit sie nicht am Beamer zu sehen sind; **Passwörter zeigen** deckt sie auf.
- **Für Schüler sichtbar:** Kachel auf der Startseite zeigen oder nicht. Eine ausgeblendete App läuft weiter.
- **Mitstarten:** die App beim Start der Zentrale gleich mitstarten.
- **▲ ▼:** Reihenfolge der Kacheln.

**Unterrichtsprofile** über den Apps (sobald es Klassen gibt, stehen sie an jeder Klasse, siehe unten): Ein Profil merkt sich, welche Apps die Klasse sehen soll, z. B. „Scratch-AG“ nur mit Scratch-Anleitungen und Maus- und Tastatur-Training oder „Geschichte 7b“ nur mit der Zeitstrahl-Werkstatt. Ein Klick auf das Profil blendet genau diese Apps ein und alle anderen aus, ohne etwas zu stoppen. Die Startseite der Klasse zeigt die Änderung nach spätestens zehn Sekunden. **＋ Auswahl als Profil speichern** übernimmt die gerade sichtbaren Apps, ✎ ändert oder löscht ein Profil. Auf Wunsch startet ein Profil gestoppte Apps gleich mit. **Alle zeigen** blendet wieder alles ein. Das gerade passende Profil ist farbig hervorgehoben.

<img src="docs/bilder/farb-themes.png" width="70%" alt="Dialog „Einstellungen der Zentrale“ mit Überschrift, sieben Farb-Themen zur Auswahl, Helligkeit und Passwort">

Unter **☰ Mehr → Einstellungen der Zentrale** stehen das **Farb-Thema** (Wald, Ozean, Sonne, Beere, Kirsche, Schiefer oder Kontrast für den Beamer), die **Helligkeit** (wie das Gerät, immer hell, immer dunkel), die Überschrift der Startseite und ob die Verwaltung auch an anderen Geräten im Schulnetz erreichbar ist (Standard: nur an diesem PC).

## Konten der Lehrkräfte

Jede Lehrkraft meldet sich mit eigenem **Benutzernamen und Passwort** an. Das ist vor allem für den Pi in der Schule gedacht, den mehrere Kolleginnen und Kollegen von ihren eigenen Geräten aus nutzen (dafür in den Einstellungen der Zentrale „Verwaltung auch an anderen Geräten im Schulnetz“ einschalten).

- **Rollen:** Ein **Admin** darf alles. Eine **Lehrkraft** öffnet Apps und ihre Admin-Bereiche, startet gestoppte Apps, legt eigene Klassen und Unterrichtsprofile an und pflegt sie. Apps hinzufügen, entfernen, einstellen, stoppen und aktualisieren, Sicherung, Protokolle, Einstellungen der Zentrale, Updates und Pi neu starten oder ausschalten bleiben beim Admin. Die Zentrale prüft das bei jeder Anfrage, nicht nur in der Oberfläche.
- **Konten anlegen** (nur Admin): **☰ Mehr → Konten der Lehrkräfte**. Name eintragen, der Benutzername wird vorgeschlagen (z. B. „Frau Müller“ → `mueller`). Die Zentrale würfelt ein **Startpasswort** wie `k7mp-x3rt-9wqa` und zeigt es genau einmal. Beim ersten Anmelden muss die Lehrkraft ein eigenes Passwort wählen (mindestens 8 Zeichen). Dort lassen sich Konten auch **sperren**, **löschen**, zum Admin machen und ihr **Passwort zurücksetzen** (neues Startpasswort). Das letzte Admin-Konto lässt sich weder löschen noch sperren.
- **Mein Konto:** eigenen Namen und eigenes Passwort ändern. Nach einem neuen Passwort sind andere Geräte abgemeldet.
- **Lehrer-Passwörter der Apps:** Solange die Apps selbst noch keine Konten kennen, sieht man mit ihrem Passwort alle Daten der App. Lehrkräfte sehen es deshalb nicht. Im Dialog **🔑 Lehrer-Passwort** kann ein Admin es je App für Lehrkräfte freigeben.
- **Umstieg:** Gab es vorher nur das eine Passwort der Verwaltung, wird daraus das Admin-Konto mit dem Benutzernamen `admin` und demselben Passwort. Die Anmeldeseite weist einmal darauf hin.
- **Passwort des Admins vergessen:** `python3 starten.py --passwort` im Ordner der Zentrale setzt ein neues.

Die Konten stehen in `zentrale-einstellungen.json`, Passwörter nur als Hash (PBKDF2). Die Sicherung enthält die Konten, Wiederherstellen bringt sie zurück (siehe unten).

## Klassen

Jede Lehrkraft legt ihre Klassen selbst an (**＋ Klasse anlegen** über den Apps). Jede Klasse bekommt einen fünfstelligen **Klassencode** wie `K7B4X` (ohne leicht verwechselbare Zeichen wie 0/O oder 1/I). Die Kinder tippen ihn auf der Startseite ein oder scannen den QR-Code der Klasse (**▦ QR-Code** an der Klassenkarte).

- **Apps je Klasse:** Häkchen an der Klassenkarte. Eine neue Klasse sieht zuerst alle freigegebenen Apps. Unterrichtsprofile lassen sich auf eine Klasse anwenden; **⋯ Mehr → Als Profil speichern** übernimmt die Auswahl der Klasse. Jede Lehrkraft hat ihre eigenen Profile.
- **Freigabe durch den Admin:** Sobald es Klassen gibt, heißt der Schalter an der App-Karte **Für Klassen freigegeben**. Nur freigegebene Apps lassen sich bei Klassen ankreuzen. Ausblenden beim Admin blendet die App bei allen Klassen aus.
- **Lehrkräfte einer Klasse:** Jede Klasse hat genau eine **Hauptlehrkraft**. Sie (oder ein Admin) gibt unter **⋯ Mehr → Lehrkräfte …** weiteren Lehrkräften Zugriff, z. B. beim Teamteaching, und kann die Hauptlehrkraft wechseln. Lehrkräfte mit Zugriff wählen Apps und Profile und würfeln einen neuen Code. Umbenennen, Lehrkräfte ändern und Löschen bleiben bei der Hauptlehrkraft. Ein Admin sieht alle Klassen.
- **Neuer Code:** **⋯ Mehr → Neuen Code würfeln**, z. B. wenn der alte die Runde gemacht hat. Der alte Code gilt sofort nicht mehr.
- **Falsch getippt:** Nach 20 falschen Codes in einer Minute wartet das Gerät kurz, damit niemand Codes durchprobiert.
- **Konto gelöscht:** Die Klassen der Lehrkraft gehen an den Admin, der das Konto löscht; ihre Profile entfallen.
- **Ohne Klassen** bleibt alles wie vorher: Die Startseite zeigt alle sichtbaren Apps ohne Code.

### Anmeldung der Kinder

Unter **⋯ Mehr → Kinder und Anmeldekarten …** trägt eine Lehrkraft der Klasse die Kinder ein, einen Namen pro Zeile. **📄 Aus Datei …** liest eine Namensliste ein (CSV oder TXT), z. B. den Export aus der Schulverwaltung (Semikolon, Komma oder Tabulator, auch mit Umlauten aus Excel). Gibt es eine Spalte „Vorname“, wird nur sie übernommen; ohne Kopfzeile gilt bei zwei Spalten „Nachname; Vorname“. Gleiche Vornamen bekommen den Anfangsbuchstaben des Nachnamens („Mia S.“). Die Namen landen erst im Textfeld und werden mit **Hinzufügen** gespeichert. Bitte nur Vornamen oder Spitznamen, bei gleichen Vornamen mit Anfangsbuchstaben („Mia S.“). Höchstens 60 Kinder je Klasse.

- **Anmeldekarten:** Für jedes neue Kind würfelt die Zentrale einen vierstelligen **Code** und eine Karte mit persönlichem QR-Code. Die Karten erscheinen gleich danach zum **Drucken** (A4, acht Karten je Seite). Gespeichert wird nur ein Hash, die Codes stehen also **nur in diesem Moment** da. Karte verloren: **Neue Karte** würfelt einen neuen Code, die alte Karte gilt dann nicht mehr. **Neue Karten für alle …** macht das für die ganze Klasse.
- **Auf der Startseite:** Hat eine Klasse Kinder, kommt nach dem Klassencode „Wer bist du?“. Das Kind tippt seinen Namen an und gibt seinen Code ein, oder es scannt seine Karte. Danach steht oben „Angemeldet als …“ mit **Abmelden**, und erst dann erscheinen die Apps. Die Anmeldung gilt höchstens 12 Stunden.
- **Schutz:** Nach 5 falschen Codes für ein Kind muss es 5 Minuten warten, nach 20 falschen Versuchen an einem Gerät eine Minute.
- **Übersicht:** Im Dialog steht, wer gerade angemeldet ist und wann zuletzt. **Alle abmelden** meldet die ganze Klasse ab, z. B. am Stundenende auf geteilten iPads. Nach einem Neustart der Zentrale melden sich alle neu an.
- **Ohne Kinderliste** bleibt die Klasse wie oben: Code eintippen, Apps sehen.
- **Daten:** gespeichert werden der Name, der Zeitpunkt der letzten Anmeldung und Code und Karte nur als Hash. Die Liste sehen nur die Lehrkräfte der Klasse und Admins. Klasse löschen löscht auch die Kinder (siehe [Klassen sichern und löschen](#klassen-sichern-und-löschen-schuljahreswechsel)).

Die Klassen stehen in `zentrale-einstellungen.json` und sind in der Sicherung enthalten.

### Test-Modus mit Demo-Klasse

Zum Ausprobieren ohne echte Klassen: **☰ Mehr → 🧪 Test-Modus einschalten** (nur Admins). Bei den Klassen steht dann eine **Demo-Klasse** mit acht erfundenen Kindern und der erfundenen Lehrkraft „Kim Sommer“. Andere Lehrkräfte sehen sie nicht.

- **Als Kind ansehen:** Ein Klick auf einen Namen öffnet die Startseite in einem neuen Tab, angemeldet als dieses Kind und ohne Code. In der Verwaltung bleibst du Admin. Je Browser geht ein Kind gleichzeitig, für ein zweites hilft ein privates Fenster oder ein anderes Gerät mit QR-Code und Anmeldekarte (**⋯ Mehr → Kinder und Anmeldekarten …**).
- **Als Lehrkraft ansehen:** Verwaltung und Apps erscheinen so, wie eine Lehrkraft sie sieht. Oben steht **Zurück zum Admin**. Kim Sommer hat kein Passwort, niemand kann sich so anmelden. Eine App, die du dabei startest, startet wirklich.
- **Zurücksetzen** löscht die Arbeiten der Demo-Klasse in NetzWerkstatt und Zeitstrahl-Werkstatt und legt die Kinder neu an, **Test-Modus ausschalten** entfernt die Klasse ganz.
- **Das bleibt liegen:** Was Kim Sommer für sich selbst anlegt (eigene Zeitstrahlen, Wettbewerbe, Inhalte der DigiLernbühne), löschst du in der jeweiligen App.
- Im Klassenquiz läuft immer nur ein Spiel. Ein Demo-Quiz also nicht starten, während eine echte Klasse spielt.
- Gibt es sonst keine Klassen, bleibt die Startseite für alle anderen ohne Klassencode.

### Apps mit Klassen (NetzWerkstatt, Zeitstrahl-Werkstatt) und der Coding-Wettbewerb

Die **NetzWerkstatt ab v0.12** und die **Zeitstrahl-Werkstatt** (aktueller Stand) kennen die Klassen der Zentrale. Der **Coding-Wettbewerb** kennt die Konten der Lehrkräfte (siehe unten). Wer sie aus der Zentrale öffnet, kommt dort schon angemeldet an. Andere Apps folgen nach und nach; bis dahin öffnen sie sich wie bisher.

- **Lehrkräfte:** **🔑 Admin-Bereich** an der Karte öffnet die Lehrkraft-Ansicht ohne Passwort. Oben steht eine Auswahl mit den eigenen Klassen. Jede Klasse hat in der NetzWerkstatt ihre eigenen Schüler, Arbeiten, Freischaltungen und eigenen Aufgaben (**In andere Klasse kopieren** übernimmt eine eigene Aufgabe). Mehrere Klassen können gleichzeitig arbeiten. Klassen anlegen und umbenennen geht nur in der Zentrale.
- **Kinder:** Die Kachel führt über die Zentrale in die App. Hat die Klasse eine Kinderliste, ist das Kind dort sofort angemeldet. Ohne Kinderliste fällt nur der Raumcode weg: Name und eigener vierstelliger Code wie bisher.
- **Alle abmelden** im Kinder-Dialog meldet die Klasse auch in der NetzWerkstatt ab.
- **Admins** sehen in der NetzWerkstatt alle Klassen und dazu **Bisherige Daten** (alles von vor der Umstellung). Das Lehrer-Passwort der NetzWerkstatt bleibt als Notzugang und ist nur für Admins sichtbar.
- **So funktioniert es:** Die Zentrale gibt der App beim Start ein Geheimnis mit. Beim Öffnen hängt sie einen damit unterschriebenen **Einmal-Schlüssel** an die Adresse. Er sagt, wer kommt und für welche Klassen, gilt eine Minute und nur einmal. Das Geheimnis liegt in `zentrale-geheimnis` neben den Einstellungen, nicht in der Sicherung. Auf einem neuen Gerät entsteht ein neues; die Apps bekommen es beim nächsten Start.
- **Nach dem Update:** Die NetzWerkstatt einmal neu starten (**Neu starten** an der Karte), damit sie das Geheimnis bekommt. Bis dahin öffnet sie sich wie bisher mit Passwort.
- **Daten:** Jede Klasse hat eine eigene Datei im Ordner `netzwerkstatt-klassen` der NetzWerkstatt. Sicherung und Updates berücksichtigen ihn.

In der **Zeitstrahl-Werkstatt**:

- **Lehrkräfte** haben eigene Zeitstrahlen, die nur sie sehen. Oben wählen sie die Klasse: Thema, Kategorien, der freigegebene Zeitstrahl und die Schüler-Zeitstrahlen gehören zur Klasse.
- **Kinder** einer Klasse mit Kinderliste sind sofort angemeldet. Die Gruppe tippt ihre Mitglieder aus der Namensliste an und findet ihre Zeitstrahlen unter **Eure Zeitstrahlen**, ohne Code, auch auf einem anderen iPad. Ohne Kinderliste bleibt es beim Code, aber nur innerhalb der Klasse.
- **Admins** sehen alle Klassen und **Bisherige Daten**. Beim ersten Öffnen als Admin kopiert die Werkstatt die bisherigen Zeitstrahlen einmal in das Admin-Konto. Das Passwort der Werkstatt bleibt der Notzugang.
- **Nach dem Update:** die Zeitstrahl-Werkstatt einmal neu starten, damit sie das Geheimnis bekommt.
- **Daten:** `daten/klassen/<Klasse>` und `daten/lehrkraefte/<Konto>` in der Werkstatt, beides in der Sicherung. Tageskopien liegen unter `daten/sicherungen` und bleiben wie bisher draußen.

Im **Coding-Wettbewerb** (aktueller Stand):

- **Lehrkräfte:** **🔑 Admin-Bereich** öffnet die Steuerzentrale mit dem eigenen Konto. Jede Lehrkraft sieht ihre eigenen Wettbewerbe und die, die jemand mit ihr geteilt hat. Löschen, Teilen und Weitergeben darf nur, wem der Wettbewerb gehört. Die bisherigen Wettbewerbe gehören danach dem ersten Admin, der den Wettbewerb so öffnet.
- **Kinder:** Klassen und Kinderliste spielen hier keine Rolle. Die Kachel führt auf die Startseite, die Teams melden sich wie bisher selbst an. Laufen mehrere Wettbewerbe, wählen sie ihren dort aus oder scannen den QR-Code ihrer Lehrkraft.
- **Notzugang:** Das Admin-Passwort aus den Einstellungen sieht weiter alle Wettbewerbe.
- **Nach dem Update:** den Coding-Wettbewerb aktualisieren und einmal neu starten, damit er das Geheimnis bekommt.

In der **DigiLernbühne** (selbst ergänzt „Von GitHub“, sobald ihre Fassung das kann; die Zentrale erkennt sie am Repo):

- **Lehrkräfte:** **🔑 Admin-Bereich** öffnet die Lehrkraft-Seite mit dem eigenen Konto, ohne PIN. Ein Admin der Zentrale wird dort die Verwaltung.
- **Kinder:** Die Lehrkraft wählt beim Anlegen einer Tafel ihre Klasse. Ein angemeldetes Kind tippt die Kachel an und landet mit seinem Namen direkt in der Tafel seiner Klasse, ohne Raumcode. Neuere Fassungen bekommen dabei die Namen aller Kinder der Klasse, damit die Lehrkraft sieht, wer noch nicht angemeldet ist.
- **Vorbereiten:** Öffnet eine Lehrkraft die DigiLernbühne aus der Zentrale, bekommen neuere Fassungen vorher die Namen der Kinder aus ihren eigenen Klassen (ein Admin: aus allen). So lassen sich Sitzplan und Gruppen vorbereiten, bevor ein Kind angemeldet ist. Antwortet die DigiLernbühne nicht binnen 2 Sekunden, öffnet sie ohne die Listen. Die Namen liegen dort nur im Arbeitsspeicher, höchstens 12 Stunden oder bis „Alle abmelden“. Die DigiLernbühne speichert von den Kindern weiter nichts.
- **Notzugang:** Die PIN (in der Zentrale unter **🔑 Lehrer-PIN**) gilt weiter. Raumcode und freie Namen gehen wie bisher.
- **Konto löschen:** Vorlagen und Verläufe gehen an den Admin. Läuft die DigiLernbühne gerade nicht, holt die Zentrale das beim nächsten Start nach.
- **Nach dem Update:** die DigiLernbühne aktualisieren und einmal neu starten, damit sie das Geheimnis bekommt.

Im **Klassenquiz** (selbst ergänzt „Von GitHub“, sobald seine Fassung das kann; die Zentrale erkennt es am Repo):

- **Lehrkräfte:** **🔑 Admin-Bereich** öffnet die Seite der Lehrkraft ohne PIN. Wer mehrere Klassen hat, wählt nach dem Start eines Quiz, welche spielt. Die Quizze sehen alle Lehrkräfte.
- **Kinder:** Die Kachel führt ohne Code in das Quiz ihrer Klasse, mit Kinderliste gleich mit ihrem Namen. Ohne Kinderliste geben sie nur einen Spitznamen ein.
- **Alle abmelden** im Kinder-Dialog meldet die Klasse auch dort ab. Ein laufendes Quiz spielt sie noch zu Ende.
- **Notzugang:** Die PIN (in der Zentrale unter **🔑 Lehrer-PIN**) und der Code vom Beamer gelten weiter.
- **Nach dem Update:** das Klassenquiz aktualisieren und einmal neu starten, damit es das Geheimnis bekommt.

**Neue Apps** (selbst ergänzt, mit eigenem Server) brauchen dafür keine Änderung an der Zentrale. Kann eine App die Anmeldung, sagt sie das der Zentrale selbst, sobald sie läuft:

- **Erlauben:** Auf ihrer Karte erscheint für Admins **Erlauben …**. Der Dialog zeigt, was die App bekommt: Name und Klassen der Lehrkräfte, Name und Klasse des Kindes, auf Wunsch der App auch die Namen aller Kinder der Klasse. Vorher bekommt sie nichts. Danach startet sie einmal neu.
- **Zurücknehmen:** im Menü **⋯ Mehr** unter **🔑 Anmeldung über die Zentrale**. Will die App später mehr Daten, fragt die Zentrale neu.
- **Noch nicht dabei:** Klassen sichern und löschen sowie die Übergabe gelöschter Konten. Was die App dazu gespeichert hat, bleibt dort liegen.
- **Selbst einbauen:** [Anleitung mit Beispiel-App](docs/anmeldung-fuer-neue-apps.md)

### Klassen sichern und löschen (Schuljahreswechsel)

- **Klasse sichern:** **⋯ Mehr → 💾 Klasse sichern** an der Klasse. Die ZIP-Datei enthält die Klasse aus der Zentrale (mit Kinderliste, Codes nur als Hash) und ihre Daten aus der NetzWerkstatt und der Zeitstrahl-Werkstatt. Das dürfen alle Lehrkräfte der Klasse.
- **Klasse löschen:** **⋯ Mehr → Klasse löschen …** zeigt, was wo wegfällt, z. B. „NetzWerkstatt: 5 Kinder, 12 Arbeiten“. **Vorher sichern** ist angehakt. Gelöscht wird in der Zentrale und in den Apps. Das darf die Hauptlehrkraft oder ein Admin.
- **📦 Schuljahreswechsel …** (nur Admin, über der Klassenliste): mehrere Klassen anhaken, in einer ZIP-Datei sichern und löschen. Konten bleiben. Im selben Dialog spielt ein Admin Klassen aus einer Sicherung wieder ein. Ist der Klassencode inzwischen vergeben, bekommt die Klasse einen neuen; gibt es die Hauptlehrkraft nicht mehr, gehört sie dem Admin.
- **Konto löschen:** Die Klassen, die eigenen Zeitstrahlen (Zeitstrahl-Werkstatt) und die eigenen Wettbewerbe (Coding-Wettbewerb) und die Vorlagen und Verläufe (DigiLernbühne) der Lehrkraft gehen an den Admin, der löscht. Wettbewerbe, die sie nur mitbetreut hat, bleiben bei ihrem Besitzer.
- **So funktioniert es:** Läuft eine App, sichert, löscht und spielt sie selbst ein (Einmal-Schlüssel wie beim Anmelden). Läuft sie nicht, arbeitet die Zentrale direkt mit den Dateien im App-Ordner. Läuft eine ältere Fassung, bricht die Zentrale mit einem Hinweis ab, statt ihr die Dateien unter den Füßen wegzuziehen. Der Coding-Wettbewerb kennt keine Klassen; Wettbewerbe sichert und löscht man dort selbst.

## Sicherung und Wiederherstellung

**☰ Mehr → Sicherung** in der Verwaltung sichert Einstellungen und Daten als eine ZIP-Datei auf dem Gerät, an dem du gerade sitzt. Läuft die Zentrale auf dem Raspberry Pi, liegt die Sicherung damit nicht auf dessen SD-Karte.

Alle Teile sind angehakt. Wer nur eine oder zwei Apps sichern will, hakt die anderen ab.

| Teil | Was gesichert wird |
| --- | --- |
| Schulapp-Zentrale | `zentrale-einstellungen.json`: Apps, Reihenfolge, Sichtbarkeit, Farb-Thema, selbst ergänzte Apps |
| Coding-Wettbewerb | `.env`, `data/` (die Datenbank wird stimmig kopiert, auch während die App läuft), `uploads/` |
| Zeitstrahl-Werkstatt | `einstellungen.txt`, `daten/` ohne `daten/sicherungen` (die eigenen Tageskopien der Werkstatt) |
| NetzWerkstatt | `netzwerkstatt-daten.json` (Klassen und Lehrer-Passwort) |
| Scratch-Anleitungen | `einstellungen.ini` (Name, Sterne), `data/anleitungen.json`; die PDFs nur mit dem Häkchen **PDF-Anleitungen mitsichern** |

Das Maus- und Tastatur-Training hat keine Daten in der Zentrale, der Fortschritt steht nur im Browser des jeweiligen Geräts. Bei selbst ergänzten Apps weiß die Zentrale nicht, wo die Daten liegen, und sichert sie nicht.

**Wiederherstellen:** im selben Dialog die ZIP-Datei auswählen. Die Zentrale zeigt, was darin steckt (alles angehakt), und spielt nur das Angehakte ein. Dabei gilt:

- Laufende Apps werden kurz gestoppt und danach wieder gestartet.
- Ordner wie `daten/` oder `uploads/` werden ganz durch den Stand aus der Sicherung ersetzt. PDFs der Scratch-Anleitungen kommen nur dazu, gelöscht wird dort nichts.
- Die Konten der Lehrkräfte kommen mit (auch ihre Passwörter, als Hash). Danach meldet man sich neu an. Eine ältere Sicherung ohne Konten lässt die Konten auf dem Gerät, wie sie sind.
- Die Ordner der Apps, Port und „Verwaltung im Schulnetz“ der Zentrale bleiben, wie sie auf diesem Rechner sind. So lässt sich eine Sicherung vom Windows-PC auch auf dem Pi einspielen.
- Vorher legt die Zentrale eine Sicherung des jetzigen Stands in `sicherungen/` an (die letzten fünf bleiben).
- Eine App muss auf dem Rechner installiert sein, bevor ihre Daten zurückkommen. Nach einem SD-Karten-Defekt also erst die Zentrale einrichten, die Apps installieren, dann wiederherstellen.

## Neue Apps ergänzen

**＋ App hinzufügen** in der Verwaltung, dann wählen, woher die App kommt:

<img src="docs/bilder/app-hinzufuegen.png" width="70%" alt="Dialog „App hinzufügen“ mit „Von GitHub“ ausgewählt: Link zum Repository eingefügt, darunter „Erkannt: HTML-App“ mit dem Zielordner, Name und Beschreibung schon ausgefüllt und der Knopf „Hinzufügen und installieren“">

| Art | Wofür | Was man einträgt |
| --- | --- | --- |
| 🐙 Von GitHub | Eine App aus einem öffentlichen GitHub-Repository | Nur den Link aus dem Browser, z. B. `https://github.com/Name/Projekt` |
| 🔗 Link | Eine Website im Internet oder im Schulnetz | Link |
| 📦 ZIP-Datei | Eine HTML-App als ZIP-Datei, z. B. vom Lehrer-PC auf den Pi | Nur die ZIP-Datei auswählen |
| 📁 HTML-Ordner | Eine Web-App aus Dateien, die schon auf dem Rechner liegt (wie das Maus- und Tastatur-Training) | Ordner und Startdatei |
| ⚙️ Eigener Server | Ein Programm, das einen Webserver startet | Ordner, Startbefehl (z. B. `python server.py`), Port, Seite für die Klasse |

**Von GitHub:** Die Zentrale schaut ins Repository und erkennt selbst, ob es eine HTML-App ist (`index.html`, auch in `docs/` o. ä.) oder ein Server (`package.json` mit `start`, `server.py`, `app.py` …). Name und Beschreibung übernimmt sie aus dem Repository. **Hinzufügen und installieren** lädt die App sofort in den Ordner `apps/` der Zentrale, den Fortschritt zeigt ihre Karte. Danach bringt **Aktualisieren** sie auf den neuesten Stand. Unter „Mehr Optionen“ lassen sich ein anderer Ordner, die Startdatei und der Admin-Bereich ändern. Braucht ein Server Pakete (`npm install`, `pip install -r requirements.txt`), weist der Dialog darauf hin. Für die eingebauten Apps (oben in der Tabelle) meldet der Dialog, dass es sie schon gibt; sie werden auf ihrer eigenen Karte installiert. Wurde eine davon früher selbst über „App hinzufügen“ ergänzt, übernimmt die eingebaute App beim nächsten Start der Zentrale deren Ordner, Sichtbarkeit, Platz in der Reihenfolge und Profile, die doppelte Karte verschwindet.

**Maus-Training und Tastatur-Training** waren früher zwei eigene Apps. Sie sind jetzt eine App, das Maus- und Tastatur-Training mit einer Startseite für beide Trainings. Beim ersten Start nach dem Update übernimmt die neue Karte Platz, Sichtbarkeit und Profile der alten; installiert wird sie einmal auf ihrer Karte mit **Installieren**. Die alten Ordner `apps/maus-training` und `apps/tastatur-training` nutzt die Zentrale nicht mehr, sie können gelöscht werden. Der Fortschritt der Schüler bleibt erhalten, weil er im Browser unter derselben Adresse der Zentrale liegt.

**Server-Programme aus einem GitHub-Release** (z. B. Go-Apps als eine einzige Datei): Liegen im neuesten Release Programme mit Betriebssystem und Prozessor im Namen (`app-linux-arm64`, `app-windows-amd64.exe`, `App-Mac.zip` …), erkennt die Zentrale die App als Server-Programm, ganz ohne Zusatzdatei im Repository. Sie lädt das Programm für den eigenen Rechner (Windows, Mac, Linux, Raspberry Pi mit 64 oder 32 Bit) nach `apps/<id>`, entpackt Pakete und sucht darin das passende Programm. Aus dem README liest sie, wie der Port übergeben wird (`-port`, `--port`, `-addr :8080` …), welche Seiten für die Klasse (`/schueler`) und die Lehrkraft (`/lehrkraft`, `/admin`) gedacht sind und den Namen aus der ersten Überschrift. Im Startbefehl setzt sie `{programm}` und `{port}` ein, z. B. `{programm} -addr :{port}`; den Port bekommt die App zusätzlich als Umgebungsvariable `PORT`. Alles lässt sich vor dem Installieren im Dialog ändern. **Aktualisieren** holt das Programm aus dem neuesten Release; Daten der App im Ordner bleiben. Kennt das Programm laut seiner Hilfe (`-h`) die Befehle `-pin-status`, `-neue-pin` und `-pin-stdin` mit `-json` (z. B. die DigiLernbühne), gibt es auf der Karte den Knopf **Lehrer-PIN**: Die PIN ist verdeckt und erscheint erst bei **Zeigen**, wie bei den anderen Apps. **PIN zurücksetzen** vergibt eine zufällige sechsstellige PIN oder eine eigene (4 bis 64 Zeichen, geht nur über die Standardeingabe an die App, nie über die Kommandozeile); auf Wunsch startet die Zentrale die App danach neu. Ist vor dem ersten Start noch keine PIN gesetzt, vergibt die Zentrale selbst eine. Die Zentrale merkt sich jede PIN, die sie setzt, in `zentrale-einstellungen.json` (und damit auch in der Sicherung), schreibt sie aber nie ins Protokoll; PIN-Zeilen aus der Ausgabe der App sind dort verdeckt. Den Datenordner nimmt sie aus dem Startbefehl (`-daten …`). Ältere Versionen ohne diese Befehle bekommen den Hinweis, die App zu aktualisieren.

**ZIP-Datei:** Die Datei wird im Browser ausgewählt und zur Zentrale hochgeladen, auf dem Pi also ohne SSH oder USB-Stick. Die Zentrale prüft sie vorher (keine Pfade aus dem Ordner hinaus, keine Verknüpfungen, kein Passwortschutz, höchstens 2 GB) und entpackt sie in `apps/<id>`. Liegt alles in einem einzigen Oberordner, fällt diese Ebene weg. Die Startdatei erkennt sie wie bei GitHub (`index.html`, auch in `dist/`, `docs/` o. ä.). Steckt nur Quellcode darin, der erst gebaut werden muss, weist der Dialog darauf hin. **Neue ZIP-Datei hochladen** auf der Karte tauscht den Inhalt aus; Name, Symbol und Sichtbarkeit bleiben. Nur für HTML-Apps ohne eigenes Server-Programm.

Dazu Name, Symbol (ein Emoji), eine kurze Beschreibung für die Kachel und auf Wunsch die Adresse des Admin-Bereichs (z. B. `/admin`). Auch bei HTML-Ordnern und eigenen Servern lässt sich ein GitHub-Repository eintragen. Dann gibt es **Aktualisieren** und, solange der Ordner noch fehlt, **Von GitHub installieren**.

Eigene Apps lassen sich bearbeiten und wieder entfernen. Der Ordner auf dem Rechner bleibt dabei erhalten, außer bei Apps aus einer ZIP-Datei: Deren Ordner in `apps/` hat die Zentrale selbst angelegt und entfernt ihn mit.

HTML-Ordner liefert die Zentrale gepackt aus, und die Geräte behalten die Dateien: Beim nächsten Öffnen fragen sie nur kurz nach, ob es eine neue Fassung gibt. Auch große Apps (etwa eine HTML-Datei mit 13 MB) gehen so nur einmal je Version über das WLAN, gepackt meist mit gut der Hälfte der Größe.

## Raspberry Pi

Die Zentrale läuft mit allen eingebauten Apps auf einem Raspberry Pi 4 oder 5 mit Raspberry Pi OS ab Bookworm (dort gibt es Python 3.11 für den Coding-Wettbewerb, Trixie bringt Python 3.13 mit). 2 GB Arbeitsspeicher reichen für alle Apps gleichzeitig. Der Pi braucht keinen Bildschirm: Bedient wird die Verwaltung vom Laptop der Lehrkraft aus.

1. **Holen,** per SSH auf dem Pi, am besten mit git (dann gehen Updates per `git pull`):
   ```bash
   git clone https://github.com/Obi-Wahn/schulapp-control-center.git
   cd schulapp-control-center
   ```
2. **Einrichten:**
   ```bash
   ./pi-einrichten.sh
   ```
   Das Skript installiert Python und git, dazu Node.js 24 (LTS) von [NodeSource](https://github.com/nodesource/distributions), weil Debian nur das ältere Node 20 mitbringt. Klappt NodeSource nicht (oder auf einem 32-Bit-System), nimmt es das Node.js von Debian, damit läuft die Zeitstrahl-Werkstatt auch. Danach fragt es das Passwort des Admin-Kontos ab, erlaubt auf Wunsch die Verwaltung im Schulnetz, Neustart und Herunterfahren sowie System-Updates aus der Verwaltung und richtet den Dienst `schulapp-zentrale` ein. Ab dann startet die Zentrale bei jedem Einschalten von selbst, ohne Browser und ohne offenes Terminal. Am Ende zeigt es die Adressen, etwa `http://192.168.178.78:8000/verwaltung`.
3. **Apps installieren:** in der Verwaltung bei jeder App **Von GitHub installieren**. Die NetzWerkstatt holt die Zentrale passend für den Pi (ARM); dafür braucht es eine NetzWerkstatt-Version, deren Linux-Paket `netzwerkstatt-arm64` enthält.
4. **Feste Adresse:** Die Adresse des Pi im Router reservieren (oder mit `sudo nmtui` fest einstellen), sonst ändern sich Adresse und QR-Code.
5. **Uhrzeit:** Der Pi 4 hat keine Uhr mit Batterie. Ohne Internet läuft er mit der Zeit weiter, zu der er zuletzt lief. Mit `timedatectl` prüfen, bei Bedarf `sudo timedatectl set-timezone Europe/Berlin` und `sudo date -s "2026-10-05 08:00"`. Wichtig vor allem für den Coding-Wettbewerb (Restzeit, Zeitstempel).

Im Alltag:

| Was | Befehl |
| --- | --- |
| Läuft die Zentrale? | `sudo systemctl status schulapp-zentrale` |
| Betriebssystem des Pi aktualisieren | in der Verwaltung **System-Updates**, dann **Prüfen** und **Installieren** (oder `sudo apt update && sudo apt full-upgrade`) |
| Pi neu starten oder ausschalten | in der Verwaltung **↻ Pi neu starten** bzw. **⏼ Pi herunterfahren** (oder `sudo reboot` / `sudo poweroff`) |
| Neu starten (auch nach **⏻ Zentrale beenden** in der Verwaltung) | `sudo systemctl restart schulapp-zentrale` |
| Ausgaben ansehen | `journalctl -u schulapp-zentrale -f` |
| Passwort des Admin-Kontos ändern (z. B. vergessen) | `python3 starten.py --passwort` |
| Autostart abschalten | `./pi-einrichten.sh --entfernen` |
| Zentrale aktualisieren | in der Verwaltung **Updates prüfen**, dann **Zentrale aktualisieren** (oder `git pull` und `sudo systemctl restart schulapp-zentrale`) |

**Neustart und Herunterfahren aus der Verwaltung:** Beide Knöpfe fragen vorher nach, stoppen dann alle Apps sauber und geben erst danach den Befehl. Nach einem Neustart lädt sich die Verwaltung von selbst neu, sobald die Zentrale wieder läuft. Ausgeschaltet lässt sich der Pi nur am Gerät wieder einschalten (Strom trennen und wieder anschließen). Damit das geht, legt `pi-einrichten.sh` die Datei `/etc/sudoers.d/schulapp-zentrale` an. Sie erlaubt dem Benutzer der Zentrale genau `systemctl poweroff` und `systemctl reboot` ohne Passwort, sonst nichts; `./pi-einrichten.sh --entfernen` löscht sie wieder. Die Knöpfe erscheinen nur, wenn das eingerichtet ist, unter Windows und macOS also nie.

**WLAN aus der Verwaltung:** Der Knopf **WLAN** im Pi-Kasten (nur für Admins) zeigt das verbundene Netz, die Netze in der Nähe und die gemerkten Netze. Nach **Verbinden** und dem WLAN-Passwort wechselt der Pi das Netz und merkt es sich; versteckte Netze gehen mit **Verstecktes Netz …**. Klappt es innerhalb von 45 Sekunden nicht, wird das neue Netz wieder vergessen, der Pi kehrt ins alte zurück, und das Fenster nennt den Grund. Bist du selbst über das WLAN verbunden, kann die Seite beim Wechsel abreißen, und der Pi hat danach meist eine andere Adresse; am sichersten geht es per LAN-Kabel. Das Passwort geht wie die ganze Verwaltung unverschlüsselt (http) an den Pi, also am besten per Kabel oder in einem vertrauten Netz eingeben. Es steht danach nur in der Verbindungsdatei von NetworkManager (nur für root lesbar), nicht in den Einstellungen der Zentrale und nicht in ihren Protokollen. Nicht möglich sind Netze mit Benutzername und Passwort (WPA-Enterprise, z. B. eduroam) und Netze mit Anmeldeseite im Browser; reine WPA3-Netze klappen nicht auf jedem Pi. Dafür legt `pi-einrichten.sh` (auf Wunsch) das Hilfsprogramm `/usr/local/sbin/schulapp-wlan` an (eine Kopie von `zentrale/pi_wlan.py`, die root gehört) und die Regel `/etc/sudoers.d/schulapp-wlan`, die nur dessen vier Aktionen `status`, `suchen`, `verbinden` und `entfernen` erlaubt. Das geht nur mit NetworkManager (bei Raspberry Pi OS ab Bookworm der Standard). Nach einem Update der Zentrale, das das Hilfsprogramm ändert, `./pi-einrichten.sh` noch einmal aufrufen; `--entfernen` löscht beides wieder.

**System-Updates aus der Verwaltung:** Der Knopf **System-Updates** im Pi-Kasten öffnet ein Fenster. **Prüfen** lädt die Paketlisten und zeigt, welche Pakete neu sind, installiert aber nichts. **Installieren** fragt nach und spielt dann alles ein, wie `sudo apt full-upgrade`. Bei geänderten Konfigurationsdateien behält apt die vorhandene. Das Update läuft als eigener Dienst weiter, auch wenn der Browser zu ist oder die Zentrale neu startet; den Fortschritt und die Ausgaben von apt zeigt das Fenster. Wurden Kernel oder Firmware erneuert, erscheint „Neustart nötig“ mit dem Knopf zum Neustarten. Am besten nicht während des Unterrichts installieren und den Strom erst trennen, wenn es fertig ist. Dafür legt `pi-einrichten.sh` (auf Wunsch) drei Dinge an: das Hilfsprogramm `/usr/local/sbin/schulapp-systemupdate` (eine Kopie von `zentrale/pi_systemupdate.py`, die root gehört, damit sie niemand ohne sudo ändern kann), den Dienst `schulapp-systemupdate@.service` und die Regel `/etc/sudoers.d/schulapp-systemupdate`. Die Regel erlaubt nur `systemctl start --no-block schulapp-systemupdate@pruefen.service` und `…@installieren.service`; einzelne Pakete installieren oder entfernen kann die Zentrale damit nicht. Nach einem Update der Zentrale, das das Hilfsprogramm ändert, `./pi-einrichten.sh` noch einmal aufrufen. `./pi-einrichten.sh --entfernen` löscht alles wieder.

Ohne Dienst geht es auch von Hand: `./starten-linux.sh --kein-browser`. Dann endet die Zentrale aber mit dem SSH-Fenster. `python3 starten.py --passwort` und `--verwaltung-im-netz` funktionieren auf jedem Rechner ohne Bildschirm.

## Wenn etwas nicht klappt

- **„Port … ist schon belegt“:** Läuft die App schon in einem eigenen Fenster? Dann dort beenden. Sonst unter „Einstellungen“ einen anderen Port eintragen. Die Verwaltung warnt, wenn zwei Apps denselben Port nutzen.
- **„abgebrochen“:** Im **Protokoll** steht, warum.
- **Coding-Wettbewerb startet nicht:** Unter „Einstellungen“ erst ein Admin-Passwort festlegen. Beim allerersten Start richtet sich die Plattform selbst ein; das braucht einmal Internet und dauert etwas.
- **Zeitstrahl-Werkstatt:** braucht Node.js. Das Passwort für die Lehrkraft-Ansicht an anderen Geräten lässt sich unter „Einstellungen“ festlegen.
- **Pfade unter Windows:** Im Explorer Rechtsklick auf den Ordner → „Als Pfad kopieren“ und einfügen; die Anführungszeichen dürfen stehen bleiben.
- **Coding-Wettbewerb und Python-Version:** Die Plattform braucht Python 3.11 oder neuer. Läuft die Zentrale mit einem älteren Python (z. B. dem vorinstallierten auf dem Mac), sucht sie selbst ein passendes installiertes Python.
- **„Repository nicht erreichbar“:** Das GitHub-Repository der App ist privat (oder umbenannt bzw. gelöscht). Die Zentrale meldet sich bewusst nicht bei GitHub an, deshalb gehen dann Installieren, Aktualisieren und die Suche nach Updates nicht; eine installierte App läuft trotzdem. Abhilfe: Die Besitzerin oder den Besitzer bitten, das Repository öffentlich zu machen oder die App als ZIP weiterzugeben, und den entpackten Ordner bei der App eintragen.
- **Keine Verbindung zu GitHub:** Starten, Stoppen und die Startseite gehen ohne Internet. Nur Aktualisieren und Installieren brauchen es.

## Dateien

```
starten.py                     Startet die Zentrale
starten-*.bat/.command/.sh     Startdateien zum Doppelklicken
pi-einrichten.sh               Raspberry Pi: Programme installieren, Autostart als Dienst
zentrale/katalog.py            Die eingebauten Apps: Start, Einstellungen, Update-Weg, geschützte Dateien
zentrale/server.py             Webserver: Startseite, Verwaltung, Schnittstelle
zentrale/prozesse.py           Apps starten, stoppen, wieder übernehmen
zentrale/mitbeenden.py         Apps enden mit der Zentrale (Windows: Job-Objekt, Mac/Linux: Wächter)
zentrale/waechter.py           Wächter-Prozess für Mac und Linux
zentrale/aktualisieren.py      Versionen vergleichen, von GitHub installieren und aktualisieren
zentrale/programme.py          Server-Programme aus GitHub-Releases: passendes Paket, Port und Seiten aus dem README
zentrale/pin.py                Lehrkraft-PIN solcher Programme einrichten und zurücksetzen (JSON-Befehle)
zentrale/einstellungen.py      Einstellungen der Apps lesen und schreiben
zentrale/dateien.py            ini-, .env- und txt-Dateien ändern, ohne Kommentare zu verlieren
zentrale/konfig.py             Eigene Einstellungen und selbst ergänzte Apps
zentrale/konto.py              Konten, Rollen und Anmeldung der Verwaltung
zentrale/klassen.py            Klassen mit Klassencode und Lehrkräften
zentrale/klassensicherung.py   Klassen sichern, löschen und wieder einspielen (mit den Apps)
zentrale/kinder.py             Kinder einer Klasse, Anmeldekarten und Anmeldung auf der Startseite
zentrale/einmalschluessel.py   Einmal-Schlüssel: angemeldet in Apps wie die NetzWerkstatt
zentrale/freigabe.py           Anmeldung für neue Apps: ihre Angaben lesen, Erlaubnis des Admins
zentrale/sicherung.py          Sicherung und Wiederherstellung als ZIP-Datei
zentrale/messwerte.py          Zustand des Geräts: Temperatur, Auslastung, Speicher, Laufzeit, Strom
zentrale/wlan.py               WLAN des Pi aus der Verwaltung (dazu pi_wlan.py, das Hilfsprogramm)
web/                           Startseite und Verwaltung (HTML, CSS, JavaScript)
docs/anmeldung-fuer-neue-apps.md  Anleitung: So nimmt eine neue App die Anmeldung an
docs/beispiel-app/             Kleine Beispiel-App dazu
tests/                         Tests:  python3 -m unittest -v
zentrale-einstellungen.json    legt die Zentrale beim ersten Start an (nicht im Repository)
logs/                          Protokolle der Apps (nicht im Repository)
apps/                          von der Zentrale installierte Apps (nicht im Repository)
sicherungen/                   automatische Sicherungen vor dem Wiederherstellen (nicht im Repository)
zentrale-geheimnis             Geheimnis für die Einmal-Schlüssel (nicht im Repository, nicht in der Sicherung)
```

Die Zentrale braucht nur Python 3.9 oder neuer, keine weiteren Pakete. Sie läuft unter Windows, macOS und Linux, auch auf dem Raspberry Pi; die Tests laufen auf GitHub auf allen drei Systemen. Der QR-Code stammt aus der NetzWerkstatt.

## Lizenz

MIT, siehe [LICENSE](LICENSE).
