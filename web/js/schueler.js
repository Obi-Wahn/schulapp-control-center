/* Startseite für Schülerinnen und Schüler: zeigt die freigegebenen Apps. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  let letzter = '';
  // Ohne erkannte Adresse: die Adresse aus dem Browser, aber nie 127.0.0.1/localhost
  // (das wäre auf jedem Tablet das Tablet selbst).
  const lokal = /^(localhost|127\.|\[?::1\]?$|0\.0\.0\.0)/i.test(location.hostname);
  const ausBrowser = lokal ? null : location.origin + '/';
  let adresse = ausBrowser;

  // Ein Symbol aus zwei Emojis (z. B. ⌨️🖱️) wird übereinandergelegt:
  // das erste groß, das zweite kleiner unten rechts darauf.
  function symbolFuellen(knoten, symbol) {
    const teile = window.Intl && Intl.Segmenter
      ? Array.from(new Intl.Segmenter('de', { granularity: 'grapheme' }).segment(symbol || ''), s => s.segment)
      : [symbol];
    if (teile.length !== 2) { knoten.textContent = symbol; return knoten; }
    knoten.classList.add('doppelt');
    const erstes = document.createElement('span'); erstes.textContent = teile[0];
    const zweites = document.createElement('span'); zweites.className = 'zweites'; zweites.textContent = teile[1];
    knoten.append(erstes, zweites);
    return knoten;
  }

  function kachel(app) {
    const a = document.createElement('a');
    a.className = 'kachel' + (app.bereit ? '' : ' wartet');
    a.href = app.url;
    if (app.extern) { a.target = '_blank'; a.rel = 'noopener'; }
    const symbol = document.createElement('div');
    symbol.className = 'symbol'; symbolFuellen(symbol, app.symbol); symbol.setAttribute('aria-hidden', 'true');
    const h2 = document.createElement('h2'); h2.textContent = app.name;
    const p = document.createElement('p'); p.textContent = app.beschreibung;
    const los = document.createElement('span'); los.className = 'los';
    los.textContent = app.bereit ? 'Öffnen →' : 'Startet gerade …';
    a.append(symbol, h2, p, los);
    return a;
  }

  async function laden() {
    try {
      const antwort = await fetch('/api/startseite', { cache: 'no-store' });
      if (!antwort.ok) return;
      const daten = await antwort.json();
      const text = JSON.stringify(daten);
      if (text === letzter) return;
      letzter = text;
      adresse = daten.adresse || ausBrowser;
      if (!$('qr-flaeche').classList.contains('versteckt')) qrZeichnen();
      window.ZentraleThema.merken(daten.thema, daten.modus);
      $('name').textContent = daten.name;
      document.title = daten.name;
      $('untertitel').textContent = daten.untertitel || '';
      const liste = $('kacheln');
      liste.replaceChildren(...daten.apps.map(kachel));
      $('leer').classList.toggle('versteckt', daten.apps.length > 0);
    } catch (e) { /* Server kurz weg: beim nächsten Mal wieder */ }
  }

  // QR-Fläche: klappt unter der Überschrift auf und schiebt die Kacheln nach unten.
  let qrFuer = '';
  function qrZeichnen() {
    if (qrFuer === adresse) return;
    qrFuer = adresse;
    $('qr-bild').classList.toggle('versteckt', !adresse);
    $('qr-hinweis').classList.toggle('versteckt', !adresse);
    $('qr-fehlt').classList.toggle('versteckt', !!adresse);
    $('qr-bild').innerHTML = adresse ? NWQR.svg(adresse, 360) : '';
    $('qr-adresse').textContent = adresse ? adresse.replace(/\/$/, '') : 'Adresse nicht erkannt';
  }
  function qrZeigen(offen) {
    if (offen) qrZeichnen();
    $('qr-flaeche').classList.toggle('versteckt', !offen);
    $('qr-knopf').setAttribute('aria-expanded', String(offen));
    $('qr-knopf').textContent = offen ? '▴ QR-Code ausblenden' : '▦ QR-Code';
  }
  $('qr-knopf').addEventListener('click', () => {
    qrZeigen($('qr-flaeche').classList.contains('versteckt'));
  });

  laden();
  setInterval(laden, 10000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) laden(); });
})();
