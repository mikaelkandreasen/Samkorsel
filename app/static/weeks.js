// Rene hjælpefunktioner (uger, perioder, tekst). Ingen adgang til siden, så de kan testes med `node --test tests/`.
(function (root) {
  'use strict';
  const MONTHS = ['jan', 'feb', 'mar', 'apr', 'maj', 'jun', 'jul', 'aug', 'sep', 'okt', 'nov', 'dec'];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  // ISO 8601-uger: "ÅÅÅÅ-Wuu"
  function isoWeekKey(d) {
    const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
    const day = t.getUTCDay() || 7;
    t.setUTCDate(t.getUTCDate() + 4 - day);
    const y = t.getUTCFullYear();
    const w = Math.ceil(((t - Date.UTC(y, 0, 1)) / 864e5 + 1) / 7);
    return y + '-W' + String(w).padStart(2, '0');
  }
  function weekMonday(key) {
    const [y, w] = key.split('-W').map(Number);
    const jan4 = new Date(Date.UTC(y, 0, 4));
    const day = jan4.getUTCDay() || 7;
    const mon = new Date(jan4);
    mon.setUTCDate(jan4.getUTCDate() - day + 1 + (w - 1) * 7);
    return mon;
  }
  function shiftWeek(key, n) {
    const m = weekMonday(key);
    m.setUTCDate(m.getUTCDate() + 7 * n);
    return isoWeekKey(new Date(m.getUTCFullYear(), m.getUTCMonth(), m.getUTCDate()));
  }
  // Ugen man som udgangspunkt kigger på: denne uge, men i weekenden næste uge
  function defaultWeek(now) {
    now = now || new Date();
    return (now.getDay() === 0 || now.getDay() === 6) ? shiftWeek(isoWeekKey(now), 1) : isoWeekKey(now);
  }
  function dayDate(key, i) { const d = weekMonday(key); d.setUTCDate(d.getUTCDate() + i); return d; }
  const fmtDay = d => d.getUTCDate() + '. ' + MONTHS[d.getUTCMonth()];

  const wkNum = k => parseInt(k.slice(6), 10);
  const wkYear = k => k.slice(0, 4);
  function fmtRange(r) {
    if (r.from === r.to) return `Uge ${wkNum(r.from)} ${wkYear(r.from)}`;
    return wkYear(r.from) === wkYear(r.to) ? `Uge ${wkNum(r.from)}–${wkNum(r.to)} ${wkYear(r.from)}`
      : `Uge ${wkNum(r.from)} ${wkYear(r.from)} – uge ${wkNum(r.to)} ${wkYear(r.to)}`;
  }
  // "10-12, 15" + år -> [{from, to}]. Kaster en Error med en forståelig tekst.
  function parseWeekInput(year, text) {
    const y = parseInt(year, 10);
    if (!(y >= 2000 && y <= 2100)) throw new Error('Skriv et gyldigt år');
    const out = [];
    for (const part of String(text).split(/[,;\s]+/).filter(Boolean)) {
      const m = part.match(/^(\d{1,2})(?:[-–](\d{1,2}))?$/);
      const a = m && +m[1], b = m && (m[2] ? +m[2] : +m[1]);
      if (!m || a < 1 || b > 53 || a > b) throw new Error(`Ugyldig uge: ${part}`);
      out.push({from: `${y}-W${String(a).padStart(2, '0')}`, to: `${y}-W${String(b).padStart(2, '0')}`});
    }
    if (!out.length) throw new Error('Skriv mindst én uge, fx 10-12, 15');
    return out;
  }
  // Ingen valgte uger = ældre aktivitet, der kører alle uger
  const weekActive = (weeks, week) => !weeks.length || weeks.some(r => r.from <= week && week <= r.to);
  const startWeek = weeks => weeks.length ? weeks.map(r => r.from).sort()[0] : null;
  // Hvilken uge åbner man i? Denne uge hvis aktiviteten kører nu, ellers den næste periodes start, ellers sidste uge.
  function smartWeek(weeks, now) {
    const today = defaultWeek(now);
    if (weekActive(weeks, today)) return today;
    const upcoming = weeks.map(r => r.from).filter(f => f > today).sort()[0];
    return upcoming || weeks.map(r => r.to).sort().slice(-1)[0];
  }
  const prevRange = (weeks, week) => weeks.filter(r => r.to < week).sort((a, b) => a.to < b.to ? 1 : -1)[0];
  const nextRange = (weeks, week) => weeks.filter(r => r.from > week).sort((a, b) => a.from < b.from ? -1 : 1)[0];

  const THEMES = ['system', 'light', 'dark'];
  const nextTheme = m => THEMES[(THEMES.indexOf(m) + 1) % THEMES.length];

  const api = {MONTHS, esc, isoWeekKey, weekMonday, shiftWeek, defaultWeek, dayDate, fmtDay, wkNum, wkYear, fmtRange,
    parseWeekInput, weekActive, startWeek, smartWeek, prevRange, nextRange, THEMES, nextTheme};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.SK = api;
})(typeof window !== 'undefined' ? window : globalThis);
