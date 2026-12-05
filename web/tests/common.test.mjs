// Tests for the browser code that doesn't need a page: run with `node --test web/tests/`.
// The auto-fixer proves a fix to page code with a test here (one that fails before the fix).
import assert from 'node:assert/strict';
import {test} from 'node:test';
import './browser.mjs';
import {at, hostVerb, manyHosts, toLocalInput, toUtc} from '../assets/common.js';

test('party times are read and shown in the party time zone, wherever the browser is', () => {
  assert.equal(toUtc('2026-12-24T17:00', 'America/Los_Angeles'), '2026-12-25T01:00:00.000Z');
  assert.equal(toUtc('2026-12-24T19:00', 'Asia/Kolkata'), '2026-12-24T13:30:00.000Z');
  assert.equal(toLocalInput('2026-12-25T01:00:00Z', 'America/Los_Angeles'), '2026-12-24T17:00');
  for (const [local, tz] of [['2026-03-08T03:30', 'America/Los_Angeles'], ['2026-12-31T23:59', 'Pacific/Auckland']]) {
    assert.equal(toLocalInput(toUtc(local, tz), tz), local);  // round trip, across daylight saving too
  }
});

test('the event time reads "Thu, Dec 24 at 5:00 PM"', () => {
  assert.match(at('2026-12-25T01:00:00Z', 'America/Los_Angeles'), /Dec 24 at 5:00\s?PM/);
});

test('verbs follow one host or several', () => {
  assert.equal(hostVerb('Sam', 'is', 'are'), 'is');
  for (const many of ['Sam & Alex', 'Ann and Ben', 'Ann, Ben', 'Ann + Ben']) assert.ok(manyHosts(many), many);
  for (const one of ['Sandy', 'Alexander', 'Andrea', '']) assert.ok(!manyHosts(one), one);
});
