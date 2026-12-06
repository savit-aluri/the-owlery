// The join page: a five-step letter, sealed and carried off by an owl.
import {$, api, at, burst, hostVerb, copy, day, esc, flyOwl, forget, fragment, isKept, keepHtml, markKept, money, newLink, reduce, remember, saved, sealSvg, setup, sha256hex, shake, siteUrl, toast, when, wireKeep} from './common.js';
import {answered, avoidHtml, howHtml, pairsHtml, promptsHtml, readProfile, relHtml, shopsHtml, slidersHtml, total} from './letter.js';

setup();
const slug = fragment();
const NAMES = ['Your letter', 'Quick choices', 'In your words', "Owl's warnings", 'Seal it'];

// An unfinished letter stays on this device until it's sent, so a reload or a closed tab loses nothing.
// The 4-digit code is never kept. It goes when the letter is sent, when sign-ups close, or after 30 days.
const DRAFT = `owlery:draft:${slug}`, MONTH = 30 * 864e5;
function readDraft() {
  try {
    const d = JSON.parse(localStorage.getItem(DRAFT) || 'null');
    return d && typeof d === 'object' && Date.now() - d.at < MONTH ? d : null;
  } catch { return null; }
}
const writeDraft = d => { try { localStorage.setItem(DRAFT, JSON.stringify(d)); } catch { /* private mode */ } };
function dropDraft() { try { localStorage.removeItem(DRAFT); } catch { /* fine */ } }

function notice(title, text, action = '') {
  $('notice-h').textContent = title;
  $('notice-p').textContent = text;
  $('notice-a').innerHTML = action;
  $('notice').hidden = false;
  $('prog').hidden = true;
}

function timeline(ev) {
  const steps = [
    ['Now', 'Send your letter', ev.listOnly ? 'Pick your name and fill in your Pensieve. About five minutes.' : 'Ask to join and fill in your Pensieve. About five minutes.'],
    ev.listOnly ? ['Straight away', "You're in", `You're on ${ev.hostName}'s list. You get a private link: keep it, it's your key.`]
      : ['Soon after', `${ev.hostName} ${hostVerb(ev.hostName, 'lets', 'let')} you in`, "You get a private link. Keep it: it's your key."],
    [day(ev.drawAt || ev.closeAt, ev.tz), 'The elves draw', 'Sign-ups close and every guest gets one giftee at random. Only the host can see who has whom.'],
    ['Until gift night', 'Find your gift', `Open your link to read your giftee's Pensieve, with AI gift ideas if they said yes. Up to ${money(ev.budget, ev.currency)}.`],
    [day(ev.partyAt, ev.tz), 'Gift night', 'Bring your gift and swap.'],
  ];
  $('how-steps').innerHTML = steps.map(([t, b, p], i) => `<li style="--i:${i}"><time>${esc(t)}</time><b>${esc(b)}</b><p>${esc(p)}</p></li>`).join('');
}

async function main() {
  if (!/^[a-z2-9]{10}$/.test(slug)) {
    $('intro').textContent = '';
    notice('This link is missing a piece', 'Ask your host for the full invitation link. It ends with # and ten letters and numbers.');
    return;
  }
  let data;
  try { data = await api('GET', `/events/${slug}`); }
  catch (e) { $('intro').textContent = ''; notice("We couldn't open this invitation", e.message); return; }
  const {event: ev, schema, guestList} = data;
  document.title = `${ev.title} · The Owlery`;
  $('title').textContent = ev.title;
  $('intro').textContent = `${ev.hostName} ${hostVerb(ev.hostName, 'is', 'are')} hosting a Secret Santa. Fill in a short letter to join; the house-elves do the rest.`;
  $('facts').innerHTML = [
    `Event: ${at(ev.partyAt, ev.tz)}`, `At ${ev.where}`, `Gifts up to ${money(ev.budget, ev.currency)}`,
    `Sign-ups close ${when(ev.closeAt, ev.tz)}`, ...(ev.drawAt ? [`Names drawn ${when(ev.drawAt, ev.tz)}`] : []),
  ].map(f => `<li>${esc(f)}</li>`).join('') + (ev.notes ? `<li>${esc(ev.notes)}</li>` : '');
  timeline(ev);
  $('how-q').textContent = `How do you know ${ev.hostName}?`;
  $('sent-host').textContent = ev.hostName;

  const mine = saved().find(s => s.kind === 'guest' && s.slug === slug);
  findPage(ev);
  if (ev.status !== 'OPEN') {
    dropDraft();
    notice('Sign-ups have closed', `${ev.hostName} ${hostVerb(ev.hostName, 'has', 'have')} closed sign-ups for this party.`,
      mine ? `<a href="${esc(mine.url)}">Open your page</a>` : `If you already sent a letter, open the private link you got when you sent it. Lost it? Use "Find my page" below, or ask ${esc(ev.hostName)} for a new one.`);
    return;
  }
  if (ev.listOnly && !guestList.length) {
    notice('Everyone on the list has joined', `Every name on ${ev.hostName}'s list has already sent a letter. If yours was one of them, ask ${ev.hostName}.`,
      mine ? `<a href="${esc(mine.url)}">Open your page</a>` : '');
    return;
  }
  letter(ev, schema, guestList);
  if (mine) {  // they've been here before: take them to their page first
    notice(`Welcome back${mine.name ? `, ${mine.name}` : ''}!`, "You've already sent your letter for this party.",
      `<span class="btns"><a class="btn next sm" href="${esc(mine.url)}">Open my page</a><button type="button" class="btn back sm" id="another">Write a letter for someone else</button></span>`);
    $('letter').hidden = true;
    $('another').addEventListener('click', () => {
      $('notice').hidden = true;
      $('letter').hidden = false;
      $('prog').hidden = false;
    });
  }
}

// Lost your link, or on another phone? Your name and 4-digit code make a new one, and the old one stops working.
// The host uses their 6-digit host code instead; a co-host, their name and their own 6-digit code.
function findPage(ev) {
  const bar = $('findbar'), box = $('find'), go = $('find-go'), err = $('find-err');
  bar.hidden = false;
  let who = 'guest', link = null;  // the link is made once, so a retry after a network blip gets the same answer
  const guestHelp = `No code, or can't remember it? Ask ${ev.hostName}: ${hostVerb(ev.hostName, 'they', 'they')} can send you a new link from the host page.`;
  const TEXT = {
    guest: {h: 'Find my page', go: 'Find my page', switch: "I'm a guest", code: 'Your 4-digit code', digits: 4,
            name: 'Your name, as you sent it', help: guestHelp,
            intro: "Your name and your 4-digit code bring you back to your page, on any phone or browser. You'll get a new private link, and the old one stops working."},
    host: {h: 'Find your host page', go: 'Find my host page', switch: "I'm the host", code: 'Your 6-digit host code', digits: 6,
           help: 'No host code yet? Pick one on your host page while you still have its link.',
           intro: "Your 6-digit host code brings back your host page, on any phone or browser. You'll get a new host link, and the old one stops working."},
    cohost: {h: 'Find your co-host page', go: 'Find my co-host page', switch: "I'm a co-host", code: 'Your 6-digit code', digits: 6,
             name: 'Your name, as the host added you',
             help: `No code yet? Pick one on your co-host page while you still have its link. Or ask ${ev.hostName} to remove you and add you again.`,
             intro: "Your name and your 6-digit code bring back your co-host page, on any phone or browser. You'll get a new co-host link, and the old one stops working."},
  };
  const mode = () => {
    const x = TEXT[who];
    $('find-h').textContent = x.h;
    $('find-intro').textContent = x.intro;
    $('find-name-f').hidden = !x.name;
    if (x.name) document.querySelector('label[for="find-name"]').textContent = x.name;
    $('find-code-l').textContent = x.code;
    $('find-code').maxLength = x.digits;
    $('find-code').placeholder = '0'.repeat(x.digits);
    $('find-code').value = '';
    go.textContent = x.go;
    // the two buttons switch to the other two ways back
    const others = ['guest', 'host', 'cohost'].filter(w => w !== who);
    for (const [id, w] of [['find-host', others[0]], ['find-cohost', others[1]]]) {
      $(id).dataset.who = w;
      $(id).textContent = TEXT[w].switch;
    }
    $('find-help').textContent = x.help;
    err.textContent = '';
    link = null;
  };
  mode();
  for (const id of ['find-host', 'find-cohost']) {
    $(id).addEventListener('click', () => { who = $(id).dataset.who; mode(); (TEXT[who].name ? $('find-name') : $('find-code')).focus(); });
  }
  $('find-open').addEventListener('click', () => {
    box.hidden = false;
    bar.hidden = true;
    box.scrollIntoView({behavior: reduce ? 'auto' : 'smooth', block: 'start'});
    $('find-h').focus({preventScroll: true});
  });
  $('find-close').addEventListener('click', () => { box.hidden = true; bar.hidden = false; $('find-open').focus(); });
  // Each way back: what to send, where, and which page and remembered link it gives.
  const run = async () => {
    const name = $('find-name').value.trim(), code = $('find-code').value.trim(), x = TEXT[who];
    if (x.name && !name) { shake(err, who === 'guest' ? 'Type your name as you sent it.' : 'Type your name as the host added you.'); $('find-name').focus(); return; }
    if (!new RegExp(`^[0-9]{${x.digits}}$`).test(code)) {
      shake(err, who === 'host' ? 'Your host code is 6 digits.' : `Your code is ${x.digits} digits.`); $('find-code').focus(); return;
    }
    link = link || newLink();
    go.disabled = true;
    try {
      const tokenHash = await sha256hex(link);
      if (who === 'guest') {
        const out = await api('POST', `/events/${slug}/find`, {body: {name, code, tokenHash}});
        const url = `${siteUrl('me.html')}#${link}`;
        const same = n => (n || '').toLowerCase() === out.name.toLowerCase();
        forget(e => e.kind === 'guest' && e.slug === slug && same(e.name) && e.url !== url);  // the old link stopped working
        remember({kind: 'guest', slug, title: ev.title, name: out.name, url});
        location.href = url;
      } else if (who === 'host') {
        const out = await api('POST', `/events/${slug}/find-host`, {body: {code, tokenHash}});
        const url = `${siteUrl('host.html')}#${link}`;
        forget(e => e.kind === 'host' && e.slug === slug && e.url !== url);  // the old host link stopped working
        remember({kind: 'host', slug, title: out.title, url});
        location.href = url;
      } else {
        const out = await api('POST', `/events/${slug}/find-cohost`, {body: {name, code, tokenHash}});
        const url = `${siteUrl('host.html')}#${link}`;
        forget(e => e.kind === 'co-host' && e.slug === slug && e.url !== url);  // the old co-host link stopped working
        remember({kind: 'co-host', slug, title: out.title, url});
        location.href = url;
      }
    } catch (e) {
      go.disabled = false;
      if (e.code !== 'offline') link = null;
      shake(err, e.message);
    }
  };
  go.addEventListener('click', run);
  for (const id of ['find-name', 'find-code']) $(id).addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); run(); } });
}

function letter(ev, schema, guestList) {
  const form = $('letter');
  form.hidden = false;
  $('how').innerHTML = howHtml(schema);
  // A party with a guest list: pick your name from it instead of typing one.
  if (ev.listOnly) {
    $('nm-f').hidden = true;
    $('pick-f').hidden = false;
    $('pick').innerHTML = guestList.map(n => `<label class="opt"><input type="radio" name="pick" value="${esc(n)}"><span>${esc(n)}</span></label>`).join('');
    $('pick-hint').textContent = `Don't see your name? It may already be taken. Ask ${ev.hostName}.`;
  }
  $('pairs').innerHTML = pairsHtml(schema);
  $('sliders').innerHTML = slidersHtml(schema);
  $('shops').innerHTML = shopsHtml(schema);
  $('prompts').innerHTML = promptsHtml(schema);
  $('nos').innerHTML = avoidHtml(schema);
  $('seal').innerHTML = sealSvg();

  // +1s: they come along, the host gets them a gift, they're never drawn
  const famBox = $('fam'), famRows = $('famrows'), addFam = $('addfam');
  let famN = 0;
  if (!ev.allowFamily) $('bring-f').hidden = true;
  $('bring').innerHTML = ['Just me', 'Bringing a +1'].map(v => `<label class="opt"><input type="radio" name="bring" value="${v}"><span>${v}</span></label>`).join('');
  // Most people who bring a partner expect them to be in the swap. Ask, and send swappers to their own letter.
  const host = esc(ev.hostName), swapBox = $('swapbox');
  $('swap').innerHTML = [['yes', "Yes, they'd like to swap"], ['no', 'No, just coming along']]
    .map(([val, text]) => `<label class="opt"><input type="radio" name="swap" value="${val}"><span>${text}</span></label>`).join('');
  $('fam-hint').innerHTML = `Lovely. A +1 comes along without being drawn, so they don't need to buy anything. ${host} ${hostVerb(ev.hostName, 'gets', 'get')} them a little something, so tell ${host} what they like.`;
  $('swap-more').innerHTML = [
    ev.listOnly ? `${host} ${hostVerb(ev.hostName, 'has', 'have')} a guest list, so ask ${host} to add their name first.` : '',
    `Sign-ups close on ${esc(day(ev.closeAt, ev.tz))}.`,
    `If you two are a couple, ask ${host} to keep you from drawing each other.`,
  ].filter(Boolean).join(' ');
  $('share-invite').addEventListener('click', async () => {
    const url = `${siteUrl('join.html')}#${slug}`;
    if (navigator.share) {
      try { await navigator.share({title: ev.title, text: `You're invited to ${ev.title}! Send your own letter here, so the elves draw you into the Secret Santa too.`, url}); return; }
      catch (ex) { if (ex.name === 'AbortError') return; }
    }
    await copy(url);
    toast('Invite link copied: send it to them');
  });
  $('addfam-other').addEventListener('click', () => {
    $('addfam-other').hidden = true;
    famBox.hidden = false;
    if (!famRows.children.length) addRow();
    famRows.querySelector('[data-fam="name"]').focus();
  });
  const addRow = () => {
    if (famRows.children.length >= schema.maxFamily) return;
    const i = famN++;
    famRows.insertAdjacentHTML('beforeend', `<div class="famrow"><div class="famhd"><b>Your +1</b>${famRows.children.length ? '<button type="button" class="rm" data-rm>Remove</button>' : ''}</div><div class="chips">${relHtml(schema, 'rel' + i)}</div><label class="lab sm" for="fn${i}">Their name</label><input type="text" id="fn${i}" data-fam="name" maxlength="40" placeholder="Asha"><label class="lab sm" for="fl${i}">What do they like?</label><input type="text" id="fl${i}" data-fam="likes" maxlength="160" placeholder="Gardening, old film songs, very strong chai"></div>`);
    addFam.hidden = famRows.children.length >= schema.maxFamily;
  };
  const famList = () => famBox.hidden ? [] : [...famRows.querySelectorAll('.famrow')].map(r => ({
    name: r.querySelector('[data-fam="name"]').value.trim(),
    rel: r.querySelector('input[type="radio"]:checked')?.value || '',
    likes: r.querySelector('[data-fam="likes"]').value.trim(),
  }));
  addFam.addEventListener('click', () => { addRow(); famRows.lastElementChild.querySelector('[data-fam="name"]').focus(); later(); });
  famRows.addEventListener('click', e => {
    const b = e.target.closest('[data-rm]');
    if (!b) return;
    b.closest('.famrow').remove();
    addFam.hidden = famRows.children.length >= schema.maxFamily;
    later();
  });

  // The draft: every answer except the code, and the +1 rows as a list.
  let draftTimer = 0, draftOff = false;
  const famRowsNow = () => [...famRows.querySelectorAll('.famrow')].map(r => ({
    name: r.querySelector('[data-fam="name"]').value, likes: r.querySelector('[data-fam="likes"]').value,
    rel: r.querySelector('input[type="radio"]:checked')?.value || '',
  }));
  const saveDraft = () => {
    if (draftOff) return;
    const fields = {}, checks = [];
    for (const el of form.elements) {
      const key = el.name || el.id;
      if (!key || el.id === 'findCode' || el.closest('.famrow') || !['text', 'textarea', 'range', 'radio', 'checkbox'].includes(el.type)) continue;
      if (el.type === 'radio' || el.type === 'checkbox') { if (el.checked) checks.push([key, el.value]); } else fields[el.id || key] = el.value;
    }
    writeDraft({at: Date.now(), step, maxSeen, fields, checks, fam: famRowsNow(), famOpen: !famBox.hidden});
  };
  const later = () => { clearTimeout(draftTimer); draftTimer = setTimeout(saveDraft, 300); };
  const stopDraft = () => { draftOff = true; clearTimeout(draftTimer); dropDraft(); };
  form.addEventListener('input', later);
  form.addEventListener('change', later);
  $('addfam-other').addEventListener('click', later);

  // Steps and candle progress
  const steps = [...form.querySelectorAll('.step')];
  const prog = $('prog'), plabel = $('plabel'), back = $('back'), next = $('next'), err = $('err');
  let step = 0, maxSeen = 0;
  prog.insertAdjacentHTML('afterbegin', NAMES.map((n, i) => `<button type="button" class="pc" data-i="${i}" aria-label="Step ${i + 1}: ${n}"><i class="glow"></i><i class="fl"><i class="flame"></i></i><i class="wick"></i><i class="wax"></i></button>`).join(''));
  const pcs = [...prog.querySelectorAll('.pc')];
  const paint = () => {
    pcs.forEach((b, i) => {
      b.classList.toggle('lit', i <= step);
      b.classList.toggle('cur', i === step);
      b.disabled = i > maxSeen;
      if (i === step) b.setAttribute('aria-current', 'step'); else b.removeAttribute('aria-current');
    });
    plabel.textContent = `Step ${step + 1} of ${NAMES.length}: ${NAMES[step]}`;
    back.style.visibility = step ? 'visible' : 'hidden';
    next.hidden = step === steps.length - 1;
  };
  const v = n => form.querySelector(`[name="${n}"]:checked`)?.value || '';
  const myName = () => ev.listOnly ? v('pick') : $('nm').value.trim();
  const howText = () => v('how') === 'Somewhere else' ? $('howElse').value.trim() || 'Somewhere else' : v('how');
  const fillSummary = () => {
    const p = readProfile(form, schema);
    const nos = [...p.avoid, ...(p.avoidElse ? [p.avoidElse] : [])];
    const rows = [
      ['Name', myName()],
      [`Knows ${ev.hostName} from`, howText()],
      ['Bringing', famList().map(f => f.name + (f.rel ? ` (${f.rel})` : '') + (f.likes ? `, likes ${f.likes}` : '')).join('; ')
        || (v('swap') === 'yes' && v('bring') === 'Bringing a +1' ? 'Just themselves. Their +1 is sending their own letter.' : 'Just themselves')],
      ['Could lose an afternoon in', p.shop],
      ['Pensieve', `${answered(p, schema)} of ${total(schema)} answered`],
      ['Owl never carries', nos.join(', ') || 'Nothing listed'],
    ];
    $('sum').innerHTML = rows.map(([k, val]) => `<div><dt>${esc(k)}</dt><dd>${esc(val || 'Not given')}</dd></div>`).join('');
  };
  const valid = () => {
    if (step !== 0) return true;
    const nm = myName();
    const msg = !nm ? (ev.listOnly ? 'Pick your name first.' : 'Tell us what to call you first.')
      : v('bring') === 'Bringing a +1' && !v('swap') ? 'Tell us if your +1 will swap gifts too.'
      : famList().some(f => !f.name) ? "Add a name for each +1 you're bringing." : '';
    if (msg) { shake(err, msg); if (!nm && !ev.listOnly) $('nm').focus(); } else err.textContent = '';
    return !msg;
  };
  const go = (n, anim = true) => {
    if (n < 0 || n >= steps.length) return;
    const cls = n >= step ? 'in-f' : 'in-b';
    steps[step].hidden = true;
    const s = steps[n];
    s.hidden = false;
    s.classList.remove('in-f', 'in-b');
    if (anim && !reduce) { void s.offsetWidth; s.classList.add(cls); }
    step = n;
    maxSeen = Math.max(maxSeen, n);
    err.textContent = '';
    if (n === steps.length - 1) fillSummary();
    paint();
    if (form.getBoundingClientRect().top < 0) form.scrollIntoView({behavior: reduce ? 'auto' : 'smooth', block: 'start'});
    if (anim) s.querySelector('h2').focus({preventScroll: true});
    later();
  };
  next.addEventListener('click', () => { if (valid()) go(step + 1); });
  back.addEventListener('click', () => go(step - 1));
  prog.addEventListener('click', e => {
    const b = e.target.closest('.pc');
    if (!b || b.disabled) return;
    const i = +b.dataset.i;
    if (i > step && !valid()) return;
    go(i);
  });
  form.addEventListener('submit', e => { e.preventDefault(); if (step < steps.length - 1 && valid()) go(step + 1); });
  form.addEventListener('change', e => {
    if (e.target.name === 'shop' && e.target.checked) burst(e.target.parentElement);
    if (e.target.name === 'how') {
      $('howElse-f').hidden = v('how') !== 'Somewhere else';
      if (!$('howElse-f').hidden) $('howElse').focus();
    }
    if (e.target.name === 'bring' || e.target.name === 'swap') {
      const bringing = v('bring') === 'Bringing a +1', swap = v('swap');
      $('swap-f').hidden = !bringing;
      swapBox.hidden = !bringing || swap !== 'yes';
      if (e.target.name === 'swap' && swap === 'yes') $('addfam-other').hidden = false;
      famBox.hidden = !bringing || !(swap === 'no' || (swap === 'yes' && $('addfam-other').hidden));
      if (!famBox.hidden && !famRows.children.length) addRow();
      if (e.target.name === 'swap') err.textContent = '';
    }
  });

  // Seal, send, fold, owl. The link is made once, so a retry after a network blip
  // replays the same letter instead of sending a second one.
  const sealEl = $('seal'), nav = $('nav'), send = $('send');
  let link = null;
  send.addEventListener('click', async () => {
    if (!/^[0-9]{4}$/.test($('findCode').value.trim())) {
      shake(err, 'Pick a 4-digit code first, so you can always find your page.');
      $('findCode').focus();
      return;
    }
    link = link || newLink();
    nav.hidden = true;
    send.disabled = true;
    sealEl.classList.add('stamp');
    setTimeout(() => burst(sealEl), 300);
    const findCode = $('findCode').value.trim();
    const body = {
      findCode,
      tokenHash: await sha256hex(link), name: myName(), how: v('how'),
      howElse: v('how') === 'Somewhere else' ? $('howElse').value.trim() : '', family: famList(),
      profile: readProfile(form, schema), aiConsent: $('ai').checked,
    };
    const pause = new Promise(r => setTimeout(r, reduce ? 0 : 900));
    let joined;
    try {
      joined = await api('POST', `/events/${slug}/join`, {body});
    } catch (e) {
      sealEl.classList.remove('stamp');
      nav.hidden = false;
      send.disabled = false;
      if (e.code === 'name_taken') { link = null; go(0); shake(err, e.message); if (!ev.listOnly) $('nm').focus(); return; }
      if (e.code === 'list_changed' || e.code === 'not_on_list') { link = null; go(0); shake(err, e.message); return; }
      if (e.code !== 'offline') link = null;
      shake(err, e.message);
      return;
    }
    await pause;
    const url = `${siteUrl('me.html')}#${link}`;
    remember({kind: 'guest', slug, title: ev.title, name: body.name, url});
    stopDraft();
    form.classList.add('fold');
    setTimeout(flyOwl, reduce ? 0 : 400);
    setTimeout(() => {
      form.hidden = true;
      const sent = $('sent');
      sent.hidden = false;
      $('mylink').value = url;
      $('open-me').href = url;
      $('keep').innerHTML = keepHtml(url, ev.title, {withCopy: false});  // Copy sits next to the link
      const kept = () => {
        $('keep-nudge').hidden = true;
        $('kept-p').hidden = false;
        $('open-me').textContent = 'Open my page';
      };
      wireKeep($('keep'), url, ev.title, kept);
      $('copy').addEventListener('click', async () => { if (await copy(url)) { markKept(url); kept(); } else $('mylink').select(); });
      // One gentle check before they leave without saving it.
      let nudged = false;
      $('open-me').addEventListener('click', e => {
        if (isKept(url) || nudged) return;
        e.preventDefault();
        nudged = true;
        $('keep-nudge').hidden = false;
        $('open-me').textContent = 'Open my page anyway';
      });
      sent.classList.remove('in-f'); void sent.offsetWidth; sent.classList.add('in-f');
      const inNow = joined && joined.status === 'APPROVED';
      if (inNow) $('sent-p').textContent = `You're on ${ev.hostName}'s list, so you're in. Your page shows your giftee once the elves draw.`;
      plabel.textContent = inNow ? "Sent. You're in." : 'Sent. Waiting for the host to let you in.';
      if (sent.getBoundingClientRect().top < 0) sent.scrollIntoView({behavior: reduce ? 'auto' : 'smooth', block: 'start'});
      $('hs').focus({preventScroll: true});
    }, reduce ? 0 : 1100);
  });
  paint();
  restoreDraft();

  function restoreDraft() {
    const d = readDraft();
    if (!d) return;
    for (const [k, val] of Object.entries(d.fields || {})) {
      const el = form.querySelector(`#${CSS.escape(k)}`) || form.querySelector(`[name="${CSS.escape(k)}"]`);
      if (el && el.id !== 'findCode' && !el.closest('.famrow') && typeof val === 'string') el.value = val;
    }
    for (const [n, val] of Array.isArray(d.checks) ? d.checks : []) {
      const el = form.querySelector(`[name="${CSS.escape(String(n))}"][value="${CSS.escape(String(val))}"]`);
      if (el && !el.closest('.famrow')) el.checked = true;
    }
    $('howElse-f').hidden = v('how') !== 'Somewhere else';
    // Let the +1 questions show what was picked, then fill in the +1s.
    form.querySelector('[name="swap"]:checked, [name="bring"]:checked')?.dispatchEvent(new Event('change', {bubbles: true}));
    if (d.famOpen && v('bring') === 'Bringing a +1' && v('swap') === 'yes') { $('addfam-other').hidden = true; famBox.hidden = false; }
    const fam = Array.isArray(d.fam) ? d.fam.slice(0, schema.maxFamily) : [];
    if (!famBox.hidden) {
      while (famRows.children.length < Math.max(1, fam.length)) addRow();
      fam.forEach((f, i) => {
        const row = famRows.children[i];
        row.querySelector('[data-fam="name"]').value = String(f.name || '');
        row.querySelector('[data-fam="likes"]').value = String(f.likes || '');
        const rel = f.rel && row.querySelector(`input[type="radio"][value="${CSS.escape(String(f.rel))}"]`);
        if (rel) rel.checked = true;
      });
    }
    const at = Math.min(Math.max(0, +d.step || 0), steps.length - 1);
    if (at && myName()) { maxSeen = Math.min(Math.max(at, +d.maxSeen || 0), steps.length - 1); go(at, false); }
    $('already').innerHTML = `We kept your unfinished letter on this device. <button type="button" class="btn back sm" id="draft-reset">Start over</button>`;
    $('already').hidden = false;
    $('draft-reset').addEventListener('click', () => { stopDraft(); location.reload(); });
  }
}

main();
