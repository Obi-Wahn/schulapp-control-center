/* Startseite für Schülerinnen und Schüler: zeigt die freigegebenen Apps. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  let letzter = '';
  let adresse = location.origin + '/';

  function kachel(app) {
    const a = document.createElement('a');
    a.className = 'kachel' + (app.bereit ? '' : ' wartet');
    a.href = app.url;
    if (app.extern) { a.target = '_blank'; a.rel = 'noopener'; }
    const symbol = document.createElement('div');
    symbol.className = 'symbol'; symbol.textContent = app.symbol; symbol.setAttribute('aria-hidden', 'true');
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
      adresse = daten.adresse || adresse;
      window.ZentraleThema.merken(daten.thema, daten.modus);
      $('name').textContent = daten.name;
      document.title = daten.name;
      $('untertitel').textContent = daten.untertitel || '';
      const liste = $('kacheln');
      liste.replaceChildren(...daten.apps.map(kachel));
      $('leer').classList.toggle('versteckt', daten.apps.length > 0);
    } catch (e) { /* Server kurz weg: beim nächsten Mal wieder */ }
  }

  $('qr-knopf').addEventListener('click', () => {
    $('qr-bild').innerHTML = NWQR.svg(adresse, 360);
    $('qr-adresse').textContent = adresse.replace(/^https?:\/\//, '').replace(/\/$/, '');
    $('qr-dialog').showModal();
  });

  laden();
  setInterval(laden, 10000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) laden(); });
})();
