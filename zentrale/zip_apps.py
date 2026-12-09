"""HTML-Apps aus einer hochgeladenen ZIP-Datei („App hinzufügen → ZIP-Datei“).

Die Zentrale prüft die ZIP-Datei vor dem Entpacken: keine Pfade nach außen,
keine Verknüpfungen, keine Passwörter, eine Obergrenze für Größe und Anzahl.
Liegt alles in einem einzigen Oberordner, fällt diese Ebene weg.
"""

import os
import shutil
import tempfile
import zipfile

from .aktualisieren import HTML_ORDNER

MAX_HOCHLADEN = 2 * 1024 ** 3   # so groß darf die ZIP-Datei sein
MAX_ENTPACKT = 2 * 1024 ** 3    # so groß darf ihr Inhalt sein
MAX_DATEIEN = 100_000
UEBERSPRINGEN = {"__macosx", ".ds_store", "thumbs.db", "desktop.ini"}
SERVER_HINWEISE = ("package.json", "server.py", "app.py", "main.py", "server.js", "requirements.txt", "go.mod")


def _teile(name):
    """Pfadteile eines Eintrags, oder ValueError, wenn er aus dem Ordner hinaus zeigt."""
    name = name.replace("\\", "/")
    teile = [t for t in name.split("/") if t not in ("", ".")]
    if name.startswith("/") or ".." in teile or (teile and ":" in teile[0]):
        raise ValueError(f"Die ZIP-Datei enthält einen unsicheren Pfad: {name}")
    return teile


def _ist_link(info):
    return (info.external_attr >> 16) & 0o170000 == 0o120000


def _eintraege(archiv):
    """(info, teile) aller Dateien, ohne Mac-/Windows-Beiwerk, mit gemeinsamem Oberordner entfernt."""
    dateien = []
    for info in archiv.infolist():
        teile = _teile(info.filename)
        if not teile or any(t.lower() in UEBERSPRINGEN for t in teile):
            continue
        if _ist_link(info):
            raise ValueError(f"Die ZIP-Datei enthält eine Verknüpfung ({info.filename}). "
                             "Das ist aus Sicherheitsgründen nicht erlaubt.")
        if info.flag_bits & 0x1:
            raise ValueError("Die ZIP-Datei ist mit einem Passwort geschützt. Bitte ohne Passwort packen.")
        if info.is_dir():
            continue
        dateien.append((info, teile))
    if not dateien:
        raise ValueError("Die ZIP-Datei ist leer.")
    if len(dateien) > MAX_DATEIEN:
        raise ValueError(f"Die ZIP-Datei enthält zu viele Dateien (mehr als {MAX_DATEIEN:,}).".replace(",", "."))
    # Alles in einem Oberordner (z. B. „meine-app/…“): diese Ebene weglassen
    erste = {t[0] for _, t in dateien}
    if len(erste) == 1 and all(len(t) > 1 for _, t in dateien):
        dateien = [(i, t[1:]) for i, t in dateien]
    return dateien


def _oeffnen(pfad):
    try:
        return zipfile.ZipFile(pfad)
    except (zipfile.BadZipFile, OSError):
        raise ValueError("Das ist keine gültige ZIP-Datei.") from None


def startdatei_finden(pfade):
    """Die wahrscheinliche Startdatei unter den Dateipfaden („a/b.html“), oder None."""
    klein = {p.lower(): p for p in pfade}
    if "index.html" in klein:
        return klein["index.html"]
    for ordner in HTML_ORDNER:
        if f"{ordner}/index.html" in klein:
            return klein[f"{ordner}/index.html"]
    html = sorted((p for p in pfade if p.lower().endswith((".html", ".htm"))),
                  key=lambda p: (p.count("/"), not p.lower().endswith("index.html"), p.lower()))
    return html[0] if html else None


def pruefen(pfad):
    """Was steckt in der ZIP-Datei? Wirft ValueError, wenn sie nicht passt."""
    with _oeffnen(pfad) as archiv:
        dateien = _eintraege(archiv)
    groesse = sum(i.file_size for i, _ in dateien)
    if groesse > MAX_ENTPACKT:
        raise ValueError("Der Inhalt der ZIP-Datei ist zu groß (mehr als 2 GB).")
    pfade = ["/".join(t) for _, t in dateien]
    start = startdatei_finden(pfade)
    oben = {p.split("/")[0].lower() for p in pfade if "/" not in p}
    if not start:
        if oben & set(SERVER_HINWEISE):
            raise ValueError("In der ZIP-Datei steckt keine HTML-Seite, sondern wohl ein Server-Programm. "
                             "Das geht über „Eigener Server“.")
        raise ValueError("In der ZIP-Datei ist keine HTML-Datei (.html) zu finden.")
    html = sorted((p for p in pfade if p.lower().endswith((".html", ".htm"))),
                  key=lambda p: (p.count("/"), p.lower()))
    ergebnis = {"startdatei": start, "html": html[:50], "dateien": len(pfade), "groesse": groesse}
    if start.lower() == "index.html" and oben & {"package.json", "vite.config.js", "vite.config.mjs", "vue.config.js"}:
        ergebnis["hinweis"] = ("Das sieht nach Quellcode aus, der erst gebaut werden muss (package.json). "
                               "Funktioniert die App nicht, bitte den fertig gebauten Ordner packen (oft „dist“).")
    return ergebnis


def entpacken(pfad, ziel):
    """Entpackt die ZIP-Datei nach ziel (darf noch nicht existieren oder muss leer sein).

    Es wird erst in einen Hilfsordner daneben entpackt und dann umbenannt, damit nie
    eine halbe App entsteht.
    """
    eltern = os.path.dirname(os.path.abspath(ziel))
    os.makedirs(eltern, exist_ok=True)
    if os.path.isdir(ziel) and os.listdir(ziel):
        raise ValueError(f"Der Ordner {ziel} ist nicht leer.")
    hilfe = tempfile.mkdtemp(prefix=".tmp-zip-", dir=eltern)
    try:
        _alles_entpacken(pfad, hilfe)
        if os.path.isdir(ziel):
            os.rmdir(ziel)
        os.replace(hilfe, ziel)
    except BaseException:
        shutil.rmtree(hilfe, ignore_errors=True)
        raise


def ersetzen(pfad, ziel):
    """Tauscht den Inhalt von ziel gegen den der ZIP-Datei (für „Neue ZIP-Datei hochladen“)."""
    eltern = os.path.dirname(os.path.abspath(ziel))
    hilfe = tempfile.mkdtemp(prefix=".tmp-zip-", dir=eltern)
    alt = None
    try:
        _alles_entpacken(pfad, hilfe)
        if os.path.isdir(ziel):
            alt = tempfile.mkdtemp(prefix=".tmp-alt-", dir=eltern)
            os.rmdir(alt)
            os.replace(ziel, alt)
        os.replace(hilfe, ziel)
    except BaseException:
        if alt and not os.path.exists(ziel):
            os.replace(alt, ziel)
            alt = None
        shutil.rmtree(hilfe, ignore_errors=True)
        raise
    finally:
        if alt:
            shutil.rmtree(alt, ignore_errors=True)


def _alles_entpacken(pfad, ziel):
    with _oeffnen(pfad) as archiv:
        dateien = _eintraege(archiv)
        rest = MAX_ENTPACKT
        for info, teile in dateien:
            datei = os.path.join(ziel, *teile)
            os.makedirs(os.path.dirname(datei), exist_ok=True)
            with archiv.open(info) as ein, open(datei, "wb") as aus:
                # Gezählt wird, was wirklich herauskommt (nicht, was im Verzeichnis der ZIP-Datei steht)
                while True:
                    stueck = ein.read(1024 * 1024)
                    if not stueck:
                        break
                    rest -= len(stueck)
                    if rest < 0:
                        raise ValueError("Der Inhalt der ZIP-Datei ist zu groß (mehr als 2 GB).")
                    aus.write(stueck)
