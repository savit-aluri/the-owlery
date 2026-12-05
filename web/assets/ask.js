// The "ask for an invite code" page: a name, an email and a note, sent to whoever runs the site.
import {$, api, flyOwl, setup, shake} from './common.js';

setup();

$('ask-form').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('err');
  const val = id => $(id).value.trim();
  if (!val('name')) { shake(err, 'Add your name first.'); $('name').focus(); return; }
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(val('email'))) {
    shake(err, 'Add an email we can send the code to.'); $('email').focus(); return;
  }
  const button = $('send');
  button.disabled = true;
  err.textContent = '';
  try {
    const out = await api('POST', '/invite-requests', {body: {
      name: val('name'), email: val('email'), note: $('note').value.trim(), website: $('website').value,
    }});
    $('sent-email').textContent = val('email');
    $('again').hidden = !out.again;
    $('ask-form').hidden = true;
    $('sent').hidden = false;
    flyOwl();
    $('sent-h').focus();
  } catch (ex) {
    shake(err, ex.message);
  } finally {
    button.disabled = false;
  }
});
