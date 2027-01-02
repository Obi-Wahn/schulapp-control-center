"""Tests der Schulapp-Zentrale. Aufruf im Hauptordner:  python3 -m unittest -v"""

import copy
import http.server
import io
import json
import re
import subprocess
import os
import shutil
import socket
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from zentrale import aktualisieren, dateien, einmalschluessel, einstellungen, freigabe, katalog, kinder as kinder_modul, klassen as klassen_modul, klassensicherung, konfig, konto, messwerte, netz, pin as pin_modul, programme, prozesse, server, sicherung, system, systemupdate, pi_systemupdate, pi_wlan, wlan, zip_apps  # noqa: E402
import sqlite3  # noqa: E402

BASIS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRAINING = "maus-und-tastatur-training"


def freier_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class DateienTest(unittest.TestCase):
    def test_ini_behaelt_kommentare_und_ergaenzt(self):
        text = "# Kopf\n[Website]\n# Name\nname = Alt\n\n[Markierungen]\nkategorien =\n"
        neu = dateien.ini_setzen(text, {("Website", "name"): "Neu", ("Website", "port"): "8002"})
        self.assertIn("# Kopf", neu)
        self.assertIn("name = Neu", neu)
        self.assertLess(neu.index("port = 8002"), neu.index("[Markierungen]"))
        self.assertEqual(dateien.ini_lesen(neu)[("Website", "port")], "8002")

    def test_ini_legt_fehlenden_abschnitt_an(self):
        neu = dateien.ini_setzen("", {("Website", "name"): "X"})
        self.assertEqual(dateien.ini_lesen(neu)[("Website", "name")], "X")

    def test_env_setzen_und_entfernen(self):
        text = "# Kommentar\nPORT=8000\nLAN_ADRESSE=1.2.3.4\n"
        neu = dateien.env_setzen(text, {"PORT": "8002", "LAN_ADRESSE": None, "ADMIN_PASSWORD": "'x'"})
        self.assertEqual(dateien.env_lesen(neu), {"PORT": "8002", "ADMIN_PASSWORD": "x"})
        self.assertIn("# Kommentar", neu)

    def test_env_wert_lehnt_gefaehrliches_ab(self):
        with self.assertRaises(ValueError):
            dateien.env_wert("a'b")
        with self.assertRaises(ValueError):
            dateien.env_wert("${HOME}")

    def test_txt(self):
        text = "# Port\nport = 8080 # Standard\n"
        neu = dateien.txt_setzen(text, {"port": "8090", "passwort": "aus"})
        self.assertEqual(dateien.txt_lesen(neu), {"port": "8090", "passwort": "aus"})


class EinstellungenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.konfig = konfig.Konfig(os.path.join(self.tmp, "z.json"))

    def app_ordner(self, name, datei):
        pfad = os.path.join(self.tmp, name)
        os.makedirs(pfad)
        open(os.path.join(pfad, datei), "w").close()
        return pfad

    def test_ordner_wird_gefunden_auch_mit_main(self):
        pfad = self.app_ordner("zeitstrahl-werkstatt-main", "server.js")
        app = katalog.NACH_ID["zeitstrahl-werkstatt"]
        self.assertEqual(einstellungen.ordner_suchen(app, [self.tmp]), pfad)

    def test_zeitstrahl_passwort_passt_zu_node(self):
        wert = einstellungen.zeitstrahl_hash("geheim123")
        art, salt, hash_ = wert.split(":")
        self.assertEqual(art, "scrypt")
        self.assertEqual(len(salt), 32)
        self.assertEqual(len(hash_), 64)
        if shutil.which("node"):
            import subprocess
            js = ("const c=require('crypto');"
                  f"process.stdout.write(c.scryptSync('geheim123','{salt}',32).toString('hex'))")
            self.assertEqual(subprocess.run(["node", "-e", js], capture_output=True, text=True).stdout, hash_)

    def test_challenge_env_wird_angelegt(self):
        app = katalog.NACH_ID["challenge-plattform"]
        ordner = self.app_ordner("challenge_plattform", "starter.py")
        with open(os.path.join(ordner, ".env.example"), "w") as d:
            d.write("SECRET_KEY=change-this\nADMIN_PASSWORD=\"change-this-password\"\n# PORT=8000\n")
        self.assertIsNotNone(einstellungen.startbereit(app, ordner, self.konfig))
        einstellungen.speichern(app, ordner, self.konfig, {"admin_passwort": "langesPasswort", "port": "8002"})
        werte = dateien.env_lesen(dateien.lesen(os.path.join(ordner, ".env")))
        self.assertEqual(werte["ADMIN_PASSWORD"], "langesPasswort")
        self.assertEqual(werte["PORT"], "8002")
        self.assertGreaterEqual(len(werte["SECRET_KEY"]), 32)
        self.assertIsNone(einstellungen.startbereit(app, ordner, self.konfig))
        self.assertEqual(einstellungen.port(app, ordner, self.konfig), 8002)

    def test_kurzes_passwort_abgelehnt(self):
        app = katalog.NACH_ID["challenge-plattform"]
        ordner = self.app_ordner("challenge_plattform", "starter.py")
        with self.assertRaises(ValueError):
            einstellungen.speichern(app, ordner, self.konfig, {"admin_passwort": "kurz"})

    def test_formular_zeigt_keine_passwoerter(self):
        app = katalog.NACH_ID["zeitstrahl-werkstatt"]
        ordner = self.app_ordner("zeitstrahl-werkstatt", "server.js")
        einstellungen.speichern(app, ordner, self.konfig, {"passwort": "geheim123"})
        feld = [f for f in einstellungen.formular(app, ordner, self.konfig) if f["name"] == "passwort"][0]
        self.assertEqual(feld["wert"], "")
        self.assertTrue(feld["gesetzt"])


class PlattformTest(unittest.TestCase):
    """Was unter Windows und auf dem Mac anders ist."""

    def test_pfad_mit_anfuehrungszeichen(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.assertEqual(einstellungen.pfad_bereinigen(f'"{tmp}"'), os.path.abspath(tmp))
        self.assertEqual(einstellungen.pfad_bereinigen("  "), "")

    def test_befehl_unter_windows(self):
        alt = prozesse.WINDOWS
        prozesse.WINDOWS = True
        try:
            teile = prozesse._befehl_zerlegen(r'"C:\Program Files\nodejs\node.exe" server.js --port 8090')
        finally:
            prozesse.WINDOWS = alt
        self.assertEqual(teile, [r"C:\Program Files\nodejs\node.exe", "server.js", "--port", "8090"])

    def test_python_finden(self):
        self.assertEqual(prozesse.python_finden((3, 9)), [sys.executable])
        with self.assertRaises(ValueError):
            prozesse.python_finden((3, 99))

    @unittest.skipUnless(shutil.which("node"), "Node.js fehlt")
    def test_zeitstrahl_hash_ohne_scrypt_in_python(self):
        import hashlib
        from unittest import mock
        with mock.patch.object(hashlib, "scrypt", create=True) as attrappe:
            del hashlib.scrypt
            wert = einstellungen.zeitstrahl_hash("Über-geheim")
        attrappe.assert_not_called()
        _, salt, hash_ = wert.split(":")
        if hasattr(hashlib, "scrypt"):
            erwartet = hashlib.scrypt("Über-geheim".encode(), salt=salt.encode(), n=16384, r=8, p=1, dklen=32).hex()
            self.assertEqual(hash_, erwartet)


class EigeneAppsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.konfig = konfig.Konfig(os.path.join(self.tmp, "z.json"))

    def test_link(self):
        app_id = self.konfig.eigene_app_speichern({"art": "link", "name": "Übungs-Seite", "url": "https://example.org"})
        self.assertEqual(app_id, "uebungs-seite")
        self.assertEqual(self.konfig.app(app_id)["art"], "link")

    def test_pruefungen(self):
        for falsch in (
            {"art": "link", "name": "A", "url": "javascript:alert(1)"},
            {"art": "nix", "name": "A"},
            {"art": "server", "name": "A", "ordner": "/x", "befehl": "x", "port": "99999"},
            {"art": "ordner", "name": "A", "ordner": "/x", "startdatei": "../geheim.html"},
            {"art": "ordner", "name": "", "ordner": "/x"},
        ):
            with self.subTest(falsch=falsch), self.assertRaises(ValueError):
                self.konfig.eigene_app_speichern(falsch)

    def test_repo_als_link(self):
        app_id = self.konfig.eigene_app_speichern({"art": "ordner", "name": "A", "ordner": "/x",
                                                   "repo": "https://github.com/Obi-Wahn/test.git"})
        self.assertEqual(self.konfig.app(app_id)["repo"], "Obi-Wahn/test")

    def test_entfernen_nur_eigene(self):
        app_id = self.konfig.eigene_app_speichern({"art": "link", "name": "A", "url": "https://a.de"})
        self.konfig.eigene_app_entfernen(app_id)
        self.assertIsNone(self.konfig.app(app_id))
        with self.assertRaises(ValueError):
            self.konfig.eigene_app_entfernen("netzwerkstatt")

    def test_ids_eindeutig(self):
        a = self.konfig.eigene_app_speichern({"art": "link", "name": "Maus Training", "url": "https://a.de"})
        self.assertEqual(a, "maus-training-2")

    def test_eingebaute_app_uebernimmt_selbst_ergaenzte(self):
        """Eine eingebaute App, die vorher über „App hinzufügen“ kam, übernimmt deren Werte."""
        ordner = os.path.join(self.tmp, "apps", "training")
        os.makedirs(ordner)
        open(os.path.join(ordner, "index.html"), "w").close()
        pfad = os.path.join(self.tmp, "alt.json")
        with open(pfad, "w", encoding="utf-8") as d:
            json.dump({"zentrale": {"port_schema": 2, "reihenfolge": ["training", "netzwerkstatt"]},
                       "apps": {"training": {"sichtbar": False}},
                       "eigene_apps": [
                           {"id": "training", "art": "ordner", "name": "Training", "ordner": ordner,
                            "repo": "Obi-Wahn/Maus-und-Tastatur-Training", "startdatei": "index.html"},
                           {"id": "andere", "art": "link", "name": "Andere", "url": "https://a.de"}],
                       "profile": [{"id": "p", "name": "P", "apps": ["training", "netzwerkstatt"]}]}, d)
        k = konfig.Konfig(pfad)
        ids = [a["id"] for a in k.alle_apps()]
        self.assertEqual(ids.count(TRAINING), 1)
        self.assertNotIn("training", ids)
        self.assertIn("andere", ids)
        app = k.app(TRAINING)
        self.assertFalse(app["eigene"])
        self.assertEqual(k.app_werte(TRAINING), {"sichtbar": False, "ordner": ordner})
        self.assertEqual(einstellungen.app_ordner(app, k, []), ordner)
        self.assertEqual(ids[:2], [TRAINING, "netzwerkstatt"])
        self.assertEqual(k.profile[0]["apps"], [TRAINING, "netzwerkstatt"])
        # gespeichert, beim nächsten Laden ändert sich nichts mehr
        self.assertEqual(konfig.Konfig(pfad).daten, k.daten)

    def test_von_github_kennt_eingebaute_apps(self):
        z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z2.json"), suchorte=[])
        with mock.patch.object(aktualisieren, "repo_erkennen") as erkennen, \
                self.assertRaisesRegex(ValueError, "Maus- und Tastatur-Training“ ist schon eingebaut"):
            z.github_pruefen("https://github.com/Obi-Wahn/maus-und-tastatur-training")
        erkennen.assert_not_called()

    def test_gleiche_id_wird_eingebaute_app(self):
        pfad = os.path.join(self.tmp, "alt.json")
        with open(pfad, "w", encoding="utf-8") as d:
            json.dump({"apps": {TRAINING: {"mitstarten": True}},
                       "eigene_apps": [{"id": TRAINING, "art": "ordner", "name": "T",
                                        "ordner": "/gibt/es/nicht", "repo": "Obi-Wahn/maus-und-tastatur-training"}]}, d)
        k = konfig.Konfig(pfad)
        self.assertEqual([a["id"] for a in k.alle_apps()].count(TRAINING), 1)
        self.assertEqual(k.app_werte(TRAINING), {"mitstarten": True})

    def test_maus_und_tastatur_training_ersetzt_die_alten(self):
        """Maus-Training und Tastatur-Training (früher eingebaut) gehen in der neuen App auf."""
        alt = os.path.join(self.tmp, "apps", "maus-training")
        os.makedirs(alt)
        open(os.path.join(alt, "Maus-Training.html"), "w").close()
        pfad = os.path.join(self.tmp, "alt.json")
        with open(pfad, "w", encoding="utf-8") as d:
            json.dump({"zentrale": {"port_schema": 2,
                                    "reihenfolge": ["netzwerkstatt", "maus-training", "tastatur-training"]},
                       "apps": {"maus-training": {"sichtbar": True, "ordner": alt},
                                "tastatur-training": {"sichtbar": False, "ordner": "/x"}},
                       "eigene_apps": [{"id": "tippen", "art": "ordner", "name": "Tippen", "ordner": "/y",
                                        "repo": "Obi-Wahn/Tastatur-Training"},
                                       {"id": "andere", "art": "link", "name": "Andere", "url": "https://a.de"}],
                       "profile": [{"id": "p", "name": "P", "apps": ["tastatur-training", "tippen"]},
                                   {"id": "q", "name": "Q", "apps": ["netzwerkstatt"]}]}, d)
        k = konfig.Konfig(pfad)
        ids = [a["id"] for a in k.alle_apps()]
        for weg in ("maus-training", "tastatur-training", "tippen"):
            self.assertNotIn(weg, ids)
        self.assertEqual(ids.count(TRAINING), 1)
        self.assertIn("andere", ids)
        self.assertEqual(ids[:2], ["netzwerkstatt", TRAINING])
        self.assertEqual(k.zentrale["reihenfolge"], ["netzwerkstatt", TRAINING])
        self.assertEqual(k.profile[0]["apps"], [TRAINING])
        self.assertEqual(k.profile[1]["apps"], ["netzwerkstatt"])
        # sichtbar, weil das Maus-Training sichtbar war; der alte Ordner gilt nicht
        self.assertEqual(k.app_werte(TRAINING), {"sichtbar": True})
        self.assertNotIn("maus-training", k.daten["apps"])
        self.assertIsNone(einstellungen.app_ordner(k.app(TRAINING), k, [os.path.join(self.tmp, "apps")]))
        self.assertEqual(konfig.Konfig(pfad).daten, k.daten)

    def test_eigene_app_mit_alter_id_bleibt(self):
        pfad = os.path.join(self.tmp, "alt.json")
        with open(pfad, "w", encoding="utf-8") as d:
            json.dump({"zentrale": {"reihenfolge": ["maus-training"]},
                       "apps": {"maus-training": {"sichtbar": False}},
                       "eigene_apps": [{"id": "maus-training", "art": "link", "name": "Mein Link",
                                        "url": "https://a.de"}]}, d)
        k = konfig.Konfig(pfad)
        self.assertEqual(k.app("maus-training")["name"], "Mein Link")
        self.assertEqual(k.app_werte("maus-training"), {"sichtbar": False})
        self.assertEqual(k.zentrale["reihenfolge"], ["maus-training"])

    def test_alte_trainings_unsichtbar_bleiben_unsichtbar(self):
        pfad = os.path.join(self.tmp, "alt.json")
        with open(pfad, "w", encoding="utf-8") as d:
            json.dump({"apps": {"maus-training": {"sichtbar": False}, "tastatur-training": {"sichtbar": False}}}, d)
        self.assertEqual(konfig.Konfig(pfad).app_werte(TRAINING), {"sichtbar": False})

    def test_nur_in_reihenfolge_genannt(self):
        pfad = os.path.join(self.tmp, "alt.json")
        with open(pfad, "w", encoding="utf-8") as d:
            json.dump({"zentrale": {"reihenfolge": ["zeitstrahl-werkstatt", "maus-training"]}}, d)
        k = konfig.Konfig(pfad)
        self.assertEqual(k.zentrale["reihenfolge"], ["zeitstrahl-werkstatt", TRAINING])
        self.assertEqual(k.app_werte(TRAINING), {})


class VonGitHubTest(unittest.TestCase):
    """„App hinzufügen → Von GitHub“: Link einfügen, die Zentrale erkennt und installiert."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        aktualisieren._cache.clear()
        self.addCleanup(aktualisieren._cache.clear)

    def gitHub(self, dateien_, unterordner=None, paket=None, vorhanden=True):
        """Ein erfundenes Repository „Lehrer/test-app“ mit diesen Dateien ganz oben."""
        def holen(url, roh=False, zeitlimit=30):
            if not vorhanden:
                raise aktualisieren._NichtGefunden()
            if roh:
                return json.dumps(paket or {}).encode()
            if url.endswith("/repos/Lehrer/test-app"):
                return {"full_name": "Lehrer/test-app", "name": "test_app", "description": "Zum Üben",
                        "default_branch": "main", "size": 2048}
            if "/contents/?" in url:
                return [{"name": n, "type": "dir" if n in (unterordner or {}) else "file",
                         "download_url": f"https://roh/{n}"} for n in dateien_]
            for name, inhalt in (unterordner or {}).items():
                if f"/contents/{name}?" in url:
                    return [{"name": n, "type": "file"} for n in inhalt]
            raise aktualisieren._NichtGefunden()
        return mock.patch.object(aktualisieren, "_holen", side_effect=holen)

    def test_link_auslesen(self):
        for text in ("https://github.com/Lehrer/test-app", "github.com/Lehrer/test-app/tree/main/docs",
                     "https://github.com/Lehrer/test-app.git", "Lehrer/test-app",
                     "https://github.com/Lehrer/test-app?tab=readme"):
            with self.subTest(text=text):
                self.assertEqual(konfig.repo_aus_text(text), "Lehrer/test-app")
        with self.assertRaises(ValueError):
            konfig.repo_aus_text("https://example.org/irgendwas")

    def test_erkennen(self):
        faelle = [
            (["index.html", "app.js", "README.md"], None, None, ("ordner", "index.html")),
            (["README.md", "docs"], {"docs": ["index.html"]}, None, ("ordner", "docs/index.html")),
            (["heft.html", "README.md"], None, None, ("ordner", "heft.html")),
            (["server.py", "requirements.txt"], None, None, ("server", "python server.py")),
            (["package.json", "index.html"], None, {"scripts": {"start": "node s.js"}, "dependencies": {"x": "1"}},
             ("server", "npm start")),
            (["README.md"], None, None, (None, None)),
        ]
        for dateien_, unterordner, paket, (art, wert) in faelle:
            with self.subTest(dateien=dateien_), self.gitHub(dateien_, unterordner, paket):
                ergebnis = aktualisieren.repo_erkennen("Lehrer/test-app")
                self.assertEqual(ergebnis["art"], art)
                self.assertEqual(ergebnis.get("startdatei") or ergebnis.get("befehl"), wert)
                self.assertEqual(ergebnis["name"], "test app")
                self.assertEqual(ergebnis["beschreibung"], "Zum Üben")
        with self.gitHub(["server.py", "requirements.txt"]):
            self.assertIn("pip install", aktualisieren.repo_erkennen("Lehrer/test-app")["hinweis"])

    def test_privat(self):
        z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        with self.gitHub([], vorhanden=False), self.assertRaises(ValueError) as kontext:
            z.github_pruefen("https://github.com/Lehrer/test-app")
        self.assertIn("nicht öffentlich erreichbar", str(kontext.exception))

    def test_hinzufuegen_und_installieren(self):
        z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        z.apps_ordner = os.path.join(self.tmp, "apps")
        with self.gitHub(["index.html"]):
            vorschlag = z.github_pruefen("https://github.com/Lehrer/test-app")
        self.assertEqual(vorschlag["ordner"], os.path.join(self.tmp, "apps", "test-app"))
        with mock.patch.object(z, "installieren") as installieren:
            app_id = z.eigene_app_speichern({"art": "ordner", "name": "Test-App", "repo": vorschlag["repo"],
                                             "startdatei": "index.html", "ordner": "", "installieren": True})
        installieren.assert_called_once_with(app_id)
        app = z.konfig.app(app_id)
        self.assertEqual(app["ordner_fest"], os.path.join(self.tmp, "apps", "test-app"))
        self.assertEqual(app["repo"], "Lehrer/test-app")
        # Ohne Repository bleibt der Ordner Pflicht
        with self.assertRaises(ValueError):
            z.eigene_app_speichern({"art": "ordner", "name": "B", "ordner": ""})

    def test_belegter_ordner_legt_nichts_an(self):
        z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        z.apps_ordner = os.path.join(self.tmp, "apps")
        os.makedirs(os.path.join(z.apps_ordner, "test-app"))
        with open(os.path.join(z.apps_ordner, "test-app", "alt.txt"), "w") as d:
            d.write("alt")
        with self.assertRaises(ValueError):
            z.eigene_app_speichern({"art": "ordner", "name": "Test-App", "repo": "Lehrer/test-app",
                                    "ordner": "", "installieren": True})
        self.assertIsNone(z.konfig.app("test-app"))


class ReleaseProgrammTest(unittest.TestCase):
    """Server-Apps als fertiges Programm im GitHub-Release (z. B. Go), ohne Zusatzdatei im Repository."""

    DIGI = ["digilernbuehne-linux-amd64", "digilernbuehne-linux-arm64", "digilernbuehne-linux-arm",
            "digilernbuehne-windows-amd64.exe", "digilernbuehne-darwin-arm64", "digilernbuehne-darwin-amd64",
            "checksums.txt"]
    README = ("# DigiLernbühne\n| Ansicht | Adresse |\n|---|---|\n| Tafel | `/tafel` |\n"
              "| Lehrkraft | `/lehrkraft` |\n| Schüler | `/schueler` |\n\n"
              "| Option | Standard |\n|---|---|\n| `-addr` | `:8080` | Adresse und Port |\n")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        aktualisieren._cache.clear()
        self.addCleanup(aktualisieren._cache.clear)

    def test_passendes_programm_waehlen(self):
        assets = [{"name": n} for n in self.DIGI]
        faelle = {("linux", "arm64"): "digilernbuehne-linux-arm64", ("linux", "arm"): "digilernbuehne-linux-arm",
                  ("linux", "amd64"): "digilernbuehne-linux-amd64",
                  ("windows", "amd64"): "digilernbuehne-windows-amd64.exe",
                  ("darwin", "arm64"): "digilernbuehne-darwin-arm64",
                  ("darwin", "amd64"): "digilernbuehne-darwin-amd64",
                  ("windows", "arm64"): "digilernbuehne-windows-amd64.exe"}
        for rechner, name in faelle.items():
            with self.subTest(rechner=rechner):
                self.assertEqual(programme.waehlen(assets, rechner)["name"], name)
        # Pakete wie bei der NetzWerkstatt: ein Archiv je System, darin alle Prozessoren
        pakete = [{"name": n} for n in ("NetzWerkstatt-Linux.tar.gz", "NetzWerkstatt-Mac.zip",
                                        "NetzWerkstatt-Windows.zip")]
        self.assertEqual(programme.waehlen(pakete, ("linux", "arm64"))["name"], "NetzWerkstatt-Linux.tar.gz")
        self.assertEqual(programme.waehlen(pakete, ("darwin", "arm64"))["name"], "NetzWerkstatt-Mac.zip")
        # Für den Pi (32 Bit) passt kein 64-Bit-Programm
        self.assertIsNone(programme.waehlen([{"name": "app-linux-arm64"}, {"name": "app-linux-amd64"}],
                                            ("linux", "arm")))
        self.assertTrue(programme.hat_programme(assets))
        self.assertFalse(programme.hat_programme([{"name": "quellen.zip"}, {"name": "checksums.txt"}]))
        self.assertEqual(programme.dieser_rechner("linux", "aarch64"), ("linux", "arm64"))
        self.assertEqual(programme.dieser_rechner("linux", "armv7l"), ("linux", "arm"))
        self.assertEqual(programme.dieser_rechner("win32", "AMD64"), ("windows", "amd64"))

    def test_programm_im_paket_finden(self):
        elf = b"\x7fELF" + b"\0" * 20
        for name in ("netzwerkstatt", "netzwerkstatt-arm64", "netzwerkstatt-arm"):
            with open(os.path.join(self.tmp, name), "wb") as d:
                d.write(elf)
        with open(os.path.join(self.tmp, "start.sh"), "w") as d:
            d.write("#!/bin/sh\n")
        if sys.platform.startswith("win"):
            self.skipTest("unter Windows zählen nur .exe-Dateien")
        self.assertEqual(programme.im_ordner_finden(self.tmp, ("linux", "arm64")), "netzwerkstatt-arm64")
        self.assertEqual(programme.im_ordner_finden(self.tmp, ("linux", "arm")), "netzwerkstatt-arm")
        self.assertEqual(programme.im_ordner_finden(self.tmp, ("linux", "amd64")), "netzwerkstatt")

    def test_readme_lesen(self):
        self.assertEqual(programme.startbefehl(self.README), ("{programm} -addr :{port}", True))
        self.assertEqual(programme.startbefehl("Start: `./app --port 8080`"), ("{programm} --port {port}", True))
        self.assertEqual(programme.startbefehl("Optionen: -port, -raumcode"), ("{programm} -port {port}", True))
        self.assertEqual(programme.startbefehl("Läuft auf Port 8080."), ("{programm}", False))
        self.assertEqual(programme.seiten(self.README), ("/schueler", "/lehrkraft"))
        self.assertEqual(programme.seiten("http://server:8080/admin"), (None, "/admin"))
        self.assertEqual(programme.seiten("Nichts davon"), (None, None))
        self.assertEqual(programme.titel(self.README, "digilernbuehne"), "DigiLernbühne")
        self.assertIsNone(programme.titel("# Installation", "digilernbuehne"))

    def gitHub(self, dateien_, assets, readme=README, programm=b"PROGRAMM"):
        rechner = programme.dieser_rechner()

        def holen(url, roh=False, zeitlimit=30):
            if roh:
                return programm if url.startswith("https://dl/") else readme.encode()
            if url.endswith("/repos/Lehrer/test-app"):
                return {"full_name": "Lehrer/test-app", "name": "test-app", "description": "Tafel",
                        "default_branch": "main", "size": 900}
            if "/contents/?" in url:
                return [{"name": n, "type": "file", "download_url": f"https://roh/{n}"} for n in dateien_]
            if url.endswith("/releases/latest") and assets is not None:
                return {"tag_name": "v1.2.0", "published_at": "2026-12-09T10:00:00Z",
                        "zipball_url": "https://zip", "assets": [
                            {"name": n, "size": 16 * 1024 * 1024, "browser_download_url": f"https://dl/{n}"}
                            for n in assets]}
            raise aktualisieren._NichtGefunden()
        return rechner, mock.patch.object(aktualisieren, "_holen", side_effect=holen)

    def test_erkennen_als_programm(self):
        rechner, gh = self.gitHub(["go.mod", "main.go", "README.md"], self.DIGI)
        with gh:
            ergebnis = aktualisieren.repo_erkennen("Lehrer/test-app")
        self.assertEqual(ergebnis["art"], "server")
        self.assertEqual(ergebnis["quelle"], "release")
        self.assertEqual(ergebnis["befehl"], "{programm} -addr :{port}")
        self.assertEqual((ergebnis["pfad"], ergebnis["admin"]), ("/schueler", "/lehrkraft"))
        self.assertEqual(ergebnis["programm"], programme.waehlen([{"name": n} for n in self.DIGI])["name"])
        self.assertEqual(ergebnis["groesse_kb"], 16 * 1024)
        self.assertEqual(ergebnis["name"], "test-app")  # Überschrift „DigiLernbühne“ passt nicht zum Repo
        self.assertNotIn("hinweis", ergebnis)
        # Ohne Port-Option im README: Hinweis auf PORT
        _, gh = self.gitHub(["go.mod", "README.md"], self.DIGI, readme="Ein Server.")
        with gh:
            self.assertIn("Umgebungsvariable PORT", aktualisieren.repo_erkennen("Lehrer/test-app")["hinweis"])
        # Ohne Release bleibt es bei der bisherigen Erkennung
        _, gh = self.gitHub(["go.mod", "README.md"], None)
        with gh:
            self.assertIsNone(aktualisieren.repo_erkennen("Lehrer/test-app")["art"])
        _, gh = self.gitHub(["index.html"], ["quellen.zip"])
        with gh:
            self.assertEqual(aktualisieren.repo_erkennen("Lehrer/test-app")["art"], "ordner")

    def zentrale(self):
        z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        z.apps_ordner = os.path.join(self.tmp, "apps")
        return z

    def test_installieren_starten_aktualisieren(self):
        z = self.zentrale()
        rechner, gh = self.gitHub(["go.mod", "README.md"], self.DIGI)
        with gh:
            vorschlag = z.github_pruefen("https://github.com/Lehrer/test-app")
        app_id = z.eigene_app_speichern({
            "art": "server", "quelle": "release", "name": vorschlag["name"], "repo": vorschlag["repo"],
            "befehl": vorschlag["befehl"], "port": vorschlag["port"], "pfad": vorschlag["pfad"],
            "admin": vorschlag["admin"], "ordner": ""})
        app = z.app(app_id)
        ordner = z.ordner(app)
        self.assertEqual(app["update"], "release_programm")
        self.assertEqual(z.zustand(app, ordner)["zustand"], "fehlt")
        with gh:
            text = aktualisieren.aktualisieren(app, ordner)
        self.assertIn("v1.2.0", text)
        paket = vorschlag["programm"]
        self.assertTrue(os.path.isfile(os.path.join(ordner, paket)))
        self.assertEqual(aktualisieren.programm_pfad(ordner), os.path.join(ordner, paket))
        self.assertTrue(einstellungen.ist_app_ordner(app, ordner))
        befehl = z.prozesse.befehl(app, ordner, z.konfig, 8500)
        self.assertEqual(befehl, [os.path.join(ordner, paket), "-addr", ":8500"])
        if not sys.platform.startswith("win"):
            self.assertTrue(os.access(befehl[0], os.X_OK))
        # Kachel: Seite für die Klasse und Admin-Bereich
        self.assertEqual(z.adresse(app, "pi"), f"http://pi:{vorschlag['port']}/schueler")
        self.assertEqual(z.admin_adresse(app, "pi"), f"http://pi:{vorschlag['port']}/lehrkraft")
        # Updates: gleiche Version ist aktuell, Daten der App bleiben beim Aktualisieren
        os.makedirs(os.path.join(ordner, "daten"))
        with open(os.path.join(ordner, "daten", "tafel.db"), "w") as d:
            d.write("Daten")
        with gh as holen:
            self.assertTrue(aktualisieren.vergleich(app, ordner, frisch=True)["aktuell"])
            self.assertEqual(aktualisieren.schon_aktuell(app, ordner), "v1.2.0")
            text = aktualisieren.aktualisieren(app, ordner)
        # Schon aktuell: nichts heruntergeladen
        self.assertIn("Schon auf dem neuesten Stand (v1.2.0)", text)
        self.assertFalse([a for a in holen.call_args_list if a.args[0].startswith("https://dl/")])
        with open(os.path.join(ordner, "daten", "tafel.db")) as d:
            self.assertEqual(d.read(), "Daten")
        # Über den Knopf „Aktualisieren“: App läuft weiter, kein Download
        with gh as holen, mock.patch.object(z.prozesse, "laeuft", return_value=True), \
                mock.patch.object(z.prozesse, "stoppen") as stoppen, \
                mock.patch.object(threading, "Thread", side_effect=lambda target, daemon: mock.Mock(start=target)):
            z.aktualisieren(app_id)
        stoppen.assert_not_called()
        self.assertFalse([a for a in holen.call_args_list if a.args[0].startswith("https://dl/")])
        self.assertIn("Schon auf dem neuesten Stand", z.auftraege[app_id]["text"])
        self.assertTrue(z.versionen[app_id]["aktuell"])
        # Fehlt das Programm, wird doch wieder heruntergeladen
        os.remove(os.path.join(ordner, paket))
        with gh:
            self.assertIsNone(aktualisieren.schon_aktuell(app, ordner))
            self.assertIn("eingespielt", aktualisieren.aktualisieren(app, ordner))
        self.assertTrue(os.path.isfile(os.path.join(ordner, paket)))

    def test_paket_mit_mehreren_programmen(self):
        if sys.platform.startswith("win"):
            self.skipTest("Paket mit Linux-Programmen")
        puffer = io.BytesIO()
        with tarfile.open(fileobj=puffer, mode="w:gz") as tar:
            for name in ("NetzWerkstatt/netzwerkstatt", "NetzWerkstatt/netzwerkstatt-arm64",
                         "NetzWerkstatt/netzwerkstatt-arm", "NetzWerkstatt/start.sh"):
                inhalt = b"\x7fELF" + name.encode()
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(inhalt), 0o755
                tar.addfile(info, io.BytesIO(inhalt))
        z = self.zentrale()
        with mock.patch.object(programme, "dieser_rechner", return_value=("linux", "arm64")):
            _, gh = self.gitHub(["go.mod", "README.md"], ["NetzWerkstatt-Linux.tar.gz", "NetzWerkstatt-Mac.zip"],
                                readme="Optionen: `-port`", programm=puffer.getvalue())
            with gh:
                vorschlag = z.github_pruefen("Lehrer/test-app")
                app_id = z.eigene_app_speichern({
                    "art": "server", "quelle": "release", "name": "Netz", "repo": vorschlag["repo"],
                    "befehl": vorschlag["befehl"], "port": 8600, "ordner": ""})
                app = z.app(app_id)
                aktualisieren.aktualisieren(app, z.ordner(app))
        ordner = z.ordner(app)
        self.assertEqual(z.prozesse.befehl(app, ordner, z.konfig, 8600),
                         [os.path.join(ordner, "netzwerkstatt-arm64"), "-port", "8600"])

    def test_ohne_programm_verstaendlicher_fehler(self):
        z = self.zentrale()
        ordner = os.path.join(self.tmp, "leer")
        os.makedirs(ordner)
        app_id = z.eigene_app_speichern({"art": "server", "quelle": "release", "name": "X",
                                         "repo": "Lehrer/test-app", "befehl": "{programm}", "port": 8700,
                                         "ordner": ordner})
        with self.assertRaises(ValueError) as kontext:
            z.prozesse.befehl(z.app(app_id), ordner, z.konfig, 8700)
        self.assertIn("Aktualisieren", str(kontext.exception))
        with self.assertRaises(ValueError):
            z.eigene_app_speichern({"art": "server", "quelle": "release", "name": "Y", "befehl": "{programm}",
                                    "port": 8800, "ordner": ordner})

    def test_pin_zeilen_im_protokoll_verdeckt(self):
        ausgabe = ("[Zentrale] 09.12.2026 gestartet: app -addr :8500\n"
                   "Erster Start: Die PIN für die Lehrkraft lautet 080356\n"
                   "Ändern mit: digilernbuehne -pin <neue PIN>\nNeue PIN für die Lehrkraft: 123456\n")
        verdeckt = prozesse.verdecken(ausgabe)
        for geheim in ("080356", "123456"):
            self.assertNotIn(geheim, verdeckt)
        self.assertIn("-pin <neue PIN>", verdeckt)

    def test_alte_pin_optionen_werden_geloescht(self):
        pfad = os.path.join(self.tmp, "z.json")
        with open(pfad, "w", encoding="utf-8") as d:
            json.dump({"apps": {"tafel": {"sichtbar": True, "lehrer_pin": "080356", "pin_option": "-pin"}},
                       "eigene_apps": [{"id": "tafel", "art": "server", "name": "Tafel", "pin_option": "-pin"}]}, d)
        k = konfig.Konfig(pfad)
        self.assertEqual(k.app_werte("tafel"), {"sichtbar": True, "lehrer_pin": "080356"})
        with open(pfad, encoding="utf-8") as d:
            self.assertNotIn("pin_option", d.read())

class PinZuruecksetzenTest(unittest.TestCase):
    """PIN einer App über ihre Befehle -pin-status/-neue-pin/-pin-stdin mit -json (z. B. DigiLernbühne)."""

    # Ein Programm wie die DigiLernbühne: speichert nur, ob und welche PIN gesetzt ist (hier im Klartext)
    PROGRAMM = """#!{python}
import json, os, sys
a = sys.argv[1:]
if "-h" in a:
    sys.stderr.write("Usage:\\n  -daten string\\n  -json\\n  -neue-pin\\n  -pin string\\n  -pin-status\\n  -pin-stdin\\n")
    sys.exit(0)
daten = a[a.index("-daten") + 1] if "-daten" in a else "daten"
datei = os.path.join(daten, "pin.txt")
def antwort(**w):
    print(json.dumps(w)); sys.exit(0 if w.get("ok") else 2)
if "-pin-status" in a:
    antwort(ok=True, action="status", pin_set=os.path.exists(datei))
os.makedirs(daten, exist_ok=True)
if "-neue-pin" in a:
    open(datei, "w").write("042137"); antwort(ok=True, action="new", pin="042137")
if "-pin-stdin" in a:
    pin = sys.stdin.readline().strip()
    if not 4 <= len(pin) <= 64:
        antwort(ok=False, error="Die PIN muss 4 bis 64 Zeichen lang sein.", error_code="invalid_pin")
    open(datei, "w").write(pin); antwort(ok=True, action="set")
"""
    ALT = "#!{python}\nimport sys\nsys.stderr.write('  -neue-pin\\n  -pin string\\n')\nsys.exit(2)\n"

    def setUp(self):
        if sys.platform.startswith("win"):
            self.skipTest("Das Test-Programm ist ein Skript mit #!-Zeile")
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def app_anlegen(self, inhalt=PROGRAMM, befehl="{programm} -addr :{port} -daten meine-daten"):
        z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        z.prozesse.log_ordner = self.tmp
        ordner = os.path.join(self.tmp, "tafel")
        os.makedirs(ordner)
        programm = os.path.join(ordner, "tafel-linux-amd64")
        with open(programm, "w", encoding="utf-8") as d:
            d.write(inhalt.replace("{python}", sys.executable))
        os.chmod(programm, 0o755)
        with open(os.path.join(ordner, aktualisieren.STAND_DATEI), "w", encoding="utf-8") as d:
            json.dump({"version": "v0.2.0", "programm": "tafel-linux-amd64"}, d)
        app_id = z.eigene_app_speichern({"art": "server", "quelle": "release", "name": "Tafel",
                                         "repo": "Lehrer/tafel", "befehl": befehl, "port": 8500,
                                         "ordner": ordner})
        return z, app_id, ordner

    def test_einrichten_zufall_und_eigene_pin(self):
        z, app_id, ordner = self.app_anlegen()
        info = z.pin_info(app_id)
        self.assertEqual((info["faehig"], info["pin_set"]), ("json", False))
        # Datenordner aus dem Startbefehl, nicht der Standard
        self.assertEqual(z.pin_setzen(app_id, {"art": "zufall"}), {"pin": "042137"})
        self.assertTrue(os.path.exists(os.path.join(ordner, "meine-daten", "pin.txt")))
        self.assertTrue(z.pin_info(app_id)["pin_set"])
        z.pin_setzen(app_id, {"art": "eigene", "pin": "Sonne-4711"})
        with open(os.path.join(ordner, "meine-daten", "pin.txt")) as d:
            self.assertEqual(d.read(), "Sonne-4711")
        for falsch in ("123", "x" * 65, "12345\n678"):
            with self.subTest(pin=falsch), self.assertRaises(ValueError):
                z.pin_setzen(app_id, {"art": "eigene", "pin": falsch})
        # Die Zentrale merkt sich die zuletzt gesetzte PIN und zeigt sie auf Klick
        self.assertEqual(z.app_passwort(app_id), "Sonne-4711")
        self.assertTrue(z.pin_info(app_id)["bekannt"])
        karte = next(a for a in z.uebersicht("pi")["apps"] if a["id"] == app_id)
        self.assertTrue(karte["pin"])
        # … aber nie im Protokoll
        self.assertNotIn("Sonne-4711", z.prozesse.log_ende(app_id, offen=True))

    def test_pin_vor_erstem_start(self):
        z, app_id, ordner = self.app_anlegen()
        with self.assertRaises(LookupError):
            z.app_passwort(app_id)  # noch keine PIN
        with mock.patch.object(z.prozesse, "starten") as starten:
            z.starten(app_id)
        starten.assert_called_once()
        self.assertEqual(z.app_passwort(app_id), "042137")
        self.assertTrue(os.path.exists(os.path.join(ordner, "meine-daten", "pin.txt")))
        # Ist schon eine gesetzt, vergibt die Zentrale keine neue
        z.konfig.app_setzen(app_id, lehrer_pin="Alt-1234")
        with mock.patch.object(z.prozesse, "starten"):
            z.starten(app_id)
        self.assertEqual(z.app_passwort(app_id), "Alt-1234")

    def test_pin_nie_in_der_kommandozeile(self):
        z, app_id, _ = self.app_anlegen()
        echt = pin_modul._ausfuehren
        aufrufe = []
        with mock.patch.object(pin_modul, "_ausfuehren", side_effect=lambda b, *a, **k: aufrufe.append(b) or echt(b, *a, **k)):
            z.pin_setzen(app_id, {"art": "eigene", "pin": "Mond-0815"})
        self.assertTrue(aufrufe)
        self.assertFalse(any("Mond-0815" in " ".join(b) for b in aufrufe))
        self.assertIn("-pin-stdin", aufrufe[-1])

    def test_alte_version_ohne_json(self):
        z, app_id, _ = self.app_anlegen(inhalt=self.ALT)
        info = z.pin_info(app_id)
        self.assertEqual(info["faehig"], "alt")
        self.assertIn("aktualisieren", info["hinweis"])
        with self.assertRaises(ValueError) as kontext:
            z.pin_setzen(app_id, {"art": "zufall"})
        self.assertIn("aktualisieren", str(kontext.exception))

    def test_daten_argumente(self):
        self.assertEqual(pin_modul.daten_argumente(["/p", "-addr", ":8500", "-daten", "x y"]), ["-daten", "x y"])
        self.assertEqual(pin_modul.daten_argumente(["/p", "--daten=/var/d"]), ["-daten", "/var/d"])
        self.assertEqual(pin_modul.daten_argumente(["/p", "-addr", ":8500"]), [])

class AktualisierenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def zip_bauen(self, dateien_):
        puffer = io.BytesIO()
        with zipfile.ZipFile(puffer, "w") as z:
            for name, inhalt in dateien_.items():
                z.writestr(name, inhalt)
        return puffer.getvalue()

    def test_entpacken_und_geschuetzte_dateien(self):
        ziel = os.path.join(self.tmp, "app")
        os.makedirs(os.path.join(ziel, "daten"))
        with open(os.path.join(ziel, "daten", "schueler.json"), "w") as d:
            d.write("WICHTIG")
        with open(os.path.join(ziel, "einstellungen.txt"), "w") as d:
            d.write("port = 9000")
        paket = self.zip_bauen({"repo-abc/server.js": "neu", "repo-abc/daten/schueler.json": "LEER",
                                "repo-abc/einstellungen.txt": "port = 8080", "repo-abc/js/a.js": "x"})
        entpackt = aktualisieren.entpacken(paket, os.path.join(self.tmp, "x"))
        anzahl = aktualisieren.einspielen(entpackt, ziel, ["daten", "einstellungen.txt"])
        self.assertEqual(anzahl, 2)
        self.assertEqual(dateien.lesen(os.path.join(ziel, "daten", "schueler.json")), "WICHTIG")
        self.assertEqual(dateien.lesen(os.path.join(ziel, "einstellungen.txt")), "port = 9000")
        self.assertEqual(dateien.lesen(os.path.join(ziel, "server.js")), "neu")

    def test_unsichere_pfade(self):
        for name in ("../boese.txt", "/etc/boese", "a/../../boese", "C:/boese"):
            with self.subTest(name=name), self.assertRaises(aktualisieren.UpdateFehler):
                aktualisieren.entpacken(self.zip_bauen({name: "x"}), os.path.join(self.tmp, name.replace("/", "_")))

    def test_tar_mit_ausfuehrrechten_und_ohne_links(self):
        puffer = io.BytesIO()
        with tarfile.open(fileobj=puffer, mode="w:gz") as t:
            info = tarfile.TarInfo("Paket/netzwerkstatt")
            info.size, info.mode = 3, 0o755
            t.addfile(info, io.BytesIO(b"bin"))
            link = tarfile.TarInfo("Paket/link")
            link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
            t.addfile(link)
        inhalt = aktualisieren.entpacken(puffer.getvalue(), self.tmp)
        self.assertTrue(os.access(os.path.join(inhalt, "netzwerkstatt"), os.X_OK))
        self.assertFalse(os.path.lexists(os.path.join(inhalt, "link")))

    def test_stand_aus_stand_txt(self):
        with open(os.path.join(self.tmp, "stand.txt"), "w") as d:
            d.write("beschreibung: v1.5.1-3-gabc\ndatum: 2026-09-27\n")
        stand = aktualisieren.installierter_stand(katalog.NACH_ID["challenge-plattform"], self.tmp)
        self.assertEqual(stand["version"], "v1.5.1")


class AdresseImSchulnetzTest(unittest.TestCase):
    """QR-Code der Schülerseite: nie 127.0.0.1, auch in Netzen ohne Gateway."""

    IP_AUSGABE = (
        "1: lo    inet 127.0.0.1/8 scope host lo\n"
        "2: eth0    inet 192.168.20.7/24 brd 192.168.20.255 scope global dynamic eth0\n"
        "3: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\n")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.zentrale = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.zentrale.port = 8000

    def erkennen(self, route=(), ip="", namen=(), system="Linux"):
        def befehl(*teile):
            return ip if teile[0] == "ip" else ""
        with mock.patch.object(netz, "_ueber_route", return_value=list(route)), \
                mock.patch.object(netz, "_befehl", side_effect=befehl), \
                mock.patch.object(netz, "_ueber_namen", return_value=list(namen)), \
                mock.patch.object(netz.platform, "system", return_value=system):
            netz.adressen(neu=True)
            return self.zentrale.eigene_adresse()

    def tearDown(self):
        netz._gemerkt = (0.0, [])

    def test_schulnetz_ohne_gateway_nimmt_netzwerkkarte(self):
        # So war es am Pi in der Schule: keine Route, Hostname zeigt auf 127.0.1.1
        self.assertEqual(self.erkennen(ip=self.IP_AUSGABE, namen=["127.0.1.1"]), "http://192.168.20.7:8000/")

    def test_nie_loopback(self):
        self.assertIsNone(self.erkennen(route=["127.0.0.1"], ip="1: lo    inet 127.0.0.1/8 scope host lo\n",
                                        namen=["127.0.1.1", "169.254.3.4"]))
        self.assertEqual(server.lan_adresse(), "127.0.0.1")  # nur noch für den Host-Kopf-Notfall
        seite = self.zentrale.startseite("localhost")
        self.assertIsNone(seite["adresse"])

    def test_route_gewinnt_wenn_echte_karte(self):
        ip = self.IP_AUSGABE + "4: wlan0    inet 10.4.0.9/16 scope global wlan0\n"
        self.assertEqual(self.erkennen(route=["10.4.0.9"], ip=ip), "http://10.4.0.9:8000/")
        # VPN-Adresse ohne echte Karte wird nicht genommen
        self.assertEqual(self.erkennen(route=["100.70.1.2", "10.4.0.9"], ip=ip), "http://10.4.0.9:8000/")

    def test_windows_ueber_rechnernamen(self):
        self.assertEqual(self.erkennen(namen=["169.254.9.9", "8.8.4.4", "10.1.2.3"], system="Windows"),
                         "http://10.1.2.3:8000/")

    def test_feste_adresse(self):
        z = self.zentrale
        z.zentrale_speichern({"feste_adresse": " http://pi.local/ "})
        self.assertEqual(z.konfig.zentrale["feste_adresse"], "pi.local")
        self.assertEqual(self.erkennen(ip=self.IP_AUSGABE), "http://pi.local:8000/")
        z.zentrale_speichern({"feste_adresse": "192.168.5.5:9000"})
        self.assertEqual(z.eigene_adresse(), "http://192.168.5.5:9000/")
        for falsch in ("127.0.0.1", "localhost:8000", "a b", "<x>", "1.2.3.4:0"):
            with self.subTest(falsch=falsch), self.assertRaises(ValueError):
                z.zentrale_speichern({"feste_adresse": falsch})
        z.zentrale_speichern({"feste_adresse": ""})
        self.assertEqual(self.erkennen(ip=self.IP_AUSGABE), "http://192.168.20.7:8000/")

    def test_feste_adresse_bleibt_beim_wiederherstellen(self):
        self.assertIn("feste_adresse", sicherung.ZENTRALE_BLEIBT)


class AdminUndThemenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.zentrale = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])

    def test_admin_adressen_der_eingebauten_apps(self):
        ordner = os.path.join(self.tmp, "nw")
        os.makedirs(ordner)
        self.zentrale.konfig.app_setzen("netzwerkstatt", ordner=ordner, port="8085")
        app = self.zentrale.app("netzwerkstatt")
        self.assertEqual(self.zentrale.admin_adresse(app, "localhost"), "http://localhost:8085/lehrer")
        self.assertIsNone(self.zentrale.admin_adresse(self.zentrale.app(TRAINING), "localhost"))

    def test_admin_eigener_apps(self):
        z = self.zentrale
        a = z.eigene_app_speichern({"art": "link", "name": "L", "url": "https://a.de", "admin": "https://a.de/admin"})
        self.assertEqual(z.admin_adresse(z.app(a), "h"), "https://a.de/admin")
        s = z.eigene_app_speichern({"art": "server", "name": "S", "ordner": self.tmp, "befehl": "x",
                                    "port": 9001, "admin": "/verwaltung"})
        self.assertEqual(z.admin_adresse(z.app(s), "h"), "http://h:9001/verwaltung")
        for falsch in ("javascript:alert(1)", "/../geheim"):
            with self.subTest(falsch=falsch), self.assertRaises(ValueError):
                z.eigene_app_speichern({"art": "server", "name": "T", "ordner": self.tmp, "befehl": "x",
                                        "port": 9002, "admin": falsch})

    def test_themen(self):
        self.zentrale.zentrale_speichern({"thema": "ozean", "modus": "dunkel"})
        seite = self.zentrale.startseite("localhost")
        self.assertEqual((seite["thema"], seite["modus"]), ("ozean", "dunkel"))
        for falsch in ({"thema": "pink"}, {"modus": "grell"}):
            with self.subTest(falsch=falsch), self.assertRaises(ValueError):
                self.zentrale.zentrale_speichern(falsch)


class PasswoerterTest(unittest.TestCase):
    """Passwörter stehen nicht in der Befehlszeile und im Protokoll nur verdeckt."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.zentrale = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.zentrale.prozesse = server.Prozesse(os.path.join(self.tmp, "logs"))
        self.ordner = os.path.join(self.tmp, "nw")
        os.makedirs(self.ordner)
        with open(os.path.join(self.ordner, katalog._netzwerkstatt_programm()), "w") as d:
            d.write("")
        self.zentrale.konfig.app_setzen("netzwerkstatt", ordner=self.ordner, port="8085",
                                        neues_passwort="Sonne4711")

    def test_neues_passwort_ueber_die_umgebung(self):
        # Am Mac ruft die Zentrale vor dem Start xattr auf; das gehört nicht zu diesem Test
        patcher = mock.patch.object(prozesse, "_quarantaene_entfernen")
        patcher.start()
        self.addCleanup(patcher.stop)
        app = self.zentrale.app("netzwerkstatt")
        befehl = self.zentrale.prozesse.befehl(app, self.ordner, self.zentrale.konfig, 8085)
        self.assertNotIn("Sonne4711", befehl)
        self.assertNotIn("-passwort", befehl)
        prozess = mock.Mock(pid=4242)
        prozess.poll.return_value = None
        with mock.patch.object(prozesse.subprocess, "Popen", return_value=prozess) as popen, \
                mock.patch.object(prozesse, "port_belegt", return_value=False):
            self.zentrale.prozesse.starten(app, self.ordner, self.zentrale.konfig)
        self.assertEqual(popen.call_args.kwargs["env"]["NETZWERKSTATT_PASSWORT"], "Sonne4711")
        self.assertNotIn("Sonne4711", self.zentrale.prozesse.log_ende("netzwerkstatt", offen=True))
        # nur einmal: beim nächsten Start nicht wieder
        self.assertFalse(self.zentrale.konfig.app_werte("netzwerkstatt").get("neues_passwort"))
        self.zentrale.prozesse.laufend.pop("netzwerkstatt")["log"].close()

    def test_protokoll_verdeckt(self):
        text = ("  Raumcode:          6323\n  Lehrer-Passwort:   wolke4711\nADMIN_PASSWORD=supergeheim\n"
                "x -port 8081 -passwort Sonne4711 -raumcode 1\nhttp://localhost/lehrer#token=abc123\n"
                "  Passwort gespeichert (nur als Hash).\nDas Passwort darf nicht leer sein.\n"
                "  Lehrer-Passwort:   in der Lehrkraft-Ansicht unter „Lehrer-Passwort“\n")
        verdeckt = prozesse.verdecken(text)
        for geheim in ("wolke4711", "supergeheim", "Sonne4711", "abc123"):
            self.assertNotIn(geheim, verdeckt)
        for bleibt in ("6323", "Passwort gespeichert", "darf nicht leer", "in der Lehrkraft-Ansicht", "-raumcode 1"):
            self.assertIn(bleibt, verdeckt)

    def test_passwort_auf_klick(self):
        with self.assertRaises(LookupError):
            self.zentrale.app_passwort("netzwerkstatt")  # noch nie gestartet
        with open(os.path.join(self.ordner, "netzwerkstatt-daten.json"), "w") as d:
            json.dump({"teacherPassword": "wolke4711", "roomCode": "1234"}, d)
        self.assertEqual(self.zentrale.app_passwort("netzwerkstatt"), "wolke4711")
        with self.assertRaises(LookupError):
            self.zentrale.app_passwort("zeitstrahl-werkstatt")


class PrivateRepositoriesTest(unittest.TestCase):
    """Ein Kollege nutzt die Zentrale, das Repository ist aber privat (GitHub: 404)."""

    def setUp(self):
        aktualisieren._cache.clear()
        self.addCleanup(aktualisieren._cache.clear)

    def gitHub(self, vorhanden):
        def holen(url, roh=False, zeitlimit=30):
            if any(url.endswith(v) for v in vorhanden):
                return {"default_branch": "main"}
            raise aktualisieren._NichtGefunden()
        return mock.patch.object(aktualisieren, "_holen", side_effect=holen)

    def test_privates_repository(self):
        app = dict(katalog.NACH_ID["zeitstrahl-werkstatt"], repo="Obi-Wahn/geheim")
        with self.gitHub([]), self.assertRaises(aktualisieren.NichtErreichbar) as kontext:
            aktualisieren.neuester_stand(app, frisch=True)
        text = str(kontext.exception)
        self.assertIn("Obi-Wahn/geheim", text)
        self.assertIn("privat", text)
        self.assertEqual(kontext.exception.kurz, "Repository nicht erreichbar")

    def test_repository_ohne_release(self):
        app = dict(katalog.NACH_ID["challenge-plattform"], repo="Obi-Wahn/neu")
        with self.gitHub(["/repos/Obi-Wahn/neu"]), self.assertRaises(aktualisieren.KeinRelease):
            aktualisieren.neuester_stand(app, frisch=True)

    def test_vergleich_meldet_kurz_und_ausfuehrlich(self):
        app = dict(katalog.NACH_ID[TRAINING], repo="Obi-Wahn/geheim")
        with self.gitHub([]):
            ergebnis = aktualisieren.vergleich(app, None, frisch=True)
        self.assertEqual(ergebnis["fehler_kurz"], "Repository nicht erreichbar")
        self.assertIn("ZIP", ergebnis["fehler"])

    def test_git_ohne_zugang(self):
        app = {"repo": "Obi-Wahn/geheim"}
        for meldung in ("fatal: could not read Username for 'https://github.com': terminal prompts disabled",
                        "remote: Repository not found.\nfatal: repository 'https://github.com/x/y/' not found"):
            ergebnis = subprocess.CompletedProcess(["git"], 128, "", meldung)
            self.assertIsInstance(aktualisieren._git_fehler(app, ergebnis, "git pull"), aktualisieren.NichtErreichbar)
        anders = subprocess.CompletedProcess(["git"], 1, "", "error: Your local changes would be overwritten")
        fehler = aktualisieren._git_fehler(app, anders, "git pull")
        self.assertNotIsInstance(fehler, aktualisieren.NichtErreichbar)
        self.assertIn("local changes", str(fehler))


class RaspberryPiTest(unittest.TestCase):
    """Auf dem Raspberry Pi (ARM) startet die Zentrale das passende NetzWerkstatt-Programm."""

    def test_netzwerkstatt_programm_je_prozessor(self):
        p = katalog._netzwerkstatt_programm
        self.assertEqual(p("linux", "aarch64"), "netzwerkstatt-arm64")
        self.assertEqual(p("linux", "armv7l"), "netzwerkstatt-arm")
        self.assertEqual(p("linux", "x86_64"), "netzwerkstatt")
        self.assertEqual(p("darwin", "arm64"), "netzwerkstatt-apple")
        self.assertEqual(p("darwin", "x86_64"), "netzwerkstatt-intel")
        self.assertEqual(p("win32", "AMD64"), "NetzWerkstatt.exe")

    def test_fehlendes_programm_nennt_den_namen(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        k = konfig.Konfig(os.path.join(tmp, "z.json"))
        app = katalog.NACH_ID["netzwerkstatt"]
        with mock.patch.object(katalog.platform, "machine", return_value="aarch64"), \
                mock.patch.object(katalog.sys, "platform", "linux"):
            with self.assertRaisesRegex(ValueError, "netzwerkstatt-arm64"):
                prozesse.Prozesse(os.path.join(tmp, "logs")).befehl(app, tmp, k, 8081)

    def test_node_hinweis_unter_linux(self):
        with mock.patch.object(katalog.sys, "platform", "linux"):
            self.assertIn("apt install nodejs", katalog.node_hinweis())
        with mock.patch.object(katalog.sys, "platform", "darwin"):
            self.assertIn("nodejs.org", katalog.node_hinweis())


class SystemTest(unittest.TestCase):
    """Neustart/Herunterfahren: genau die zwei Befehle aus der sudo-Regel, sonst nichts."""

    def test_befehle(self):
        self.assertEqual(system.befehl("herunterfahren"), ["sudo", "-n", "/usr/bin/systemctl", "poweroff"])
        self.assertEqual(system.befehl("neustarten"), ["sudo", "-n", "/usr/bin/systemctl", "reboot"])
        with self.assertRaises(ValueError):
            system.befehl("poweroff --force")

    def test_nur_unter_linux(self):
        with mock.patch.object(system.sys, "platform", "win32"), mock.patch.object(system.subprocess, "run") as lauf:
            self.assertFalse(system.verfuegbar())
            lauf.assert_not_called()
        with mock.patch.object(system.sys, "platform", "darwin"):
            self.assertFalse(system.verfuegbar())

    def test_fragt_sudo_ohne_passwort(self):
        ergebnisse = {"poweroff": 0, "reboot": 1}
        def lauf(zeile, **_):
            self.assertEqual(zeile[:4], ["sudo", "-n", "-l", "/usr/bin/systemctl"])
            return subprocess.CompletedProcess(zeile, ergebnisse[zeile[4]])
        with mock.patch.object(system.sys, "platform", "linux"), \
                mock.patch.object(system.os.path, "exists", return_value=True), \
                mock.patch.object(system.shutil, "which", return_value="/usr/bin/sudo"), \
                mock.patch.object(system.subprocess, "run", side_effect=lauf):
            self.assertFalse(system.verfuegbar())  # beide müssen erlaubt sein
            ergebnisse["reboot"] = 0
            self.assertTrue(system.verfuegbar())

    def test_geraet(self):
        with tempfile.TemporaryDirectory() as tmp:
            modell = os.path.join(tmp, "model")
            with open(modell, "wb") as datei:
                datei.write(b"Raspberry Pi 4 Model B Rev 1.5\x00")
            with mock.patch.object(system, "MODELL_DATEI", modell):
                self.assertEqual(system.geraet(), "Pi")
            with mock.patch.object(system, "MODELL_DATEI", os.path.join(tmp, "fehlt")):
                self.assertEqual(system.geraet(), "Rechner")

    def test_fehler_beim_ausfuehren(self):
        with mock.patch.object(system.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 1, "", "a password is required")), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as ausgabe:
            self.assertFalse(system.ausfuehren("neustarten"))
        self.assertIn("password", ausgabe.getvalue())


SIMULATION = """Reading package lists...
Calculating upgrade...
The following packages will be upgraded:
  curl linux-image-rpi-v8
Inst curl [8.14.1-2] (8.14.1-2+deb13u1 Debian-Security:13/stable-security [arm64])
Inst linux-image-rpi-v8 [1:6.18.65-1+rpt1] (1:6.18.70-1+rpt1 Raspberry Pi Foundation:stable [arm64])
Inst linux-image-6.18.70+rpt-rpi-v8 (1:6.18.70-1+rpt1 Raspberry Pi Foundation:stable [arm64])
Conf curl (8.14.1-2+deb13u1 Debian-Security:13/stable-security [arm64])
"""


class PiSystemupdateTest(unittest.TestCase):
    """Das Hilfsprogramm, das als root läuft: nur prüfen und installieren."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_pakete_lesen(self):
        pakete = pi_systemupdate.pakete_aus_simulation(SIMULATION)
        self.assertEqual([p["name"] for p in pakete], ["curl", "linux-image-rpi-v8", "linux-image-6.18.70+rpt-rpi-v8"])
        self.assertEqual(pakete[0], {"name": "curl", "alt": "8.14.1-2", "neu": "8.14.1-2+deb13u1"})
        self.assertEqual(pakete[2]["alt"], "")  # ganz neues Paket
        self.assertTrue(pi_systemupdate.braucht_neustart(pakete))
        self.assertFalse(pi_systemupdate.braucht_neustart(pakete[:1]))
        self.assertFalse(pi_systemupdate.braucht_neustart([{"name": "libc6-dev"}]))

    def test_nur_zwei_aktionen_und_nur_als_root(self):
        with mock.patch("sys.stderr", new=io.StringIO()):
            self.assertEqual(pi_systemupdate.main(["apt-get", "install", "x"]), 2)
            self.assertEqual(pi_systemupdate.main(["entfernen"]), 2)
            with mock.patch.object(pi_systemupdate.os, "geteuid", return_value=1000, create=True):
                self.assertEqual(pi_systemupdate.main(["pruefen"]), 2)

    def lauf(self, antworten, aktion):
        """Führt eine Aktion mit vorgetäuschtem apt aus. antworten: Liste (Rückgabewert, Text)."""
        befehle = []
        reihe = iter(antworten)
        lauf = pi_systemupdate.Lauf(self.tmp)
        def apt(befehl, protokoll):
            befehle.append(befehl)
            code, text = next(reihe)
            protokoll.write(text)
            return code, text
        with mock.patch.object(lauf, "apt", side_effect=apt), \
                mock.patch.object(pi_systemupdate, "boot_id", return_value="boot-1"), \
                mock.patch.object(pi_systemupdate, "NEUSTART_DATEI", os.path.join(self.tmp, "fehlt")):
            code = lauf.ausfuehren(aktion)
        return code, befehle, lauf.lesen()

    def test_pruefen_installiert_nichts(self):
        code, befehle, z = self.lauf([(0, "ok"), (0, SIMULATION)], "pruefen")
        self.assertEqual(code, 0)
        self.assertEqual([b[-1] for b in befehle], ["update", "full-upgrade"])
        self.assertIn("-s", befehle[1])
        self.assertEqual((z["ergebnis"], z["anzahl"], z["neustart_noetig"]), ("ok", 3, False))

    def test_installieren(self):
        code, befehle, z = self.lauf([(0, "ok"), (0, SIMULATION), (0, "Setting up curl"), (0, ""), (0, "")],
                                     "installieren")
        self.assertEqual(code, 0)
        upgrade = befehle[2]
        self.assertNotIn("-s", upgrade)
        self.assertIn("-y", upgrade)
        self.assertIn("Dpkg::Options::=--force-confold", upgrade)
        self.assertEqual(befehle[3][-1], "clean")
        self.assertEqual((z["ergebnis"], z["anzahl"], z["neustart_noetig"]), ("ok", 0, True))
        if os.name == "posix":  # Windows kennt diese Rechte nicht
            self.assertEqual(oct(os.stat(os.path.join(self.tmp, "zustand.json")).st_mode & 0o777), "0o644")
        # Der Hinweis auf den Neustart bleibt bis zum Neustart (gleiche boot_id) erhalten
        code, _, z = self.lauf([(0, "ok"), (0, "")], "pruefen")
        self.assertTrue(z["neustart_noetig"])

    def test_nichts_neu_nichts_installieren(self):
        code, befehle, z = self.lauf([(0, "ok"), (0, "Reading package lists...")], "installieren")
        self.assertEqual((code, len(befehle), z["anzahl"]), (0, 2, 0))

    def test_ohne_internet_und_gesperrt(self):
        code, _, z = self.lauf([(100, "Temporary failure resolving 'deb.debian.org'")], "pruefen")
        self.assertEqual((code, z["ergebnis"]), (1, "fehler"))
        self.assertIn("Internet", z["meldung"])
        sperre = "E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 812 (unattended-upgr)"
        code, _, z = self.lauf([(0, "ok"), (0, SIMULATION), (100, sperre)], "installieren")
        self.assertIn("andere Aktualisierung", z["meldung"])


class NmcliAttrappe:
    """Ersetzt pi_wlan.nmcli: merkt sich Netze wie NetworkManager, ohne echtes WLAN.

    funkt: Netze in Reichweite {ssid: Passwort}."""

    ALT = "00000000-0000-0000-0000-000000000001"
    IN_REICHWEITE = (
        " :Kollegium\\: Süd:4B6F6C6C656769756D3A2053C3BC64:41:WPA2\n"
        "*:schule:736368756C65:71:WPA2 WPA3\n :schule:736368756C65:88:WPA2 WPA3\n"
        " :Gast:47617374:55:\n"
        " :Verwaltung:56657277:35:WPA2 802.1X\n :Neubau:4E6575626175:30:WPA3\n ::0000:60:WPA2\n")

    def __init__(self, ordner):
        self.ordner = ordner
        self.funkt = {"schule": "altes-passwort", "Kollegium: Süd": "richtig12", "Gast": ""}
        self.netze = {self.ALT: {"id": "schule", "ssid": "schule", "psk": "altes-passwort"}}
        self.aktiv = self.ALT
        self.lan = False
        self.befehle = []

    def __call__(self, *teile, warten=30):
        self.befehle.append(teile)
        zeile = " ".join(teile)
        if "device status" in zeile:
            return 0, f"wlan0:wifi:connected\neth0:ethernet:{'connected' if self.lan else 'unavailable'}\nlo:loopback:unmanaged\n", ""
        if zeile.endswith("radio wifi"):
            return 0, "enabled\n", ""
        if "IP4.ADDRESS" in teile:
            return 0, "192.168.10.20/24\n" if self.aktiv else "", ""
        if "list" in teile:
            return 0, self.IN_REICHWEITE, ""
        if "UUID,TYPE,ACTIVE" in teile:
            return 0, "".join(f"{u}:802-11-wireless:{'yes' if u == self.aktiv else 'no'}\n" for u in self.netze) + "x:802-3-ethernet:yes\n", ""
        if "show" in teile:
            n = self.netze[teile[-1]]
            return 0, f"connection.id:{n['id']}\n802-11-wireless.ssid:{n['ssid']}\n802-11-wireless.mode:infrastructure\n", ""
        if "load" in teile:
            with open(teile[-1], encoding="utf-8") as datei:
                werte = dict(z.split("=", 1) for z in datei.read().splitlines() if "=" in z)
            ssid = bytes(int(b) for b in werte["ssid"].split(";") if b).decode()
            self.netze[werte["uuid"]] = {"id": werte["id"].replace("\\s", " "), "ssid": ssid,
                                         "psk": werte.get("psk", ""), "auto": werte["autoconnect"]}
            return 0, "", ""
        if "up" in teile:
            netz = self.netze[teile[teile.index("uuid") + 1]]
            self.aktiv = None
            if netz["ssid"] not in self.funkt:
                return 4, "", "Error: Connection activation failed: (53) The Wi-Fi network could not be found"
            if self.funkt[netz["ssid"]] != netz["psk"]:
                return 4, "", "Error: Connection activation failed: (7) Secrets were required, but not provided"
            self.aktiv = teile[teile.index("uuid") + 1]
            return 0, "", ""
        if "delete" in teile:
            self.netze.pop(teile[-1], None)
            pfad = os.path.join(self.ordner, f"schulapp-{teile[-1]}.nmconnection")
            if os.path.exists(pfad):
                os.unlink(pfad)
            return 0, "", ""
        raise AssertionError(teile)


class PiWlanTest(unittest.TestCase):
    """Das Hilfsprogramm, mit nachgestelltem NetworkManager."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.nm = NmcliAttrappe(self.tmp)
        for name, wert in (("nmcli", self.nm), ("PROFILE", self.tmp)):
            p = mock.patch.object(pi_wlan, name, wert)
            p.start()
            self.addCleanup(p.stop)

    def test_nur_feste_aktionen_und_nur_root(self):
        with mock.patch("sys.stderr", new=io.StringIO()):
            self.assertEqual(pi_wlan.main(["radio"]), 2)
            self.assertEqual(pi_wlan.main(["verbinden", "x"]), 2)
            with mock.patch.object(pi_wlan.os, "geteuid", return_value=1000, create=True):
                self.assertEqual(pi_wlan.main(["status"]), 2)

    def test_suchen(self):
        netze = pi_wlan.suchen()["netze"]
        self.assertEqual([(n["ssid"], n["signal"], n["art"], n["aktiv"]) for n in netze], [
            ("schule", 88, "passwort", True),  # ein Eintrag für beide Sender
            ("Gast", 55, "offen", False), ("Kollegium: Süd", 41, "passwort", False),
            ("Verwaltung", 35, "nicht_moeglich", False), ("Neubau", 30, "wpa3", False)])

    def test_verbinden_merkt_sich_das_netz(self):
        stand = pi_wlan.verbinden({"ssid_hex": "4B6F6C6C656769756D3A2053C3BC64", "art": "passwort", "passwort": "richtig12"})
        self.assertEqual([(n["ssid"], n["aktiv"]) for n in stand["gemerkt"]], [("Kollegium: Süd", True), ("schule", False)])
        self.assertEqual(self.nm.netze[self.nm.aktiv]["auto"], "true")
        self.assertFalse([b for b in self.nm.befehle if "richtig12" in " ".join(b)])  # nie auf der Kommandozeile
        if os.name == "posix":
            self.assertEqual(os.stat(pi_wlan.profil_datei(self.nm.aktiv)).st_mode & 0o777, 0o600)
        # Später mit einem gemerkten Netz verbinden, dann das andere entfernen
        neu = self.nm.aktiv
        with self.assertRaises(pi_wlan.Fehler):
            pi_wlan.entfernen({"uuid": neu})  # gerade verbunden
        pi_wlan.verbinden({"uuid": self.nm.ALT})
        self.assertEqual([n["ssid"] for n in pi_wlan.entfernen({"uuid": neu})["gemerkt"]], ["schule"])
        self.assertEqual(os.listdir(self.tmp), [])

    def test_fehlschlag_geht_zurueck_ins_alte_netz(self):
        for daten, grund in (({"ssid": "Kollegium: Süd", "art": "passwort", "passwort": "falsch123"}, "Passwort"),
                             ({"ssid": "Weit weg", "art": "offen", "versteckt": True}, "Reichweite")):
            with self.subTest(grund=grund), self.assertRaises(pi_wlan.Fehler) as fehler:
                pi_wlan.verbinden(daten)
            self.assertIn(grund, str(fehler.exception))
            self.assertIn("wieder im Netz „schule“", str(fehler.exception))
            self.assertEqual((self.nm.aktiv, list(self.nm.netze), os.listdir(self.tmp)), (self.nm.ALT, [self.nm.ALT], []))

    def test_neues_passwort_ersetzt_nur_eigene_eintraege(self):
        for passwort in ("neues-passwort", "noch-ein-neues"):
            self.nm.funkt["schule"] = passwort
            pi_wlan.verbinden({"ssid": "schule", "art": "passwort", "passwort": passwort})
        self.assertEqual(len(self.nm.netze), 2)  # der von Hand angelegte und der neueste
        self.assertIn(self.nm.ALT, self.nm.netze)

    def test_falsche_angaben(self):
        vorher = len(self.nm.netze)
        for daten in ({"ssid": "", "art": "offen"}, {"ssid": "x" * 33, "art": "offen"}, {"ssid_hex": "zz", "art": "offen"},
                      {"ssid": "x", "art": "nicht_moeglich"}, {"ssid": "x", "art": "passwort", "passwort": "kurz"},
                      {"ssid": "x", "art": "passwort", "passwort": "zeile\nzwei=1"}, {"uuid": "--help"}):
            with self.subTest(daten=daten), self.assertRaises(pi_wlan.Fehler):
                pi_wlan.verbinden(daten)
        self.assertEqual((len(self.nm.netze), self.nm.aktiv), (vorher, self.nm.ALT))

    def test_datei_laesst_nichts_einschleusen(self):
        text = pi_wlan.profil_text("u", "wlan0", b"a\n[ipv4]\nmethod=manual", " p\\w ", "passwort", True, False)
        self.assertEqual(text.count("[ipv4]\n"), 1)
        self.assertNotIn("\nmethod=manual", text)
        self.assertIn("psk=\\sp\\\\w\\s\n", text)
        self.assertIn("key-mgmt=wpa-psk", text)


class WlanTest(unittest.TestCase):
    """Seite der Zentrale: nur die vier Aufrufe, Passwort über die Standardeingabe."""

    def test_aufruf(self):
        with self.assertRaises(ValueError):
            wlan.befehl("loeschen")
        antwort = mock.Mock(stdout='{"fehler": "Das Passwort stimmt wahrscheinlich nicht."}')
        with mock.patch.object(wlan.subprocess, "run", return_value=antwort) as lauf:
            with self.assertRaisesRegex(ValueError, "Passwort"):
                wlan.aufrufen("verbinden", {"passwort": "geheim-geheim"})
        self.assertEqual(lauf.call_args[0][0], ["sudo", "-n", "/usr/local/sbin/schulapp-wlan", "verbinden"])
        self.assertIn("geheim-geheim", lauf.call_args[1]["input"])
        with mock.patch.object(wlan.subprocess, "run", return_value=mock.Mock(stdout="")), self.assertRaises(ValueError):
            wlan.aufrufen("status")

    def test_nur_auf_eingerichtetem_linux(self):
        with mock.patch.object(wlan.sys, "platform", "win32"), mock.patch.object(wlan.subprocess, "run") as lauf:
            self.assertFalse(wlan.verfuegbar())
            lauf.assert_not_called()


class SystemupdateTest(unittest.TestCase):
    """Seite der Zentrale: nur die zwei Dienste starten und den Stand lesen."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def schreiben(self, **daten):
        with open(os.path.join(self.tmp, "zustand.json"), "w", encoding="utf-8") as datei:
            json.dump(daten, datei)

    def test_befehle(self):
        self.assertEqual(systemupdate.befehl("pruefen"),
                         ["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", "schulapp-systemupdate@pruefen.service"])
        self.assertEqual(systemupdate.befehl("installieren")[-1], "schulapp-systemupdate@installieren.service")
        for falsch in ("pruefen; reboot", "apt-get", "../installieren"):
            with self.assertRaises(ValueError):
                systemupdate.befehl(falsch)

    def test_verfuegbar(self):
        with mock.patch.object(systemupdate.sys, "platform", "win32"), \
                mock.patch.object(systemupdate.subprocess, "run") as lauf:
            self.assertFalse(systemupdate.verfuegbar())
            lauf.assert_not_called()
        erlaubt = {"schulapp-systemupdate@pruefen.service": 0, "schulapp-systemupdate@installieren.service": 1}
        def lauf(zeile, **_):
            self.assertEqual(zeile[:4], ["sudo", "-n", "-l", "/usr/bin/systemctl"])
            return subprocess.CompletedProcess(zeile, erlaubt[zeile[-1]])
        with mock.patch.object(systemupdate.sys, "platform", "linux"), \
                mock.patch.object(systemupdate.os.path, "exists", return_value=True), \
                mock.patch.object(systemupdate.shutil, "which", return_value="/usr/bin/sudo"), \
                mock.patch.object(systemupdate.subprocess, "run", side_effect=lauf):
            self.assertFalse(systemupdate.verfuegbar())
            erlaubt["schulapp-systemupdate@installieren.service"] = 0
            self.assertTrue(systemupdate.verfuegbar())

    def test_zustand(self):
        self.assertIsNone(systemupdate.zustand(self.tmp, laeuft=False, boot_id="b")["anzahl"])  # nie geprüft
        self.schreiben(ergebnis="ok", aktion="installieren", anzahl=0, neustart_noetig=True, boot_id="b1")
        self.assertTrue(systemupdate.zustand(self.tmp, laeuft=False, boot_id="b1")["neustart_noetig"])
        self.assertFalse(systemupdate.zustand(self.tmp, laeuft=False, boot_id="b2")["neustart_noetig"])  # neu gestartet
        self.schreiben(ergebnis="laeuft", aktion="installieren", installiert=[{}, {}, {}], eingerichtet=1)
        z = systemupdate.zustand(self.tmp, laeuft="installieren", boot_id="b")
        self.assertEqual((z["laeuft"], z["zu_installieren"], z["eingerichtet"]), ("installieren", 3, 1))
        z = systemupdate.zustand(self.tmp, laeuft=False, boot_id="b")  # Dienst weg, kein Ergebnis: unterbrochen
        self.assertEqual(z["ergebnis"], "fehler")
        self.assertIn("unterbrochen", z["meldung"])

    def test_protokoll_nur_das_ende(self):
        with open(os.path.join(self.tmp, "protokoll.txt"), "w", encoding="utf-8") as datei:
            datei.write("".join(f"Zeile {i}\n" for i in range(200)))
        text = systemupdate.protokoll(self.tmp)
        self.assertTrue(text.endswith("Zeile 199\n"))
        self.assertNotIn("Zeile 100\n", text)


class StartoptionenTest(unittest.TestCase):
    """--passwort und --verwaltung-im-netz für Rechner ohne Bildschirm."""

    def setUp(self):
        import starten
        self.starten = starten
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.zentrale = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])

    def eingaben(self, *werte):
        reihe = iter(werte)
        return lambda _frage: next(reihe)

    def test_passwort_festlegen(self):
        with mock.patch("sys.stdout", new=io.StringIO()):
            ok = self.starten.passwort_festlegen(self.zentrale, self.eingaben("geheim12", "geheim12"))
        self.assertTrue(ok)
        self.assertTrue(self.zentrale.konto.eingerichtet)
        admin = self.zentrale.konfig.daten["konten"][0]
        self.assertEqual((admin["benutzername"], admin["rolle"]), ("admin", "admin"))
        self.assertTrue(konto.hash_pruefen("geheim12", admin["passwort"]))

    def test_passwort_verschieden_oder_zu_kurz(self):
        with mock.patch("sys.stdout", new=io.StringIO()):
            ok = self.starten.passwort_festlegen(
                self.zentrale, self.eingaben("geheim12", "geheim22", "kurz", "kurz", "x", "y"))
        self.assertFalse(ok)
        self.assertFalse(self.zentrale.konto.eingerichtet)

    def test_kommandozeile(self):
        with mock.patch.object(self.starten.server, "Zentrale", return_value=self.zentrale), \
                mock.patch.object(self.starten.getpass, "getpass", side_effect=["geheim12", "geheim12"]), \
                mock.patch("sys.stdout", new=io.StringIO()):
            with self.assertRaises(SystemExit) as ende:
                self.starten.main(["--passwort", "--verwaltung-im-netz"])
        self.assertEqual(ende.exception.code, 0)
        self.assertTrue(self.zentrale.konfig.zentrale["verwaltung_im_netz"])
        self.assertTrue(self.zentrale.konto.eingerichtet)


class KontoTest(unittest.TestCase):
    def test_hash(self):
        h = konto.hash_bilden("geheim12")
        self.assertTrue(konto.hash_pruefen("geheim12", h))
        self.assertFalse(konto.hash_pruefen("geheim22", h))
        self.assertFalse(konto.hash_pruefen("x", "kaputt"))

    def test_sperre_nach_fehlversuchen(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        k = konto.Konto(konfig.Konfig(os.path.join(tmp, "z.json")))
        k.passwort_setzen("geheim12")
        for _ in range(konto.SPERRE_VERSUCHE):
            with self.assertRaises(ValueError):
                k.anmelden("falsch", "1.2.3.4")
        with self.assertRaisesRegex(ValueError, "warten"):
            k.anmelden("geheim12", "1.2.3.4")
        self.assertTrue(k.gueltig(k.anmelden("geheim12", "5.6.7.8")))


class KontenTest(unittest.TestCase):
    """Konten der Lehrkräfte: anlegen, Rollen, Startpasswort, Umzug vom Einzelpasswort."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.pfad = os.path.join(self.tmp, "z.json")

    def neu(self):
        return konto.Konto(konfig.Konfig(self.pfad))

    def test_umzug_vom_einzelpasswort(self):
        with open(self.pfad, "w", encoding="utf-8") as d:
            json.dump({"zentrale": {"name": "Schule", "passwort": konto.hash_bilden("altes-pw1")}}, d)
        k = self.neu()
        self.assertTrue(k.eingerichtet)
        self.assertTrue(k.umzug_hinweis)
        with open(self.pfad, encoding="utf-8") as d:
            gespeichert = json.load(d)
        self.assertNotIn("passwort", gespeichert["zentrale"])
        self.assertEqual([(x["benutzername"], x["rolle"]) for x in gespeichert["konten"]], [("admin", "admin")])
        # Anmelden mit „admin“ und dem bisherigen Passwort, bei nur einem Konto auch ohne Namen
        self.assertTrue(k.gueltig(k.anmelden("altes-pw1", "1.1.1.1", "Admin")))
        self.assertTrue(k.gueltig(k.anmelden("altes-pw1", "1.1.1.1")))
        self.assertFalse(k.umzug_hinweis)
        # Zweites Laden zieht nicht noch einmal um
        self.assertEqual(len(self.neu().liste), 1)

    def test_lehrkraft_anlegen_und_startpasswort(self):
        k = self.neu()
        admin = k.einrichten("Herr Wagner", "wagner", "geheim12")
        kid, start = k.anlegen("Frau Müller", "Mueller")
        self.assertRegex(start, r"^[a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4}$")
        with self.assertRaisesRegex(ValueError, "gibt es schon"):
            k.anlegen("Noch eine", "mueller")
        with self.assertRaisesRegex(ValueError, "Benutzername"):
            k.anlegen("X", "Ä b")
        with self.assertRaisesRegex(ValueError, "stimmt nicht"):
            k.anmelden("falsch123", "2.2.2.2", "mueller")
        with self.assertRaisesRegex(ValueError, "stimmt nicht"):
            k.anmelden("falsch123", "2.2.2.2", "gibtsnicht")
        token = k.anmelden(start, "2.2.2.2", "mueller")
        ich = k.gueltig(token)
        self.assertEqual((ich["name"], ich["rolle"], ich["muss_aendern"]), ("Frau Müller", "lehrkraft", True))
        # Eigenes Passwort: altes nicht nötig, solange das Startpasswort gilt; zu kurz geht nicht
        with self.assertRaisesRegex(ValueError, "mindestens"):
            k.eigenes_passwort(kid, "kurz", token=token)
        zweites = k.anmelden(start, "3.3.3.3", "mueller")
        k.eigenes_passwort(kid, "mein-pw-123", token=token)
        self.assertNotIn("muss_aendern", k.konto(kid))
        self.assertTrue(k.gueltig(token))      # diese Sitzung bleibt
        self.assertIsNone(k.gueltig(zweites))  # andere Geräte sind abgemeldet
        with self.assertRaisesRegex(ValueError, "bisherige"):
            k.eigenes_passwort(kid, "noch-ein-pw", altes="falsch")
        k.eigenes_passwort(kid, "noch-ein-pw", altes="mein-pw-123")
        # Zurücksetzen: neues Startpasswort, alle Sitzungen weg
        start2 = k.zuruecksetzen(kid)
        self.assertIsNone(k.gueltig(token))
        self.assertTrue(k.konto(kid)["muss_aendern"])
        self.assertTrue(k.gueltig(k.anmelden(start2, "2.2.2.2", "mueller")))
        self.assertTrue(k.gueltig(k.sitzung_neu(admin)))

    def test_letzter_admin_und_sperren(self):
        k = self.neu()
        admin = k.einrichten("Admin", "admin", "geheim12")
        kid, start = k.anlegen("Frau Müller", "mueller")
        with self.assertRaisesRegex(ValueError, "letzte Admin"):
            k.bearbeiten(admin, durch=kid, rolle="lehrkraft")
        with self.assertRaisesRegex(ValueError, "eigene Konto"):
            k.entfernen(admin, durch=admin)
        with self.assertRaisesRegex(ValueError, "eigene Konto"):
            k.bearbeiten(admin, durch=admin, gesperrt=True)
        token = k.anmelden(start, "4.4.4.4", "mueller")
        k.bearbeiten(kid, durch=admin, gesperrt=True)
        self.assertIsNone(k.gueltig(token))
        with self.assertRaisesRegex(ValueError, "gesperrt"):
            k.anmelden(start, "4.4.4.4", "mueller")
        k.bearbeiten(kid, durch=admin, gesperrt=False, rolle="admin")
        k.bearbeiten(admin, durch=kid, rolle="lehrkraft")  # jetzt gibt es einen anderen Admin
        k.entfernen(admin, durch=kid)
        self.assertEqual([x["benutzername"] for x in k.liste], ["mueller"])
        # Ohne Namen anmelden geht nur, wenn es genau ein Konto gibt
        k.anlegen("Zweite", "zweite")
        with self.assertRaisesRegex(ValueError, "stimmt nicht"):
            k.anmelden(start, "5.5.5.5")

    def test_passwort_setzen_fuer_admin(self):
        k = self.neu()
        self.assertEqual(k.passwort_setzen("geheim12"), "admin")
        self.assertTrue(k.eingerichtet)
        k.anlegen("Frau Müller", "mueller")
        self.assertEqual(k.passwort_setzen("neues-pw-1"), "admin")
        self.assertTrue(k.gueltig(k.anmelden("neues-pw-1", "6.6.6.6", "admin")))
        self.assertEqual(len(k.liste), 2)

    def test_sicherung_bringt_konten_mit(self):
        hier = {"zentrale": {}, "apps": {}, "konten": [{"id": "a1", "benutzername": "admin", "rolle": "admin", "passwort": "h"}]}
        gesichert = [{"id": "b2", "benutzername": "wagner", "rolle": "admin", "passwort": "h2"},
                     {"id": "c3", "benutzername": "mueller", "rolle": "lehrkraft", "passwort": "h3"}]
        neu = sicherung.zentrale_zusammenfuehren(hier, {"zentrale": {}, "apps": {}, "konten": gesichert})
        self.assertEqual(neu["konten"], gesichert)
        # Ältere Sicherung ohne Konten (oder ohne Admin): die von hier bleiben, niemand ist ausgesperrt
        for alt in ({"zentrale": {"passwort": "x"}, "apps": {}},
                    {"zentrale": {}, "apps": {}, "konten": [gesichert[1]]}):
            neu = sicherung.zentrale_zusammenfuehren(hier, alt)
            self.assertEqual(neu["konten"], hier["konten"])
            self.assertNotIn("passwort", neu["zentrale"])
        # Bleiben die Konten von hier, gehen fremde Klassen und Profile an den Admin von hier
        alt = {"zentrale": {}, "apps": {}, "konten": [gesichert[1]],
               "klassen": [{"id": "k1", "name": "5a", "code": "ABCDE", "haupt": "c3", "zugriff": ["c3", "a1"], "apps": []}],
               "profile": [{"id": "p1", "name": "X", "apps": [], "besitzer": "c3"}]}
        neu = sicherung.zentrale_zusammenfuehren(hier, alt)
        self.assertEqual(neu["klassen"][0]["haupt"], "a1")
        self.assertEqual(neu["klassen"][0]["zugriff"], [])
        self.assertIsNone(neu["profile"][0]["besitzer"])


class KlassenTest(unittest.TestCase):
    def test_code_und_bremse(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        k = konfig.Konfig(os.path.join(tmp, "z.json"))
        konten = konto.Konto(k)
        kl = klassen_modul.Klassen(k, konten)
        lehrkraft = konten.konto(konten.einrichten("A", "admin", "geheim12"))
        klasse = kl.anlegen(lehrkraft, "5a")
        with self.assertRaisesRegex(ValueError, "schon"):
            kl.anlegen(lehrkraft, " 5A ")
        self.assertEqual(klassen_modul.code_bereinigen(" ab-c d1 "), "ABCD1")
        self.assertIs(kl.nach_code(klasse["code"].lower(), "1.1.1.1"), klasse)
        for _ in range(klassen_modul.FALSCH_VERSUCHE):
            self.assertIsNone(kl.nach_code("ZZZZZ", "1.1.1.1"))
        with self.assertRaises(PermissionError):
            kl.nach_code(klasse["code"], "1.1.1.1")
        self.assertIs(kl.nach_code(klasse["code"], "2.2.2.2"), klasse)
        # Gespeichert und wieder geladen
        self.assertEqual(konfig.Konfig(os.path.join(tmp, "z.json")).daten["klassen"][0]["code"], klasse["code"])


class KinderTest(unittest.TestCase):
    def test_bremse_je_kind(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        k = konfig.Konfig(os.path.join(tmp, "z.json"))
        konten = konto.Konto(k)
        kl = klassen_modul.Klassen(k, konten)
        kinder = kinder_modul.Kinder(k, kl)
        lehrkraft = konten.konto(konten.einrichten("A", "admin", "geheim12"))
        klasse = kl.anlegen(lehrkraft, "5a")
        mia = kinder.hinzufuegen(lehrkraft, klasse["id"], ["Mia"])[0]
        falsch = "0000" if mia["pin"] != "0000" else "1111"
        # Verschiedene Geräte: Nach fünf falschen Codes ist Mia kurz gesperrt, auch mit richtigem
        for i in range(kinder_modul.KIND_VERSUCHE):
            with self.assertRaises(ValueError):
                kinder.anmelden(klasse["code"], mia["id"], falsch, f"10.0.0.{i}")
        with self.assertRaises(PermissionError):
            kinder.anmelden(klasse["code"], mia["id"], mia["pin"], "10.0.1.1")
        with self.assertRaises(ValueError):
            kinder.hinzufuegen(lehrkraft, klasse["id"], ["x" * 31])
        # Zu viele Kinder
        with self.assertRaisesRegex(ValueError, "höchstens"):
            kinder.hinzufuegen(lehrkraft, klasse["id"], [f"Kind {i}" for i in range(kinder_modul.MAX_KINDER)])


def schluessel_lesen(schluessel, geheim):
    """Prüft einen Einmal-Schlüssel wie die App und gibt den Inhalt zurück."""
    import base64
    import hashlib
    import hmac
    teil, sig = schluessel.split(".")
    erwartet = hmac.new(geheim.encode(), teil.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)), erwartet):
        raise ValueError("Unterschrift falsch")
    return json.loads(base64.urlsafe_b64decode(teil + "=" * (-len(teil) % 4)))


class EinmalschluesselTest(unittest.TestCase):
    """Lehrkräfte und Kinder kommen mit einem Einmal-Schlüssel angemeldet in der NetzWerkstatt an."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.nw = self.z.app("netzwerkstatt")
        self.admin = self.z.konto.konto(self.z.konto.einrichten("Herr Wagner", "wagner", "geheim12"))
        mueller_id = self.z.konto.anlegen("Frau Müller", "mueller")[0]
        self.mueller = self.z.konto.konto(mueller_id)
        self.k5a = self.z.klassen.anlegen(self.mueller, "5a", ["netzwerkstatt"])
        self.k6b = self.z.klassen.anlegen(self.admin, "6b", ["netzwerkstatt"])
        self.k7c = self.z.klassen.anlegen(self.admin, "7c", [])
        # Die laufende NetzWerkstatt kann Einmal-Schlüssel (sonst fragt die Zentrale /api/info)
        self.z.mit_schluessel = lambda app: 8300 if app["id"] == "netzwerkstatt" else None

    def lesen(self, ziel):
        self.assertIn("#zentrale=", ziel)
        return schluessel_lesen(ziel.split("#zentrale=")[1], self.z.schluessel.geheimnis("netzwerkstatt"))

    def test_geheimnis(self):
        g = self.z.schluessel.geheimnis("netzwerkstatt")
        self.assertEqual(len(g), 64)
        self.assertNotEqual(g, self.z.schluessel.geheimnis("andere-app"))
        # bleibt nach einem Neustart gleich, liegt nicht in den Einstellungen (und so nicht in der Sicherung)
        neu = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.assertEqual(neu.schluessel.geheimnis("netzwerkstatt"), g)
        self.assertNotIn(self.z.schluessel.hauptgeheimnis(), dateien.lesen(os.path.join(self.tmp, "z.json")) or "")
        self.assertIn("zentrale-geheimnis", server.SELBST["geschuetzt"])
        # Beim Start bekommt nur die NetzWerkstatt ihr Geheimnis
        self.assertEqual(self.z._app_umgebung(self.nw), {"NETZWERKSTATT_ZENTRALE_SCHLUESSEL": g, "ZENTRALE_SCHLUESSEL": g})
        zs = self.z.app("zeitstrahl-werkstatt")
        self.assertEqual(self.z._app_umgebung(zs)["ZEITSTRAHL_ZENTRALE_SCHLUESSEL"], self.z.schluessel.geheimnis("zeitstrahl-werkstatt"))
        self.assertNotEqual(self.z.schluessel.geheimnis("zeitstrahl-werkstatt"), g)
        self.assertEqual(self.z._app_umgebung(self.z.app("scratch-anleitungen")), {})
        self.assertIn("netzwerkstatt-klassen", self.nw["sicherung"]["pfade"])
        self.assertIn("netzwerkstatt-klassen", self.nw["geschuetzt"])

    def test_lehrkraft(self):
        inhalt = self.lesen(self.z.lehrkraft_ziel("netzwerkstatt", self.mueller, "pi.local"))
        self.assertEqual((inhalt["app"], inhalt["rolle"], inhalt["id"], inhalt["name"]),
                         ("netzwerkstatt", "lehrkraft", self.mueller["id"], "Frau Müller"))
        self.assertEqual([k["name"] for k in inhalt["klassen"]], ["5a"])
        self.assertTrue(0 < inhalt["exp"] - time.time() <= 60)
        inhalt2 = self.lesen(self.z.lehrkraft_ziel("netzwerkstatt", self.mueller, "pi.local"))
        self.assertNotEqual(inhalt["n"], inhalt2["n"])
        ziel = self.z.lehrkraft_ziel("netzwerkstatt", self.admin, "pi.local")
        self.assertTrue(ziel.startswith("http://pi.local:8300/lehrer#zentrale="))
        inhalt = self.lesen(ziel)
        self.assertEqual(inhalt["rolle"], "admin")
        self.assertEqual(sorted(k["name"] for k in inhalt["klassen"]), ["5a", "6b", "7c"])
        # Kann die App das nicht (ältere Fassung), bleibt es beim Admin-Bereich
        self.z.mit_schluessel = lambda app: None
        self.assertNotIn("#zentrale=", self.z.lehrkraft_ziel("netzwerkstatt", self.mueller, "pi.local"))

    def test_kacheln(self):
        # Klasse ohne Kinderliste: Zugang für die Klasse
        ziel = self.z.schueler_ziel("netzwerkstatt", "pi.local", self.k5a["code"], "10.0.0.1")
        inhalt = self.lesen(ziel)
        self.assertEqual((inhalt["rolle"], inhalt["klassen"]), ("klasse", [{"id": self.k5a["id"], "name": "5a"}]))
        self.assertTrue(ziel.startswith("http://pi.local:8300/#zentrale="))
        # App nicht für die Klasse freigegeben, falscher Code: zurück zur Startseite
        self.assertIsNone(self.z.schueler_ziel("netzwerkstatt", "pi.local", self.k7c["code"], "10.0.0.1"))
        self.assertIsNone(self.z.schueler_ziel("netzwerkstatt", "pi.local", "ZZZZZ", "10.0.0.1"))
        # Klasse mit Kinderliste: erst nach der Anmeldung, dann als Kind
        mia = self.z.kinder.hinzufuegen(self.mueller, self.k5a["id"], ["Mia"])[0]
        self.assertIsNone(self.z.schueler_ziel("netzwerkstatt", "pi.local", self.k5a["code"], "10.0.0.1"))
        token = self.z.kinder.anmelden(self.k5a["code"], mia["id"], mia["pin"], "10.0.0.1")
        inhalt = self.lesen(self.z.schueler_ziel("netzwerkstatt", "pi.local", "", "10.0.0.1", token))
        self.assertEqual((inhalt["rolle"], inhalt["id"], inhalt["name"]), ("kind", mia["id"], "Mia"))

    def test_namensliste(self):
        # Die Zeitstrahl-Werkstatt bekommt im Schlüssel eines Kindes die Namensliste der Klasse
        k = self.z.klassen.anlegen(self.mueller, "5b", ["netzwerkstatt", "zeitstrahl-werkstatt"])
        ben, mia = self.z.kinder.hinzufuegen(self.mueller, k["id"], ["Ben", "Mia"])
        token = self.z.kinder.anmelden(k["code"], mia["id"], mia["pin"], "10.0.0.1")
        self.z.mit_schluessel = lambda app: 8400
        ziel = self.z.schueler_ziel("zeitstrahl-werkstatt", "pi.local", "", "10.0.0.1", token)
        self.assertTrue(ziel.startswith("http://pi.local:8400/zentrale.html#zentrale="))
        inhalt = schluessel_lesen(ziel.split("#zentrale=")[1], self.z.schluessel.geheimnis("zeitstrahl-werkstatt"))
        self.assertEqual((inhalt["app"], inhalt["rolle"], inhalt["name"]), ("zeitstrahl-werkstatt", "kind", "Mia"))
        self.assertEqual(inhalt["kinder"], [{"id": ben["id"], "name": "Ben"}, {"id": mia["id"], "name": "Mia"}])
        # Die NetzWerkstatt braucht die Liste nicht
        inhalt = self.lesen(self.z.schueler_ziel("netzwerkstatt", "pi.local", "", "10.0.0.1", token))
        self.assertNotIn("kinder", inhalt)
        # Lehrkraft-Ansicht der Werkstatt
        ziel = self.z.lehrkraft_ziel("zeitstrahl-werkstatt", self.mueller, "pi.local")
        self.assertTrue(ziel.startswith("http://pi.local:8400/zentrale.html#zentrale="))

    def test_wettbewerb_lehrkraft_mit_konto_kinder_ohne_schluessel(self):
        # Im Coding-Wettbewerb melden sich die Teams selbst an: Die Kachel führt ohne Schlüssel
        # auf die Startseite, Lehrkräfte kommen mit ihrem Konto in die Verwaltung.
        k = self.z.klassen.anlegen(self.mueller, "5c", ["challenge-plattform"])
        self.z.mit_schluessel = lambda app: 8200
        self.z.adresse = lambda app, host, art="schueler": f"http://{host}:8200/"
        self.assertEqual(self.z.schueler_ziel("challenge-plattform", "pi.local", k["code"], "10.0.0.1"),
                         "http://pi.local:8200/")
        ziel = self.z.lehrkraft_ziel("challenge-plattform", self.mueller, "pi.local")
        self.assertTrue(ziel.startswith("http://pi.local:8200/zentrale#zentrale="))
        inhalt = schluessel_lesen(ziel.split("#zentrale=")[1], self.z.schluessel.geheimnis("challenge-plattform"))
        self.assertEqual((inhalt["app"], inhalt["rolle"]), ("challenge-plattform", "lehrkraft"))
        # „Alle abmelden“ geht nicht an den Wettbewerb
        gesendet = []
        self.z.schluessel.abmelden = lambda app, port, klassen: gesendet.append(app["id"])
        self.z.apps_abmelden(k["id"])
        self.assertNotIn("challenge-plattform", gesendet)

    def test_weiterleitung(self):
        port = freier_port()
        httpd = server.erstellen(self.z, port, "127.0.0.1")
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

        class Halt(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        oeffner = urllib.request.build_opener(Halt, urllib.request.ProxyHandler({}))

        def ort(pfad):
            try:
                oeffner.open(f"http://127.0.0.1:{port}{pfad}")
            except urllib.error.HTTPError as fehler:
                return fehler.code, fehler.headers.get("Location"), fehler.headers.get("Cache-Control")
        # Ohne Anmeldung in der Verwaltung: zur Anmeldung
        self.assertEqual(ort("/lehrkraft/netzwerkstatt")[:2], (303, "/verwaltung"))
        status, ziel, cache = ort(f"/start/netzwerkstatt?klasse={self.k5a['code']}")
        self.assertEqual((status, cache), (303, "no-store"))
        self.assertEqual(self.lesen(ziel)["rolle"], "klasse")
        self.assertEqual(ort("/start/netzwerkstatt?klasse=ZZZZZ")[:2], (303, "/"))
        self.assertEqual(ort("/start/gibt-es-nicht")[0], 404)

    def test_kachel_adresse(self):
        # Die Kachel führt über /start/<app>, wenn die App läuft und Schlüssel annimmt
        self.z.zustand = lambda app, ordner: {"zustand": "läuft"}
        self.z.ordner = lambda app: self.tmp
        start = self.z.startseite("pi.local", self.k5a["code"], "10.0.0.1")
        kachel = next(a for a in start["apps"] if a["id"] == "netzwerkstatt")
        self.assertEqual(kachel["url"], f"/start/netzwerkstatt?klasse={self.k5a['code']}")
        self.z.mit_schluessel = lambda app: None
        start = self.z.startseite("pi.local", self.k5a["code"], "10.0.0.1")
        kachel = next(a for a in start["apps"] if a["id"] == "netzwerkstatt")
        self.assertTrue(kachel["url"].startswith("http://pi.local:"))

    def test_alle_abmelden(self):
        gesendet = []
        self.z.schluessel.abmelden = lambda app, port, klassen: gesendet.append((app["id"], port, klassen))
        self.z.apps_abmelden(self.k5a["id"])
        self.assertEqual(gesendet, [("netzwerkstatt", 8300, [{"id": self.k5a["id"], "name": "5a"}])])

    def test_faehig(self):
        import http.server as hs

        class Info(hs.BaseHTTPRequestHandler):
            antwort = {}

            def do_GET(self):
                daten = json.dumps(Info.antwort).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(daten)))
                self.end_headers()
                self.wfile.write(daten)

            def log_message(self, *a):
                pass

        port = freier_port()
        httpd = hs.HTTPServer(("127.0.0.1", port), Info)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        s = self.z.schluessel
        Info.antwort = {"app": "NetzWerkstatt", "version": "v0.11.0"}
        self.assertFalse(s.faehig(self.nw, port))
        Info.antwort = {"app": "NetzWerkstatt", "zentrale": 1, "zentraleAktiv": True}
        self.assertFalse(s.faehig(self.nw, port))  # Antwort gilt noch eine Weile
        s.vergessen("netzwerkstatt")
        self.assertTrue(s.faehig(self.nw, port))
        s.vergessen("netzwerkstatt")
        Info.antwort = {"app": "NetzWerkstatt", "zentrale": 1, "zentraleAktiv": False}  # ohne Geheimnis gestartet
        self.assertFalse(s.faehig(self.nw, port))
        self.assertFalse(s.faehig(self.z.app("zeitstrahl-werkstatt"), port))


class FreigabeTest(unittest.TestCase):
    """Selbst ergänzte Apps nennen ihre Anmeldung selbst, ein Admin erlaubt sie."""

    INFO = {"app": "vokabeln", "zentrale": 1, "zentraleAktiv": False,
            "anmeldung": {"lehrkraft": "/lehrkraft", "schueler": "/start", "namensliste": False}}

    def test_angaben_pruefen(self):
        self.assertEqual(freigabe.angaben(self.INFO),
                         {"app": "vokabeln", "lehrkraft": "/lehrkraft", "schueler": "/start", "namensliste": False})

        def mit(**anmeldung):
            return freigabe.angaben(dict(self.INFO, anmeldung=anmeldung))

        for pfad in ("lehrkraft", "//fremd.example/", "/\\fremd", "http://fremd.example/", "/a#b", "/a b", "/a\n", 5, "/" + "x" * 300):
            self.assertIsNone(mit(lehrkraft=pfad), pfad)
        for info in ({}, [], None, dict(self.INFO, zentrale=0), dict(self.INFO, app="<b>"), dict(self.INFO, app=None),
                     dict(self.INFO, anmeldung={}), {"app": "NetzWerkstatt", "zentrale": 1, "zentraleAktiv": True}):
            self.assertIsNone(freigabe.angaben(info), info)
        # Die Namensliste gibt es nur mit Kindern, und nur bei einem echten „true“
        self.assertFalse(mit(lehrkraft="/l", namensliste=True)["namensliste"])
        self.assertFalse(mit(schueler="/", namensliste="false")["namensliste"])
        self.assertTrue(mit(schueler="/", namensliste=True)["namensliste"])

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.admin = self.z.konto.konto(self.z.konto.einrichten("Herr Wagner", "wagner", "geheim12"))
        self.id = self.z.konfig.eigene_app_speichern({"name": "Vokabeln", "art": "server", "repo": "Beispiel/vokabeln",
                                                      "befehl": "x", "port": 8700})
        self.k5a = self.z.klassen.anlegen(self.admin, "5a", [self.id])
        self.info = copy.deepcopy(self.INFO)
        # Die App „läuft“ und antwortet mit self.info
        self.z.zustand = lambda app, ordner: {"zustand": "läuft" if app["id"] == self.id else "fehlt"}
        self.z.ordner = lambda app: self.tmp
        self.z.schluessel.info = lambda app, port, warten=True: self.info if app["id"] == self.id else {}

    def stand(self):
        return self.z.anmeldung_stand(self.z.app(self.id), "läuft")

    def erlauben(self):
        self.z.anmeldung_setzen(self.id, {"erlauben": True, "umfang": freigabe.umfang(freigabe.angaben(self.info))})
        self.info["zentraleAktiv"] = True

    def lesen(self, ziel):
        return schluessel_lesen(ziel.split("#zentrale=")[1], self.z.schluessel.geheimnis(self.id))

    def test_ohne_erlaubnis_nichts(self):
        self.info["zentraleAktiv"] = True  # auch wenn die App das behauptet
        app = self.z.app(self.id)
        self.assertEqual(self.z._app_umgebung(app), {})
        self.assertIsNone(self.z.mit_schluessel(app))
        self.assertNotIn("#", self.z.lehrkraft_ziel(self.id, self.admin, "pi.local"))
        self.assertNotIn("#", self.z.schueler_ziel(self.id, "pi.local", self.k5a["code"], "10.0.0.1"))
        self.assertEqual((self.stand()["erlaubt"], self.stand()["wunsch"]["schueler"]), (None, True))

    def test_erlauben_und_zuruecknehmen(self):
        # Nur genau das, was im Dialog stand
        with self.assertRaises(ValueError):
            self.z.anmeldung_setzen(self.id, {"erlauben": True, "umfang": {"lehrkraft": True, "schueler": False, "namensliste": False}})
        self.assertIsNone(self.stand()["erlaubt"])
        self.erlauben()
        self.assertEqual(self.z._app_umgebung(self.z.app(self.id)), {"ZENTRALE_SCHLUESSEL": self.z.schluessel.geheimnis(self.id)})
        ziel = self.z.lehrkraft_ziel(self.id, self.admin, "pi.local")
        self.assertTrue(ziel.startswith("http://pi.local:8700/lehrkraft#zentrale="), ziel)
        self.assertEqual((self.lesen(ziel)["app"], self.lesen(ziel)["rolle"]), ("vokabeln", "admin"))
        ziel = self.z.schueler_ziel(self.id, "pi.local", self.k5a["code"], "10.0.0.1")
        self.assertTrue(ziel.startswith("http://pi.local:8700/start#zentrale="), ziel)
        self.assertEqual(self.lesen(ziel)["rolle"], "klasse")
        self.z.anmeldung_setzen(self.id, {"erlauben": False})
        self.assertEqual(self.z._app_umgebung(self.z.app(self.id)), {})
        self.assertNotIn("#", self.z.lehrkraft_ziel(self.id, self.admin, "pi.local"))

    def test_will_mehr(self):
        """Verlangt die App später die Namensliste, bekommt sie sie erst nach neuer Erlaubnis."""
        self.erlauben()
        mia = self.z.kinder.hinzufuegen(self.admin, self.k5a["id"], ["Mia"])[0]
        token = self.z.kinder.anmelden(self.k5a["code"], mia["id"], mia["pin"], "10.0.0.1")
        self.info["anmeldung"].update(namensliste=True, schueler="/neu")
        self.assertTrue(self.stand()["will_mehr"])
        ziel = self.z.schueler_ziel(self.id, "pi.local", "", "10.0.0.1", token)
        self.assertIn("/neu#", ziel)  # eine andere Adresse ist kein größerer Umfang
        self.assertEqual(self.lesen(ziel)["name"], "Mia")
        self.assertNotIn("kinder", self.lesen(ziel))
        self.erlauben()
        self.assertFalse(self.stand()["will_mehr"])
        self.assertEqual(self.lesen(self.z.schueler_ziel(self.id, "pi.local", "", "10.0.0.1", token))["kinder"],
                         [{"id": mia["id"], "name": "Mia"}])

    def test_nur_lehrkraefte(self):
        self.info["anmeldung"] = {"lehrkraft": "/lehrkraft"}
        self.erlauben()
        self.assertIn("#zentrale=", self.z.lehrkraft_ziel(self.id, self.admin, "pi.local"))
        self.info["anmeldung"]["schueler"] = "/start"
        self.assertNotIn("#", self.z.schueler_ziel(self.id, "pi.local", self.k5a["code"], "10.0.0.1"))

    def test_gilt_nur_fuer_dieses_repository(self):
        self.erlauben()
        eintrag = dict(self.z.app(self.id)["eintrag"], name="Vokabeln neu")
        self.z.konfig.eigene_app_speichern(eintrag)
        self.assertIsNotNone(self.stand()["erlaubt"])
        self.z.konfig.eigene_app_speichern(dict(eintrag, repo="fremd/anderes"))
        self.assertIsNone(self.stand()["erlaubt"])
        self.assertEqual(self.z._app_umgebung(self.z.app(self.id)), {})

    def test_eingebaute_apps_nicht(self):
        with self.assertRaises(ValueError):
            self.z.anmeldung_setzen("netzwerkstatt", {"erlauben": True})
        quiz = self.z.konfig.eigene_app_speichern({"name": "Quiz", "art": "server", "repo": "Obi-Wahn/klassenquiz",
                                                   "befehl": "x", "port": 8800})
        self.assertIsNone(self.z.anmeldung_stand(self.z.app(quiz), "läuft"))
        with self.assertRaises(ValueError):
            self.z.anmeldung_setzen(quiz, {"erlauben": False})


class ServerTest(unittest.TestCase):
    """Startet die Zentrale wirklich, mit einer kleinen eigenen Server-App."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.zentrale = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.zentrale.prozesse = server.Prozesse(os.path.join(self.tmp, "logs"))
        self.zentrale._system = {"verfuegbar": False, "geraet": "Rechner", "systemupdate": False}  # sudo hier nicht fragen
        self.port = freier_port()
        self.zentrale.port = self.port
        self.httpd = server.erstellen(self.zentrale, self.port, "127.0.0.1")
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.shutdown)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.zentrale.prozesse.alle_stoppen)
        self.oeffner = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(),
                                                   urllib.request.ProxyHandler({}))

    def anfrage(self, pfad, daten=None, kopf=True):
        url = f"http://127.0.0.1:{self.port}{pfad}"
        if daten is None:
            req = urllib.request.Request(url)
        else:
            req = urllib.request.Request(url, data=json.dumps(daten).encode(),
                                         headers={"Content-Type": "application/json", **({"X-Zentrale": "1"} if kopf else {})})
        try:
            with self.oeffner.open(req) as antwort:
                return antwort.status, antwort.read()
        except urllib.error.HTTPError as fehler:
            return fehler.code, fehler.read()

    def konto_oeffner(self):
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(), urllib.request.ProxyHandler({}))

    def test_beispiel_app_mit_anmeldung(self):
        """Die Beispiel-App aus docs/ wirklich starten, erlauben und mit Einmal-Schlüssel öffnen."""
        z = self.zentrale
        z.prozesse.umgebung_fuer = z._app_umgebung  # setUp hat „prozesse“ ersetzt
        self.anfrage("/api/einrichten", {"name": "Herr Wagner", "benutzername": "wagner", "passwort": "geheim12"})
        app_port = freier_port()
        app_id = json.loads(self.anfrage("/api/eigene-apps", {
            "art": "server", "name": "Beispiel", "ordner": os.path.join(BASIS, "docs", "beispiel-app"),
            "port": app_port, "befehl": "python server.py"})[1])["id"]
        self.assertEqual(self.anfrage(f"/api/apps/{app_id}/starten", {})[0], 200)

        def karte(bedingung):
            ende = time.time() + 10
            while time.time() < ende:
                apps = json.loads(self.anfrage("/api/verwaltung")[1])["apps"]
                app = next(a for a in apps if a["id"] == app_id)
                if bedingung(app):
                    return app
                time.sleep(0.1)
            self.fail(f"Karte nicht wie erwartet: {app}")

        app = karte(lambda a: a.get("anmeldung"))
        self.assertIsNone(app["anmeldung"]["erlaubt"])
        self.assertEqual(self.anfrage(f"/api/apps/{app_id}/anmeldung", {"erlauben": True, "umfang": app["anmeldung"]["wunsch"]})[0], 200)
        app = karte(lambda a: a["url_admin"] == f"/lehrkraft/{app_id}")
        self.assertFalse(app["anmeldung"]["neustart"])

        def app_anfrage(pfad, daten=None, cookie=""):
            req = urllib.request.Request(f"http://127.0.0.1:{app_port}{pfad}", data=json.dumps(daten).encode() if daten else None,
                                         headers={"Content-Type": "application/json", "Cookie": cookie})
            try:
                with self.oeffner.open(req) as antwort:
                    return antwort.status, antwort.read().decode(), (antwort.headers.get("Set-Cookie") or "").split(";")[0]
            except urllib.error.HTTPError as fehler:
                return fehler.code, fehler.read().decode(), ""

        konto = z.konto.konto(json.loads(self.anfrage("/api/konten")[1])["konten"][0]["id"])
        klasse = z.klassen.anlegen(konto, "5a", [app_id])
        key = z.lehrkraft_ziel(app_id, konto, "127.0.0.1").split("#zentrale=")[1]
        status, _, cookie = app_anfrage("/api/zentrale/anmelden", {"key": key})
        self.assertEqual(status, 200)
        self.assertIn("Hallo Herr Wagner! Deine Klassen: 5a", app_anfrage("/lehrkraft", cookie=cookie)[1])
        # Gilt nur einmal, verfälscht gar nicht, und ohne Schlüssel bleibt das Passwort
        self.assertEqual(app_anfrage("/api/zentrale/anmelden", {"key": key})[0], 403)
        key = z.lehrkraft_ziel(app_id, konto, "127.0.0.1").split("#zentrale=")[1]
        self.assertEqual(app_anfrage("/api/zentrale/anmelden", {"key": "A" + key})[0], 403)
        self.assertEqual(app_anfrage("/api/zentrale/anmelden", {"key": "a.ü"})[0], 403)
        self.assertIn('type="password"', app_anfrage("/lehrkraft")[1])
        # Kind anmelden, „Alle abmelden“ in der Zentrale beendet seine Sitzung
        mia = z.kinder.hinzufuegen(konto, klasse["id"], ["Mia"])[0]
        token = z.kinder.anmelden(klasse["code"], mia["id"], mia["pin"], "10.0.0.1")
        key = z.schueler_ziel(app_id, "127.0.0.1", "", "10.0.0.1", token).split("#zentrale=")[1]
        cookie = app_anfrage("/api/zentrale/anmelden", {"key": key})[2]
        self.assertIn("Hallo Mia aus der 5a!", app_anfrage("/", cookie=cookie)[1])
        self.assertNotIn("Deine Klassen", app_anfrage("/lehrkraft", cookie=cookie)[1])
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/kinder-abmelden", {})[0], 200)
        ende = time.time() + 5
        while "Mia" in app_anfrage("/", cookie=cookie)[1] and time.time() < ende:
            time.sleep(0.05)
        self.assertNotIn("Mia", app_anfrage("/", cookie=cookie)[1])
        # Zurücknehmen: Die App läuft weiter, aber ohne Zentrale
        self.assertEqual(self.anfrage(f"/api/apps/{app_id}/anmeldung", {"erlauben": False})[0], 200)
        app = karte(lambda a: a["zustand"]["zustand"] == "läuft" and (a.get("anmeldung") or {}).get("wunsch"))
        self.assertIsNone(app["anmeldung"]["erlaubt"])
        self.assertIs(json.loads(app_anfrage("/api/info")[1])["zentraleAktiv"], False)

        # Lehrkräfte dürfen nichts erlauben
        self.assertIsNotNone(server.darf({"rolle": "lehrkraft"}, "POST", f"/api/apps/{app_id}/anmeldung"))

    def test_konten_und_rechte(self):
        self.assertEqual(self.anfrage("/api/einrichten", {"name": "Herr Wagner", "benutzername": "wagner",
                                                          "passwort": "geheim12"})[0], 200)
        status, inhalt = self.anfrage("/api/konten", {"name": "Frau Müller", "benutzername": "mueller"})
        self.assertEqual(status, 200, inhalt)
        start = json.loads(inhalt)["startpasswort"]
        konten = json.loads(self.anfrage("/api/konten")[1])["konten"]
        self.assertEqual([k["benutzername"] for k in konten], ["wagner", "mueller"])
        self.assertNotIn("passwort", konten[0])
        ordner = os.path.join(self.tmp, "seite")
        os.makedirs(ordner)
        app_id = json.loads(self.anfrage("/api/eigene-apps", {
            "art": "server", "name": "Mini", "ordner": ordner, "port": freier_port(), "befehl": "python -V"})[1])["id"]

        # Die Lehrkraft meldet sich in einem zweiten Browser an
        admin_oeffner, self.oeffner = self.oeffner, self.konto_oeffner()
        self.assertEqual(self.anfrage("/api/anmelden", {"benutzername": "mueller", "passwort": "falsch123"})[0], 400)
        self.assertEqual(self.anfrage("/api/anmelden", {"benutzername": "Mueller", "passwort": start})[0], 200)
        # Erst ein eigenes Passwort
        self.assertIn(b"Eigenes Passwort", self.anfrage("/verwaltung")[1])
        self.assertEqual(self.anfrage("/api/verwaltung")[0], 403)
        self.assertEqual(self.anfrage("/api/ich/passwort", {"neues": "mein-pw-123"})[0], 200)
        self.assertIn(b"verwaltung.js", self.anfrage("/verwaltung")[1])
        uebersicht = json.loads(self.anfrage("/api/verwaltung")[1])
        self.assertEqual(uebersicht["ich"]["rolle"], "lehrkraft")
        self.assertFalse(uebersicht["system"]["verfuegbar"])
        # Erlaubt: starten, Profil anwenden, alle zeigen, eigener Name
        self.assertEqual(self.anfrage(f"/api/apps/{app_id}/starten", {})[0], 200)
        self.assertEqual(self.anfrage("/api/alle-zeigen", {})[0], 200)
        self.assertEqual(self.anfrage("/api/ich", {"name": "Anna Müller"})[0], 200)
        # Nur Admin
        for pfad, daten in (("/api/konten", {"name": "X", "benutzername": "xx"}),
                            (f"/api/apps/{app_id}/stoppen", {}), (f"/api/apps/{app_id}/einstellungen", {"sichtbar": False}),
                            ("/api/zentrale", {"name": "Neu"}), ("/api/eigene-apps", {}),
                            ("/api/alle-stoppen", {}), ("/api/beenden", {}), ("/api/system/neustarten", {}),
                            ("/api/wlan/verbinden", {}), ("/api/wlan/entfernen", {}),
                            ("/api/zentrale-aktualisieren", {}), ("/api/sicherung/wiederherstellen", {})):
            with self.subTest(pfad=pfad):
                self.assertEqual(self.anfrage(pfad, daten)[0], 403)
        for pfad in ("/api/konten", "/api/sicherung/teile", "/api/systemupdate", "/api/wlan", "/api/wlan/suchen",
                     f"/api/apps/{app_id}/protokoll"):
            with self.subTest(pfad=pfad):
                self.assertEqual(self.anfrage(pfad)[0], 403)
        self.assertEqual(self.zentrale.konfig.zentrale["name"], "Unsere Schul-Apps")

        # Der Admin sperrt das Konto: Die Lehrkraft ist sofort draußen
        lehrkraft_oeffner, self.oeffner = self.oeffner, admin_oeffner
        kid = next(k["id"] for k in konten if k["benutzername"] == "mueller")
        self.assertEqual(self.anfrage(f"/api/konten/{kid}/bearbeiten", {"gesperrt": True})[0], 200)
        self.oeffner = lehrkraft_oeffner
        self.assertEqual(self.anfrage("/api/verwaltung")[0], 401)
        self.assertEqual(self.anfrage("/api/anmelden", {"benutzername": "mueller", "passwort": "mein-pw-123"})[0], 400)

    def test_app_passwort_fuer_lehrkraefte(self):
        z = self.zentrale
        z.konto.einrichten("Admin", "admin", "geheim12")
        kid, start = z.konto.anlegen("Frau Müller", "mueller")
        z.konto.eigenes_passwort(kid, "mein-pw-123")
        self.assertEqual(self.anfrage("/api/anmelden", {"benutzername": "mueller", "passwort": "mein-pw-123"})[0], 200)
        app = next(a for a in z.konfig.alle_apps() if a.get("passwort_datei"))
        self.assertEqual(self.anfrage(f"/api/apps/{app['id']}/passwort")[0], 403)
        karte = next(a for a in json.loads(self.anfrage("/api/verwaltung")[1])["apps"] if a["id"] == app["id"])
        self.assertFalse(karte["hat_passwort"])
        z.konfig.app_setzen(app["id"], passwort_fuer_lehrkraefte=True)
        # Jetzt darf sie fragen (die App ist hier nicht installiert, daher „kein Passwort“ statt „verboten“)
        self.assertEqual(self.anfrage(f"/api/apps/{app['id']}/passwort")[0], 404)

    def test_klassen_und_startseite(self):
        z = self.zentrale
        admin = z.konto.einrichten("Admin", "admin", "geheim12")
        mueller, _ = z.konto.anlegen("Frau Müller", "mueller")
        z.konto.eigenes_passwort(mueller, "mueller-pw1")
        becker, _ = z.konto.anlegen("Herr Becker", "becker")
        z.konto.eigenes_passwort(becker, "becker-pw1")
        ordner = os.path.join(self.tmp, "seite")
        os.makedirs(ordner)
        with open(os.path.join(ordner, "index.html"), "w") as d:
            d.write("Hallo")
        ids = []
        for name in ("Eins", "Zwei"):
            ids.append(z.eigene_app_speichern({"art": "ordner", "name": name, "ordner": ordner, "startdatei": "index.html"}))
        # Ohne Klassen: Startseite wie früher
        start = json.loads(self.anfrage("/api/startseite")[1])
        self.assertFalse(start["klassen"])
        self.assertTrue(set(ids) <= {a["id"] for a in start["apps"]})

        # Frau Müller legt eine Klasse an
        self.oeffner = self.konto_oeffner()
        self.assertEqual(self.anfrage("/api/anmelden", {"benutzername": "mueller", "passwort": "mueller-pw1"})[0], 200)
        status, inhalt = self.anfrage("/api/klassen", {"name": "7b Informatik"})
        self.assertEqual(status, 200, inhalt)
        klasse = json.loads(inhalt)
        self.assertRegex(klasse["code"], r"^[A-Z2-9]{5}$")
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/apps", {"apps": [ids[0]]})[0], 200)
        # Ein Profil für sich, auf die Klasse angewendet
        pid = json.loads(self.anfrage("/api/profile", {"name": "Nur Zwei", "apps": [ids[1]]})[1])["id"]
        self.assertEqual(self.anfrage(f"/api/profile/{pid}/anwenden", {})[0], 403)  # ohne Klasse nicht
        self.assertEqual(self.anfrage(f"/api/profile/{pid}/anwenden", {"klasse": klasse["id"]})[0], 200)
        uebersicht = json.loads(self.anfrage("/api/verwaltung")[1])
        self.assertEqual([k["name"] for k in uebersicht["klassen"]], ["7b Informatik"])
        self.assertEqual(uebersicht["klassen"][0]["profil_aktiv"], pid)
        self.assertEqual([p["id"] for p in uebersicht["profile"]["liste"]], [pid])

        # Schülerseite: ohne Code nichts, mit Code genau die Apps der Klasse
        start = json.loads(self.anfrage("/api/startseite")[1])
        self.assertTrue(start["klassen"])
        self.assertEqual(start["apps"], [])
        code = klasse["code"]
        start = json.loads(self.anfrage(f"/api/startseite?klasse={code[:2].lower()}-{code[2:]}")[1])
        self.assertEqual(start["klasse"]["name"], "7b Informatik")
        self.assertEqual([a["id"] for a in start["apps"]], [ids[1]])
        self.assertTrue(json.loads(self.anfrage("/api/startseite?klasse=XXXXX")[1])["code_falsch"])

        # Herr Becker sieht die Klasse nicht und darf sie nicht ändern, bis er Zugriff bekommt
        self.oeffner = self.konto_oeffner()
        self.assertEqual(self.anfrage("/api/anmelden", {"benutzername": "becker", "passwort": "becker-pw1"})[0], 200)
        self.assertEqual(json.loads(self.anfrage("/api/verwaltung")[1])["klassen"], [])
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/apps", {"apps": []})[0], 403)
        self.assertEqual(self.anfrage(f"/api/profile/{pid}/anwenden", {"klasse": klasse["id"]})[0], 403)
        z.klassen.lehrkraefte_setzen(z.konto.konto(mueller), klasse["id"], zugriff=[becker])
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/apps", {"apps": ids})[0], 200)
        # Zugriff heißt mitpflegen, aber nicht verwalten oder löschen
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/lehrkraefte", {"zugriff": []})[0], 403)
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/entfernen", {})[0], 403)
        neuer = json.loads(self.anfrage(f"/api/klassen/{klasse['id']}/code", {})[1])["code"]
        self.assertNotEqual(neuer, code)
        self.assertTrue(json.loads(self.anfrage(f"/api/startseite?klasse={code}")[1])["code_falsch"])

        # Konto gelöscht: Der Admin übernimmt die Klasse, die Profile des Kontos sind weg
        z.konto.entfernen(mueller, admin)
        z.klassen.konto_entfernt(mueller, admin)
        self.assertEqual(z.klassen.klasse(klasse["id"])["haupt"], admin)
        self.assertEqual(z.klassen.klasse(klasse["id"])["zugriff"], [becker])
        self.assertEqual(z.konfig.profile, [])

    def test_kinder_anmeldung(self):
        z = self.zentrale
        z.konto.einrichten("Admin", "admin", "geheim12")
        mueller, _ = z.konto.anlegen("Frau Müller", "mueller")
        z.konto.eigenes_passwort(mueller, "mueller-pw1")
        ordner = os.path.join(self.tmp, "seite")
        os.makedirs(ordner)
        with open(os.path.join(ordner, "index.html"), "w") as d:
            d.write("Hallo")
        app_id = z.eigene_app_speichern({"art": "ordner", "name": "Eins", "ordner": ordner, "startdatei": "index.html"})
        lehrkraft = self.konto_oeffner()
        self.oeffner = lehrkraft
        self.anfrage("/api/anmelden", {"benutzername": "mueller", "passwort": "mueller-pw1"})
        klasse = json.loads(self.anfrage("/api/klassen", {"name": "5a"})[1])
        # Kinder eintragen: Karten mit Code kommen genau einmal zurück
        status, inhalt = self.anfrage(f"/api/klassen/{klasse['id']}/kinder", {"namen": "Mia\n  Ben \n\n"})
        self.assertEqual(status, 200, inhalt)
        karten = json.loads(inhalt)["karten"]
        self.assertEqual([k["name"] for k in karten], ["Mia", "Ben"])
        self.assertTrue(all(re.fullmatch(r"\d{4}", k["pin"]) for k in karten))
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/kinder", {"namen": ["mia"]})[0], 400)
        gespeichert = json.dumps(z.konfig.daten["klassen"])
        self.assertNotIn(karten[0]["karte"], gespeichert)
        self.assertNotIn(f'"{karten[0]["pin"]}"', gespeichert)
        liste = json.loads(self.anfrage("/api/verwaltung")[1])["klassen"][0]["kinder"]
        self.assertEqual([k["name"] for k in liste], ["Ben", "Mia"])
        self.assertNotIn("code", liste[0])
        mia, ben = karten

        # Kind: Klassencode zeigt Namen statt Apps
        self.oeffner = self.konto_oeffner()
        start = json.loads(self.anfrage(f"/api/startseite?klasse={klasse['code']}")[1])
        self.assertTrue(start["anmeldung"])
        self.assertEqual([k["name"] for k in start["kinder"]], ["Ben", "Mia"])
        self.assertEqual(start["apps"], [])
        falsch = "0000" if mia["pin"] != "0000" else "1111"
        status, inhalt = self.anfrage("/api/schueler/anmelden", {"klasse": klasse["code"], "kind": mia["id"], "code": falsch})
        self.assertEqual(status, 400)
        self.assertIn("Code", json.loads(inhalt)["fehler"])
        self.assertEqual(self.anfrage("/api/schueler/anmelden", {"klasse": klasse["code"], "kind": mia["id"], "code": mia["pin"]})[0], 200)
        # Angemeldet: Apps der Klasse, auch ohne Code (das Gerät hat ihn vergessen)
        for pfad in (f"/api/startseite?klasse={klasse['code']}", "/api/startseite"):
            start = json.loads(self.anfrage(pfad)[1])
            self.assertEqual(start["kind"], {"name": "Mia"})
            self.assertEqual([a["id"] for a in start["apps"]], [app_id])
        # Kinder-Sitzung gilt nie für die Verwaltung
        self.assertEqual(self.anfrage("/api/verwaltung")[0], 401)
        self.assertEqual(self.anfrage("/api/schueler/abmelden", {})[0], 200)
        self.assertIn("kinder", json.loads(self.anfrage(f"/api/startseite?klasse={klasse['code']}")[1]))

        # Anmeldekarte scannen
        status, inhalt = self.anfrage("/api/schueler/karte", {"karte": ben["karte"]})
        self.assertEqual(status, 200, inhalt)
        self.assertEqual(json.loads(inhalt)["klasse"], klasse["code"])
        self.assertEqual(json.loads(self.anfrage("/api/startseite")[1])["kind"], {"name": "Ben"})
        self.assertEqual(self.anfrage("/api/schueler/karte", {"karte": "gibt-es-nicht"})[0], 400)
        kind_geraet = self.oeffner

        # Lehrkraft: Ben ist angemeldet; neue Karte meldet ihn ab, die alte gilt nicht mehr
        self.oeffner = lehrkraft
        liste = json.loads(self.anfrage("/api/verwaltung")[1])["klassen"][0]["kinder"]
        self.assertEqual({k["name"]: k["angemeldet"] for k in liste}, {"Ben": True, "Mia": False})
        neu = json.loads(self.anfrage(f"/api/klassen/{klasse['id']}/kinder/{ben['id']}/code", {})[1])["karten"][0]
        self.assertNotEqual(neu["karte"], ben["karte"])
        self.oeffner = kind_geraet
        self.assertNotIn("kind", json.loads(self.anfrage("/api/startseite")[1]))
        self.assertEqual(self.anfrage("/api/schueler/karte", {"karte": ben["karte"]})[0], 400)
        self.assertEqual(self.anfrage("/api/schueler/karte", {"karte": neu["karte"]})[0], 200)
        # Alle abmelden, Kind entfernen
        self.oeffner = lehrkraft
        self.assertEqual(json.loads(self.anfrage(f"/api/klassen/{klasse['id']}/kinder-abmelden", {})[1])["abgemeldet"], 1)
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/kinder/{mia['id']}/entfernen", {})[0], 200)
        self.assertEqual(len(json.loads(self.anfrage(f"/api/klassen/{klasse['id']}/kinder-codes", {})[1])["karten"]), 1)
        # Andere Lehrkräfte ohne Zugriff kommen nicht an die Kinder
        becker, _ = z.konto.anlegen("Herr Becker", "becker")
        z.konto.eigenes_passwort(becker, "becker-pw1")
        self.oeffner = self.konto_oeffner()
        self.anfrage("/api/anmelden", {"benutzername": "becker", "passwort": "becker-pw1"})
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/kinder", {"namen": ["Tom"]})[0], 403)
        self.assertEqual(self.anfrage(f"/api/klassen/{klasse['id']}/kinder-codes", {})[0], 403)

    def test_ablauf(self):
        # Ohne Anmeldung keine Verwaltung
        self.assertEqual(self.anfrage("/api/verwaltung")[0], 401)
        self.assertIn(b"Willkommen", self.anfrage("/verwaltung")[1])
        # Ohne eigenen Kopf keine Änderung (Schutz vor fremden Webseiten)
        self.assertEqual(self.anfrage("/api/einrichten", {"passwort": "geheim12"}, kopf=False)[0], 403)
        self.assertEqual(self.anfrage("/api/einrichten", {"passwort": "geheim12"})[0], 200)
        self.assertEqual(self.anfrage("/api/einrichten", {"passwort": "anderes12"})[0], 403)
        self.assertEqual(self.anfrage("/api/verwaltung")[0], 200)

        # Eigene Server-App anlegen und starten
        ordner = os.path.join(self.tmp, "seite")
        os.makedirs(ordner)
        with open(os.path.join(ordner, "index.html"), "w") as d:
            d.write("Hallo")
        app_port = freier_port()
        status, inhalt = self.anfrage("/api/eigene-apps", {
            "art": "server", "name": "Mini", "ordner": ordner, "port": app_port,
            "befehl": f"python -m http.server {app_port} --bind 127.0.0.1"})
        self.assertEqual(status, 200, inhalt)
        app_id = json.loads(inhalt)["id"]
        # Gestoppt: nicht auf der Startseite
        startseite = json.loads(self.anfrage("/api/startseite")[1])
        self.assertNotIn(app_id, [a["id"] for a in startseite["apps"]])

        self.assertEqual(self.anfrage(f"/api/apps/{app_id}/starten", {})[0], 200)
        for _ in range(50):
            if prozesse.port_belegt(app_port):
                break
            time.sleep(0.1)
        startseite = json.loads(self.anfrage("/api/startseite")[1])
        eintrag = [a for a in startseite["apps"] if a["id"] == app_id][0]
        self.assertEqual(eintrag["url"], f"http://127.0.0.1:{app_port}/")

        # Ausblenden
        self.anfrage(f"/api/apps/{app_id}/einstellungen", {"sichtbar": False})
        startseite = json.loads(self.anfrage("/api/startseite")[1])
        self.assertNotIn(app_id, [a["id"] for a in startseite["apps"]])

        self.assertEqual(self.anfrage(f"/api/apps/{app_id}/stoppen", {})[0], 200)
        self.assertFalse(prozesse.port_belegt(app_port))

        # „Alle stoppen“
        self.assertEqual(self.anfrage(f"/api/apps/{app_id}/starten", {})[0], 200)
        self.assertEqual(json.loads(self.anfrage("/api/verwaltung")[1])["laufend"], 1)
        status, inhalt = self.anfrage("/api/alle-stoppen", {})
        self.assertEqual((status, json.loads(inhalt)["gestoppt"]), (200, 1))
        self.assertEqual(json.loads(self.anfrage("/api/verwaltung")[1])["laufend"], 0)

    def test_beenden_und_hinweis_auf_alte_apps(self):
        self.assertEqual(self.anfrage("/api/einrichten", {"passwort": "geheim12"})[0], 200)
        self.zentrale.prozesse.uebernommen = ["gibt-es-nicht"]
        daten = json.loads(self.anfrage("/api/verwaltung")[1])
        self.assertEqual(daten["uebernommen"], [])  # nur Apps, die es gibt und die laufen
        self.assertEqual(self.anfrage("/api/uebernommen-ok", {})[0], 200)
        self.assertEqual(self.zentrale.prozesse.uebernommen, [])
        # Ohne starten.py lässt sich die Zentrale nicht beenden
        self.assertEqual(self.anfrage("/api/beenden", {})[0], 400)
        ausgeloest = []
        self.zentrale.beenden_ausloesen = lambda: ausgeloest.append(True)
        self.assertEqual(self.anfrage("/api/beenden", {})[0], 200)
        self.assertEqual(ausgeloest, [True])

    def test_pi_neu_starten_und_herunterfahren(self):
        self.assertEqual(self.anfrage("/api/system/neustarten", {})[0], 401)  # nur angemeldet
        self.assertEqual(self.anfrage("/api/einrichten", {"passwort": "geheim12"})[0], 200)
        self.assertEqual(self.anfrage("/api/system/neustarten", {}, kopf=False)[0], 403)
        # Nicht eingerichtet (Windows, Mac, Linux ohne sudo-Regel): kein Knopf, keine Aktion
        self.assertFalse(json.loads(self.anfrage("/api/verwaltung")[1])["system"]["verfuegbar"])
        self.assertEqual(self.anfrage("/api/system/herunterfahren", {})[0], 400)
        self.assertEqual(self.anfrage("/api/system/abmelden", {})[0], 404)

        befohlen = []
        self.zentrale.system_befehl = befohlen.append
        self.zentrale._system = {"verfuegbar": True, "geraet": "Pi", "systemupdate": False}
        self.assertEqual(json.loads(self.anfrage("/api/verwaltung")[1])["system"], {"verfuegbar": True, "geraet": "Pi", "systemupdate": False})
        with mock.patch.object(self.zentrale.prozesse, "alle_stoppen", return_value=2) as stoppen:
            status, inhalt = self.anfrage("/api/system/neustarten", {})
            self.assertEqual((status, json.loads(inhalt)["gestoppt"]), (200, 2))
            stoppen.assert_called_once()
        self.assertEqual(befohlen, [])  # erst nach kurzer Pause, damit die Antwort ankommt
        for _ in range(30):
            if befohlen:
                break
            time.sleep(0.1)
        self.assertEqual(befohlen, ["neustarten"])
        self.assertEqual(self.anfrage("/api/system/herunterfahren", {})[0], 200)
        for _ in range(30):
            if len(befohlen) == 2:
                break
            time.sleep(0.1)
        self.assertEqual(befohlen, ["neustarten", "herunterfahren"])

    def test_system_updates(self):
        self.assertEqual(self.anfrage("/api/systemupdate/pruefen", {})[0], 401)  # nur angemeldet
        self.assertEqual(self.anfrage("/api/einrichten", {"passwort": "geheim12"})[0], 200)
        self.assertEqual(self.anfrage("/api/systemupdate/pruefen", {}, kopf=False)[0], 403)
        # Nicht eingerichtet: kein Knopf, keine Aktion
        self.assertFalse(json.loads(self.anfrage("/api/verwaltung")[1])["system"]["systemupdate"])
        self.assertEqual(self.anfrage("/api/systemupdate")[0], 400)
        self.assertEqual(self.anfrage("/api/systemupdate/installieren", {})[0], 400)
        self.assertEqual(self.anfrage("/api/systemupdate/entfernen", {})[0], 404)

        self.zentrale._system = {"verfuegbar": True, "geraet": "Pi", "systemupdate": True}
        with mock.patch.object(systemupdate, "aktiv", return_value=None), \
                mock.patch.object(systemupdate, "starten") as starten, \
                mock.patch("sys.stdout", new=io.StringIO()):
            self.assertEqual(self.anfrage("/api/systemupdate/installieren", {})[0], 200)
            starten.assert_called_once_with("installieren")
        with mock.patch.object(systemupdate, "aktiv", return_value="pruefen"), \
                mock.patch.object(systemupdate, "starten") as starten:
            status, inhalt = self.anfrage("/api/systemupdate/installieren", {})
            self.assertEqual(status, 400)  # nicht zweimal gleichzeitig
            self.assertIn("schon", json.loads(inhalt)["fehler"])
            starten.assert_not_called()
        with mock.patch.object(systemupdate, "zustand", return_value={"laeuft": None, "anzahl": 4}):
            status, inhalt = self.anfrage("/api/systemupdate")
            self.assertEqual((status, json.loads(inhalt)["anzahl"]), (200, 4))

    def test_wlan(self):
        self.assertEqual(self.anfrage("/api/wlan")[0], 401)
        self.assertEqual(self.anfrage("/api/einrichten", {"passwort": "geheim12"})[0], 200)
        self.assertEqual(self.anfrage("/api/wlan")[0], 400)  # nicht eingerichtet
        self.assertEqual(self.anfrage("/api/wlan/verbinden", {"ssid": "x"})[0], 400)

        self.zentrale._system = {"verfuegbar": True, "geraet": "Pi", "systemupdate": False, "wlan": True}
        weiter = threading.Event()
        aufrufe = []

        def aufrufen(aktion, daten=None):
            aufrufe.append((aktion, daten))
            if aktion == "verbinden":
                weiter.wait(10)
                raise ValueError("Das Passwort stimmt wahrscheinlich nicht.")
            return {"karte": "wlan0", "an": True, "lan": False, "adressen": ["127.0.0.1"], "gemerkt": []}

        with mock.patch.object(wlan, "aufrufen", side_effect=aufrufen):
            self.assertTrue(json.loads(self.anfrage("/api/wlan")[1])["ueber_wlan"])
            self.assertEqual(self.anfrage("/api/wlan/verbinden", {"ssid": "x", "passwort": "geheim-geheim", "quatsch": 1})[0], 200)
            status, inhalt = self.anfrage("/api/wlan")
            self.assertTrue(json.loads(inhalt)["lauf"]["laeuft"])
            self.assertNotIn("geheim-geheim", inhalt if isinstance(inhalt, str) else inhalt.decode())
            self.assertEqual(self.anfrage("/api/wlan/verbinden", {"ssid": "y"})[0], 400)  # nicht zweimal gleichzeitig
            self.assertEqual(self.anfrage("/api/wlan/entfernen", {"uuid": "y"})[0], 400)
            weiter.set()
            for _ in range(50):
                lauf = json.loads(self.anfrage("/api/wlan")[1])["lauf"]
                if not lauf["laeuft"]:
                    break
                time.sleep(0.05)
            self.assertEqual((lauf["ergebnis"], lauf["ssid"]), ("fehler", "x"))
            self.assertIn("Passwort", lauf["meldung"])
            self.assertEqual(self.anfrage("/api/wlan/entfernen", {"uuid": "y"})[0], 200)
        self.assertIn(("verbinden", {"ssid": "x", "passwort": "geheim-geheim"}), aufrufe)

    def test_statische_app_und_pfade(self):
        ordner = os.path.join(self.tmp, "html")
        os.makedirs(ordner)
        with open(os.path.join(ordner, "start.html"), "w") as d:
            d.write("Seite")
        self.zentrale.konfig.eigene_app_speichern({"art": "ordner", "name": "Html", "ordner": ordner,
                                                   "startdatei": "start.html"})
        self.assertEqual(self.anfrage("/apps/html/start.html"), (200, b"Seite"))
        self.assertEqual(self.anfrage("/apps/html/../../etc/passwd")[0], 404)
        self.assertEqual(self.anfrage("/apps/html/%2e%2e/%2e%2e/etc/passwd")[0], 404)

    def test_maus_und_tastatur_training(self):
        ordner = os.path.join(self.tmp, "maus-und-tastatur-training-main")
        os.makedirs(ordner)
        for name, text in (("index.html", "Start"), ("Maus-Training.html", "Klicken"),
                           ("Tastatur-Training.html", "Tippen")):
            with open(os.path.join(ordner, name), "w") as d:
                d.write(text)
        # alte Einzelordner werden nicht mehr gefunden
        os.makedirs(os.path.join(self.tmp, "maus-training"))
        self.zentrale.suchorte = [self.tmp]
        app = self.zentrale.app(TRAINING)
        self.assertEqual((app["art"], app["repo"]), ("statisch", "Obi-Wahn/maus-und-tastatur-training"))
        ids = [a["id"] for a in self.zentrale.konfig.alle_apps()]
        self.assertNotIn("maus-training", ids)
        self.assertNotIn("tastatur-training", ids)
        self.assertEqual(self.zentrale.ordner(app), ordner)
        self.assertEqual(self.zentrale.adresse(app, "localhost"), f"/apps/{TRAINING}/index.html")
        self.assertEqual(self.anfrage(f"/apps/{TRAINING}/index.html"), (200, b"Start"))
        self.assertEqual(self.anfrage(f"/apps/{TRAINING}/Maus-Training.html"), (200, b"Klicken"))
        self.assertEqual(self.anfrage(f"/apps/{TRAINING}/Tastatur-Training.html"), (200, b"Tippen"))

    def test_statische_app_zwischenspeicher_und_gzip(self):
        import gzip
        ordner = os.path.join(self.tmp, "heft")
        os.makedirs(ordner)
        inhalt = ("<p>Seite</p>" * 5000).encode()
        with open(os.path.join(ordner, "index.html"), "wb") as d:
            d.write(inhalt)
        with open(os.path.join(ordner, "bild.png"), "wb") as d:
            d.write(b"\x89PNG" + b"x" * 5000)
        self.zentrale.konfig.eigene_app_speichern({"art": "ordner", "name": "Heft", "ordner": ordner})

        def holen(pfad, kopf=None, methode="GET"):
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}{pfad}", headers=kopf or {},
                                         method=methode)
            try:
                with self.oeffner.open(req) as antwort:
                    return antwort.status, antwort.headers, antwort.read()
            except urllib.error.HTTPError as fehler:
                return fehler.code, fehler.headers, fehler.read()

        # Ohne gzip: ganze Datei, mit ETag, darf zwischengespeichert werden
        status, kopf, daten = holen("/apps/heft/")
        self.assertEqual((status, daten), (200, inhalt))
        self.assertEqual(kopf["Cache-Control"], "no-cache")
        self.assertIsNone(kopf["Content-Encoding"])
        etag = kopf["ETag"]
        self.assertTrue(etag)

        # Gleiche Fassung: 304 ohne Inhalt
        status, kopf, daten = holen("/apps/heft/index.html", {"If-None-Match": etag})
        self.assertEqual((status, daten), (304, b""))
        self.assertEqual(kopf["ETag"], etag)

        # Chrome fragt bei HTTP/1.0 nur mit If-Modified-Since nach
        geaendert = kopf["Last-Modified"]
        self.assertEqual(holen("/apps/heft/index.html", {"If-Modified-Since": geaendert})[0], 304)
        self.assertEqual(holen("/apps/heft/index.html", {"If-Modified-Since": "Mon, 01 Jan 2001 00:00:00 GMT"})[0],
                         200)
        self.assertEqual(holen("/apps/heft/index.html", {"If-Modified-Since": "Unsinn"})[0], 200)

        # Mit gzip: gepackt und kleiner
        status, kopf, daten = holen("/apps/heft/index.html", {"Accept-Encoding": "gzip, deflate"})
        self.assertEqual(status, 200)
        self.assertEqual(kopf["Content-Encoding"], "gzip")
        self.assertLess(len(daten), len(inhalt) // 10)
        self.assertEqual(gzip.decompress(daten), inhalt)
        self.assertEqual(int(kopf["Content-Length"]), len(daten))
        self.assertEqual(holen("/apps/heft/index.html", {"Accept-Encoding": "gzip;q=0"})[1]["Content-Encoding"],
                         None)

        # Bilder werden nicht gepackt; HEAD ohne Inhalt
        status, kopf, daten = holen("/apps/heft/bild.png", {"Accept-Encoding": "gzip"})
        self.assertEqual((status, kopf["Content-Encoding"], len(daten)), (200, None, 5004))
        status, kopf, daten = holen("/apps/heft/index.html", methode="HEAD")
        self.assertEqual((status, daten, int(kopf["Content-Length"])), (200, b"", len(inhalt)))

        # Neue Fassung: neuer ETag, alter gilt nicht mehr, gepackte Fassung neu
        neu = inhalt + b"<p>neu</p>"
        with open(os.path.join(ordner, "index.html"), "wb") as d:
            d.write(neu)
        status, kopf, daten = holen("/apps/heft/index.html", {"If-None-Match": etag, "Accept-Encoding": "gzip"})
        self.assertEqual(status, 200)
        self.assertNotEqual(kopf["ETag"], etag)
        self.assertEqual(gzip.decompress(daten), neu)

    def test_gzip_kopf(self):
        self.assertTrue(server._nimmt_gzip("gzip, deflate, br"))
        self.assertTrue(server._nimmt_gzip("br;q=1.0, gzip;q=0.8"))
        self.assertFalse(server._nimmt_gzip("gzip;q=0"))
        self.assertFalse(server._nimmt_gzip("identity"))
        self.assertFalse(server._nimmt_gzip(None))

HELFER = '''
import json, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
from zentrale.mitbeenden import Mitbeenden, WINDOWS
liste = sys.argv[2]
mitbeenden = Mitbeenden().einrichten(liste)
art = {"creationflags": 0x00000200} if WINDOWS else {"start_new_session": True}
app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], **art)
mitbeenden.aufnehmen(app.pid)
with open(liste, "w") as datei:
    json.dump({"test": {"pid": app.pid, "port": 1, "seit": 0}}, datei)
print(app.pid, mitbeenden.aktiv, flush=True)
time.sleep(60)
'''


class MitbeendenTest(unittest.TestCase):
    """Die Zentrale wird hart beendet: Ihre Apps müssen trotzdem enden."""

    def test_apps_enden_mit_der_zentrale(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        helfer = os.path.join(tmp, "helfer.py")
        with open(helfer, "w", encoding="utf-8") as datei:
            datei.write(HELFER)
        zentrale = subprocess.Popen([sys.executable, helfer, BASIS, os.path.join(tmp, "liste.json")],
                                    stdout=subprocess.PIPE, text=True)
        pid, aktiv = zentrale.stdout.readline().split()
        pid = int(pid)
        self.assertEqual(aktiv, "True")
        self.assertTrue(prozesse.pid_lebt(pid))
        zentrale.kill()  # wie ein Absturz: die Zentrale kann nichts mehr aufräumen
        zentrale.wait()
        zentrale.stdout.close()
        for _ in range(100):
            if not prozesse.pid_lebt(pid):
                break
            time.sleep(0.1)
        self.assertFalse(prozesse.pid_lebt(pid), "Die App läuft nach dem Ende der Zentrale weiter.")

    def test_normales_ende_laesst_nichts_stehen(self):
        if sys.platform.startswith("win"):
            self.skipTest("Wächter gibt es nur auf Mac und Linux")
        from zentrale import mitbeenden, waechter
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        liste = os.path.join(tmp, "liste.json")
        with open(liste, "w") as datei:
            json.dump({}, datei)
        m = mitbeenden.Mitbeenden().einrichten(liste)
        self.assertTrue(m.aktiv)
        m.beenden()
        self.assertFalse(m.aktiv)
        self.assertEqual(waechter.stoppen(os.path.join(tmp, "fehlt.json")), [])


class VersionsnummernTest(unittest.TestCase):
    """Statt der Commit-Kurzform steht die Versionsnummer da, wenn sie genau zum Stand gehört."""

    ALT, NEU, TAG = "a" * 40, "b" * 40, "c" * 40

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        aktualisieren._cache.clear()
        self.addCleanup(aktualisieren._cache.clear)
        self.app = {"id": "heft", "repo": "Beispiel/heft", "update": "zweig"}

    def vergleich(self, tags, installiert):
        """tags: Liste (Name, sha) oder None, wenn die Abfrage scheitert."""
        with open(os.path.join(self.tmp, aktualisieren.STAND_DATEI), "w") as datei:
            json.dump(installiert, datei)

        def holen(url, roh=False, zeitlimit=30):
            if url.endswith("/repos/Beispiel/heft"):
                return {"default_branch": "main"}
            if url.endswith("/commits/main"):
                return {"sha": self.NEU, "commit": {"committer": {"date": "2026-12-26T10:00:00Z"}}}
            if "/info/refs" in url and tags is not None:
                zeilen = [f"{self.NEU} HEAD\0symref=HEAD:refs/heads/main", f"{self.NEU} refs/heads/main"]
                zeilen += [f"{sha} refs/tags/{name}" for name, sha in tags]
                return ("001e# service=git-upload-pack\n0000"
                        + "".join(f"{len(z) + 5:04x}{z}\n" for z in zeilen) + "0000").encode()
            raise aktualisieren.UpdateFehler("Keine Verbindung")

        with mock.patch.object(aktualisieren, "_holen", side_effect=holen):
            return aktualisieren.vergleich(self.app, self.tmp, frisch=True)

    def test_schon_installierter_stand_bekommt_seine_nummer(self):
        e = self.vergleich([("v1.0.0", self.ALT), ("v1.1.0", self.NEU)], {"version": "bbbbbbb", "sha": self.NEU})
        self.assertEqual(e["installiert"]["version"], "v1.1.0")
        self.assertTrue(e["aktuell"])

    def test_aeltere_installation_zeigt_ihre_eigene_nummer(self):
        e = self.vergleich([("v1.0.0", self.ALT), ("v1.1.0", self.NEU)], {"version": "aaaaaaa", "sha": self.ALT})
        self.assertEqual((e["installiert"]["version"], e["neu"]["version"]), ("v1.0.0", "v1.1.0"))
        self.assertFalse(e["aktuell"])

    def test_ohne_passende_nummer_bleibt_die_kurzform(self):
        for tags in ([], [("v1.0.0", self.ALT)], [("neueste", self.NEU), ("2026", self.NEU)]):
            with self.subTest(tags=tags):
                e = self.vergleich(tags, {"version": "bbbbbbb", "sha": self.NEU})
                self.assertEqual(e["installiert"]["version"], "bbbbbbb")
                self.assertEqual(e["neu"]["version"], "bbbbbbb")

    def test_tag_mit_text_zeigt_auf_den_commit_dahinter(self):
        e = self.vergleich([("v2.0", self.TAG), ("v2.0^{}", self.NEU)], {"version": "bbbbbbb", "sha": self.NEU})
        self.assertEqual(e["installiert"]["version"], "v2.0")

    def test_mehrere_nummern_die_hoechste_zaehlt(self):
        self.assertEqual(aktualisieren._beste_nummer(["v1.9.0", "v1.10.0", "v1.10.0-beta", "latest"]), "v1.10.0")
        self.assertIsNone(aktualisieren._beste_nummer(["latest"]))

    def test_nummern_nicht_erreichbar(self):
        e = self.vergleich(None, {"version": "v1.1.0", "sha": self.NEU})
        self.assertEqual(e["installiert"]["version"], "v1.1.0")  # gemerkte Nummer bleibt
        self.assertTrue(e["aktuell"])
        self.assertIsNone(e["fehler"])


class SelbstUpdateTest(unittest.TestCase):
    """„Updates prüfen“ und „Zentrale aktualisieren“ für die Zentrale selbst."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        aktualisieren._cache.clear()
        self.addCleanup(aktualisieren._cache.clear)

    def git(self, ordner, *argumente):
        ergebnis = subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                                   "-c", "init.defaultBranch=main", *argumente],
                                  cwd=ordner, capture_output=True, text=True, check=False)
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        return ergebnis.stdout.strip()

    def schreiben(self, pfad, text):
        os.makedirs(os.path.dirname(pfad), exist_ok=True)
        with open(pfad, "w", encoding="utf-8") as datei:
            datei.write(text)

    def zentrale_in(self, basis):
        z = server.Zentrale(basis, konfig_pfad=os.path.join(basis, "zentrale-einstellungen.json"), suchorte=[])
        z.konto.passwort_setzen("geheim12")
        self.neustarts = []
        z.beenden_ausloesen = lambda: self.neustarts.append(True)
        return z

    def abwarten(self, z):
        for _ in range(200):
            auftrag = z.auftraege.get(server.SELBST_AUFTRAG)
            if auftrag and not auftrag["laeuft"]:
                return auftrag
            time.sleep(0.05)
        self.fail("Der Auftrag wurde nicht fertig.")

    def neustart_abwarten(self):
        for _ in range(60):
            if self.neustarts:
                return
            time.sleep(0.1)

    @unittest.skipUnless(shutil.which("git"), "git fehlt")
    def test_mit_git_wie_auf_dem_pi(self):
        quelle = os.path.join(self.tmp, "github")
        os.makedirs(quelle)
        self.git(quelle, "init")
        self.schreiben(os.path.join(quelle, "starten.py"), "alt\n")
        self.schreiben(os.path.join(quelle, ".gitignore"), "zentrale-einstellungen.json\nlogs/\napps/\n")
        self.git(quelle, "add", ".")
        self.git(quelle, "commit", "-m", "eins")
        basis = os.path.join(self.tmp, "zentrale")
        self.git(self.tmp, "clone", "-q", quelle, basis)
        z = self.zentrale_in(basis)
        self.schreiben(os.path.join(basis, "apps", "maus", "index.html"), "MEINE APP")
        einstellungen_vorher = dateien.lesen(os.path.join(basis, "zentrale-einstellungen.json"))

        # Nichts Neues: kein Neustart
        z.zentrale_aktualisieren()
        self.assertIn("schon auf dem neuesten Stand", self.abwarten(z)["text"])
        self.assertTrue(z.selbst_version["aktuell"])
        self.assertFalse(z.neustart_gewuenscht)

        # Neue Version auf „GitHub“
        self.schreiben(os.path.join(quelle, "starten.py"), "neu\n")
        self.git(quelle, "commit", "-am", "zwei")
        z.versionen_pruefen(app_ids=None)
        for _ in range(100):
            if z.selbst_version and z.selbst_version.get("aktuell") is False:
                break
            time.sleep(0.05)
        self.assertEqual(z.selbst_version["neu"]["version"], "1 neue Änderung(en)")
        daten = z.uebersicht("localhost")["selbst"]
        self.assertTrue(daten["kann_aktualisieren"])
        self.assertFalse(daten["version"]["aktuell"])
        # Trägt der neue Stand eine Versionsnummer, steht sie da
        self.git(quelle, "tag", "v1.2.0")
        self.git(basis, "fetch", "-q", "--tags")
        self.assertEqual(aktualisieren.vergleich(server.SELBST, basis)["neu"]["version"], "v1.2.0")

        z.zentrale_aktualisieren()
        auftrag = self.abwarten(z)
        self.assertFalse(auftrag["fehler"], auftrag["text"])
        self.assertIn("startet neu", auftrag["text"])
        self.assertTrue(z.neustart_gewuenscht)
        self.assertTrue(z.uebersicht("localhost")["selbst"]["neustart"])
        self.neustart_abwarten()
        self.assertEqual(self.neustarts, [True])
        self.assertEqual(dateien.lesen(os.path.join(basis, "starten.py")), "neu\n")
        self.assertEqual(dateien.lesen(os.path.join(basis, "apps", "maus", "index.html")), "MEINE APP")
        self.assertEqual(dateien.lesen(os.path.join(basis, "zentrale-einstellungen.json")), einstellungen_vorher)

    def test_als_zip_ohne_git(self):
        basis = os.path.join(self.tmp, "zentrale")
        self.schreiben(os.path.join(basis, "starten.py"), "alt")
        self.schreiben(os.path.join(basis, "apps", "maus", "index.html"), "MEINE APP")
        self.schreiben(os.path.join(basis, "logs", "maus.log"), "PROTOKOLL")
        z = self.zentrale_in(basis)
        einstellungen_vorher = dateien.lesen(os.path.join(basis, "zentrale-einstellungen.json"))
        puffer = io.BytesIO()
        with zipfile.ZipFile(puffer, "w") as paket:
            for name, inhalt in {"starten.py": "neu", "web/neu.js": "x", "zentrale-einstellungen.json": "{}",
                                 "apps/maus/index.html": "LEER", "logs/maus.log": "", ".git/HEAD": "x"}.items():
                paket.writestr(f"Obi-Wahn-schulapp-control-center-abc1234/{name}", inhalt)
        sha = "abc1234" + "0" * 33
        abrufe = []

        def holen(url, roh=False, zeitlimit=30):
            abrufe.append(url)
            if url.endswith("/repos/Obi-Wahn/schulapp-control-center"):
                return {"default_branch": "main"}
            if url.endswith("/commits/main"):
                return {"sha": sha, "commit": {"committer": {"date": "2026-12-06T10:00:00Z"}}}
            if url.endswith(f"/zipball/{sha}"):
                return puffer.getvalue()
            raise aktualisieren._NichtGefunden()

        with mock.patch.object(aktualisieren, "_holen", side_effect=holen):
            z.zentrale_aktualisieren()
            auftrag = self.abwarten(z)
        self.assertFalse(auftrag["fehler"], auftrag["text"])
        self.assertIn("abc1234 eingespielt (2 Dateien)", auftrag["text"])
        self.neustart_abwarten()
        self.assertEqual(self.neustarts, [True])
        self.assertEqual(dateien.lesen(os.path.join(basis, "starten.py")), "neu")
        self.assertEqual(dateien.lesen(os.path.join(basis, "web", "neu.js")), "x")
        self.assertEqual(dateien.lesen(os.path.join(basis, "apps", "maus", "index.html")), "MEINE APP")
        self.assertEqual(dateien.lesen(os.path.join(basis, "logs", "maus.log")), "PROTOKOLL")
        self.assertEqual(dateien.lesen(os.path.join(basis, "zentrale-einstellungen.json")), einstellungen_vorher)
        self.assertFalse(os.path.exists(os.path.join(basis, ".git")))
        stand = json.loads(dateien.lesen(os.path.join(basis, aktualisieren.STAND_DATEI)))
        self.assertEqual(stand["sha"], sha)
        # Gleicher Stand noch einmal: kein zweiter Download
        abrufe.clear()
        with mock.patch.object(aktualisieren, "_holen", side_effect=holen):
            text = aktualisieren.aktualisieren(server.SELBST, basis)
        self.assertIn("Schon auf dem neuesten Stand (abc1234)", text)
        self.assertFalse([u for u in abrufe if "/zipball/" in u])

        # Danach kennt die Zentrale ihren Stand: kein zweites Update, kein Neustart
        z2 = self.zentrale_in(basis)
        with mock.patch.object(aktualisieren, "_holen", side_effect=holen):
            z2.zentrale_aktualisieren()
            self.assertIn("schon auf dem neuesten Stand", self.abwarten(z2)["text"])
        self.assertFalse(z2.neustart_gewuenscht)

    def test_github_nicht_erreichbar(self):
        basis = os.path.join(self.tmp, "zentrale")
        os.makedirs(basis)
        z = self.zentrale_in(basis)
        with mock.patch.object(aktualisieren, "_holen", side_effect=aktualisieren.UpdateFehler("Keine Verbindung")):
            z.zentrale_aktualisieren()
            auftrag = self.abwarten(z)
        self.assertTrue(auftrag["fehler"])
        self.assertIn("Keine Verbindung", auftrag["text"])
        self.assertFalse(z.neustart_gewuenscht)

    def test_ohne_starten_py_kein_selbst_update(self):
        z = server.Zentrale(self.tmp, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        with self.assertRaises(ValueError):
            z.zentrale_aktualisieren()
        self.assertFalse(z.uebersicht("localhost")["selbst"]["kann_aktualisieren"])
        self.assertIn("gestartet", z.startseite("localhost"))

    def test_neustart_mit_denselben_startoptionen(self):
        import starten
        self.assertEqual(starten.neustart_argumente([]), ["--kein-browser"])
        self.assertEqual(starten.neustart_argumente(["--port", "8071", "--verwaltung-im-netz"]),
                         ["--port", "8071", "--kein-browser"])
        self.assertEqual(starten.neustart_argumente(["--kein-browser"]), ["--kein-browser"])

    def test_unveraenderte_dateien_bleiben(self):
        quelle, ziel = os.path.join(self.tmp, "q"), os.path.join(self.tmp, "z")
        self.schreiben(os.path.join(quelle, "gleich.txt"), "x")
        self.schreiben(os.path.join(quelle, "anders.txt"), "neu")
        self.schreiben(os.path.join(ziel, "gleich.txt"), "x")
        self.schreiben(os.path.join(ziel, "anders.txt"), "alt")
        alt = os.path.getmtime(os.path.join(ziel, "gleich.txt")) - 100
        os.utime(os.path.join(ziel, "gleich.txt"), (alt, alt))
        self.assertEqual(aktualisieren.einspielen(quelle, ziel, []), 1)
        self.assertEqual(os.path.getmtime(os.path.join(ziel, "gleich.txt")), alt)


class SicherungTest(unittest.TestCase):
    """Sicherung herunterladen und wiederherstellen, mit nachgebauten App-Ordnern."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.z.prozesse = server.Prozesse(os.path.join(self.tmp, "logs"))
        self.z.sicherungen_ordner = os.path.join(self.tmp, "sicherungen")
        self.z.konto.passwort_setzen("geheim12")
        self.ordner = {}
        self.app_anlegen("zeitstrahl-werkstatt", {
            "server.js": "// Server", "einstellungen.txt": "port = 8080\n",
            "daten/zeitstrahlen/rom.json": '{"titel": "Rom"}',
            "daten/sicherungen/2026-12-01/rom.json": "alt"})
        self.app_anlegen("challenge-plattform", {
            "starter.py": "", ".env": "ADMIN_PASSWORD=geheim123\n", "uploads/1/loesung.sb3": "sb3",
            "logs/app.log": "log"})
        db = sqlite3.connect(os.path.join(self.ordner["challenge-plattform"], "data", "challenge.db"))
        db.execute("CREATE TABLE teams (name TEXT)")
        db.execute("INSERT INTO teams VALUES ('Füchse')")
        db.commit()
        db.close()
        self.app_anlegen("scratch-anleitungen", {
            "start_server.py": "", "einstellungen.ini": "[Website]\nname = AG\n",
            "data/anleitungen.json": "{}", "data/Spiele/pong.pdf": "%PDF" + "x" * 5000})
        self.app_anlegen("netzwerkstatt", {"go.mod": "module x", "netzwerkstatt-daten.json": '{"teacherPassword": "abc"}'})
        self.z.konfig.zentrale_setzen(name="Klasse 7b", thema="ozean")

    def app_anlegen(self, app_id, dateien_):
        ordner = os.path.join(self.tmp, "apps", app_id)
        for name, text in dateien_.items():
            pfad = os.path.join(ordner, *name.split("/"))
            os.makedirs(os.path.dirname(pfad), exist_ok=True)
            with open(pfad, "w", encoding="utf-8") as datei:
                datei.write(text)
        os.makedirs(os.path.join(ordner, "data"), exist_ok=True)
        self.z.konfig.app_setzen(app_id, ordner=ordner)
        self.ordner[app_id] = ordner

    def lesen(self, app_id, name):
        with open(os.path.join(self.ordner[app_id], *name.split("/")), encoding="utf-8") as datei:
            return datei.read()

    def test_teile_nur_installierte_apps(self):
        teile = {t["id"]: t for t in sicherung.teile(self.z)}
        self.assertEqual(set(teile), {"zentrale", "zeitstrahl-werkstatt", "challenge-plattform",
                                      "scratch-anleitungen", "netzwerkstatt"})
        self.assertNotIn(TRAINING, teile)
        self.assertGreater(teile["scratch-anleitungen"]["gross"]["groesse"], 5000)

    def test_sichern_und_wiederherstellen(self):
        pfad = self.z.sicherung_erstellen(["zentrale", "zeitstrahl-werkstatt", "challenge-plattform",
                                           "scratch-anleitungen", "netzwerkstatt"])
        with zipfile.ZipFile(pfad) as zip_:
            namen = set(zip_.namelist())
        self.assertIn("apps/zeitstrahl-werkstatt/daten/zeitstrahlen/rom.json", namen)
        self.assertNotIn("apps/zeitstrahl-werkstatt/daten/sicherungen/2026-12-01/rom.json", namen)
        self.assertIn("apps/challenge-plattform/data/challenge.db", namen)
        self.assertIn("apps/challenge-plattform/uploads/1/loesung.sb3", namen)
        self.assertNotIn("apps/challenge-plattform/logs/app.log", namen)
        self.assertNotIn("apps/challenge-plattform/starter.py", namen)
        self.assertIn("apps/scratch-anleitungen/data/anleitungen.json", namen)
        self.assertNotIn("apps/scratch-anleitungen/data/Spiele/pong.pdf", namen)  # PDFs nur auf Wunsch
        self.assertIn("apps/netzwerkstatt/netzwerkstatt-daten.json", namen)
        self.assertIn(sicherung.ZENTRALE_DATEI, namen)

        # Alles ändern, dann zurückholen
        with open(os.path.join(self.ordner["zeitstrahl-werkstatt"], "daten", "zeitstrahlen", "neu.json"), "w") as d:
            d.write("neu")
        os.unlink(os.path.join(self.ordner["zeitstrahl-werkstatt"], "daten", "zeitstrahlen", "rom.json"))
        db = sqlite3.connect(os.path.join(self.ordner["challenge-plattform"], "data", "challenge.db"))
        db.execute("DELETE FROM teams")
        db.commit()
        db.close()
        self.z.konfig.zentrale_setzen(name="Anders", port=9000)
        neuer_ordner = os.path.join(self.tmp, "woanders")
        self.z.konfig.app_setzen("netzwerkstatt", ordner=neuer_ordner)
        shutil.copytree(self.ordner["netzwerkstatt"], neuer_ordner)
        self.ordner["netzwerkstatt"] = neuer_ordner

        with open(pfad, "rb") as datei:
            info = self.z.sicherung_hochladen(datei, os.path.getsize(pfad))
        os.unlink(pfad)
        self.assertEqual({t["id"] for t in info["teile"]}, {"zentrale", "zeitstrahl-werkstatt", "challenge-plattform",
                                                          "scratch-anleitungen", "netzwerkstatt"})
        ergebnis = self.z.sicherung_wiederherstellen(info["kennung"], ["zentrale", "zeitstrahl-werkstatt",
                                                                       "challenge-plattform"])
        self.assertTrue(ergebnis["vorher"].startswith("vor-wiederherstellung-"))
        self.assertTrue(os.path.exists(os.path.join(self.z.sicherungen_ordner, ergebnis["vorher"])))
        self.assertEqual(self.lesen("zeitstrahl-werkstatt", "daten/zeitstrahlen/rom.json"), '{"titel": "Rom"}')
        self.assertFalse(os.path.exists(os.path.join(self.ordner["zeitstrahl-werkstatt"], "daten", "zeitstrahlen", "neu.json")))
        self.assertEqual(self.lesen("zeitstrahl-werkstatt", "daten/sicherungen/2026-12-01/rom.json"), "alt")
        # Die Sicherung hatte noch den alten Port 8080: Er wird auf das neue Schema gesetzt
        self.assertIn(f"port = {katalog.NACH_ID['zeitstrahl-werkstatt']['standard_port']}",
                      self.lesen("zeitstrahl-werkstatt", "einstellungen.txt"))
        self.assertTrue(self.z.konfig.app_werte("zeitstrahl-werkstatt").get("port_umgezogen"))
        db = sqlite3.connect(os.path.join(self.ordner["challenge-plattform"], "data", "challenge.db"))
        self.assertEqual(db.execute("SELECT name FROM teams").fetchall(), [("Füchse",)])
        db.close()
        # Zentrale: Name aus der Sicherung, Port und Ordner von diesem Rechner
        self.assertEqual(self.z.konfig.zentrale["name"], "Klasse 7b")
        self.assertEqual(self.z.konfig.zentrale["port"], 9000)
        self.assertTrue(self.z.konto.eingerichtet)
        self.assertEqual(self.z.konfig.app_werte("netzwerkstatt")["ordner"], neuer_ordner)
        # Einmal eingespielt, ist die hochgeladene Datei weg
        with self.assertRaises(ValueError):
            self.z.sicherung_wiederherstellen(info["kennung"], ["zentrale"])

    def test_pdfs_auf_wunsch_und_nur_dazu(self):
        pfad = self.z.sicherung_erstellen(["scratch-anleitungen"], gross=["scratch-anleitungen"])
        with zipfile.ZipFile(pfad) as zip_:
            self.assertIn("apps/scratch-anleitungen/data/Spiele/pong.pdf", zip_.namelist())
        os.unlink(os.path.join(self.ordner["scratch-anleitungen"], "data", "Spiele", "pong.pdf"))
        with open(os.path.join(self.ordner["scratch-anleitungen"], "data", "eigene.pdf"), "w") as d:
            d.write("neu")
        with open(pfad, "rb") as datei:
            info = self.z.sicherung_hochladen(datei, os.path.getsize(pfad))
        self.z.sicherung_wiederherstellen(info["kennung"], ["scratch-anleitungen"])
        self.assertTrue(self.lesen("scratch-anleitungen", "data/Spiele/pong.pdf").startswith("%PDF"))
        self.assertEqual(self.lesen("scratch-anleitungen", "data/eigene.pdf"), "neu")  # nichts gelöscht

    def test_fremde_und_boese_dateien(self):
        kaputt = os.path.join(self.tmp, "kaputt.zip")
        with open(kaputt, "wb") as d:
            d.write(b"kein zip")
        with self.assertRaises(sicherung.SicherungFehler):
            sicherung.lesen(kaputt)
        fremd = os.path.join(self.tmp, "fremd.zip")
        with zipfile.ZipFile(fremd, "w") as zip_:
            zip_.writestr("hallo.txt", "x")
        with self.assertRaises(sicherung.SicherungFehler):
            sicherung.lesen(fremd)
        boese = os.path.join(self.tmp, "boese.zip")
        with zipfile.ZipFile(boese, "w") as zip_:
            zip_.writestr(sicherung.INHALT, json.dumps({"format": 1, "teile": {"netzwerkstatt": {}}}))
            zip_.writestr("apps/netzwerkstatt/../../../boese.txt", "x")
        with self.assertRaises(sicherung.SicherungFehler):
            sicherung.lesen(boese)
        # Dateien außerhalb dessen, was die App sichert, werden übergangen
        anders = os.path.join(self.tmp, "anders.zip")
        with zipfile.ZipFile(anders, "w") as zip_:
            zip_.writestr(sicherung.INHALT, json.dumps({"format": 1, "teile": {"netzwerkstatt": {}}}))
            zip_.writestr("apps/netzwerkstatt/netzwerkstatt-daten.json", '{"teacherPassword": "neu"}')
            zip_.writestr("apps/netzwerkstatt/netzwerkstatt", "programm")
        with open(anders, "rb") as datei:
            info = self.z.sicherung_hochladen(datei, os.path.getsize(anders))
        self.z.sicherung_wiederherstellen(info["kennung"], ["netzwerkstatt"])
        self.assertIn("neu", self.lesen("netzwerkstatt", "netzwerkstatt-daten.json"))
        self.assertFalse(os.path.exists(os.path.join(self.ordner["netzwerkstatt"], "netzwerkstatt")))

    def test_nicht_installierte_app(self):
        pfad = self.z.sicherung_erstellen(["netzwerkstatt"])
        self.z.konfig.app_setzen("netzwerkstatt", ordner=os.path.join(self.tmp, "gibt-es-nicht"))
        with open(pfad, "rb") as datei:
            info = self.z.sicherung_hochladen(datei, os.path.getsize(pfad))
        self.assertIn("problem", info["teile"][0])
        with self.assertRaises(ValueError):
            self.z.sicherung_wiederherstellen(info["kennung"], ["netzwerkstatt"])

    def test_ueber_http(self):
        port = freier_port()
        httpd = server.erstellen(self.z, port, "127.0.0.1")
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        oeffner = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(), urllib.request.ProxyHandler({}))
        basis = f"http://127.0.0.1:{port}"

        def post(pfad, koerper, typ="application/json"):
            req = urllib.request.Request(basis + pfad, data=koerper, headers={"Content-Type": typ, "X-Zentrale": "1"})
            try:
                with oeffner.open(req) as antwort:
                    return antwort.status, json.loads(antwort.read())
            except urllib.error.HTTPError as fehler:
                return fehler.code, json.loads(fehler.read())

        self.assertEqual(post("/api/sicherung/hochladen", b"x", "application/zip")[0], 401)
        self.assertEqual(post("/api/anmelden", json.dumps({"passwort": "geheim12"}).encode())[0], 200)
        with oeffner.open(basis + "/api/sicherung/herunterladen?teile=zentrale,netzwerkstatt") as antwort:
            self.assertIn("attachment", antwort.headers["Content-Disposition"])
            inhalt = antwort.read()
        status, info = post("/api/sicherung/hochladen", inhalt, "application/zip")
        self.assertEqual(status, 200, info)
        self.assertEqual([t["id"] for t in info["teile"]], ["zentrale", "netzwerkstatt"])
        status, ergebnis = post("/api/sicherung/wiederherstellen",
                                json.dumps({"kennung": info["kennung"], "teile": ["netzwerkstatt"]}).encode())
        self.assertEqual(status, 200, ergebnis)
        self.assertEqual(ergebnis["teile"], ["NetzWerkstatt"])
        self.assertEqual(post("/api/sicherung/hochladen", b"kein zip", "application/zip")[0], 400)
        self.assertEqual([n for n in os.listdir(self.z.sicherungen_ordner) if n.startswith(".tmp-")], [])


class MesswerteTest(unittest.TestCase):
    """Zustand des Pi: Werte aus /sys und /proc, nachgebaut wie auf einem Pi 4."""

    PI = {
        "/sys/class/thermal/thermal_zone0/type": "cpu-thermal\n",
        "/sys/class/thermal/thermal_zone0/temp": "72500\n",
        "/proc/meminfo": "MemTotal:        7999876 kB\nMemFree:  100 kB\nMemAvailable:    6123456 kB\n",
        "/proc/uptime": "273845.12 1000.0\n",
        "/sys/devices/platform/soc/soc:firmware/get_throttled": "50000\n",
    }

    def wie_pi(self, dateien_=None):
        inhalt = dict(self.PI, **(dateien_ or {}))
        for patch in (mock.patch.object(messwerte.sys, "platform", "linux"),
                      mock.patch.object(messwerte, "_lesen", lambda p: inhalt.get(p)),
                      mock.patch.object(messwerte.glob, "glob", lambda m: ["/sys/class/thermal/thermal_zone0"])):
            patch.start()
            self.addCleanup(patch.stop)

    def test_pi_werte(self):
        self.wie_pi()
        self.assertEqual(messwerte.temperatur(), 72.5)
        self.assertEqual(messwerte.speicher(), (6123456 * 1024, 7999876 * 1024))
        self.assertEqual(messwerte.laufzeit(), 273845)
        werte = messwerte.messen(self.tmp_ordner())
        self.assertEqual(werte["temperatur"]["stufe"], "warn")
        self.assertEqual(werte["strom"]["stufe"], "warn")  # 0x50000: früher Unterspannung
        self.assertIn("platte", werte)

    def test_unterspannung_jetzt_und_alles_gut(self):
        self.wie_pi({"/sys/devices/platform/soc/soc:firmware/get_throttled": "50005\n",
                     "/sys/class/thermal/thermal_zone0/temp": "85000\n"})
        werte = messwerte.messen(self.tmp_ordner())
        self.assertEqual(werte["strom"]["stufe"], "fehler")
        self.assertEqual(werte["temperatur"]["stufe"], "fehler")
        self.wie_pi({"/sys/devices/platform/soc/soc:firmware/get_throttled": "0\n",
                     "/sys/class/thermal/thermal_zone0/temp": "48000\n"})
        werte = messwerte.messen(self.tmp_ordner())
        self.assertEqual(werte["strom"]["stufe"], "")
        self.assertEqual(werte["temperatur"]["stufe"], "")

    def test_wenig_platz(self):
        self.assertEqual(messwerte._stufe(200 * 1024 ** 2, messwerte.PLATTE_KNAPP, messwerte.PLATTE_VOLL, True), "fehler")
        self.assertEqual(messwerte._stufe(800 * 1024 ** 2, messwerte.PLATTE_KNAPP, messwerte.PLATTE_VOLL, True), "warn")
        self.assertEqual(messwerte._stufe(5 * 1024 ** 3, messwerte.PLATTE_KNAPP, messwerte.PLATTE_VOLL, True), "")

    def test_auf_diesem_rechner(self):
        # Was es gibt, hängt vom System ab; Speicherplatz gibt es überall
        werte = messwerte.messen(self.tmp_ordner())
        self.assertIn("platte", werte)
        if "auslastung" in werte:
            self.assertTrue(0 <= werte["auslastung"]["wert"] <= 100)
        json.dumps(werte)

    def test_schnittstelle(self):
        z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp_ordner(), "z.json"), suchorte=[])
        z._system = {"verfuegbar": False, "geraet": "Pi"}
        daten = z.geraet_zustand()
        self.assertEqual(daten["geraet"], "Pi")
        self.assertIn("platte", daten["werte"])
        self.assertIs(z.geraet_zustand(), daten)  # kurz zwischengespeichert

    def tmp_ordner(self):
        if not hasattr(self, "_tmp"):
            self._tmp = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, self._tmp)
        return self._tmp


class ProfileTest(unittest.TestCase):
    """Unterrichtsprofile: Apps für die Klasse ein- und ausblenden, ohne sie zu stoppen."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.z.prozesse = server.Prozesse(os.path.join(self.tmp, "logs"))
        ordner = os.path.join(self.tmp, "seite")
        os.makedirs(ordner)
        self.mini = self.z.eigene_app_speichern({"art": "server", "name": "Mini", "ordner": ordner,
                                                 "port": freier_port(), "befehl": "python -m http.server"})
        self.link = self.z.eigene_app_speichern({"art": "link", "name": "Lexikon", "url": "https://example.org"})

    def sichtbar(self):
        return {a["id"] for a in self.z.konfig.alle_apps() if self.z.sichtbar(a)}

    def test_speichern_anwenden_alle_zeigen(self):
        alle = {a["id"] for a in self.z.konfig.alle_apps()}
        pid = self.z.konfig.profil_speichern({"name": "Scratch-AG", "apps": ["scratch-anleitungen", self.link, "gibt-es-nicht"]})
        self.assertEqual(self.z.konfig.profil(pid)["apps"], ["scratch-anleitungen", self.link])
        with self.assertRaises(ValueError):
            self.z.konfig.profil_speichern({"name": "scratch-ag", "apps": []})
        uebersicht = self.z.profile_uebersicht()
        self.assertTrue(uebersicht["alle_sichtbar"])
        self.assertFalse(uebersicht["liste"][0]["aktiv"])

        with mock.patch.object(self.z, "starten") as starten:
            antwort = self.z.profil_anwenden(pid)
        starten.assert_not_called()  # „mitstarten“ ist aus
        self.assertEqual(antwort["name"], "Scratch-AG")
        self.assertEqual(self.sichtbar(), {"scratch-anleitungen", self.link})
        uebersicht = self.z.profile_uebersicht()
        self.assertTrue(uebersicht["liste"][0]["aktiv"])
        self.assertFalse(uebersicht["alle_sichtbar"])

        self.z.alle_zeigen()
        self.assertEqual(self.sichtbar(), alle)

        # Umbenennen, dann löschen; die Sichtbarkeit bleibt
        self.z.konfig.profil_speichern({"id": pid, "name": "Scratch", "apps": [self.link]})
        self.assertEqual(self.z.konfig.profil(pid)["name"], "Scratch")
        self.z.konfig.profil_entfernen(pid)
        with self.assertRaises(LookupError):
            self.z.konfig.profil(pid)
        self.assertEqual(self.sichtbar(), alle)

    def test_profil_startet_gestoppte_apps(self):
        pid = self.z.konfig.profil_speichern({"name": "Mit Start", "apps": [self.mini, self.link], "starten": True})
        with mock.patch.object(self.z, "starten") as starten:
            antwort = self.z.profil_anwenden(pid)
        starten.assert_called_once_with(self.mini)
        self.assertEqual(antwort["gestartet"], ["Mini"])

    def test_profile_bleiben_nach_neustart_und_ueber_http(self):
        pid = self.z.konfig.profil_speichern({"name": "Geschichte 7b", "apps": ["zeitstrahl-werkstatt"]})
        wieder = konfig.Konfig(self.z.konfig.pfad)
        self.assertEqual(wieder.profil(pid)["name"], "Geschichte 7b")

        self.z.konto.passwort_setzen("geheim12")
        port = freier_port()
        httpd = server.erstellen(self.z, port, "127.0.0.1")
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        oeffner = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(), urllib.request.ProxyHandler({}))

        def post(pfad, daten):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{pfad}", data=json.dumps(daten).encode(),
                                         headers={"Content-Type": "application/json", "X-Zentrale": "1"})
            try:
                with oeffner.open(req) as antwort:
                    return antwort.status, json.loads(antwort.read())
            except urllib.error.HTTPError as fehler:
                return fehler.code, json.loads(fehler.read())

        self.assertEqual(post(f"/api/profile/{pid}/anwenden", {})[0], 401)
        post("/api/anmelden", {"passwort": "geheim12"})
        self.assertEqual(post(f"/api/profile/{pid}/anwenden", {})[0], 200)
        with oeffner.open(f"http://127.0.0.1:{port}/api/verwaltung") as antwort:
            daten = json.loads(antwort.read())
        self.assertTrue(daten["profile"]["liste"][0]["aktiv"])
        self.assertEqual([a["id"] for a in daten["apps"] if a["sichtbar"]], ["zeitstrahl-werkstatt"])
        self.assertEqual(post("/api/alle-zeigen", {})[0], 200)
        self.assertEqual(post("/api/profile", {"name": "", "apps": []})[0], 400)
        self.assertEqual(post("/api/profile/gibt-es-nicht/anwenden", {})[0], 404)
        self.assertEqual(post(f"/api/profile/{pid}/entfernen", {})[0], 200)


class UpdatesPruefenTest(unittest.TestCase):
    """„Updates prüfen“ meldet, wann es fertig ist; „Alle aktualisieren“ nimmt nur Apps mit Neuem."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.zentrale = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])

    def test_pruefung_laeuft_und_endet(self):
        z = self.zentrale
        weiter = threading.Event()

        def langsam(app, ordner, frisch=False):
            weiter.wait(5)
            return {"installiert": None, "neu": None, "aktuell": True, "fehler": None}

        with mock.patch.object(aktualisieren, "vergleich", side_effect=langsam), \
                mock.patch.object(aktualisieren, "neuester_stand", return_value={"version": "v1", "datum": ""}):
            self.assertFalse(z.uebersicht("localhost")["pruefung"]["laeuft"])
            z.versionen_pruefen()
            p = z.uebersicht("localhost")["pruefung"]
            self.assertTrue(p["laeuft"])
            self.assertIsNone(p["ende"])
            z.versionen_pruefen()  # zweiter Klick startet keine zweite Prüfung
            self.assertEqual(z.pruefung["start"], p["start"])
            weiter.set()
            for _ in range(100):
                if not z.pruefung["laeuft"]:
                    break
                time.sleep(0.05)
        p = z.uebersicht("localhost")["pruefung"]
        self.assertFalse(p["laeuft"])
        self.assertGreaterEqual(p["ende"], p["start"])
        self.assertTrue(z.selbst_version["aktuell"])

    def test_pruefung_endet_auch_bei_fehler(self):
        z = self.zentrale
        with mock.patch.object(aktualisieren, "vergleich", side_effect=RuntimeError("kaputt")):
            z.versionen_pruefen()
            for _ in range(100):
                if not z.pruefung["laeuft"]:
                    break
                time.sleep(0.05)
        self.assertFalse(z.pruefung["laeuft"])
        self.assertIsNotNone(z.pruefung["ende"])

    def test_alle_aktualisieren_nur_apps_mit_neuem(self):
        z = self.zentrale
        for app_id in (TRAINING, "zeitstrahl-werkstatt"):
            ordner = os.path.join(self.tmp, app_id)
            os.makedirs(ordner)
            z.konfig.app_setzen(app_id, ordner=ordner)
        z.versionen = {TRAINING: {"aktuell": False}, "zeitstrahl-werkstatt": {"aktuell": True},
                       "netzwerkstatt": {"aktuell": False}}  # nicht installiert
        with mock.patch.object(einstellungen, "ist_app_ordner", return_value=True), \
                mock.patch.object(z, "aktualisieren") as aktualisieren_mock:
            gestartet = z.alle_aktualisieren()
        aktualisieren_mock.assert_called_once_with(TRAINING)
        self.assertEqual(gestartet, [z.app(TRAINING)["name"]])


if __name__ == "__main__":
    unittest.main()


class PortSchemaTest(unittest.TestCase):
    """Ports in Hunderterschritten und Umzug älterer Installationen."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.pfad = os.path.join(self.tmp, "z.json")

    def ordner(self, name, erkennung, datei=None, inhalt=""):
        ordner = os.path.join(self.tmp, "apps", name)
        os.makedirs(ordner)
        open(os.path.join(ordner, erkennung), "w").close()
        if datei:
            with open(os.path.join(ordner, datei), "w", encoding="utf-8") as d:
                d.write(inhalt)
        return ordner

    def test_neues_schema(self):
        ports = {a["id"]: a["standard_port"] for a in katalog.APPS if a["art"] == "server"}
        self.assertEqual(ports, {"scratch-anleitungen": 8100, "challenge-plattform": 8200,
                                 "netzwerkstatt": 8300, "zeitstrahl-werkstatt": 8400})
        z = server.Zentrale(BASIS, konfig_pfad=self.pfad, suchorte=[])
        self.assertEqual(z.port, 8000)
        with open(self.pfad, encoding="utf-8") as d:
            self.assertEqual(json.load(d)["zentrale"]["port_schema"], 2)

    def test_alte_installation_zieht_um(self):
        scratch = self.ordner("Scratch-Anleitungen-Website", "start_server.py", "einstellungen.ini",
                              "[Website]\n# Port\nport = 8001\nname = AG\n")
        wettbewerb = self.ordner("challenge_plattform", "starter.py", ".env",
                                 "SECRET_KEY=abc\nADMIN_PASSWORD=geheim123\n# PORT=8000\n")
        zeitstrahl = self.ordner("zeitstrahl-werkstatt", "server.js", "einstellungen.txt",
                                 "port = 8080 # Standard\npasswort = aus\n")
        with open(self.pfad, "w", encoding="utf-8") as d:
            json.dump({"zentrale": {"name": "X", "port": 8070, "passwort": ""},
                       "apps": {"netzwerkstatt": {"port": "8081", "raumcode": "1"}}}, d)
        z = server.Zentrale(BASIS, konfig_pfad=self.pfad, suchorte=[os.path.join(self.tmp, "apps")])
        self.assertEqual(z.port, 8000)
        self.assertIn("port = 8100", dateien.lesen(os.path.join(scratch, "einstellungen.ini")))
        self.assertIn("name = AG", dateien.lesen(os.path.join(scratch, "einstellungen.ini")))
        env = dateien.env_lesen(dateien.lesen(os.path.join(wettbewerb, ".env")))
        self.assertEqual((env["PORT"], env["ADMIN_PASSWORD"]), ("8200", "geheim123"))
        txt = dateien.txt_lesen(dateien.lesen(os.path.join(zeitstrahl, "einstellungen.txt")))
        self.assertEqual(txt, {"port": "8400", "passwort": "aus"})
        nw = z.konfig.app_werte("netzwerkstatt")
        self.assertNotIn("port", nw)
        self.assertEqual(nw["raumcode"], "1")
        self.assertEqual(einstellungen.port(katalog.NACH_ID["netzwerkstatt"], None, z.konfig), 8300)
        ports = {a["id"]: a["port"] for a in z.uebersicht("localhost")["apps"] if a["port"]}
        self.assertEqual(ports, {"scratch-anleitungen": 8100, "challenge-plattform": 8200,
                                 "zeitstrahl-werkstatt": 8400})
        self.assertEqual(z.uebersicht("localhost")["naechster_port"], 8500)

    def test_eigene_ports_bleiben_und_nur_einmal(self):
        scratch = self.ordner("Scratch-Anleitungen-Website", "start_server.py", "einstellungen.ini",
                              "[Website]\nport = 8002\n")
        with open(self.pfad, "w", encoding="utf-8") as d:
            json.dump({"zentrale": {"port": 8071}, "apps": {"netzwerkstatt": {"port": "9000"}}}, d)
        suchorte = [os.path.join(self.tmp, "apps")]
        z = server.Zentrale(BASIS, konfig_pfad=self.pfad, suchorte=suchorte)
        self.assertEqual(z.port, 8071)
        self.assertEqual(z.konfig.app_werte("netzwerkstatt")["port"], "9000")
        self.assertIn("port = 8002", dateien.lesen(os.path.join(scratch, "einstellungen.ini")))
        # Wer später bewusst wieder 8001 einträgt, behält das auch nach einem Neustart.
        einstellungen.speichern(z.app("scratch-anleitungen"), scratch, z.konfig, {"port": "8001"})
        server.Zentrale(BASIS, konfig_pfad=self.pfad, suchorte=suchorte)
        self.assertIn("port = 8001", dateien.lesen(os.path.join(scratch, "einstellungen.ini")))

    def test_fehlende_dateien_bekommen_neuen_port(self):
        scratch = self.ordner("Scratch-Anleitungen-Website", "start_server.py")
        zeitstrahl = self.ordner("zeitstrahl-werkstatt", "server.js")
        z = server.Zentrale(BASIS, konfig_pfad=self.pfad, suchorte=[os.path.join(self.tmp, "apps")])
        self.assertIn("port = 8100", dateien.lesen(os.path.join(scratch, "einstellungen.ini")))
        einstellungen.startbereit(z.app("zeitstrahl-werkstatt"), zeitstrahl, z.konfig)
        txt = dateien.txt_lesen(dateien.lesen(os.path.join(zeitstrahl, "einstellungen.txt")))
        self.assertEqual(txt["port"], "8400")

    def test_neue_env_hat_neuen_port(self):
        wettbewerb = self.ordner("challenge_plattform", "starter.py", ".env.example", "# PORT=8000\n")
        z = server.Zentrale(BASIS, konfig_pfad=self.pfad, suchorte=[])
        einstellungen.speichern(katalog.NACH_ID["challenge-plattform"], wettbewerb, z.konfig,
                                {"admin_passwort": "langesPasswort"})
        env = dateien.env_lesen(dateien.lesen(os.path.join(wettbewerb, ".env")))
        self.assertEqual(env["PORT"], "8200")

    def test_portvorschlag_und_konflikt_mit_zentrale(self):
        z = server.Zentrale(BASIS, konfig_pfad=self.pfad, suchorte=[])
        ordner = os.path.join(self.tmp, "eigen")
        os.makedirs(ordner)
        z.konfig.eigene_app_speichern({"art": "server", "name": "A", "ordner": ordner,
                                       "befehl": "python a.py", "port": 8500})
        z.konfig.eigene_app_speichern({"art": "server", "name": "B", "ordner": ordner,
                                       "befehl": "python b.py", "port": 8000})
        daten = z.uebersicht("localhost")
        self.assertEqual(daten["naechster_port"], 8600)
        b = next(a for a in daten["apps"] if a["name"] == "B")
        self.assertIn("die Schulapp-Zentrale", b["portkonflikt"])



class ZipAppTest(unittest.TestCase):
    """„App hinzufügen → ZIP-Datei“: hochladen, prüfen, entpacken, ersetzen, entfernen."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.z.prozesse = server.Prozesse(os.path.join(self.tmp, "logs"))
        self.z.sicherungen_ordner = os.path.join(self.tmp, "sicherungen")
        self.z.apps_ordner = os.path.join(self.tmp, "apps")
        self.z.konto.passwort_setzen("geheim12")

    def zip_bauen(self, dateien, name="app.zip", link=None):
        pfad = os.path.join(self.tmp, name)
        with zipfile.ZipFile(pfad, "w") as zip_:
            for datei, inhalt in dateien.items():
                zip_.writestr(datei, inhalt)
            if link:
                info = zipfile.ZipInfo(link)
                info.external_attr = (0o120777 << 16)
                zip_.writestr(info, "/etc/passwd")
        return pfad

    def hochladen(self, pfad, name="Mein_Tafel-Bild.zip"):
        with open(pfad, "rb") as datei:
            return self.z.zip_hochladen(datei, os.path.getsize(pfad), name)

    def test_oberordner_faellt_weg_und_startdatei(self):
        pfad = self.zip_bauen({"tafel/index.html": "<h1>Hallo</h1>", "tafel/js/app.js": "1",
                               "__MACOSX/tafel/._index.html": "x", "tafel/.DS_Store": "x"})
        info = self.hochladen(pfad)
        self.assertEqual(info["startdatei"], "index.html")
        self.assertEqual(info["dateien"], 2)
        self.assertEqual(info["name"], "Mein Tafel Bild")
        self.assertEqual(info["id"], "mein-tafel-bild")
        app_id = self.z.eigene_app_speichern({"art": "ordner", "name": info["name"], "zip": info["kennung"],
                                              "startdatei": info["startdatei"]})
        ordner = os.path.join(self.z.apps_ordner, app_id)
        self.assertTrue(os.path.isfile(os.path.join(ordner, "index.html")))
        self.assertTrue(os.path.isfile(os.path.join(ordner, "js", "app.js")))
        self.assertFalse(os.path.exists(os.path.join(ordner, "__MACOSX")))
        self.assertEqual(self.z.statische_datei(app_id, "index.html"), os.path.join(os.path.realpath(ordner), "index.html"))
        uebersicht = next(a for a in self.z.uebersicht("localhost")["apps"] if a["id"] == app_id)
        self.assertTrue(uebersicht["zip"])
        self.assertTrue(uebersicht["installiert"])
        self.assertEqual(uebersicht["url_schueler"], f"/apps/{app_id}/index.html")
        # Die hochgeladene Datei ist danach weg
        self.assertEqual([n for n in os.listdir(self.z.sicherungen_ordner) if n.startswith(".tmp-")], [])
        # Bearbeiten (wie im Dialog) behält die Herkunft
        eintrag = dict(self.z.konfig.app(app_id)["eintrag"], name="Neuer Name")
        self.z.eigene_app_speichern(eintrag)
        self.assertTrue(self.z.konfig.app(app_id)["zip"])
        # Entfernen löscht den eigenen Ordner mit
        self.z.eigene_app_entfernen(app_id)
        self.assertFalse(os.path.exists(ordner))

    def test_startdatei_in_unterordner(self):
        info = self.hochladen(self.zip_bauen({"README.md": "x", "package.json": "{}", "dist/index.html": "a",
                                              "dist/assets/a.js": "1"}))
        self.assertEqual(info["startdatei"], "dist/index.html")
        self.assertEqual(zip_apps.startdatei_finden(["b/seite.html", "start.html"]), "start.html")
        self.assertEqual(zip_apps.startdatei_finden(["x/y/index.html", "x/a.html"]), "x/a.html")
        # Quellcode statt fertig gebaut: Hinweis
        info = self.hochladen(self.zip_bauen({"index.html": "a", "package.json": "{}", "src/main.js": "1"}, "q.zip"))
        self.assertIn("gebaut", info["hinweis"])

    def test_unsichere_zip_dateien(self):
        faelle = {
            "pfad": self.zip_bauen({"index.html": "a", "../../boese.html": "x"}, "pfad.zip"),
            "absolut": self.zip_bauen({"index.html": "a", "/etc/boese.html": "x"}, "absolut.zip"),
            "link": self.zip_bauen({"index.html": "a"}, "link.zip", link="verweis"),
            "leer": self.zip_bauen({"__MACOSX/x": "x"}, "leer.zip"),
            "server": self.zip_bauen({"server.py": "print(1)", "requirements.txt": ""}, "server.zip"),
            "ohne_html": self.zip_bauen({"bild.png": "x"}, "bild.zip"),
        }
        kaputt = os.path.join(self.tmp, "kaputt.zip")
        with open(kaputt, "wb") as datei:
            datei.write(b"PK nicht wirklich")
        faelle["kaputt"] = kaputt
        for fall, pfad in faelle.items():
            with self.subTest(fall=fall), self.assertRaises(ValueError):
                self.hochladen(pfad)
        self.assertEqual([n for n in os.listdir(self.z.sicherungen_ordner) if n.startswith(".tmp-")], [])
        with self.assertRaises(ValueError):
            self.z.zip_hochladen(io.BytesIO(b""), 0, "x.zip")
        with self.assertRaises(ValueError):
            self.z.eigene_app_speichern({"art": "ordner", "name": "A", "zip": "gibt-es-nicht"})

    def test_zu_gross(self):
        pfad = self.zip_bauen({"index.html": "a" * 5000, "b.html": "b" * 5000})
        with mock.patch.object(zip_apps, "MAX_ENTPACKT", 6000):
            with self.assertRaises(ValueError):
                self.hochladen(pfad)
            # Auch wenn die Angaben in der ZIP-Datei lügen: beim Entpacken wird mitgezählt
            ziel = os.path.join(self.tmp, "ziel")
            with mock.patch.object(zip_apps, "pruefen", lambda p: {}), self.assertRaises(ValueError):
                zip_apps.entpacken(pfad, ziel)
            self.assertFalse(os.path.exists(ziel))
        self.assertEqual([n for n in os.listdir(self.tmp) if n.startswith(".tmp-")], [])

    def test_belegter_ordner(self):
        info = self.hochladen(self.zip_bauen({"index.html": "a"}))
        os.makedirs(os.path.join(self.z.apps_ordner, info["id"]))
        with open(os.path.join(self.z.apps_ordner, info["id"], "fremd.txt"), "w") as datei:
            datei.write("x")
        with self.assertRaises(ValueError):
            self.z.eigene_app_speichern({"art": "ordner", "name": info["name"], "zip": info["kennung"]})
        self.assertIsNone(self.z.konfig.app(info["id"]))
        self.assertTrue(os.path.exists(os.path.join(self.z.apps_ordner, info["id"], "fremd.txt")))

    def test_ersetzen(self):
        info = self.hochladen(self.zip_bauen({"index.html": "alt", "alt.js": "1"}))
        app_id = self.z.eigene_app_speichern({"art": "ordner", "name": "Tafel", "zip": info["kennung"]})
        self.z.konfig.app_setzen(app_id, sichtbar=False)
        ordner = os.path.join(self.z.apps_ordner, app_id)
        neu = self.hochladen(self.zip_bauen({"v2/index.html": "neu", "v2/neu.js": "2"}, "neu.zip"))
        ergebnis = self.z.zip_ersetzen(app_id, neu["kennung"])
        self.assertEqual(ergebnis["startdatei"], "index.html")
        with open(os.path.join(ordner, "index.html")) as datei:
            self.assertEqual(datei.read(), "neu")
        self.assertFalse(os.path.exists(os.path.join(ordner, "alt.js")))
        self.assertFalse(self.z.sichtbar(self.z.app(app_id)))  # Einstellungen bleiben
        self.assertEqual([n for n in os.listdir(self.z.apps_ordner) if n.startswith(".tmp-")], [])
        # Fehlt die bisherige Startdatei, gilt die neue
        drei = self.hochladen(self.zip_bauen({"start.html": "drei"}, "drei.zip"))
        self.assertEqual(self.z.zip_ersetzen(app_id, drei["kennung"])["startdatei"], "start.html")
        self.assertEqual(self.z.app(app_id)["startseite"], "start.html")
        # Kaputte ZIP-Datei: alter Stand bleibt
        with self.assertRaises(ValueError):
            self.z.zip_ersetzen(app_id, "gibt-es-nicht")
        self.assertTrue(os.path.isfile(os.path.join(ordner, "start.html")))

    def test_fremde_ordner_bleiben_unangetastet(self):
        """Ein von Hand eingetragener HTML-Ordner wird weder ersetzt noch gelöscht."""
        ordner = os.path.join(self.tmp, "eigener-ordner")
        os.makedirs(ordner)
        with open(os.path.join(ordner, "index.html"), "w") as datei:
            datei.write("x")
        app_id = self.z.eigene_app_speichern({"art": "ordner", "name": "Hand", "ordner": ordner, "quelle": "zip"})
        info = self.hochladen(self.zip_bauen({"index.html": "a"}))
        with self.assertRaises(ValueError):
            self.z.zip_ersetzen(app_id, info["kennung"])
        self.z.eigene_app_entfernen(app_id)
        self.assertTrue(os.path.isfile(os.path.join(ordner, "index.html")))

    def test_ueber_http(self):
        port = freier_port()
        httpd = server.erstellen(self.z, port, "127.0.0.1")
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        oeffner = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(), urllib.request.ProxyHandler({}))
        basis = f"http://127.0.0.1:{port}"

        def post(pfad, koerper, kopf=None):
            req = urllib.request.Request(basis + pfad, data=koerper,
                                         headers={"Content-Type": "application/json", "X-Zentrale": "1", **(kopf or {})})
            try:
                with oeffner.open(req) as antwort:
                    return antwort.status, json.loads(antwort.read())
            except urllib.error.HTTPError as fehler:
                return fehler.code, json.loads(fehler.read())

        with open(self.zip_bauen({"tafel/index.html": "<p>Tafel</p>"}), "rb") as datei:
            inhalt = datei.read()
        zip_kopf = {"Content-Type": "application/zip", "X-Dateiname": "Klassen%20Tafel.zip"}
        self.assertEqual(post("/api/zip/hochladen", inhalt, zip_kopf)[0], 401)
        self.assertEqual(post("/api/anmelden", json.dumps({"passwort": "geheim12"}).encode())[0], 200)
        status, info = post("/api/zip/hochladen", inhalt, zip_kopf)
        self.assertEqual(status, 200, info)
        self.assertEqual(info["name"], "Klassen Tafel")
        status, antwort = post("/api/eigene-apps", json.dumps({"art": "ordner", "name": info["name"], "symbol": "🧮",
                                                               "zip": info["kennung"], "quelle": "zip"}).encode())
        self.assertEqual(status, 200, antwort)
        with oeffner.open(f"{basis}/apps/{antwort['id']}/index.html") as seite:
            self.assertIn(b"Tafel", seite.read())
        status, info = post("/api/zip/hochladen", inhalt, zip_kopf)
        status, ergebnis = post(f"/api/apps/{antwort['id']}/zip", json.dumps({"kennung": info["kennung"]}).encode())
        self.assertEqual(status, 200, ergebnis)
        self.assertEqual(post("/api/zip/hochladen", b"kein zip", zip_kopf)[0], 400)


class DemoTest(unittest.TestCase):
    """Test-Modus: Demo-Klasse mit Demo-Kindern und Demo-Lehrkraft, nur für Admins."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.pfad = os.path.join(self.tmp, "z.json")
        self.z = server.Zentrale(BASIS, konfig_pfad=self.pfad, suchorte=[])
        self.admin = self.z.konto.konto(self.z.konto.einrichten("Herr Wagner", "wagner", "geheim12"))
        self.mueller = self.z.konto.konto(self.z.konto.anlegen("Frau Müller", "mueller")[0])
        self.nw_ordner = os.path.join(self.tmp, "nw")
        os.makedirs(os.path.join(self.nw_ordner, "netzwerkstatt-klassen"))
        self.z.ordner = lambda app: self.nw_ordner if app["id"] == "netzwerkstatt" else None
        self.z.prozesse.laeuft = lambda app_id: False

    def arbeit(self, klassen_id):
        pfad = os.path.join(self.nw_ordner, "netzwerkstatt-klassen", klassen_id + ".json")
        with open(pfad, "w") as d:
            d.write("{}")
        return pfad

    def test_getrennt_von_echten_klassen(self):
        z = self.z
        z.demo.einschalten()
        demo = z.klassen.demo
        self.assertEqual((demo["name"], len(demo["kinder"])), ("Demo-Klasse", 8))
        self.assertEqual(z.klassen.liste, [])
        self.assertEqual(z.klassen.fuer(self.admin), [demo])
        self.assertEqual(z.klassen.fuer(self.mueller), [])
        self.assertNotIn("Kim Sommer", [k["name"] for k in z.konto.uebersicht()])
        self.assertNotIn("Kim Sommer", [k["name"] for k in z.uebersicht("x", self.admin)["lehrkraefte"]])
        for passwort in ("", "None"):
            with self.assertRaises(ValueError):
                z.konto.anmelden(passwort, "10.0.0.1", "kim.sommer")
        # Nicht sichern, nicht wie eine echte Klasse löschen oder weitergeben
        with self.assertRaises(ValueError):
            klassensicherung.erstellen(z, self.admin, [demo["id"]], os.path.join(self.tmp, "s.zip"))
        with self.assertRaises(PermissionError):
            klassensicherung.loeschen(z, self.admin, demo["id"])
        with self.assertRaises(PermissionError):
            z.klassen.lehrkraefte_setzen(self.admin, demo["id"], [self.mueller["id"]])
        # Bleibt nach einem Neustart, und nie mit mehr Rechten
        z.konfig.daten["demo"]["konto"]["rolle"] = "admin"
        z.konfig.speichern()
        neu = server.Zentrale(BASIS, konfig_pfad=self.pfad, suchorte=[])
        self.assertEqual(neu.klassen.demo["id"], demo["id"])
        self.assertEqual(neu.konfig.daten["demo"]["konto"]["rolle"], "lehrkraft")

    def test_startseite_ohne_echte_klassen(self):
        z = self.z
        z.demo.einschalten()
        code = z.klassen.demo["code"]
        # Alle anderen merken nichts, auch nicht mit einem alten Code
        for alt in ("", "ZZZZZ"):
            seite = z.startseite("x", alt, "10.0.0.1", None)
            self.assertEqual((seite["klassen"], seite["klasse"], seite.get("code_falsch")), (False, None, None))
        self.assertEqual(len(z.startseite("x", code.lower(), "10.0.0.1", None)["kinder"]), 8)
        token, _ = z.demo.als_kind(z.klassen.demo["kinder"][0]["id"])
        for c in (code, ""):
            seite = z.startseite("x", c, "10.0.0.1", token)
            self.assertEqual((seite["kind"]["name"], seite["klasse"]["demo"]), ("Aylin", True))
        z.demo.ausschalten()
        self.assertFalse(z.startseite("x", code, "10.0.0.1", token)["klassen"])
        # Mit echten Klassen gelten beide Codes, und ohne Code ist kein Kind ohne Karte drin
        z.demo.einschalten()
        echte = z.klassen.anlegen(self.mueller, "5a")
        z.kinder.hinzufuegen(self.mueller, echte["id"], ["Mia"])
        self.assertNotIn("demo", z.startseite("x", echte["code"], "10.0.0.1", None)["klasse"])
        self.assertTrue(z.startseite("x", z.klassen.demo["code"], "10.0.0.1", None)["klasse"]["demo"])
        with self.assertRaises(PermissionError):
            z.kinder.sitzung_ohne_code(echte, echte["kinder"][0]["id"])

    def test_einmalschluessel(self):
        z = self.z
        z.demo.einschalten()
        z.mit_schluessel = lambda app: 8300 if app["id"] == "netzwerkstatt" else None
        z.klassen.anlegen(self.mueller, "5a")
        kim = z.konto.mit_demo(z.konfig.daten["demo"]["konto"]["id"])
        geheim = z.schluessel.geheimnis("netzwerkstatt")
        inhalt = schluessel_lesen(z.lehrkraft_ziel("netzwerkstatt", kim, "x").split("#zentrale=")[1], geheim)
        self.assertEqual((inhalt["rolle"], inhalt["name"], [k["name"] for k in inhalt["klassen"]]),
                         ("lehrkraft", "Kim Sommer", ["Demo-Klasse"]))
        token, code = z.demo.als_kind(z.klassen.demo["kinder"][1]["id"])
        inhalt = schluessel_lesen(z.schueler_ziel("netzwerkstatt", "x", code, "10.0.0.1", token).split("#zentrale=")[1], geheim)
        self.assertEqual((inhalt["rolle"], inhalt["name"]), ("kind", "Ben"))

    def test_zuruecksetzen_und_ausschalten(self):
        z = self.z
        echte = self.arbeit(z.klassen.anlegen(self.mueller, "5a")["id"])
        z.demo.einschalten()
        alt, kim = z.klassen.demo, z.konfig.daten["demo"]["konto"]["id"]
        arbeit = self.arbeit(alt["id"])
        token, _ = z.demo.als_kind(alt["kinder"][0]["id"])
        z.konfig.profil_speichern({"name": "Probe", "apps": []}, kim)
        z.konfig.profil_speichern({"name": "Echt", "apps": []}, self.mueller["id"])
        z.demo.zuruecksetzen()
        self.assertFalse(os.path.exists(arbeit))
        self.assertIsNone(z.kinder.gueltig(token))
        self.assertEqual([p["name"] for p in z.konfig.profile], ["Echt"])
        self.assertEqual(z.klassen.demo["code"], alt["code"])
        self.assertNotEqual(z.klassen.demo["id"], alt["id"])
        arbeit = self.arbeit(z.klassen.demo["id"])
        z.demo.ausschalten()
        self.assertFalse(os.path.exists(arbeit))
        self.assertTrue(os.path.exists(echte))
        self.assertIsNone(z.klassen.demo)
        self.assertEqual([k["name"] for k in z.klassen.liste], ["5a"])
        with self.assertRaises(ValueError):
            z.demo.zuruecksetzen()
        z.demo.einschalten()
        self.assertEqual(z.konfig.daten["demo"]["konto"]["id"], kim)

    def test_als_lehrkraft_und_zurueck(self):
        z = self.z
        z.demo.einschalten()
        admin = z.konto.sitzung_neu(self.admin["id"])
        token = z.demo.als_lehrkraft(self.admin, admin)
        kim = z.konto.gueltig(token)
        self.assertEqual((kim["name"], kim["rolle"]), ("Kim Sommer", "lehrkraft"))
        stand = z.uebersicht("x", kim)
        self.assertEqual([k["name"] for k in stand["klassen"]], ["Demo-Klasse"])
        self.assertTrue(stand["gibt_klassen"] and stand["ich"]["demo"])
        self.assertIsNone(server.darf(kim, "POST", "/api/demo/zurueck"))
        for pfad in ("/api/demo/kind", "/api/demo/ausschalten", "/api/konten", "/api/klassen", "/api/ich", "/api/ich/passwort"):
            self.assertIsNotNone(server.darf(kim, "POST", pfad), pfad)
        self.assertIsNotNone(server.darf({**self.mueller, "muss_aendern": False}, "POST", "/api/demo/einschalten"))
        with self.assertRaises(PermissionError):
            z.demo.als_lehrkraft(self.mueller, "egal")
        self.assertEqual(z.konto.zurueck(token), admin)
        self.assertIsNone(z.konto.gueltig(token))
        self.assertEqual(z.konto.gueltig(admin)["name"], "Herr Wagner")
        with self.assertRaises(PermissionError):
            z.konto.zurueck(admin)  # eine normale Sitzung führt nirgends hin zurück
        # Abmelden als Kim meldet auch den Admin ab, und ohne Admin endet Kim
        token = z.demo.als_lehrkraft(self.admin, admin)
        z.konto.abmelden(token)
        self.assertIsNone(z.konto.gueltig(admin))
        admin = z.konto.sitzung_neu(self.admin["id"])
        token = z.demo.als_lehrkraft(self.admin, admin)
        z.konto.abmelden(admin)
        self.assertIsNone(z.konto.gueltig(token))


class KlassenSicherungTest(unittest.TestCase):
    """Klassen sichern, löschen und wieder einspielen (Schuljahreswechsel)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.z = server.Zentrale(BASIS, konfig_pfad=os.path.join(self.tmp, "z.json"), suchorte=[])
        self.admin = self.z.konto.konto(self.z.konto.einrichten("Herr Wagner", "wagner", "geheim12"))
        self.mueller = self.z.konto.konto(self.z.konto.anlegen("Frau Müller", "mueller")[0])
        self.becker = self.z.konto.konto(self.z.konto.anlegen("Herr Becker", "becker")[0])
        self.k5a = self.z.klassen.anlegen(self.mueller, "5a", ["netzwerkstatt", "zeitstrahl-werkstatt"])
        self.z.klassen.lehrkraefte_setzen(self.mueller, self.k5a["id"], [self.becker["id"]], self.mueller["id"])
        self.z.kinder.hinzufuegen(self.mueller, self.k5a["id"], ["Mia", "Ben"])
        # Beide Apps installiert, keine läuft: Die Zentrale arbeitet mit den Dateien
        self.nw_ordner = os.path.join(self.tmp, "nw")
        self.zs_ordner = os.path.join(self.tmp, "zs")
        ordner = {"netzwerkstatt": self.nw_ordner, "zeitstrahl-werkstatt": self.zs_ordner}
        for pfad in ordner.values():
            os.makedirs(pfad)
        self.z.ordner = lambda app: ordner.get(app["id"])
        self.z.prozesse.laeuft = lambda app_id: False
        kid = self.k5a["id"]
        os.makedirs(os.path.join(self.nw_ordner, "netzwerkstatt-klassen"))
        with open(os.path.join(self.nw_ordner, "netzwerkstatt-klassen", kid + ".json"), "w") as d:
            json.dump({"students": [{"name": "Mia"}, {"name": "Lehrkraft", "teacher": True}],
                       "works": {"s1": {"t1": {}, "t2": {}}}, "customTasks": []}, d)
        zs = os.path.join(self.zs_ordner, "daten", "klassen", kid)
        os.makedirs(os.path.join(zs, "abgaben"))
        with open(os.path.join(zs, "aufgabe.json"), "w") as d:
            json.dump({"thema": "Reformation", "freigabeVon": self.mueller["id"]}, d)
        with open(os.path.join(zs, "abgaben", "luthers-weg-K7M2X.json"), "w") as d:
            d.write("{}")

    def zip_bauen(self, konto, ids):
        pfad = os.path.join(self.tmp, "sicherung.zip")
        klassensicherung.erstellen(self.z, konto, ids, pfad)
        return pfad

    def test_loeschen_vorschau_und_rechte(self):
        v = klassensicherung.uebersicht(self.z, self.mueller, self.k5a["id"])
        self.assertEqual(v["kinder"], 2)
        self.assertEqual({a["app"]: a["beschreibung"] for a in v["apps"]},
                         {"netzwerkstatt": "1 Kind, 2 Arbeiten", "zeitstrahl-werkstatt": "1 Zeitstrahl der Gruppen"})
        # Mitbetreuen heißt nicht löschen
        with self.assertRaises(PermissionError):
            klassensicherung.uebersicht(self.z, self.becker, self.k5a["id"])
        with self.assertRaises(PermissionError):
            klassensicherung.loeschen(self.z, self.becker, self.k5a["id"])
        # Sichern darf sie
        self.zip_bauen(self.becker, [self.k5a["id"]])
        # Die Rechte gelten auch über die Verwaltung
        self.becker = {**self.becker, "muss_aendern": False}
        self.assertIsNone(server.darf(self.becker, "GET", f"/api/klassen/{self.k5a['id']}/loeschen-vorschau"))
        self.assertIsNone(server.darf(self.becker, "GET", "/api/klassen-sicherung"))
        self.assertIsNotNone(server.darf(self.becker, "POST", "/api/klassen-sicherung/hochladen"))
        self.assertIsNotNone(server.darf(self.becker, "POST", "/api/klassen-sicherung/einspielen"))

    def test_sichern_loeschen_einspielen(self):
        kid = self.k5a["id"]
        pfad = self.zip_bauen(self.mueller, [kid])
        with zipfile.ZipFile(pfad) as zip_:
            namen = set(zip_.namelist())
        self.assertIn(f"klassen/{kid}/netzwerkstatt/{kid}.json", namen)
        self.assertIn(f"klassen/{kid}/zeitstrahl-werkstatt/abgaben/luthers-weg-K7M2X.json", namen)

        klassensicherung.loeschen(self.z, self.mueller, kid)
        self.assertFalse(os.path.exists(os.path.join(self.nw_ordner, "netzwerkstatt-klassen", kid + ".json")))
        self.assertFalse(os.path.exists(os.path.join(self.zs_ordner, "daten", "klassen", kid)))
        self.assertEqual(self.z.klassen.liste, [])

        # Einspielen nur als Admin; Frau Müller ist danach wieder Hauptlehrkraft
        with self.assertRaises(PermissionError):
            klassensicherung.wiederherstellen(self.z, self.mueller, pfad, [kid])
        inhalt = klassensicherung.vorschau(self.z, klassensicherung.lesen(pfad))
        self.assertEqual(inhalt["klassen"][0]["lehrkraft"], "Frau Müller")
        self.assertFalse(inhalt["klassen"][0]["vorhanden"])
        ergebnis = klassensicherung.wiederherstellen(self.z, self.admin, pfad, [kid])
        self.assertEqual((ergebnis[0]["name"], ergebnis[0]["hinweise"]), ("5a", []))
        klasse = self.z.klassen.klasse(kid)
        self.assertEqual((klasse["haupt"], klasse["zugriff"], klasse["code"]),
                         (self.mueller["id"], [self.becker["id"]], self.k5a["code"]))
        self.assertEqual([k["name"] for k in klasse["kinder"]], ["Mia", "Ben"])
        self.assertTrue(os.path.exists(os.path.join(self.nw_ordner, "netzwerkstatt-klassen", kid + ".json")))
        self.assertTrue(os.path.exists(os.path.join(self.zs_ordner, "daten", "klassen", kid, "abgaben", "luthers-weg-K7M2X.json")))
        # Ein zweites Mal geht nicht, solange es die Klasse gibt
        with self.assertRaises(ValueError):
            klassensicherung.wiederherstellen(self.z, self.admin, pfad, [kid])

    def test_einspielen_ohne_lehrkraft_und_mit_vergebenem_code(self):
        kid = self.k5a["id"]
        pfad = self.zip_bauen(self.admin, [kid])
        klassensicherung.loeschen(self.z, self.admin, kid)
        self.z.konto.entfernen(self.mueller["id"], self.admin["id"])
        neu = self.z.klassen.anlegen(self.admin, "6b", [])
        neu["code"] = self.k5a["code"]  # inzwischen vergeben
        hinweise = klassensicherung.wiederherstellen(self.z, self.admin, pfad, [kid])[0]["hinweise"]
        klasse = self.z.klassen.klasse(kid)
        self.assertEqual(klasse["haupt"], self.admin["id"])
        self.assertNotEqual(klasse["code"], self.k5a["code"])
        self.assertEqual(len(hinweise), 2)

    def test_kaputte_sicherung(self):
        boese = os.path.join(self.tmp, "boese.zip")
        with zipfile.ZipFile(boese, "w") as zip_:
            zip_.writestr(klassensicherung.INHALT, json.dumps({"typ": "klassen-sicherung", "klassen": []}))
            zip_.writestr("klassen/../../x", "x")
        with self.assertRaises(ValueError):
            klassensicherung.lesen(boese)
        with zipfile.ZipFile(boese, "w") as zip_:
            zip_.writestr("sicherung.json", "{}")
        with self.assertRaises(ValueError):
            klassensicherung.lesen(boese)

    def test_laufende_app(self):
        # Läuft die App, übernimmt sie Sichern und Löschen selbst
        aufrufe = []
        kid = self.k5a["id"]

        class App(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.antwort({"app": "netzwerkstatt", "zentrale": 1, "zentraleAktiv": True})

            def do_POST(self):
                daten = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                inhalt = schluessel_lesen(daten["key"], geheim)
                aufrufe.append((self.path, inhalt["rolle"], inhalt["klassen"]))
                if inhalt["rolle"] == "klasse-sichern":
                    return self.antwort({"ok": True, "dateien": {kid + ".json": "e30="}, "beschreibung": "3 Kinder, 4 Arbeiten"})
                self.antwort({"ok": True})

            def antwort(self, wert):
                text = json.dumps(wert).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)

        geheim = self.z.schluessel.geheimnis("netzwerkstatt")
        port = freier_port()
        httpd = http.server.HTTPServer(("127.0.0.1", port), App)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.z.prozesse.laeuft = lambda app_id: app_id == "netzwerkstatt"
        with mock.patch.object(einstellungen, "port", lambda app, ordner, konfig: port):
            v = klassensicherung.uebersicht(self.z, self.mueller, kid)
            self.assertIn({"app": "netzwerkstatt", "name": "NetzWerkstatt", "symbol": self.z.app("netzwerkstatt")["symbol"],
                           "beschreibung": "3 Kinder, 4 Arbeiten"}, v["apps"])
            klassensicherung.loeschen(self.z, self.mueller, kid)
        self.assertEqual(aufrufe[-1], ("/api/zentrale/klasse", "klasse-loeschen", [{"id": kid, "name": "5a"}]))
        # Die Datei rührt die Zentrale dann nicht an, das macht die App
        self.assertTrue(os.path.exists(os.path.join(self.nw_ordner, "netzwerkstatt-klassen", kid + ".json")))

    def test_konto_geloescht_wettbewerbe_an_admin(self):
        """Läuft der Coding-Wettbewerb nicht, ändert die Zentrale seine Datenbank selbst."""
        import sqlite3
        wb = os.path.join(self.tmp, "wb")
        os.makedirs(os.path.join(wb, "data"))
        alte_ordner = self.z.ordner
        self.z.ordner = lambda app: wb if app["id"] == "challenge-plattform" else alte_ordner(app)
        db = sqlite3.connect(os.path.join(wb, "data", "challenge.db"))
        db.executescript("""
            CREATE TABLE beteiligungen (id INTEGER PRIMARY KEY, challenge_id INTEGER, konto TEXT, besitzer BOOLEAN);
            CREATE TABLE lehrkraefte (konto TEXT PRIMARY KEY, name TEXT);
        """)
        m, a, b = self.mueller["id"], self.admin["id"], self.becker["id"]
        db.executemany("INSERT INTO beteiligungen (challenge_id, konto, besitzer) VALUES (?, ?, ?)", [
            (1, m, 1),             # eigener Wettbewerb
            (2, m, 1), (2, a, 0),  # eigener, mit dem Admin geteilt
            (3, b, 1), (3, m, 0),  # Beckers, von Frau Müller mitbetreut
        ])
        db.executemany("INSERT INTO lehrkraefte VALUES (?, ?)", [(m, "Frau Müller"), (b, "Herr Becker")])
        db.commit()
        db.close()
        self.assertEqual(klassensicherung.konto_uebergeben(self.z, m, a), [])
        db = sqlite3.connect(os.path.join(wb, "data", "challenge.db"))
        self.assertEqual(sorted(db.execute("SELECT challenge_id, konto, besitzer FROM beteiligungen")),
                         [(1, a, 1), (2, a, 1), (3, b, 1)])
        self.assertEqual([z[0] for z in db.execute("SELECT konto FROM lehrkraefte")], [b])
        db.close()

    def test_digilernbuehne_erkannt_und_uebergabe_nachgeholt(self):
        """Selbst ergänzte DigiLernbühne: Anmeldung über das Repo erkannt, gelöschte Konten
        werden gemerkt und geschickt, sobald sie läuft und Schlüssel annimmt."""
        dlb = self.z.konfig.eigene_app_speichern({"name": "DigiLernbühne", "art": "server", "quelle": "release",
                                                  "repo": "https://github.com/Obi-Wahn/digilernbuehne",
                                                  "befehl": "{programm} -addr :{port}", "port": 8600})
        app = self.z.app(dlb)
        self.assertEqual(app["zentrale_anmeldung"]["umgebung"], "DIGILERNBUEHNE_ZENTRALE_SCHLUESSEL")
        self.assertIn("DIGILERNBUEHNE_ZENTRALE_SCHLUESSEL", self.z._app_umgebung(app))
        andere = self.z.konfig.eigene_app_speichern({"name": "Etwas", "art": "server", "repo": "Obi-Wahn/etwas",
                                                     "befehl": "x", "port": 8700})
        self.assertNotIn("zentrale_anmeldung", self.z.app(andere))

        aufrufe = []

        def aufruf(z, app, port, pfad, rolle, klasse=None, **mehr):
            aufrufe.append((app["id"], pfad, rolle, mehr))
            return {"ok": True}

        laeuft = {"port": None}
        with mock.patch.object(self.z, "mit_schluessel", lambda app: laeuft["port"] if app["id"] == dlb else None), \
                mock.patch.object(klassensicherung, "_aufruf", aufruf):
            # Läuft nicht: gemerkt, kein Hinweis
            self.assertEqual(klassensicherung.konto_uebergeben(self.z, self.becker["id"], self.mueller["id"]), [])
            klassensicherung.konto_uebergeben(self.z, self.mueller["id"], self.admin["id"])
            self.assertEqual(aufrufe, [])
            self.assertEqual(self.z.konfig.app_werte(dlb)["offene_uebergaben"],
                             [[self.becker["id"], self.admin["id"]], [self.mueller["id"], self.admin["id"]]])
            # Läuft: beides geschickt, nichts mehr offen
            laeuft["port"] = 8600
            klassensicherung.uebergaben_nachholen(self.z, app)
        self.assertEqual([(a[2], a[3]["kennung"], a[3]["an"]) for a in aufrufe],
                         [("konto-uebergeben", self.becker["id"], self.admin["id"]),
                          ("konto-uebergeben", self.mueller["id"], self.admin["id"])])
        self.assertNotIn("offene_uebergaben", self.z.konfig.app_werte(dlb))

    def test_digilernbuehne_namensliste_nur_auf_wunsch(self):
        """Die Klassenliste geht nur an Fassungen der DigiLernbühne, die danach fragen."""
        dlb = self.z.konfig.eigene_app_speichern({"name": "DigiLernbühne", "art": "server", "quelle": "release",
                                                  "repo": "https://github.com/Obi-Wahn/digilernbuehne",
                                                  "befehl": "{programm} -addr :{port}", "port": 8600})
        k = self.z.klassen.anlegen(self.mueller, "5b", [dlb])
        ben, mia = self.z.kinder.hinzufuegen(self.mueller, k["id"], ["Ben", "Mia"])
        token = self.z.kinder.anmelden(k["code"], mia["id"], mia["pin"], "10.0.0.1")
        info = {"app": "digilernbuehne", "zentrale": 1, "zentraleAktiv": True}
        anmeldung = {"lehrkraft": "/lehrkraft", "schueler": "/schueler"}
        faelle = [({}, False), ({"anmeldung": dict(anmeldung, namensliste=False)}, False),
                  ({"anmeldung": dict(anmeldung, namensliste=True)}, True)]
        for mehr, erwartet in faelle:
            with self.subTest(mehr=mehr), mock.patch.object(self.z, "mit_schluessel", lambda app: 8600), \
                    mock.patch.object(self.z, "sichtbar", lambda app: True), \
                    mock.patch.object(self.z.schluessel, "info", lambda app, port, warten=True: dict(info, **mehr)):
                ziel = self.z.schueler_ziel(dlb, "pi.local", "", "10.0.0.1", token)
            self.assertTrue(ziel.startswith("http://pi.local:8600/schueler#zentrale="))
            inhalt = schluessel_lesen(ziel.split("#zentrale=")[1], self.z.schluessel.geheimnis(dlb))
            self.assertEqual(inhalt["name"], "Mia")
            self.assertEqual(inhalt.get("kinder"), [{"id": ben["id"], "name": "Ben"}, {"id": mia["id"], "name": "Mia"}] if erwartet else None)

    def test_digilernbuehne_listen_vorab(self):
        """Öffnet eine Lehrkraft die DigiLernbühne, schickt die Zentrale vorher die Listen ihrer Klassen."""
        dlb = self.z.konfig.eigene_app_speichern({"name": "DigiLernbühne", "art": "server", "quelle": "release",
                                                  "repo": "https://github.com/Obi-Wahn/digilernbuehne",
                                                  "befehl": "{programm} -addr :{port}", "port": 8600})
        k = self.z.klassen.anlegen(self.mueller, "5b", [dlb])
        ben, mia = self.z.kinder.hinzufuegen(self.mueller, k["id"], ["Ben", "Mia"])
        self.z.klassen.anlegen(self.mueller, "ohne Kinder", [dlb])
        fremd = self.z.klassen.anlegen(self.becker, "6c", [dlb])
        self.z.kinder.hinzufuegen(self.becker, fremd["id"], ["Tom"])
        empfangen, verhalten = [], {"status": 200, "warten": 0}

        class App(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                daten = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                time.sleep(verhalten["warten"])
                empfangen.append((self.path, daten["key"]))
                self.send_response(verhalten["status"])
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), App)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]

        def oeffnen(vorab=True):
            empfangen.clear()
            info = {"app": "digilernbuehne", "zentrale": 1, "zentraleAktiv": True, "anmeldung": {"namenslisteVorab": vorab}}
            with mock.patch.object(self.z, "mit_schluessel", lambda app: port), \
                    mock.patch.object(self.z.schluessel, "info", lambda app, port, warten=True: info):
                ziel = self.z.lehrkraft_ziel(dlb, self.mueller, "pi.local")
            self.assertTrue(ziel.startswith(f"http://pi.local:{port}/lehrkraft#zentrale="))
            self.assertNotIn("kinder", schluessel_lesen(ziel.split("#zentrale=")[1], self.z.schluessel.geheimnis(dlb)))

        oeffnen()
        # Je eigener Klasse mit Kindern eine Liste, keine fremde und keine leere
        self.assertEqual({p for p, _ in empfangen}, {"/api/zentrale/klassenliste"})
        inhalte = [schluessel_lesen(key, self.z.schluessel.geheimnis(dlb)) for _, key in empfangen]
        self.assertEqual({i["rolle"] for i in inhalte}, {"klassenliste"})
        listen = {i["klassen"][0]["id"]: i["kinder"] for i in inhalte}
        self.assertEqual(set(listen), {x["id"] for x in self.z.klassen.fuer(self.mueller) if x.get("kinder")})
        self.assertNotIn(fremd["id"], listen)
        self.assertEqual(listen[k["id"]], [{"id": ben["id"], "name": "Ben"}, {"id": mia["id"], "name": "Mia"}])
        # Ältere Fassungen fragen nicht danach
        for alt in (False, None, "ja"):
            oeffnen(alt)
            self.assertEqual(empfangen, [])
        # Abgelehnt oder zu langsam: Die Lehrkraft kommt trotzdem hinein
        verhalten["status"] = 403
        oeffnen()
        self.assertEqual(len(empfangen), len(listen))
        verhalten["warten"] = 0.6
        with mock.patch.object(einmalschluessel, "LISTEN_WARTEN", 0.1):
            start = time.monotonic()
            oeffnen()
            self.assertLess(time.monotonic() - start, 0.5)

    def test_klassenquiz_erkannt(self):
        """Selbst ergänztes Klassenquiz: Anmeldung über das Repo erkannt, an Konten hängt nichts."""
        quiz = self.z.konfig.eigene_app_speichern({"name": "Klassenquiz", "art": "server", "quelle": "release",
                                                   "repo": "https://github.com/Obi-Wahn/klassenquiz",
                                                   "befehl": "{programm} -port {port}", "port": 8500})
        app = self.z.app(quiz)
        self.assertIn("KLASSENQUIZ_ZENTRALE_SCHLUESSEL", self.z._app_umgebung(app))
        with mock.patch.object(self.z, "mit_schluessel", lambda app: 8500 if app["id"] == quiz else None):
            ziel = self.z.lehrkraft_ziel(quiz, self.mueller, "zentrale")
        self.assertTrue(ziel.startswith("http://zentrale:8500/lehrkraft#zentrale="), ziel)
        klassensicherung.konto_uebergeben(self.z, self.becker["id"], self.admin["id"])
        self.assertNotIn("offene_uebergaben", self.z.konfig.app_werte(quiz))

    def test_konto_geloescht_wettbewerb_laeuft(self):
        """Läuft er, schickt die Zentrale einen Einmal-Schlüssel mit Rolle „konto-uebergeben“."""
        wb = os.path.join(self.tmp, "wb")
        os.makedirs(wb)
        alte_ordner = self.z.ordner
        self.z.ordner = lambda app: wb if app["id"] == "challenge-plattform" else alte_ordner(app)
        aufrufe = []

        def aufruf(z, app, port, pfad, rolle, klasse=None, **mehr):
            aufrufe.append((app["id"], pfad, rolle, mehr))
            return {"ok": True}

        self.z.prozesse.laeuft = lambda app_id: app_id == "challenge-plattform"
        with mock.patch.object(klassensicherung, "_laeuft", lambda z, app: 8200 if app["id"] == "challenge-plattform" else None), \
                mock.patch.object(klassensicherung, "_aufruf", aufruf):
            klassensicherung.konto_uebergeben(self.z, self.mueller["id"], self.admin["id"])
        self.assertIn(("challenge-plattform", "/api/zentrale/konto", "konto-uebergeben",
                       {"kennung": self.mueller["id"], "an": self.admin["id"]}), aufrufe)

    def test_konto_geloescht_zeitstrahlen_an_admin(self):
        eigene = os.path.join(self.zs_ordner, "daten", "lehrkraefte")
        for konto, namen in ((self.mueller["id"], ["luthers-weg.json", "_reihenfolge.json"]), (self.admin["id"], ["luthers-weg.json"])):
            os.makedirs(os.path.join(eigene, konto, "zeitstrahlen"))
            for name in namen:
                with open(os.path.join(eigene, konto, "zeitstrahlen", name), "w") as d:
                    d.write(konto)
        hinweise = klassensicherung.konto_uebergeben(self.z, self.mueller["id"], self.admin["id"])
        self.assertEqual(hinweise, [])
        self.assertEqual(sorted(os.listdir(os.path.join(eigene, self.admin["id"], "zeitstrahlen"))),
                         ["luthers-weg-2.json", "luthers-weg.json"])
        self.assertFalse(os.path.exists(os.path.join(eigene, self.mueller["id"])))
        with open(os.path.join(self.zs_ordner, "daten", "klassen", self.k5a["id"], "aufgabe.json")) as d:
            self.assertEqual(json.load(d)["freigabeVon"], self.admin["id"])
