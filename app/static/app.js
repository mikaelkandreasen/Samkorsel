'use strict';
const {esc, isoWeekKey, weekMonday, shiftWeek, dayDate, fmtDay, wkNum, wkYear, fmtRange, parseWeekInput,
  weekActive, startWeek, smartWeek, prevRange, nextRange, nextTheme} = SK;
const DAYS = ['Mandag','Tirsdag','Onsdag','Torsdag','Fredag','Lørdag','Søndag'];
const DIRS = [['aflever','Aflevering'],['hent','Hentning']];
const STATE_PILL = {done: ['ok', '✓ Afsluttet'], underway: ['none', '● Undervejs'], attention: ['warn', '⚠ Uafklaret']};
const RSTATUS = [['picked', 'Hentet'], ['delivered', 'Afleveret'], ['noshow', 'Mødte ikke op']];
const RMARK = {picked: '● hentet', delivered: '✓ afleveret', noshow: '✕ mødte ikke op'};
const LOGTXT = {bil_oprettet: 'Bil oprettet', bil_aflyst: 'Bil aflyst', barn_i_bil: 'Barn i bil', barn_ud_af_bil: 'Barn ud af bil', status: 'Status',
  fordelt: 'Fordelt automatisk', indstillinger: 'Indstillinger', rolle: 'Rolle ændret', børn_tilføjet: 'Børn tilføjet', barn_fjernet: 'Barn fjernet',
  medlem_fjernet: 'Medlem fjernet', arkiveret: 'Arkiveret', gendannet: 'Gendannet', frosset: 'Plan frosset', åbnet: 'Plan åbnet',
  frossen_ændring: 'Ændring i frossen plan', fravær: 'Fravær meldt', fravær_fjernet: 'Fravær fjernet', masseinvitation: 'Masseinvitation',
  tur_ønsket: 'Kørsel ønsket', tur_taget: 'Tur taget', tur_frigivet: 'Tur frigivet', tur_aflyst: 'Tur aflyst',
  adresse_ændret: 'Adresse ændret', børn_importeret: 'Børn importeret', administrator_overdraget: 'Administratorrolle overdraget',
  eksport: 'Eksport', kopieret_fra: 'Kopieret fra tidligere aktivitet'};
const THEME_LABEL = {system: 'Automatisk', light: 'Lys', dark: 'Mørk'};
const THEME_ICON = {system: '🖥️', light: '☀️', dark: '🌙'};
const $ = s => document.querySelector(s);
const store = {
  get(k){ try { return localStorage.getItem(k); } catch(e){ return null; } },
  set(k, v){ try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch(e){} },
};

// ---------- tilstand ----------
const S = {log:null, version:'', modal:null, view:'login', me:null, teams:[], vehicles:[], teamId:null, week:SK.defaultWeek(),
           data:null, stats:null, admin:null, accept:null, msg:'', link:null, forgot:false, hashRead:false,
           theme: ['light','dark'].includes(store.get('sk_theme')) ? store.get('sk_theme') : 'system',
           sidebar: store.get('sk_sidebar') === '1'};
const openKeys = new Set();
const params = () => new URLSearchParams(location.hash.slice(1));
function setHash(){
  let h = '';
  if (S.view === 'team' && S.teamId) h = `#team=${S.teamId}&week=${S.week}`;
  else if (S.view === 'account' || S.view === 'admin') h = '#view=' + S.view;
  history.replaceState(null, '', location.pathname + h);
}
function setTheme(mode){
  S.theme = mode;
  if (mode === 'system'){ delete document.documentElement.dataset.theme; store.set('sk_theme', null); }
  else { document.documentElement.dataset.theme = mode; store.set('sk_theme', mode); }
}

async function api(method, url, body, token){
  // Frossen plan: serveren svarer 409 med en token. Brugeren skal bekræfte to gange, før ændringen gentages med tokenen.
  if (token && method !== 'POST') url += (url.includes('?') ? '&' : '?') + 'confirm_frozen=' + encodeURIComponent(token);
  if (token && method === 'POST') body = {...(body || {}), confirm_frozen: token};
  const res = await fetch(url, {method, credentials:'same-origin',
    headers: {'Content-Type':'application/json','X-Requested-With':'sk'},
    body: method === 'POST' ? JSON.stringify(body || {}) : undefined});
  const data = await res.json().catch(() => ({}));
  if (res.status === 409 && data.frozen_token && !token){
    if (!confirm('❄ Planen er frosset af aktivitetens administrator.\n\nVil du ændre den alligevel?')) throw new Error('Ændringen blev ikke gennemført');
    if (!confirm('Bekræft endnu en gang: Alle forældre i aktiviteten får en besked om, hvad du ændrer. Fortsæt?')) throw new Error('Ændringen blev ikke gennemført');
    return api(method, url, body, data.frozen_token);
  }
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

const team = () => S.teams.find(t => t.id === S.teamId);
const teamWeeks = () => (team() || {}).weeks || [];
function applyMe(m){
  S.me = m.user; S.teams = m.teams; S.vehicles = m.vehicles;
  // Adressen (#team=..&week=..) læses kun ved opstart; bagefter styrer brugerens valg i siden
  let want = S.teamId, hashWeek = null;
  const first = !S.hashRead;
  if (first){
    S.hashRead = true;
    const p = params();
    want = +p.get('team') || +store.get('sk_team') || S.teamId;
    if (/^\d{4}-W\d{2}$/.test(p.get('week') || '')) hashWeek = p.get('week');
  }
  S.teamId = S.teams.some(t => t.id === want) ? want : (S.teams[0] && S.teams[0].id) || null;
  if (hashWeek) S.week = hashWeek;
  else if (first && S.teamId) S.week = smartWeek(teamWeeks());
}
async function loadMe(){ applyMe(await api('GET', '/api/me')); }
async function loadTeam(){
  S.data = S.stats = S.log = null;
  if (!S.teamId) return;
  try {
    [S.data, S.stats] = await Promise.all([api('GET', `/api/teams/${S.teamId}/week/${S.week}`), api('GET', `/api/teams/${S.teamId}/stats`)]);
    if (isTeamAdmin()) S.log = (await api('GET', `/api/teams/${S.teamId}/log`)).log;
    store.set('sk_team', String(S.teamId));
  } catch(e){ toast(e.message); }
}
async function loadAdmin(){ S.admin = await api('GET', '/api/admin/overview'); }
async function refresh(){
  await loadMe();
  if (S.view === 'team') await loadTeam();
  if (S.view === 'admin') await loadAdmin();
  if (S.view === 'lifts' && S.teamId) S.lifts = await api('GET', `/api/teams/${S.teamId}/lifts`);
}

// ---------- hjælpere til visning ----------
const fmtPhone = p => { const m = String(p || '').match(/^(\+45)?(\d{8})$/); return m ? (m[1] ? '+45 ' : '') + m[2].replace(/(\d\d)(?=\d)/g, '$1 ') : (p || ''); };
const telHref = p => 'tel:' + (/^\d{8}$/.test(p) ? '+45' + p : p);
const phoneLink = p => p ? `<a href="${esc(telHref(p))}">📞 ${esc(fmtPhone(p))}</a>` : '<span class="muted">intet nummer</span>';
const childBtn = (c, cls) => `<button type="button" class="${cls}" data-act="child" data-id="${c.id}" title="Se forældrenes telefonnumre">${esc(c.name)}</button>`;
const isTeamAdmin = () => (team() || {}).role === 'admin';
const linkBox = l => l ? `<div class="linkbox"><div>${l.emailed ? `✅ Mail sendt til ${esc(l.email)}.` :
  `${esc(l.email)}: ${l.mail_error ? esc(l.mail_error) + '. ' : ''}Send linket selv:`}</div>
  <div>${esc(l.link)}</div><div><button type="button" data-act="copy" data-text="${esc(l.link)}">Kopiér link</button>
  <button type="button" data-act="dismisslink" class="link">Skjul</button></div></div>` : '';
const isMine = c => c.parents.includes(S.me.id) ? 1 : 0;
const sortMine = list => [...list].sort((a, b) => isMine(b) - isMine(a));
const childOpts = (list, needIds) => [...list].sort((a, b) => ((needIds ? needIds.has(b.id) - needIds.has(a.id) : 0) || isMine(b) - isMine(a)))
  .map(c => `<option value="${c.id}">${esc(c.name)}${needIds && needIds.has(c.id) ? ' (behov)' : ''}${isMine(c) ? ' (mit barn)' : ''}</option>`).join('');
const canEditChild = c => isTeamAdmin() || isMine(c);
const timeOf = (day, dir) => ((S.data.times || []).find(x => x.day === day && x.dir === dir) || {});
const dirName = dir => dir === 'aflever' ? 'aflevering' : 'hentning';
const timeTxt = (day, dir) => { const t = timeOf(day, dir).time; return t ? ` kl. ${t}` : ''; };
const saveWeeks = list => act(() => api('POST', `/api/teams/${S.teamId}`, {name: S.data.team.name, days: S.data.team.days, weeks: list}), 'Gemt');
const periodText = weeks => weeks.length ? weeks.map(fmtRange).join(' · ') : 'Ingen uger valgt';

// ---------- login / invitation ----------
function loginHTML(){
  if (S.forgot) return `<div class="center"><form class="authcard" data-form="forgot">
    <img class="logo" src="/logo.svg" alt="SAEM"><h1>Glemt adgangskode</h1><p>Skriv din e-mail, så sender vi et link til at vælge en ny.</p>
    <label>E-mail<input name="email" type="email" autocomplete="username" required></label>
    <button class="primary">Send link</button><button type="button" class="link" data-act="back">Tilbage til login</button></form></div>`;
  return `<div class="center"><form class="authcard" data-form="login">
    <img class="logo" src="/logo.svg" alt="SAEM"><h1>Samkørsel</h1>
    ${S.msg ? `<div class="error">${esc(S.msg)}</div>` : ''}
    <label>E-mail<input name="email" type="email" autocomplete="username" required></label>
    <label>Adgangskode<input name="password" type="password" autocomplete="current-password" required></label>
    <button class="primary">Log ind</button>
    <button type="button" class="link" data-act="forgot">Glemt adgangskode?</button>
    <p>Adgang kræver en invitation fra aktivitetens administrator.</p></form></div>`;
}
function acceptHTML(){
  const {info} = S.accept, invite = info.purpose === 'invite';
  return `<div class="center"><form class="authcard" data-form="accept">
    <img class="logo" src="/logo.svg" alt="SAEM"><h1>${invite ? 'Velkommen til Samkørsel' : 'Vælg ny adgangskode'}</h1>
    ${S.msg ? `<div class="error">${esc(S.msg)}</div>` : ''}
    <p>${esc(info.email)}</p>
    ${invite ? `<label>Dit navn (vises for de andre forældre)<input name="name" value="${esc(info.name)}" maxlength="60" required></label>` : ''}
    ${invite ? `<label>Telefonnummer<input name="phone" type="tel" autocomplete="tel" placeholder="12 34 56 78" required></label>
    <p>Dit navn og telefonnummer vises for de andre medlemmer af dine aktiviteter, så I kan kontakte hinanden om kørsel.</p>` : ''}
    <label>Adgangskode (mindst 8 tegn)<input name="password" type="password" minlength="8" autocomplete="new-password" required></label>
    <label>Gentag adgangskode<input name="password2" type="password" minlength="8" autocomplete="new-password" required></label>
    <button class="primary">${invite ? 'Opret og log ind' : 'Gem og log ind'}</button></form></div>`;
}

// ---------- ugeplan ----------
function slotHTML(day, dir){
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
  const [state, stateTxt] = !needing.length ? ['none', 'Ingen behov'] : unplaced.length ? ['warn', `⚠ ${unplaced.length} mangler`] : ['ok', '✓ Alle har plads'];
  let h = `<section class="slot ${dir}"><div class="slothead"><h4>${dir === 'aflever' ? '➡️ Aflevering' : '⬅️ Hentning'}${tm.time ? `<span class="time" title="${tm.custom ? 'Tid kun for denne uge' : 'Standardtid for aktiviteten'}">kl. ${esc(tm.time)}${tm.custom ? ' *' : ''}</span>` : ''}</h4>
    <span class="pill ${state}">${stateTxt}</span></div>`;
  if (needing.length) h += `<div class="muted">${needing.length} har behov · ${needing.length - unplaced.length} har plads</div>`;
  if (unplaced.length){
    h += `<div class="need"><div class="needhead"><span>Mangler plads</span>
      ${freeSeats ? `<button type="button" class="small" data-act="alloc" data-day="${day}" data-dir="${dir}">Fordel automatisk</button>` : ''}</div><div class="chips">` +
      sortMine(unplaced).map(c => `<span class="chip warn">${childBtn(c, 'chipname')}${canEditChild(c) ? `<button type="button" class="x" title="Behøver ikke kørsel i denne uge" data-act="noneed" data-child="${c.id}" data-day="${day}" data-dir="${dir}">×</button>` : ''}</span>`).join('') + `</div></div>`;
  }
  if (!cars.length) h += `<p class="muted">Ingen biler endnu</p>`;
  for (const c of cars){
    const left = c.seats - c.riders.length, mine = c.user_id === S.me.id;
    const kids = D.children.filter(k => k.parents.includes(c.user_id)).map(k => k.name);
    h += `<div class="car"><div class="car-head"><strong class="${mine ? 'mine' : ''}">🚗 ${esc(c.driver)}</strong>
      <span class="badge ${left === 0 ? 'full' : ''}">${left === 0 ? 'Fuld' : left + ' ledig' + (left > 1 ? 'e' : '')} · ${c.riders.length}/${c.seats}</span>
      ${STATE_PILL[c.state] ? `<span class="pill ${STATE_PILL[c.state][0]}">${STATE_PILL[c.state][1]}</span>` : ''}
      ${mine || isTeamAdmin() ? `<button type="button" class="x" title="Fjern bil" data-act="delcar" data-id="${c.id}">✕</button>` : ''}</div>
      <div class="note">${phoneLink(c.phone)}</div>
      <div class="note">${esc(c.vehicle)}${kids.length ? ' · forælder til ' + esc(kids.join(', ')) : ''}${c.note ? ' · ' + esc(c.note) : ''}</div>`;
    if (mine && c.date === D.today){
      const ad = c.riders.map(r => byId[r]).filter(k => k && k.address);
      if (ad.length) h += `<div class="note">📍 Afhentning i dag:</div><ul class="mylist">` + ad.map(k => `<li>${esc(k.name)}: ${esc(k.address)}</li>`).join('') + `</ul>`;
    }
    if (c.riders.length) h += `<div class="chips">` + c.riders.map(r =>
      `<span class="chip${byId[r] && isMine(byId[r]) ? ' mine' : ''}${c.status && c.status[r] === 'noshow' ? ' warn' : ''}">${byId[r] ? childBtn(byId[r], 'chipname') : '?'}${c.status && c.status[r] ? `<span class="rmark">${RMARK[c.status[r]]}</span>` : ''}<button type="button" class="x" title="Fjern fra bilen" data-act="delrider" data-car="${c.id}" data-child="${r}">×</button></span>`).join('') + `</div>`;
    if ((mine || isTeamAdmin()) && c.riders.length && c.date && c.date <= D.today){
      const sk = key + '-st' + c.id;
      h += `<details class="add" data-key="${sk}"${openKeys.has(sk) || c.state === 'attention' ? ' open' : ''}><summary>Registrér hentet / afleveret</summary><div class="rstat">` +
        c.riders.map(r => `<div class="rrow"><span>${esc((byId[r] || {}).name || '?')}</span><span class="rbtns">` + RSTATUS.map(([k, t]) =>
          `<button type="button" class="small${c.status && c.status[r] === k ? ' primary' : ''}" aria-pressed="${!!(c.status && c.status[r] === k)}" data-act="rstatus" data-car="${c.id}" data-child="${r}" data-status="${c.status && c.status[r] === k ? '' : k}">${t}</button>`).join('') + `</span></div>`).join('') +
        `</div></details>`;
    }
    if (left > 0 && notRiding.length)
      h += `<form class="inline" data-form="addrider" data-car="${c.id}"><select name="child" aria-label="Barn">${childOpts(notRiding, needIds)}</select><button class="primary">Kør med</button></form>`;
    if (mine){
      const k = key + '-e' + c.id;
      h += `<details class="add" data-key="${k}"${openKeys.has(k) ? ' open' : ''}><summary>Ændr pladser</summary>
        <form class="inline" data-form="editcar" data-vehicle="${c.vehicle_id}" data-day="${day}" data-dir="${dir}" data-note="${esc(c.note)}">
        <input name="seats" type="number" aria-label="Pladser" min="${Math.max(1, c.riders.length)}" max="${c.capacity}" value="${c.seats}"><button>Gem</button></form></details>`;
    }
    h += `</div>`;
  }
  h += `<div class="slotactions">`;
  const addable = D.children.filter(c => !needIds.has(c.id) && canEditChild(c));
  if (addable.length){
    const nk = key + '-n';
    h += `<details class="add" data-key="${nk}"${openKeys.has(nk) ? ' open' : ''}><summary>+ Behov for kørsel</summary>
      <form class="inline" data-form="addneed" data-day="${day}" data-dir="${dir}"><select name="child" aria-label="Barn">${childOpts(addable)}</select><button class="primary">Tilføj</button></form></details>`;
  }
  h += `<details class="add" data-key="${key}"${openKeys.has(key) ? ' open' : ''}><summary>+ Jeg kan køre</summary>`;
  if (!S.vehicles.length) h += `<p class="muted">Du har ingen biler endnu.</p><button type="button" data-act="gocars">Opret din bil</button>`;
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
      <form class="inline" data-form="weektime" data-day="${day}" data-dir="${dir}"><input type="time" name="time" aria-label="Tidspunkt" value="${esc(tm.time || '')}" required>
      <button class="primary">Gem</button>${tm.custom ? `<button type="button" data-act="resettime" data-day="${day}" data-dir="${dir}">Nulstil</button>` : ''}</form></details>`;
  }
  return h + `</div></section>`;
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
      return `<li>${DAYS[n.day]} ${dirName(n.dir)}${esc(timeTxt(n.day, n.dir))}: ` + (car ? `${esc(car.driver)} · ${phoneLink(car.phone)}` : '<span class="warntxt">⚠ mangler plads</span>') + `</li>`;
    }).join('') + `</ul></li>`;
  }).join('');
  if (rows) h += `<h3>Mine børn</h3><ul class="mylist">${rows}</ul>`;
  if (!h) return `<div class="callout">Du har ingen børn markeret og ingen kørsler i denne uge. Vælg dine børn og opret dine biler under <button type="button" class="link" data-act="gocars">Børn og biler</button>.</div>`;
  return `<details class="panel myview" data-key="p-my"${openKeys.has('p-my') ? ' open' : ''}><summary>🙋 Mit overblik · ${drive.length} ${drive.length === 1 ? 'kørsel' : 'kørsler'}${missingMine ? ` · <span class="warntxt">⚠ ${missingMine} mangler plads</span>` : ''}</summary>${h}</details>`;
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

function frozenHTML(D){
  const ta = isTeamAdmin();
  if (!D.team.frozen_at) return ta ? `<div class="btns"><button type="button" data-act="freeze" data-v="1" title="Planen kan stadig ændres, men kun med dobbelt bekræftelse, og alle får besked">❄ Frys planen</button></div>` : '';
  const ch = (D.frozen_changes || []).map(c => `<li>${esc(new Date(c.at * 1000).toLocaleString('da-DK', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}))} · ${esc(c.actor)}: ${esc(c.detail)}</li>`).join('');
  return `<div class="alert" role="status"><strong>❄ Planen er frosset</strong>${ta ? ` <button type="button" class="small" data-act="freeze" data-v="0">Åbn planen</button>` : ''}
    <div class="hint">Ændringer kræver dobbelt bekræftelse, og alle forældre får besked om, hvad der er ændret.</div>${ch ? `<div class="hint">Ændringer efter frysning:</div><ul class="mylist">${ch}</ul>` : ''}</div>`;
}
function attentionHTML(){
  const list = (S.stats && S.stats.attention) || [];
  if (!list.length) return '';
  return `<div class="alert" role="alert"><strong>⚠ ${list.length === 1 ? 'En kørsel er uafklaret' : list.length + ' kørsler er uafklarede'}</strong>
    <div class="hint">Børnene er ikke registreret som afleveret eller hentet. Chaufføren eller en administrator kan registrere det i ugeplanen for den pågældende uge.</div><ul class="mylist">` +
    list.slice(0, 6).map(a => `<li>${DAYS[a.day]} ${fmtDay(new Date(a.date + 'T00:00:00Z'))} ${dirName(a.dir)} (${esc(a.driver)}): ${esc(a.children.join(', '))}</li>`).join('') + `</ul></div>`;
}
function dashboardHTML(D){
  const rideKey = new Set(D.cars.flatMap(c => c.riders.map(r => `${r}-${c.day}-${c.dir}`)));
  const missing = D.needs.filter(n => !rideKey.has(`${n.child_id}-${n.day}-${n.dir}`)).length;
  const parentsWithKids = new Set(D.children.flatMap(c => c.parents));
  const noKids = D.members.filter(m => m.role === 'member' && !m.invited && !parentsWithKids.has(m.id)).length;
  const open = ((S.stats && S.stats.attention) || []).length;
  const tiles = [['Børn', D.children.length], ['Forældre', D.members.length], ['Biler (uge)', D.cars.length],
    ['Pladser (uge)', D.cars.reduce((a, c) => a + c.seats, 0)], ['Mangler plads', missing, missing], ['Uafklarede ture', open, open],
    ['Forældre uden børn valgt', noKids, noKids]];
  return `<div class="tiles">` + tiles.map(([t, n, w]) => `<div class="stat${w ? ' warn' : ''}"><b>${n}</b><span>${t}</span></div>`).join('') + `</div>`;
}
function logPanel(){
  if (!S.log) return '';
  const rows = S.log.length ? `<table class="t"><tr><th>Tid</th><th>Hvem</th><th>Hvad</th></tr>` + S.log.slice(0, 60).map(e =>
    `<tr><td>${esc(new Date(e.at * 1000).toLocaleString('da-DK', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}))}</td><td>${esc(e.actor)}</td>
    <td>${esc(LOGTXT[e.action] || e.action)}<div class="hint">${esc(e.detail)}</div></td></tr>`).join('') + `</table>` : '<p class="muted">Ingen ændringer endnu.</p>';
  return panel('p-log', '🧾 Ændringslog', `<div class="hint">De seneste ændringer i aktiviteten. Gemmes i 12 måneder.</div>${rows}`);
}
function weekHTML(){
  const D = S.data, todayKey = isoWeekKey(new Date()), todayIdx = (new Date().getDay() + 6) % 7;
  const mon = weekMonday(S.week), sun = dayDate(S.week, 6);
  let h = `<div class="pagehead"><div><h2>${esc(D.team.name)}</h2>
    <div class="sub">Uge ${wkNum(S.week)} · ${fmtDay(mon)} – ${fmtDay(sun)} ${sun.getUTCFullYear()}</div>
    <div class="sub">Aktivitetens uger: ${esc(periodText(D.team.weeks))}</div></div></div>`;
  if (!D.team.active){
    const prev = prevRange(D.team.weeks, S.week), next = nextRange(D.team.weeks, S.week);
    return h + `<div class="card empty"><strong>${esc(D.team.name)}</strong> kører ikke i uge ${wkNum(S.week)}.<br><br>
      ${prev ? `<button type="button" data-act="gowk" data-week="${prev.to}">← Forrige uge med aktivitet (${wkNum(prev.to)})</button> ` : ''}
      ${next ? `<button type="button" data-act="gowk" data-week="${next.from}">Næste uge med aktivitet (${wkNum(next.from)}) →</button> ` : ''}
      ${!prev && !next ? 'Der er ikke flere uger med aktivitet.' : ''}
      ${isTeamAdmin() ? `<br><br><button type="button" class="primary" data-act="addthisweek">Tilføj uge ${wkNum(S.week)} til aktiviteten</button>` : ''}</div>`;
  }
  const rideKey = new Set(D.cars.flatMap(c => c.riders.map(r => `${r}-${c.day}-${c.dir}`)));
  const total = D.needs.length, got = D.needs.filter(n => rideKey.has(`${n.child_id}-${n.day}-${n.dir}`)).length, miss = total - got;
  h += frozenHTML(D);
  h += attentionHTML();
  h += myOverview(D);
  h += `<div class="summary"><div class="stats">
      <div class="stat"><b>${total}</b><span>har behov</span></div>
      <div class="stat ok"><b>${got}</b><span>har plads</span></div>
      <div class="stat ${miss ? 'warn' : 'ok'}"><b>${miss}</b><span>${miss ? '⚠ mangler plads' : 'mangler plads'}</span></div></div>
    <div class="btns">${miss && D.cars.length ? `<button type="button" class="primary" data-act="allocweek">Fordel automatisk</button>` : ''}
    <button type="button" data-act="copyprev" title="Opretter dine biler fra sidste uge igen (uden børn)">Kopiér mine biler fra forrige uge</button>
    <button type="button" data-act="copyweek" title="Kopiér ugens plan som tekst til fx en beskedgruppe">Kopiér som tekst</button></div></div>`;
  h += `<div class="grid">` + D.team.days.map(i => `<div class="day${S.week === todayKey && i === todayIdx ? ' today' : ''}">
    <h3>${DAYS[i]}<small>${fmtDay(dayDate(S.week, i))}</small></h3>${DIRS.map(([dir]) => slotHTML(i, dir)).join('')}</div>`).join('') + `</div>`;
  return h;
}

// ---------- sidebar: stamdata, medlemmer, indstillinger ----------
const panel = (key, title, body) => `<details class="panel" data-key="${key}"${openKeys.has(key) ? ' open' : ''}><summary>${title}</summary>${body}</details>`;

function needsForm(c, D){
  const st = new Set((D.standing[c.id] || []).map(x => `${x.day}-${x.dir}`)), k = 'n-' + c.id;
  return `<details class="add" data-key="${k}"${openKeys.has(k) ? ' open' : ''}><summary>${esc(c.name)} – fast behov</summary>
    <form class="form" data-form="childneeds" data-child="${c.id}"><table><tr><th></th><th>Afleveres</th><th>Hentes</th></tr>` +
    D.team.days.map(i => `<tr><td>${DAYS[i]}</td>` + ['aflever', 'hent'].map(dir =>
      `<td><input type="checkbox" aria-label="${DAYS[i]} ${dirName(dir)}" name="n${i}-${dir}" ${st.has(i + '-' + dir) ? 'checked' : ''}></td>`).join('') + `</tr>`).join('') +
    `</table><button class="primary">Gem</button></form></details>`;
}
function kidsAndCarsPanel(D){
  let h = `<h4 class="sub">🧒 Børn <small>(i denne aktivitet)</small></h4>`;
  if (!D.children.length) h += `<p class="muted">Der er ikke tilføjet nogen børn endnu.</p>`;
  else h += `<form class="form" data-form="mychildren"><div class="hint">Vælg dine egne børn, så de bliver markeret i ugeplanen.</div>` +
    D.children.map(c => `<label class="check"><input type="checkbox" name="c${c.id}" ${isMine(c) ? 'checked' : ''}> ${esc(c.name)}</label>`).join('') +
    `<button class="primary">Gem mine børn</button></form>`;
  const editable = D.children.filter(canEditChild);
  if (editable.length && D.team.active) h += `<h4 class="sub">🧸 Autostol og fravær</h4><div class="hint">Børn med autostol/pude kan kun placeres i biler med ledige puder. Fravær gælder for hele den viste uge (uge ${wkNum(S.week)}).</div>` +
    editable.map(c => `<div class="row kidflags"><strong>${esc(c.name)}</strong>
      <label class="check"><input type="checkbox" data-act-change="seat" data-id="${c.id}" ${c.needs_seat ? 'checked' : ''}> autostol/pude</label>
      <label class="check"><input type="checkbox" data-act-change="absent" data-id="${c.id}" ${(D.absent || []).includes(c.id) ? 'checked' : ''}> fraværende uge ${wkNum(S.week)}</label>
      <form class="inline" data-form="childaddr" data-id="${c.id}"><input name="address" value="${esc(c.address || '')}" maxlength="120" placeholder="Afhentningsadresse (valgfri)" aria-label="Afhentningsadresse for ${esc(c.name)}"><button class="small">Gem adresse</button></form></div>`).join('') +
    `<div class="hint">Adressen kan kun ses af barnets forældre, aktivitetens administratorer og chaufføren på selve kørselsdagen. Den står aldrig i mails, log eller eksport.</div>`;
  if (editable.length) h += `<div class="hint spaced">Fast behov for kørsel: vælg de dage og retninger, barnet normalt skal have kørsel. Nye børn starter med alle dage. Enkelte uger ændres i ugeplanen.</div>` +
    editable.map(c => needsForm(c, D)).join('');
  if (isTeamAdmin()) h += `<form class="form spaced" data-form="addchildren"><label>Tilføj børn – fornavn og efternavn (flere adskilles med komma)<input name="names" placeholder="Ida Nielsen, Agnes Holm" required></label><button class="primary">Tilføj børn</button></form>
    <details class="add"><summary>Importér børn fra liste / CSV</summary><form class="form" data-form="importkids">
      <div class="hint">Ét barn pr. linje: <code>Fornavn Efternavn</code> eller <code>Fornavn Efternavn;forælder@mail.dk</code>. Forælderen kobles, hvis mailen allerede er medlem. Eksisterende børn springes over.</div>
      <label>Vælg en fil (valgfri)<input type="file" accept=".csv,.txt,text/csv,text/plain" data-act-change="importfile"></label>
      <label>Liste<textarea name="text" rows="5" required></textarea></label><button class="primary">Importér</button></form>${S.imported ? `<div class="linkbox">Importeret: ${S.imported.added} nye, ${S.imported.skipped} fandtes allerede, ${S.imported.linked} forældre koblet${S.imported.unknown_emails.length ? '. Ikke medlem (ikke koblet): ' + esc(S.imported.unknown_emails.join(', ')) : ''}.</div>` : ''}</details>
    <div class="chips">` + D.children.map(c => `<span class="chip">${childBtn(c, 'chipname')}<button type="button" class="x" title="Fjern barn" data-act="delchild" data-id="${c.id}" data-name="${esc(c.name)}">×</button></span>`).join('') + `</div>`;
  h += `<h4 class="sub">🚗 Mine biler <small>(bruges i alle aktiviteter)</small></h4>
    <div class="hint">Opret de biler, du kører med. Pladser = børn du kan have med ud over dig selv. Hver dag vælger du selv, hvor mange pladser du tilbyder.</div>`;
  h += S.vehicles.length ? S.vehicles.map(v => `<form class="row vehicle" data-form="vehicle" data-id="${v.id}">
      <label>Navn<input name="name" value="${esc(v.name)}" maxlength="40" required></label><label>Pladser<input name="capacity" type="number" min="1" max="8" value="${v.capacity}"></label>
      <label>Autostole/puder<input name="seat_kits" type="number" min="0" max="8" value="${v.seat_kits || 0}"></label>
      <button class="primary">Gem</button><button type="button" class="danger" data-act="delvehicle" data-id="${v.id}" data-name="${esc(v.name)}">Slet</button></form>`).join('')
    : '<p class="muted">Du har ingen biler endnu.</p>';
  h += `<form class="row vehicle" data-form="vehicle"><label>Ny bil<input name="name" placeholder="fx Volvo V70" maxlength="40" required></label>
      <label>Pladser<input name="capacity" type="number" min="1" max="8" value="4"></label>
      <label>Autostole/puder<input name="seat_kits" type="number" min="0" max="8" value="0"></label><button class="primary">Tilføj bil</button></form>`;
  return panel('p-kids', '🧒🚗 Børn og biler', h);
}
function membersPanel(D){
  const ta = isTeamAdmin();
  let h = `<table class="t"><tr><th>Navn</th><th>Rolle</th><th></th></tr>` + D.members.map(m => `<tr><td>${esc(m.name)}${m.invited ? ' <span class="tag warn">inviteret</span>' : ''}
      <div class="hint">${m.phone ? phoneLink(m.phone) : ''}${m.email ? (m.phone ? ' · ' : '') + esc(m.email) : ''}</div></td>
      <td>${ta ? `<select aria-label="Rolle" data-act-change="role" data-uid="${m.id}"><option value="member"${m.role === 'member' ? ' selected' : ''}>Medlem</option><option value="admin"${m.role === 'admin' ? ' selected' : ''}>Aktivitetsadmin</option></select>` : (m.role === 'admin' ? 'Aktivitetsadmin' : 'Medlem')}</td>
      <td class="r">${ta || m.id === S.me.id ? `<button type="button" class="x" title="${m.id === S.me.id ? 'Forlad aktiviteten' : 'Fjern fra aktiviteten'}" data-act="delmember" data-uid="${m.id}" data-self="${m.id === S.me.id ? 1 : 0}">✕</button>` : ''}</td></tr>`).join('') + `</table>`;
  if (ta && D.members.length > 1) h += `<form class="form" data-form="transfer"><div class="hint">Overdrag administratorrollen: modtageren bliver administrator, og du bliver almindeligt medlem.</div>
    <div class="row"><label>Overdrag til<select name="user_id">${D.members.filter(m => m.id !== S.me.id && !m.invited).map(m => `<option value="${m.id}">${esc(m.name)}</option>`).join('')}</select></label><button class="small">Overdrag</button></div></form>`;
  if (ta) h += `<form class="form" data-form="invite"><div class="hint">Invitér en forælder – de får et link på mail til at oprette en adgangskode.</div>
    <div class="row"><label>E-mail<input name="email" type="email" required></label><label>Navn (valgfrit)<input name="name" maxlength="60"></label></div>
    <div class="row"><label>Rolle<select name="role"><option value="member">Medlem</option><option value="admin">Aktivitetsadmin</option></select></label><button class="primary">Send invitation</button></div></form>${linkBox(S.link)}
    <form class="form" data-form="invitemany"><label>Invitér mange på én gang (e-mailadresser adskilt af komma eller linjeskift, højst 50)<textarea name="emails" rows="3" required></textarea></label>
      <button class="primary">Send invitationer</button></form>${S.bulk ? bulkBox() : ''}`;
  return panel('p-members', `👥 Medlemmer (${D.members.length})`, h);
}
function econHTML(){
  const E = S.econ;
  if (!E.rows.length) return '<p class="muted">Ingen gennemførte ture endnu.</p>';
  return `<table class="t"><tr><th>${E.all_visible ? 'Chauffør' : 'Dig'}</th><th>Ture</th><th>Børn kørt</th>${E.km_per_ride ? '<th>Km</th>' : ''}</tr>` +
    E.rows.map(r => `<tr><td>${esc(r.name)}</td><td>${r.rides}</td><td>${r.children}</td>${E.km_per_ride ? `<td>${r.km}</td>` : ''}</tr>`).join('') + '</table>';
}
function bulkBox(){
  return `<div class="linkbox"><strong>Resultat</strong><ul class="mylist">` + S.bulk.map(r => `<li>${esc(r.email)}: ${r.error ? '⚠ ' + esc(r.error) : r.emailed ? '✅ mail sendt' : 'mail kunne ikke sendes – link: ' + esc(r.link)}</li>`).join('') +
    `</ul><button type="button" class="link" data-act="dismissbulk">Skjul</button></div>`;
}
function settingsPanel(D){
  const sole = D.team.weeks.length === 1;
  let h = `<form class="form" data-form="teamsettings"><label>Aktivitetens navn<input name="name" value="${esc(D.team.name)}" maxlength="60" required></label>
    <div class="hint">Ugedage med samkørsel</div><div class="chips">` +
    DAYS.map((d, i) => `<label class="check"><input type="checkbox" name="d${i}" ${D.team.days.includes(i) ? 'checked' : ''}> ${d}</label>`).join('') +
    `</div><button class="primary">Gem</button></form>
    <h4 class="sub">🕒 Tidspunkter</h4><div class="hint">Standard for alle uger. Enkelte uger ændres i ugeplanen.</div>
    <form class="form" data-form="teamtimes"><table><tr><th></th><th>Afleveringstid</th><th>Hentetid</th></tr>` +
    D.team.days.map(i => `<tr><td>${DAYS[i]}</td>` + ['aflever', 'hent'].map(dir => {
      const x = (D.time_defaults || []).find(t => t.day === i && t.dir === dir);
      return `<td><input type="time" aria-label="${DAYS[i]} ${dirName(dir)}" name="t${i}-${dir}" value="${x ? esc(x.time) : ''}"></td>`; }).join('') + `</tr>`).join('') +
    `</table><button class="primary">Gem tider</button></form>
    <h4 class="sub">📅 Uger</h4><div class="hint">De uger aktiviteten kører. Der skal være mindst én.</div>` +
    (D.team.weeks.length ? `<div class="chips">` + D.team.weeks.map((r, i) =>
      `<span class="chip">${esc(fmtRange(r))}${sole ? '' : `<button type="button" class="x" title="Fjern" data-act="delrange" data-i="${i}">×</button>`}</span>`).join('') + `</div>`
      : `<div class="callout">Aktiviteten har ingen valgte uger og kører derfor alle uger. Tilføj de uger, den skal køre.</div>`) +
    `<form class="row" data-form="addweeks"><label>År<input name="year" type="number" min="2000" max="2100" value="${wkYear(S.week)}" required></label>
      <label>Uger (fx 10-12, 15)<input name="weeks" placeholder="10-12, 15" required></label><button class="primary">Tilføj uger</button></form>`;
  h += `<h4 class="sub">❄ Frysning</h4><div class="hint">Fryser du planen, kan den stadig ændres, men kun med dobbelt bekræftelse, og alle medlemmer får en mail om ændringen. Brug det fx når aktiviteten starter eller lukkes.</div>
    <button type="button" data-act="freeze" data-v="${D.team.frozen_at ? 0 : 1}">${D.team.frozen_at ? 'Åbn planen' : '❄ Frys planen'}</button>
    <h4 class="sub">🚗 Kørselsregnskab</h4><div class="hint">Valgfrit. Angiv en typisk køretur i km, så regnes gennemførte ture pr. chauffør om til kilometer. 0 = ingen kilometer.</div>
    <form class="form" data-form="km"><div class="row"><label>Km pr. tur<input name="km" type="number" min="0" max="500" value="${D.team.km || 0}"></label><button class="small">Gem</button></div></form>
    <button type="button" data-act="economy">Vis kørselsregnskab</button>${S.econ ? econHTML() : ''}
    <h4 class="sub">📦 Eksport og næste sæson</h4><div class="hint">Eksporten er en CSV-fil med børn, forældre, biler og ture (åbnes i Excel).</div>
    <button type="button" data-act="export">Download CSV</button>
    <form class="form spaced" data-form="copyseason"><div class="hint">Opret en ny aktivitet med samme børn, medlemmer, dage og tider. Biler kopieres ikke.</div>
      <label>Navn på ny aktivitet<input name="name" value="${esc(D.team.name)} – næste sæson" maxlength="60" required></label>
      <div class="row"><label>År<input name="year" type="number" min="2000" max="2100" value="${wkYear(S.week) + 1}" required></label>
      <label>Uger (fx 10-12, 15)<input name="weeks" placeholder="10-12, 15" required></label></div><button class="primary">Opret næste sæson</button></form>`;
  return panel('p-set', '⚙️ Aktivitetens indstillinger', h);
}
function statsPanel(){
  const st = S.stats;
  return panel('p-stats', '📊 Overblik og kørselsoversigt', (isTeamAdmin() ? dashboardHTML(S.data) : '') + `<div class="hint">Alle uger</div><table class="t"><tr><th>Chauffør</th><th class="r">Ture</th><th class="r">Børn kørt</th></tr>` +
    st.drivers.map(d => `<tr><td>${esc(d.name)}</td><td class="r">${d.driven}</td><td class="r">${d.carried}</td></tr>`).join('') + `</table>
    <table class="t"><tr><th>Barn</th><th class="r">Gange med i bil</th></tr>` +
    st.children.map(c => `<tr><td>${esc(c.name)}</td><td class="r">${c.rode}</td></tr>`).join('') + `</table>`);
}
function sidebarHTML(){
  const D = S.data;
  if (!D) return '';
  return `<div class="backdrop" data-act="togglesidebar"></div><aside class="sidebar" aria-label="Stamdata og indstillinger"><div class="sidehead"><strong>Børn, biler og indstillinger</strong><button type="button" class="x" data-act="togglesidebar" aria-label="Luk sidebjælken">✕</button></div>${kidsAndCarsPanel(D)}${membersPanel(D)}${isTeamAdmin() ? settingsPanel(D) : ''}${S.stats ? statsPanel() : ''}${isTeamAdmin() ? logPanel() : ''}</aside>`;
}

function teamHTML(){
  if (!S.teams.length) return `<main><div class="empty">Du er ikke tilknyttet nogen aktiviteter endnu.<br>Bed en administrator om at invitere dig.${S.me.is_admin ? '<br><br><button data-act="goadmin" class="primary">Gå til administration</button>' : ''}</div></main>`;
  if (!S.data) return `<main><div class="empty">Henter …</div></main>`;
  return `${S.sidebar ? sidebarHTML() : ''}<main>${weekHTML()}</main>`;
}

// ---------- vi henter hinanden ----------
const localISO = (add = 0) => { const d = new Date(); d.setDate(d.getDate() + add); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const fmtLiftDate = iso => { const d = new Date(iso + 'T00:00:00'); return d.toLocaleDateString('da-DK', {weekday: 'long', day: 'numeric', month: 'long'}); };
function liftCard(x){
  const mine = x.requester.id === S.me.id, drv = x.driver, iDrive = drv && drv.id === S.me.id;
  const who = mine ? 'Dig' : esc(x.requester.name);
  return `<div class="lift ${drv ? 'taken' : 'open'}"><div class="slothead"><h4>${x.leg === 'retur' ? '↩ Retur' : '➡️ Tur'} · kl. ${esc(x.time)}</h4>
    <span class="pill ${drv ? 'ok' : 'warn'}">${drv ? '✓ Har chauffør' : '⚠ Mangler chauffør'}</span></div>
    <div><strong>${esc(x.origin)} → ${esc(x.dest)}</strong></div>
    <div class="hint">${who} · ${x.pax} person${x.pax > 1 ? 'er' : ''}${mine ? '' : ' · ' + phoneLink(x.requester.phone)}</div>
    ${x.note ? `<div class="hint">${esc(x.note)}</div>` : ''}
    ${drv ? `<div class="hint">Kører: ${iDrive ? 'dig' : esc(drv.name) + ' · ' + phoneLink(drv.phone)}</div>` : ''}
    <div class="btns">${!mine && !drv ? `<button type="button" class="primary" data-act="liftake" data-id="${x.id}">Tag turen</button>` : ''}
      ${iDrive ? `<button type="button" data-act="lifrelease" data-id="${x.id}">Kan alligevel ikke</button>` : ''}
      ${mine || isTeamAdmin() ? `<button type="button" class="danger" data-act="lifcancel" data-id="${x.id}" data-pair="${x.pair}">Slet</button>` : ''}</div></div>`;
}
function liftsHTML(){
  const L = S.lifts;
  if (!S.teams.length) return `<div class="card empty">Du er ikke med i nogen aktiviteter endnu.</div>`;
  const byDate = {};
  (L ? L.lifts : []).forEach(x => (byDate[x.date] = byDate[x.date] || []).push(x));
  const open = L ? L.lifts.filter(x => !x.driver && x.requester.id !== S.me.id).length : 0;
  return `<div class="pagehead"><div><h2>🤝 Vi henter hinanden</h2>
    <div class="sub">Voksne, der ønsker at blive kørt fra A til B – og andre, der vil tage en tur.</div></div>
    ${S.teams.length > 1 ? `<select aria-label="Aktivitet" data-act-change="liftteam">${S.teams.map(t => `<option value="${t.id}"${t.id === S.teamId ? ' selected' : ''}>${esc(t.name)}</option>`).join('')}</select>` : `<strong>${esc(team().name)}</strong>`}</div>
  <div class="card"><label class="check"><input type="checkbox" data-act-change="liftsub" ${L && L.subscribed ? 'checked' : ''}> Abonnér: send mig en mail, når nogen ønsker en tur i denne aktivitet</label>
    <p class="hint">Mails indeholder aldrig telefonnumre. Kontaktoplysninger vises kun her i appen for medlemmer.</p></div>
  <div class="card"><h3>Ønsk en tur</h3><form class="form" data-form="liftnew">
    <div class="row"><label>Fra<input name="origin" maxlength="80" placeholder="fx Virring Hallen" required></label><label>Til<input name="dest" maxlength="80" placeholder="fx Aarhus H" required></label></div>
    <div class="row"><label>Dato<input name="date" type="date" min="${localISO()}" value="${localISO(1)}" required></label><label>Tidspunkt<input name="time" type="time" required></label>
      <label>Antal personer<input name="pax" type="number" min="1" max="6" value="1"></label></div>
    <label class="check"><input type="checkbox" name="roundtrip" data-act-change="liftrt"> Jeg vil også køres hjem igen (tur/retur)</label>
    <div class="row" id="rt-row" hidden><label>Returdato<input name="return_date" type="date" min="${localISO()}" value="${localISO(1)}"></label><label>Tidspunkt for retur<input name="return_time" type="time"></label></div>
    <label>Bemærkning (valgfri)<input name="note" maxlength="200" placeholder="fx har kuffert med"></label>
    <button class="primary">Send ønske</button></form></div>
  <h3>Kommende ture ${open ? `<span class="tag warn">${open} mangler chauffør</span>` : ''}</h3>` +
  (!L ? '<p class="muted">Henter …</p>' : !L.lifts.length ? '<div class="card empty">Ingen ønsker lige nu.</div>' :
    Object.keys(byDate).sort().map(d => `<h4 class="sub">${esc(fmtLiftDate(d))}</h4><div class="liftgrid">${byDate[d].map(liftCard).join('')}</div>`).join(''));
}

// ---------- konto ----------
function accountHTML(){
  return `<div class="card"><h2>Min konto</h2><p class="hint">${esc(S.me.email)}</p>
    ${S.me.phone ? '' : '<div class="error">Tilføj dit telefonnummer for at komme videre – så de andre forældre kan kontakte dig om kørsel.</div>'}
    <form class="row" data-form="account"><label>Navn<input name="name" value="${esc(S.me.name)}" maxlength="60" required></label>
    <label>Telefonnummer<input name="phone" type="tel" autocomplete="tel" value="${esc(fmtPhone(S.me.phone))}" placeholder="12 34 56 78" required></label><button class="primary">Gem</button></form>
    <p class="hint">Navn og telefonnummer vises for medlemmer af de aktiviteter, du er med i.</p></div>
  <div class="card"><h2>Udseende</h2><label class="row"><span>Visning<select data-act-change="theme" aria-label="Udseende">${['system', 'light', 'dark'].map(m =>
      `<option value="${m}"${S.theme === m ? ' selected' : ''}>${THEME_ICON[m]} ${THEME_LABEL[m]}</option>`).join('')}</select></span></label>
    <p class="hint">Automatisk følger din enheds indstilling. Valget gemmes i denne browser.</p></div>
  <div class="card"><h2>Påmindelser og kalender</h2>
    <label class="check"><input type="checkbox" data-act-change="remind" ${S.me.remind ? 'checked' : ''}> Send mig en mail aftenen før, når jeg eller mit barn skal køre, eller en kørsel mangler chauffør</label>
    <p class="hint">Vigtige mails om aflysninger og børn, der ikke mødte op, kan ikke slås fra.</p>
    <p>${S.me.calendar ? 'Du har et kalenderlink (det vises kun, når det oprettes).' : 'Du har ikke noget kalenderlink.'}</p>
    ${S.calUrl ? `<div class="linkbox"><div>Føj dette link til din kalender (abonnement). Gem det nu – det vises ikke igen:</div><div>${esc(S.calUrl)}</div>
      <div><button type="button" data-act="copy" data-text="${esc(S.calUrl)}">Kopiér link</button></div></div>` : ''}
    <div class="btns"><button type="button" class="primary" data-act="calmake">${S.me.calendar ? 'Nyt kalenderlink (det gamle stopper)' : 'Opret kalenderlink'}</button>
    ${S.me.calendar ? '<button type="button" data-act="calrevoke">Slet kalenderlink</button>' : ''}</div>
    <p class="hint">Kalenderen viser kun de ture, du kører, og dine børns ture – uden telefonnumre og børnenavne. Alle med linket kan se den, så del det ikke.</p></div>
  <div class="card"><h2>Børn og biler</h2><p class="hint">Dine børn og biler opretter du én gang i sidebjælken i ugeplanen.</p>
    <button type="button" class="primary" data-act="gocars">Gå til børn og biler</button></div>
  <div class="card"><h2>Skift adgangskode</h2><form class="form" data-form="password">
    <label>Nuværende adgangskode<input name="current" type="password" autocomplete="current-password" required></label>
    <label>Ny adgangskode (mindst 8 tegn)<input name="new" type="password" minlength="8" autocomplete="new-password" required></label>
    <button class="primary">Skift adgangskode</button></form></div>`;
}

// ---------- administration ----------
function backupCard(b){
  const bad = !b.ok && b.error || b.stale;
  const when = b.last ? new Date(b.last * 1000).toLocaleString('da-DK') : 'aldrig';
  return `<div class="card"><h2>Backup</h2><div class="${bad ? 'error' : 'callout'}">${bad ? '⚠ ' : '✓ '}Seneste backup: ${esc(when)} · ${b.files} filer${b.copy_dir ? ' · kopi på ekstern placering' : ''}${b.error ? ' · Fejl: ' + esc(b.error) : ''}</div>
    <p class="hint">Daglig backup kontrolleres automatisk (integritetstjek). ${b.copy_dir ? '' : 'Sæt BACKUP_COPY_DIR for at gemme en kopi uden for databasens volumen.'}</p></div>`;
}
function adminHTML(){
  const A = S.admin;
  if (!A) return `<div class="empty">Henter …</div>`;
  return `${A.mail_configured ? '' : '<div class="error">Mail er ikke sat op på serveren – invitationslinks skal sendes manuelt (de vises her).</div>'}
  <div class="card"><h2>Aktiviteter</h2><table class="t"><tr><th>Navn</th><th>Uger</th><th class="r">Medlemmer</th><th class="r">Børn</th><th></th></tr>` +
    A.teams.map(t => `<tr><td>${esc(t.name)}${t.archived_at ? ` <span class="tag warn">Arkiveret ${esc(t.archived_at)}</span>` : t.ended ? ' <span class="tag warn">Afsluttet</span>' : ''}</td><td>${esc(periodText(t.weeks))}</td><td class="r">${t.members}</td><td class="r">${t.children}</td>
      <td class="r"><button type="button" class="small" data-act="archive" data-id="${t.id}" data-v="${t.archived_at ? 0 : 1}">${t.archived_at ? 'Gendan' : 'Arkivér'}</button> <button type="button" class="x" title="Slet aktivitet" data-act="delteam" data-id="${t.id}" data-name="${esc(t.name)}">✕</button></td></tr>`).join('') + `</table>
    <p class="hint">En arkiveret aktivitet er skjult for alle medlemmer.${A.retention_days ? ` Børn, biler og log slettes automatisk ${A.retention_days} dage efter arkivering.` : ' Automatisk sletning er slået fra.'} Arkivér aktiviteter, når sæsonen er slut.</p>
    <h3>Ny aktivitet</h3>
    <form class="form" data-form="newteam"><label>Navn<input name="name" maxlength="60" required placeholder="fx Fodboldskole U11"></label>
      <div class="hint">Ugedage med samkørsel</div><div class="chips">` + DAYS.map((d, i) => `<label class="check"><input type="checkbox" name="d${i}" ${i < 5 ? 'checked' : ''}> ${d}</label>`).join('') + `</div>
      <div class="row"><label>År<input name="year" type="number" min="2000" max="2100" value="${new Date().getFullYear()}" required></label>
      <label>Uger aktiviteten kører (fx 10-12, 15)<input name="weeks" placeholder="10-12, 15" required></label></div>
      <button class="primary">Opret aktivitet</button></form>
    <p class="hint">Du bliver selv administrator for aktiviteten. Flere år kan tilføjes bagefter i aktivitetens indstillinger. Administratorer ser kun en aktivitets indhold, hvis de er medlem.</p></div>
  ${backupCard(A.backup)}
  <div class="card"><h2>Invitér bruger</h2><form class="form" data-form="admininvite">
    <div class="row"><label>E-mail<input name="email" type="email" required></label><label>Navn (valgfrit)<input name="name" maxlength="60"></label></div>
    <div class="row"><label>Aktivitet<select name="team_id"><option value="">(ingen aktivitet endnu)</option>${A.teams.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join('')}</select></label>
    <label>Rolle i aktiviteten<select name="role"><option value="member">Medlem</option><option value="admin">Aktivitetsadmin</option></select></label></div>
    <label class="check"><input type="checkbox" name="is_admin"> Gør til administrator for hele systemet</label>
    <button class="primary">Send invitation</button></form>${linkBox(S.link)}
    <p class="hint">Findes e-mailen allerede, bliver brugeren blot tilføjet til aktiviteten.</p></div>
  <div class="card"><h2>Brugere (${A.users.length})</h2><table class="t"><tr><th>Bruger</th><th>Aktiviteter</th><th></th></tr>` +
    A.users.map(u => `<tr><td>${esc(u.name || '–')}<div class="hint">${esc(u.email)}${u.phone ? ' · ' + esc(fmtPhone(u.phone)) : ''}</div>
      ${u.is_admin ? '<span class="tag">Admin</span> ' : ''}${u.invited ? '<span class="tag warn">Inviteret</span> ' : ''}${u.active ? '' : '<span class="tag warn">Deaktiveret</span>'}</td>
      <td><div class="chips">${u.teams.map(t => `<span class="chip">${esc(t.name)}${t.role === 'admin' ? ' ★' : ''}<button type="button" class="x" title="Fjern fra aktiviteten" data-act="admrmmember" data-team="${t.id}" data-uid="${u.id}">×</button></span>`).join('')}</div></td>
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
      : `<p class="muted">Ingen forældre er knyttet til barnet endnu. Forældre markerer deres børn under “Børn og biler”.</p>`) +
    `</div></div>`;
}

// ---------- ramme ----------
function headerHTML(){
  let nav = '', toggle = '';
  if (S.view === 'team' && S.teams.length){
    const sun = dayDate(S.week, 6);
    toggle = `<button type="button" class="iconbtn" data-act="togglesidebar" aria-expanded="${S.sidebar}" aria-label="${S.sidebar ? 'Skjul' : 'Vis'} sidebjælken" title="Børn, biler, medlemmer og indstillinger">☰</button>`;
    nav = `${S.teams.length > 1 ? `<select aria-label="Aktivitet" data-act-change="team">${S.teams.map(t => `<option value="${t.id}"${t.id === S.teamId ? ' selected' : ''}>${esc(t.name)}</option>`).join('')}</select>` : `<strong class="actname">${esc(team().name)}</strong>`}
      <div class="weeknav"><button type="button" data-act="prev" aria-label="Forrige uge">‹</button>
      <div class="label">Uge ${wkNum(S.week)}<small>${fmtDay(weekMonday(S.week))} – ${fmtDay(sun)} ${sun.getUTCFullYear()}</small></div>
      <button type="button" data-act="next" aria-label="Næste uge">›</button>
      <button type="button" data-act="golifts" title="Voksne, der ønsker at blive kørt fra A til B">🤝 Vi henter hinanden</button>
      ${teamWeeks().length ? '<button type="button" data-act="start" title="Gå til aktivitetens første uge">Start</button>' : ''}</div>`;
  } else if (S.view !== 'team') nav = `<button type="button" data-act="gohome">← Tilbage til ugeplan</button>`;
  return `<header>${toggle}<h1 data-act="gohome" title="Samkørsel"><img src="/logo-reverse.svg" alt="SAEM"></h1><span class="appname">Samkørsel</span>${nav}<div class="spacer usermenu"><span class="hint">${esc(S.me.name || S.me.email)}</span>
    <button type="button" class="iconbtn" data-act="theme" title="Udseende: ${THEME_LABEL[S.theme]} (tryk for at skifte)" aria-label="Skift udseende. Nu: ${THEME_LABEL[S.theme]}">${THEME_ICON[S.theme]}</button>
    <button type="button" data-act="goacct">Konto</button>${S.me.is_admin ? '<button type="button" data-act="goadmin">Administration</button>' : ''}
    <button type="button" data-act="logout">Log ud</button></div></header>`;
}
function render(){
  if (S.me && !S.me.phone && S.view === 'team') S.view = 'account';
  const y = window.scrollY, sb = document.querySelector('.sidebar'), sbTop = sb ? sb.scrollTop : 0;
  let h;
  if (S.view === 'login') h = loginHTML();
  else if (S.view === 'accept') h = acceptHTML();
  else h = headerHTML() + (S.view === 'team' ? teamHTML() : `<main>${S.view === 'account' ? accountHTML() : S.view === 'lifts' ? liftsHTML() : adminHTML()}</main>`);
  if (S.modal && S.view === 'team') h += modalHTML();
  if (S.version && S.view !== 'login' && S.view !== 'accept') h += `<footer class="foot">Samkørsel v${esc(S.version)} · Kode: MIT-licens · Design © SAEM</footer>`;
  $('#app').innerHTML = h;
  const nsb = document.querySelector('.sidebar');
  if (nsb) nsb.scrollTop = sbTop;
  window.scrollTo(0, y);
  if (S.me) setHash();
}

// ---------- hændelser ----------
async function goView(v){ S.view = v; S.link = null; try { await refresh(); } catch(e){ toast(e.message); } render(); }
const confirmed = m => confirm(m);
document.addEventListener('toggle', e => {
  const k = e.target.dataset && e.target.dataset.key;
  if (k) e.target.open ? openKeys.add(k) : openKeys.delete(k);
}, true);
const goWeek = w => { S.week = w; return act(() => Promise.resolve()); };
const allocMsg = r => toast(r.placed ? `${r.placed} placeret${r.missing ? `, ${r.missing} mangler stadig plads` : ''}` :
  (r.missing ? `Ingen kunne placeres – ${r.missing} mangler plads (ingen ledige pladser)` : 'Alle med behov har allerede plads'), !r.missing);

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
    case 'golifts': S.lifts = null; return goView('lifts');
    case 'liftake': return act(() => api('POST', `/api/teams/${t}/lifts/${d.id}/take`, {}), 'Turen er din – den, der ønsker den, har fået besked');
    case 'lifrelease': if (confirmed('Frigiv turen? Den, der ønsker den, får besked, og turen bliver åben igen.')) act(() => api('POST', `/api/teams/${t}/lifts/${d.id}/release`, {}), 'Turen er åben igen'); return;
    case 'lifcancel': {
      const sibs = (S.lifts ? S.lifts.lifts : []).filter(x => x.pair === d.pair).length > 1;
      const both = sibs && confirmed('Slet både tur og retur?\n\nOK = slet begge.\nAnnullér = vælg derefter, om kun denne tur skal slettes.');
      if (both || confirmed('Slet kun denne tur? Chaufføren får besked.')) act(() => api('DELETE', `/api/teams/${t}/lifts/${d.id}${both ? '?pair=1' : ''}`), 'Slettet');
      return;
    }
    case 'gocars': S.sidebar = true; store.set('sk_sidebar', '1'); openKeys.add('p-kids');
      return goView('team').then(() => { const el = document.querySelector('[data-key="p-kids"]'); if (el) el.scrollIntoView({block: 'start'}); });
    case 'togglesidebar': S.sidebar = !S.sidebar; store.set('sk_sidebar', S.sidebar ? '1' : '0'); return render();
    case 'theme': setTheme(nextTheme(S.theme)); return render();
    case 'forgot': S.forgot = true; return render();
    case 'back': S.forgot = false; return render();
    case 'logout': return api('POST', '/api/logout').finally(() => { S.me = null; S.view = 'login'; S.msg = ''; history.replaceState(null, '', location.pathname); render(); });
    case 'prev': return goWeek(shiftWeek(S.week, -1));
    case 'next': return goWeek(shiftWeek(S.week, 1));
    case 'start': { const w = startWeek(teamWeeks()); if (w) return goWeek(w); return; }
    case 'copy': return navigator.clipboard.writeText(d.text).then(() => toast('Link kopieret', true), () => toast('Kunne ikke kopiere – markér linket manuelt'));
    case 'dismisslink': S.link = null; return render();
    case 'alloc': return act(async () => allocMsg(await api('POST', `/api/teams/${t}/allocate`, {week: S.week, day: +d.day, dir: d.dir})));
    case 'allocweek': return act(async () => allocMsg(await api('POST', `/api/teams/${t}/allocate`, {week: S.week})));
    case 'rstatus': return act(() => api('POST', `/api/teams/${t}/cars/${d.car}/riders/${d.child}/status`, {status: d.status}));
    case 'archive': if (d.v === '0' || confirmed('Arkivér aktiviteten? Den skjules for alle medlemmer og slettes automatisk efter opbevaringsfristen.'))
      act(() => api('POST', `/api/admin/teams/${d.id}/archive`, {archived: d.v === '1'}), d.v === '1' ? 'Arkiveret' : 'Gendannet'); return;
    case 'economy': return act(async () => { S.econ = await api('GET', `/api/teams/${t}/economy`); });
    case 'freeze': return act(() => api('POST', `/api/teams/${t}/freeze`, {frozen: d.v === '1'}), d.v === '1' ? 'Planen er frosset – medlemmerne har fået besked' : 'Planen er åbnet');
    case 'dismissbulk': S.bulk = null; return render();
    case 'calmake': return act(async () => { S.calUrl = (await api('POST', '/api/calendar', {})).url; }, 'Kalenderlink oprettet');
    case 'calrevoke': if (confirmed('Slet kalenderlinket? Kalendere, der abonnerer på det, holder op med at virke.')) act(async () => { await api('DELETE', '/api/calendar'); S.calUrl = null; }); return;
    case 'export': return act(async () => {
      const r = await api('GET', `/api/teams/${t}/export`);
      const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['\ufeff' + r.csv], {type: 'text/csv;charset=utf-8'}));
      a.download = r.filename; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    case 'noneed': return act(() => api('POST', `/api/teams/${t}/needs`, {child_id: +d.child, week: S.week, day: +d.day, dir: d.dir, needed: false}));
    case 'copyweek': return navigator.clipboard.writeText(weekText()).then(() => toast('Ugens plan er kopieret – indsæt den fx i jeres beskedgruppe', true), () => toast('Kunne ikke kopiere'));
    case 'copyprev': return act(async () => {
      const r = await api('POST', `/api/teams/${t}/copy-week`, {from: shiftWeek(S.week, -1), to: S.week});
      toast(r.copied ? `${r.copied} bil${r.copied > 1 ? 'er' : ''} kopieret fra forrige uge` : 'Ingen biler at kopiere fra forrige uge', !!r.copied);
    });
    case 'resettime': return act(() => api('POST', `/api/teams/${t}/times/week`, {week: S.week, day: +d.day, dir: d.dir, time: ''}), 'Tid nulstillet');
    case 'gowk': return goWeek(d.week);
    case 'addthisweek': return saveWeeks([...S.data.team.weeks, {from: S.week, to: S.week}]);
    case 'delrange': return saveWeeks(S.data.team.weeks.filter((_, i) => i !== +d.i));
    case 'delcar': if (confirmed('Aflys denne bil? Børnene flyttes til andre biler, hvis der er plads, og berørte forældre får besked på mail.'))
      act(async () => { const r = await api('DELETE', `/api/teams/${t}/cars/${d.id}`);
        if (r.moved || r.missing) toast(`${r.moved} flyttet til anden bil${r.missing ? `, ${r.missing} mangler nu plads` : ''}`, !r.missing); }); return;
    case 'delrider': return act(() => api('DELETE', `/api/teams/${t}/cars/${d.car}/riders/${d.child}`));
    case 'delchild': if (confirmed(`Fjern ${d.name} fra aktiviteten?`)) act(() => api('DELETE', `/api/teams/${t}/children/${d.id}`)); return;
    case 'delmember': {
      const self = d.self === '1';
      if (confirmed(self ? 'Forlad aktiviteten? Dine biler i aktiviteten fjernes.' : 'Fjern medlemmet fra aktiviteten? Medlemmets biler i aktiviteten fjernes.'))
        act(() => api('DELETE', `/api/teams/${t}/members/${d.uid}`)); return;
    }
    case 'delvehicle': if (confirmed(`Slet ${d.name}? Den fjernes også fra alle ugeplaner.`)) act(() => api('DELETE', '/api/vehicles/' + d.id)); return;
    case 'delteam': if (confirmed(`Slet aktiviteten ${d.name} med alle børn og biler? Det kan ikke fortrydes.`)) act(() => api('DELETE', '/api/admin/teams/' + d.id)); return;
    case 'deluser': if (confirmed(`Slet ${d.name}? Det kan ikke fortrydes.`)) act(() => api('DELETE', '/api/admin/users/' + d.id)); return;
    case 'admrmmember': if (confirmed('Fjern brugeren fra aktiviteten?')) act(() => api('DELETE', `/api/teams/${d.team}/members/${d.uid}`)); return;
    case 'useractive': return act(() => api('POST', '/api/admin/users/' + d.id, {active: d.v === '1'}));
    case 'useradmin': return act(() => api('POST', '/api/admin/users/' + d.id, {is_admin: d.v === '1'}));
    case 'userlink': return act(async () => {
      const u = S.admin.users.find(x => x.id === +d.id);
      S.link = {...await api('POST', `/api/admin/users/${d.id}/link`), email: u.email};
    });
  }
});

document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  if (S.modal){ S.modal = null; render(); }
  else if (S.sidebar && S.view === 'team'){ S.sidebar = false; store.set('sk_sidebar', '0'); render(); }
});
document.addEventListener('change', e => {
  const el = e.target;
  if (el.dataset.actChange === 'team'){ S.teamId = +el.value; S.week = smartWeek(teamWeeks()); return act(() => Promise.resolve()); }
  if (el.dataset.actChange === 'role') return act(() => api('POST', `/api/teams/${S.teamId}/members/${el.dataset.uid}`, {role: el.value}));
  if (el.dataset.actChange === 'liftteam'){ S.teamId = +el.value; store.set('sk_team', String(S.teamId)); S.lifts = null; return act(() => Promise.resolve()); }
  if (el.dataset.actChange === 'liftsub') return act(() => api('POST', `/api/teams/${S.teamId}/lifts/subscribe`, {subscribed: el.checked}), el.checked ? 'Du får mail om nye ønsker' : 'Abonnement slået fra');
  if (el.dataset.actChange === 'liftrt'){ const r = $('#rt-row'); if (r) r.hidden = !el.checked; return; }
  if (el.dataset.actChange === 'importfile'){
    const file = el.files && el.files[0];
    if (!file) return;
    if (file.size > 15000) return toast('Filen er for stor (højst ca. 15 KB)');
    const reader = new FileReader();
    reader.onload = () => { const ta = el.form.querySelector('textarea'); if (ta) ta.value = String(reader.result || ''); };
    reader.readAsText(file);
    return;
  }
  if (el.dataset.actChange === 'seat') return act(() => api('POST', `/api/teams/${S.teamId}/children/${el.dataset.id}/seat`, {needs_seat: el.checked}), 'Gemt');
  if (el.dataset.actChange === 'absent') return act(async () => {
    const r = await api('POST', `/api/teams/${S.teamId}/absence`, {child_id: +el.dataset.id, week: S.week, absent: el.checked});
    if (r.removed) toast(`Taget ud af ${r.removed} bil${r.removed > 1 ? 'er' : ''} – chaufførerne har fået besked`, true);
  });
  if (el.dataset.actChange === 'remind') return act(() => api('POST', '/api/account', {name: S.me.name, phone: S.me.phone, remind: el.checked}), 'Gemt');
  if (el.dataset.actChange === 'theme'){ setTheme(el.value); return render(); }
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
    case 'addneed': return act(() => api('POST', `/api/teams/${t}/needs`, {child_id: +v.child, week: S.week, day: +d.day, dir: d.dir, needed: true}));
    case 'teamtimes': return act(() => api('POST', `/api/teams/${t}/times`, {times: Object.keys(v)
      .filter(k => /^t\d-(aflever|hent)$/.test(k) && v[k]).map(k => ({day: +k[1], dir: k.slice(3), time: v[k]}))}), 'Tider gemt');
    case 'weektime': return act(() => api('POST', `/api/teams/${t}/times/week`, {week: S.week, day: +d.day, dir: d.dir, time: v.time}), 'Tid gemt');
    case 'addweeks': {
      let add;
      try { add = parseWeekInput(v.year, v.weeks); } catch(err){ return toast(err.message); }
      return saveWeeks([...S.data.team.weeks, ...add]);
    }
    case 'addchildren': return act(() => api('POST', `/api/teams/${t}/children`, {names: v.names}));
    case 'invite': return act(async () => { S.link = {...await api('POST', `/api/teams/${t}/invite`, v), email: v.email}; });
    case 'liftnew': return act(async () => {
      const body = {origin: v.origin, dest: v.dest, date: v.date, time: v.time, pax: v.pax, note: v.note};
      if ('roundtrip' in v){ body.return_date = v.return_date; body.return_time = v.return_time; if (!v.return_time) throw new Error('Skriv tidspunkt for returen'); }
      await api('POST', `/api/teams/${t}/lifts`, body); f.reset();
    }, 'Dit ønske er sendt');
    case 'childaddr': return act(() => api('POST', `/api/teams/${t}/children/${d.id}/address`, {address: v.address}), 'Adresse gemt');
    case 'importkids': return act(async () => { S.imported = await api('POST', `/api/teams/${t}/children-import`, {text: v.text}); }, 'Importeret');
    case 'transfer': if (confirmed('Overdrag administratorrollen? Du bliver almindeligt medlem af aktiviteten.')) act(() => api('POST', `/api/teams/${t}/transfer`, {user_id: +v.user_id}), 'Rollen er overdraget'); return;
    case 'km': return act(() => api('POST', `/api/teams/${t}/km`, {km: +v.km || 0}), 'Gemt');
    case 'invitemany': return act(async () => { S.bulk = (await api('POST', `/api/teams/${t}/invite-many`, {emails: v.emails, role: 'member'})).results; });
    case 'copyseason': {
      let weeks;
      try { weeks = parseWeekInput(v.year, v.weeks); } catch(err){ return toast(err.message); }
      return act(async () => {
        const r = await api('POST', `/api/teams/${t}/copy-season`, {name: v.name, weeks});
        await loadMe(); S.teamId = r.id; S.week = smartWeek(teamWeeks());
      }, 'Ny aktivitet oprettet – børn og medlemmer er kopieret');
    }
    case 'teamsettings': return act(() => api('POST', `/api/teams/${t}`, {name: v.name,
      days: DAYS.map((_, i) => i).filter(i => 'd' + i in v)}), 'Gemt');
    case 'account': return act(() => api('POST', '/api/account', {name: v.name, phone: v.phone}), 'Gemt');
    case 'vehicle': return act(() => api('POST', '/api/vehicles', {id: d.id || undefined, name: v.name, capacity: v.capacity, seat_kits: v.seat_kits}), d.id ? 'Gemt' : 'Bil oprettet');
    case 'password': return act(async () => { await api('POST', '/api/password', {current: v.current, new: v.new}); f.reset(); }, 'Adgangskode skiftet');
    case 'newteam': {
      let weeks;
      try { weeks = parseWeekInput(v.year, v.weeks); } catch(err){ return toast(err.message); }
      const days = DAYS.map((_, i) => i).filter(i => 'd' + i in v);
      if (!days.length) return toast('Vælg mindst én ugedag');
      return act(() => api('POST', '/api/admin/teams', {name: v.name, days, weeks}), 'Aktivitet oprettet');
    }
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
    if (!S.vehicles.length) openKeys.add('p-kids');  // første gang: børn og biler er åbne, så man kan komme i gang
    await refresh();
  } catch(e){ S.view = 'login'; S.me = null; }
  render();
}
boot();
