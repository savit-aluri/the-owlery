// The Pensieve questions, drawn from the schema the API sends, and read back into answers.
// Used by the join letter and by "edit my answers" on the guest page.
import {esc} from './common.js';

const opt = (type, name, v, checked = false) =>
  `<label class="opt"><input type="${type}" name="${esc(name)}" value="${esc(v)}"${checked ? ' checked' : ''}><span>${esc(v)}</span></label>`;

export const howHtml = (schema, picked = '') => schema.how.map(v => opt('radio', 'how', v, v === picked)).join('');

export function pairsHtml(schema, picks = []) {
  return schema.pairs.map((p, i) => `<fieldset class="pair"><legend class="sr">${esc(p[0])} or ${esc(p[1])}</legend>${opt('radio', 'p' + i, p[0], picks[i] === p[0])}<b>or</b>${opt('radio', 'p' + i, p[1], picks[i] === p[1])}</fieldset>`).join('');
}

export function slidersHtml(schema, values = []) {
  return schema.sliders.map((s, i) => `<div class="sl"><span>${esc(s[0])}</span><input type="range" id="s${i}" name="s${i}" min="0" max="100" value="${values[i] ?? 50}" aria-label="${esc(s[0])} or ${esc(s[1])}"><span>${esc(s[1])}</span></div>`).join('');
}

export function shopsHtml(schema, picked = '') {
  return schema.shops.map(s => `<label class="shop"><input type="radio" name="shop" value="${esc(s.n)}"${s.n === picked ? ' checked' : ''}><span class="front" style="--a:${esc(s.a)}"><span class="aw"></span><b>${esc(s.n)}</b><small>${esc(s.d)}</small><em class="tag">That's me</em></span></label>`).join('');
}

export function promptsHtml(schema, profile = {}) {
  return schema.prompts.map(p => {
    const attrs = `id="${p.id}" name="${p.id}" maxlength="${p.max}" placeholder="${esc(p.ph)}"`;
    const field = p.long ? `<textarea ${attrs}>${esc(profile[p.id] || '')}</textarea>` : `<input type="text" ${attrs} value="${esc(profile[p.id] || '')}">`;
    return `<div class="f"><label class="lab" for="${p.id}">${esc(p.label)}</label>${field}</div>`;
  }).join('');
}

export const avoidHtml = (schema, picked = []) => schema.avoid.map(v => opt('checkbox', 'no', v, picked.includes(v))).join('');

export function relHtml(schema, name, picked = '') {
  return schema.relations.map(r => opt('radio', name, r, r === picked)).join('');
}

// Read the answers back out of a form.
export function readProfile(form, schema) {
  const v = n => form.querySelector(`[name="${n}"]:checked`)?.value || '';
  const profile = {
    pairs: schema.pairs.map((_, i) => v('p' + i)),
    sliders: schema.sliders.map((_, i) => Number(form.querySelector(`#s${i}`).value)),
    shop: v('shop'),
    avoid: [...form.querySelectorAll('[name="no"]:checked')].map(c => c.value),
    avoidElse: form.querySelector('#noelse').value.trim(),
  };
  for (const p of schema.prompts) profile[p.id] = form.querySelector('#' + p.id).value.trim();
  return profile;
}

// How full the Pensieve is, for the summary.
export function answered(profile, schema) {
  return profile.pairs.filter(Boolean).length + (profile.shop ? 1 : 0) + schema.prompts.filter(p => profile[p.id]).length;
}
export const total = schema => schema.pairs.length + 1 + schema.prompts.length;

// A giftee's answers, for their Secret Santa to read.
export function pensieveView(profile, schema) {
  const picks = (profile.pairs || []).filter(Boolean);
  const words = schema.prompts.filter(p => profile[p.id]);
  const avoid = [...(profile.avoid || []), ...(profile.avoidElse ? [profile.avoidElse] : [])];
  return `<div class="pv">
    ${picks.length ? `<div><h3>They picked</h3><div class="picks">${picks.map(p => `<span>${esc(p)}</span>`).join('')}</div></div>` : ''}
    <div><h3>Where they sit</h3>${schema.sliders.map((s, i) => `<div class="bar"><span>${esc(s[0])}</span><i style="--v:${Number(profile.sliders?.[i] ?? 50)}%"></i><span>${esc(s[1])}</span></div>`).join('')}</div>
    ${profile.shop ? `<p><b>Could lose an afternoon in:</b> ${esc(profile.shop)}</p>` : ''}
    ${words.length ? `<dl>${words.map(p => `<dt>${esc(p.label)}</dt><dd>${esc(profile[p.id])}</dd>`).join('')}</dl>` : ''}
    <div class="warns"><b>Owl's warnings:</b> ${avoid.length ? esc(avoid.join(', ')) : 'nothing listed'}</div>
  </div>`;
}
