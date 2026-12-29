/* Anmelden, das erste Konto anlegen oder das Startpasswort ersetzen. */
(function () {
  'use strict';
  const formular = document.getElementById('formular');
  const meldung = document.getElementById('meldung');
  const senden = (pfad, daten) => fetch(pfad, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Zentrale': '1' },
    body: JSON.stringify(daten),
  });
  formular.addEventListener('submit', async (e) => {
    e.preventDefault();
    const zweites = document.getElementById('passwort2');
    if (zweites && zweites.value !== document.getElementById('passwort').value) {
      meldung.textContent = 'Die beiden Eingaben stimmen nicht überein.';
      meldung.classList.remove('versteckt');
      return;
    }
    const daten = {};
    for (const feld of formular.querySelectorAll('input[name]')) daten[feld.name] = feld.value;
    const antwort = await senden(formular.dataset.ziel, daten);
    if (antwort.ok) { location.reload(); return; }
    const inhalt = await antwort.json().catch(() => ({}));
    meldung.textContent = inhalt.fehler || 'Das hat nicht geklappt.';
    meldung.classList.remove('versteckt');
  });
  const umzug = document.getElementById('umzug');
  if (umzug) {
    fetch('/api/anmelde-info', { cache: 'no-store' }).then((a) => a.json()).then((info) => {
      umzug.classList.toggle('versteckt', !info.umzug);
    }).catch(() => {});
  }
  const abmelden = document.getElementById('abmelden');
  if (abmelden) {
    abmelden.addEventListener('click', async (e) => {
      e.preventDefault();
      await senden('/api/abmelden', {}).catch(() => {});
      location.reload();
    });
  }
})();
