#!/bin/sh
# Richtet die Schulapp-Zentrale auf einem Raspberry Pi (oder einem anderen
# Debian-Linux) ein, sodass sie beim Einschalten von selbst startet.
#
#   ./pi-einrichten.sh            einrichten (fragt nach dem Passwort für sudo)
#   ./pi-einrichten.sh --entfernen  Autostart wieder abschalten
#
# Was passiert:
#   1. Python, venv, git per apt und Node.js 24 (LTS) von NodeSource installieren
#      (braucht einmal Internet; klappt NodeSource nicht, das Node.js von Debian)
#   2. Passwort der Verwaltung festlegen, falls noch keins da ist
#   3. Verwaltung im Schulnetz erlauben (auf Wunsch)
#   4. „Pi neu starten“ und „Pi herunterfahren“ in der Verwaltung erlauben (auf Wunsch):
#      eine sudo-Regel, die dem Benutzer genau diese zwei Befehle ohne Passwort erlaubt
#   5. „System-Updates“ in der Verwaltung erlauben (auf Wunsch): ein festes Hilfsprogramm
#      in /usr/local/sbin, ein systemd-Dienst dafür und eine sudo-Regel, die nur das
#      Starten dieses Dienstes (Prüfen oder Installieren) ohne Passwort erlaubt
#   6. „WLAN“ in der Verwaltung erlauben (auf Wunsch): ein festes Hilfsprogramm in
#      /usr/local/sbin und eine sudo-Regel, die nur dessen vier Aktionen (Stand, Suchen,
#      Verbinden, Entfernen) ohne Passwort erlaubt
#   7. Dienst „schulapp-zentrale“ anlegen, der beim Hochfahren startet
set -e
cd "$(dirname "$0")"
ORDNER="$(pwd)"
DIENST=schulapp-zentrale
DIENST_DATEI="/etc/systemd/system/$DIENST.service"
BENUTZER="$(id -un)"
SUDO_REGEL=/etc/sudoers.d/schulapp-zentrale
SYSTEMCTL=/usr/bin/systemctl
UPDATE_HELFER=/usr/local/sbin/schulapp-systemupdate
UPDATE_DIENST_DATEI=/etc/systemd/system/schulapp-systemupdate@.service
UPDATE_REGEL=/etc/sudoers.d/schulapp-systemupdate
WLAN_HELFER=/usr/local/sbin/schulapp-wlan
WLAN_REGEL=/etc/sudoers.d/schulapp-wlan
# Node.js-Hauptversion von NodeSource (aktuelle LTS). Debian 13 bringt nur Node 20 mit,
# das vom Node-Projekt seit April 2026 nicht mehr gepflegt wird.
NODE_VERSION=24
NODE_SCHLUESSEL=/etc/apt/keyrings/nodesource.gpg
NODE_QUELLE=/etc/apt/sources.list.d/nodesource.list
NODE_PIN=/etc/apt/preferences.d/nodesource

node_hauptversion() {
    node -v 2>/dev/null | sed -n 's/^v\([0-9]*\).*/\1/p'
}

# NodeSource-Paketquelle einrichten und Node.js daraus installieren
node_von_nodesource() {
    sudo mkdir -p /etc/apt/keyrings
    SCHLUESSEL_TEXT="$(curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key)" || return 1
    printf '%s\n' "$SCHLUESSEL_TEXT" | sudo gpg --dearmor --yes -o "$NODE_SCHLUESSEL" || return 1
    echo "deb [signed-by=$NODE_SCHLUESSEL] https://deb.nodesource.com/node_$NODE_VERSION.x nodistro main" \
        | sudo tee "$NODE_QUELLE" >/dev/null
    # NodeSource vor Debian, damit apt nicht das ältere nodejs von Debian nimmt
    printf 'Package: nodejs\nPin: origin deb.nodesource.com\nPin-Priority: 600\n' \
        | sudo tee "$NODE_PIN" >/dev/null
    sudo apt-get update -q || return 1
    sudo apt-get install -y nodejs || return 1
    [ "$(node_hauptversion)" -ge "$NODE_VERSION" ] 2>/dev/null
}

node_installieren() {
    if [ "$(node_hauptversion)" -ge "$NODE_VERSION" ] 2>/dev/null; then
        echo "Node.js $(node -v) ist schon installiert."
        return 0
    fi
    case "$(dpkg --print-architecture 2>/dev/null)" in
        arm64|amd64)
            if node_von_nodesource; then
                echo "Node.js $(node -v) von NodeSource ist installiert."
                return 0
            fi
            echo "NodeSource hat nicht geklappt, nehme das Node.js von Debian."
            sudo rm -f "$NODE_QUELLE" "$NODE_PIN"
            sudo apt-get update -q ;;
        *)
            echo "Für diesen Prozessor gibt es Node.js $NODE_VERSION nicht bei NodeSource, nehme das Node.js von Debian." ;;
    esac
    sudo apt-get install -y nodejs
    echo "Node.js $(node -v) ist installiert. Die Zeitstrahl-Werkstatt läuft auch damit."
}

if [ "$BENUTZER" = "root" ]; then
    echo "Bitte nicht mit sudo aufrufen, sondern als normaler Benutzer: ./pi-einrichten.sh"
    echo "Das Skript fragt selbst nach dem Passwort, wo es nötig ist."
    exit 1
fi

if [ "$1" = "--entfernen" ]; then
    sudo systemctl disable --now "$DIENST" 2>/dev/null || true
    sudo rm -f "$DIENST_DATEI" "$SUDO_REGEL" "$UPDATE_REGEL" "$UPDATE_DIENST_DATEI" "$UPDATE_HELFER" "$WLAN_REGEL" "$WLAN_HELFER"
    sudo systemctl daemon-reload
    echo "Der Autostart ist abgeschaltet, Neustart, Herunterfahren, System-Updates und WLAN aus der Verwaltung auch. Die Zentrale lässt sich weiter mit ./starten-linux.sh starten."
    exit 0
fi

echo
echo "== 1/7  Programme installieren (python3, python3-venv, git, Node.js $NODE_VERSION)"
sudo apt-get update -q
sudo apt-get install -y python3 python3-venv git ca-certificates curl gnupg
node_installieren

echo
echo "== 2/7  Admin-Konto der Verwaltung"
if python3 -c "import json,sys; d=json.load(open('zentrale-einstellungen.json')); sys.exit(0 if any(k.get('rolle')=='admin' for k in d.get('konten',[])) or d.get('zentrale',{}).get('passwort') else 1)" 2>/dev/null; then
    echo "Ist schon festgelegt. Ändern: python3 starten.py --passwort"
else
    python3 starten.py --passwort || { echo "Ohne Passwort geht es nicht weiter."; exit 1; }
fi

echo
echo "== 3/7  Verwaltung auch von anderen Geräten (z. B. dem Lehrer-Laptop) erreichbar machen?"
echo "Ohne Bildschirm am Pi ist das nötig. Die Verwaltung bleibt durch das Passwort geschützt."
printf "Erlauben? [J/n] "
read -r ANTWORT || ANTWORT=""
case "$ANTWORT" in
    n|N|nein|Nein) echo "Die Verwaltung bleibt nur am Pi selbst erreichbar." ;;
    *) python3 -c "import sys; sys.path.insert(0, '.'); from zentrale.konfig import Konfig; Konfig('zentrale-einstellungen.json').zentrale_setzen(verwaltung_im_netz=True)"
       echo "Erlaubt. Abschalten lässt sich das später in der Verwaltung unter „Zentrale“." ;;
esac

echo
echo "== 4/7  Pi aus der Verwaltung neu starten und herunterfahren?"
echo "Dann gibt es in der Verwaltung die Knöpfe „Pi neu starten“ und „Pi herunterfahren“."
echo "Die Zentrale darf dafür genau diese zwei Befehle ausführen, sonst nichts."
printf "Erlauben? [J/n] "
read -r ANTWORT || ANTWORT=""
case "$ANTWORT" in
    n|N|nein|Nein)
        sudo rm -f "$SUDO_REGEL"
        echo "Nicht erlaubt. Ausschalten weiter per SSH: sudo poweroff" ;;
    *)
        REGEL_TMP="$(mktemp)"
        {
            echo "# Angelegt von pi-einrichten.sh (Schulapp-Zentrale)."
            echo "# Erlaubt der Zentrale nur Neustart und Herunterfahren. Entfernen: ./pi-einrichten.sh --entfernen"
            echo "$BENUTZER ALL=(root) NOPASSWD: $SYSTEMCTL poweroff, $SYSTEMCTL reboot"
        } > "$REGEL_TMP"
        # visudo prüft die Regel, bevor sie gilt: Eine kaputte Datei könnte sudo sperren
        if sudo visudo -cqf "$REGEL_TMP" && sudo install -m 0440 -o root -g root "$REGEL_TMP" "$SUDO_REGEL"; then
            echo "Erlaubt. Die Knöpfe stehen in der Verwaltung oben neben „Zentrale beenden“."
        else
            echo "Die sudo-Regel ließ sich nicht anlegen. Die Zentrale läuft trotzdem, nur ohne diese Knöpfe."
        fi
        rm -f "$REGEL_TMP" ;;
esac

echo
echo "== 5/7  System-Updates aus der Verwaltung?"
echo "Dann gibt es im Pi-Kasten der Verwaltung den Knopf „System-Updates“: prüfen, was neu ist,"
echo "und alles installieren (wie sudo apt update und sudo apt full-upgrade)."
echo "Die Zentrale darf dafür nur ein festes Hilfsprogramm starten, das genau das kann, sonst nichts."
printf "Erlauben? [J/n] "
read -r ANTWORT || ANTWORT=""
case "$ANTWORT" in
    n|N|nein|Nein)
        sudo rm -f "$UPDATE_REGEL" "$UPDATE_DIENST_DATEI" "$UPDATE_HELFER"
        sudo systemctl daemon-reload
        echo "Nicht erlaubt. Aktualisieren weiter per SSH: sudo apt update && sudo apt full-upgrade" ;;
    *)
        # Eine Kopie, die root gehört: Die Datei im Ordner der Zentrale könnte der Benutzer ändern
        sudo install -m 0755 -o root -g root zentrale/pi_systemupdate.py "$UPDATE_HELFER"
        sudo tee "$UPDATE_DIENST_DATEI" >/dev/null <<UPDATE_ENDE
[Unit]
Description=Schulapp-Zentrale: System-Updates (%i)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=$UPDATE_HELFER %i
Nice=10
IOSchedulingClass=idle
UPDATE_ENDE
        sudo systemctl daemon-reload
        REGEL_TMP="$(mktemp)"
        {
            echo "# Angelegt von pi-einrichten.sh (Schulapp-Zentrale)."
            echo "# Erlaubt der Zentrale nur, System-Updates zu prüfen und zu installieren. Entfernen: ./pi-einrichten.sh --entfernen"
            echo "$BENUTZER ALL=(root) NOPASSWD: $SYSTEMCTL start --no-block schulapp-systemupdate@pruefen.service, $SYSTEMCTL start --no-block schulapp-systemupdate@installieren.service"
        } > "$REGEL_TMP"
        if sudo visudo -cqf "$REGEL_TMP" && sudo install -m 0440 -o root -g root "$REGEL_TMP" "$UPDATE_REGEL"; then
            echo "Erlaubt. Der Knopf „System-Updates“ steht in der Verwaltung im Pi-Kasten."
        else
            echo "Die sudo-Regel ließ sich nicht anlegen. Die Zentrale läuft trotzdem, nur ohne System-Updates."
        fi
        rm -f "$REGEL_TMP" ;;
esac

echo
echo "== 6/7  WLAN aus der Verwaltung?"
if command -v nmcli >/dev/null 2>&1 && nmcli general status >/dev/null 2>&1; then
    echo "Dann gibt es im Pi-Kasten der Verwaltung den Knopf „WLAN“: Netze in der Nähe suchen,"
    echo "mit einem verbinden und gemerkte Netze entfernen."
    echo "Die Zentrale darf dafür nur ein festes Hilfsprogramm aufrufen, das genau das kann, sonst nichts."
    printf "Erlauben? [J/n] "
    read -r ANTWORT || ANTWORT=""
else
    echo "Hier läuft kein NetworkManager (nmcli), deshalb gibt es den Knopf „WLAN“ nicht."
    ANTWORT=n
fi
case "$ANTWORT" in
    n|N|nein|Nein)
        sudo rm -f "$WLAN_REGEL" "$WLAN_HELFER"
        echo "Nicht erlaubt. WLAN weiter per SSH: sudo nmtui" ;;
    *)
        # Eine Kopie, die root gehört: Die Datei im Ordner der Zentrale könnte der Benutzer ändern
        sudo install -m 0755 -o root -g root zentrale/pi_wlan.py "$WLAN_HELFER"
        REGEL_TMP="$(mktemp)"
        {
            echo "# Angelegt von pi-einrichten.sh (Schulapp-Zentrale)."
            echo "# Erlaubt der Zentrale nur, das WLAN zu verwalten. Entfernen: ./pi-einrichten.sh --entfernen"
            echo "$BENUTZER ALL=(root) NOPASSWD: $WLAN_HELFER status, $WLAN_HELFER suchen, $WLAN_HELFER verbinden, $WLAN_HELFER entfernen"
        } > "$REGEL_TMP"
        if sudo visudo -cqf "$REGEL_TMP" && sudo install -m 0440 -o root -g root "$REGEL_TMP" "$WLAN_REGEL"; then
            echo "Erlaubt. Der Knopf „WLAN“ steht in der Verwaltung im Pi-Kasten."
        else
            echo "Die sudo-Regel ließ sich nicht anlegen. Die Zentrale läuft trotzdem, nur ohne WLAN-Knopf."
        fi
        rm -f "$REGEL_TMP" ;;
esac

echo
echo "== 7/7  Autostart beim Einschalten"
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

PORT=$(python3 -c "import json; print(json.load(open('zentrale-einstellungen.json')).get('zentrale', {}).get('port', 8000))" 2>/dev/null || echo 8000)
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
