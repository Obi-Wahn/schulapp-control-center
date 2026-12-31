/* Verwaltung der Schulapp-Zentrale. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  let stand = null;
  let letzterText = '';
  let protokollApp = null;
  let einstellungenApp = null;
  // „Updates prüfen“: Startzeit der eigenen Prüfung (Serverzeit) und die Apps von „Alle aktualisieren“
  let pruefungStart = null;
  let alleAktualisieren = null;
  let offenesMenue = null; // ID der App, deren Menü „⋯“ offen ist (überlebt das Neuzeichnen)
  let ausblendenZeit = null;
  // Admin oder Lehrkraft? Die Zentrale prüft das selbst bei jeder Anfrage,
  // hier geht es nur darum, keine Knöpfe zu zeigen, die nicht gehen.
  const istAdmin = () => !stand || !stand.ich || stand.ich.rolle === 'admin';

  // ---------- Hilfen ----------

  async function api(pfad, daten) {
    const optionen = daten === undefined ? { cache: 'no-store' } : {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Zentrale': '1' },
      body: JSON.stringify(daten),
    };
    const antwort = await fetch(pfad, optionen);
    if (antwort.status === 401) { location.reload(); throw new Error('Bitte neu anmelden.'); }
    const inhalt = await antwort.json().catch(() => ({}));
    if (!antwort.ok) throw new Error(inhalt.fehler || 'Das hat nicht geklappt.');
    return inhalt;
  }

  function el(tag, eigenschaften, ...kinder) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(eigenschaften || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'text') e.textContent = v;
      else if (k === 'klasse') e.className = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const kind of kinder.flat()) if (kind) e.append(kind);
    return e;
  }

  // Ein/Aus-Symbol als SVG: Die Zeichen ⏻/⏼ fehlen in vielen Schriften (z. B. auf Android).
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

  function einAusSymbol() {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'symbol');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    const pfad = document.createElementNS(ns, 'path');
    pfad.setAttribute('d', 'M12 3v9M6.3 6.6a8 8 0 1 0 11.4 0');
    svg.append(pfad);
    return svg;
  }

  let toastZeit;
  function toast(text) {
    let t = document.querySelector('.toast');
    if (!t) { t = el('div', { klasse: 'toast', role: 'status' }); document.body.append(t); }
    t.textContent = text;
    clearTimeout(toastZeit);
    toastZeit = setTimeout(() => t.remove(), 4500);
  }

  function datum(text) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(text || '');
    return m ? `${m[3]}.${m[2]}.${m[1]}` : '';
  }

  const ZUSTAENDE = {
    'läuft': ['gut', 'läuft'],
    'startet': ['info', 'startet …'],
    'extern': ['warn', 'läuft, aber nicht über die Zentrale gestartet'],
    'gestoppt': ['', 'gestoppt'],
    'beendet': ['fehler', 'abgebrochen'],
    'fehlt': ['warn', 'nicht installiert'],
    'bereit': ['gut', 'bereit'],
    'link': ['info', 'Link'],
  };

  // ---------- Darstellung ----------

  function versionsZeile(app) {
    const v = app.version;
    if (!app.kann_aktualisieren) return null;
    if (!v) return el('span', { text: 'Version wird geprüft …' });
    const teile = [];
    if (v.installiert) {
      const d = datum(v.installiert.datum);
      teile.push(el('span', { text: `Version ${v.installiert.version}${d ? ' vom ' + d : ''}` }));
    }
    if (v.fehler) teile.push(el('span', { klasse: 'pille warn ohne-punkt', text: v.fehler_kurz || 'Prüfen nicht möglich', title: v.fehler }));
    else if (v.aktuell === true) teile.push(el('span', { klasse: 'pille gut ohne-punkt', text: 'aktuell' }));
    else if (v.neu && app.installiert) {
      const d = datum(v.neu.datum);
      teile.push(el('span', { klasse: 'pille info ohne-punkt', text: `Neu: ${v.neu.version}${d ? ' vom ' + d : ''}` }));
    }
    return teile;
  }

  function appKarte(app, index, anzahl) {
    const [art, text] = ZUSTAENDE[app.zustand.zustand] || ['', app.zustand.zustand];
    const laeuft = ['läuft', 'startet'].includes(app.zustand.zustand);
    const auftragLaeuft = app.auftrag && app.auftrag.laeuft;

    const details = el('div', { klasse: 'details' });
    if (app.port) details.append(el('span', { text: `Port ${app.port}` }));
    if (app.art === 'statisch' && app.installiert) details.append(el('span', { text: 'wird von der Zentrale angezeigt' }));
    if (app.art === 'link') details.append(el('a', { href: app.url_schueler, target: '_blank', rel: 'noopener', text: app.url_schueler }));
    const version = versionsZeile(app);
    if (version) details.append(...[].concat(version));
    if (app.installiert && app.art !== 'link' && (laeuft || app.art === 'statisch')) {
      details.append(el('a', { href: app.url_schueler, target: '_blank', rel: 'noopener', text: 'Schülerseite ↗' }));
    }
    if (!app.installiert && app.ordner === null && app.art !== 'link') {
      details.append(el('span', { text: 'Ordner nicht gefunden' }));
    }

    const knoepfe = el('div', { klasse: 'knoepfe' });
    const knopf = (beschriftung, aktion, extra) => el('button', Object.assign({
      type: 'button', klasse: 'klein', text: beschriftung, disabled: auftragLaeuft,
      onclick: () => aktion(app),
    }, extra || {}));

    if (!istAdmin()) return lehrkraftKarte(app, details, knoepfe, knopf, laeuft, art, text);

    if (!app.installiert) {
      const unerreichbar = app.version && app.version.fehler_kurz === 'Repository nicht erreichbar';
      if (app.kann_aktualisieren && !unerreichbar) knoepfe.append(knopf('⬇ Von GitHub installieren', (a) => aktion(a, 'installieren'), { klasse: 'klein haupt' }));
      if (!app.eigene) knoepfe.append(knopf('Ordner angeben …', oeffneEinstellungen, unerreichbar ? { klasse: 'klein haupt' } : {}));
    } else if (app.art === 'server') {
      if (laeuft) {
        knoepfe.append(knopf('■ Stoppen', (a) => aktion(a, 'stoppen')));
      } else if (app.zustand.zustand !== 'extern') {
        knoepfe.append(knopf('▶ Starten', (a) => aktion(a, 'starten'), { klasse: 'klein haupt' }));
      }
    }
    const erreichbar = laeuft || app.zustand.zustand === 'extern' || app.zustand.zustand === 'bereit' || app.art === 'link';
    if (app.installiert && app.url_admin && erreichbar) {
      knoepfe.append(el('a', {
        klasse: 'knopf klein admin', href: app.url_admin, target: '_blank', rel: 'noopener',
        title: app.admin_hinweis || 'Admin-Bereich der App in einem neuen Tab öffnen', text: '🔑 Admin-Bereich ↗',
      }));
    }
    if (app.installiert && app.hat_passwort) knoepfe.append(knopf('🔑 Lehrer-Passwort', oeffnePasswort));
    if (app.installiert && app.pin) knoepfe.append(knopf('🔑 Lehrer-PIN', oeffnePin));
    const hatNeues = app.installiert && app.kann_aktualisieren && app.version && app.version.aktuell === false;
    if (hatNeues) knoepfe.append(knopf('↻ Aktualisieren', (a) => aktion(a, 'aktualisieren', 'Aktualisieren gestartet …'), { klasse: 'klein haupt' }));

    // Seltener Gebrauchtes im Menü „⋯“, immer in derselben Reihenfolge
    const eintrag = (beschriftung, aktion, extra) => el('button', Object.assign({
      type: 'button', text: beschriftung, disabled: auftragLaeuft,
      onclick: (e) => { e.target.closest('details').open = false; offenesMenue = null; aktion(app); },
    }, extra || {}));
    const menue = [];
    if (app.installiert && app.art === 'server' && laeuft) menue.push(eintrag('↻ Neu starten', (a) => aktion(a, 'neustarten')));
    if (app.installiert && app.kann_aktualisieren && !hatNeues) menue.push(eintrag('↻ Aktualisieren', (a) => aktion(a, 'aktualisieren', 'Aktualisieren gestartet …')));
    if (app.installiert && (app.hat_einstellungen && !app.eigene)) menue.push(eintrag('⚙ Einstellungen', oeffneEinstellungen));
    if (app.anmeldung) menue.push(eintrag('🔑 Anmeldung über die Zentrale', oeffneAnmeldung));
    if (app.art === 'server' && app.installiert) menue.push(eintrag('📄 Protokoll', oeffneProtokoll));
    if (app.eigene && app.zip) menue.push(eintrag('📦 Neue ZIP-Datei hochladen', zipErsetzen));
    if (app.eigene) {
      menue.push(eintrag('✏️ Bearbeiten', oeffneEigene));
      menue.push(el('hr'));
      menue.push(eintrag('Entfernen', entfernen, { klasse: 'gefahr' }));
    }
    if (menue.length) {
      knoepfe.append(el('details', {
        klasse: 'menue', 'data-app': app.id, open: offenesMenue === app.id,
        ontoggle: (e) => { if (e.target.open) offenesMenue = app.id; else if (offenesMenue === app.id) offenesMenue = null; },
      },
      el('summary', { klasse: 'knopf', title: 'Weitere Funktionen', 'aria-label': `Weitere Funktionen für ${app.name}`, text: '⋯ Mehr' }),
      el('div', { klasse: 'menue-liste' }, ...menue)));
    }

    const zusatz = el('div', { klasse: 'zusatz' });
    if (app.portkonflikt && app.portkonflikt.length) {
      zusatz.append(el('div', { klasse: 'meldung warn', text: `Port ${app.port} nutzt auch: ${app.portkonflikt.join(', ')}. Beide können nicht gleichzeitig laufen. Unter „Einstellungen“ einen anderen Port eintragen.` }));
    }
    const doppelt = app.auftrag && app.auftrag.fehler && app.auftrag.text === (app.version && app.version.fehler);
    if (app.version && app.version.fehler && !doppelt) {
      // Ausführlich, damit klar ist, was los ist und was hilft (z. B. privates Repository)
      zusatz.append(el('div', { klasse: 'meldung warn', text: app.version.fehler }));
    }
    if (app.zustand.zustand === 'beendet') {
      zusatz.append(el('div', { klasse: 'meldung fehler', text: `Die App hat sich beendet (Code ${app.zustand.code}). Was passiert ist, steht im Protokoll.` }));
    }
    if (app.anmeldung) {
      const hinweis = !app.anmeldung.erlaubt ? 'Diese App kann Lehrkräfte und Kinder schon angemeldet übernehmen.'
        : app.anmeldung.will_mehr ? 'Diese App möchte bei der Anmeldung über die Zentrale jetzt mehr Daten.' : '';
      if (hinweis) {
        zusatz.append(el('div', { klasse: 'meldung info zeile' }, el('span', { text: hinweis }),
          knopf(app.anmeldung.erlaubt ? 'Ansehen …' : 'Erlauben …', oeffneAnmeldung)));
      } else if (app.anmeldung.neustart) {
        zusatz.append(el('div', { klasse: 'meldung warn', text: 'Die Anmeldung über die Zentrale ist erlaubt, gilt aber erst, wenn die App neu gestartet ist.' }));
      }
    }
    if (app.auftrag) {
      const a = app.auftrag;
      const klasse = a.laeuft ? 'auftrag' : a.fehler ? 'auftrag fehler' : 'auftrag gut';
      zusatz.append(el('div', { klasse, text: `${a.titel}: ${a.text}` }));
    }

    const sichtbar = el('label', { klasse: 'schalter', title: 'Kachel auf der Startseite der Klasse zeigen' },
      el('input', { type: 'checkbox', checked: app.sichtbar, onchange: (e) => umschalten(app, 'sichtbar', e.target.checked) }),
      stand.gibt_klassen ? 'Für Klassen freigegeben' : 'Für Schüler sichtbar');
    if (stand.gibt_klassen) sichtbar.title = 'Aus: Keine Klasse sieht diese App. An: Die Lehrkräfte wählen sie für ihre Klassen aus.';
    const seite = el('div', { klasse: 'seite' }, sichtbar);
    if (app.art === 'server' && app.installiert) {
      seite.append(el('label', { klasse: 'schalter', title: 'Beim Start der Zentrale automatisch mitstarten' },
        el('input', { type: 'checkbox', checked: app.mitstarten, onchange: (e) => umschalten(app, 'mitstarten', e.target.checked) }),
        'Mitstarten'));
    }
    seite.append(el('div', { klasse: 'reihenfolge' },
      el('button', { type: 'button', title: 'Nach oben', 'aria-label': `${app.name} nach oben`, disabled: index === 0, onclick: () => verschieben(index, -1), text: '▲' }),
      el('button', { type: 'button', title: 'Nach unten', 'aria-label': `${app.name} nach unten`, disabled: index === anzahl - 1, onclick: () => verschieben(index, 1), text: '▼' })));

    return el('article', { klasse: 'app' + (app.installiert ? '' : ' aus'), 'aria-label': app.name },
      symbolFuellen(el('div', { klasse: 'symbol', 'aria-hidden': 'true' }), app.symbol),
      el('div', {},
        el('div', { klasse: 'titelzeile' },
          el('h2', { text: app.name }),
          el('span', { klasse: `pille ${art}`, text }),
          app.eigene ? el('span', { klasse: 'pille ohne-punkt', text: 'selbst ergänzt' }) : null),
        app.beschreibung ? el('div', { klasse: 'leise', text: app.beschreibung }) : null,
        details),
      seite, knoepfe, zusatz);
  }

  // Karte für eine Lehrkraft: öffnen, starten, Admin-Bereich, ggf. Passwort
  function lehrkraftKarte(app, details, knoepfe, knopf, laeuft, art, text) {
    if (app.installiert && app.art === 'server' && !laeuft && app.zustand.zustand !== 'extern') {
      knoepfe.append(knopf('▶ Starten', (a) => aktion(a, 'starten'), { klasse: 'klein haupt' }));
    }
    const erreichbar = laeuft || app.zustand.zustand === 'extern' || app.zustand.zustand === 'bereit' || app.art === 'link';
    if (app.installiert && app.url_admin && erreichbar) {
      knoepfe.append(el('a', {
        klasse: 'knopf klein admin', href: app.url_admin, target: '_blank', rel: 'noopener',
        title: app.admin_hinweis || 'Admin-Bereich der App in einem neuen Tab öffnen', text: '🔑 Admin-Bereich ↗',
      }));
    }
    if (app.installiert && app.hat_passwort) knoepfe.append(knopf('🔑 Lehrer-Passwort', oeffnePasswort));
    const zusatz = el('div', { klasse: 'zusatz' });
    if (!app.installiert) zusatz.append(el('div', { klasse: 'leise', text: 'Noch nicht eingerichtet. Das macht der Admin der Zentrale.' }));
    const seite = el('div', { klasse: 'seite' },
      el('span', { klasse: 'leise', text: stand.gibt_klassen
        ? (app.sichtbar ? 'Für Klassen freigegeben' : 'Vom Admin ausgeblendet')
        : (app.sichtbar ? 'Für Schüler sichtbar' : 'Für Schüler ausgeblendet') }));
    return el('article', { klasse: 'app' + (app.installiert ? '' : ' aus'), 'aria-label': app.name },
      symbolFuellen(el('div', { klasse: 'symbol', 'aria-hidden': 'true' }), app.symbol),
      el('div', {},
        el('div', { klasse: 'titelzeile' },
          el('h2', { text: app.name }),
          el('span', { klasse: `pille ${art}`, text })),
        app.beschreibung ? el('div', { klasse: 'leise', text: app.beschreibung }) : null,
        details),
      seite, knoepfe, zusatz);
  }

  // Jede App hat hier ihr eigenes Zeichen, die Zentrale eine Plakette in der Farbe ihres Themas.
  function kontoSymbol() {
    const vorlage = document.createElement('template');
    vorlage.innerHTML = '<svg class="konto-symbol" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="12"/><path class="figur" d="M12 5.2a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM4.8 19.6a7.6 7.6 0 0 1 14.4 0 12 12 0 0 1-14.4 0z"/></svg>';
    return vorlage.content.firstChild;
  }

  function ichZeichnen() {
    const ich = stand.ich;
    document.body.classList.toggle('lehrkraft', !istAdmin());
    const demo = !!(ich && ich.demo);
    $('demo-band').classList.toggle('versteckt', !demo);
    $('demo-text').textContent = demo ? `🧪 Test-Modus: Du siehst die Verwaltung und die Apps als Lehrkraft ${ich.name}.` : '';
    $('mein-konto-knopf').classList.toggle('versteckt', demo);
    $('klasse-neu-knopf').classList.toggle('versteckt', demo);
    $('demo-knopf').textContent = stand.demo ? '🧪 Test-Modus ausschalten' : '🧪 Test-Modus einschalten';
    // Dieselbe Anzeige haben auch die Apps, wenn sie aus der Zentrale geöffnet werden.
    // Ein Admin heißt dort nur „Admin“, ohne Namen.
    const admin = !!ich && ich.rolle === 'admin';
    $('ich').classList.toggle('versteckt', !ich);
    $('ich').title = !ich ? '' : admin ? 'Angemeldet als Admin' : `Angemeldet als ${ich.name}, Lehrkraft`;
    $('ich').replaceChildren(...(!ich ? [] : admin ? [kontoSymbol(), 'Admin'] : [kontoSymbol(), el('span', { klasse: 'konto-name', text: ich.name }), ' · Lehrkraft']));
  }

  function zeichnen() {
    ichZeichnen();
    const lokal = /^(localhost|127\.|\[?::1\]?$|0\.0\.0\.0)/i.test(location.hostname);
    const adresse = stand.zentrale.adresse || (lokal ? '' : location.origin + '/');
    $('adresse').textContent = adresse
      ? adresse.replace(/\/$/, '')
      : 'Adresse im Schulnetz nicht erkannt. Bitte unter „Mehr“ → „Einstellungen der Zentrale“ eine feste Adresse eintragen.';
    $('adresse').classList.toggle('fehlt', !adresse);
    $('adresse-kopieren').classList.toggle('versteckt', !adresse);
    const alte = stand.uebernommen || [];
    $('uebernommen-band').classList.toggle('versteckt', !alte.length);
    $('uebernommen-text').textContent = alte.length === 1
      ? `„${alte[0]}“ lief noch von einer früheren Sitzung der Zentrale und wurde übernommen.`
      : `${alte.map((n) => `„${n}“`).join(', ')} liefen noch von einer früheren Sitzung der Zentrale und wurden übernommen.`;
    $('alle-stoppen-knopf').disabled = !stand.laufend;
    const system = stand.system || {};
    for (const [id, text, titel] of [
      ['neustart-knopf', `↻ ${system.geraet} neu starten`, 'Alle Apps stoppen und das Gerät neu starten'],
      ['herunterfahren-knopf', `${system.geraet} herunterfahren`, 'Alle Apps stoppen und das Gerät ausschalten'],
    ]) {
      $(id).classList.toggle('versteckt', !system.verfuegbar);
      if (id === 'herunterfahren-knopf') $(id).replaceChildren(einAusSymbol(), ` ${text}`);
      else $(id).textContent = text;
      $(id).title = titel;
    }
    $('systemupdate-knopf').classList.toggle('versteckt', !system.systemupdate);
    $('wlan-knopf').classList.toggle('versteckt', !system.wlan);
    if (system.systemupdate && !suGeladen) { suGeladen = true; systemupdateLaden(); }
    selbstZeichnen();
    updatesZeichnen();
    klassenZeichnen();
    profileZeichnen();
    const liste = $('apps');
    const offen = document.activeElement && liste.contains(document.activeElement)
      ? document.activeElement.closest('article')?.getAttribute('aria-label') : null;
    liste.replaceChildren(...stand.apps.map((app, i) => appKarte(app, i, stand.apps.length)));
    if (offen) liste.querySelector(`article[aria-label="${CSS.escape(offen)}"] button:not([disabled])`)?.focus();
  }

  // Band über den Apps: neue Version der Zentrale selbst
  function selbstZeichnen() {
    const selbst = stand.selbst || {};
    if (selbst.neustart) { aufNeustartWarten(selbst.gestartet); return; }
    const v = selbst.version || {};
    const a = selbst.auftrag;
    const kurzHer = a && !a.laeuft && Date.now() / 1000 - a.zeit < 120;
    let text = '', klasse = '', knopf = false;
    if (a && (a.laeuft || kurzHer)) {
      text = `Zentrale aktualisieren: ${a.text}`;
      klasse = a.laeuft ? 'info' : a.fehler ? 'fehler' : 'gut';
    } else if (v.neu && v.aktuell === false) {
      const installiert = v.installiert && v.installiert.version !== 'unbekannt' ? ` Installiert: ${v.installiert.version}.` : '';
      text = `Für die Schulapp-Zentrale gibt es eine neue Version: ${v.neu.version}${v.neu.datum ? ` vom ${datum(v.neu.datum)}` : ''}.${installiert}`;
      klasse = 'warn';
      knopf = true;
    } else if (v.neu && v.aktuell == null) {
      text = `Neuester Stand der Schulapp-Zentrale: ${v.neu.version}${v.neu.datum ? ` vom ${datum(v.neu.datum)}` : ''}. `
        + 'Welcher Stand hier installiert ist, weiß die Zentrale erst nach dem ersten Aktualisieren.';
      klasse = 'info';
      knopf = true;
    }
    $('selbst-band').className = `meldung band ${klasse}${text ? '' : ' versteckt'}`;
    $('selbst-text').textContent = text;
    $('selbst-knopf').classList.toggle('versteckt', !knopf || !selbst.kann_aktualisieren);
  }

  // Band „Updates prüfen“: eine Gesamtmeldung für die Zentrale und alle Apps mit GitHub-Repo
  function namensListe(namen) {
    return namen.length < 2 ? namen.join('') : `${namen.slice(0, -1).join(', ')} und ${namen[namen.length - 1]}`;
  }

  function updatesErgebnis() {
    const eintraege = [];
    const selbst = (stand.selbst || {}).version;
    if (selbst) eintraege.push({ name: 'Schulapp-Zentrale', v: selbst, zentrale: true });
    for (const app of stand.apps) {
      if (app.kann_aktualisieren && app.installiert && app.version) eintraege.push({ name: app.name, v: app.version, app });
    }
    const neu = eintraege.filter((e) => !e.v.fehler && e.v.aktuell === false);
    const fehler = eintraege.filter((e) => e.v.fehler);
    const unklar = eintraege.filter((e) => !e.v.fehler && e.v.aktuell == null && e.v.neu);
    const aktuell = eintraege.filter((e) => !e.v.fehler && e.v.aktuell === true);
    return { eintraege, neu, fehler, unklar, aktuell };
  }

  function updatesZeichnen() {
    const band = $('updates-band');
    const knopf = $('updates-knopf');
    const p = stand.pruefung || {};
    knopf.disabled = !!p.laeuft;
    knopf.textContent = p.laeuft ? 'Prüfe …' : 'Updates prüfen';
    const alle = $('alle-aktualisieren-knopf');
    alle.classList.add('versteckt');
    if (pruefungStart === null && !alleAktualisieren) { band.className = 'meldung band versteckt'; return; }

    let titel = '', klasse = 'info';
    const zeilen = [];

    if (alleAktualisieren) {
      // Fortschritt und Ergebnis von „Alle aktualisieren“
      const apps = alleAktualisieren.map((id) => stand.apps.find((a) => a.id === id)).filter(Boolean);
      const laufend = apps.filter((a) => !a.auftrag || a.auftrag.laeuft);
      if (laufend.length) {
        titel = `Aktualisiere ${namensListe(laufend.map((a) => a.name))} …`;
        for (const a of laufend) if (a.auftrag) zeilen.push(`${a.name}: ${a.auftrag.text}`);
      } else {
        const schief = apps.filter((a) => a.auftrag.fehler);
        const gut = apps.filter((a) => !a.auftrag.fehler);
        klasse = schief.length ? 'warn' : 'gut';
        titel = gut.length ? `Fertig: ${namensListe(gut.map((a) => a.name))} ${gut.length === 1 ? 'ist' : 'sind'} jetzt aktuell.` : 'Das Aktualisieren hat nicht geklappt.';
        for (const a of schief) zeilen.push(`${a.name}: ${a.auftrag.text}`);
      }
    } else if (p.laeuft || !p.ende || p.start < pruefungStart) {
      const anzahl = stand.apps.filter((a) => a.kann_aktualisieren && a.installiert).length;
      titel = `Frage GitHub nach neuen Versionen für die Zentrale und ${anzahl === 1 ? '1 App' : `${anzahl} Apps`} …`;
    } else {
      const { eintraege, neu, fehler, unklar, aktuell } = updatesErgebnis();
      const neuApps = neu.filter((e) => !e.zentrale);
      if (neu.length) {
        titel = `${neu.length === 1 ? 'Update' : `${neu.length} Updates`} verfügbar: ${namensListe(neu.map((e) => e.v.neu && e.v.neu.version ? `${e.name} (${e.v.neu.version})` : e.name))}.`;
        if (neu.some((e) => e.zentrale)) zeilen.push('Die Zentrale selbst aktualisierst du mit dem Knopf „Zentrale aktualisieren“ darunter, weil sie dabei neu startet.');
        if (neuApps.length) {
          alle.classList.remove('versteckt');
          alle.textContent = neuApps.length === 1 ? `↻ ${neuApps[0].name} aktualisieren` : `↻ Alle ${neuApps.length} aktualisieren`;
        }
      } else if (!fehler.length && !unklar.length) {
        klasse = 'gut';
        const apps = eintraege.filter((e) => !e.zentrale).length;
        titel = `Alles aktuell: Die Zentrale und ${apps === 1 ? 'die App sind' : `alle ${apps} Apps sind`} auf dem neuesten Stand.`;
      } else if (!fehler.length) {
        titel = 'Keine neuen Updates gefunden.';
      } else {
        klasse = 'warn';
        titel = fehler.length === eintraege.length ? 'Die Updates ließen sich nicht prüfen.' : 'Nicht alles ließ sich prüfen.';
      }
      if (fehler.length) {
        klasse = 'warn';
        const texte = new Set(fehler.map((e) => e.v.fehler));
        if (fehler.length > 1 && texte.size === 1 && fehler.length === eintraege.length) {
          zeilen.push(fehler[0].v.fehler);
        } else if (fehler.length > 1 && texte.size === 1) {
          zeilen.push(`${namensListe(fehler.map((e) => e.name))}: ${fehler[0].v.fehler}`);
        } else {
          for (const e of fehler) {
            zeilen.push(e.v.fehler_kurz === 'Repository nicht erreichbar'
              ? `${e.name}: Repository auf GitHub nicht erreichbar, wahrscheinlich ist es privat. Mehr dazu steht an der Karte der App.`
              : `${e.name}: ${e.v.fehler}`);
          }
        }
      }
      for (const e of unklar) {
        zeilen.push(`${e.name}: Neuester Stand ${e.v.neu.version}, der installierte Stand ist unbekannt. „Aktualisieren“ bringt die App sicher auf den neuesten Stand.`);
      }
      if (aktuell.length && (neu.length || fehler.length || unklar.length)) {
        zeilen.push(`Aktuell: ${namensListe(aktuell.map((e) => e.name))}.`);
      }
    }
    band.className = `meldung band ${klasse}`;
    $('updates-titel').textContent = titel;
    // Erfolgsmeldungen („Fertig …“, „Alles aktuell …“) verschwinden nach ein paar Sekunden von selbst
    if (klasse === 'gut' && !ausblendenZeit) {
      ausblendenZeit = setTimeout(() => {
        ausblendenZeit = null;
        pruefungStart = null;
        alleAktualisieren = null;
        zeichnen();
      }, 8000);
    } else if (klasse !== 'gut' && ausblendenZeit) {
      clearTimeout(ausblendenZeit);
      ausblendenZeit = null;
    }
    $('updates-liste').replaceChildren(...zeilen.map((z) => el('li', { text: z })));
  }

  async function alleAppsAktualisieren() {
    const namen = updatesErgebnis().neu.filter((e) => !e.zentrale).map((e) => e.app);
    const laufend = namen.filter((a) => a.zustand.zustand === 'läuft');
    if (!confirm(`${namensListe(namen.map((a) => a.name))} jetzt aktualisieren?`
      + (laufend.length ? `\n\n${namensListe(laufend.map((a) => a.name))} ${laufend.length === 1 ? 'läuft gerade und wird' : 'laufen gerade und werden'} dafür kurz gestoppt und danach wieder gestartet.` : '')
      + '\n\nEinstellungen und Daten der Apps bleiben erhalten.')) return;
    try {
      await api('/api/alle-aktualisieren', {});
      alleAktualisieren = namen.map((a) => a.id);
      clearTimeout(ausblendenZeit);
      ausblendenZeit = null;
    } catch (e) { toast(e.message); }
    await laden();
    zeichnen();
  }

  async function zentraleAktualisieren() {
    const n = stand ? stand.laufend : 0;
    if (!confirm('Die Zentrale jetzt aktualisieren?\n\nDanach startet sie neu. '
      + (n ? `Dabei werden die ${n === 1 ? 'laufende App' : `${n} laufenden Apps`} gestoppt. `
        + 'Apps mit „Mitstarten“ laufen danach von selbst wieder, andere bitte neu starten. ' : '')
      + 'Eigene Einstellungen, Passwort und installierte Apps bleiben erhalten.')) return;
    const alterStart = stand.selbst && stand.selbst.gestartet;
    try { await api('/api/zentrale-aktualisieren', {}); } catch (e) { toast(e.message); laden(); return; }
    // Öfter nachsehen als sonst, damit der kurze Neustart nicht verpasst wird
    const beobachten = async () => {
      let daten;
      try { daten = await api('/api/verwaltung'); } catch (e) {
        if (e instanceof TypeError) aufNeustartWarten(alterStart); // Zentrale schon weg
        return;
      }
      stand = daten;
      letzterText = JSON.stringify(daten);
      zeichnen();
      if (!neustartWartet && daten.selbst && daten.selbst.auftrag && daten.selbst.auftrag.laeuft) setTimeout(beobachten, 700);
    };
    beobachten();
  }

  let neustartWartet = false;
  function aufNeustartWarten(alterStart) {
    if (neustartWartet) return;
    neustartWartet = true;
    const seite = hinweisSeite('Die Zentrale startet neu.',
      ['Die neue Version ist eingespielt. Diese Seite lädt sich von selbst neu, sobald die Zentrale wieder da ist.'],
      ['Das dauert meist nur ein paar Sekunden. Danach bitte neu anmelden.', 'leise']);
    neustartAbwarten(seite, alterStart, 1500);
  }

  async function laden() {
    try {
      const daten = await api('/api/verwaltung');
      const text = JSON.stringify(daten);
      stand = daten;
      if (!$('zentrale-dialog').open) window.ZentraleThema.merken(daten.zentrale.thema, daten.zentrale.modus);
      if (text !== letzterText) { letzterText = text; zeichnen(); }
    } catch (e) { /* kurz nicht erreichbar */ }
  }

  // ---------- Aktionen ----------

  async function aktion(app, was, meldung) {
    try {
      await api(`/api/apps/${app.id}/${was}`, {});
      if (meldung) toast(meldung);
    } catch (e) { toast(e.message); }
    laden();
  }

  async function umschalten(app, schluessel, wert) {
    try { await api(`/api/apps/${app.id}/einstellungen`, { [schluessel]: wert }); }
    catch (e) { toast(e.message); }
    laden();
  }

  async function verschieben(index, richtung) {
    const ids = stand.apps.map((a) => a.id);
    const [eins] = ids.splice(index, 1);
    ids.splice(index + richtung, 0, eins);
    try { await api('/api/zentrale', { reihenfolge: ids }); } catch (e) { toast(e.message); }
    await laden();
    $('apps').querySelectorAll('article')[index + richtung]?.querySelector(`.reihenfolge button:not([disabled])`)?.focus();
  }

  async function entfernen(app) {
    if (!confirm(`„${app.name}“ aus der Zentrale entfernen? Der Ordner auf dem Rechner bleibt erhalten.`)) return;
    aktion(app, 'entfernen', 'Entfernt.');
  }

  async function alleStoppen() {
    const n = stand ? stand.laufend : 0;
    if (!n) { toast('Es läuft gerade keine App.'); return; }
    if (!confirm(n === 1 ? 'Die laufende App stoppen?' : `Alle ${n} laufenden Apps stoppen?`)) return;
    try {
      const antwort = await api('/api/alle-stoppen', {});
      toast(antwort.gestoppt === 1 ? '1 App gestoppt.' : `${antwort.gestoppt} Apps gestoppt.`);
    } catch (e) { toast(e.message); }
    laden();
  }

  async function zentraleBeenden() {
    if (!confirm('Alle Apps stoppen und die Zentrale beenden?\n\nDanach ist die Startseite für die Klasse nicht mehr erreichbar. '
      + 'Zum Neustart die Startdatei wieder öffnen.')) return;
    try { await api('/api/beenden', {}); } catch (e) { toast(e.message); return; }
    clearInterval(takt);
    clearInterval(zustandTakt);
    document.body.replaceChildren(Object.assign(document.createElement('main'), {
      className: 'beendet',
      innerHTML: '<h1>Die Zentrale ist beendet.</h1><p>Alle Apps sind gestoppt. Du kannst dieses Fenster schließen.</p>'
        + '<p class="leise">Zum Neustart die Startdatei der Zentrale wieder öffnen.</p>',
    }));
  }

  function hinweisSeite(titel, ...absaetze) {
    clearInterval(takt);
    clearInterval(zustandTakt);
    const seite = Object.assign(document.createElement('main'), { className: 'beendet' });
    seite.append(Object.assign(document.createElement('h1'), { textContent: titel }));
    for (const [text, klasse] of absaetze) {
      seite.append(Object.assign(document.createElement('p'), { textContent: text, className: klasse || '' }));
    }
    document.body.replaceChildren(seite);
    return seite;
  }

  // ---------- System-Updates des Pi (apt, über den Dienst schulapp-systemupdate) ----------

  let suGeladen = false;
  let suStand = null;
  let suTakt = null;

  function zeitpunkt(sekunden) {
    if (!sekunden) return '';
    const d = new Date(sekunden * 1000);
    const heute = new Date().toDateString() === d.toDateString();
    const uhr = d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
    return heute ? `heute um ${uhr} Uhr` : `am ${d.toLocaleDateString('de-DE')} um ${uhr} Uhr`;
  }

  function systemupdateKnopfZeichnen() {
    const z = suStand;
    let text = 'System-Updates';
    if (z && z.laeuft === 'installieren') text += ' (installiere …)';
    else if (z && z.laeuft) text += ' (prüfe …)';
    else if (z && z.neustart_noetig) text += ' (Neustart nötig)';
    else if (z && z.anzahl) text += ` (${z.anzahl})`;
    $('systemupdate-knopf-text').textContent = text;
    $('systemupdate-knopf').classList.toggle('hinweis', !!(z && (z.neustart_noetig || z.anzahl)));
  }

  function systemupdateZeichnen() {
    const z = suStand || {};
    const geraet = (stand && stand.system && stand.system.geraet) || 'Pi';
    $('systemupdate-titel').textContent = `System-Updates für den ${geraet}`;
    const status = $('systemupdate-status');
    let art = 'info';
    let text;
    if (z.laeuft === 'pruefen') text = 'Prüfe, was es Neues gibt … Das dauert meist unter einer Minute.';
    else if (z.laeuft === 'installieren') {
      text = z.zu_installieren
        ? `Installiere … ${Math.min(z.eingerichtet, z.zu_installieren)} von ${z.zu_installieren} Paketen eingerichtet.`
        : 'Installiere … Zuerst werden die Paketlisten geladen.';
    } else if (z.ergebnis === 'fehler') { art = 'fehler'; text = z.meldung || 'Das hat nicht geklappt.'; }
    else if (z.anzahl === null || z.anzahl === undefined) text = 'Noch nicht geprüft. „Prüfen“ lädt die Paketlisten und zeigt, was neu ist. Dabei wird noch nichts installiert.';
    else if (z.anzahl === 0) {
      art = 'gut';
      text = z.aktion === 'installieren' && z.ende && z.ende >= (z.geprueft || 0)
        ? `Fertig installiert ${zeitpunkt(z.ende)}. Das System ist auf dem neuesten Stand.`
        : `Alles aktuell (geprüft ${zeitpunkt(z.geprueft)}).`;
    } else {
      art = 'warn';
      text = `${z.anzahl} ${z.anzahl === 1 ? 'Paket ist' : 'Pakete sind'} neu (geprüft ${zeitpunkt(z.geprueft)}).`;
    }
    if (!z.laeuft && z.neustart_noetig) {
      art = 'warn';
      text += ` Damit Kernel und Firmware wirken, muss der ${geraet} neu starten.`;
    }
    status.className = `meldung ${art}`;
    status.textContent = text;

    const fortschritt = $('systemupdate-fortschritt');
    fortschritt.classList.toggle('versteckt', !z.laeuft);
    if (z.laeuft === 'installieren' && z.zu_installieren) {
      fortschritt.max = z.zu_installieren;
      fortschritt.value = Math.min(z.eingerichtet, z.zu_installieren);
    } else fortschritt.removeAttribute('value');

    const pakete = z.laeuft ? [] : (z.pakete || []);
    $('systemupdate-liste-box').classList.toggle('versteckt', !pakete.length);
    $('systemupdate-liste-titel').textContent = `Neue Pakete anzeigen (${pakete.length})`;
    $('systemupdate-liste').replaceChildren(...pakete.map((p) => el('li', {}, p.name, ' ',
      el('span', { klasse: 'leise', text: p.alt ? `${p.alt} → ${p.neu}` : `neu: ${p.neu}` }))));

    $('systemupdate-warnung').classList.toggle('versteckt', !(z.laeuft === 'installieren' || (!z.laeuft && z.anzahl)));
    $('systemupdate-pruefen').disabled = !!z.laeuft;
    $('systemupdate-pruefen').textContent = z.laeuft === 'pruefen' ? 'Prüfe …' : 'Prüfen';
    const installieren = $('systemupdate-installieren');
    installieren.classList.toggle('versteckt', !(z.laeuft === 'installieren' || (!z.laeuft && z.anzahl)));
    installieren.disabled = !!z.laeuft;
    installieren.textContent = z.laeuft === 'installieren' ? 'Installiere …' : `${z.anzahl || ''} ${z.anzahl === 1 ? 'Paket' : 'Pakete'} installieren`.trim();
    const neustart = $('systemupdate-neustart');
    neustart.classList.toggle('versteckt', !(!z.laeuft && z.neustart_noetig && stand && stand.system && stand.system.verfuegbar));
    neustart.textContent = `↻ ${geraet} neu starten`;

    const pre = $('systemupdate-protokoll');
    const unten = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 20;
    pre.textContent = z.protokoll || 'Noch keine Ausgaben.';
    if (unten) pre.scrollTop = pre.scrollHeight;
  }

  async function systemupdateLaden() {
    try { suStand = await api('/api/systemupdate'); } catch (e) {
      if ($('systemupdate-dialog').open) toast(e.message);
      return;
    }
    systemupdateKnopfZeichnen();
    if ($('systemupdate-dialog').open) systemupdateZeichnen();
    clearTimeout(suTakt);
    // Während etwas läuft, alle 2 Sekunden nachsehen (im offenen Fenster), sonst gar nicht
    if (suStand.laeuft) suTakt = setTimeout(systemupdateLaden, $('systemupdate-dialog').open ? 2000 : 15000);
  }

  async function systemupdateStarten(aktion) {
    if (aktion === 'installieren') {
      const geraet = (stand && stand.system && stand.system.geraet) || 'Pi';
      const frage = `${suStand.anzahl} ${suStand.anzahl === 1 ? 'Paket' : 'Pakete'} jetzt installieren?\n\n`
        + `Das kann eine Weile dauern, der ${geraet} ist währenddessen langsamer. Bitte nicht während des Unterrichts `
        + 'und den Strom erst trennen, wenn die Installation fertig ist.';
      if (!confirm(frage)) return;
    }
    try { await api(`/api/systemupdate/${aktion}`, {}); } catch (e) { toast(e.message); return; }
    suStand = Object.assign({}, suStand, { laeuft: aktion, eingerichtet: 0, zu_installieren: 0 });
    systemupdateKnopfZeichnen();
    systemupdateZeichnen();
    clearTimeout(suTakt);
    suTakt = setTimeout(systemupdateLaden, 1500);
  }

  function oeffneSystemupdate() {
    systemupdateZeichnen();
    $('systemupdate-dialog').showModal();
    systemupdateLaden();
  }

  // ---------- WLAN des Pi (über das Hilfsprogramm schulapp-wlan) ----------

  let wlanStand = {};
  let wlanTakt = null;
  let wlanSucht = false;
  let wlanGesehen = null;   // Ergebnis, das nach „Neu suchen“ nicht mehr angezeigt wird
  let wlanWahl = null;      // Netz, für das gerade das Formular offen ist
  let wlanWegSeit = 0;      // seit wann die Zentrale beim Verbinden nicht antwortet

  const wlanGeraet = () => (stand && stand.system && stand.system.geraet) || 'Pi';

  function wlanSignal(prozent) {
    const text = prozent >= 65 ? 'stark' : prozent >= 40 ? 'mittel' : 'schwach';
    return el('span', { klasse: 'leise', text: `Signal ${text} (${prozent} %)` });
  }

  function wlanZeile(name, details, ...knoepfe) {
    return el('div', { klasse: 'wlan-zeile' }, el('div', { klasse: 'text' }, el('strong', { text: name }), details), ...knoepfe);
  }

  function wlanStatusText() {
    const z = wlanStand;
    const geraet = wlanGeraet();
    const lauf = z.lauf && !(z.lauf.ende && z.lauf.ende === wlanGesehen) ? z.lauf : null;
    if (lauf && lauf.laeuft) {
      if (wlanWegSeit && Date.now() - wlanWegSeit > 8000) {
        return ['warn', `Diese Seite erreicht den ${geraet} gerade nicht. Hat das neue Netz geklappt, hat er jetzt eine andere Adresse: `
          + `Verbinde dieses Gerät mit „${lauf.ssid}“ und öffne die Verwaltung dort. Sonst ist der ${geraet} nach etwa anderthalb Minuten `
          + 'wieder im alten Netz, und hier geht es von selbst weiter.'];
      }
      return ['info', `Verbinde mit „${lauf.ssid}“ … Das dauert bis zu 45 Sekunden.`];
    }
    if (lauf && lauf.ergebnis === 'fehler') return ['fehler', `„${lauf.ssid}“: ${lauf.meldung}`];
    if (z.fehler) return ['fehler', z.fehler];
    if (!('karte' in z)) return ['info', 'Suche Netze in der Nähe …'];
    if (!z.karte) return ['warn', 'Dieses Gerät hat kein WLAN.'];
    if (!z.an) return ['warn', 'Das WLAN ist ausgeschaltet. Auf dem Raspberry Pi muss meist erst das WLAN-Land gesetzt sein: per SSH „sudo raspi-config“, dann „Localisation Options“ und „WLAN Country“.'];
    const aktiv = (z.gemerkt || []).find((n) => n.aktiv);
    if (!aktiv) return ['info', `Mit keinem WLAN verbunden.${z.lan ? ' Das LAN-Kabel ist verbunden.' : ''}`];
    let text = `Verbunden mit „${aktiv.ssid}“${z.adressen.length ? `, Adresse ${z.adressen[0]}` : ''}.${z.lan ? ' Das LAN-Kabel ist auch verbunden.' : ''}`;
    if (lauf && lauf.ergebnis === 'ok') {
      const fest = stand && stand.zentrale && stand.zentrale.feste_adresse;
      text += fest
        ? ` Für die Klasse gilt weiter die feste Adresse ${fest}. Prüfe unter „Mehr“, „Einstellungen der Zentrale“, ob sie noch stimmt.`
        : z.adresse ? ` Startseite für die Klasse: ${z.adresse}` : '';
      return ['gut', text];
    }
    return ['info', text];
  }

  function wlanZeichnen() {
    const z = wlanStand;
    const laeuft = !!(z.lauf && z.lauf.laeuft);
    $('wlan-titel').textContent = `WLAN für den ${wlanGeraet()}`;
    const [art, text] = wlanStatusText();
    if ($('wlan-status').textContent !== text) $('wlan-status').textContent = text;
    $('wlan-status').className = `meldung ${art}`;
    const bereit = !!(z.karte && z.an);
    $('wlan-listen').classList.toggle('versteckt', !bereit || !!wlanWahl);
    $('wlan-suchen').disabled = laeuft || wlanSucht;
    $('wlan-suchen').textContent = wlanSucht ? 'Suche …' : '↻ Neu suchen';
    $('wlan-versteckt').disabled = laeuft || !bereit;
    if (!bereit) return;

    const gemerkt = z.gemerkt || [];
    const netze = z.netze || [];
    $('wlan-netze').replaceChildren(...netze.map((netz) => {
      const bekannt = gemerkt.find((g) => g.ssid === netz.ssid);
      const details = el('span', {}, wlanSignal(netz.signal));
      const zusatz = netz.aktiv ? 'verbunden' : netz.art === 'offen' ? 'offen, ohne Passwort'
        : netz.art === 'wpa3' ? 'nur WPA3, klappt nicht auf jedem Gerät'
          : netz.art === 'nicht_moeglich' ? 'geht hier nicht (braucht eine andere Anmeldung)' : bekannt ? 'gemerkt' : '';
      if (zusatz) details.append(el('span', { klasse: 'leise', text: ` · ${zusatz}` }));
      if (netz.aktiv || netz.art === 'nicht_moeglich') return wlanZeile(netz.ssid, details);
      return wlanZeile(netz.ssid, details,
        bekannt && el('button', { type: 'button', klasse: 'klein', disabled: laeuft, 'aria-label': `Neues Passwort für ${netz.ssid}`,
          onclick: () => wlanFormular(netz) }, 'Neues Passwort'),
        el('button', { type: 'button', klasse: 'klein', disabled: laeuft, 'aria-label': `Mit ${netz.ssid} verbinden`,
          onclick: () => (bekannt ? wlanVerbinden({ uuid: bekannt.uuid, ssid: netz.ssid }) : wlanFormular(netz)) }, 'Verbinden'));
    }));
    if (!netze.length) $('wlan-netze').append(el('p', { klasse: 'leise', text: wlanSucht ? 'Suche …' : 'Keine Netze gefunden.' }));

    $('wlan-gemerkt').replaceChildren(...gemerkt.map((netz) => {
      const details = [netz.name && netz.name !== netz.ssid ? `gespeichert als „${netz.name}“` : '', netz.aktiv ? 'verbunden' : '']
        .filter(Boolean).join(' · ');
      return wlanZeile(netz.ssid, details && el('span', { klasse: 'leise', text: details }),
        !netz.aktiv && el('button', { type: 'button', klasse: 'klein', disabled: laeuft, 'aria-label': `${netz.ssid} entfernen`,
          onclick: () => wlanEntfernen(netz) }, 'Entfernen'));
    }));
    if (!gemerkt.length) $('wlan-gemerkt').append(el('p', { klasse: 'leise', text: 'Noch keine.' }));
  }

  function wlanFormular(netz) {
    wlanWahl = netz;
    $('wlan-formular').classList.toggle('versteckt', !netz);
    $('wlan-passwort').value = '';
    $('wlan-name').value = '';
    $('wlan-zeigen').checked = false;
    $('wlan-passwort').type = 'password';
    if (netz) {
      $('wlan-formular-titel').textContent = netz.versteckt ? 'Mit einem versteckten Netz verbinden' : `Mit „${netz.ssid}“ verbinden`;
      $('wlan-name-feld').classList.toggle('versteckt', !netz.versteckt);
      $('wlan-passwort-feld').classList.toggle('versteckt', netz.art === 'offen');
      $('wlan-formular-hinweis').textContent = (netz.art === 'offen'
        ? 'Dieses Netz hat kein Passwort. Zeigt es im Browser erst eine Anmeldeseite, kommt der ' + wlanGeraet() + ' damit nicht ins Internet.'
        : (netz.versteckt ? 'Ohne Passwort das Feld leer lassen. ' : '')
          + 'Das Passwort geht unverschlüsselt (http) an den ' + wlanGeraet() + '. Gib es am besten per LAN-Kabel oder in einem vertrauten Netz ein.');
    }
    wlanZeichnen();
    if (netz) (netz.versteckt ? $('wlan-name') : netz.art === 'offen' ? $('wlan-formular').querySelector('[type=submit]') : $('wlan-passwort')).focus();
  }

  function wlanAbsenden(ereignis) {
    ereignis.preventDefault();
    const netz = wlanWahl;
    const passwort = $('wlan-passwort').value;
    const ssid = netz.versteckt ? $('wlan-name').value : netz.ssid;
    if (!ssid) { toast('Bitte den Namen des Netzes eintragen.'); return; }
    const art = netz.versteckt && !passwort ? 'offen' : netz.art;
    if (art !== 'offen' && passwort.length < 8) { toast('Ein WLAN-Passwort hat mindestens 8 Zeichen.'); return; }
    wlanVerbinden({ ssid, ssid_hex: netz.ssid_hex, art, passwort, versteckt: !!netz.versteckt });
  }

  async function wlanVerbinden(daten) {
    const geraet = wlanGeraet();
    if (wlanStand.ueber_wlan || !wlanStand.lan) {
      const frage = `Mit „${daten.ssid}“ verbinden?\n\n`
        + (wlanStand.ueber_wlan ? `Du bist selbst über das WLAN mit dem ${geraet} verbunden. Diese Seite kann dabei abreißen. ` : '')
        + `Danach hat der ${geraet} meist eine andere Adresse, und die Klasse erreicht ihn nur im neuen Netz. `
        + 'Sicherer geht es mit einem LAN-Kabel.\n\n'
        + `Klappt es nicht, geht der ${geraet} von selbst zurück ins alte Netz.`;
      if (!confirm(frage)) return;
    }
    try { await api('/api/wlan/verbinden', daten); } catch (e) { toast(e.message); return; }
    wlanStand.lauf = { laeuft: true, ssid: daten.ssid };
    wlanWegSeit = 0;
    wlanFormular(null);
    clearTimeout(wlanTakt);
    wlanTakt = setTimeout(wlanAbwarten, 1500);
  }

  // Beim Wechsel kann die Verbindung weg sein: weiter nachfragen, bis die Zentrale antwortet
  async function wlanAbwarten() {
    try {
      const neu = await fetch('/api/wlan', { cache: 'no-store', signal: AbortSignal.timeout(5000) });
      if (neu.status === 401) { location.reload(); return; }
      const daten = await neu.json();
      wlanWegSeit = 0;
      if (!neu.ok) wlanStand = { fehler: daten.fehler };
      else if (daten.lauf && daten.lauf.laeuft) wlanStand.lauf = daten.lauf;
      else {
        wlanStand = Object.assign({ netze: wlanStand.netze }, daten);
        laden();
        if ($('wlan-dialog').open) wlanLaden(true);
        return;
      }
    } catch (e) { wlanWegSeit = wlanWegSeit || Date.now(); }
    if (!$('wlan-dialog').open) return;
    wlanZeichnen();
    wlanTakt = setTimeout(wlanAbwarten, 2000);
  }

  async function wlanLaden(suchen) {
    wlanSucht = suchen;
    wlanZeichnen();
    try {
      const daten = await api(suchen ? '/api/wlan/suchen' : '/api/wlan');
      wlanStand = Object.assign({ netze: wlanStand.netze }, daten.lauf && daten.lauf.laeuft ? wlanStand : {}, daten);
    } catch (e) { wlanStand = Object.assign({}, wlanStand, { fehler: e.message }); }
    wlanSucht = false;
    if (!$('wlan-dialog').open) return;
    wlanZeichnen();
    if (wlanStand.lauf && wlanStand.lauf.laeuft) { clearTimeout(wlanTakt); wlanTakt = setTimeout(wlanAbwarten, 2000); }
  }

  async function wlanEntfernen(netz) {
    if (!confirm(`„${netz.ssid}“ entfernen?\n\nDer ${wlanGeraet()} verbindet sich dann nicht mehr von selbst damit. Zum erneuten Verbinden brauchst du das Passwort.`)) return;
    try { await api('/api/wlan/entfernen', { uuid: netz.uuid }); } catch (e) { toast(e.message); return; }
    wlanLaden(false);
  }

  function oeffneWlan() {
    wlanStand = {};
    wlanWahl = null;
    wlanWegSeit = 0;
    $('wlan-dialog').showModal();
    wlanLaden(true);
  }

  async function systemAusschalten(aktion) {
    const geraet = (stand.system && stand.system.geraet) || 'Rechner';
    const neustart = aktion === 'neustarten';
    const frage = neustart
      ? `Alle Apps stoppen und den ${geraet} neu starten?\n\nFür etwa eine Minute sind die Startseite und alle Apps nicht erreichbar. `
        + 'Danach startet die Zentrale von selbst wieder.'
      : `Alle Apps stoppen und den ${geraet} herunterfahren?\n\nDanach sind die Startseite und alle Apps nicht mehr erreichbar. `
        + (geraet === 'Pi' ? 'Wieder einschalten lässt sich der Pi nur am Gerät selbst: Strom trennen und wieder anschließen.'
          : 'Wieder einschalten lässt sich der Rechner nur am Gerät selbst.');
    if (!confirm(frage)) return;
    try { await api(`/api/system/${aktion}`, {}); } catch (e) { toast(e.message); return; }
    if (!neustart) {
      hinweisSeite(`Der ${geraet} fährt herunter.`,
        [geraet === 'Pi' ? 'Alle Apps sind gestoppt. Wenn die grüne Lampe am Pi nicht mehr blinkt, kann der Strom getrennt werden.'
          : 'Alle Apps sind gestoppt. Du kannst dieses Fenster schließen.'],
        [geraet === 'Pi' ? 'Zum Einschalten den Strom wieder anschließen. Die Zentrale startet dann von selbst.'
          : 'Nach dem Einschalten startet die Zentrale von selbst, wenn sie als Dienst eingerichtet ist.', 'leise']);
      return;
    }
    const seite = hinweisSeite(`Der ${geraet} startet neu.`,
      ['Alle Apps sind gestoppt. Diese Seite lädt sich von selbst neu, sobald die Zentrale wieder da ist.'],
      ['Das dauert meist ein bis zwei Minuten.', 'leise']);
    neustartAbwarten(seite, stand.selbst && stand.selbst.gestartet, 3000);
  }

  // Neu laden, sobald die Zentrale neu gestartet ist: Sie war kurz weg
  // oder meldet einen anderen Startzeitpunkt als vorher.
  function neustartAbwarten(seite, alterStart, takt) {
    let wegGewesen = false;
    const beginn = Date.now();
    const pruefen = async () => {
      try {
        const antwort = await fetch('/api/startseite', { cache: 'no-store' });
        const daten = antwort.ok ? await antwort.json() : null;
        if (daten && (wegGewesen || (alterStart && daten.gestartet && daten.gestartet !== alterStart))) {
          location.reload();
          return;
        }
      } catch (e) { wegGewesen = true; }
      if (Date.now() - beginn > 5 * 60 * 1000) {
        seite.append(Object.assign(document.createElement('p'), {
          textContent: 'Die Zentrale meldet sich noch nicht. Später diese Seite neu laden.', className: 'leise' }));
        return;
      }
      setTimeout(pruefen, takt);
    };
    setTimeout(pruefen, takt);
  }

  // ---------- Einstellungen ----------

  async function oeffneEinstellungen(app) {
    let daten;
    try { daten = await api(`/api/apps/${app.id}/einstellungen`); } catch (e) { toast(e.message); return; }
    einstellungenApp = app;
    $('einstellungen-titel').textContent = `${app.symbol} ${daten.name}`;
    $('einstellungen-hinweis').textContent = daten.hinweis || '';
    const felder = $('einstellungen-felder');
    felder.replaceChildren();
    felder.append(
      el('label', { for: 'f-ordner', text: 'Ordner auf diesem Rechner' }),
      el('input', { id: 'f-ordner', name: 'ordner', value: daten.ordner || '', placeholder: 'leer = automatisch suchen' }),
      el('p', { klasse: 'hilfe', text: daten.ordner_gefunden ? `Gefunden: ${daten.ordner_gefunden}` : 'Die Zentrale sucht neben ihrem eigenen Ordner und im Unterordner „apps“.' }));
    for (const feld of daten.felder) {
      const id = `f-${feld.name}`;
      if (feld.art === 'janein') {
        felder.append(el('label', { klasse: 'schalter' },
          el('input', { type: 'checkbox', id, 'data-feld': feld.name, checked: feld.wert }), feld.titel));
        continue;
      }
      felder.append(el('label', { for: id, text: feld.titel }));
      felder.append(el('input', {
        id, 'data-feld': feld.name,
        type: feld.art === 'zahl' ? 'number' : feld.art === 'passwort' ? 'password' : 'text',
        autocomplete: feld.art === 'passwort' ? 'new-password' : 'off',
        value: feld.art === 'passwort' ? '' : String(feld.wert ?? ''),
        placeholder: feld.art === 'passwort' ? (feld.gesetzt ? 'festgelegt – leer lassen = unverändert' : 'noch nicht festgelegt') : '',
      }));
    }
    if (!daten.felder.length && !daten.ordner_gefunden) {
      felder.append(el('p', { klasse: 'hilfe', text: 'Weitere Einstellungen gibt es, sobald der Ordner gefunden ist.' }));
    }
    const laeuft = ['läuft', 'startet'].includes(app.zustand.zustand);
    $('einstellungen-neustart').classList.toggle('versteckt', !laeuft || !daten.felder.length);
    $('einstellungen-meldung').classList.add('versteckt');
    $('einstellungen-dialog').showModal();
  }

  $('einstellungen-formular').addEventListener('submit', async (e) => {
    e.preventDefault();
    const app = einstellungenApp;
    const werte = {};
    for (const eingabe of $('einstellungen-felder').querySelectorAll('[data-feld]')) {
      werte[eingabe.dataset.feld] = eingabe.type === 'checkbox' ? eingabe.checked : eingabe.value;
    }
    try {
      await api(`/api/apps/${app.id}/einstellungen`, { ordner: $('f-ordner').value, werte });
      if (e.submitter && e.submitter.value === 'neustart') {
        await api(`/api/apps/${app.id}/neustarten`, {});
        toast('Gespeichert und neu gestartet.');
      } else {
        const laeuft = ['läuft', 'startet'].includes(app.zustand.zustand);
        toast(laeuft ? 'Gespeichert. Die Änderungen gelten nach einem Neustart der App.' : 'Gespeichert.');
      }
      $('einstellungen-dialog').close();
      laden();
    } catch (fehler) {
      $('einstellungen-meldung').textContent = fehler.message;
      $('einstellungen-meldung').classList.remove('versteckt');
    }
  });

  // ---------- Protokoll ----------

  let protokollOffen = false;

  async function protokollLaden() {
    try {
      const daten = await api(`/api/apps/${protokollApp.id}/${protokollOffen ? 'protokoll-offen' : 'protokoll'}`);
      $('protokoll-zeigen').classList.toggle('versteckt', !daten.verdeckt && !protokollOffen);
      $('protokoll-zeigen').textContent = protokollOffen ? 'Passwörter verdecken' : 'Passwörter zeigen';
      const pre = $('protokoll-text');
      pre.textContent = daten.text || 'Noch keine Ausgaben. Die App wurde noch nicht über die Zentrale gestartet.';
      pre.scrollTop = pre.scrollHeight;
    } catch (e) { toast(e.message); }
  }

  function oeffneProtokoll(app) {
    protokollApp = app;
    protokollOffen = false;
    $('protokoll-zeigen').classList.add('versteckt');
    $('protokoll-titel').textContent = `Protokoll: ${app.name}`;
    $('protokoll-text').textContent = '…';
    $('protokoll-dialog').showModal();
    protokollLaden();
  }
  $('protokoll-neu').addEventListener('click', protokollLaden);
  $('protokoll-zeigen').addEventListener('click', () => { protokollOffen = !protokollOffen; protokollLaden(); });

  // ---------- Passwort einer App (erst auf Klick zeigen) ----------

  let passwortApp = null;
  function oeffnePasswort(app) {
    passwortApp = app;
    $('passwort-titel').textContent = `Lehrer-Passwort: ${app.name}`;
    $('passwort-text').textContent = '••••••';
    $('passwort-zeigen').textContent = 'Zeigen';
    $('passwort-lehrkraefte').checked = !!app.passwort_fuer_lehrkraefte;
    $('passwort-dialog').showModal();
  }
  $('passwort-lehrkraefte').addEventListener('change', async (e) => {
    try {
      await api(`/api/apps/${passwortApp.id}/einstellungen`, { passwort_fuer_lehrkraefte: e.target.checked });
      toast(e.target.checked ? 'Lehrkräfte sehen dieses Passwort jetzt auf der Karte.' : 'Nur Admins sehen dieses Passwort.');
    } catch (fehler) { toast(fehler.message); e.target.checked = !e.target.checked; }
    laden();
  });
  $('passwort-zeigen').addEventListener('click', async () => {
    const text = $('passwort-text');
    if ($('passwort-zeigen').textContent === 'Verbergen') {
      text.textContent = '••••••'; $('passwort-zeigen').textContent = 'Zeigen'; return;
    }
    try {
      const daten = await api(`/api/apps/${passwortApp.id}/passwort`);
      text.textContent = daten.passwort; $('passwort-zeigen').textContent = 'Verbergen';
    } catch (e) { toast(e.message); }
  });
  $('passwort-dialog').addEventListener('close', () => { $('passwort-text').textContent = '••••••'; });

  // ---------- Anmeldung über die Zentrale für selbst ergänzte Apps ----------

  let anmeldungApp = null;

  function anmeldungDaten(u) {
    const zeilen = [];
    if (u.lehrkraft) zeilen.push('von Lehrkräften: Name, Kennung und ob Admin, dazu die eigenen Klassen (Admins: alle)');
    if (u.schueler) zeilen.push('von Kindern: der eigene Name, eine Kennung und die Klasse');
    if (u.namensliste) zeilen.push('dazu die Namen aller Kinder der Klasse');
    return zeilen;
  }

  function oeffneAnmeldung(app) {
    anmeldungApp = app;
    const { erlaubt, wunsch } = app.anmeldung;
    const fragen = !!wunsch && (!erlaubt || app.anmeldung.will_mehr);
    $('anmeldung-titel').textContent = `Anmeldung über die Zentrale: ${app.name}`;
    $('anmeldung-text').textContent = fragen
      ? 'Wer die App aus der Zentrale öffnet, ist dort gleich angemeldet. Dafür bekommt die App beim Öffnen:'
      : 'Erlaubt. Beim Öffnen aus der Zentrale bekommt die App:';
    $('anmeldung-liste').replaceChildren(...anmeldungDaten(fragen ? wunsch : erlaubt).map((text) => el('li', { text })));
    $('anmeldung-erlauben').classList.toggle('versteckt', !fragen);
    $('anmeldung-zurueck').classList.toggle('versteckt', !erlaubt);
    $('anmeldung-neustart').classList.toggle('versteckt', !['läuft', 'startet'].includes(app.zustand.zustand));
    meldungIn('anmeldung-meldung', '');
    $('anmeldung-dialog').showModal();
  }

  async function anmeldungSetzen(erlauben) {
    const knoepfe = [$('anmeldung-erlauben'), $('anmeldung-zurueck')];
    knoepfe.forEach((k) => { k.disabled = true; });
    try {
      await api(`/api/apps/${anmeldungApp.id}/anmeldung`, erlauben ? { erlauben, umfang: anmeldungApp.anmeldung.wunsch } : { erlauben });
      $('anmeldung-dialog').close();
      toast(erlauben ? 'Erlaubt. Die App startet neu.' : 'Zurückgenommen. Die App bekommt keine Anmeldungen mehr.');
    } catch (e) { meldungIn('anmeldung-meldung', e.message, 'fehler'); }
    knoepfe.forEach((k) => { k.disabled = false; });
    laden();
  }
  $('anmeldung-erlauben').addEventListener('click', () => anmeldungSetzen(true));
  $('anmeldung-zurueck').addEventListener('click', () => anmeldungSetzen(false));

  // ---------- Lehrkraft-PIN einer App (verdeckt bis zum Klick) ----------

  const VERDECKT = '••••••';
  let pinApp = null;
  let pinInfo = null;
  let pinBestaetigt = false;
  function pinMeldung(text, art = 'fehler') {
    const m = $('pin-meldung');
    m.textContent = text || '';
    m.className = `meldung ${art}${text ? '' : ' versteckt'}`;
  }
  function pinArtAnzeigen() {
    const eigene = $('pin-formular').elements.art.value === 'eigene';
    $('pin-eigene').classList.toggle('versteckt', !eigene);
    $('pin-1').required = eigene; $('pin-2').required = eigene;
  }
  for (const r of $('pin-formular').elements.art) r.addEventListener('change', () => { pinArtAnzeigen(); pinBestaetigt = false; pinKnopf(); });
  function pinKnopf() {
    const einrichten = pinInfo && pinInfo.pin_set === false;
    $('pin-los').textContent = pinBestaetigt ? 'Wirklich? Die alte PIN gilt dann nicht mehr'
      : einrichten ? 'PIN einrichten' : 'PIN zurücksetzen';
  }
  function pinVerdecken() { $('pin-text').textContent = VERDECKT; $('pin-zeigen').textContent = 'Zeigen'; }
  function pinWahlZeigen(an) {
    $('pin-wahl').classList.toggle('versteckt', !an);
    $('pin-los').classList.toggle('versteckt', !an);
    $('pin-neu').classList.toggle('versteckt', an);
    $('pin-neustart-zeile').classList.toggle('versteckt', !an || !pinInfo.laeuft || pinInfo.pin_set === false);
    pinBestaetigt = false; pinKnopf();
  }
  async function oeffnePin(app) {
    pinApp = app; pinInfo = null; pinBestaetigt = false;
    $('pin-formular').reset();
    $('pin-titel').textContent = `Lehrer-PIN: ${app.name}`;
    $('pin-pruefe').classList.remove('versteckt');
    for (const id of ['pin-anzeige', 'pin-wahl', 'pin-los', 'pin-neu', 'pin-zeigen']) $(id).classList.add('versteckt');
    pinVerdecken();
    pinMeldung('');
    pinArtAnzeigen();
    $('pin-dialog').showModal();
    try {
      pinInfo = await api(`/api/apps/${app.id}/pin`);
    } catch (e) { $('pin-pruefe').classList.add('versteckt'); pinMeldung(e.message); return; }
    $('pin-pruefe').classList.add('versteckt');
    if (pinInfo.bekannt) {
      $('pin-anzeige').classList.remove('versteckt');
      $('pin-zeigen').classList.remove('versteckt');
    }
    if (pinInfo.faehig !== 'json') {
      pinMeldung(pinInfo.hinweis || 'Diese App bietet keinen Weg, die PIN über die Zentrale zu setzen.', 'warn');
      return;
    }
    if (pinInfo.fehler) pinMeldung(pinInfo.fehler);
    if (pinInfo.pin_set === false) {
      pinMeldung('Noch keine PIN. Beim ersten Start vergibt die Zentrale selbst eine, oder hier jetzt eine einrichten.', 'info');
      pinWahlZeigen(true);
    } else if (!pinInfo.bekannt) {
      pinMeldung('Die Zentrale kennt die PIN nicht, weil sie außerhalb der Zentrale gesetzt wurde. Mit „PIN zurücksetzen“ eine neue vergeben, die sich die Zentrale merkt.', 'info');
      pinWahlZeigen(false);
    } else {
      pinWahlZeigen(false);
    }
  }
  $('pin-zeigen').addEventListener('click', async () => {
    if ($('pin-zeigen').textContent === 'Verbergen') { pinVerdecken(); return; }
    try {
      const daten = await api(`/api/apps/${pinApp.id}/passwort`);
      $('pin-text').textContent = daten.passwort; $('pin-zeigen').textContent = 'Verbergen';
    } catch (e) { pinMeldung(e.message); }
  });
  $('pin-neu').addEventListener('click', () => { pinMeldung(''); pinWahlZeigen(true); });
  $('pin-formular').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = $('pin-formular');
    const daten = { art: f.elements.art.value, neu_starten: $('pin-neustart').checked };
    if (daten.art === 'eigene') {
      if ($('pin-1').value !== $('pin-2').value) { pinMeldung('Die beiden Eingaben stimmen nicht überein.'); return; }
      daten.pin = $('pin-1').value;
    }
    // Zurücksetzen erst beim zweiten Klick; eine neue PIN einrichten geht gleich
    if (pinInfo.pin_set !== false && !pinBestaetigt) { pinBestaetigt = true; pinKnopf(); return; }
    pinMeldung('');
    $('pin-los').disabled = true;
    try {
      const antwort = await api(`/api/apps/${pinApp.id}/pin`, daten);
      $('pin-1').value = ''; $('pin-2').value = '';
      pinInfo.pin_set = true; pinInfo.bekannt = true;
      pinWahlZeigen(false);
      $('pin-anzeige').classList.remove('versteckt');
      $('pin-zeigen').classList.remove('versteckt');
      $('pin-text').textContent = antwort.pin; $('pin-zeigen').textContent = 'Verbergen';
      const zusatz = antwort.neu_gestartet ? ' Die App wurde neu gestartet.' : '';
      pinMeldung(`Neue PIN gesetzt. Die alte gilt nicht mehr. Die Zentrale merkt sie sich, sie steht jederzeit hier.${zusatz}`, 'gut');
      laden();
    } catch (fehler) {
      pinMeldung(fehler.message);
      pinBestaetigt = false; pinKnopf();
    } finally {
      $('pin-los').disabled = false;
    }
  });
  $('pin-dialog').addEventListener('close', () => { pinVerdecken(); $('pin-1').value = ''; $('pin-2').value = ''; });

  // ---------- Eigene Apps ----------

  const eigeneFormular = $('eigene-formular');
  // Was „Prüfen“ zuletzt im GitHub-Repository gefunden hat
  let erkannt = null;
  // Felder, die „Prüfen“ selbst ausgefüllt hat (die darf ein neues „Prüfen“ wieder überschreiben)
  let vorschlaege = {};

  // Bei „Von GitHub“ bestimmt das Repository, ob es eine HTML-App oder ein Server wird
  function wirklicheArt() {
    const art = eigeneFormular.elements.art.value;
    if (art !== 'github') return art;
    return erkannt && erkannt.art ? erkannt.art : null;
  }

  function artAnzeigen() {
    const art = eigeneFormular.elements.art.value;
    const github = art === 'github';
    const zip = art === 'zip';
    const wirklich = wirklicheArt();
    for (const block of eigeneFormular.querySelectorAll('[data-fuer]')) {
      const arten = block.dataset.fuer.split(' ');
      let passt = arten.includes(art) || (github && wirklich && arten.includes(wirklich));
      if (github && block.hasAttribute('data-nicht-github')) passt = false;
      block.classList.toggle('versteckt', !passt);
    }
    // Bei GitHub stehen Ordner & Co. eingeklappt unter „Mehr Optionen“, sonst offen wie bisher
    const mehr = $('e-mehr');
    mehr.classList.toggle('ohne-titel', !github);
    if (!github) mehr.open = true;
    else if (!mehr.dataset.geoeffnet) mehr.open = false;
    mehr.classList.toggle('versteckt', github && !wirklich);
    $('e-ordner-titel').textContent = github ? 'Ordner (freiwillig)' : 'Ordner auf diesem Rechner';
    $('e-ordner-hilfe').textContent = github
      ? 'Leer lassen: Die Zentrale legt die App in ihren eigenen Ordner „apps“.'
      : 'Den Pfad im Explorer bzw. Finder kopieren und hier einfügen.';
    $('e-speichern').textContent = github ? '⬇ Hinzufügen und installieren' : zip ? '📦 Hinzufügen und entpacken' : 'Speichern';
    // Den Namen füllt bei GitHub erst „Prüfen“ bzw. die ZIP-Datei; vorher soll der Browser nicht danach fragen
    eigeneFormular.elements.name.required = !(github && !erkannt) && !(zip && !zipErkannt);
    eigeneFormular.elements.url.required = art === 'link';
    eigeneFormular.elements.ordner.required = art === 'ordner' || art === 'server';
    eigeneFormular.elements.befehl.required = wirklich === 'server';
    eigeneFormular.elements.port.required = wirklich === 'server';
  }
  for (const r of eigeneFormular.elements.art) r.addEventListener('change', artAnzeigen);
  $('e-mehr').addEventListener('toggle', () => {
    if (eigeneFormular.elements.art.value === 'github' && $('e-mehr').open) $('e-mehr').dataset.geoeffnet = '1';
  });
  $('e-zu-github').addEventListener('click', () => {
    for (const r of eigeneFormular.elements.art) r.checked = r.value === 'github';
    const repo = eigeneFormular.elements.repo.value.trim();
    if (repo && !$('e-github').value.trim()) $('e-github').value = repo;
    artAnzeigen();
    $('e-github').focus();
  });

  function repoGroesse(kb) {
    if (!kb) return '';
    if (kb < 1024) return `ca. ${kb} KB`;
    const mb = kb / 1024;
    return `ca. ${mb < 10 ? mb.toFixed(1).replace('.', ',') : Math.round(mb)} MB`;
  }

  // Ein Feld nur füllen, wenn es leer ist oder noch den alten Vorschlag enthält
  function vorschlagen(name, wert) {
    const feld = eigeneFormular.elements[name];
    if (wert === undefined || wert === null) return;
    if (!feld.value || feld.value === vorschlaege[name]) {
      feld.value = wert;
      vorschlaege[name] = String(wert);
    }
  }

  function erkanntZeigen() {
    const box = $('e-erkannt');
    box.replaceChildren();
    box.className = 'erkannt';
    if (!erkannt) { box.classList.add('versteckt'); return; }
    const umfang = repoGroesse(erkannt.groesse_kb);
    if (erkannt.art === 'ordner') {
      box.append(el('strong', { text: `✔ Erkannt: HTML-App (Startdatei ${eigeneFormular.elements.startdatei.value || erkannt.startdatei}${umfang ? ', ' + umfang : ''})` }));
    } else if (erkannt.art === 'server' && erkannt.quelle === 'release') {
      box.append(el('strong', { text: `✔ Erkannt: Server-Programm aus dem GitHub-Release ${erkannt.version || ''}`.trim() }));
      if (erkannt.programm) {
        box.append(el('p', {}, 'Für diesen Rechner: ', el('code', { text: erkannt.programm }), umfang ? ` (${umfang})` : ''));
      }
      box.append(el('p', { text: 'Die Zentrale startet es mit dem Port unten. Startbefehl und Seiten bitte kurz prüfen.' }));
    } else if (erkannt.art === 'server') {
      box.append(el('strong', { text: `✔ Erkannt: eigener Server (Start mit „${erkannt.befehl}“${umfang ? ', ' + umfang : ''})` }),
        el('p', { text: 'Bitte unten prüfen, auf welchem Port das Programm läuft.' }));
    } else {
      box.classList.add('warn');
      box.append(el('strong', { text: 'Die Art der App ließ sich nicht sicher erkennen.' }),
        el('p', { text: 'Was ist es?' }),
        el('div', { klasse: 'knoepfe' },
          el('button', { type: 'button', klasse: 'klein', text: '📁 HTML-App (Dateien im Browser)', onclick: () => { erkannt.art = 'ordner'; vorschlagen('startdatei', 'index.html'); artAnzeigen(); erkanntZeigen(); } }),
          el('button', { type: 'button', klasse: 'klein', text: '⚙️ Server (Programm)', onclick: () => { erkannt.art = 'server'; artAnzeigen(); erkanntZeigen(); } })));
      return;
    }
    if (erkannt.hinweis) box.append(el('p', { text: '⚠ ' + erkannt.hinweis }));
    const ordner = eigeneFormular.elements.ordner.value.trim();
    if (erkannt.ordner_belegt && !ordner) {
      box.classList.add('warn');
      box.append(el('p', { text: `Der Ordner ${erkannt.ordner} ist schon belegt. Unter „Mehr Optionen“ bitte einen anderen, leeren Ordner eintragen.` }));
    } else {
      box.append(el('p', {}, 'Wird installiert nach ', el('code', { text: ordner || erkannt.ordner }),
        '. „Aktualisieren“ holt später den neuesten Stand von GitHub.'));
    }
  }

  let pruefung = null;
  let fehlgeschlagen = '';
  // Vorschläge aus einem früheren Prüfen wieder leeren, wenn das neue Prüfen nichts ergibt
  function vorschlaegeLeeren() {
    for (const [name, wert] of Object.entries(vorschlaege)) {
      if (eigeneFormular.elements[name].value === wert && name !== 'port') eigeneFormular.elements[name].value = '';
    }
    vorschlaege = {};
  }
  async function githubPruefen(nochmal) {
    const text = $('e-github').value.trim();
    if (!text) { erkannt = null; erkanntZeigen(); artAnzeigen(); return null; }
    if (erkannt && erkannt.eingabe === text) return erkannt;
    // Ein fehlgeschlagener Link wird nur auf ausdrücklichen Wunsch noch einmal gefragt
    if (text === fehlgeschlagen && nochmal !== true) return null;
    if (pruefung && pruefung.text === text) return pruefung.versprechen;
    const box = $('e-erkannt');
    box.className = 'erkannt';
    box.replaceChildren(el('strong', { text: 'Schaue im Repository nach …' }));
    $('e-github-pruefen').disabled = true;
    const versprechen = (async () => {
      try {
        const daten = await api('/api/github-pruefen', { repo: text });
        daten.eingabe = text;
        fehlgeschlagen = '';
        if (erkannt && erkannt.repo !== daten.repo) vorschlaegeLeeren();
        erkannt = daten;
        vorschlagen('name', daten.name);
        vorschlagen('beschreibung', daten.beschreibung);
        vorschlagen('startdatei', daten.startdatei);
        vorschlagen('befehl', daten.befehl);
        vorschlagen('port', daten.port);
        if (daten.pfad && daten.pfad !== '/') vorschlagen('pfad', daten.pfad);
        vorschlagen('admin', daten.admin || undefined);
        // Programm aus dem Release: Ordner & Co. sind dann wichtig genug, um sie gleich zu zeigen
        if (daten.quelle === 'release') { $('e-mehr').open = true; $('e-mehr').dataset.geoeffnet = '1'; }
        artAnzeigen();
        erkanntZeigen();
        return daten;
      } catch (fehler) {
        erkannt = null;
        fehlgeschlagen = text;
        vorschlaegeLeeren();
        artAnzeigen();
        box.className = 'erkannt fehler';
        box.replaceChildren(el('strong', { text: 'Das hat nicht geklappt.' }), el('p', { text: fehler.message }));
        return null;
      } finally {
        $('e-github-pruefen').disabled = false;
        pruefung = null;
      }
    })();
    pruefung = { text, versprechen };
    return versprechen;
  }
  $('e-github-pruefen').addEventListener('click', () => githubPruefen(true));
  $('e-github').addEventListener('change', () => githubPruefen());
  $('e-github').addEventListener('paste', () => setTimeout(() => githubPruefen(), 0));
  $('e-github').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); githubPruefen(true); }
  });
  eigeneFormular.elements.ordner.addEventListener('input', () => { if (erkannt) erkanntZeigen(); });

  // ---------- ZIP-Datei einer HTML-App ----------

  // Lädt eine ZIP-Datei hoch und meldet den Fortschritt (fetch kann das beim Hochladen nicht)
  function zipHochladen(datei, fortschritt) {
    return new Promise((fertig, fehler) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/zip/hochladen');
      xhr.setRequestHeader('Content-Type', 'application/zip');
      xhr.setRequestHeader('X-Zentrale', '1');
      xhr.setRequestHeader('X-Dateiname', encodeURIComponent(datei.name));
      xhr.upload.onprogress = (e) => { if (e.lengthComputable && fortschritt) fortschritt(e.loaded / e.total); };
      xhr.onload = () => {
        if (xhr.status === 401) { location.reload(); return; }
        let inhalt = {};
        try { inhalt = JSON.parse(xhr.responseText); } catch (e) { /* leer lassen */ }
        if (xhr.status === 200) fertig(inhalt);
        else fehler(new Error(inhalt.fehler || 'Das Hochladen hat nicht geklappt.'));
      };
      xhr.onerror = () => fehler(new Error('Die Verbindung zur Zentrale ist abgebrochen.'));
      xhr.send(datei);
    });
  }

  let zipErkannt = null;
  function zipErkanntZeigen(text, klasse) {
    const box = $('e-zip-erkannt');
    box.className = 'erkannt' + (klasse ? ' ' + klasse : '');
    box.replaceChildren();
    if (text) { box.append(el('strong', { text })); return; }
    if (!zipErkannt) { box.classList.add('versteckt'); return; }
    box.append(el('strong', { text: `✔ Erkannt: HTML-App (Startdatei ${eigeneFormular.elements.startdatei.value || zipErkannt.startdatei}, ${zipErkannt.dateien} Datei${zipErkannt.dateien === 1 ? '' : 'en'}, ${groesse(zipErkannt.groesse)})` }));
    if (zipErkannt.hinweis) {
      box.classList.add('warn');
      box.append(el('p', { text: '⚠ ' + zipErkannt.hinweis }));
    }
    box.append(el('p', {}, 'Wird entpackt nach ', el('code', { text: zipErkannt.ordner }), '.'));
  }
  $('e-zip').addEventListener('change', async () => {
    const datei = $('e-zip').files[0];
    if (zipErkannt) vorschlaegeLeeren();
    zipErkannt = null;
    $('e-startdateien').replaceChildren();
    artAnzeigen();
    if (!datei) { zipErkanntZeigen(); return; }
    zipErkanntZeigen(`Lade „${datei.name}“ hoch …`);
    try {
      zipErkannt = await zipHochladen(datei, (anteil) => zipErkanntZeigen(`Lade „${datei.name}“ hoch … ${Math.round(anteil * 100)} %`));
    } catch (fehler) {
      zipErkanntZeigen('Das hat nicht geklappt.', 'fehler');
      $('e-zip-erkannt').append(el('p', { text: fehler.message }));
      artAnzeigen();
      return;
    }
    vorschlagen('name', zipErkannt.name);
    vorschlagen('startdatei', zipErkannt.startdatei);
    $('e-startdateien').replaceChildren(...zipErkannt.html.map((h) => el('option', { value: h })));
    artAnzeigen();
    zipErkanntZeigen();
  });
  eigeneFormular.elements.startdatei.addEventListener('input', () => { if (zipErkannt) zipErkanntZeigen(); });

  function zipErsetzen(app) {
    const wahl = el('input', { type: 'file', accept: '.zip,application/zip' });
    wahl.addEventListener('change', async () => {
      const datei = wahl.files[0];
      if (!datei) return;
      if (!confirm(`„${app.name}“ durch den Inhalt von „${datei.name}“ ersetzen? Name, Symbol und Sichtbarkeit bleiben.`)) return;
      try {
        toast(`Lade „${datei.name}“ hoch …`);
        const info = await zipHochladen(datei, (anteil) => toast(`Lade „${datei.name}“ hoch … ${Math.round(anteil * 100)} %`));
        toast('Entpacke …');
        const ergebnis = await api(`/api/apps/${app.id}/zip`, { kennung: info.kennung });
        toast(`${app.name} ersetzt (${ergebnis.dateien} Datei${ergebnis.dateien === 1 ? '' : 'en'}, Startdatei ${ergebnis.startdatei}).`);
        laden();
      } catch (fehler) { toast(fehler.message); }
    });
    wahl.click();
  }

  async function oeffneEigene(app) {
    eigeneFormular.reset();
    eigeneFormular.elements.id.value = '';
    eigeneFormular.elements.quelle.value = '';
    erkannt = null;
    zipErkannt = null;
    $('e-startdateien').replaceChildren();
    zipErkanntZeigen();
    fehlgeschlagen = '';
    vorschlaege = {};
    delete $('e-mehr').dataset.geoeffnet;
    erkanntZeigen();
    $('eigene-titel').textContent = 'App hinzufügen';
    // „Von GitHub“ gibt es nur beim Hinzufügen; eine vorhandene App bleibt, was sie ist
    $('art-github').classList.toggle('versteckt', Boolean(app));
    $('art-zip').classList.toggle('versteckt', Boolean(app));
    $('eigene-dialog').querySelector('.arten').classList.toggle('fuenf', !app);
    if (app) {
      try {
        const daten = await api(`/api/apps/${app.id}/einstellungen`);
        const eintrag = daten.eintrag || {};
        for (const [k, v] of Object.entries(eintrag)) {
          const feld = eigeneFormular.elements[k];
          if (!feld) continue;
          if (k === 'art') { for (const r of feld) r.checked = r.value === v; } else feld.value = v ?? '';
        }
        $('eigene-titel').textContent = `${app.name} bearbeiten`;
      } catch (e) { toast(e.message); return; }
    }
    // Vorschlag für den Port: der nächste freie Hunderter ab 8500
    if (!app && stand && stand.naechster_port) eigeneFormular.elements.port.value = stand.naechster_port;
    artAnzeigen();
    $('eigene-meldung').classList.add('versteckt');
    $('eigene-dialog').showModal();
  }

  eigeneFormular.addEventListener('submit', async (e) => {
    e.preventDefault();
    const meldung = $('eigene-meldung');
    meldung.classList.add('versteckt');
    const daten = Object.fromEntries(new FormData(eigeneFormular).entries());
    const github = daten.art === 'github';
    const zip = daten.art === 'zip';
    if (zip) {
      if (!zipErkannt) {
        meldung.textContent = 'Bitte zuerst eine ZIP-Datei auswählen und warten, bis sie hochgeladen ist.';
        meldung.classList.remove('versteckt');
        return;
      }
      daten.art = 'ordner';
      daten.quelle = 'zip';
      daten.zip = zipErkannt.kennung;
      daten.ordner = '';
    }
    if (github) {
      const gefunden = await githubPruefen(true);
      if (!gefunden) {
        meldung.textContent = $('e-github').value.trim()
          ? 'Bitte zuerst einen Link zu einem öffentlichen GitHub-Repository einfügen, das sich prüfen lässt.'
          : 'Bitte den Link zum GitHub-Repository einfügen.';
        meldung.classList.remove('versteckt');
        return;
      }
      if (!gefunden.art) {
        meldung.textContent = 'Bitte oben auswählen, ob es eine HTML-App oder ein Server ist.';
        meldung.classList.remove('versteckt');
        return;
      }
      // Felder, die erst nach dem Prüfen sichtbar wurden, noch einmal nachsehen lassen
      if (!eigeneFormular.reportValidity()) return;
      Object.assign(daten, Object.fromEntries(new FormData(eigeneFormular).entries()));
      daten.art = gefunden.art;
      daten.repo = gefunden.repo;
      daten.quelle = gefunden.art === 'server' && gefunden.quelle === 'release' ? 'release' : '';
      daten.installieren = true;
    }
    const knopfSpeichern = $('e-speichern');
    knopfSpeichern.disabled = true;
    try {
      await api('/api/eigene-apps', daten);
      $('eigene-dialog').close();
      toast(daten.id ? 'Gespeichert.'
        : github ? 'App hinzugefügt. Die Zentrale lädt sie jetzt herunter, den Fortschritt zeigt ihre Karte unten in der Liste.'
          : zip ? 'App hinzugefügt und entpackt. Sie steht unten in der Liste.'
            : 'App hinzugefügt. Sie steht unten in der Liste.');
      if (zip) { zipErkannt = null; $('e-zip').value = ''; }
      laden();
    } catch (fehler) {
      meldung.textContent = fehler.message;
      meldung.classList.remove('versteckt');
    } finally {
      knopfSpeichern.disabled = false;
    }
  });

  // ---------- Zentrale ----------

  const zentraleFormular = $('zentrale-formular');
  $('zentrale-knopf').addEventListener('click', () => {
    zentraleFormular.reset();
    zentraleFormular.elements.name.value = stand.zentrale.name;
    zentraleFormular.elements.untertitel.value = stand.zentrale.untertitel;
    zentraleFormular.elements.verwaltung_im_netz.checked = stand.zentrale.verwaltung_im_netz;
    zentraleFormular.elements.feste_adresse.value = stand.zentrale.feste_adresse || '';
    const erkannt = stand.zentrale.erkannte_adressen || [];
    $('z-erkannt').textContent = erkannt.length
      ? `Leer lassen = automatisch. Erkannt: ${erkannt.join(', ')}`
      : 'Leer lassen = automatisch. Gerade wurde keine Adresse im Schulnetz erkannt.';
    for (const r of zentraleFormular.elements.thema) r.checked = r.value === stand.zentrale.thema;
    zentraleFormular.elements.modus.value = stand.zentrale.modus;
    $('zentrale-meldung').classList.add('versteckt');
    $('zentrale-dialog').showModal();
  });
  zentraleFormular.addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = zentraleFormular.elements;
    try {
      await api('/api/zentrale', {
        name: f.name.value, untertitel: f.untertitel.value,
        verwaltung_im_netz: f.verwaltung_im_netz.checked, feste_adresse: f.feste_adresse.value,
        thema: f.thema.value, modus: f.modus.value,
      });
      stand.zentrale.thema = f.thema.value;
      stand.zentrale.modus = f.modus.value;
      $('zentrale-dialog').close();
      toast('Gespeichert.');
      laden();
    } catch (fehler) {
      $('zentrale-meldung').textContent = fehler.message;
      $('zentrale-meldung').classList.remove('versteckt');
    }
  });

  // ---------- Unterrichtsprofile ----------

  function profileZeichnen() {
    // Mit Klassen gelten Profile je Klasse (in der Karte der Klasse), nicht für die ganze Startseite
    $('profile-leiste').classList.toggle('versteckt', !!stand.gibt_klassen);
    const profile = stand.profile || { liste: [] };
    const knoepfe = $('profile-knoepfe');
    const fokus = document.activeElement && knoepfe.contains(document.activeElement) ? document.activeElement.dataset.fokus : null;
    const alle = el('button', {
      type: 'button', klasse: 'profil' + (profile.alle_sichtbar ? ' aktiv' : ''), 'aria-pressed': String(profile.alle_sichtbar),
      'data-fokus': 'alle', text: 'Alle zeigen', title: 'Alle Apps für die Klasse einblenden',
      onclick: async () => {
        try { await api('/api/alle-zeigen', {}); toast('Die Klasse sieht jetzt alle Apps.'); } catch (e) { toast(e.message); }
        laden();
      },
    });
    const liste = profile.liste.map((p) => el('span', { klasse: 'profil-paar' + (p.aktiv ? ' aktiv' : '') },
      el('button', {
        type: 'button', klasse: 'profil' + (p.aktiv ? ' aktiv' : ''), 'aria-pressed': String(p.aktiv), 'data-fokus': `p-${p.id}`,
        title: `${p.apps.length} App${p.apps.length === 1 ? '' : 's'}: ${p.apps.map((id) => (stand.apps.find((a) => a.id === id) || {}).name).filter(Boolean).join(', ') || 'keine'}`
          + (p.starten ? '. Startet gestoppte Apps mit.' : ''),
        onclick: () => profilAnwenden(p), text: p.name,
      }),
      el('button', { type: 'button', klasse: 'profil-bearbeiten', 'aria-label': `Profil „${p.name}“ bearbeiten`, title: 'Bearbeiten',
        'data-fokus': `b-${p.id}`, onclick: () => oeffneProfil(p), text: '✏️' })));
    const neu = el('button', { type: 'button', klasse: 'profil neu', 'data-fokus': 'neu', onclick: () => oeffneProfil(null),
      text: '＋ Auswahl als Profil speichern', title: 'Die gerade sichtbaren Apps als neues Profil speichern' });
    knoepfe.replaceChildren(alle, ...liste, neu);
    if (fokus) knoepfe.querySelector(`[data-fokus="${CSS.escape(fokus)}"]`)?.focus();
  }

  async function profilAnwenden(profil) {
    try {
      const antwort = await api(`/api/profile/${profil.id}/anwenden`, {});
      let text = `Profil „${antwort.name}“: Die Klasse sieht jetzt ${profil.apps.length === 1 ? 'eine App' : `${profil.apps.length} Apps`}.`;
      if (antwort.gestartet.length) text += ` Gestartet: ${antwort.gestartet.join(', ')}.`;
      if (antwort.fehler.length) text += ` Nicht gestartet: ${antwort.fehler.join('; ')}`;
      toast(text);
    } catch (e) { toast(e.message); }
    laden();
  }

  const profilFormular = $('profil-formular');
  function oeffneProfil(profil, vorauswahl) {
    profilFormular.reset();
    profilFormular.elements.id.value = profil ? profil.id : '';
    profilFormular.elements.name.value = profil ? profil.name : '';
    profilFormular.elements.starten.checked = profil ? profil.starten : false;
    $('profil-titel').textContent = profil ? `Profil „${profil.name}“` : 'Neues Unterrichtsprofil';
    const gewaehlt = new Set(profil ? profil.apps : vorauswahl || stand.apps.filter((a) => a.sichtbar).map((a) => a.id));
    // Mit Klassen nur die Apps, die die Zentrale überhaupt anbietet
    const waehlbar = stand.gibt_klassen ? stand.apps.filter((a) => a.sichtbar) : stand.apps;
    $('profil-apps').replaceChildren(...waehlbar.map((a) => el('label', { klasse: 'schalter' },
      el('input', { type: 'checkbox', 'data-app': a.id, checked: gewaehlt.has(a.id) }),
      el('span', { klasse: 'text' }, el('span', { text: `${a.symbol} ${a.name}` }),
        a.installiert ? null : el('span', { klasse: 'klein', text: 'nicht installiert' })))));
    $('profil-entfernen').classList.toggle('versteckt', !profil);
    $('profil-meldung').classList.add('versteckt');
    $('profil-dialog').showModal();
  }

  profilFormular.addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = profilFormular.elements;
    const apps = [...$('profil-apps').querySelectorAll('[data-app]:checked')].map((h) => h.dataset.app);
    try {
      await api('/api/profile', { id: f.id.value || undefined, name: f.name.value, apps, starten: f.starten.checked });
      $('profil-dialog').close();
      toast(f.id.value ? 'Profil gespeichert.' : `Profil „${f.name.value.trim()}“ angelegt. Ein Klick darauf zeigt der Klasse diese Apps.`);
      laden();
    } catch (fehler) {
      $('profil-meldung').textContent = fehler.message;
      $('profil-meldung').classList.remove('versteckt');
    }
  });

  $('profil-entfernen').addEventListener('click', async () => {
    const id = profilFormular.elements.id.value;
    if (!id || !confirm(`Das Profil „${profilFormular.elements.name.value}“ löschen? Die Apps bleiben, wie sie sind.`)) return;
    try { await api(`/api/profile/${id}/entfernen`, {}); $('profil-dialog').close(); toast('Profil gelöscht.'); } catch (e) { toast(e.message); }
    laden();
  });

  // ---------- Zustand des Pi ----------

  function dauer(sekunden) {
    const tage = Math.floor(sekunden / 86400);
    const stunden = Math.floor((sekunden % 86400) / 3600);
    const minuten = Math.floor((sekunden % 3600) / 60);
    if (tage) return `${tage} ${tage === 1 ? 'Tag' : 'Tagen'}${stunden ? `, ${stunden} Std.` : ''}`;
    if (stunden) return `${stunden} Std.${minuten ? ` ${minuten} Min.` : ''}`;
    return `${minuten} Min.`;
  }

  function gb(bytes) {
    const wert = bytes / 1024 ** 3;
    return `${wert < 10 ? wert.toFixed(1).replace('.', ',') : Math.round(wert)} GB`;
  }

  const STUFE_HINWEIS = { warn: ' (Achtung)', fehler: ' (Problem)' };

  async function zustandLaden() {
    let daten;
    try { daten = await api('/api/zustand'); } catch (e) { return; }
    const w = daten.werte || {};
    const g = daten.geraet || 'Rechner';
    const eintraege = [];
    const eintrag = (symbol, beschriftung, wert, stufe, titel) => eintraege.push(el('span', {
      klasse: `messwert ${stufe || ''}`, title: (titel || '') + (STUFE_HINWEIS[stufe] || ''),
    }, el('span', { 'aria-hidden': 'true', text: symbol }), el('span', { klasse: 'leise', text: beschriftung }), el('strong', { text: wert })));
    if (w.temperatur) eintrag('🌡', 'Temperatur', `${String(w.temperatur.wert).replace('.', ',')} °C`, w.temperatur.stufe,
      w.temperatur.stufe ? `Ab 70 °C wird der ${g} langsamer. Für Luft sorgen oder ein Gehäuse mit Lüfter nehmen.` : 'CPU-Temperatur');
    if (w.auslastung) eintrag('⚙', 'Auslastung', `${w.auslastung.wert} %`, w.auslastung.stufe, 'Wie viel der Prozessor gerade arbeitet');
    if (w.speicher) eintrag('▦', 'Arbeitsspeicher frei', `${gb(w.speicher.frei)} von ${gb(w.speicher.gesamt)}`, w.speicher.stufe);
    if (w.platte) eintrag('💾', g === 'Pi' ? 'SD-Karte frei' : 'Speicherplatz frei', `${gb(w.platte.frei)} von ${gb(w.platte.gesamt)}`, w.platte.stufe,
      w.platte.stufe ? 'Wenig Platz frei. Alte Sicherungen oder Protokolle löschen.' : 'Freier Platz dort, wo die Zentrale liegt');
    if (w.laufzeit) eintrag('⏱', `${g} läuft seit`, dauer(w.laufzeit.sekunden), '', `Die Zentrale läuft seit ${dauer(daten.zentrale_seit)}.`);
    if (w.strom) eintrag('⚡', 'Strom', w.strom.stufe ? w.strom.text : 'in Ordnung', w.strom.stufe,
      w.strom.stufe ? 'Das Netzteil liefert zu wenig Strom. Für den Pi 4 das offizielle Netzteil mit 5,1 V / 3 A nehmen.' : w.strom.text);
    $('geraet-titel').textContent = g === 'Pi' ? 'Raspberry Pi' : 'Dieser Rechner';
    $('zustand-leiste').replaceChildren(...eintraege);
  }

  // ---------- Sicherung ----------

  function groesse(bytes) {
    if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
    if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1).replace('.', ',')} MB`;
    return `${(bytes / 1024 ** 3).toFixed(2).replace('.', ',')} GB`;
  }

  function sicherungMeldung(text, art) {
    const m = $('sicherung-meldung');
    m.textContent = text || '';
    m.className = `meldung ${art || ''}${text ? '' : ' versteckt'}`;
  }

  function auswahlZeile(teil, name, zusatz, extra) {
    return el('label', { klasse: 'schalter' + (extra && extra.aus ? ' aus' : '') + (extra && extra.unter ? ' unter' : '') },
      el('input', { type: 'checkbox', 'data-teil': teil, checked: !(extra && extra.aus), disabled: extra && extra.aus }),
      el('span', { klasse: 'text' }, el('span', { text: name }),
        zusatz ? el('span', { klasse: 'klein' + (extra && extra.problem ? ' problem' : ''), text: zusatz }) : null));
  }

  async function oeffneSicherung() {
    sicherungMeldung('');
    $('sicherung-datei').value = '';
    $('wiederherstellen-bereich').classList.add('versteckt');
    $('sicherung-teile').textContent = '…';
    $('sicherung-dialog').showModal();
    let daten;
    try { daten = await api('/api/sicherung/teile'); } catch (e) { sicherungMeldung(e.message, 'fehler'); return; }
    const liste = $('sicherung-teile');
    liste.replaceChildren();
    for (const teil of daten.teile) {
      liste.append(auswahlZeile(teil.id, `${teil.symbol} ${teil.name}`, `${teil.beschreibung} · ${groesse(teil.groesse)}`));
      if (teil.gross) {
        const zeile = auswahlZeile(teil.id, teil.gross.titel, groesse(teil.gross.groesse), { unter: true });
        const haken = zeile.querySelector('input');
        haken.removeAttribute('data-teil');
        haken.dataset.gross = teil.id;
        haken.checked = false;
        liste.append(zeile);
      }
    }
  }
  // Ohne die App auch nicht ihren großen Ordner
  $('sicherung-teile').addEventListener('change', (e) => {
    const teil = e.target.dataset.teil;
    const gross = teil && $('sicherung-teile').querySelector(`[data-gross="${CSS.escape(teil)}"]`);
    if (gross) { gross.disabled = !e.target.checked; if (!e.target.checked) gross.checked = false; }
  });

  $('sicherung-laden').addEventListener('click', () => {
    const liste = $('sicherung-teile');
    const teile = [...liste.querySelectorAll('[data-teil]:checked')].map((h) => h.dataset.teil);
    const gross = [...liste.querySelectorAll('[data-gross]:checked')].map((h) => h.dataset.gross);
    if (!teile.length) { sicherungMeldung('Bitte mindestens einen Teil anhaken.', 'warn'); return; }
    const url = `/api/sicherung/herunterladen?teile=${encodeURIComponent(teile.join(','))}`
      + (gross.length ? `&gross=${encodeURIComponent(gross.join(','))}` : '');
    // Über einen Link, damit der Browser die Datei selbst speichert (auch große Sicherungen)
    const link = el('a', { href: url, download: '' });
    document.body.append(link);
    link.click();
    link.remove();
    sicherungMeldung(gross.length ? 'Die Sicherung wird erstellt. Mit PDFs kann das etwas dauern …'
      : 'Die Sicherung wird erstellt und gleich heruntergeladen.', 'info');
  });

  let hochgeladen = null;
  $('sicherung-datei').addEventListener('change', async () => {
    const datei = $('sicherung-datei').files[0];
    $('wiederherstellen-bereich').classList.add('versteckt');
    if (!datei) return;
    sicherungMeldung(`Lade „${datei.name}“ hoch …`, 'info');
    try {
      const antwort = await fetch('/api/sicherung/hochladen', {
        method: 'POST', headers: { 'Content-Type': 'application/zip', 'X-Zentrale': '1' }, body: datei,
      });
      const inhalt = await antwort.json().catch(() => ({}));
      if (!antwort.ok) throw new Error(inhalt.fehler || 'Das Hochladen hat nicht geklappt.');
      hochgeladen = inhalt;
    } catch (e) { sicherungMeldung(e.message, 'fehler'); return; }
    sicherungMeldung('');
    const erstellt = hochgeladen.erstellt ? new Date(hochgeladen.erstellt) : null;
    $('wiederherstellen-info').textContent = 'Sicherung'
      + (erstellt ? ` vom ${erstellt.toLocaleDateString('de-DE')} um ${erstellt.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })} Uhr` : '')
      + (hochgeladen.rechner ? ` von „${hochgeladen.rechner}“` : '') + ` · ${groesse(hochgeladen.groesse)}`;
    const liste = $('wiederherstellen-teile');
    liste.replaceChildren(...hochgeladen.teile.map((t) => {
      const teile = [];
      if (t.problem) teile.push(t.problem);
      else {
        teile.push(t.id === 'zentrale' ? 'Einstellungen der Zentrale' : `${t.dateien} Datei${t.dateien === 1 ? '' : 'en'}${t.gross ? ' (mit PDFs)' : ''}`);
        if (t.laeuft) teile.push('läuft gerade, wird kurz gestoppt');
      }
      return auswahlZeile(t.id, `${t.symbol} ${t.name}`, teile.join(' · '), { aus: Boolean(t.problem), problem: Boolean(t.problem) });
    }));
    $('wiederherstellen-bereich').classList.remove('versteckt');
  });

  $('wiederherstellen-knopf').addEventListener('click', async () => {
    const knopf = $('wiederherstellen-knopf');
    const haken = [...$('wiederherstellen-teile').querySelectorAll('[data-teil]:checked')];
    if (!haken.length) { sicherungMeldung('Bitte mindestens einen Teil anhaken.', 'warn'); return; }
    const namen = haken.map((h) => hochgeladen.teile.find((t) => t.id === h.dataset.teil).name);
    if (!confirm(`Wirklich wiederherstellen?\n\n${namen.map((n) => `• ${n}`).join('\n')}\n\n`
      + 'Der jetzige Stand dieser Teile wird ersetzt. Eine Sicherung davon legt die Zentrale vorher automatisch an.')) return;
    knopf.disabled = true;
    sicherungMeldung('Stelle wieder her …', 'info');
    try {
      const ergebnis = await api('/api/sicherung/wiederherstellen', { kennung: hochgeladen.kennung, teile: haken.map((h) => h.dataset.teil) });
      sicherungMeldung(`Wiederhergestellt: ${ergebnis.teile.join(', ')}.`
        + (ergebnis.vorher ? ` Der vorherige Stand liegt im Ordner „sicherungen“ als ${ergebnis.vorher}.` : ''), 'gut');
      $('wiederherstellen-bereich').classList.add('versteckt');
      $('sicherung-datei').value = '';
      letzterText = '';
      laden();
    } catch (e) { sicherungMeldung(e.message, 'fehler'); }
    knopf.disabled = false;
  });

  // ---------- Leiste ----------

  // Vorschau: Thema und Helligkeit gleich zeigen, beim Schließen ohne Speichern zurück
  zentraleFormular.addEventListener('change', (e) => {
    if (e.target.name === 'thema' || e.target.name === 'modus') {
      window.ZentraleThema.setzen(zentraleFormular.elements.thema.value, zentraleFormular.elements.modus.value);
    }
  });
  $('zentrale-dialog').addEventListener('close', () => {
    window.ZentraleThema.merken(stand.zentrale.thema, stand.zentrale.modus);
  });

  $('neu-knopf').addEventListener('click', () => oeffneEigene(null));
  // Adresse kopieren. Ohne HTTPS (z. B. http://192.168…) gibt es navigator.clipboard nicht, dann der alte Weg.
  $('adresse-kopieren').addEventListener('click', async () => {
    const text = $('adresse').textContent;
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {
      const feld = el('textarea', { readonly: true, style: 'position:fixed;opacity:0' });
      feld.value = text;
      document.body.append(feld);
      feld.select();
      try { ok = document.execCommand('copy'); } catch (e2) { ok = false; }
      feld.remove();
    }
    toast(ok ? 'Adresse kopiert.' : 'Kopieren ging nicht. Bitte die Adresse markieren und kopieren.');
  });
  $('sicherung-knopf').addEventListener('click', oeffneSicherung);
  $('alle-stoppen-knopf').addEventListener('click', alleStoppen);
  $('beenden-knopf').addEventListener('click', zentraleBeenden);
  $('neustart-knopf').addEventListener('click', () => systemAusschalten('neustarten'));
  $('systemupdate-knopf').addEventListener('click', oeffneSystemupdate);
  $('wlan-knopf').addEventListener('click', oeffneWlan);
  $('wlan-suchen').addEventListener('click', () => { wlanGesehen = wlanStand.lauf && wlanStand.lauf.ende; wlanLaden(true); });
  $('wlan-versteckt').addEventListener('click', () => wlanFormular({ versteckt: true, art: 'passwort' }));
  $('wlan-abbrechen').addEventListener('click', () => wlanFormular(null));
  $('wlan-zeigen').addEventListener('change', (e) => { $('wlan-passwort').type = e.target.checked ? 'text' : 'password'; });
  $('wlan-formular').addEventListener('submit', wlanAbsenden);
  $('wlan-dialog').addEventListener('close', () => { clearTimeout(wlanTakt); wlanFormular(null); });
  $('systemupdate-pruefen').addEventListener('click', () => systemupdateStarten('pruefen'));
  $('systemupdate-installieren').addEventListener('click', () => systemupdateStarten('installieren'));
  $('systemupdate-neustart').addEventListener('click', () => { $('systemupdate-dialog').close(); systemAusschalten('neustarten'); });
  $('herunterfahren-knopf').addEventListener('click', () => systemAusschalten('herunterfahren'));
  $('uebernommen-stoppen').addEventListener('click', alleStoppen);
  $('uebernommen-ok').addEventListener('click', async () => {
    try { await api('/api/uebernommen-ok', {}); } catch (e) { toast(e.message); }
    laden();
  });
  $('selbst-knopf').addEventListener('click', zentraleAktualisieren);
  $('updates-knopf').addEventListener('click', async () => {
    try {
      const antwort = await api('/api/versionen', {});
      pruefungStart = antwort.pruefung.start;
      alleAktualisieren = null;
      clearTimeout(ausblendenZeit);
      ausblendenZeit = null;
    } catch (e) { toast(e.message); return; }
    await laden();
    zeichnen();
    // Solange GitHub gefragt wird, öfter nachsehen als sonst
    const nachsehen = async () => {
      await laden();
      if (stand.pruefung && stand.pruefung.laeuft) setTimeout(nachsehen, 700);
    };
    setTimeout(nachsehen, 700);
  });
  $('alle-aktualisieren-knopf').addEventListener('click', alleAppsAktualisieren);
  $('updates-schliessen').addEventListener('click', () => {
    pruefungStart = null;
    alleAktualisieren = null;
    zeichnen();
  });
  $('abmelden-knopf').addEventListener('click', async () => {
    try { await api('/api/abmelden', {}); } catch (e) { /* egal */ }
    location.reload();
  });
  // Menüs schließen: nach einem Klick im Menü, bei Klick daneben und mit Esc
  for (const knopf of document.querySelectorAll('#mehr-menue .menue-liste button')) {
    knopf.addEventListener('click', () => { $('mehr-menue').open = false; });
  }
  const menueSchliessen = (ausser) => {
    for (const m of document.querySelectorAll('details.menue[open]')) if (!m.contains(ausser)) m.open = false;
  };
  document.addEventListener('click', (e) => menueSchliessen(e.target));
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    const offen = document.querySelector('details.menue[open]');
    if (offen) { offen.open = false; offen.querySelector('summary').focus(); }
  });
  for (const knopf of document.querySelectorAll('[data-schliessen]')) {
    knopf.addEventListener('click', () => knopf.closest('dialog').close());
  }

  // ---------- Klassen ----------

  let offeneKlasse = null; // Menü „⋯“ einer Klasse, das offen bleibt
  const klassenAdresse = (k) => {
    const basis = stand.zentrale.adresse || location.origin + '/';
    return `${basis}?klasse=${k.code}`;
  };

  async function klassenAktion(k, pfad, daten, meldung) {
    try {
      const antwort = await api(`/api/klassen/${k.id}/${pfad}`, daten || {});
      if (meldung) toast(typeof meldung === 'function' ? meldung(antwort) : meldung);
      letzterText = '';
      laden();
      return antwort;
    } catch (e) { toast(e.message); return null; }
  }

  async function klassenProfil(k, profil) {
    try {
      const pfad = profil ? `/api/profile/${profil.id}/anwenden` : '/api/alle-zeigen';
      const antwort = await api(pfad, { klasse: k.id });
      let text = profil ? `${k.name}: Profil „${profil.name}“.` : `${k.name} sieht jetzt alle freigegebenen Apps.`;
      if (antwort.gestartet && antwort.gestartet.length) text += ` Gestartet: ${antwort.gestartet.join(', ')}.`;
      if (antwort.fehler && antwort.fehler.length) text += ` Nicht gestartet: ${antwort.fehler.join('; ')}`;
      toast(text);
    } catch (e) { toast(e.message); }
    letzterText = '';
    laden();
  }

  function klasseKarte(k) {
    const profile = (stand.profile || { liste: [] }).liste;
    const angeboten = stand.apps.filter((a) => a.sichtbar);
    const wer = [`Hauptlehrkraft: ${k.haupt.name}`];
    if (k.zugriff.length) wer.push(`Mit Zugriff: ${k.zugriff.map((p) => p.name).join(', ')}`);
    const kinder = k.kinder || [];
    if (kinder.length) {
      const an = kinder.filter((x) => x.angemeldet).length;
      wer.push(`${kinder.length} ${kinder.length === 1 ? 'Kind' : 'Kinder'}${an ? `, ${an} angemeldet` : ''}`);
    }

    const menue = [];
    const eintrag = (text, aktion, klasse) => el('button', {
      type: 'button', text, klasse: klasse || '',
      onclick: (e) => { e.target.closest('details').open = false; offeneKlasse = null; aktion(); },
    });
    menue.push(eintrag('✏️ Umbenennen', () => {
      const name = prompt('Neuer Name der Klasse:', k.name);
      if (name && name.trim() !== k.name) klassenAktion(k, 'umbenennen', { name }, 'Umbenannt.');
    }));
    menue.push(eintrag('🎲 Neuer Klassencode', () => {
      if (confirm(`Neuen Code für „${k.name}“ würfeln? Der alte Code ${k.code} gilt dann nicht mehr, auch nicht auf Geräten, die ihn sich gemerkt haben.`)) {
        klassenAktion(k, 'code', {}, (a) => `Neuer Code: ${a.code}`);
      }
    }));
    menue.push(eintrag('🧒 Kinder und Anmeldekarten …', () => oeffneKinder(k)));
    menue.push(eintrag('＋ Auswahl als Profil speichern', () => oeffneProfil(null, k.apps)));
    if (!k.demo) menue.push(eintrag('💾 Klasse sichern', async () => {
      toast(`Sichere „${k.name}“ …`);
      try { toast(`Gesichert: ${await klassenHerunterladen([k.id])}`); } catch (e) { toast(e.message); }
    }));
    if (k.darf_verwalten) {
      menue.push(eintrag('👥 Lehrkräfte …', () => oeffneKlassenLehrkraefte(k)));
      menue.push(el('hr'));
      menue.push(eintrag('Klasse löschen …', () => oeffneKlasseLoeschen(k), 'gefahr'));
    }

    const profilKnoepfe = el('div', { klasse: 'profile-knoepfe' },
      el('button', { type: 'button', klasse: 'profil' + (k.profil_aktiv === 'alle' ? ' aktiv' : ''), text: 'Alle zeigen',
        title: 'Alle freigegebenen Apps für diese Klasse einblenden', onclick: () => klassenProfil(k, null) }),
      ...profile.map((p) => el('span', { klasse: 'profil-paar' + (k.profil_aktiv === p.id ? ' aktiv' : '') },
        el('button', { type: 'button', klasse: 'profil' + (k.profil_aktiv === p.id ? ' aktiv' : ''), text: p.name,
          'aria-pressed': String(k.profil_aktiv === p.id), onclick: () => klassenProfil(k, p) }),
        el('button', { type: 'button', klasse: 'profil-bearbeiten', title: 'Profil bearbeiten', 'aria-label': `Profil „${p.name}“ bearbeiten`,
          text: '✏️', onclick: () => oeffneProfil(p) }))));

    const apps = el('div', { klasse: 'klasse-apps', role: 'group', 'aria-label': `Apps für ${k.name}` },
      ...angeboten.map((a) => el('label', { klasse: 'schalter' },
        el('input', { type: 'checkbox', checked: k.apps.includes(a.id), onchange: (e) => {
          const neu = e.target.checked ? [...k.apps, a.id] : k.apps.filter((x) => x !== a.id);
          klassenAktion(k, 'apps', { apps: neu });
        } }), `${a.symbol} ${a.name}`)));
    if (!angeboten.length) apps.append(el('span', { klasse: 'leise', text: 'Der Admin hat noch keine App freigegeben.' }));

    return el('article', { klasse: 'klasse-karte' + (k.demo ? ' demo' : ''), 'aria-label': k.name },
      el('div', { klasse: 'klasse-kopf' },
        el('h3', { text: k.name }),
        k.demo ? el('span', { klasse: 'pille warn ohne-punkt', text: '🧪 Test-Modus' }) : null,
        el('span', { klasse: 'klassencode', title: 'Klassencode für die Startseite', text: k.code }),
        el('div', { klasse: 'knoepfe' },
          el('button', { type: 'button', klasse: 'klein', text: '▦ QR-Code', onclick: () => oeffneKlassenQr(k) }),
          el('details', { klasse: 'menue', open: offeneKlasse === k.id,
            ontoggle: (e) => { if (e.target.open) offeneKlasse = k.id; else if (offeneKlasse === k.id) offeneKlasse = null; } },
          el('summary', { klasse: 'knopf klein', 'aria-label': `Weitere Funktionen für ${k.name}`, text: '⋯ Mehr' }),
          el('div', { klasse: 'menue-liste' }, ...menue)))),
      el('div', { klasse: 'klasse-wer leise', text: wer.join(' · ') }),
      k.demo && istAdmin() ? demoLeiste(k) : null,
      profilKnoepfe, apps);
  }

  // ---------- Test-Modus mit Demo-Klasse ----------

  async function demoAktion(aktion, meldung) {
    try { await api(`/api/demo/${aktion}`, {}); toast(meldung); } catch (e) { toast(e.message); }
    letzterText = '';
    laden();
  }

  async function demoAlsKind(kind) {
    // Den Tab gleich beim Klick öffnen, sonst hält ihn der Browser für ein Werbefenster
    const tab = window.open('', '_blank');
    if (!tab) { toast('Der Browser hat den neuen Tab blockiert. Bitte Pop-ups für diese Seite erlauben.'); return; }
    try {
      const antwort = await api('/api/demo/kind', { kind: kind.id });
      tab.location.replace(`/?klasse=${encodeURIComponent(antwort.klasse)}`);
    } catch (e) { tab.close(); toast(e.message); }
    letzterText = '';
    laden();
  }

  async function demoSicht(aktion) {
    try { await api(`/api/demo/${aktion}`, {}); location.reload(); } catch (e) { toast(e.message); }
  }

  function demoLeiste(k) {
    const knopf = (text, onclick, title) => el('button', { type: 'button', klasse: 'klein', text, onclick, title });
    return el('div', { klasse: 'demo-leiste' },
      el('div', { klasse: 'demo-zeile', role: 'group', 'aria-label': 'Als Kind ansehen' },
        el('span', { klasse: 'leise', text: 'Als Kind ansehen:' }),
        ...(k.kinder || []).map((kind) => knopf(kind.name, () => demoAlsKind(kind), `Startseite in einem neuen Tab als ${kind.name} öffnen`))),
      el('div', { klasse: 'demo-zeile' },
        knopf(`Als Lehrkraft ${k.haupt.name} ansehen`, () => demoSicht('lehrkraft'), 'Verwaltung und Apps so sehen wie eine Lehrkraft'),
        knopf('↻ Zurücksetzen', () => {
          if (confirm('Demo-Klasse zurücksetzen? Die Arbeiten der Demo-Kinder in den Apps werden gelöscht, die Kinder bekommen neue Codes. Der Klassencode bleibt.')) {
            demoAktion('zuruecksetzen', 'Die Demo-Klasse ist wieder wie neu.');
          }
        })));
  }

  $('demo-zurueck').addEventListener('click', () => demoSicht('zurueck'));
  $('demo-knopf').addEventListener('click', () => {
    if (!stand.demo) {
      demoAktion('einschalten', 'Test-Modus an: Die Demo-Klasse steht bei den Klassen.');
    } else if (confirm('Test-Modus ausschalten? Die Demo-Klasse und die Arbeiten ihrer Kinder in den Apps werden gelöscht. Echte Klassen bleiben unberührt.')) {
      demoAktion('ausschalten', 'Test-Modus aus. Die Demo-Klasse ist gelöscht.');
    }
  });

  function klassenZeichnen() {
    const klassen = stand.klassen || [];
    const echte = klassen.some((k) => !k.demo) || (stand.ich && stand.ich.demo);
    const liste = $('klassen-liste');
    const fokus = document.activeElement && liste.contains(document.activeElement)
      ? document.activeElement.closest('article')?.getAttribute('aria-label') : null;
    liste.replaceChildren(...klassen.map(klasseKarte));
    if (fokus) liste.querySelector(`article[aria-label="${CSS.escape(fokus)}"] button`)?.focus();
    if ($('kinder-dialog').open) kinderZeichnen();
    $('klassen-hinweis').textContent = echte
      ? 'Die Schülerinnen und Schüler tippen auf der Startseite den Klassencode ein und sehen dann die Apps ihrer Klasse.'
      : stand.gibt_klassen
        ? 'Du hast noch keine eigene Klasse. Ohne Klassencode sehen Schülerinnen und Schüler keine Apps.'
        : 'Noch keine Klassen: Die Startseite zeigt allen dieselben Apps. Mit der ersten Klasse fragt sie nach dem Klassencode.';
  }

  $('klasse-neu-knopf').addEventListener('click', async () => {
    const name = prompt('Name der neuen Klasse, z. B. „7b Informatik“:');
    if (!name || !name.trim()) return;
    if (!stand.gibt_klassen && !confirm('Mit der ersten Klasse fragt die Startseite für Schüler nach einem Klassencode. Ohne Code sehen sie dann keine Apps mehr. Weiter?')) return;
    try {
      const antwort = await api('/api/klassen', { name });
      toast(`Klasse „${name.trim()}“ angelegt. Klassencode: ${antwort.code}`);
    } catch (e) { toast(e.message); }
    letzterText = '';
    laden();
  });

  function oeffneKlassenQr(k) {
    const ziel = klassenAdresse(k);
    $('klasse-qr-titel').textContent = k.name;
    $('klasse-qr-bild').innerHTML = NWQR.svg(ziel, 360);
    const adresse = (stand.zentrale.adresse || location.origin + '/').replace(/\/$/, '');
    $('klasse-qr-adresse').textContent = adresse;
    $('klasse-qr-adresse').style.setProperty('--zeichen', adresse.length);
    $('klasse-qr-code').textContent = k.code;
    $('klasse-qr-dialog').showModal();
  }

  // ---------- Kinder einer Klasse und Anmeldekarten ----------

  let kinderKlasseId = null;
  const kinderKlasse = () => (stand.klassen || []).find((k) => k.id === kinderKlasseId);

  function oeffneKinder(k) {
    kinderKlasseId = k.id;
    $('kinder-namen').value = '';
    $('kinder-meldung').classList.add('versteckt');
    $('kinder-import-hinweis').classList.add('versteckt');
    kinderZeichnen();
    $('kinder-dialog').showModal();
  }

  function kinderZeichnen() {
    const k = kinderKlasse();
    if (!k) { $('kinder-dialog').close(); return; }
    const kinder = k.kinder || [];
    $('kinder-titel').textContent = `Kinder: ${k.name}`;
    $('kinder-leer').classList.toggle('versteckt', kinder.length > 0);
    $('kinder-abmelden').classList.toggle('versteckt', !kinder.some((x) => x.angemeldet));
    $('kinder-alle-codes').classList.toggle('versteckt', !kinder.length);
    $('kinder-liste').replaceChildren(...kinder.map((kind) => el('div', { klasse: 'kind-zeile' },
      el('strong', { text: kind.name }),
      el('span', { klasse: 'leise', text: kind.angemeldet ? '' : kind.zuletzt ? `zuletzt ${zeitpunkt(kind.zuletzt)}` : 'noch nie angemeldet' },
        kind.angemeldet ? el('span', { klasse: 'punkt-an', text: '● angemeldet' }) : null),
      el('div', { klasse: 'knoepfe' },
        el('button', { type: 'button', klasse: 'klein', text: 'Neue Karte', title: 'Neuen Code würfeln, die alte Karte gilt dann nicht mehr',
          onclick: () => kinderKarten(`/api/klassen/${k.id}/kinder/${kind.id}/code`, k) }),
        el('button', { type: 'button', klasse: 'klein', text: 'Umbenennen', onclick: async () => {
          const name = prompt('Neuer Name:', kind.name);
          if (!name || name.trim() === kind.name) return;
          try { await api(`/api/klassen/${k.id}/kinder/${kind.id}/umbenennen`, { name }); } catch (e) { toast(e.message); }
          letzterText = ''; laden();
        } }),
        el('button', { type: 'button', klasse: 'klein gefahr', text: 'Entfernen', onclick: async () => {
          if (!confirm(`${kind.name} aus der Klasse entfernen? Die Anmeldekarte gilt dann nicht mehr.`)) return;
          try { await api(`/api/klassen/${k.id}/kinder/${kind.id}/entfernen`, {}); } catch (e) { toast(e.message); }
          letzterText = ''; laden();
        } })))));
  }

  async function kinderKarten(pfad, k, daten) {
    try {
      const antwort = await api(pfad, daten || {});
      letzterText = ''; laden();
      zeigeKarten(k, antwort.karten);
      return true;
    } catch (e) {
      $('kinder-meldung').textContent = e.message;
      $('kinder-meldung').classList.remove('versteckt');
      return false;
    }
  }

  $('kinder-formular').addEventListener('submit', async (e) => {
    e.preventDefault();
    $('kinder-meldung').classList.add('versteckt');
    const k = kinderKlasse();
    if (k && await kinderKarten(`/api/klassen/${k.id}/kinder`, k, { namen: $('kinder-namen').value })) {
      $('kinder-namen').value = '';
      $('kinder-import-hinweis').classList.add('versteckt');
    }
  });
  // Namen aus einer Datei: landen erst im Textfeld, die Lehrkraft prüft und drückt „Hinzufügen“
  $('kinder-datei-knopf').addEventListener('click', () => $('kinder-datei').click());
  $('kinder-datei').addEventListener('change', async (e) => {
    const datei = e.target.files[0];
    e.target.value = '';
    if (!datei) return;
    const hinweis = $('kinder-import-hinweis');
    if (datei.size > 200000) {
      hinweis.textContent = 'Die Datei ist zu groß für eine Namensliste.';
      hinweis.classList.remove('versteckt');
      return;
    }
    const k = kinderKlasse();
    const schon = [...(k ? (k.kinder || []).map((x) => x.name) : []),
      ...$('kinder-namen').value.split('\n').map((z) => z.trim()).filter(Boolean)];
    const ergebnis = ZentraleNamen.lesen(ZentraleNamen.dekodieren(new Uint8Array(await datei.arrayBuffer())), schon);
    if (ergebnis.namen.length) {
      const bisher = $('kinder-namen').value.trim();
      $('kinder-namen').value = (bisher ? bisher + '\n' : '') + ergebnis.namen.join('\n');
    }
    hinweis.textContent = ergebnis.namen.length
      ? `${ergebnis.namen.length} Namen aus „${datei.name}“ übernommen. ${ergebnis.hinweis} Bitte prüfen und dann „Hinzufügen“ drücken.`.replace(/\s+/g, ' ')
      : ergebnis.hinweis;
    hinweis.classList.remove('versteckt');
  });
  $('kinder-alle-codes').addEventListener('click', () => {
    const k = kinderKlasse();
    if (k && confirm(`Neue Codes und Karten für alle Kinder von „${k.name}“? Die alten Karten gelten dann nicht mehr.`)) {
      kinderKarten(`/api/klassen/${k.id}/kinder-codes`, k);
    }
  });
  $('kinder-abmelden').addEventListener('click', async () => {
    const k = kinderKlasse();
    if (!k) return;
    try {
      const antwort = await api(`/api/klassen/${k.id}/kinder-abmelden`, {});
      toast(`${antwort.abgemeldet} abgemeldet.`);
    } catch (e) { toast(e.message); }
    letzterText = ''; laden();
  });

  function anmeldekarte(k, karte) {
    const basis = (stand.zentrale.adresse || location.origin + '/');
    const ziel = `${basis}?karte=${encodeURIComponent(karte.karte)}`;
    const qr = el('div', { klasse: 'qr' });
    qr.innerHTML = NWQR.svg(ziel, 220);
    return el('div', { klasse: 'anmeldekarte' }, qr,
      el('div', {},
        el('p', { klasse: 'kname', text: karte.name }),
        el('p', { klasse: 'zeile', text: `Klasse ${k.name}` }),
        el('p', { klasse: 'zeile', text: 'Dein Code:' }),
        el('div', { klasse: 'pin', text: karte.pin }),
        el('p', { klasse: 'wo', text: `Karte scannen. Oder: ${basis.replace(/\/$/, '')} öffnen, Klassencode ${k.code} eintippen, Namen antippen und deinen Code eingeben.` })));
  }

  function zeigeKarten(k, karten) {
    if (!karten || !karten.length) return;
    $('karten-titel').textContent = `Anmeldekarten: ${k.name} (${karten.length})`;
    $('karten-vorschau').replaceChildren(...karten.map((karte) => anmeldekarte(k, karte)));
    $('karten-dialog').showModal();
  }
  $('karten-drucken').addEventListener('click', () => {
    $('karten-druck').replaceChildren(...[...$('karten-vorschau').children].map((c) => c.cloneNode(true)));
    document.body.classList.add('karten-drucken');
    window.print();
  });
  window.addEventListener('afterprint', () => {
    document.body.classList.remove('karten-drucken');
    $('karten-druck').replaceChildren();
  });
  $('karten-dialog').addEventListener('close', () => $('karten-vorschau').replaceChildren());

  let lehrkraefteKlasse = null;
  function oeffneKlassenLehrkraefte(k) {
    lehrkraefteKlasse = k;
    $('klasse-lehrkraefte-titel').textContent = `Lehrkräfte: ${k.name}`;
    const personen = stand.lehrkraefte || [];
    $('kl-haupt').replaceChildren(...personen.map((p) => el('option', { value: p.id, text: p.name, selected: p.id === k.haupt.id })));
    const zugriff = new Set(k.zugriff.map((p) => p.id));
    $('kl-zugriff').replaceChildren(...personen.map((p) => el('label', { klasse: 'schalter' },
      el('input', { type: 'checkbox', 'data-konto': p.id, checked: zugriff.has(p.id) }), p.name)));
    const hauptAusblenden = () => $('kl-zugriff').querySelectorAll('[data-konto]').forEach((h) => {
      h.closest('label').classList.toggle('versteckt', h.dataset.konto === $('kl-haupt').value);
    });
    $('kl-haupt').onchange = hauptAusblenden;
    hauptAusblenden();
    $('klasse-lehrkraefte-meldung').classList.add('versteckt');
    $('klasse-lehrkraefte-dialog').showModal();
  }
  $('klasse-lehrkraefte-formular').addEventListener('submit', async (e) => {
    e.preventDefault();
    const haupt = $('kl-haupt').value;
    const zugriff = [...$('kl-zugriff').querySelectorAll('[data-konto]:checked')].map((h) => h.dataset.konto).filter((id) => id !== haupt);
    try {
      await api(`/api/klassen/${lehrkraefteKlasse.id}/lehrkraefte`, { haupt, zugriff });
      $('klasse-lehrkraefte-dialog').close();
      toast('Gespeichert.');
      letzterText = '';
      laden();
    } catch (fehler) {
      $('klasse-lehrkraefte-meldung').textContent = fehler.message;
      $('klasse-lehrkraefte-meldung').classList.remove('versteckt');
    }
  });

  // ---------- Klassen sichern, löschen, einspielen ----------

  // Holt die Sicherung erst ganz, dann speichert der Browser sie. So wird nur gelöscht,
  // was wirklich gesichert ist. Gibt den Dateinamen zurück.
  async function klassenHerunterladen(ids) {
    const antwort = await fetch(`/api/klassen-sicherung?klassen=${encodeURIComponent(ids.join(','))}`, { cache: 'no-store' });
    if (!antwort.ok) {
      const inhalt = await antwort.json().catch(() => ({}));
      throw new Error(inhalt.fehler || 'Die Sicherung hat nicht geklappt.');
    }
    const daten = await antwort.blob();
    const name = (/filename="([^"]+)"/.exec(antwort.headers.get('Content-Disposition') || '') || [])[1] || 'klassen.zip';
    const url = URL.createObjectURL(daten);
    const link = el('a', { href: url, download: name });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    return name;
  }

  function meldungIn(id, text, art) {
    $(id).textContent = text || '';
    $(id).className = `meldung ${art || 'info'}` + (text ? '' : ' versteckt');
  }

  let loeschKlasse = null;
  async function oeffneKlasseLoeschen(k) {
    loeschKlasse = k;
    $('klasse-loeschen-titel').textContent = `Klasse „${k.name}“ löschen`;
    $('klasse-loeschen-sichern').checked = true;
    $('klasse-loeschen-knopf').disabled = true;
    meldungIn('klasse-loeschen-meldung', '');
    $('klasse-loeschen-liste').replaceChildren(el('li', { text: '…' }));
    $('klasse-loeschen-dialog').showModal();
    try {
      const v = await api(`/api/klassen/${k.id}/loeschen-vorschau`);
      const zentrale = `Klassencode ${k.code}` + (v.kinder ? `, ${v.kinder} ${v.kinder === 1 ? 'Kind' : 'Kinder'} mit Anmeldekarten` : '');
      $('klasse-loeschen-liste').replaceChildren(
        el('li', {}, el('strong', { text: '🏫 Schulapp-Zentrale: ' }), zentrale),
        ...v.apps.map((a) => el('li', {}, el('strong', { text: `${a.symbol} ${a.name}: ` }), a.beschreibung)));
      if (!v.apps.length) $('klasse-loeschen-liste').append(el('li', { klasse: 'leise', text: 'In den Apps liegen keine Daten dieser Klasse.' }));
      $('klasse-loeschen-knopf').disabled = false;
    } catch (e) { meldungIn('klasse-loeschen-meldung', e.message, 'fehler'); }
  }
  $('klasse-loeschen-knopf').addEventListener('click', async () => {
    const k = loeschKlasse;
    $('klasse-loeschen-knopf').disabled = true;
    try {
      if ($('klasse-loeschen-sichern').checked) {
        meldungIn('klasse-loeschen-meldung', 'Sichere die Klasse …');
        await klassenHerunterladen([k.id]);
      }
      meldungIn('klasse-loeschen-meldung', 'Lösche die Klasse …');
      await api(`/api/klassen/${k.id}/entfernen`, {});
      $('klasse-loeschen-dialog').close();
      toast(`Klasse „${k.name}“ gelöscht.`);
      letzterText = '';
      laden();
    } catch (e) {
      meldungIn('klasse-loeschen-meldung', e.message, 'fehler');
      $('klasse-loeschen-knopf').disabled = false;
    }
  });

  $('schuljahr-knopf').addEventListener('click', () => {
    const klassen = (stand.klassen || []).filter((k) => !k.demo);
    $('schuljahr-klassen').replaceChildren(...klassen.map((k) => el('label', { klasse: 'schalter' },
      el('input', { type: 'checkbox', 'data-klasse': k.id }), `${k.name} `,
      el('span', { klasse: 'leise', text: `· ${k.haupt.name}` + (k.kinder && k.kinder.length ? ` · ${k.kinder.length} Kinder` : '') }))));
    if (!klassen.length) $('schuljahr-klassen').append(el('span', { klasse: 'leise', text: 'Es gibt keine Klassen.' }));
    $('schuljahr-sichern').checked = true;
    $('schuljahr-datei').value = '';
    $('einspielen-bereich').classList.add('versteckt');
    meldungIn('schuljahr-meldung', '');
    $('schuljahr-dialog').showModal();
  });
  $('schuljahr-knopf-loeschen').addEventListener('click', async () => {
    const haken = [...$('schuljahr-klassen').querySelectorAll('[data-klasse]:checked')];
    if (!haken.length) { meldungIn('schuljahr-meldung', 'Bitte mindestens eine Klasse anhaken.', 'warn'); return; }
    const ids = haken.map((h) => h.dataset.klasse);
    const namen = (stand.klassen || []).filter((k) => ids.includes(k.id)).map((k) => k.name);
    if (!confirm(`${namen.length === 1 ? 'Die Klasse' : `${namen.length} Klassen`} (${namen.join(', ')}) in der Zentrale und in allen Apps löschen?`)) return;
    try {
      if ($('schuljahr-sichern').checked) {
        meldungIn('schuljahr-meldung', 'Sichere die Klassen …');
        await klassenHerunterladen(ids);
      }
      for (const [i, id] of ids.entries()) {
        meldungIn('schuljahr-meldung', `Lösche ${namen[i]} …`);
        await api(`/api/klassen/${id}/entfernen`, {});
      }
      meldungIn('schuljahr-meldung', `Gelöscht: ${namen.join(', ')}.`, 'gut');
    } catch (e) { meldungIn('schuljahr-meldung', e.message, 'fehler'); }
    letzterText = '';
    await laden();
    for (const h of [...$('schuljahr-klassen').querySelectorAll('[data-klasse]')]) {
      if (!(stand.klassen || []).some((k) => k.id === h.dataset.klasse)) h.closest('label').remove();
    }
  });

  let klassenHochgeladen = null;
  $('schuljahr-datei').addEventListener('change', async () => {
    const datei = $('schuljahr-datei').files[0];
    $('einspielen-bereich').classList.add('versteckt');
    if (!datei) return;
    meldungIn('schuljahr-meldung', `Lade „${datei.name}“ hoch …`);
    try {
      const antwort = await fetch('/api/klassen-sicherung/hochladen', {
        method: 'POST', headers: { 'Content-Type': 'application/zip', 'X-Zentrale': '1' }, body: datei,
      });
      const inhalt = await antwort.json().catch(() => ({}));
      if (!antwort.ok) throw new Error(inhalt.fehler || 'Das Hochladen hat nicht geklappt.');
      klassenHochgeladen = inhalt;
    } catch (e) { meldungIn('schuljahr-meldung', e.message, 'fehler'); return; }
    meldungIn('schuljahr-meldung', '');
    const erstellt = klassenHochgeladen.erstellt ? new Date(klassenHochgeladen.erstellt) : null;
    $('einspielen-info').textContent = 'Klassen-Sicherung' + (erstellt ? ` vom ${erstellt.toLocaleDateString('de-DE')}` : '');
    $('einspielen-klassen').replaceChildren(...klassenHochgeladen.klassen.map((k) => el('label', { klasse: 'schalter' },
      el('input', { type: 'checkbox', 'data-klasse': k.id, checked: !k.vorhanden, disabled: k.vorhanden }), `${k.name} `,
      el('span', { klasse: 'leise', text: [k.lehrkraft, k.kinder ? `${k.kinder} Kinder` : '', ...k.apps.map((a) => `${a.name}: ${a.beschreibung}`),
        k.vorhanden ? 'gibt es hier noch' : ''].filter(Boolean).map((t) => `· ${t}`).join(' ') }))));
    $('einspielen-bereich').classList.remove('versteckt');
  });
  $('einspielen-knopf').addEventListener('click', async () => {
    const ids = [...$('einspielen-klassen').querySelectorAll('[data-klasse]:checked')].map((h) => h.dataset.klasse);
    if (!ids.length) { meldungIn('schuljahr-meldung', 'Bitte mindestens eine Klasse anhaken.', 'warn'); return; }
    meldungIn('schuljahr-meldung', 'Spiele die Klassen ein …');
    try {
      const antwort = await api('/api/klassen-sicherung/einspielen', { kennung: klassenHochgeladen.kennung, klassen: ids });
      const zeilen = antwort.klassen.map((k) => `${k.name} (Code ${k.code})` + (k.hinweise.length ? `: ${k.hinweise.join(' ')}` : ''));
      meldungIn('schuljahr-meldung', `Wieder da: ${zeilen.join('; ')}`, 'gut');
      $('einspielen-bereich').classList.add('versteckt');
      $('schuljahr-datei').value = '';
    } catch (e) { meldungIn('schuljahr-meldung', e.message, 'fehler'); }
    letzterText = '';
    laden();
  });

  // ---------- Konten der Lehrkräfte (nur Admin) ----------

  const ROLLEN = { admin: 'Admin', lehrkraft: 'Lehrkraft' };

  function kontenMeldung(text) {
    $('konten-meldung').textContent = text || '';
    $('konten-meldung').classList.toggle('versteckt', !text);
  }

  function startpasswortZeigen(text, wert) {
    $('startpasswort-text').textContent = text;
    $('startpasswort-wert').textContent = wert;
    $('startpasswort').classList.remove('versteckt');
  }

  async function kontoAktion(konto, pfad, daten, frage) {
    if (frage && !confirm(frage)) return null;
    kontenMeldung('');
    try {
      const antwort = await api(`/api/konten/${konto.id}/${pfad}`, daten || {});
      await kontenLaden();
      return antwort;
    } catch (e) { kontenMeldung(e.message); return null; }
  }

  function kontoZeile(konto, ichId) {
    const selbst = konto.id === ichId;
    const status = konto.gesperrt ? 'gesperrt' : konto.muss_aendern ? 'Startpasswort noch nicht ersetzt' : '';
    const knoepfe = el('div', { klasse: 'knoepfe' });
    const knopf = (text, aktion, extra) => el('button', Object.assign({ type: 'button', klasse: 'klein', text, onclick: aktion }, extra || {}));
    knoepfe.append(knopf('Passwort zurücksetzen', async () => {
      const antwort = await kontoAktion(konto, 'zuruecksetzen', {},
        `Neues Startpasswort für „${konto.name}“? Das bisherige Passwort gilt dann nicht mehr.`);
      if (antwort) startpasswortZeigen(`Neues Startpasswort für ${konto.name} (${konto.benutzername}):`, antwort.startpasswort);
    }));
    if (!selbst) {
      const andere = konto.rolle === 'admin' ? 'lehrkraft' : 'admin';
      knoepfe.append(knopf(`Zu ${ROLLEN[andere]} machen`, () => kontoAktion(konto, 'bearbeiten', { rolle: andere })));
      knoepfe.append(knopf(konto.gesperrt ? 'Entsperren' : 'Sperren',
        () => kontoAktion(konto, 'bearbeiten', { gesperrt: !konto.gesperrt })));
      knoepfe.append(knopf('Löschen', async () => {
        const antwort = await kontoAktion(konto, 'entfernen', {},
          `Das Konto „${konto.name}“ (${konto.benutzername}) löschen? Die Klassen, die eigenen Zeitstrahlen in der Zeitstrahl-Werkstatt und die eigenen Wettbewerbe im Coding-Wettbewerb und die Vorlagen und Verläufe in der DigiLernbühne gehen an dich.`);
        if (antwort && antwort.hinweise && antwort.hinweise.length) kontenMeldung(antwort.hinweise.join(' '));
      }, { klasse: 'klein gefahr' }));
    }
    return el('div', { klasse: 'konto-zeile' + (konto.gesperrt ? ' aus' : '') },
      el('div', {},
        el('strong', { text: konto.name }), ' ',
        el('span', { klasse: 'leise', text: `${konto.benutzername} · ${ROLLEN[konto.rolle]}${selbst ? ' · du' : ''}` }),
        status ? el('div', { klasse: 'hilfe', text: status }) : null,
        el('div', { klasse: 'hilfe', text: konto.zuletzt ? `Zuletzt angemeldet: ${new Date(konto.zuletzt * 1000).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' })}` : 'Noch nie angemeldet' })),
      knoepfe);
  }

  async function kontenLaden() {
    const daten = await api('/api/konten');
    $('konten-liste').replaceChildren(...daten.konten.map((k) => kontoZeile(k, daten.ich)));
  }

  $('konten-knopf').addEventListener('click', async () => {
    $('konto-neu-formular').reset();
    $('startpasswort').classList.add('versteckt');
    kontenMeldung('');
    try { await kontenLaden(); } catch (e) { toast(e.message); return; }
    $('konten-dialog').showModal();
  });
  $('konto-neu-formular').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target.elements;
    kontenMeldung('');
    try {
      const antwort = await api('/api/konten', { name: f.name.value, benutzername: f.benutzername.value, rolle: f.rolle.value });
      startpasswortZeigen(`Konto für ${f.name.value} angelegt. Benutzername: ${f.benutzername.value.trim().toLowerCase()}. Startpasswort:`, antwort.startpasswort);
      e.target.reset();
      await kontenLaden();
    } catch (fehler) { kontenMeldung(fehler.message); }
  });
  // Benutzername aus dem Namen vorschlagen, solange niemand selbst einen eintippt
  $('k-name').addEventListener('input', () => {
    const feld = $('k-benutzername');
    if (feld.dataset.selbst) return;
    feld.value = $('k-name').value.toLowerCase()
      .replace(/^(herr|frau|hr\.|fr\.)\s+/, '').replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue').replace(/ß/g, 'ss')
      .normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '.').replace(/^\.+|\.+$/g, '').slice(0, 32);
  });
  $('k-benutzername').addEventListener('input', (e) => { e.target.dataset.selbst = e.target.value ? '1' : ''; });
  $('konto-neu-formular').addEventListener('reset', () => { delete $('k-benutzername').dataset.selbst; });
  $('startpasswort-kopieren').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText($('startpasswort-wert').textContent); toast('Kopiert.'); }
    catch (e) { toast('Kopieren ging nicht. Bitte abschreiben.'); }
  });
  $('konten-dialog').addEventListener('close', () => { $('startpasswort-wert').textContent = ''; $('startpasswort').classList.add('versteckt'); });

  // ---------- Mein Konto ----------

  $('mein-konto-knopf').addEventListener('click', () => {
    const f = $('mein-konto-formular');
    f.reset();
    f.elements.name.value = stand.ich ? stand.ich.name : '';
    $('mein-konto-info').textContent = stand.ich ? `Benutzername: ${stand.ich.benutzername} · ${ROLLEN[stand.ich.rolle]}` : '';
    $('mein-konto-meldung').classList.add('versteckt');
    $('mein-konto-dialog').showModal();
  });
  $('mein-konto-formular').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target.elements;
    const fehler = (text) => { $('mein-konto-meldung').textContent = text; $('mein-konto-meldung').classList.remove('versteckt'); };
    if (f.neues.value && f.neues.value !== f.neues2.value) { fehler('Die beiden neuen Passwörter stimmen nicht überein.'); return; }
    try {
      if (f.name.value.trim() !== stand.ich.name) await api('/api/ich', { name: f.name.value });
      if (f.neues.value) await api('/api/ich/passwort', { altes: f.altes.value, neues: f.neues.value });
      $('mein-konto-dialog').close();
      toast(f.neues.value ? 'Passwort geändert. Andere Geräte sind jetzt abgemeldet.' : 'Gespeichert.');
      letzterText = '';
      laden();
    } catch (x) { fehler(x.message); }
  });

  laden();
  zustandLaden();
  const takt = setInterval(() => { if (!document.hidden) laden(); }, 3000);
  const zustandTakt = setInterval(() => { if (!document.hidden) zustandLaden(); }, 10000);
})();
