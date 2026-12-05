// A guest's private page: where they stand, who they're shopping for, AI ideas, their socks
// for the elves, editing their answers, and one candle in the sky that isn't lit.
import {$, api, at, burst, copy, hostVerb, day, esc, fragment, freeElves, isKept, keepHtml, markKept, money, otherRoles, reduce, remember, siteUrl, SOCK, setup, shake, sockLine, toast, when, wireKeep} from './common.js';
import {avoidHtml, pairsHtml, pensieveView, promptsHtml, readProfile, relHtml, shopsHtml, slidersHtml} from './letter.js';

const candle = setup({unlit: true});
const link = fragment();
let data = null;

const call = (method, path, body) => api(method, path, {body, link});

function notice(title, text) {
  $('notice-h').textContent = title;
  $('notice-p').textContent = text;
  $('notice').hidden = false;
  $('app').hidden = true;
}

async function load() {
  if (!link) { notice('This link is missing its key', 'Open the full private link you got when you sent your letter.'); return; }
  try { data = await call('GET', '/me'); }
  catch (e) {
    notice(e.status === 401 ? "This link doesn't work any more" : "We couldn't open your page",
      e.status === 401 ? 'It may have been mistyped, or the host took you off the list. Ask your host if you think that is wrong.' : e.message);
    return;
  }
  render();
  fillEdit();
  if (data.secret) candle?.classList.add('lit');
}

function render() {
  const ev = data.event, me = data.me;
  document.title = `${ev.title} · Your page`;
  remember({kind: 'guest', slug: ev.slug, title: ev.title, name: me.name, url: location.href});
  if (!document.querySelector('.roles')) otherRoles(ev.slug, location.href);
  $('kicker').textContent = `${me.name}'s page`;
  $('title').textContent = ev.title;
  $('facts').innerHTML = [`Event: ${at(ev.partyAt, ev.tz)}`, `At ${ev.where}`, `Gifts up to ${money(ev.budget, ev.currency)}`]
    .map(f => `<li>${esc(f)}</li>`).join('') + (ev.notes ? `<li>${esc(ev.notes)}</li>` : '');
  $('app').hidden = false;
  renderKeep();
  renderStatus();
  renderGiving();
  renderSocks();
}

const drawLine = ev => ev.drawAt
  ? `The elves draw names on ${esc(when(ev.drawAt, ev.tz))}.`
  : `The elves draw names once sign-ups close on ${esc(day(ev.closeAt, ev.tz))}.`;

// Until they've saved this page's address somewhere, remind them: it's the only way back in.
function renderKeep() {
  const card = $('keep-card'), url = location.href, ev = data.event;
  if (isKept(url)) { card.hidden = true; return; }
  const after = ev.status === 'DRAWN' ? "it's where you see who you're shopping for" : "after the draw, it's where you'll see who you're shopping for";
  card.innerHTML = `<h2 id="keep-h">Keep this page's link</h2><p>This page's address is your key. It's the only way back in, and ${after}. Send it to yourself so it's easy to find.</p>${keepHtml(url, ev.title)}<p><button type="button" class="btn back sm" id="kept-already">I've already saved it</button></p>`;
  card.hidden = false;
  const done = () => { card.hidden = true; toast('Saved. Open it from there whenever you need this page.'); };
  wireKeep(card, url, ev.title, done);
  $('kept-already').addEventListener('click', () => { markKept(url); card.hidden = true; });
}

// A partner or friend who came as a +1 often expected to be in the swap. While sign-ups are open, say how.
const SWAPPERS = ['Partner', 'Friend'];
function swapNote(ev, me, fam) {
  const maybe = fam.filter(f => SWAPPERS.includes(f.rel));
  if (ev.status !== 'OPEN' || me.status === 'REJECTED' || !maybe.length) return '';
  const names = maybe.map(f => esc(f.name)).join(' and '), host = esc(ev.hostName);
  return `<div class="banner"><p><b>Did you want ${names} to swap gifts too?</b> +1s come along but aren't in the draw. To swap, they ${maybe.length === 1 ? 'just send' : 'each send'} their own letter before sign-ups close on ${esc(day(ev.closeAt, ev.tz))}.</p>`
    + `<p>${ev.listOnly ? `Ask ${host} to add ${maybe.length === 1 ? 'their name' : 'their names'} to the guest list, then send` : 'Send'} the invite, and ask ${host} to take ${names} off as your +1.</p>`
    + `<p class="btns"><button type="button" class="btn next sm" data-invite>Send them the invite</button></p></div>`;
}

function renderStatus() {
  const ev = data.event, me = data.me;
  const fam = me.family.filter(f => f.status === 'APPROVED' || f.status === 'PENDING');
  const famLine = fam.length ? `<p>Your +1s coming along (not in the draw: ${esc(ev.hostName)} ${hostVerb(ev.hostName, 'gets', 'get')} them a gift): ${fam.map(f => `${esc(f.name)}${f.rel ? ` (${esc(f.rel.toLowerCase())})` : ''}`).join(', ')}.</p>${swapNote(ev, me, fam)}` : '';
  let h, p;
  if (me.status === 'PENDING') {
    h = `Your letter is with ${esc(ev.hostName)}`;
    p = `<p>Once they let you in, this page says so. ${drawLine(ev)}</p>${famLine}`;
  } else if (me.status === 'REJECTED') {
    h = "Not this time";
    p = `<p>${esc(ev.hostName)} couldn't fit you in this year. Your answers will be deleted after the party.</p>`;
  } else if (ev.status !== 'DRAWN') {
    h = "You're in!";
    p = `<p>${drawLine(ev)} Come back then to see who you're shopping for.</p>${famLine}`;
  } else if (!data.giving.length) {
    h = "You're in!";
    p = `<p>You joined after the elves drew names. ${esc(ev.hostName)} will draw again to include you, so check back soon.</p>`;
  } else {
    h = 'The elves have drawn';
    p = `<p>Find a gift up to ${esc(money(ev.budget, ev.currency))} and bring it on ${esc(when(ev.partyAt, ev.tz))}. Keep it secret!</p>`;
  }
  $('status').innerHTML = `<h2>${h}</h2>${p}`;
}

$('status').addEventListener('click', async e => {
  if (!e.target.closest('[data-invite]')) return;
  const ev = data.event, url = `${siteUrl('join.html')}#${ev.slug}`;
  if (navigator.share) {
    try { await navigator.share({title: ev.title, text: `You're invited to ${ev.title}! Send your own letter here, so the elves draw you into the Secret Santa too.`, url}); return; }
    catch (ex) { if (ex.name === 'AbortError') return; }
  }
  await copy(url);
  toast('Invite link copied: send it to them');
});

// ---------- who you're shopping for ----------
const revealKey = g => `owlery:revealed:${data.event.slug}:${g.giverId}:${g.giftee.name}`;
const sealed = () => !data.progress.mine.steps.seal;
const seenHere = g => { try { return localStorage.getItem(revealKey(g)) === '1'; } catch { return false; } };

function ideasHtml(g) {
  if (!g.giftee.aiOk) return `<p class="muted small">${esc(g.giftee.name)} didn't ask for AI gift ideas, so it's you and their Pensieve.</p>`;
  const cached = g.ideas;
  const list = cached ? `<ol class="ideas">${cached.ideas.map((x, i) => `<li style="--i:${i}"><b>${esc(x.title)}</b> <small>${esc(x.why)}</small> <small>About ${esc(x.price)}</small></li>`).join('')}</ol>
    <p class="muted small">Ideas from Claude, an AI. Double-check prices and the Owl's warnings.</p>` : '';
  const left = cached ? cached.left : null;
  const button = cached
    ? (left > 0 ? `<button type="button" class="btn back sm" data-ideas data-fresh="1">Ask again (${left} left)</button>` : '<span class="muted small">No asks left. These are yours to keep.</span>')
    : '<button type="button" class="btn next" data-ideas>Ask the elves for gift ideas</button>';
  return `<h3>Gift ideas</h3>${list}<p class="btns">${button}</p><p class="err" id="ideas-err" aria-live="polite"></p>`;
}

function todoHtml() {
  const st = data.progress.mine.steps;
  return `<div class="todo"><h3>How's the shopping going?</h3><p class="muted small">Each tick earns the elves a sock. Your host sees how many socks you have, never who you have.</p>
    <label class="check"><input type="checkbox" data-step="found"${st.found ? ' checked' : ''}${st.wrapped ? ' disabled' : ''}><span>Found a gift</span></label>
    <label class="check"><input type="checkbox" data-step="wrapped"${st.wrapped ? ' checked' : ''}${st.found ? '' : ' disabled'}><span>Wrapped it</span></label>
    <p class="err" id="todo-err" aria-live="polite"></p></div>`;
}

function renderGiving() {
  const box = $('giving');
  const g = data.giving[0];
  if (!g) { box.hidden = true; return; }
  box.hidden = false;
  const sub = g.giftee.how ? `Knows ${esc(data.event.hostName)} from: ${esc(g.giftee.how.toLowerCase())}` : '';
  if (sealed()) {
    if (seenHere(g)) tick('seal', true, true);  // broke it here before the server heard: tell it now
    box.innerHTML = `<div class="giving"><div class="reveal"><p class="to">You are Secret Santa to…</p><p class="btns" style="justify-content:center;margin-top:14px"><button type="button" class="btn send" data-reveal>Break the seal</button></p></div></div>`;
    return;
  }
  box.innerHTML = `<div class="giving"><div class="reveal"><p class="to">You are Secret Santa to</p><p class="name">${esc(g.giftee.name)}</p><p class="sub">${sub}</p></div>${pensieveView(g.giftee.profile, data.schema)}${todoHtml()}${ideasHtml(g)}</div>`;
}

// Tick or untick a step. The server decides; the page shows what it says.
let ticking = false;
async function tick(step, done, quiet = false) {
  if (ticking) return;
  ticking = true;
  const before = data.progress.mine.socks;
  try {
    data = await call('POST', '/me/progress', {step, done});
    render();
    const gained = data.progress.mine.socks - before;
    if (!quiet && gained > 0) toast(`+1 sock for the elves (${data.progress.mine.socks} of ${data.progress.mine.max})`);
  } catch (ex) {
    if (!quiet) { renderGiving(); const err = $('todo-err'); if (err) shake(err, ex.message); else toast(ex.message); }
  } finally { ticking = false; }
}

$('giving').addEventListener('change', e => {
  const box = e.target.closest('[data-step]');
  if (box) { box.disabled = true; tick(box.dataset.step, box.checked); }
});

$('giving').addEventListener('click', async e => {
  const reveal = e.target.closest('[data-reveal]');
  if (reveal) {
    const g = data.giving[0];
    try { localStorage.setItem(revealKey(g), '1'); } catch { /* fine */ }
    burst(reveal, 26);
    setTimeout(() => tick('seal', true), reduce ? 0 : 250);
    return;
  }
  const ask = e.target.closest('[data-ideas]');
  if (!ask) return;
  const fresh = !!ask.dataset.fresh;
  ask.outerHTML = '<span class="thinking">An elf is fetching ideas <i></i><i></i><i></i></span>';
  try {
    data.giving[0].ideas = await call('POST', '/me/ideas', {fresh});
    renderGiving();
  } catch (ex) {
    renderGiving();
    const err = $('ideas-err');
    if (err) shake(err, ex.message);
  }
});

// ---------- socks for the elves ----------
const MY_STEPS = {letter: 'Sent your letter', answers: 'Answered every question', seal: 'Broke your seal', found: 'Found a gift', wrapped: 'Wrapped it'};

function renderSocks() {
  const box = $('socks'), me = data.me, pr = data.progress, mine = pr.mine;
  if (me.status === 'REJECTED' || me.status === 'REMOVED') { box.hidden = true; return; }
  box.hidden = false;
  const row = Object.entries(MY_STEPS).map(([k, l]) => `<li class="${mine.steps[k] ? 'got' : ''}">${SOCK()}<span>${l}</span></li>`).join('')
    + (mine.golden ? `<li class="got gold">${SOCK('gold')}<span>A golden sock</span></li>` : '');
  const next = !mine.steps.answers ? 'Answer every question in your Pensieve for the next one.'
    : data.event.status !== 'DRAWN' ? 'The next one comes when the elves draw names.'
    : !mine.steps.seal ? 'Break your seal for the next one.'
    : !mine.steps.found ? 'Tick "Found a gift" when you have one.'
    : !mine.steps.wrapped ? 'Tick "Wrapped it" when it\'s ready.' : 'Your line is full. Thank you!';
  box.innerHTML = `<h2 id="socks-h">Socks for the elves</h2>
    <p class="lede">The house-elves do all the work here, and they work for socks. Every step you finish earns them one. When every guest's line is full, the elves go free.</p>
    <ul class="mysocks">${row}</ul>
    <p class="muted small">You've earned ${mine.socks} of ${mine.max}. ${next}</p>
    ${me.status === 'APPROVED' && pr.party.guests ? `<h3>The whole party</h3>${sockLine(pr.party)}` : ''}`;
  if (pr.party.free) freeElves(`owlery:free:${data.event.slug}`);
}

// ---------- edit answers ----------
function fillEdit() {
  const s = data.schema, p = data.me.profile;
  $('pairs').innerHTML = pairsHtml(s, p.pairs);
  $('sliders').innerHTML = slidersHtml(s, p.sliders);
  $('shops').innerHTML = shopsHtml(s, p.shop);
  $('prompts').innerHTML = promptsHtml(s, p);
  $('nos').innerHTML = avoidHtml(s, p.avoid || []);
  $('noelse').value = p.avoidElse || '';
  $('ai').checked = data.me.aiConsent;
  const fam = data.me.family.filter(f => f.status === 'APPROVED' || f.status === 'PENDING');
  $('family').innerHTML = (fam.length ? '<p class="lab">Your +1s</p>' : '') + fam.map(f => `<div class="fammember" data-pid="${f.pid}"><b>${esc(f.name)}</b><div class="chips" style="margin:8px 0">${relHtml(s, 'rel-' + f.pid, f.rel)}</div><label class="lab sm" for="likes-${f.pid}">What do they like?</label><input type="text" id="likes-${f.pid}" maxlength="160" value="${esc(f.likes)}"></div>`).join('');
  const editable = data.me.status === 'PENDING' || data.me.status === 'APPROVED';
  $('edit').hidden = !editable;
}

$('edit').addEventListener('change', e => { if (e.target.name === 'shop' && e.target.checked) burst(e.target.parentElement); });
$('edit').addEventListener('submit', async e => {
  e.preventDefault();
  const form = $('edit');
  const family = [...form.querySelectorAll('.fammember')].map(row => ({
    pid: row.dataset.pid,
    rel: row.querySelector('input[type="radio"]:checked')?.value || '',
    likes: row.querySelector('input[type="text"]').value.trim(),
  }));
  try {
    data = await call('PUT', '/me', {version: data.me.profileVersion, profile: readProfile(form, data.schema), aiConsent: $('ai').checked, family});
    render();
    fillEdit();
    $('edit-err').textContent = '';
    $('edit-open').open = false;
    toast('Saved. Your Santa sees the new answers.');
  } catch (ex) { shake($('edit-err'), ex.message); }
});

// ---------- the unlit candle ----------
// Three quick taps light it. Approved guests who do find the host's prize.
const ordinal = n => n + (['th', 'st', 'nd', 'rd'][(n % 100 - 20) % 10] || ['th', 'st', 'nd', 'rd'][n % 100] || 'th');

function showPrize(found) {
  const ev = data.event;
  const modal = document.createElement('div');
  modal.className = 'modal';
  modal.setAttribute('role', 'dialog');
  modal.setAttribute('aria-modal', 'true');
  modal.setAttribute('aria-labelledby', 'prize-h');
  modal.innerHTML = `<div class="parch"><h2 id="prize-h" tabindex="-1">You lit the unlit candle</h2>
    <p>${found.rank === 1 ? "You're the first to find it!" : `You're the ${ordinal(found.rank)} to find it.`}</p>
    <div class="prize">${found.prize ? esc(found.prize) : `${esc(ev.hostName)} ${hostVerb(ev.hostName, "hasn't", "haven't")} named a prize yet. Tell them you found it!`}</div>
    <p>${esc(ev.hostName)} can see who found it, and in what order. Keep the hiding place to yourself.</p>
    <p class="btns"><button type="button" class="btn next" data-close>Back to my page</button></p></div>`;
  document.body.appendChild(modal);
  const close = () => { modal.remove(); candle.focus(); };
  modal.addEventListener('click', e => { if (e.target === modal || e.target.closest('[data-close]')) close(); });
  modal.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  modal.querySelector('h2').focus();
  burst(modal.querySelector('.prize'), 30);
}

if (candle) {
  let taps = 0, timer = 0, busy = false;
  candle.addEventListener('click', async () => {
    if (!data || busy) return;
    if (candle.classList.contains('lit') && data.secret) { showPrize(data.secret); return; }
    clearTimeout(timer);
    timer = setTimeout(() => { taps = 0; }, 1500);
    taps++;
    candle.classList.remove('puff'); void candle.offsetWidth; candle.classList.add('puff');
    if (taps < 3) { if (taps === 2) burst(candle, 4); return; }
    taps = 0;
    busy = true;
    try {
      const found = await call('POST', '/me/secret', {key: 'the-unlit-candle'});
      data.secret = found;
      candle.classList.add('lit');
      burst(candle, 30);
      setTimeout(() => showPrize(found), reduce ? 0 : 700);
    } catch (ex) {
      toast(ex.code === 'not_yet' ? 'It sputters and goes out. Maybe once you’re in…' : 'Nothing happens.');
    } finally { busy = false; }
  });
}

load();
