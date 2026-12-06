// The host's page: share and check the guest link, let people in, keep pairs apart, draw,
// see who has whom, the +1 shopping list, the socks and the collaborators.
// A collaborator (co-host) opens the same page with their own link and helps run the party, on their
// honor. Only the host sees who has whom, redraws, removes people after the draw and manages co-hosts:
// the API leaves those out for a co-host, and this script hides those sections (class host-only).
import {$, api, browserZone, burst, copy, day, esc, keepCard, otherRoles, fragment, freeElves, money, newLink, remember, SOCK, setup, sha256hex, shake, siteUrl, sockLine, toast, toLocalInput, toUtc, when, at, hostVerb, zoneName} from './common.js';

setup({candles: 18});
const link = fragment();
let view = null;
let pairs = null;  // only after the host asks; never refreshed on a timer

const call = (method, path, body) => api(method, path, {body, link});
const isHost = () => view.role === 'host';

function notice(title, text) {
  $('notice-h').textContent = title;
  $('notice-p').textContent = text;
  $('notice').hidden = false;
  $('app').hidden = true;
}

async function load() {
  if (!link) { notice('This link is missing its key', 'Open the full link you saved when you set up the party.'); return; }
  try {
    view = await call('GET', '/host');
  } catch (e) {
    notice(e.status === 401 ? "This link doesn't work" : "We couldn't open your party", e.message);
    return;
  }
  render();
}

function render() {
  const ev = view.event, host = isHost();
  const kind = host ? "Host's page" : "Co-host's page";
  document.title = `${ev.title} · ${kind}`;
  remember({kind: host ? 'host' : 'co-host', slug: ev.slug, title: ev.title, url: location.href});
  if (!document.querySelector('.roles')) otherRoles(ev.slug, location.href);
  $('kicker').textContent = kind;
  $('title').textContent = ev.title;
  $('facts').innerHTML = [`Event: ${at(ev.partyAt, ev.tz)}`, `At ${ev.where}`, `Gifts up to ${money(ev.budget, ev.currency)}`]
    .map(f => `<li>${esc(f)}</li>`).join('');
  for (const el of document.querySelectorAll('.host-only')) el.hidden = !host;
  $('keynote').textContent = host
    ? "This page's own address is your host key. Bookmark it, and don't share it."
    : `This page's own address is your co-host key from ${ev.hostName}. Bookmark it, and don't share it.`;
  $('app').hidden = false;
  keepCard($('keep-card'), location.href, ev.title, host ? 'Keep your host link' : 'Keep your co-host link', host
    ? "This page's address is the key to your party, and we can't send it again. Send it to yourself so it's safe."
    : "This page's address is your co-host key. Send it to yourself so it's easy to find. Your name and 6-digit code get it back if you lose it.");
  renderHostCode();
  const joinUrl = `${siteUrl('join.html')}#${ev.slug}`;
  $('joinlink').value = joinUrl;
  $('preview').href = joinUrl;
  $('sharehelp').textContent = ev.listOnly
    ? 'Share this with the people on your list. They pick their name and are in straight away; nobody else can join.'
    : "Share this with your friends. It only lets people send a letter; you decide who's in.";
  renderInvite();
  renderDraw();
  renderProgress();
  renderPeople();
  $('details-help').hidden = true;
  $('list-h').textContent = host ? 'Your guest list' : 'The guest list';
  $('plus-h').textContent = host ? 'Your +1 shopping list' : 'The +1 shopping list';
  $('hostName-l').textContent = host ? 'Your name' : "Host's name";
  if (!$('details').dataset.dirty) fillDetails();
  renderList();
  renderPlus();
  renderBlocks();
  renderFinders();
  if (!host) return;
  renderPairs();
  renderCollabs();
}

// ---------- guest link ----------
async function verify() {
  const out = $('verify');
  out.textContent = 'Checking…';
  try {
    const {event: ev} = await api('GET', `/events/${view.event.slug}`);
    out.innerHTML = `<span class="ok">✓ Your guest link works.</span> Guests see “${esc(ev.title)}”, ${ev.status === 'OPEN' ? `with sign-ups open until ${esc(when(ev.closeAt, ev.tz))}` : 'with sign-ups closed'}.`;
  } catch (e) {
    out.textContent = `✗ ${e.message}`;
  }
}

// ---------- the draw ----------
const guests = () => view.people.filter(p => p.kind === 'guest');
const plusOnes = () => view.people.filter(p => p.kind === 'family');

// The host's 6-digit code gets the host page back from any browser; a co-host has their own code, used with
// their name. Parties made before codes, and co-hosts added before them, have none yet.
function renderHostCode(change = false) {
  const card = $('hostcode-card'), host = isHost(), word = host ? 'host code' : 'code';
  $('hostcode-text').textContent = host
    ? 'Lost this link? Your 6-digit host code gets it back from the guest link.'
    : 'Lost this link? Your name and 6-digit code get it back from the guest link.';
  $('hostcode-change').textContent = `Change my ${word}`;
  $('hostcode-line').hidden = !view.hasCode || !card.hidden;
  if (card.dataset.open) return;  // keep what they're typing when the page redraws
  if (view.hasCode && !change) { card.hidden = true; return; }
  card.dataset.open = '1';
  card.innerHTML = `<h2 id="hostcode-h" tabindex="-1">${view.hasCode ? `Change your ${word}` : `Pick a 6-digit ${word}`}</h2>
    <p>${host
      ? 'If you ever lose this page\'s link, open your guest link, tap "Lost your link? Find my page", then "I\'m the host", and this code brings your party back. Keep it to yourself.'
      : 'If you ever lose this page\'s link, open the party\'s guest link, tap "Lost your link? Find my page", then "I\'m a co-host", and your name and this code bring this page back. Keep it to yourself.'}</p>
    <div class="f"><label class="lab" for="hostcode-new">Your ${word}</label><input type="text" id="hostcode-new" maxlength="6" inputmode="numeric" autocomplete="off" placeholder="000000"><span class="hint">6 digits you'll remember, but not your bank PIN.</span></div>
    <p class="err" id="hostcode-err" aria-live="polite"></p>
    <p class="btns"><button type="button" class="btn next sm" id="hostcode-save">Save my ${word}</button>${view.hasCode ? '<button type="button" class="btn back sm" id="hostcode-cancel">Cancel</button>' : ''}</p>`;
  card.hidden = false;
  $('hostcode-line').hidden = true;
}
const closeHostCode = () => { const card = $('hostcode-card'); card.hidden = true; delete card.dataset.open; renderHostCode(); };
$('hostcode-change').addEventListener('click', () => {
  renderHostCode(true);
  $('hostcode-card').scrollIntoView({behavior: 'smooth', block: 'start'});
  $('hostcode-h').focus({preventScroll: true});
});
let savingHostCode = false;
const saveHostCode = async () => {
  const code = $('hostcode-new').value.trim(), err = $('hostcode-err');
  if (!/^[0-9]{6}$/.test(code)) { shake(err, isHost() ? 'Your host code is 6 digits.' : 'Your code is 6 digits.'); $('hostcode-new').focus(); return; }
  if (savingHostCode) return;
  savingHostCode = true;
  try {
    await call('PUT', '/host/code', {code});
    view.hasCode = true;
    closeHostCode();
    toast(isHost() ? 'Saved. This code gets your party back if you lose the link.' : 'Saved. Your name and this code get this page back if you lose the link.');
  } catch (ex) { shake(err, ex.message); } finally { savingHostCode = false; }
};
$('hostcode-card').addEventListener('click', e => {
  if (e.target.closest('#hostcode-save')) saveHostCode();
  if (e.target.closest('#hostcode-cancel')) closeHostCode();
});
$('hostcode-card').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.id === 'hostcode-new') { e.preventDefault(); saveHostCode(); } });

function counts() {
  const g = guests();
  return {
    waiting: g.filter(x => x.status === 'PENDING').length,
    inn: g.filter(x => x.status === 'APPROVED').length,
    out: g.filter(x => x.status === 'REJECTED' || x.status === 'REMOVED').length,
    plus: plusOnes().filter(x => x.status === 'APPROVED').length,
  };
}

function renderDraw() {
  const ev = view.event, d = view.draw, c = counts(), host = isHost();
  $('stats').innerHTML = `<span><b>${c.inn}</b> ${c.inn === 1 ? 'guest' : 'guests'} in</span><span><b>${c.waiting}</b> waiting</span><span><b>${c.out}</b> out</span>${c.plus ? `<span><b>${c.plus}</b> ${c.plus === 1 ? '+1' : '+1s'} coming along</span>` : ''}<span><b>${Math.max(0, ev.maxGuests - ev.guestCount)}</b> of ${ev.maxGuests} places left</span>`;
  const elves = ev.drawAt ? ` The elves draw by themselves on ${esc(when(ev.drawAt, ev.tz))}.` : '';
  const btn = (action, label, cls = 'next') => host || action !== 'redraw' ? `<button type="button" class="btn ${cls}" data-control="${action}">${label}</button>` : '';
  let state, help, btns;
  if (d.status === 'OPEN') {
    state = 'Sign-ups are open';
    help = ev.drawAt
      ? `They close by themselves on ${esc(when(ev.closeAt, ev.tz))}.${elves}${ev.listOnly ? '' : ' Let in anyone still waiting before then: waiting guests aren\'t drawn.'}`
      : `They close by themselves on ${esc(when(ev.closeAt, ev.tz))}. Then let in anyone still waiting and cast the spell.`;
    btns = btn('draw', 'Donum Arcanum! Close sign-ups and draw') + btn('close', 'Close sign-ups now', 'back');
  } else if (d.status === 'LOCKED') {
    state = 'Sign-ups are closed';
    help = c.waiting
      ? `${c.waiting} ${c.waiting === 1 ? 'guest is' : 'guests are'} still waiting. Let them in or turn them away first: waiting guests aren't drawn.`
      : 'Everyone is sorted. Cast the spell when you like.';
    if (d.autoDrawTried) {
      help += ` <b>The elves tried to draw on ${esc(when(ev.drawAt, ev.tz))} but couldn't${d.autoDrawError ? `: ${esc(d.autoDrawError)}` : '.'}</b> Fix that, then cast the spell yourself.`;
    } else if (ev.drawAt) {
      help += elves;
    }
    btns = btn('draw', 'Donum Arcanum! Draw names', 'send') + btn('reopen', 'Reopen sign-ups', 'back');
  } else {
    const late = c.inn - d.drawnCount;
    state = 'The elves have drawn';
    help = `${d.drawnCount} guests drawn on ${esc(when(d.drawnAt, ev.tz))}. Everyone can see their giftee on their own page.${host ? ' Only you can see who has whom.' : ''}`;
    if (late > 0) help += ` <b>${late} ${late === 1 ? 'guest was' : 'guests were'} let in after the draw.</b> ${host ? 'Redraw to include them.' : `${esc(ev.hostName)} ${hostVerb(ev.hostName, 'needs', 'need')} to redraw to include them.`}`;
    btns = btn('redraw', 'Redraw: everyone gets a new giftee', late > 0 ? 'next' : 'danger');
  }
  $('drawstate').textContent = state;
  $('drawhelp').innerHTML = help;
  $('drawbtns').innerHTML = btns;
}

const CONFIRM = {
  draw: 'Draw names now? Sign-ups close, and every guest who is in gets a giftee.',
  redraw: 'Redraw? Every guest gets a new giftee, including people who have already started shopping. Their seal, found and wrapped socks start again.',
  close: 'Close sign-ups now? Nobody new can send a letter until you reopen.',
};

$('drawbtns').addEventListener('click', async e => {
  const b = e.target.closest('[data-control]');
  if (!b) return;
  const action = b.dataset.control;
  if (CONFIRM[action] && !confirm(CONFIRM[action])) return;
  b.disabled = true;
  try {
    view = await call('POST', `/host/${action}`);
    if (action === 'draw' || action === 'redraw') pairs = null;
    render();
    if (action === 'draw' || action === 'redraw') { burst($('drawstate'), 24); toast('Donum Arcanum! The elves have drawn the names. Everyone can open their page.'); }
  } catch (ex) {
    shake($('draw-err'), ex.message);
    b.disabled = false;
  }
});

// ---------- socks ----------
function renderProgress() {
  const pr = view.progress;
  $('progress').innerHTML = pr.guests ? sockLine(pr) : '<p class="muted">The line starts once you let guests in.</p>';
  if (pr.free) freeElves(`owlery:free:${view.event.slug}:${view.draw.drawnAt}`);
}

// ---------- guests ----------
const byId = pid => view.people.find(p => p.pid === pid);
const label = p => p.kind === 'family'
  ? `${p.name}${p.rel ? ` (${byId(p.bringerId)?.name || 'a guest'}'s ${p.rel.toLowerCase()})` : ''}`
  : p.name;
const STATUS = {PENDING: 'Waiting', APPROVED: 'In', REJECTED: 'Turned away', REMOVED: 'Removed'};

function renderPeople() {
  const list = guests(), host = isHost(), canRemove = host || view.draw.status !== 'DRAWN';
  if (!list.length) {
    $('people').innerHTML = '<li class="muted">Nobody yet. Share your guest link.</li>';
    return;
  }
  const act = (p, action, text, cls = 'back') => `<button type="button" class="btn ${cls} sm" data-act="${action}" data-pid="${p.pid}">${text}</button>`;
  $('people').innerHTML = list.map(g => {
    const kin = view.people.filter(p => p.bringerId === g.pid);
    const out = g.status === 'REJECTED' || g.status === 'REMOVED';
    const relink = !out ? ' ' + act(g, 'new-link', 'New link') : '';
    const actions = (g.status === 'PENDING' ? act(g, 'approve', 'Let in', 'next') + ' ' + act(g, 'reject', 'Turn away')
      : g.status === 'APPROVED' && canRemove ? act(g, 'remove', 'Remove', 'danger') : '') + relink;
    const made = g.newLink ? ` · new link made by ${esc(g.newLink.by)}, ${esc(day(g.newLink.at, view.event.tz))}` : '';
    const socks = g.status === 'APPROVED' || g.status === 'PENDING' ? `<span class="sockct" title="Socks earned">${SOCK()}${g.socks}/5</span>` : '';
    const kinHtml = kin.length ? `<ul class="kin">${kin.map(k => `<li>+1: ${esc(k.name)}${k.rel ? `, ${esc(k.rel.toLowerCase())}` : ''} <span class="pill ${k.status}">${STATUS[k.status]}</span>${canRemove && k.status === 'APPROVED' && g.status === 'APPROVED' ? ' ' + act(k, 'remove', 'Remove', 'danger') : ''}</li>`).join('')}</ul>` : '';
    return `<li class="${out ? 'out' : ''}"><div class="who"><b>${esc(g.name)}</b> <span class="pill ${g.status}">${STATUS[g.status]}</span>${socks}<small>${g.how ? `Knows you from: ${esc(g.how)}` : ''}${kin.length ? ` · bringing ${kin.length === 1 ? 'a +1' : `${kin.length} +1s`}` : ''}${made}</small></div><div class="btns">${actions}</div>${kinHtml}</li>`;
  }).join('');
}

$('people').addEventListener('click', async e => {
  const b = e.target.closest('[data-act]');
  if (!b) return;
  const p = byId(b.dataset.pid), action = b.dataset.act;
  if (action === 'new-link') { newGuestLink(p, b); return; }
  if (action === 'remove') {
    const drawn = view.draw.status === 'DRAWN';
    const kin = view.people.filter(k => k.bringerId === p.pid && k.status !== 'REMOVED' && k.status !== 'REJECTED');
    const msg = `Remove ${label(p)}${kin.length ? ' and the +1s they bring' : ''}?` +
      (drawn && p.kind === 'guest' ? ' Their Santa takes over their giftee, so nobody else changes. (Now and then the rules mean drawing again.)' : '') +
      (p.kind === 'guest' ? ' Their private link stops working.' : '');
    if (!confirm(msg)) return;
  }
  b.disabled = true;
  try {
    view = await call('POST', `/host/people/${p.pid}/${action}`);
    if (view.outcome === 'spliced' || view.outcome === 'undone') pairs = null;
    render();
    if (view.outcome === 'undone') toast('Taking them out meant drawing again. Cast the spell again.');
    else if (view.outcome === 'spliced') toast('Done. Their Santa now has their giftee.');
    else if (action === 'approve') burst(b);
  } catch (ex) {
    shake($('people-err'), ex.message);
    b.disabled = false;
  }
});

// ---------- who has whom ----------
function renderPairs() {
  const drawn = view.draw.status === 'DRAWN';
  if (!drawn) {
    $('pairs').innerHTML = '<p class="muted">Nothing to see until the elves draw names.</p>';
    $('pairbtns').innerHTML = '';
    return;
  }
  $('pairs').innerHTML = pairs
    ? `<table class="pairtable"><thead><tr><th>Santa</th><th></th><th>Gives to</th></tr></thead><tbody>${pairs.map(p => `<tr><td>${esc(p.giver)}</td><td aria-hidden="true">→</td><td>${esc(p.giftee)}</td></tr>`).join('')}</tbody></table>`
    : '';
  $('pairbtns').innerHTML = pairs
    ? '<button type="button" class="btn back sm" data-pairs="hide">Hide them again</button>'
    : '<button type="button" class="btn back" data-pairs="show">Show who has whom</button>';
}

$('pairbtns').addEventListener('click', async e => {
  const b = e.target.closest('[data-pairs]');
  if (!b) return;
  if (b.dataset.pairs === 'hide') { pairs = null; renderPairs(); return; }
  if (!confirm("Show every pair? If you're in the draw yourself, this also shows who your own Santa is.")) return;
  b.disabled = true;
  try {
    pairs = (await call('GET', '/host/pairs')).pairs;
    renderPairs();
  } catch (ex) { shake($('pairs-err'), ex.message); b.disabled = false; }
});

// ---------- the +1 shopping list ----------
function plusIdeas(p) {
  if (!p.aiOk) return `<p class="muted small">${esc(byId(p.bringerId)?.name || 'Their guest')} didn't ask for AI gift ideas.</p>`;
  const c = p.ideas;
  const list = c ? `<ol class="ideas">${c.ideas.map((x, i) => `<li style="--i:${i}"><b>${esc(x.title)}</b> <small>${esc(x.why)}</small> <small>About ${esc(x.price)}</small></li>`).join('')}</ol>` : '';
  const button = c
    ? (c.left > 0 ? `<button type="button" class="btn back sm" data-plusideas="${p.pid}" data-fresh="1">Ask again (${c.left} left)</button>` : '<span class="muted small">No asks left for them.</span>')
    : `<button type="button" class="btn back sm" data-plusideas="${p.pid}">Ask the elves for ideas</button>`;
  return `${list}<p class="btns">${button}</p><p class="err" data-plus-err="${p.pid}" aria-live="polite"></p>`;
}

// Partners and friends who came as +1s may have expected to be in the swap. While sign-ups are open, say so.
function plusNote() {
  const ev = view.event;
  const maybe = view.plusOnes.filter(p => ['Partner', 'Friend'].includes(p.rel) && (p.status === 'APPROVED' || p.status === 'PENDING'));
  if (ev.status !== 'OPEN' || !maybe.length) return '';
  const who = [...new Set(maybe.map(p => p.bringerName))].map(esc).join(', ');
  return `<p class="banner">${maybe.length} ${maybe.length === 1 ? '+1 is a partner or friend' : '+1s are partners or friends'} (brought by ${who}). Some guests expect them to be in the swap. Before sign-ups close on ${esc(day(ev.closeAt, ev.tz))}, it's worth checking: a +1 who wants to swap sends their own letter${ev.listOnly ? ' (add their name to your guest list first)' : ''}, and then you take them off as a +1. Their guest's page explains this too.</p>`;
}

function renderPlus() {
  const list = view.plusOnes;
  $('plus-note').innerHTML = plusNote();
  $('plus').innerHTML = list.length
    ? list.map(p => `<li><div class="who"><b>${esc(p.name)}</b>${p.rel ? ` <span class="muted">${esc(p.bringerName)}'s ${esc(p.rel.toLowerCase())}</span>` : ` <span class="muted">with ${esc(p.bringerName)}</span>`} <span class="pill ${p.status}">${STATUS[p.status]}</span></div><p class="likes"><b>Likes:</b> ${esc(p.likes || 'Not given. Ask their guest!')}</p>${plusIdeas(p)}</li>`).join('')
    : '<li class="muted">No +1s yet.</li>';
}

$('plus').addEventListener('click', async e => {
  const b = e.target.closest('[data-plusideas]');
  if (!b) return;
  const pid = b.dataset.plusideas;
  b.outerHTML = '<span class="thinking">An elf is fetching ideas <i></i><i></i><i></i></span>';
  try {
    const out = await call('POST', `/host/plus-ones/${pid}/ideas`, {fresh: !!b.dataset.fresh});
    view.plusOnes.find(x => x.pid === pid).ideas = out;
    renderPlus();
  } catch (ex) {
    renderPlus();
    const err = document.querySelector(`[data-plus-err="${pid}"]`);
    if (err) shake(err, ex.message);
  }
});

// ---------- keep apart ----------
function renderBlocks() {
  const list = guests().filter(p => p.status === 'PENDING' || p.status === 'APPROVED');
  const options = '<option value="">Choose a guest</option>' + list.map(p => `<option value="${p.pid}">${esc(p.name)}</option>`).join('');
  for (const id of ['ba', 'bb']) {
    const keep = $(id).value;
    $(id).innerHTML = options;
    $(id).value = list.some(p => p.pid === keep) ? keep : '';
  }
  const by = view.blockBy || {};
  $('blocks').innerHTML = view.blocks.map(([a, b]) =>
    `<li><span>${esc(label(byId(a) || {name: 'Someone'}))} <span class="muted">and</span> ${esc(label(byId(b) || {name: 'someone'}))}${by[[a, b].sort().join(':')] ? ` <span class="muted small">kept apart by ${esc(by[[a, b].sort().join(':')])}</span>` : ''}</span><button type="button" class="btn back sm" data-unblock="${a}:${b}">Unblock</button></li>`).join('');
  $('blocknote').textContent = view.draw.status === 'DRAWN' ? 'Changes here apply the next time names are drawn.' : '';
}

$('blockform').addEventListener('submit', async e => {
  e.preventDefault();
  const a = $('ba').value, b = $('bb').value;
  if (!a || !b || a === b) { shake($('blocks-err'), 'Pick two different guests.'); return; }
  try {
    view = await call('POST', '/host/blocks', {a, b});
    $('blocks-err').textContent = '';
    render();
  } catch (ex) { shake($('blocks-err'), ex.message); }
});

$('blocks').addEventListener('click', async e => {
  const b = e.target.closest('[data-unblock]');
  if (!b) return;
  const [x, y] = b.dataset.unblock.split(':');
  try { view = await call('POST', '/host/blocks/delete', {a: x, b: y}); render(); }
  catch (ex) { shake($('blocks-err'), ex.message); }
});

// ---------- collaborators ----------
function renderCollabs() {
  $('collabs').innerHTML = view.collaborators.map(c =>
    `<li><span><b>${esc(c.name)}</b> <span class="muted small">since ${esc(when(c.createdAt, view.event.tz))}</span></span><button type="button" class="btn back sm" data-uncollab="${c.cid}">Remove</button></li>`).join('');
}

$('collabform').addEventListener('submit', async e => {
  e.preventDefault();
  const name = $('collabname').value.trim();
  if (!name) { shake($('collab-err'), 'Add their name first.'); return; }
  const key = newLink();
  try {
    view = await call('POST', '/host/collaborators', {tokenHash: await sha256hex(key), name});
    $('collabname').value = '';
    $('collab-err').textContent = '';
    render();
    const url = `${siteUrl('host.html')}#${key}`;
    $('collablink').innerHTML = `<p class="small"><b>${esc(name)}'s link.</b> Copy it now: it isn't shown again.</p><div class="linkbox"><input type="text" readonly value="${esc(url)}" aria-label="Collaborator link"><button type="button" class="btn next sm" data-copy>Copy</button></div>`;
  } catch (ex) { shake($('collab-err'), ex.message); }
});

$('collablink').addEventListener('click', e => { if (e.target.closest('[data-copy]')) copy($('collablink').querySelector('input').value); });

$('collabs').addEventListener('click', async e => {
  const b = e.target.closest('[data-uncollab]');
  if (!b) return;
  const c = view.collaborators.find(x => x.cid === b.dataset.uncollab);
  if (!confirm(`Remove ${c ? c.name : 'this collaborator'}? Their link stops working.`)) return;
  try { view = await call('POST', `/host/collaborators/${b.dataset.uncollab}/delete`); render(); }
  catch (ex) { shake($('collab-err'), ex.message); }
});

// ---------- a new private link for a guest who lost theirs ----------
async function newGuestLink(p, b) {
  if (!confirm(`Make ${p.name} a new private link? Their old link stops working, so send them the new one.${isHost() ? '' : ` The link opens ${p.name}'s own page, so use it only to send to them. ${view.event.hostName} sees that you made it.`}`)) return;
  b.disabled = true;
  const key = newLink();
  try {
    view = await call('POST', `/host/people/${p.pid}/new-link`, {tokenHash: await sha256hex(key)});
    render();
    const url = `${siteUrl('me.html')}#${key}`;
    $('newlink').innerHTML = `<p class="small"><b>${esc(p.name)}'s new link.</b> Send it to them now: it isn't shown again. Their old link no longer works.</p><div class="linkbox"><input type="text" readonly value="${esc(url)}" aria-label="New private link"><button type="button" class="btn next sm" data-copy>Copy</button></div>`;
    $('newlink').scrollIntoView({behavior: 'smooth', block: 'nearest'});
  } catch (ex) {
    shake($('people-err'), ex.message);
    b.disabled = false;
  }
}
$('newlink').addEventListener('click', e => { if (e.target.closest('[data-copy]')) copy($('newlink').querySelector('input').value); });

// ---------- the guest list ----------
const listNames = () => $('listnames').value.split('\n').map(s => s.trim()).filter(Boolean);

function renderList() {
  const gl = view.guestList;
  if (!$('list-card').dataset.dirty) $('listnames').value = gl.names.map(n => n.name).join('\n');
  countList();
  const joined = gl.names.filter(n => n.joined).map(n => n.name), waiting = gl.names.filter(n => !n.joined).map(n => n.name);
  $('listjoined').innerHTML = gl.names.length
    ? `<b>Joined:</b> ${joined.length ? esc(joined.join(', ')) : 'nobody yet'}<br><b>Not yet:</b> ${waiting.length ? esc(waiting.join(', ')) : 'nobody, everyone is in'}`
    : '';
}

function countList() {
  const n = listNames().length, max = view.event.maxGuests;
  $('listcount').textContent = n ? `${n} of ${max} names. Only these people can join.` : `No list: anyone with the guest link can ask to join. Up to ${max} names.`;
}

$('listnames').addEventListener('input', () => { $('list-card').dataset.dirty = '1'; countList(); });
$('list-card').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    view = await call('PUT', '/host/guest-list', {version: view.guestList.version, names: listNames()});
    delete $('list-card').dataset.dirty;
    $('list-err').textContent = '';
    render();
    toast(view.event.listOnly ? 'Saved. Only people on your list can join.' : 'Saved. Anyone with the link can ask to join.');
  } catch (ex) { shake($('list-err'), ex.message); }
});

// ---------- the invitation: a draft from the party details that the host can rewrite, then share ----------
// It's kept in this browser only (per party). Before Dec 5 the page kept just an extra message under
// owlery:invite:<slug>; that message still goes into the draft.
const msgKey = () => `owlery:invite:${view.event.slug}`;
const invKey = () => `owlery:invitation:${view.event.slug}`;
const store = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) { try { localStorage.setItem(key, value); } catch { /* fine */ } },
  drop(key) { try { localStorage.removeItem(key); } catch { /* fine */ } },
};

function draftInvite() {
  const ev = view.event, msg = (store.get(msgKey()) || '').trim();
  const from = hostVerb(ev.hostName, 'the host', 'the hosts');
  return [
    `You're invited to ${ev.title}, a Secret Santa hosted by ${ev.hostName}.${msg ? ` Message from ${from}:` : ''}`,
    ...(msg ? ['', msg] : []),
    '',
    `Event: ${at(ev.partyAt, ev.tz)}`,
    `Where: ${ev.where}`,
    `Gifts up to ${money(ev.budget, ev.currency)}`,
    `Sign up by ${at(ev.closeAt, ev.tz)}`,
    '',
    ev.listOnly ? 'Find your name and fill in a short letter:' : 'Fill in a short letter to join:',
  ].join('\n');
}

function savedInvite() {
  try { const s = JSON.parse(store.get(invKey()) || 'null'); return s && typeof s.text === 'string' ? s : null; }
  catch { return null; }
}

// What gets sent: the host's words, then the guest link.
const inviteText = () => `${$('invite').value.trimEnd()}\n${$('joinlink').value}`;

function renderInvite() {
  const box = $('invite'), draft = draftInvite(), saved = savedInvite();
  if (document.activeElement !== box) box.value = saved ? saved.text : draft;  // never under someone's cursor
  $('reset-inv').hidden = !saved;
  $('invite-stale').hidden = !(saved && saved.base !== draft);
}

$('invite').addEventListener('input', () => {
  const draft = draftInvite(), text = $('invite').value;
  if (text === draft) store.drop(invKey());
  else store.set(invKey(), JSON.stringify({text, base: (savedInvite() || {}).base || draft}));
  renderInvite();
});
$('reset-inv').addEventListener('click', () => {
  if (!confirm('Start again from the party details? Your changes to the invitation will be lost.')) return;
  store.drop(invKey());
  $('invite').value = draftInvite();
  renderInvite();
});
$('copy-inv').addEventListener('click', () => copy(inviteText()));
$('share-inv').addEventListener('click', async () => {
  if (navigator.share) {
    try { await navigator.share({title: view.event.title, text: inviteText()}); return; }
    catch (ex) { if (ex.name === 'AbortError') return; }
  }
  copy(inviteText());
});

// ---------- details ----------
function fillDetails() {
  const ev = view.event;
  $('hostName').value = ev.hostName;
  $('d-title').value = ev.title;
  $('where').value = ev.where;
  $('partyAt').value = toLocalInput(ev.partyAt, ev.tz);
  $('closeAt').value = toLocalInput(ev.closeAt, ev.tz);
  $('drawAt').value = ev.drawAt ? toLocalInput(ev.drawAt, ev.tz) : '';
  $('details-tz').textContent = `Times are party time: ${zoneName(ev.tz)}.`;
  $('budget').value = ev.budget;
  $('currency').value = ev.currency;
  $('notes').value = ev.notes || '';
  $('allowFamily').checked = !!ev.allowFamily;
  $('prize').value = ev.prize || '';
  $('maxGuests').value = ev.maxGuests;
  $('maxGuests-hint').textContent = `Up to 50. +1s don't count.${ev.guestCount ? ` ${ev.guestCount} signed up so far.` : ''}`;
}

$('details').addEventListener('input', () => { $('details').dataset.dirty = '1'; });
$('details').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('details-err');
  try {
    // Times are typed in the party's time zone, wherever this browser is. The party keeps its time zone.
    const tz = view.event.tz;
    const event = {
      partyAt: toUtc($('partyAt').value, tz), closeAt: toUtc($('closeAt').value, tz),
      drawAt: $('drawAt').value ? toUtc($('drawAt').value, tz) : '', notes: $('notes').value.trim(),
      hostName: $('hostName').value.trim(), title: $('d-title').value.trim(), where: $('where').value.trim(),
      budget: Number($('budget').value), currency: $('currency').value,
      allowFamily: $('allowFamily').checked, prize: $('prize').value.trim(), maxGuests: Number($('maxGuests').value),
    };
    view = await call('PUT', '/host/event', {version: view.event.detailsVersion, event});
    delete $('details').dataset.dirty;
    err.textContent = '';
    render();
    toast('Saved');
  } catch (ex) { shake(err, ex.message); }
});

// ---------- reporting a problem ----------
// Errors on this page go along with a report (the last five, without any link).
const pageErrors = [];
const noteError = msg => { if (msg) { pageErrors.push(String(msg).replace(/#[\w-]{20,}/g, '#…').slice(0, 300)); pageErrors.splice(0, pageErrors.length - 5); } };
window.addEventListener('error', e => noteError(e.message));
window.addEventListener('unhandledrejection', e => noteError(e.reason && (e.reason.message || e.reason)));

$('report-card').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('report-err'), out = $('report-out'), button = $('report-card').querySelector('button');
  const text = $('report-text').value.trim();
  if (!text) { shake(err, 'Say what went wrong first.'); return; }
  button.disabled = true;
  try {
    const context = {page: isHost() ? 'host page' : 'co-host page', ua: navigator.userAgent, tz: browserZone(),
                     lang: navigator.language, screen: `${screen.width}x${screen.height}`, errors: pageErrors.slice()};
    const res = await call('POST', '/host/reports', {text: text.replace(/https?:\/\/\S*#\S+/g, '[link removed]'), context});
    err.textContent = '';
    out.textContent = res.queued ? `${res.reply} You'll see the fix here once it has passed its checks.` : res.reply;
    out.hidden = false;
    $('report-text').value = '';
  } catch (ex) { shake(err, ex.message); }
  finally { button.disabled = false; }
});

// ---------- the secret ----------
function renderFinders() {
  const f = view.secretFinders;
  $('finders').innerHTML = f.length
    ? f.map(x => `<li>${x.rank}. <b>${esc(x.name)}</b> <span class="muted small">found it ${esc(when(x.foundAt, view.event.tz))}</span></li>`).join('')
    : `<li class="muted">Nobody yet.${view.event.prize ? '' : ' Set a prize in Party details to make it worth finding.'}</li>`;
}

$('copy-join').addEventListener('click', () => copy($('joinlink').value));
$('recheck').addEventListener('click', verify);

await load();
if (view) verify();
// Keep the guest list fresh while the page is open.
setInterval(async () => {
  if (document.hidden || !view) return;
  try { view = await call('GET', '/host'); render(); } catch { /* try again next time */ }
}, 30000);
