'use strict';
const DAYS = ['Mandag','Tirsdag','Onsdag','Torsdag','Fredag','Lørdag','Søndag'];
const DIRS = [['aflever','Kan aflevere'],['hent','Kan hente']];
const MONTHS = ['jan','feb','mar','apr','maj','jun','jul','aug','sep','okt','nov','dec'];
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

// ---------- uge-matematik (ISO 8601) ----------
function isoWeekKey(d){
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const day = t.getUTCDay() || 7;
  t.setUTCDate(t.getUTCDate() + 4 - day);
  const y = t.getUTCFullYear();
  const w = Math.ceil(((t - Date.UTC(y,0,1)) / 864e5 + 1) / 7);
  return y + '-W' + String(w).padStart(2,'0');
}
function weekMonday(key){
  const [y,w] = key.split('-W').map(Number);
  const jan4 = new Date(Date.UTC(y,0,4));
  const day = jan4.getUTCDay() || 7;
  const mon = new Date(jan4);
  mon.setUTCDate(jan4.getUTCDate() - day + 1 + (w-1)*7);
  return mon;
}
function shiftWeek(key, n){
  const m = weekMonday(key);
  m.setUTCDate(m.getUTCDate() + 7*n);
  return isoWeekKey(new Date(m.getUTCFullYear(), m.getUTCMonth(), m.getUTCDate()));
}
function defaultWeek(){
  const now = new Date();
  return (now.getDay() === 0 || now.getDay() === 6) ? shiftWeek(isoWeekKey(now), 1) : isoWeekKey(now);
}
function dayDate(key, i){ const d = weekMonday(key); d.setUTCDate(d.getUTCDate() + i); return d; }
const fmtDay = d => d.getUTCDate() + '. ' + MONTHS[d.getUTCMonth()];

// ---------- tilstand ----------
const S = {version:'', modal:null, view:'login', me:null, teams:[], vehicles:[], teamId:null, week:defaultWeek(),
           data:null, stats:null, admin:null, accept:null, msg:'', link:null, forgot:false};
const openKeys = new Set();
const params = () => new URLSearchParams(location.hash.slice(1));
function setHash(){
  let h = '';
  if (S.view === 'team' && S.teamId) h = `#team=${S.teamId}&week=${S.week}`;
  else if (S.view === 'account' || S.view === 'admin') h = '#view=' + S.view;
  history.replaceState(null, '', location.pathname + h);
}

async function api(method, url, body){
  const res = await fetch(url, {method, credentials:'same-origin',
    headers: {'Content-Type':'application/json','X-Requested-With':'sk'},
    body: method === 'POST' ? JSON.stringify(body || {}) : undefined});
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && S.me){ S.me = null; S.view = 'login'; S.msg = 'Din session er udløbet. Log ind igen.'; render(); }
  if (!res.ok) throw new Error(data.error || 'Noget gik galt');
  return data;
}
function toast(msg, ok){
  const t = $('#toast'); t.textContent = msg; t.className = 'show' + (ok ? ' ok' : '');
  clearTimeout(toast.h); toast.h = setTimeout(() => t.className = '', 3500);
}
async function act(fn, okMsg){
  try { await fn(); if (okMsg) toast(okMsg, true); } catch(e){ toast(e.message); }
  try { await refresh(); } catch(e){}
  render();
}

function applyMe(m){
  S.me = m.user; S.teams = m.teams; S.vehicles = m.vehicles;
  // Adressen (#team=..&week=..) læses kun ved opstart; bagefter styrer brugerens valg i siden
  let want = S.teamId;
  if (!S.hashRead){
    S.hashRead = true;
    const p = params();
    want = +p.get('team') || +localStorage.getItem('sk_team') || S.teamId;
    if (/^\d{4}-W\d{2}$/.test(p.get('week') || '')) S.week = p.get('week');
  }
  S.teamId = S.teams.some(t => t.id === want) ? want : (S.teams[0] && S.teams[0].id) || null;
}
async function loadMe(){ applyMe(await api('GET', '/api/me')); }
async function loadTeam(){
  S.data = S.stats = null;
  if (!S.teamId) return;
  try {
    [S.data, S.stats] = await Promise.all([api('GET', `/api/teams/${S.teamId}/week/${S.week}`), api('GET', `/api/teams/${S.teamId}/stats`)]);
    try { localStorage.setItem('sk_team', S.teamId); } catch(e){}
  } catch(e){ toast(e.message); }
}
async function loadAdmin(){ S.admin = await api('GET', '/api/admin/overview'); }
async function refresh(){
  await loadMe();
  if (S.view === 'team') await loadTeam();
  if (S.view === 'admin') await loadAdmin();
}

// ---------- hjælpere til visning ----------
const fmtPhone = p => { const m = String(p || '').match(/^(\+45)?(\d{8})$/); return m ? (m[1] ? '+45 ' : '') + m[2].replace(/(\d\d)(?=\d)/g, '$1 ') : (p || ''); };
const telHref = p => 'tel:' + (/^\d{8}$/.test(p) ? '+45' + p : p);
const phoneLink = p => p ? `<a href="${esc(telHref(p))}">📞 ${esc(fmtPhone(p))}</a>` : '<span class="muted">intet nummer</span>';
const childBtn = (c, cls) => `<button type="button" class="${cls}" data-act="child" data-id="${c.id}" title="Se forældrenes telefonnumre">${esc(c.name)}</button>`;
const team = () => S.teams.find(t => t.id === S.teamId);
const isTeamAdmin = () => (team() || {}).role === 'admin';
const linkBox = l => l ? `<div class="linkbox"><div>${l.emailed ? `✅ Mail sendt til ${esc(l.email)}.` :
  `${esc(l.email)}: ${l.mail_error ? esc(l.mail_error) + '. ' : ''}Send linket selv:`}</div>
  <div>${esc(l.link)}</div><div><button type="button" data-act="copy" data-text="${esc(l.link)}">Kopiér link</button>
  <button type="button" data-act="dismisslink" class="link">Skjul</button></div></div>` : '';
const sortMine = list => [...list].sort((a, b) => isMine(b) - isMine(a));
const isMine = c => c.parents.includes(S.me.id) ? 1 : 0;
const childOpts = (list, needIds) => [...list].sort((a, b) => ((needIds ? needIds.has(b.id) - needIds.has(a.id) : 0) || isMine(b) - isMine(a)))
  .map(c => `<option value="${c.id}">${esc(c.name)}${needIds && needIds.has(c.id) ? ' (behov)' : ''}${isMine(c) ? ' (mit barn)' : ''}</option>`).join('');
const canEditChild = c => isTeamAdmin() || isMine(c);
const timeOf = (day, dir) => ((S.data.times || []).find(x => x.day === day && x.dir === dir) || {});
const dirName = dir => dir === 'aflever' ? 'aflevering' : 'hentning';
const timeTxt = (day, dir) => { const t = timeOf(day, dir).time; return t ? ` kl. ${t}` : ''; };
const wkNum = k => parseInt(k.slice(6), 10), wkYear = k => k.slice(0, 4);
function fmtRange(r){
  if (r.from === r.to) return `Uge ${wkNum(r.from)} ${wkYear(r.from)}`;
  return wkYear(r.from) === wkYear(r.to) ? `Uge ${wkNum(r.from)}–${wkNum(r.to)} ${wkYear(r.from)}`
    : `Uge ${wkNum(r.from)} ${wkYear(r.from)} – uge ${wkNum(r.to)} ${wkYear(r.to)}`;
}
function parseWeekInput(year, text){
  const y = parseInt(year, 10);
  if (!(y >= 2000 && y <= 2100)) throw new Error('Skriv et gyldigt år');
  const out = [];
  for (const part of String(text).split(/[,;\s]+/).filter(Boolean)){
    const m = part.match(/^(\d{1,2})(?:[-–](\d{1,2}))?$/);
    const a = m && +m[1], b = m && (m[2] ? +m[2] : +m[1]);
    if (!m || a < 1 || b > 53 || a > b) throw new Error(`Ugyldig uge: ${part}`);
    out.push({from: `${y}-W${String(a).padStart(2, '0')}`, to: `${y}-W${String(b).padStart(2, '0')}`});
  }
  if (!out.length) throw new Error('Skriv mindst én uge, fx 10-12, 15');
  return out;
}
const saveWeeks = list => act(() => api('POST', `/api/teams/${S.teamId}`, {name: S.data.team.name, days: S.data.team.days, weeks: list}), 'Gemt');

// ---------- login / invitation ----------
function loginHTML(){
  if (S.forgot) return `<div class="center"><form class="authcard" data-form="forgot">
    <h1>🚗 Glemt adgangskode</h1><p>Skriv din e-mail, så sender vi et link til at vælge en ny.</p>
    <label>E-mail<input name="email" type="email" autocomplete="username" required></label>
    <button class="primary">Send link</button><button type="button" class="link" data-act="back">Tilbage til login</button></form></div>`;
  return `<div class="center"><form class="authcard" data-form="login">
    <h1>🚗 Samkørsel</h1>
    ${S.msg ? `<div class="error">${esc(S.msg)}</div>` : ''}
    <label>E-mail<input name="email" type="email" autocomplete="username" required></label>
    <label>Adgangskode<input name="password" type="password" autocomplete="current-password" required></label>
    <button class="primary">Log ind</button>
    <button type="button" class="link" data-act="forgot">Glemt adgangskode?</button>
    <p>Adgang kræver en invitation fra holdets administrator.</p></form></div>`;
}
function acceptHTML(){
  const {info} = S.accept, invite = info.purpose === 'invite';
  return `<div class="center"><form class="authcard" data-form="accept">
    <h1>${invite ? 'Velkommen til Samkørsel' : 'Vælg ny adgangskode'}</h1>
    ${S.msg ? `<div class="error">${esc(S.msg)}</div>` : ''}
    <p>${esc(info.email)}</p>
    ${invite ? `<label>Dit navn (vises for de andre forældre)<input name="name" value="${esc(info.name)}" maxlength="60" required></label>` : ''}
    ${invite ? `<label>Telefonnummer<input name="phone" type="tel" autocomplete="tel" placeholder="12 34 56 78" required></label>
    <p>Dit navn og telefonnummer vises for de andre medlemmer af dine hold, så I kan kontakte hinanden om kørsel.</p>` : ''}
    <label>Adgangskode (mindst 8 tegn)<input name="password" type="password" minlength="8" autocomplete="new-password" required></label>
    <label>Gentag adgangskode<input name="password2" type="password" minlength="8" autocomplete="new-password" required></label>
    <button class="primary">${invite ? 'Opret og log ind' : 'Gem og log ind'}</button></form></div>`;
}

// ---------- ugeplan ----------
function slotHTML(day, dir, label){
  const D = S.data, key = `s${day}-${dir}`;
  const cars = D.cars.filter(c => c.day === day && c.dir === dir);
  const riding = new Set(cars.flatMap(c => c.riders));
  const byId = Object.fromEntries(D.children.map(c => [c.id, c]));
  const notRiding = D.children.filter(c => !riding.has(c.id));
  const needIds = new Set(D.needs.filter(n => n.day === day && n.dir === dir).map(n => n.child_id));
  const needing = D.children.filter(c => needIds.has(c.id));
  const unplaced = needing.filter(c => !riding.has(c.id));
  const freeSeats = cars.reduce((a, c) => a + c.seats - c.riders.length, 0);
  const usedVeh = new Set(cars.map(c => c.vehicle_id));
  const myFree = S.vehicles.filter(v => !usedVeh.has(v.id));
  const tm = timeOf(day, dir);
  let h = `<section class="slot"><h4>${label}${tm.time ? ` <span class="time" title="${tm.custom ? 'Tid kun for denne uge' : 'Holdets standardtid'}">kl. ${esc(tm.time)}${tm.custom ? ' *' : ''}</span>` : ''}</h4>`;
  if (needing.length){
    h += `<div class="need"><div class="needhead"><span><strong>${needing.length}</strong> har behov · ${needing.length - unplaced.length} har plads${unplaced.length ? ` · <span class="warntxt">${unplaced.length} mangler</span>` : ' ✓'}</span>
      ${unplaced.length && freeSeats ? `<button type="button" class="small" data-act="alloc" data-day="${day}" data-dir="${dir}">Fordel automatisk</button>` : ''}</div>`;
    if (unplaced.length) h += `<div class="chips">` + sortMine(unplaced).map(c => `<span class="chip warn">${childBtn(c, 'chipname')}${canEditChild(c) ? `<button type="button" class="x" title="Behøver ikke kørsel i denne uge" data-act="noneed" data-child="${c.id}" data-day="${day}" data-dir="${dir}">×</button>` : ''}</span>`).join('') + `</div>`;
    h += `</div>`;
  } else h += `<p class="muted">Ingen børn har behov for kørsel</p>`;
  if (!cars.length) h += `<p class="muted">Ingen biler endnu</p>`;
  for (const c of cars){
    const left = c.seats - c.riders.length, mine = c.user_id === S.me.id;
    const kids = D.children.filter(k => k.parents.includes(c.user_id)).map(k => k.name);
    h += `<div class="car"><div class="car-head"><strong class="${mine ? 'mine' : ''}">${esc(c.driver)} kører</strong>
      <span class="badge ${left === 0 ? 'full' : ''}">${left === 0 ? 'Fuld' : left + ' ledig' + (left > 1 ? 'e' : '')} · ${c.riders.length}/${c.seats}</span>
      ${mine || isTeamAdmin() ? `<button type="button" class="x" title="Fjern bil" data-act="delcar" data-id="${c.id}">✕</button>` : ''}</div>
      <div class="note">${phoneLink(c.phone)}</div>
      <div class="note">${esc(c.vehicle)}${kids.length ? ' · forælder til ' + esc(kids.join(', ')) : ''}${c.note ? ' · ' + esc(c.note) : ''}</div>`;
    if (c.riders.length) h += `<div class="chips">` + c.riders.map(r =>
      `<span class="chip${byId[r] && isMine(byId[r]) ? ' mine' : ''}">${byId[r] ? childBtn(byId[r], 'chipname') : '?'}<button type="button" class="x" title="Fjern fra bilen" data-act="delrider" data-car="${c.id}" data-child="${r}">×</button></span>`).join('') + `</div>`;
    if (left > 0 && notRiding.length)
      h += `<form class="inline" data-form="addrider" data-car="${c.id}"><select name="child">${childOpts(notRiding, needIds)}</select><button class="primary">Kør med</button></form>`;
    if (mine){
      const k = key + '-e' + c.id;
      h += `<details class="add" data-key="${k}"${openKeys.has(k) ? ' open' : ''}><summary>Ændr pladser</summary>
        <form class="inline" data-form="editcar" data-vehicle="${c.vehicle_id}" data-day="${day}" data-dir="${dir}" data-note="${esc(c.note)}">
        <input name="seats" type="number" min="${Math.max(1, c.riders.length)}" max="${c.capacity}" value="${c.seats}"><button>Gem</button></form></details>`;
    }
    h += `</div>`;
  }
  const addable = D.children.filter(c => !needIds.has(c.id) && canEditChild(c));
  if (addable.length){
    const nk = key + '-n';
    h += `<details class="add" data-key="${nk}"${openKeys.has(nk) ? ' open' : ''}><summary>+ Behov for kørsel</summary>
      <form class="inline" data-form="addneed" data-day="${day}" data-dir="${dir}"><select name="child">${childOpts(addable)}</select><button class="primary">Tilføj</button></form></details>`;
  }
  h += `<details class="add" data-key="${key}"${openKeys.has(key) ? ' open' : ''}><summary>+ Jeg kan køre</summary>`;
  if (!S.vehicles.length) h += `<p class="muted">Du har ingen biler endnu.</p><button type="button" data-act="goacct">Opret din bil</button>`;
  else if (!myFree.length) h += `<p class="muted">Alle dine biler er allerede med.</p>`;
  else h += `<form class="form" data-form="addcar" data-day="${day}" data-dir="${dir}">
      <label>Bil<select name="vehicle">${myFree.map(v => `<option value="${v.id}" data-cap="${v.capacity}">${esc(v.name)} (${v.capacity} pladser)</option>`).join('')}</select></label>
      <label>Pladser til børn den dag<input name="seats" type="number" min="1" max="${myFree[0].capacity}" value="${myFree[0].capacity}"></label>
      <label>Note (valgfri)<input name="note" maxlength="200" placeholder="fx henter lige efter 15"></label>
      <label class="check"><input type="checkbox" name="both"> Også ${dir === 'aflever' ? 'hentning' : 'aflevering'} samme dag</label>
      <button class="primary">Opret bil</button></form>`;
  h += `</details>`;
  if (isTeamAdmin()){
    const tk = key + '-t';
    h += `<details class="add" data-key="${tk}"${openKeys.has(tk) ? ' open' : ''}><summary>Ændr tid (kun denne uge)</summary>
      <form class="inline" data-form="weektime" data-day="${day}" data-dir="${dir}"><input type="time" name="time" value="${esc(tm.time || '')}" required>
      <button class="primary">Gem</button>${tm.custom ? `<button type="button" data-act="resettime" data-day="${day}" data-dir="${dir}">Nulstil</button>` : ''}</form></details>`;
  }
  return h + `</section>`;
}

function needsForm(c, D){
  const st = new Set((D.standing[c.id] || []).map(x => `${x.day}-${x.dir}`)), k = 'n-' + c.id;
  return `<details class="add" data-key="${k}"${openKeys.has(k) ? ' open' : ''}><summary>${esc(c.name)} – fast behov</summary>
    <form class="form" data-form="childneeds" data-child="${c.id}"><table><tr><th></th><th>Afleveres</th><th>Hentes</th></tr>` +
    D.team.days.map(i => `<tr><td>${DAYS[i]}</td>` + ['aflever', 'hent'].map(dir =>
      `<td><input type="checkbox" name="n${i}-${dir}" ${st.has(i + '-' + dir) ? 'checked' : ''}></td>`).join('') + `</tr>`).join('') +
    `</table><button class="primary">Gem</button></form></details>`;
}
function childrenPanel(D){
  const mine = D.children.filter(c => isMine(c));
  let h = `<details class="panel" data-key="p-children"${openKeys.has('p-children') ? ' open' : ''}><summary>Børn</summary>`;
  if (!D.children.length) h += `<p class="muted">Der er ikke tilføjet nogen børn endnu.</p>`;
  else h += `<form class="form" data-form="mychildren"><div class="hint">Vælg dine egne børn, så de bliver markeret i ugeplanen.</div>` +
    D.children.map(c => `<label class="check"><input type="checkbox" name="c${c.id}" ${isMine(c) ? 'checked' : ''}> ${esc(c.name)}</label>`).join('') +
    `<button class="primary">Gem mine børn</button></form>`;
  const editable = D.children.filter(canEditChild);
  if (editable.length) h += `<hr><div class="hint">Behov for kørsel: vælg de dage og retninger, barnet normalt skal have kørsel. Nye børn starter med alle dage. Enkelte uger ændres i ugeplanen.</div>` +
    editable.map(c => needsForm(c, D)).join('');
  if (isTeamAdmin()) h += `<hr><form class="row" data-form="addchildren"><label>Tilføj børn – fornavn og efternavn (flere adskilles med komma)<input name="names" placeholder="Ida Nielsen, Agnes Holm" required></label><button class="primary">Tilføj</button></form>
    <div class="chips">` + D.children.map(c => `<span class="chip">${childBtn(c, 'chipname')}<button type="button" class="x" title="Fjern barn" data-act="delchild" data-id="${c.id}" data-name="${esc(c.name)}">×</button></span>`).join('') + `</div>`;
  return h + `</details>`;
}
function membersPanel(D){
  const ta = isTeamAdmin();
  let h = `<details class="panel" data-key="p-members"${openKeys.has('p-members') ? ' open' : ''}><summary>Medlemmer (${D.members.length})</summary>
    <table><tr><th>Navn</th><th>Rolle</th><th></th></tr>` + D.members.map(m => `<tr><td>${esc(m.name)}${m.invited ? ' <span class="tag warn">inviteret</span>' : ''}
      <div class="hint">${m.phone ? phoneLink(m.phone) : ''}${m.email ? (m.phone ? ' · ' : '') + esc(m.email) : ''}</div></td>
      <td>${ta ? `<select data-act-change="role" data-uid="${m.id}"><option value="member"${m.role === 'member' ? ' selected' : ''}>Medlem</option><option value="admin"${m.role === 'admin' ? ' selected' : ''}>Holdadmin</option></select>` : (m.role === 'admin' ? 'Holdadmin' : 'Medlem')}</td>
      <td class="r">${ta || m.id === S.me.id ? `<button type="button" class="x" title="${m.id === S.me.id ? 'Forlad holdet' : 'Fjern fra holdet'}" data-act="delmember" data-uid="${m.id}" data-self="${m.id === S.me.id ? 1 : 0}">✕</button>` : ''}</td></tr>`).join('') + `</table>`;
  if (ta) h += `<form class="form" data-form="invite"><div class="hint">Invitér en forælder – de får et link på mail til at oprette en adgangskode.</div>
    <div class="row"><label>E-mail<input name="email" type="email" required></label><label>Navn (valgfrit)<input name="name" maxlength="60"></label></div>
    <div class="row"><label>Rolle<select name="role"><option value="member">Medlem</option><option value="admin">Holdadmin</option></select></label><button class="primary">Send invitation</button></div></form>${linkBox(S.link)}`;
  return h + `</details>`;
}
function statsPanel(){
  const st = S.stats;
  return `<details class="panel" data-key="p-stats"${openKeys.has('p-stats') ? ' open' : ''}><summary>Kørselsoversigt (alle uger)</summary>
    <table><tr><th>Chauffør</th><th class="r">Ture</th><th class="r">Børn kørt</th></tr>` +
    st.drivers.map(d => `<tr><td>${esc(d.name)}</td><td class="r">${d.driven}</td><td class="r">${d.carried}</td></tr>`).join('') + `</table>
    <table><tr><th>Barn</th><th class="r">Gange med i bil</th></tr>` +
    st.children.map(c => `<tr><td>${esc(c.name)}</td><td class="r">${c.rode}</td></tr>`).join('') + `</table></details>`;
}
function settingsPanel(D){
  return `<details class="panel" data-key="p-set"${openKeys.has('p-set') ? ' open' : ''}><summary>Holdets indstillinger</summary>
    <form class="form" data-form="teamsettings"><label>Holdnavn<input name="name" value="${esc(D.team.name)}" maxlength="60" required></label>
    <div class="hint">Ugedage med samkørsel</div><div class="chips">` +
    DAYS.map((d, i) => `<label class="check"><input type="checkbox" name="d${i}" ${D.team.days.includes(i) ? 'checked' : ''}> ${d}</label>`).join('') +
    `</div><button class="primary">Gem</button></form>
    <hr><div class="hint">Tidspunkter for aflevering og hentning (standard for alle uger). Enkelte uger ændres i ugeplanen.</div>
    <form class="form" data-form="teamtimes"><table><tr><th></th><th>Afleveringstid</th><th>Hentetid</th></tr>` +
    D.team.days.map(i => `<tr><td>${DAYS[i]}</td>` + ['aflever', 'hent'].map(dir => {
      const x = (D.time_defaults || []).find(t => t.day === i && t.dir === dir);
      return `<td><input type="time" name="t${i}-${dir}" value="${x ? esc(x.time) : ''}"></td>`; }).join('') + `</tr>`).join('') +
    `</table><button class="primary">Gem tider</button></form>
    <hr><div class="hint">Aktive uger: hvilke uger holdet/aktiviteten kører. Uden valg kører holdet alle uger.</div>` +
    (D.team.weeks.length ? `<div class="chips">` + D.team.weeks.map((r, i) =>
      `<span class="chip">${esc(fmtRange(r))}<button type="button" class="x" title="Fjern" data-act="delrange" data-i="${i}">×</button></span>`).join('') + `</div>
      <button type="button" data-act="allweeks">Kør alle uger igen</button>` : `<p class="muted">Holdet kører alle uger.</p>`) +
    `<form class="row" data-form="addweeks"><label>År<input name="year" type="number" min="2000" max="2100" value="${wkYear(S.week)}" required></label>
      <label>Uger (fx 10-12, 15)<input name="weeks" placeholder="10-12, 15" required></label><button class="primary">Tilføj uger</button></form></details>`;
}

function myOverview(D){
  const me = S.me.id, byId = Object.fromEntries(D.children.map(c => [c.id, c]));
  const order = (a, b) => a.day - b.day || (a.dir < b.dir ? -1 : 1);
  const drive = D.cars.filter(c => c.user_id === me).sort(order);
  const kids = D.children.filter(isMine);
  let h = '';
  const rideKeys = new Set(D.cars.flatMap(c => c.riders.map(r => `${r}-${c.day}-${c.dir}`)));
  const missingMine = D.needs.filter(n => byId[n.child_id] && isMine(byId[n.child_id]) && !rideKeys.has(`${n.child_id}-${n.day}-${n.dir}`)).length;
  if (drive.length) h += `<h3>Jeg kører</h3><ul class="mylist">` + drive.map(c =>
    `<li><strong>${DAYS[c.day]} ${dirName(c.dir)}</strong>${esc(timeTxt(c.day, c.dir))} · ${c.riders.length}/${c.seats} børn${c.riders.length ? ': ' + esc(c.riders.map(r => (byId[r] || {}).name || '?').join(', ')) : ''}</li>`).join('') + `</ul>`;
  const rows = kids.map(k => {
    const mine = D.needs.filter(n => n.child_id === k.id).sort(order);
    if (!mine.length) return '';
    return `<li><strong>${childBtn(k, 'chipname')}</strong><ul class="mylist">` + mine.map(n => {
      const car = D.cars.find(c => c.day === n.day && c.dir === n.dir && c.riders.includes(k.id));
      return `<li>${DAYS[n.day]} ${dirName(n.dir)}${esc(timeTxt(n.day, n.dir))}: ` + (car ? `${esc(car.driver)} · ${phoneLink(car.phone)}` : '<span class="warntxt">mangler plads</span>') + `</li>`;
    }).join('') + `</ul></li>`;
  }).join('');
  if (rows) h += `<h3>Mine børn</h3><ul class="mylist">${rows}</ul>`;
  return h ? `<details class="panel myview" data-key="p-my"${openKeys.has('p-my') ? ' open' : ''}><summary>Mit overblik · ${drive.length} ${drive.length === 1 ? 'kørsel' : 'kørsler'}${missingMine ? ` · <span class="warntxt">${missingMine} mangler plads</span>` : ''}</summary>${h}</details>` : '';
}
function weekText(){
  const D = S.data, byId = Object.fromEntries(D.children.map(c => [c.id, c]));
  const lines = [`${D.team.name} – uge ${wkNum(S.week)} (${fmtDay(weekMonday(S.week))} – ${fmtDay(dayDate(S.week, 6))} ${dayDate(S.week, 6).getUTCFullYear()})`];
  for (const i of D.team.days){
    const part = [];
    for (const [dir] of DIRS){
      const cars = D.cars.filter(c => c.day === i && c.dir === dir);
      const need = D.needs.filter(n => n.day === i && n.dir === dir).map(n => byId[n.child_id]).filter(Boolean);
      if (!cars.length && !need.length) continue;
      part.push(`  ${dirName(dir)[0].toUpperCase() + dirName(dir).slice(1)}${timeTxt(i, dir)}`);
      for (const c of cars) part.push(`   • ${c.driver}${c.phone ? ' (' + fmtPhone(c.phone) + ')' : ''}: ${c.riders.map(r => (byId[r] || {}).name || '?').join(', ') || 'ingen børn endnu'} [${c.riders.length}/${c.seats}]`);
      const riding = new Set(cars.flatMap(c => c.riders)), miss = need.filter(c => !riding.has(c.id));
      if (miss.length) part.push(`   ⚠ Mangler plads: ${miss.map(c => c.name).join(', ')}`);
    }
    if (part.length) lines.push('', `${DAYS[i]} ${fmtDay(dayDate(S.week, i))}`, ...part);
  }
  return lines.join('\n');
}

function teamHTML(){
  if (!S.teams.length) return `<div class="empty">Du er ikke tilknyttet nogen hold endnu.<br>Bed en administrator om at invitere dig.${S.me.is_admin ? '<br><br><button data-act="goadmin" class="primary">Gå til administration</button>' : ''}</div>`;
  const D = S.data;
  if (!D) return `<div class="empty">Henter …</div>`;
  const todayKey = isoWeekKey(new Date()), todayIdx = (new Date().getDay() + 6) % 7;
  if (!D.team.active){
    const nextR = D.team.weeks.filter(r => r.from > S.week).sort((a, b) => a.from < b.from ? -1 : 1)[0];
    const prevR = D.team.weeks.filter(r => r.to < S.week).sort((a, b) => a.to < b.to ? 1 : -1)[0];
    return `<div class="card empty"><strong>${esc(D.team.name)}</strong> har ingen aktivitet i uge ${wkNum(S.week)}.<br><br>
      ${prevR ? `<button type="button" data-act="gowk" data-week="${prevR.to}">← Forrige aktive uge (${wkNum(prevR.to)})</button> ` : ''}
      ${nextR ? `<button type="button" data-act="gowk" data-week="${nextR.from}">Næste aktive uge (${wkNum(nextR.from)}) →</button> ` : ''}
      ${!prevR && !nextR ? 'Der er ikke flere aktive uger.<br><br>' : ''}
      ${isTeamAdmin() ? `<br><br><button type="button" class="primary" data-act="addthisweek">Tilføj uge ${wkNum(S.week)}</button>` : ''}</div>
      <div class="panels">${childrenPanel(D)}${membersPanel(D)}${isTeamAdmin() ? settingsPanel(D) : ''}</div>`;
  }
  const rideKey = new Set(D.cars.flatMap(c => c.riders.map(r => `${r}-${c.day}-${c.dir}`)));
  const total = D.needs.length, got = D.needs.filter(n => rideKey.has(`${n.child_id}-${n.day}-${n.dir}`)).length;
  let h = myOverview(D);
  h += `<div class="summary"><span>${total ? `<strong>${total}</strong> behov for kørsel i ugen · ${got} har plads${total > got ? ` · <span class="warntxt">${total - got} mangler</span>` : ' ✓'}` : 'Ingen børn har behov for kørsel i denne uge'}</span>
    <span class="btns">${total > got && D.cars.length ? `<button type="button" class="primary small" data-act="allocweek">Fordel automatisk</button>` : ''}
    <button type="button" class="small" data-act="copyprev" title="Opretter dine biler fra sidste uge igen (uden børn)">Kopiér mine biler fra forrige uge</button>
    <button type="button" class="small" data-act="copyweek" title="Kopiér ugens plan som tekst til fx en beskedgruppe">Kopiér som tekst</button></span></div>`;
  h += `<div class="grid">` + D.team.days.map(i => `<div class="day${S.week === todayKey && i === todayIdx ? ' today' : ''}">
    <h3>${DAYS[i]}<small>${fmtDay(dayDate(S.week, i))}</small></h3>${DIRS.map(([dir, label]) => slotHTML(i, dir, label)).join('')}</div>`).join('') + `</div>`;
  h += `<div class="panels">${childrenPanel(D)}${membersPanel(D)}${statsPanel()}${isTeamAdmin() ? settingsPanel(D) : ''}</div>`;
  return h;
}

// ---------- konto & biler ----------
function accountHTML(){
  return `<div class="card"><h2>Min konto</h2><p class="hint">${esc(S.me.email)}</p>
    ${S.me.phone ? '' : '<div class="error">Tilføj dit telefonnummer for at komme videre – så de andre forældre kan kontakte dig om kørsel.</div>'}
    <form class="row" data-form="account"><label>Navn<input name="name" value="${esc(S.me.name)}" maxlength="60" required></label>
    <label>Telefonnummer<input name="phone" type="tel" autocomplete="tel" value="${esc(fmtPhone(S.me.phone))}" placeholder="12 34 56 78" required></label><button class="primary">Gem</button></form>
    <p class="hint">Navn og telefonnummer vises for medlemmer af de hold, du er med i.</p></div>
  <div class="card"><h2>Mine biler</h2>
    <p class="hint">Opret de biler, du kører med. Pladser = børn du kan have med ud over dig selv. Hver dag vælger du selv, hvor mange pladser du tilbyder.</p>
    ${S.vehicles.length ? `<table class="t"><tr><th>Navn</th><th>Pladser</th><th></th></tr>` + S.vehicles.map(v => `<tr><td colspan="3"><form class="row" data-form="vehicle" data-id="${v.id}">
      <label>Navn<input name="name" value="${esc(v.name)}" maxlength="40" required></label><label>Pladser<input name="capacity" type="number" min="1" max="8" value="${v.capacity}"></label>
      <button class="primary">Gem</button><button type="button" class="danger" data-act="delvehicle" data-id="${v.id}" data-name="${esc(v.name)}">Slet</button></form></td></tr>`).join('') + `</table>` : '<p class="muted">Du har ingen biler endnu.</p>'}
    <form class="row" data-form="vehicle"><label>Ny bil<input name="name" placeholder="fx Volvo V70" maxlength="40" required></label>
      <label>Pladser<input name="capacity" type="number" min="1" max="8" value="4"></label><button class="primary">Tilføj bil</button></form></div>
  <div class="card"><h2>Skift adgangskode</h2><form class="form" data-form="password">
    <label>Nuværende adgangskode<input name="current" type="password" autocomplete="current-password" required></label>
    <label>Ny adgangskode (mindst 8 tegn)<input name="new" type="password" minlength="8" autocomplete="new-password" required></label>
    <button class="primary">Skift adgangskode</button></form></div>`;
}

// ---------- administration ----------
function adminHTML(){
  const A = S.admin;
  if (!A) return `<div class="empty">Henter …</div>`;
  return `${A.mail_configured ? '' : '<div class="error">Mail er ikke sat op på serveren – invitationslinks skal sendes manuelt (de vises her).</div>'}
  <div class="card"><h2>Hold</h2><table class="t"><tr><th>Navn</th><th class="r">Medlemmer</th><th class="r">Børn</th><th></th></tr>` +
    A.teams.map(t => `<tr><td>${esc(t.name)}</td><td class="r">${t.members}</td><td class="r">${t.children}</td>
      <td class="r"><button type="button" class="x" title="Slet hold" data-act="delteam" data-id="${t.id}" data-name="${esc(t.name)}">✕</button></td></tr>`).join('') + `</table>
    <form class="row" data-form="newteam"><label>Nyt hold<input name="name" maxlength="60" required placeholder="fx U11 piger"></label><button class="primary">Opret hold</button></form>
    <p class="hint">Du bliver selv holdadministrator for nye hold. Administratorer ser kun holdenes indhold, hvis de er medlem.</p></div>
  <div class="card"><h2>Invitér bruger</h2><form class="form" data-form="admininvite">
    <div class="row"><label>E-mail<input name="email" type="email" required></label><label>Navn (valgfrit)<input name="name" maxlength="60"></label></div>
    <div class="row"><label>Hold<select name="team_id"><option value="">(ingen hold endnu)</option>${A.teams.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join('')}</select></label>
    <label>Rolle på holdet<select name="role"><option value="member">Medlem</option><option value="admin">Holdadmin</option></select></label></div>
    <label class="check"><input type="checkbox" name="is_admin"> Gør til administrator for hele systemet</label>
    <button class="primary">Send invitation</button></form>${linkBox(S.link)}
    <p class="hint">Findes e-mailen allerede, bliver brugeren blot tilføjet til holdet.</p></div>
  <div class="card"><h2>Brugere (${A.users.length})</h2><table class="t"><tr><th>Bruger</th><th>Hold</th><th></th></tr>` +
    A.users.map(u => `<tr><td>${esc(u.name || '–')}<div class="hint">${esc(u.email)}${u.phone ? ' · ' + esc(fmtPhone(u.phone)) : ''}</div>
      ${u.is_admin ? '<span class="tag">Admin</span> ' : ''}${u.invited ? '<span class="tag warn">Inviteret</span> ' : ''}${u.active ? '' : '<span class="tag warn">Deaktiveret</span>'}</td>
      <td><div class="chips">${u.teams.map(t => `<span class="chip">${esc(t.name)}${t.role === 'admin' ? ' ★' : ''}<button type="button" class="x" title="Fjern fra holdet" data-act="admrmmember" data-team="${t.id}" data-uid="${u.id}">×</button></span>`).join('')}</div></td>
      <td class="r"><button type="button" data-act="userlink" data-id="${u.id}">${u.invited ? 'Send invitation igen' : 'Nulstil kode'}</button>
      ${u.id === S.me.id ? '' : `<button type="button" data-act="useractive" data-id="${u.id}" data-v="${u.active ? 0 : 1}">${u.active ? 'Deaktiver' : 'Aktiver'}</button>
      <button type="button" data-act="useradmin" data-id="${u.id}" data-v="${u.is_admin ? 0 : 1}">${u.is_admin ? 'Fjern admin' : 'Gør til admin'}</button>
      <button type="button" class="danger" data-act="deluser" data-id="${u.id}" data-name="${esc(u.name || u.email)}">Slet</button>`}</td></tr>`).join('') + `</table></div>`;
}

// ---------- popup: barn og forældre ----------
function modalHTML(){
  const D = S.data, c = D && D.children.find(x => x.id === S.modal);
  if (!c) return '';
  const parents = c.parents.map(id => D.members.find(m => m.id === id)).filter(Boolean);
  return `<div class="overlay" data-act="overlay"><div class="modal" role="dialog" aria-modal="true">
    <button type="button" class="x close" data-act="closemodal" aria-label="Luk">✕</button>
    <h2>${esc(c.name)}</h2><div class="hint">Forældre</div>` +
    (parents.length ? `<ul class="plist">` + parents.map(p => `<li><strong>${esc(p.name)}</strong><br>${phoneLink(p.phone)}</li>`).join('') + `</ul>`
      : `<p class="muted">Ingen forældre er knyttet til barnet endnu. Forældre markerer deres børn under “Børn”.</p>`) +
    `</div></div>`;
}

// ---------- ramme ----------
function headerHTML(){
  let nav = '';
  if (S.view === 'team' && S.teams.length){
    const mon = weekMonday(S.week), fri = dayDate(S.week, 6);
    nav = `${S.teams.length > 1 ? `<select data-act-change="team">${S.teams.map(t => `<option value="${t.id}"${t.id === S.teamId ? ' selected' : ''}>${esc(t.name)}</option>`).join('')}</select>` : `<strong>${esc(team().name)}</strong>`}
      <div class="weeknav"><button type="button" data-act="prev" aria-label="Forrige uge">‹</button>
      <div class="label">Uge ${parseInt(S.week.slice(6), 10)}<small>${fmtDay(mon)} – ${fmtDay(fri)} ${fri.getUTCFullYear()}</small></div>
      <button type="button" data-act="next" aria-label="Næste uge">›</button><button type="button" data-act="today">I dag</button></div>`;
  } else if (S.view !== 'team') nav = `<button type="button" data-act="gohome">← Tilbage til ugeplan</button>`;
  return `<header><h1 data-act="gohome">🚗 Samkørsel</h1>${nav}<div class="spacer usermenu"><span class="hint">${esc(S.me.name || S.me.email)}</span>
    <button type="button" data-act="goacct">Konto & biler</button>${S.me.is_admin ? '<button type="button" data-act="goadmin">Administration</button>' : ''}
    <button type="button" data-act="logout">Log ud</button></div></header>`;
}
function render(){
  if (S.me && !S.me.phone && S.view === 'team') S.view = 'account';
  let h;
  if (S.view === 'login') h = loginHTML();
  else if (S.view === 'accept') h = acceptHTML();
  else h = headerHTML() + `<main>${S.view === 'account' ? accountHTML() : S.view === 'admin' ? adminHTML() : teamHTML()}</main>`;
  if (S.modal && S.view === 'team') h += modalHTML();
  if (S.version && S.view !== 'login' && S.view !== 'accept') h += `<footer class="foot">Samkørsel v${esc(S.version)} · MIT-licens</footer>`;
  $('#app').innerHTML = h;
  if (S.me) setHash();
}

// ---------- hændelser ----------
async function goView(v){ S.view = v; S.link = null; try { await refresh(); } catch(e){ toast(e.message); } render(); }
const confirmed = m => confirm(m);
document.addEventListener('toggle', e => {
  const k = e.target.dataset && e.target.dataset.key;
  if (k) e.target.open ? openKeys.add(k) : openKeys.delete(k);
}, true);

document.addEventListener('click', e => {
  const b = e.target.closest('[data-act]');
  if (!b) return;
  const d = b.dataset, t = S.teamId;
  switch (d.act){
    case 'child': S.modal = +d.id; return render();
    case 'closemodal': S.modal = null; return render();
    case 'overlay': if (e.target === b){ S.modal = null; render(); } return;
    case 'gohome': return goView('team');
    case 'goacct': return goView('account');
    case 'goadmin': return goView('admin');
    case 'forgot': S.forgot = true; return render();
    case 'back': S.forgot = false; return render();
    case 'logout': return api('POST', '/api/logout').finally(() => { S.me = null; S.view = 'login'; S.msg = ''; history.replaceState(null, '', location.pathname); render(); });
    case 'prev': S.week = shiftWeek(S.week, -1); return act(() => Promise.resolve());
    case 'next': S.week = shiftWeek(S.week, 1); return act(() => Promise.resolve());
    case 'today': S.week = defaultWeek(); return act(() => Promise.resolve());
    case 'copy': return navigator.clipboard.writeText(d.text).then(() => toast('Link kopieret', true), () => toast('Kunne ikke kopiere – markér linket manuelt'));
    case 'dismisslink': S.link = null; return render();
    case 'delcar': if (confirmed('Fjern denne bil og dens passagerer?')) act(() => api('DELETE', `/api/teams/${t}/cars/${d.id}`)); return;
    case 'alloc': return act(async () => allocMsg(await api('POST', `/api/teams/${t}/allocate`, {week: S.week, day: +d.day, dir: d.dir})));
    case 'allocweek': return act(async () => allocMsg(await api('POST', `/api/teams/${t}/allocate`, {week: S.week})));
    case 'noneed': return act(() => api('POST', `/api/teams/${t}/needs`, {child_id: +d.child, week: S.week, day: +d.day, dir: d.dir, needed: false}));
    case 'copyweek': return navigator.clipboard.writeText(weekText()).then(() => toast('Ugens plan er kopieret – indsæt den fx i jeres beskedgruppe', true), () => toast('Kunne ikke kopiere'));
    case 'copyprev': return act(async () => {
      const r = await api('POST', `/api/teams/${t}/copy-week`, {from: shiftWeek(S.week, -1), to: S.week});
      toast(r.copied ? `${r.copied} bil${r.copied > 1 ? 'er' : ''} kopieret fra forrige uge` : 'Ingen biler at kopiere fra forrige uge', !!r.copied);
    });
    case 'resettime': return act(() => api('POST', `/api/teams/${t}/times/week`, {week: S.week, day: +d.day, dir: d.dir, time: ''}), 'Tid nulstillet');
    case 'gowk': S.week = d.week; return act(() => Promise.resolve());
    case 'addthisweek': return saveWeeks([...S.data.team.weeks, {from: S.week, to: S.week}]);
    case 'delrange': return saveWeeks(S.data.team.weeks.filter((_, i) => i !== +d.i));
    case 'allweeks': if (confirmed('Lad holdet køre alle uger igen?')) saveWeeks([]); return;
    case 'delrider': return act(() => api('DELETE', `/api/teams/${t}/cars/${d.car}/riders/${d.child}`));
    case 'delchild': if (confirmed(`Fjern ${d.name} fra holdet?`)) act(() => api('DELETE', `/api/teams/${t}/children/${d.id}`)); return;
    case 'delmember': {
      const self = d.self === '1';
      if (confirmed(self ? 'Forlad holdet? Dine biler på holdet fjernes.' : 'Fjern medlemmet fra holdet? Medlemmets biler på holdet fjernes.'))
        act(() => api('DELETE', `/api/teams/${t}/members/${d.uid}`)); return;
    }
    case 'delvehicle': if (confirmed(`Slet ${d.name}? Den fjernes også fra alle ugeplaner.`)) act(() => api('DELETE', '/api/vehicles/' + d.id)); return;
    case 'delteam': if (confirmed(`Slet holdet ${d.name} med alle børn og biler? Det kan ikke fortrydes.`)) act(() => api('DELETE', '/api/admin/teams/' + d.id)); return;
    case 'deluser': if (confirmed(`Slet ${d.name}? Det kan ikke fortrydes.`)) act(() => api('DELETE', '/api/admin/users/' + d.id)); return;
    case 'admrmmember': if (confirmed('Fjern brugeren fra holdet?')) act(() => api('DELETE', `/api/teams/${d.team}/members/${d.uid}`)); return;
    case 'useractive': return act(() => api('POST', '/api/admin/users/' + d.id, {active: d.v === '1'}));
    case 'useradmin': return act(() => api('POST', '/api/admin/users/' + d.id, {is_admin: d.v === '1'}));
    case 'userlink': return act(async () => {
      const u = S.admin.users.find(x => x.id === +d.id);
      S.link = {...await api('POST', `/api/admin/users/${d.id}/link`), email: u.email};
    });
  }
});

const allocMsg = r => toast(r.placed ? `${r.placed} placeret${r.missing ? `, ${r.missing} mangler stadig plads` : ''}` :
  (r.missing ? `Ingen kunne placeres – ${r.missing} mangler plads (ingen ledige pladser)` : 'Alle med behov har allerede plads'), !r.missing);
document.addEventListener('keydown', e => { if (e.key === 'Escape' && S.modal){ S.modal = null; render(); } });
document.addEventListener('change', e => {
  const el = e.target;
  if (el.dataset.actChange === 'team'){ S.teamId = +el.value; return act(() => Promise.resolve()); }
  if (el.dataset.actChange === 'role') return act(() => api('POST', `/api/teams/${S.teamId}/members/${el.dataset.uid}`, {role: el.value}));
  if (el.name === 'vehicle' && el.form && el.form.dataset.form === 'addcar'){
    const cap = +el.selectedOptions[0].dataset.cap, seats = el.form.elements.seats;
    seats.max = cap; seats.value = cap;
  }
});

document.addEventListener('submit', async e => {
  const f = e.target, kind = f.dataset.form;
  if (!kind) return;
  e.preventDefault();
  const v = Object.fromEntries(new FormData(f)), t = S.teamId, d = f.dataset;
  switch (kind){
    case 'login':
      try { const m = await api('POST', '/api/login', {email: v.email, password: v.password}); S.msg = ''; applyMe(m); S.view = 'team'; await loadTeam(); }
      catch(err){ S.msg = err.message; }
      return render();
    case 'forgot':
      try { await api('POST', '/api/forgot', {email: v.email}); toast('Hvis adressen findes, er der sendt en mail', true); S.forgot = false; } catch(err){ toast(err.message); }
      return render();
    case 'accept':
      if (v.password !== v.password2){ S.msg = 'Adgangskoderne er ikke ens'; return render(); }
      try {
        const m = await api('POST', '/api/accept', {token: S.accept.token, password: v.password, name: v.name, phone: v.phone});
        history.replaceState(null, '', location.pathname); S.msg = ''; S.accept = null; applyMe(m); S.view = 'team'; await loadTeam();
      } catch(err){ S.msg = err.message; }
      return render();
    case 'addrider': return act(() => api('POST', `/api/teams/${t}/cars/${d.car}/riders`, {child_id: v.child}));
    case 'addcar': openKeys.delete(`s${d.day}-${d.dir}`);
      return act(async () => {
        await api('POST', `/api/teams/${t}/cars`, {week: S.week, day: +d.day, dir: d.dir, vehicle_id: v.vehicle, seats: v.seats, note: v.note});
        if ('both' in v) await api('POST', `/api/teams/${t}/cars`, {week: S.week, day: +d.day, dir: d.dir === 'aflever' ? 'hent' : 'aflever', vehicle_id: v.vehicle, seats: v.seats, note: v.note});
      });
    case 'editcar': return act(() => api('POST', `/api/teams/${t}/cars`, {week: S.week, day: +d.day, dir: d.dir, vehicle_id: d.vehicle, seats: v.seats, note: d.note}), 'Gemt');
    case 'mychildren': return act(() => api('POST', `/api/teams/${t}/mychildren`,
      {child_ids: Object.keys(v).filter(k => k[0] === 'c').map(k => +k.slice(1))}), 'Gemt');
    case 'childneeds': return act(() => api('POST', `/api/teams/${t}/children/${d.child}/needs`, {slots: Object.keys(v)
      .filter(k => /^n\d-(aflever|hent)$/.test(k)).map(k => ({day: +k[1], dir: k.slice(3)}))}), 'Gemt');
    case 'teamtimes': return act(() => api('POST', `/api/teams/${t}/times`, {times: Object.keys(v)
      .filter(k => /^t\d-(aflever|hent)$/.test(k) && v[k]).map(k => ({day: +k[1], dir: k.slice(3), time: v[k]}))}), 'Tider gemt');
    case 'weektime': return act(() => api('POST', `/api/teams/${t}/times/week`, {week: S.week, day: +d.day, dir: d.dir, time: v.time}), 'Tid gemt');
    case 'addneed': return act(() => api('POST', `/api/teams/${t}/needs`, {child_id: +v.child, week: S.week, day: +d.day, dir: d.dir, needed: true}));
    case 'addweeks': {
      let add;
      try { add = parseWeekInput(v.year, v.weeks); } catch(err){ return toast(err.message); }
      return saveWeeks([...S.data.team.weeks, ...add]);
    }
    case 'addchildren': return act(() => api('POST', `/api/teams/${t}/children`, {names: v.names}));
    case 'invite': return act(async () => { S.link = {...await api('POST', `/api/teams/${t}/invite`, v), email: v.email}; });
    case 'teamsettings': return act(() => api('POST', `/api/teams/${t}`, {name: v.name,
      days: DAYS.map((_, i) => i).filter(i => 'd' + i in v)}), 'Gemt');
    case 'account': return act(() => api('POST', '/api/account', {name: v.name, phone: v.phone}), 'Gemt');
    case 'vehicle': return act(() => api('POST', '/api/vehicles', {id: d.id || undefined, name: v.name, capacity: v.capacity}), d.id ? 'Gemt' : 'Bil oprettet');
    case 'password': return act(async () => { await api('POST', '/api/password', {current: v.current, new: v.new}); f.reset(); }, 'Adgangskode skiftet');
    case 'newteam': return act(() => api('POST', '/api/admin/teams', {name: v.name}));
    case 'admininvite': return act(async () => {
      S.link = {...await api('POST', '/api/admin/invite', {email: v.email, name: v.name, team_id: v.team_id || null, role: v.role, is_admin: 'is_admin' in v}), email: v.email};
    });
  }
});

// ---------- start ----------
async function boot(){
  api('GET', '/api/healthz').then(r => { S.version = r.version || ''; render(); }).catch(() => {});
  const p = params(), token = p.get('invite') || p.get('reset');
  if (token){
    try { S.accept = {token, info: await api('POST', '/api/token-info', {token})}; S.view = 'accept'; }
    catch(e){ S.view = 'login'; S.msg = e.message; }
    return render();
  }
  try {
    await loadMe();
    S.view = ['account', 'admin'].includes(p.get('view')) && (p.get('view') !== 'admin' || S.me.is_admin) ? p.get('view') : 'team';
    await refresh();
  } catch(e){ S.view = 'login'; S.me = null; }
  render();
}
boot();
