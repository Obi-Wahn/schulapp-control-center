/* Passwort festlegen oder anmelden. */
(function () {
  'use strict';
  const formular = document.getElementById('formular');
  const meldung = document.getElementById('meldung');
  formular.addEventListener('submit', async (e) => {
    e.preventDefault();
    const passwort = document.getElementById('passwort').value;
    const zweites = document.getElementById('passwort2');
    if (zweites && zweites.value !== passwort) {
      meldung.textContent = 'Die beiden Eingaben stimmen nicht überein.';
      meldung.classList.remove('versteckt');
      return;
    }
    const antwort = await fetch(formular.dataset.ziel, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Zentrale': '1' },
      body: JSON.stringify({ passwort }),
    });
    if (antwort.ok) { location.reload(); return; }
    const daten = await antwort.json().catch(() => ({}));
    meldung.textContent = daten.fehler || 'Das hat nicht geklappt.';
    meldung.classList.remove('versteckt');
  });
})();
