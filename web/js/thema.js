/* Setzt das gewählte Farb-Thema sofort beim Laden (aus dem Zwischenspeicher des Browsers),
   damit die Seite nicht erst in den Standardfarben aufblitzt. */
(function () {
  'use strict';
  const wurzel = document.documentElement;
  function setzen(thema, modus) {
    if (thema && thema !== 'wald') wurzel.dataset.thema = thema; else delete wurzel.dataset.thema;
    if (modus === 'hell' || modus === 'dunkel') wurzel.dataset.modus = modus; else delete wurzel.dataset.modus;
  }
  try {
    const gemerkt = JSON.parse(localStorage.getItem('zentrale-thema') || 'null');
    if (gemerkt) setzen(gemerkt.thema, gemerkt.modus);
  } catch (e) { /* ohne Speicher: Standardfarben */ }
  window.ZentraleThema = {
    setzen,
    merken(thema, modus) {
      setzen(thema, modus);
      try { localStorage.setItem('zentrale-thema', JSON.stringify({ thema, modus })); } catch (e) { /* egal */ }
    },
  };
})();
