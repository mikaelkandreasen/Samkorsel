// Tests af frontendens rene funktioner. Kør:  node --test tests/
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const SK = require('../app/static/weeks.js');

const d = (y, m, day) => new Date(y, m - 1, day, 12);

test('ISO-uger: uge 53, årsskifte og skift på tværs af år', () => {
  assert.equal(SK.isoWeekKey(d(2026, 12, 28)), '2026-W53');
  assert.equal(SK.isoWeekKey(d(2027, 1, 1)), '2026-W53');
  assert.equal(SK.isoWeekKey(d(2027, 1, 4)), '2027-W01');
  assert.equal(SK.shiftWeek('2026-W53', 1), '2027-W01');
  assert.equal(SK.shiftWeek('2027-W01', -1), '2026-W53');
  assert.equal(SK.shiftWeek('2026-W50', 2), '2026-W52');
  assert.equal(SK.weekMonday('2026-W50').toISOString().slice(0, 10), '2026-12-07');
});

test('defaultWeek: i weekenden vises næste uge', () => {
  assert.equal(SK.defaultWeek(d(2026, 12, 9)), '2026-W50');   // onsdag
  assert.equal(SK.defaultWeek(d(2026, 12, 12)), '2026-W51');  // lørdag
  assert.equal(SK.defaultWeek(d(2026, 12, 13)), '2026-W51');  // søndag
});

test('parseWeekInput: gyldige og ugyldige uger', () => {
  assert.deepEqual(SK.parseWeekInput(2026, '10-12, 15'), [{from: '2026-W10', to: '2026-W12'}, {from: '2026-W15', to: '2026-W15'}]);
  assert.deepEqual(SK.parseWeekInput('2027', '3'), [{from: '2027-W03', to: '2027-W03'}]);
  assert.deepEqual(SK.parseWeekInput(2026, '5–6'), [{from: '2026-W05', to: '2026-W06'}]);  // tankestreg
  for (const bad of ['', '0', '54', '12-10', 'abc', '1-2-3', '10-']) assert.throws(() => SK.parseWeekInput(2026, bad), Error, bad);
  assert.throws(() => SK.parseWeekInput(1999, '1'), /år/);
  assert.throws(() => SK.parseWeekInput('', '1'), /år/);
});

test('fmtRange', () => {
  assert.equal(SK.fmtRange({from: '2026-W10', to: '2026-W10'}), 'Uge 10 2026');
  assert.equal(SK.fmtRange({from: '2026-W10', to: '2026-W12'}), 'Uge 10–12 2026');
  assert.equal(SK.fmtRange({from: '2026-W52', to: '2027-W02'}), 'Uge 52 2026 – uge 2 2027');
});

test('aktive uger, start og hvilken uge man åbner i', () => {
  const weeks = [{from: '2026-W10', to: '2026-W12'}, {from: '2026-W20', to: '2026-W22'}];
  assert.equal(SK.weekActive(weeks, '2026-W11'), true);
  assert.equal(SK.weekActive(weeks, '2026-W13'), false);
  assert.equal(SK.weekActive([], '2030-W01'), true);  // ældre aktivitet uden uger
  assert.equal(SK.startWeek(weeks), '2026-W10');
  assert.equal(SK.startWeek([{from: '2027-W02', to: '2027-W03'}, {from: '2026-W40', to: '2026-W41'}]), '2026-W40');
  assert.equal(SK.startWeek([]), null);
  const onWeek = (y, m, day) => SK.smartWeek(weeks, d(y, m, day));
  assert.equal(onWeek(2026, 3, 11), '2026-W11');  // midt i perioden: denne uge
  assert.equal(onWeek(2026, 1, 5), '2026-W10');   // før perioden: periodens start
  assert.equal(onWeek(2026, 4, 1), '2026-W20');   // mellem perioder: næste periodes start
  assert.equal(onWeek(2026, 9, 1), '2026-W22');   // efter alt: sidste uge
  assert.equal(SK.smartWeek([], d(2026, 12, 9)), '2026-W50');
  assert.equal(SK.prevRange(weeks, '2026-W15').to, '2026-W12');
  assert.equal(SK.nextRange(weeks, '2026-W15').from, '2026-W20');
  assert.equal(SK.prevRange(weeks, '2026-W05'), undefined);
});

test('esc escaper alt, der kan blive til HTML', () => {
  assert.equal(SK.esc('<img src=x onerror=alert(1)>'), '&lt;img src=x onerror=alert(1)&gt;');
  assert.equal(SK.esc(`"'&`), '&quot;&#39;&amp;');
  assert.equal(SK.esc(null), '');
  assert.equal(SK.esc(0), '0');
});

test('nextTheme går system > lys > mørk > system', () => {
  assert.deepEqual(['system', 'light', 'dark', 'system'].map(SK.nextTheme), ['light', 'dark', 'system', 'light']);
});

function runTheme(stored, throws) {
  const doc = {documentElement: {dataset: {}}};
  const storage = {getItem() { if (throws) throw new Error('blokeret'); return stored; }};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../app/static/theme.js'), 'utf8'), {document: doc, localStorage: storage});
  return doc.documentElement.dataset.theme;
}
test('theme.js: anvender kun gyldige valg og tåler blokeret lager', () => {
  assert.equal(runTheme('dark'), 'dark');
  assert.equal(runTheme('light'), 'light');
  assert.equal(runTheme('system'), undefined);
  assert.equal(runTheme('<script>'), undefined);
  assert.equal(runTheme(null), undefined);
  assert.equal(runTheme('dark', true), undefined);
});

test('frontend bruger kun escapede data og ingen inline-script i skabeloner', () => {
  // linjer, der kun bygger ren tekst (confirm-dialoger og kopieret tekst), er undtaget; alt andet er HTML
  const app = fs.readFileSync(path.join(__dirname, '../app/static/app.js'), 'utf8').split('\n')
    .filter(l => !/confirmed\(|part\.push\(|const lines = /.test(l)).join('\n');
  // alle steder med navne fra serveren skal gå gennem esc(); en simpel vagt mod ${c.name}, ${t.name} osv. uden esc
  const raw = app.match(/\$\{(?!esc\()[a-zA-Z_.]*\.(name|driver|note|vehicle|email|phone)\}/g) || [];
  assert.deepEqual(raw, []);
});
