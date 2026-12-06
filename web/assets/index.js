// The front page: host a party, or find your way back to one.
import {$, api, browserZone, copy, esc, flyOwl, isKept, keepHtml, markKept, newLink, remember, saved, setup, sha256hex, shake, siteUrl, toLocalInput, toUtc, wireKeep} from './common.js';

setup();

// Where this visit came from, when a link we posted says so (?from=hn). Not a secret; kept for this tab only.
const FROM_KEY = 'owlery:from';
try {
  const from = new URLSearchParams(location.search).get('from');
  if (from && /^[a-z0-9-]{1,24}$/.test(from)) sessionStorage.setItem(FROM_KEY, from);
} catch { /* private mode: we just don't count it */ }
const cameFrom = () => { try { return sessionStorage.getItem(FROM_KEY) || ''; } catch { return ''; } };

// Suggest Christmas Eve at 7 pm, with sign-ups closing on 9 December, in this browser's time zone.
const now = new Date();
const year = now > new Date(now.getFullYear(), 11, 9, 23, 59) ? now.getFullYear() + 1 : now.getFullYear();
$('partyAt').value = toLocalInput(new Date(year, 11, 24, 19, 0).toISOString());
$('closeAt').value = toLocalInput(new Date(year, 11, 9, 23, 59).toISOString());
$('drawAt').value = toLocalInput(new Date(year, 11, 10, 19, 0).toISOString());
$('partyHint').textContent = `Suggested: Christmas Eve, 24 December ${year}, 7 pm (${browserZone()}).`;

const mine = saved();
if (mine.length) {
  $('mine').innerHTML = mine.map(m => `<li><a href="${esc(m.url)}">${esc(m.title)}</a> <span class="muted small">${m.kind === 'host' ? 'you host' : m.kind === 'co-host' ? 'you co-host' : `you joined as ${esc(m.name || '')}`}</span></li>`).join('');
  $('mine-card').hidden = false;
}

let link = null;  // made once, so pressing the button twice can't host two parties
$('host-form').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('err');
  const val = id => $(id).value.trim();
  const missing = [['hostName', 'your name'], ['title', 'a party name'], ['where', 'where it is'],
    ['partyAt', 'when it is'], ['closeAt', 'when sign-ups close']].find(([id]) => !val(id));
  if (missing) { shake(err, `Add ${missing[1]} first.`); $(missing[0]).focus(); return; }
  if (!/^[0-9]{6}$/.test(val('hostCode'))) { shake(err, 'Pick a 6-digit host code, so you can always get back to your party.'); $('hostCode').focus(); return; }
  if (new Date($('closeAt').value) >= new Date($('partyAt').value)) { shake(err, 'Sign-ups need to close before the party.'); return; }
  const drawAt = $('drawAt').value;
  if (drawAt && !(new Date(drawAt) >= new Date($('closeAt').value) && new Date(drawAt) < new Date($('partyAt').value))) {
    shake(err, 'The elves draw after sign-ups close and before the party.'); $('drawAt').focus(); return;
  }
  const most = Number($('maxGuests').value);
  if (!Number.isInteger(most) || most < 3 || most > 50) { shake(err, 'Most guests: pick a number from 3 to 50.'); $('maxGuests').focus(); return; }
  link = link || newLink();
  const button = $('create');
  button.disabled = true;
  err.textContent = '';
  try {
    const out = await api('POST', '/events', {body: {
      ...(val('code') ? {inviteCode: val('code')} : {}), hostTokenHash: await sha256hex(link),
      heardFrom: $('heardFrom').value, from: cameFrom(), hostCode: val('hostCode'),
      event: {
        title: val('title'), hostName: val('hostName'), where: val('where'), notes: $('notes').value.trim(),
        partyAt: toUtc($('partyAt').value), closeAt: toUtc($('closeAt').value), drawAt: drawAt ? toUtc(drawAt) : '',
        tz: browserZone(),
        budget: Number($('budget').value), currency: $('currency').value, allowFamily: $('allowFamily').checked,
        prize: val('prize'), maxGuests: most,
      },
    }});
    const hostUrl = `${siteUrl('host.html')}#${link}`;
    const joinUrl = `${siteUrl('join.html')}#${out.slug}`;
    remember({kind: 'host', slug: out.slug, title: val('title'), url: hostUrl});
    $('hostlink').value = hostUrl;
    $('joinlink').value = joinUrl;
    $('preview').href = joinUrl;
    $('open-host').href = hostUrl;
    $('keep-host').innerHTML = keepHtml(hostUrl, val('title'), {withCopy: false});  // Copy sits next to the link
    wireKeep($('keep-host'), hostUrl, val('title'), hostKept);
    $('host-form').hidden = true;
    $('done').hidden = false;
    flyOwl();
    $('done').scrollIntoView({behavior: 'smooth', block: 'start'});
    $('done-h').focus({preventScroll: true});
  } catch (ex) {
    if (ex.code !== 'offline') link = null;
    if (/invite code/i.test(ex.message || '')) $('code-open').open = true;
    shake(err, ex.message);
  } finally {
    button.disabled = false;
  }
});
// Saving the host link matters most: there's no other way back to the party.
function hostKept() {
  $('host-kept').hidden = false;
  $('host-nudge').hidden = true;
  $('open-host').textContent = 'Open your host page';
}
$('copy-host').addEventListener('click', async () => {
  const url = $('hostlink').value;
  if (await copy(url)) { markKept(url); hostKept(); } else $('hostlink').select();
});
let nudged = false;  // one gentle check before they leave without saving it
$('open-host').addEventListener('click', e => {
  if (isKept($('open-host').href) || nudged) return;
  e.preventDefault();
  nudged = true;
  $('host-nudge').hidden = false;
  $('open-host').textContent = 'Open your host page anyway';
});
$('copy-join').addEventListener('click', () => copy($('joinlink').value));
