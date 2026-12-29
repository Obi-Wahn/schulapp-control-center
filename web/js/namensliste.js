/* Namen der Kinder aus einer CSV- oder TXT-Datei lesen.
 *
 * Erkennt: eine Spalte mit Namen (TXT, ein Name pro Zeile), oder eine Tabelle
 * mit Semikolon, Komma oder Tabulator (z. B. Export aus der Schulverwaltung).
 * Gibt es eine Kopfzeile mit „Vorname“ (und „Nachname“/„Name“), wird nur der
 * Vorname übernommen. Ohne Kopfzeile gilt bei zwei Spalten „Nachname; Vorname“.
 * Gleiche Vornamen (auch mit schon eingetragenen Kindern) bekommen den
 * Anfangsbuchstaben des Nachnamens dazu, z. B. „Mia S.“.
 */
(function (root) {
  'use strict';

  /** Bytes der Datei als Text: UTF-8, sonst Windows-Zeichensatz (Umlaute aus Excel). */
  function dekodieren(bytes) {
    try {
      return new TextDecoder('utf-8', { fatal: true }).decode(bytes).replace(/^\uFEFF/, '');
    } catch (e) {
      return new TextDecoder('windows-1252').decode(bytes);
    }
  }

  function trenner(zeilen) {
    const probe = zeilen.slice(0, 10);
    for (const t of ['\t', ';', ',']) {
      if (probe.length && probe.every((z) => z.includes(t))) return t;
    }
    return null;
  }

  function zelle(text) {
    return text.trim().replace(/^"(.*)"$/, '$1').replace(/""/g, '"').trim();
  }

  const klein = (s) => s.toLowerCase().replace(/[^a-zäöüß]/g, '');

  /**
   * Text der Datei → { namen: [...], hinweis: '...' }.
   * vorhandene: Namen, die in der Klasse schon stehen.
   */
  function lesen(text, vorhandene) {
    const zeilen = String(text || '').split(/\r\n|\r|\n/).map((z) => z.trim()).filter((z) => z && !/^[;,\t\s]*$/.test(z));
    if (!zeilen.length) return { namen: [], hinweis: 'In der Datei stehen keine Namen.' };
    const t = trenner(zeilen);
    let tabelle = zeilen.map((z) => (t ? z.split(t) : [z]).map(zelle));
    let spalteVor = -1;
    let spalteNach = -1;
    let hinweis = '';
    // Kopfzeile?
    const kopf = tabelle[0].map(klein);
    const vor = kopf.findIndex((k) => k === 'vorname' || k === 'vornamen' || k === 'rufname');
    const nach = kopf.findIndex((k) => k === 'nachname' || k === 'familienname' || k === 'name' || k === 'zuname');
    if (vor >= 0) {
      spalteVor = vor; spalteNach = nach;
      tabelle = tabelle.slice(1);
      hinweis = 'Übernommen wird nur die Spalte „Vorname“.';
    } else if (nach >= 0 && kopf.length === 1) {
      tabelle = tabelle.slice(1); // eine Spalte „Name“
      spalteVor = 0;
    } else if (t && tabelle[0].length >= 2) {
      spalteNach = 0; spalteVor = 1; // ohne Kopfzeile: Nachname; Vorname
      hinweis = 'Ohne Kopfzeile: erste Spalte Nachname, zweite Vorname. Übernommen wird nur der Vorname.';
    } else {
      spalteVor = 0;
    }
    const eintraege = tabelle
      .map((reihe) => ({ vor: (reihe[spalteVor] || '').replace(/\s+/g, ' '), nach: spalteNach >= 0 ? (reihe[spalteNach] || '') : '' }))
      .filter((e) => e.vor);
    // Gleiche Vornamen: Anfangsbuchstabe des Nachnamens dazu
    const zaehlen = new Map();
    for (const n of vorhandene || []) zaehlen.set(n.toLowerCase(), (zaehlen.get(n.toLowerCase()) || 0) + 1);
    for (const e of eintraege) zaehlen.set(e.vor.toLowerCase(), (zaehlen.get(e.vor.toLowerCase()) || 0) + 1);
    // Anfangsbuchstabe, bei gleichem Anfangsbuchstaben zwei Buchstaben („Mia Sc.“, „Mia Sa.“)
    const kuerzel = (e, laenge) => {
      const n = e.nach.trim();
      return n ? `${n.charAt(0).toUpperCase()}${n.slice(1, laenge)}.` : '';
    };
    const namen = [];
    let ergaenzt = 0;
    for (const e of eintraege) {
      let name = e.vor;
      if (zaehlen.get(name.toLowerCase()) > 1 && e.nach.trim()) {
        const gleich = eintraege.filter((x) => x !== e && x.vor.toLowerCase() === e.vor.toLowerCase()
          && kuerzel(x, 1) === kuerzel(e, 1));
        name = `${e.vor} ${kuerzel(e, gleich.length ? 2 : 1)}`;
        ergaenzt++;
      }
      namen.push(name.slice(0, 30));
    }
    if (ergaenzt) hinweis += (hinweis ? ' ' : '') + `Bei ${ergaenzt} gleichen Vornamen steht der Anfangsbuchstabe des Nachnamens dabei.`;
    return { namen, hinweis };
  }

  root.ZentraleNamen = { dekodieren, lesen };
  if (typeof module !== 'undefined') module.exports = root.ZentraleNamen;
})(typeof window !== 'undefined' ? window : globalThis);
