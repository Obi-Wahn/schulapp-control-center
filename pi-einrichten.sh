#!/bin/sh
# Richtet die Schulapp-Zentrale auf einem Raspberry Pi (oder einem anderen
# Debian-Linux) ein, sodass sie beim Einschalten von selbst startet.
#
#   ./pi-einrichten.sh            einrichten (fragt nach dem Passwort für sudo)
#   ./pi-einrichten.sh --entfernen  Autostart wieder abschalten
#
# Was passiert:
#   1. Python, venv, Node.js und git per apt installieren (braucht einmal Internet)
#   2. Passwort der Verwaltung festlegen, falls noch keins da ist
#   3. Verwaltung im Schulnetz erlauben (auf Wunsch)
#   4. Dienst „schulapp-zentrale“ anlegen, der beim Hochfahren startet
set -e
cd "$(dirname "$0")"
ORDNER="$(pwd)"
DIENST=schulapp-zentrale
DIENST_DATEI="/etc/systemd/system/$DIENST.service"
BENUTZER="$(id -un)"

if [ "$BENUTZER" = "root" ]; then
    echo "Bitte nicht mit sudo aufrufen, sondern als normaler Benutzer: ./pi-einrichten.sh"
    echo "Das Skript fragt selbst nach dem Passwort, wo es nötig ist."
    exit 1
fi

if [ "$1" = "--entfernen" ]; then
    sudo systemctl disable --now "$DIENST" 2>/dev/null || true
    sudo rm -f "$DIENST_DATEI"
    sudo systemctl daemon-reload
    echo "Der Autostart ist abgeschaltet. Die Zentrale lässt sich weiter mit ./starten-linux.sh starten."
    exit 0
fi

echo
echo "== 1/4  Programme installieren (python3, python3-venv, nodejs, git)"
sudo apt-get update -q
sudo apt-get install -y python3 python3-venv nodejs git

echo
echo "== 2/4  Passwort der Verwaltung"
if python3 -c "import json,sys; d=json.load(open('zentrale-einstellungen.json')); sys.exit(0 if d.get('zentrale',{}).get('passwort') else 1)" 2>/dev/null; then
    echo "Ist schon festgelegt. Ändern: python3 starten.py --passwort"
else
    python3 starten.py --passwort || { echo "Ohne Passwort geht es nicht weiter."; exit 1; }
fi

echo
echo "== 3/4  Verwaltung auch von anderen Geräten (z. B. dem Lehrer-Laptop) erreichbar machen?"
echo "Ohne Bildschirm am Pi ist das nötig. Die Verwaltung bleibt durch das Passwort geschützt."
printf "Erlauben? [J/n] "
read -r ANTWORT || ANTWORT=""
case "$ANTWORT" in
    n|N|nein|Nein) echo "Die Verwaltung bleibt nur am Pi selbst erreichbar." ;;
    *) python3 -c "import sys; sys.path.insert(0, '.'); from zentrale.konfig import Konfig; Konfig('zentrale-einstellungen.json').zentrale_setzen(verwaltung_im_netz=True)"
       echo "Erlaubt. Abschalten lässt sich das später in der Verwaltung unter „Zentrale“." ;;
esac

echo
echo "== 4/4  Autostart beim Einschalten"
# KillMode=mixed: Beim Stoppen bekommt erst nur die Zentrale das Signal und
# beendet ihre Apps selbst; was nach 30 Sekunden noch läuft, beendet systemd.
sudo tee "$DIENST_DATEI" >/dev/null <<DIENST_ENDE
[Unit]
Description=Schulapp-Zentrale
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
User=$BENUTZER
WorkingDirectory=$ORDNER
ExecStart=/usr/bin/python3 "$ORDNER/starten.py" --kein-browser
Environment=PYTHONUNBUFFERED=1
Restart=on-failure
RestartSec=5
KillMode=mixed
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
DIENST_ENDE
sudo systemctl daemon-reload
sudo systemctl enable "$DIENST"
sudo systemctl restart "$DIENST"

PORT=$(python3 -c "import json; print(json.load(open('zentrale-einstellungen.json')).get('zentrale', {}).get('port', 8070))" 2>/dev/null || echo 8070)
ADRESSE=$(hostname -I 2>/dev/null | awk '{print $1}')
echo
echo "Fertig. Die Zentrale läuft und startet ab jetzt bei jedem Einschalten von selbst."
echo "  Für die Klasse:   http://${ADRESSE:-<Adresse-des-Pi>}:$PORT/"
echo "  Verwaltung:       http://${ADRESSE:-<Adresse-des-Pi>}:$PORT/verwaltung"
echo
echo "Nützlich:"
echo "  sudo systemctl status $DIENST      läuft sie?"
echo "  sudo systemctl restart $DIENST     neu starten (z. B. nach „Zentrale beenden“)"
echo "  journalctl -u $DIENST -f           Ausgaben der Zentrale ansehen"
echo "  ./pi-einrichten.sh --entfernen     Autostart abschalten"
