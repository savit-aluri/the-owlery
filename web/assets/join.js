// The join page: a five-step letter, sealed and carried off by an owl.
import {$, api, at, burst, hostVerb, copy, day, esc, flyOwl, fragment, isKept, keepHtml, markKept, money, newLink, reduce, remember, saved, sealSvg, setup, sha256hex, shake, siteUrl, toast, when, wireKeep} from './common.js';
import {answered, avoidHtml, howHtml, pairsHtml, promptsHtml, readProfile, relHtml, shopsHtml, slidersHtml, total} from './letter.js';

setup();
const slug = fragment();
const NAMES = ['Your letter', 'Quick choices', 'In your words', "Owl's warnings", 'Seal it'];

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
  if (ev.status !== 'OPEN') {
    notice('Sign-ups have closed', `${ev.hostName} ${hostVerb(ev.hostName, 'has', 'have')} closed sign-ups for this party.`,
      mine ? `<a href="${esc(mine.url)}">Open your page</a>` : `If you already sent a letter, open the private link you got when you sent it. Lost it? Ask ${esc(ev.hostName)}: ${hostVerb(ev.hostName, 'they', 'they')} can send you a new one from ${hostVerb(ev.hostName, 'their', 'their')} page.`);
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
  addFam.addEventListener('click', () => { addRow(); famRows.lastElementChild.querySelector('[data-fam="name"]').focus(); });
  famRows.addEventListener('click', e => {
    const b = e.target.closest('[data-rm]');
    if (!b) return;
    b.closest('.famrow').remove();
    addFam.hidden = famRows.children.length >= schema.maxFamily;
  });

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
    link = link || newLink();
    nav.hidden = true;
    send.disabled = true;
    sealEl.classList.add('stamp');
    setTimeout(() => burst(sealEl), 300);
    const body = {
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
}

main();
