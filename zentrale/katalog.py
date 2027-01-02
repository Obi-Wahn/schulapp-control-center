"""Die Schul-Apps, die die Zentrale kennt.

Für jede App steht hier, wie sie heißt, wo sie auf GitHub liegt, wie sie
gestartet wird, wo ihre Einstellungen stehen und welche Dateien bei einem
Update nie angefasst werden dürfen. Alles Weitere (Starten, Aktualisieren,
Einstellungen schreiben) ist allgemein und liest nur diese Beschreibung.
"""

import platform
import sys

# Felder im Einstellungs-Formular:
#   art "text" | "zahl" | "janein" | "passwort" (wird nie angezeigt, nur gesetzt)
#   ort  wo der Wert steht:
#        ("ini", Abschnitt, Schlüssel)  Datei aus App["einstellungen_datei"]
#        ("env", Schlüssel)              .env der App
#        ("txt", Schlüssel)              Zeilen „schluessel = wert“
#        ("zentrale", Schlüssel)         nur in zentrale.ini (z. B. Startoptionen)
#
# „sicherung“: was „Sicherung herunterladen“ von der App mitnimmt.
#   pfade   Dateien und Ordner im App-Ordner. Ordner werden beim Wiederherstellen
#           ganz ersetzt (bis auf „ohne“), damit kein alter Stand übrig bleibt.
#   ohne    Unterordner, die nicht mitkommen und beim Wiederherstellen bleiben
#   gross   ein großer Ordner, der nur auf Wunsch mitkommt (Häkchen in der Verwaltung).
#           Beim Wiederherstellen kommt er dazu, gelöscht wird darin nichts.

# Ports in Hunderterschritten: Die zweite Ziffer ist die App-Nummer.
# 8000 Zentrale, 8100 Scratch, 8200 Wettbewerb, 8300 NetzWerkstatt,
# 8400 Zeitstrahl, ab 8500 selbst ergänzte Apps.
ZENTRALE_PORT = 8000
ERSTER_EIGENER_PORT = 8500
PORT_SCHRITT = 100

# Bis Dezember 2026 galten andere Ports. Steht einer davon noch in den
# Einstellungen, zieht die Zentrale ihn einmal auf das neue Schema um.
ALTER_ZENTRALE_PORT = 8070
ALTE_PORTS = {
    "scratch-anleitungen": 8001,
    "challenge-plattform": 8000,
    "netzwerkstatt": 8081,
    "zeitstrahl-werkstatt": 8080,
}


def _netzwerkstatt_programm(system=None, prozessor=None):
    """Name der ausführbaren Datei aus dem Release-Paket für dieses System."""
    system = system or sys.platform
    prozessor = (prozessor or platform.machine()).lower()
    if system.startswith("win"):
        return "NetzWerkstatt.exe"
    if system == "darwin":
        return "netzwerkstatt-apple" if prozessor == "arm64" else "netzwerkstatt-intel"
    # Linux: PC oder Raspberry Pi (64-Bit-Pi-OS meldet aarch64, 32-Bit armv7l)
    if prozessor in ("aarch64", "arm64"):
        return "netzwerkstatt-arm64"
    if prozessor.startswith("arm"):
        return "netzwerkstatt-arm"
    return "netzwerkstatt"


def _netzwerkstatt_paket():
    if sys.platform.startswith("win"):
        return "NetzWerkstatt-Windows.zip"
    if sys.platform == "darwin":
        return "NetzWerkstatt-Mac.zip"
    return "NetzWerkstatt-Linux.tar.gz"


def node_hinweis():
    """Wie man Node.js auf diesem System bekommt."""
    if sys.platform.startswith("linux"):
        return "Bitte im Terminal installieren: sudo apt install nodejs"
    return "Bitte von nodejs.org die Version „LTS“ installieren."


# Selbst ergänzte Apps (von GitHub), die die Anmeldung der Zentrale kennen. Erkannt am Repo,
# ohne Datei im Repo der App. Die Kachel und „Admin-Bereich“ bringen dann Einmal-Schlüssel mit.
# Neue Apps gehören nicht hierher: Sie nennen ihre Angaben selbst, und ein Admin erlaubt es
# auf ihrer Karte (siehe freigabe.py). Hier steht nur, was aus der Zeit davor stammt.
ZENTRALE_ANMELDUNG_NACH_REPO = {
    # Lehrkräfte kommen mit ihrem Konto an, Kinder mit ihrem Namen direkt in die Tafel ihrer
    # Klasse. Wird ein Konto gelöscht, gehen seine Vorlagen und Verläufe an den Admin; läuft die
    # DigiLernbühne gerade nicht, holt die Zentrale das nach. Die Klassenliste („Wer fehlt noch?“)
    # bekommt sie nur, wenn ihre Fassung danach fragt: Ältere nehmen so lange Schlüssel nicht an.
    # Öffnet eine Lehrkraft die DigiLernbühne, bekommt sie die Listen vorab („namensliste_vorab“).
    "obi-wahn/digilernbuehne": {"app": "digilernbuehne", "umgebung": "DIGILERNBUEHNE_ZENTRALE_SCHLUESSEL",
                                "lehrkraft": "/lehrkraft", "schueler": "/schueler",
                                "namensliste": "auf_wunsch", "namensliste_vorab": "/api/zentrale/klassenliste",
                                "konten_nachholen": True},
    # Lehrkräfte kommen ohne PIN hinein. Spielt ihre Klasse, sind Kinder ohne Code dabei. Das Quiz
    # speichert nichts zu Konten, Klassen oder Kindern.
    "obi-wahn/klassenquiz": {"app": "klassenquiz", "umgebung": "KLASSENQUIZ_ZENTRALE_SCHLUESSEL",
                             "lehrkraft": "/lehrkraft", "schueler": "/schueler"},
}


APPS = [
    {
        "id": "maus-und-tastatur-training",
        "name": "Maus- und Tastatur-Training",
        "symbol": "⌨️🖱️",  # zwei Zeichen: Tastatur groß, Maus klein darüber
        "beschreibung": "Maus und Tastatur üben: klicken, ziehen, scrollen, tippen und Tastenkürzel.",
        "repo": "Obi-Wahn/maus-und-tastatur-training",
        "ordnernamen": ["maus-und-tastatur-training"],
        "erkennung": "index.html",
        # Kein eigener Server: Die Zentrale liefert die Dateien selbst aus.
        # index.html ist die Startseite, von dort geht es zu beiden Trainings.
        "art": "statisch",
        "startseite": "index.html",
        "update": "zweig",
        "geschuetzt": [],
        "felder": [],
    },
    {
        "id": "scratch-anleitungen",
        "name": "Scratch-Anleitungen",
        "symbol": "🐱",
        "beschreibung": "Alle Scratch-Anleitungen der Programmier-AG nach Themen.",
        "repo": "Obi-Wahn/Scratch-Anleitungen-Website",
        "ordnernamen": ["Scratch-Anleitungen-Website", "scratch-anleitungen-website"],
        "erkennung": "start_server.py",
        "art": "server",
        "befehl": "python",
        "argumente": ["start_server.py"],
        "einstellungen_datei": "einstellungen.ini",
        "port": ("ini", "Website", "port"),
        "standard_port": 8100,
        "pfad_schueler": "/",
        "pfad_lehrkraft": "/",
        "admin": {"pfad": "/", "hinweis": "Kategorien mit dem Stern markieren geht nur an diesem PC."},
        "update": "zweig",
        "geschuetzt": ["data", "einstellungen.ini"],
        "sicherung": {"pfade": ["einstellungen.ini", "data/anleitungen.json"],
                      "gross": {"pfad": "data", "titel": "PDF-Anleitungen mitsichern"}},
        "felder": [
            {"name": "name", "titel": "Name der Website", "art": "text",
             "ort": ("ini", "Website", "name")},
            {"name": "port", "titel": "Port", "art": "zahl",
             "ort": ("ini", "Website", "port")},
            {"name": "browser", "titel": "Beim Start den Browser öffnen", "art": "janein",
             "ort": ("ini", "Website", "browser_oeffnen")},
        ],
        "hinweis_einstellungen": "Die PDFs liegen nur lokal im Ordner „data“ der Website.",
    },
    {
        "id": "challenge-plattform",
        "name": "Coding-Wettbewerb",
        "symbol": "🏆",
        "beschreibung": "Coding-Challenges und Wettbewerbe im Team.",
        "repo": "Obi-Wahn/challenge_plattform",
        "ordnernamen": ["challenge_plattform", "challenge-plattform"],
        "erkennung": "starter.py",
        "art": "server",
        "befehl": "python",
        "mindest_python": (3, 11),
        "argumente": ["starter.py", "--ohne-browser"],
        "einstellungen_datei": ".env",
        "port": ("env", "PORT"),
        "standard_port": 8200,
        "pfad_schueler": "/",
        "pfad_lehrkraft": "/admin",
        "admin": {"pfad": "/admin", "hinweis": "Anmelden mit dem Admin-Passwort aus den Einstellungen."},
        # Lehrkräfte kommen mit ihrem Konto an (eigene und geteilte Wettbewerbe). Kinder melden
        # sich dort weiter selbst als Team an: kein Schlüssel für die Kachel („schueler“ fehlt).
        # Wird ein Konto gelöscht, gehen seine Wettbewerbe an den Admin (in der Datenbank).
        "zentrale_anmeldung": {"app": "challenge-plattform", "umgebung": "WETTBEWERB_ZENTRALE_SCHLUESSEL",
                               "lehrkraft": "/zentrale", "konten_datenbank": "data/challenge.db"},
        "update": "release",
        "geschuetzt": [".env", "data", "uploads", "logs", ".venv"],
        # Die Datenbank in data/ kopiert die Zentrale mit SQLite selbst, auch während die App läuft
        "sicherung": {"pfade": [".env", "data", "uploads"]},
        "felder": [
            {"name": "port", "titel": "Port", "art": "zahl", "ort": ("env", "PORT")},
            {"name": "admin_passwort", "titel": "Admin-Passwort (mind. 8 Zeichen)",
             "art": "passwort", "ort": ("env", "ADMIN_PASSWORD"), "min": 8},
            {"name": "lan_adresse", "titel": "Adresse im Schulnetz (nur nötig ohne Router)",
             "art": "text", "ort": ("env", "LAN_ADRESSE")},
        ],
        "hinweis_einstellungen": "Beim ersten Start richtet die Plattform sich selbst ein, dafür braucht es einmal Internet.",
    },
    {
        "id": "netzwerkstatt",
        "name": "NetzWerkstatt",
        "symbol": "🌐",
        "beschreibung": "Netzwerke bauen und den Datenpaketen zuschauen.",
        "repo": "Obi-Wahn/NetzWerkstatt",
        "ordnernamen": ["NetzWerkstatt", "netzwerkstatt", "NetzWerkstatt-Windows",
                        "NetzWerkstatt-Linux", "NetzWerkstatt-Mac"],
        "erkennung": None,  # Programmdatei je System, siehe programm()
        "art": "server",
        "befehl": "programm",
        "programm": _netzwerkstatt_programm,
        "release_paket": _netzwerkstatt_paket,
        "argumente": ["-kein-browser"],
        "port": ("zentrale", "port"),
        "standard_port": 8300,
        "port_argument": "-port",
        "pfad_schueler": "/",
        "pfad_lehrkraft": "/lehrer",
        "admin": {"pfad": "/lehrer", "hinweis": "Anmelden mit dem Lehrer-Passwort (Knopf „Lehrer-Passwort“ auf dieser Karte)."},
        # Ab NetzWerkstatt v0.12: Lehrkräfte und Kinder kommen mit einem Einmal-Schlüssel angemeldet an,
        # jede Klasse hat dort ihre eigene Datei (Ordner netzwerkstatt-klassen)
        "zentrale_anmeldung": {"app": "netzwerkstatt", "umgebung": "NETZWERKSTATT_ZENTRALE_SCHLUESSEL",
                               "lehrkraft": "/lehrer", "schueler": "/",
                               # Daten je Klasse (Sichern/Löschen je Klasse), relativ zum App-Ordner
                               "klassen_daten": "netzwerkstatt-klassen/{id}.json"},
        # Wo die App ihr Passwort speichert, damit die Verwaltung es auf Klick zeigen kann
        "passwort_datei": ("netzwerkstatt-daten.json", "teacherPassword"),
        "update": "release_paket",
        "geschuetzt": ["netzwerkstatt-daten.json", "netzwerkstatt-klassen"],
        "sicherung": {"pfade": ["netzwerkstatt-daten.json", "netzwerkstatt-klassen"]},
        "felder": [
            {"name": "port", "titel": "Port", "art": "zahl", "ort": ("zentrale", "port")},
            {"name": "raumcode", "titel": "Fester Raumcode (leer = jedes Mal neu)",
             "art": "text", "ort": ("zentrale", "raumcode"), "argument": "-raumcode"},
            {"name": "passwort", "titel": "Neues Lehrer-Passwort (gilt ab dem nächsten Start)",
             "art": "passwort", "ort": ("zentrale", "neues_passwort"),
             # über die Umgebung, nicht in der Befehlszeile: die sehen andere Programme
             "umgebung": "NETZWERKSTATT_PASSWORT", "einmalig": True, "min": 4},
        ],
        "hinweis_einstellungen": "Der Raumcode steht nach dem Start im Protokoll, das Lehrer-Passwort zeigt der Knopf „Lehrer-Passwort“ auf der Karte. "
                                 "Ein neues Passwort übernimmt nur eine aktuelle NetzWerkstatt (sonst erst „Aktualisieren“).",
    },
    {
        "id": "zeitstrahl-werkstatt",
        "name": "Zeitstrahl-Werkstatt",
        "symbol": "📜",
        "beschreibung": "Zeitstrahlen für Geschichte und Religion bauen.",
        "repo": "Obi-Wahn/zeitstrahl-werkstatt",
        "ordnernamen": ["zeitstrahl-werkstatt"],
        "erkennung": "server.js",
        "art": "server",
        "befehl": "node",
        "argumente": ["server.js", "--kein-browser"],
        "einstellungen_datei": "einstellungen.txt",
        "port": ("txt", "port"),
        "standard_port": 8400,
        "pfad_schueler": "/",
        "pfad_lehrkraft": "/lehrkraft",
        "admin": {"pfad": "/lehrkraft", "hinweis": "An diesem PC ohne Passwort, an anderen Geräten mit dem Passwort aus den Einstellungen."},
        # Neuere Fassungen: Lehrkräfte und Kinder kommen mit einem Einmal-Schlüssel angemeldet an,
        # jede Klasse hat einen eigenen Ordner (daten/klassen), jede Lehrkraft eigene Zeitstrahlen
        # (daten/lehrkraefte). Der Schlüssel eines Kindes bringt die Namensliste der Klasse mit,
        # damit die Gruppe sich daraus zusammenstellt.
        "zentrale_anmeldung": {"app": "zeitstrahl-werkstatt", "umgebung": "ZEITSTRAHL_ZENTRALE_SCHLUESSEL",
                               "lehrkraft": "/zentrale.html", "schueler": "/zentrale.html", "namensliste": True,
                               "klassen_daten": "daten/klassen/{id}",
                               # eigene Zeitstrahlen je Lehrkraft: gehen beim Löschen des Kontos an den Admin
                               "konten_daten": "daten/lehrkraefte/{id}/zeitstrahlen"},
        "update": "zweig",
        "geschuetzt": ["daten", "einstellungen.txt"],
        # daten/sicherungen sind die eigenen Tageskopien der Werkstatt
        "sicherung": {"pfade": ["einstellungen.txt", "daten"], "ohne": ["daten/sicherungen"]},
        "felder": [
            {"name": "port", "titel": "Port", "art": "zahl", "ort": ("txt", "port")},
            {"name": "passwort", "titel": "Passwort für die Lehrkraft-Ansicht an anderen Geräten (mind. 6 Zeichen)",
             "art": "passwort", "ort": ("txt", "passwort"), "min": 6, "hash": "scrypt"},
        ],
        "hinweis_einstellungen": "Braucht Node.js auf diesem Rechner (nodejs.org, Version „LTS“; unter Linux und auf dem Raspberry Pi: sudo apt install nodejs).",
    },
]

NACH_ID = {app["id"]: app for app in APPS}

# Früher eingebaute Apps, die in einer anderen aufgegangen sind (alte ID → neue ID).
# Einstellungen, Reihenfolge und Profile gehen beim Laden auf die neue App über.
ERSETZT = {
    "maus-training": "maus-und-tastatur-training",
    "tastatur-training": "maus-und-tastatur-training",
}
ERSETZTE_REPOS = {
    "obi-wahn/maus-training": "maus-und-tastatur-training",
    "obi-wahn/tastatur-training": "maus-und-tastatur-training",
}
