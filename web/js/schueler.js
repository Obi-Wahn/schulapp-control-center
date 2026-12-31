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
  // Klassencode: aus dem QR-Code (?klasse=…) oder vom letzten Mal auf diesem Gerät
  const SPEICHER = 'zentrale-klasse';
  const merken = (code) => { try { if (code) localStorage.setItem(SPEICHER, code); else localStorage.removeItem(SPEICHER); } catch (e) { /* privat */ } };
  let code = new URLSearchParams(location.search).get('klasse') || (() => { try { return localStorage.getItem(SPEICHER) || ''; } catch (e) { return ''; } })();
  let klasse = null;
  let gewaehlt = null; // Kind, das seinen Namen angetippt hat
  const senden = async (pfad, daten) => {
    const antwort = await fetch(pfad, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Zentrale': '1' }, body: JSON.stringify(daten || {}) });
    const json = await antwort.json().catch(() => ({}));
    if (!antwort.ok) throw new Error(json.fehler || 'Das hat nicht geklappt.');
    return json;
  };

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
      const antwort = await fetch('/api/startseite' + (code ? `?klasse=${encodeURIComponent(code)}` : ''), { cache: 'no-store' });
      if (antwort.status === 429) { codeFehler((await antwort.json()).fehler); return; }
      if (!antwort.ok) return;
      const daten = await antwort.json();
      if (daten.code_falsch) { codeFehler('Diesen Klassencode gibt es nicht. Bitte noch einmal genau abschreiben.'); return; }
      const text = JSON.stringify(daten);
      if (text === letzter) return;
      letzter = text;
      adresse = daten.adresse || ausBrowser;
      if (!$('qr-flaeche').classList.contains('versteckt')) qrZeichnen();
      window.ZentraleThema.merken(daten.thema, daten.modus);
      $('name').textContent = daten.name;
      document.title = daten.name;
      $('untertitel').textContent = daten.untertitel || '';
      klasse = daten.klasse;
      if (klasse) { code = klasse.code; if (!klasse.demo) merken(code); } // Demo-Klasse (Test-Modus) nicht merken
      const fragen = daten.klassen && !klasse;
      $('code-formular').classList.toggle('versteckt', !fragen);
      $('klasse-zeile').classList.toggle('versteckt', !klasse);
      $('klasse-name').textContent = klasse ? klasse.name : '';
      if (fragen && document.activeElement !== $('code')) $('code').focus();
      // Persönliche Anmeldung, wenn die Klasse eine Liste der Kinder hat
      const kind = daten.kind || null;
      const namen = daten.kinder || null;
      if (gewaehlt && (!namen || !namen.some((n) => n.id === gewaehlt.id))) gewaehlt = null;
      $('kind-zeile').classList.toggle('versteckt', !kind);
      $('kind-name').textContent = kind ? kind.name : '';
      $('kind-abmelden').classList.toggle('versteckt', !kind);
      $('klasse-wechseln').classList.toggle('versteckt', !!kind);
      $('kind-namen').replaceChildren(...(namen || []).map((n) => {
        const knopf = document.createElement('button');
        knopf.type = 'button'; knopf.className = 'kind-name'; knopf.textContent = n.name;
        knopf.addEventListener('click', () => waehlen(n));
        return knopf;
      }));
      kindAnzeigen(namen);
      const liste = $('kacheln');
      liste.replaceChildren(...daten.apps.map(kachel));
      $('leer').classList.toggle('versteckt', fragen || !!namen || daten.apps.length > 0);
    } catch (e) { /* Server kurz weg: beim nächsten Mal wieder */ }
  }

  function kindAnzeigen(namen) {
    $('kind-wahl').classList.toggle('versteckt', !namen || !!gewaehlt);
    $('kind-formular').classList.toggle('versteckt', !namen || !gewaehlt);
    $('kind-gewaehlt').textContent = gewaehlt ? gewaehlt.name : '';
  }
  function waehlen(n) {
    gewaehlt = n;
    $('kind-code').value = '';
    $('kind-meldung').classList.add('versteckt');
    kindAnzeigen([n]);
    $('kind-code').focus();
  }
  $('kind-zurueck').addEventListener('click', () => {
    gewaehlt = null; letzter = '';
    laden();
  });
  $('kind-formular').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await senden('/api/schueler/anmelden', { klasse: code, kind: gewaehlt.id, code: $('kind-code').value });
      gewaehlt = null;
    } catch (fehler) {
      $('kind-code').value = '';
      $('kind-meldung').textContent = fehler.message;
      $('kind-meldung').classList.remove('versteckt');
      $('kind-code').focus();
      return;
    }
    letzter = '';
    laden();
  });
  $('kind-abmelden').addEventListener('click', async () => {
    try { await senden('/api/schueler/abmelden'); } catch (e) { /* trotzdem neu laden */ }
    gewaehlt = null; letzter = '';
    laden();
  });

  function codeFehler(text) {
    code = ''; merken(''); letzter = '';
    $('code-meldung').textContent = text;
    $('code-meldung').classList.remove('versteckt');
    laden();
  }
  $('code-formular').addEventListener('submit', (e) => {
    e.preventDefault();
    code = $('code').value.trim();
    $('code-meldung').classList.add('versteckt');
    letzter = '';
    laden();
  });
  $('klasse-wechseln').addEventListener('click', () => {
    code = ''; merken(''); letzter = '';
    $('code').value = '';
    history.replaceState(null, '', location.pathname);
    laden();
  });

  // QR-Fläche: klappt unter der Überschrift auf und schiebt die Kacheln nach unten.
  let qrFuer = '';
  function qrZeichnen() {
    // Mit Klasse führt der QR-Code direkt in die Klasse
    const ziel = adresse && klasse ? `${adresse}?klasse=${klasse.code}` : adresse;
    if (qrFuer === ziel) return;
    qrFuer = ziel;
    $('qr-bild').classList.toggle('versteckt', !adresse);
    $('qr-hinweis').classList.toggle('versteckt', !adresse);
    $('qr-fehlt').classList.toggle('versteckt', !!adresse);
    $('qr-bild').innerHTML = ziel ? NWQR.svg(ziel, 360) : '';
    // Adresse und Code sind eigene Zeilen, damit die Adresse nicht mittendrin umbricht
    const teile = adresse ? [adresse.replace(/\/$/, '')] : ['Adresse nicht erkannt'];
    if (adresse && klasse) teile.push(`Code ${klasse.code}`);
    $('qr-adresse').replaceChildren(...teile.map((t) => {
      const teil = document.createElement('span');
      teil.className = 'teil';
      teil.textContent = t;
      return teil;
    }));
    $('qr-adresse').style.setProperty('--zeichen', teile[0].length);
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

  // Anmeldekarte: Der persönliche QR-Code führt auf …/?karte=…
  async function start() {
    const karte = new URLSearchParams(location.search).get('karte');
    if (karte) {
      history.replaceState(null, '', location.pathname); // Karte nicht im Verlauf lassen
      try {
        const antwort = await senden('/api/schueler/karte', { karte });
        code = antwort.klasse; merken(code);
      } catch (fehler) {
        $('code-meldung').textContent = fehler.message;
        $('code-meldung').classList.remove('versteckt');
      }
    }
    laden();
  }
  start();
  setInterval(laden, 10000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) laden(); });
})();
