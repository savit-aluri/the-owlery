// Shared by every page: the night sky, sparkles, the owl, talking to the API, private links, dates.

export const $ = id => document.getElementById(id);
export const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

// ---------- the API ----------
export class ApiError extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

// When everyone opens their page at once (draw night), AWS can turn some requests away before our
// code runs: API Gateway answers 503 (no Lambda free) or 429 (over its request limit) with only a
// `message`. Nothing happened, so trying again is safe for any request, even a redraw. Our own
// errors always carry an `error` code and are never retried.
export const RETRY_DELAYS = [400, 900, 1800];  // ms, before tries 2, 3 and 4; about 3 s at most
const sleep = ms => new Promise(done => setTimeout(done, ms));
export const gatewayBusy = (status, data) =>
  (status === 503 || status === 429) && !data.error && typeof data.message === 'string';

export async function api(method, path, {body, link} = {}) {
  const headers = {};
  if (body !== undefined) headers['content-type'] = 'application/json';
  if (link) headers['x-santa-link'] = link;
  for (let attempt = 0; ; attempt++) {
    let res;
    try {
      res = await fetch('/api' + path, {method, headers, body: body === undefined ? undefined : JSON.stringify(body)});
    } catch {  // the request may have arrived, so this one isn't retried
      throw new ApiError(0, 'offline', "We couldn't reach the site. Check your connection and try again.");
    }
    let data = {};
    try { data = await res.json(); } catch { /* not JSON */ }
    if (res.ok) return data;
    if (gatewayBusy(res.status, data)) {
      if (attempt < RETRY_DELAYS.length) {
        await sleep(RETRY_DELAYS[attempt] * (0.5 + Math.random()));  // jitter, so retries don't arrive together
        continue;
      }
      throw new ApiError(res.status, 'busy', 'The elves are swamped right now. Give it a few seconds and try again.');
    }
    throw new ApiError(res.status, data.error || 'server', data.message || 'Something went wrong. Try again.');
  }
}

// ---------- private links ----------
// A private link is 32 random bytes. The server only ever sees its SHA-256, so a stolen
// database can't be turned back into links. The link lives after the # in the address,
// which browsers never send to any server.
export function newLink() {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export async function sha256hex(text) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('');
}

export const fragment = () => decodeURIComponent(location.hash.slice(1));
export const siteUrl = page => new URL(page, location.href).href.split('#')[0];

// Remember links on this device so people can find their way back.
const SAVED = 'owlery:links';
export function saved() {
  try { return JSON.parse(localStorage.getItem(SAVED)) || []; } catch { return []; }
}
export function remember(entry) {
  try {
    const all = saved(), old = all.find(e => e.url === entry.url);
    const list = all.filter(e => e !== old);
    list.unshift({...old, ...entry, at: Date.now()});
    localStorage.setItem(SAVED, JSON.stringify(list.slice(0, 20)));
  } catch { /* private mode: nothing saved */ }
}

// Drop remembered links that no longer work, such as a guest's old link after "Find my page" made a new one.
export function forget(test) {
  try { localStorage.setItem(SAVED, JSON.stringify(saved().filter(e => !test(e)))); } catch { /* fine */ }
}

// One person can have several roles in a party (a co-host who's also in the draw), each with its own link.
// Under the page's heading, link to the others this device knows, so they can switch in one tap.
const ROLE = {host: 'your host page', 'co-host': 'your co-host page', guest: 'your guest page'};
export function otherRoles(slug, url) {
  const others = saved().filter(e => e.slug === slug && e.url !== url && ROLE[e.kind]);
  if (!others.length) return;
  const links = others.map(e => `<a href="${esc(e.url)}">${ROLE[e.kind]}${e.kind === 'guest' && e.name ? ` (${esc(e.name)})` : ''}</a>`);
  document.querySelector('.hd')?.insertAdjacentHTML('beforeend', `<p class="muted small roles">Also yours for this party: ${links.join(' · ')}</p>`);
}

// ---------- keeping a private link somewhere safe ----------
// The phone's share menu (Messages, WhatsApp, Notes), the person's own mail app, or a copy. The site never sees
// where it goes. Once they've used one (or said they've saved it), this device stops reminding them.
export const isKept = url => saved().some(e => e.url === url && e.kept);
export function markKept(url) {
  try {
    const list = saved();
    const e = list.find(x => x.url === url);
    if (e) { e.kept = true; localStorage.setItem(SAVED, JSON.stringify(list)); }
  } catch { /* fine */ }
}
const keepMail = (url, title) => 'mailto:?subject=' + encodeURIComponent(`My Secret Santa page: ${title}`) + '&body='
  + encodeURIComponent(`My private link for ${title}. It's my key, so I keep it to myself:\n\n${url}`);
export const keepHtml = (url, title, {withCopy = true} = {}) => `<p class="btns keep">${navigator.share
  ? '<button type="button" class="btn next sm" data-keep="share">Text it to myself</button>' : ''}<a class="btn ${navigator.share ? 'back' : 'next'} sm" data-keep="mail" href="${esc(keepMail(url, title))}">Email it to myself</a>${withCopy ? '<button type="button" class="btn back sm" data-keep="copy">Copy</button>' : ''}</p>`;
export function wireKeep(root, url, title, onKept = () => {}) {
  root.addEventListener('click', async e => {
    const b = e.target.closest('[data-keep]');
    if (!b) return;
    if (b.dataset.keep === 'mail') { markKept(url); onKept(); return; }  // the mail app opens from the link
    if (b.dataset.keep === 'share') {
      try { await navigator.share({title: `My Secret Santa page: ${title}`, text: `My private link for ${title}. It's my key, so I keep it to myself.`, url}); }
      catch (ex) { if (ex.name === 'AbortError' || !await copy(url)) return; }
    } else if (!await copy(url)) return;  // copying was blocked: keep the reminder up
    markKept(url);
    onKept();
  });
}

// ---------- dates ----------
// A card that stays up until this page's link is saved somewhere. Safe to call on every render: it's built once.
export function keepCard(card, url, title, heading, text) {
  if (isKept(url)) { card.hidden = true; return; }
  card.hidden = false;
  if (card.dataset.wired === url) return;
  card.dataset.wired = url;
  card.innerHTML = `<h2 id="keep-h">${esc(heading)}</h2><p>${esc(text)}</p>${keepHtml(url, title)}<p><button type="button" class="btn back sm" id="kept-already">I've already saved it</button></p>`;
  wireKeep(card, url, title, () => { card.hidden = true; toast('Saved. Open it from there whenever you need this page.'); });
  card.querySelector('#kept-already').addEventListener('click', () => { markKept(url); card.hidden = true; });
}

export function when(iso, tz, opts = {}) {
  if (!iso) return '';
  const fmt = {weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', ...opts};
  try { return new Intl.DateTimeFormat(undefined, {...fmt, timeZone: tz || undefined}).format(new Date(iso)); }
  catch { return new Intl.DateTimeFormat(undefined, fmt).format(new Date(iso)); }
}
export const day = (iso, tz) => when(iso, tz, {hour: undefined, minute: undefined});
// A host name like "Sam & Alex" is more than one person, and the verbs follow: "Sam is hosting",
// "Sam & Alex are hosting". hostVerb(name, 'is', 'are').
export const manyHosts = name => /&|\+|,|\band\b/i.test(name || '');
export const hostVerb = (name, one, many) => manyHosts(name) ? many : one;
// "Thu, Dec 24 at 5:00 PM": how the party's event time reads on every page and in the invitation.
export const at = (iso, tz) => `${day(iso, tz)} at ${when(iso, tz, {weekday: undefined, day: undefined, month: undefined})}`;
// <input type="datetime-local"> holds a wall-clock time with no zone; the API wants UTC. Pass the
// party's time zone so everyone edits party time, wherever they are; leave it out for this browser's zone.
function wallClock(ms, tz) {
  const opts = {hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric'};
  let parts;
  try { parts = new Intl.DateTimeFormat('en-US', {...opts, timeZone: tz || undefined}).formatToParts(ms); }
  catch { parts = new Intl.DateTimeFormat('en-US', opts).formatToParts(ms); }
  const get = type => Number(parts.find(x => x.type === type).value);
  return Date.UTC(get('year'), get('month') - 1, get('day'), get('hour'), get('minute'));
}
export function toUtc(local, tz) {
  if (!local) return '';
  const [y, mo, d, h, mi] = local.split(/[-T:]/).map(Number);
  const want = Date.UTC(y, mo - 1, d, h, mi);
  let ms = want;
  for (let i = 0; i < 3; i++) ms += want - wallClock(ms, tz);  // settle the zone's offset (twice is enough even across DST)
  return new Date(ms).toISOString();
}
export function toLocalInput(iso, tz) {
  if (!iso) return '';
  return new Date(wallClock(new Date(iso).getTime(), tz)).toISOString().slice(0, 16);
}
export function zoneName(tz) {
  try {
    const name = new Intl.DateTimeFormat(undefined, {timeZone: tz, timeZoneName: 'long'}).formatToParts(new Date())
      .find(x => x.type === 'timeZoneName').value;
    return `${name} (${tz.replace(/_/g, ' ')})`;
  } catch { return tz; }
}
export const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
export function money(amount, currency) {
  try { return new Intl.NumberFormat(undefined, {style: 'currency', currency, maximumFractionDigits: 0}).format(amount); }
  catch { return `${amount} ${currency}`; }
}

// ---------- little messages ----------
export function toast(text) {
  const t = document.createElement('div');
  t.className = 'toast';
  t.setAttribute('role', 'status');
  t.textContent = text;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 2600);
}

export function shake(el, text) {
  el.textContent = text;
  el.classList.remove('shake'); void el.offsetWidth; el.classList.add('shake');
}

export async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast('Copied'); return true; }
  catch { toast('Select the link and copy it'); return false; }
}

// ---------- the enchanted ceiling ----------
let seed = 11;
const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;
const candleHtml = (style, cls = 'candle', tag = 'div', attrs = '') =>
  `<${tag} class="${cls}" style="${style}" ${attrs}><i class="glow"></i><i class="flame"></i><i class="wick"></i><i class="wax"></i>${cls.includes('unlit') ? '<i class="smoke"></i>' : ''}</${tag}>`;

// Draws stars and floating candles. With `unlit`, one candle in the sky isn't burning,
// and is a button. Returns that button, or null.
export function sky({candles = 24, unlit = false} = {}) {
  const el = document.createElement('div');
  el.className = 'sky';
  el.setAttribute('aria-hidden', 'true');
  let html = '';
  for (let i = 0; i < 70; i++) {
    const sz = (1 + rnd() * 2).toFixed(1);
    html += `<i class="star" style="left:${(rnd() * 100).toFixed(2)}%;top:${(rnd() * 75).toFixed(2)}%;width:${sz}px;height:${sz}px;--d:${(2 + rnd() * 4).toFixed(2)}s;--dl:${(-rnd() * 5).toFixed(2)}s"></i>`;
  }
  const spots = [];
  const top = Math.round(candles * 0.42);
  for (let i = 0; i < top; i++) spots.push([3 + i * (96 / top) + rnd() * 3, 1 + rnd() * 4, true]);
  for (let i = 0; i < candles - top; i++) spots.push([i % 2 ? 88 + rnd() * 8 : 2 + rnd() * 8, 18 + rnd() * 72, false]);
  const odd = unlit ? 6 + Math.floor(rnd() * 3) : -1;  // one of the side candles
  let oddStyle = '';
  // On narrow screens the text fills the width, so the side candles would sit on it: the CSS hides
  // them (class "side") and moves the odd candle to `phone`, a gap in the top row. No extra rnd()
  // calls, so wide screens look exactly as before.
  const mid = Math.max(0, Math.floor(top / 2) - 1);
  const phone = top > 1 ? `--px:${((spots[mid][0] + spots[mid + 1][0]) / 2 + 1).toFixed(2)}%;--py:7%` : '';
  spots.forEach(([x, y, high], i) => {
    const depth = rnd();
    const w = Math.max(unlit && i === top + odd ? 9 : 0, Math.round(high ? 5 + depth * 3 : 6 + depth * 5));
    const h = Math.round(w * (high ? 2.5 + rnd() : 3.2 + rnd() * 2));
    const style = `left:${x.toFixed(2)}%;top:${y.toFixed(2)}%;--w:${w}px;--h:${h}px;--o:${(.45 + depth * .55).toFixed(2)};--d:${(10 + rnd() * 8).toFixed(2)}s;--dl:${(-rnd() * 12).toFixed(2)}s;--rise:${-(4 + rnd() * 8).toFixed(1)}px;--sway:${(rnd() * 6 - 3).toFixed(1)}px;--f:${(1.3 + rnd() * 1.2).toFixed(2)}s;--f2:${(3 + rnd() * 3).toFixed(2)}s;--ap:${(.1 + i * .06).toFixed(2)}s`;
    if (unlit && i === top + odd) oddStyle = `${style};${phone}`;
    else html += candleHtml(style, high ? 'candle' : 'candle side');
  });
  el.innerHTML = html;
  document.body.prepend(el);
  if (!oddStyle) return null;
  // The odd candle sits outside the aria-hidden sky so it can take clicks and focus.
  const holder = document.createElement('div');
  holder.className = 'sky odd';
  holder.style.zIndex = '2';
  holder.innerHTML = candleHtml(oddStyle, 'candle unlit side', 'button', 'type="button" aria-label="An unlit candle"');
  document.body.prepend(holder);
  return holder.firstElementChild;
}

// ---------- wand sparkles ----------
let live = 0;
export function spark(x, y, n) {
  if (reduce) return;
  for (let i = 0; i < n; i++) {
    const s = document.createElement('i');
    const a = Math.random() * Math.PI * 2;
    const r = n > 1 ? 20 + Math.random() * 45 : 6 + Math.random() * 14;
    s.className = 'spark';
    s.style.cssText = `left:${x}px;top:${y}px;--dx:${(Math.cos(a) * r).toFixed(1)}px;--dy:${(Math.sin(a) * r + (n > 1 ? 0 : 18)).toFixed(1)}px;--sz:${(3 + Math.random() * 4).toFixed(1)}px`;
    document.body.appendChild(s);
    live++;
    s.addEventListener('animationend', () => { s.remove(); live--; }, {once: true});
  }
}
export const burst = (el, n = 14) => { const r = el.getBoundingClientRect(); spark(r.left + r.width / 2, r.top + r.height / 2, n); };

export function wand() {
  if (!matchMedia('(pointer: fine)').matches) return;
  let last = 0;
  addEventListener('pointermove', e => {
    const now = performance.now();
    if (now - last < 28 || live > 40) return;
    last = now;
    spark(e.clientX, e.clientY, 1);
  });
  addEventListener('pointerdown', e => spark(e.clientX, e.clientY, 8));
}

// ---------- the owl and the wax seal ----------
const OWL = `<svg class="owl" viewBox="0 0 120 90" aria-hidden="true">
<path d="M22 46L4 39L9 50L4 59L24 54Z" fill="#6b4a2b"/><ellipse cx="50" cy="50" rx="30" ry="19" fill="#8a6239"/>
<ellipse cx="58" cy="56" rx="18" ry="11" fill="#dcc39c"/><path d="M52 66v-5M66 66v-5" stroke="#c79a3b" stroke-width="2.5" stroke-linecap="round"/>
<rect x="46" y="65" width="27" height="18" rx="2" fill="#f2e6c8" stroke="#b89a68"/><path d="M46 66L59.5 76L73 66" fill="none" stroke="#b89a68"/>
<circle cx="59.5" cy="75" r="3.2" fill="#8d1c22"/><path d="M72 27L74 15L81 24ZM87 23L93 13L95 25Z" fill="#6b4a2b"/>
<circle cx="83" cy="37" r="16" fill="#8a6239"/><circle cx="87" cy="39" r="10" fill="#e8d6b3"/>
<circle cx="90" cy="37" r="4.6" fill="#f2b233"/><circle cx="91" cy="37" r="2.2" fill="#1b120a"/><path d="M96 40L103 43.5L96 47Z" fill="#c79a3b"/>
<g class="wing"><path d="M34 46C42 14 66 6 78 15C66 21 60 33 58 46Z" fill="#6b4a2b"/><path d="M44 40Q52 26 66 18M50 44Q56 32 70 22" stroke="#4e341d" stroke-width="2" fill="none"/></g></svg>`;

export function flyOwl() {
  if (reduce) return;
  const holder = document.createElement('div');
  holder.innerHTML = OWL;
  const owl = holder.firstElementChild;
  document.body.appendChild(owl);
  void owl.getBoundingClientRect();
  owl.classList.add('fly');
  owl.addEventListener('animationend', () => owl.remove(), {once: true});
}

export const ICONS = '<svg width="0" height="0" style="position:absolute" aria-hidden="true"><symbol id="owl" viewBox="0 0 64 56"><path d="M15 6L23 17Q32 13 41 17L49 6L48 24Q53 33 50 42Q45 54 32 54Q19 54 14 42Q11 33 16 24Z" fill="currentColor"/><circle cx="24.5" cy="29" r="6.5" fill="none" stroke="#000" stroke-opacity=".38" stroke-width="2.2"/><circle cx="39.5" cy="29" r="6.5" fill="none" stroke="#000" stroke-opacity=".38" stroke-width="2.2"/><circle cx="24.5" cy="29" r="2.4" fill="#000" fill-opacity=".45"/><circle cx="39.5" cy="29" r="2.4" fill="#000" fill-opacity=".45"/><path d="M29.5 34L32 40L34.5 34Z" fill="#000" fill-opacity=".4"/><path d="M24 45Q28 48 32 45Q36 48 40 45" fill="none" stroke="#000" stroke-opacity=".3" stroke-width="2" stroke-linecap="round"/></symbol><symbol id="sock" viewBox="0 0 64 64"><path d="M21 3H43V14H21Z" fill="currentColor"/><path d="M22 14H42V33Q42 38 47 40L54 43Q61 47 58 54Q55 60 48 60H31Q21 60 21 50Z" fill="currentColor"/><path d="M21 7.5H43M21 11H43M23 49Q24 55 30 56M51 45Q56 48 55 54" fill="none" stroke="#000" stroke-opacity=".28" stroke-width="2" stroke-linecap="round"/></symbol></svg>';

export function sealSvg() {
  let s = '';
  for (let i = 0; i < 11; i++) {
    const a = i / 11 * Math.PI * 2;
    s += `<circle cx="${(50 + 41 * Math.cos(a)).toFixed(1)}" cy="${(50 + 41 * Math.sin(a)).toFixed(1)}" r="${(7 + rnd() * 3).toFixed(1)}" fill="#8d1c22"/>`;
  }
  return s + '<circle cx="50" cy="50" r="42" fill="#8d1c22"/><circle cx="50" cy="50" r="31" fill="#a52a33" stroke="#5e0f14" stroke-width="2.5"/><svg x="29" y="30" width="42" height="37" viewBox="0 0 64 56" color="#5e0f14"><use href="#owl"/></svg>';
}

// Every page: sky, sparkles and the owl and sock symbols.
export function setup(opts) {
  document.body.insertAdjacentHTML('afterbegin', ICONS);
  const odd = sky(opts);
  wand();
  return odd;
}

// ---------- the sock line ----------
// The elves work for socks: one per step per guest. A full line sets them free.
export const SOCK = (cls = '') => `<svg class="sock ${cls}" viewBox="0 0 64 64" aria-hidden="true"><use href="#sock"/></svg>`;
export const STEP_LABELS = {letter: 'Letters sent', answers: 'Every question answered', seal: 'Seals broken', found: 'Gifts found', wrapped: 'Gifts wrapped'};

export function sockLine(party) {
  const pct = party.max ? Math.round(party.socks / party.max * 100) : 0;
  const steps = Object.entries(STEP_LABELS).map(([k, label]) =>
    `<li><b>${party.steps[k]}</b><span>/${party.guests}</span> ${esc(label.toLowerCase())}</li>`).join('');
  return `<div class="sockline">
    <div class="meter" role="progressbar" aria-valuemin="0" aria-valuemax="${party.max}" aria-valuenow="${party.socks}" aria-label="Socks for the elves"><i style="--p:${pct}%"></i></div>
    <p class="count">${SOCK()}<span><b>${party.socks}</b> of ${party.max} socks${party.free ? '. <b>The elves are free!</b>' : ''}</span></p>
    <ul class="steps">${steps}</ul>
  </div>`;
}

// Socks fly up the page, once per device, when the line fills.
export function freeElves(key) {
  try { if (localStorage.getItem(key)) return; localStorage.setItem(key, '1'); } catch { /* fine */ }
  if (reduce) return;
  const colours = ['#c2416b', '#2f5d8a', '#3f6b3a', '#d0661e', '#e8c873', '#8d1c22'];
  for (let i = 0; i < 22; i++) {
    const s = document.createElement('div');
    s.className = 'flysock';
    s.innerHTML = SOCK();
    s.style.cssText = `left:${(Math.random() * 96).toFixed(1)}vw;--dx:${(Math.random() * 120 - 60).toFixed(0)}px;--r:${(Math.random() * 720 - 360).toFixed(0)}deg;animation-delay:${(Math.random() * 1.4).toFixed(2)}s;color:${colours[i % colours.length]}`;
    document.body.appendChild(s);
    s.addEventListener('animationend', () => s.remove(), {once: true});
  }
}
