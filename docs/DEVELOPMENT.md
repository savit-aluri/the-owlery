# Development

## Setup

Python 3.9 or newer locally (Lambda runs 3.13; the code stays 3.9-compatible so the Mac's own Python works).

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
```

## Run it

```bash
.venv/bin/python dev/serve.py --demo
```

- http://localhost:8787 (no code needed to host; the invite code `local-test` works too).
- The API runs in-process against [moto](https://github.com/getmoto/moto) (a fake DynamoDB and KMS in memory). Data is gone when you stop it.
- AI gift ideas are placeholders (`AI_FAKE`), so no key and no cost.
- The server sends the same Content Security Policy as production, so an inline script fails here too.
- `--demo` hosts a sample party (five waiting guests, two of them bringing a +1, and a collaborator, Priya) and prints the host link, Priya's link and every guest's link. The links change on every restart.

## Test

```bash
.venv/bin/python -m pytest backend/tests -q
node --test "web/tests/*.test.mjs"
```

157 server tests (about 20 seconds) and 3 browser-code tests (Node 22 or later; no packages needed).

- `test_draw_plan.py`: the draw on its own. Valid loops, blocked pairs, impossible groups, rough uniformity.
- `test_api.py`: whole flows through the real handler against moto. Hosting (open within 3 a day per IP and 300 for the site, a retry doesn't count twice, where hosts heard of us is counted and not stored), invite codes (typed loosely; only wrong codes count toward the hourly cap, and the 429 says when to come back), idempotent retries, name clashes, a full party with +1s and blocks, the draw, removal after the draw, AI limits and consent, the hidden candle, editing, the sweeper, the origin check.
- `test_features.py`: +1s (relations, never drawn, removing one keeps the pairs, host AI ideas and consent, no names in the AI brief); the host's pairs view (matches every guest's giftee, needs a draw); collaborators (they run the party with the host: let in, turn away, remove before the draw, block pairs with their name recorded, +1 ideas, close, reopen and draw, and every party detail; redraw, removing after the draw, the pairs and managing co-hosts still answer `403 host_only`; adding is idempotent and capped at 5, removing revokes the link, a collaborator link isn't a guest link); the sock game (who counts, each step counts once, a stale tab can't double count, the order rules, redraw and splice resets, the elves going free, the golden sock).
- `test_metrics.py`: one log line per API call, grouped by route with ids blanked (and `other` for unknown paths), and nothing personal in any line; business events follow a party from hosting to the draw, and a repeated tick isn't counted twice.
- `test_autofix_rules.py`: the auto-fixer's hard rules. `docs/AUTOFIX_RULES.md` and `scripts/autofix.py` list the same rules; a plain bug fix (including the first real one) passes; a sample change for each rule (a new table field, a widened role, a raised limit, a new log line, a network call, an edit to the rules or the trust page) is refused under that rule; size, tests and secrets; both reviewers must approve; names may move or be added but never disappear (R11).
- `test_reports.py`: problem reports (a how-to gets its answer and isn't queued; a co-host's bug is queued without the reporter's words; guests can't report; text and context are checked and capped; 5 a day per party; a failed triage still reaches the owner and gives back its AI ask; a "bug" that asks for more than a fix isn't queued).
- `web/tests/common.test.mjs`: party times in the party's time zone (and back, across daylight saving), "Thu, Dec 24 at 5:00 PM", and verbs that follow one host or several. `web/tests/browser.mjs` stands in for the little of a browser the page scripts touch when they load.
- `test_find_page.py`: "Find my page" (name and code give a new link and the old one stops; a wrong name and a wrong code get the same answer; 5 wrong codes lock it until the guest picks a new code; old letters without a code, and picking one later; codes are 4 digits and never stored as typed; removed guests can't come back this way; a retry gets the same answer; 20 tries an hour per IP).
- `test_find_host.py`: "Find my host page" (the host code gives a new host link and the old one stops, and the owner is emailed without the code or a link; a wrong code and a party without one get the same answer; 5 wrong codes pause it for an hour; 20 switch it off until the host picks a new code; older parties pick one on the host page; co-hosts can't pick it or see it; 6 digits, never stored as typed; a retry gets the same answer; 20 tries an hour per IP).
- `test_find_cohost.py`: "Find my co-host page" (a co-host's name and own 6-digit code give a new co-host link and the old one stops, the host is untouched and the owner is emailed; a wrong name, a wrong code and no code get the same answer; host and co-host codes don't cross; an hour's pause after 5, switched off after 20 until a new code; a removed co-host can't come back; retries; tries per address shared with the host code).
- `test_asks.py`: asking for an invite code (emailed to the owner once per email, typos and bots send nothing, 3 an hour per IP and 40 a day for the site, a request that couldn't be emailed can be sent again).
- `test_party_rules.py`: "Somewhere else" typed; the guest limit (the host picks 3 to 50, 25 if not, and parties made before keep 25; +1s don't count; every way out frees a place, after the draw too; host or co-host can change it, never below who's signed up or the guest list; 60 letters per address an hour); the guest list (only listed names, straight in, spelled as the host wrote it, taken names drop off, pruning, empty means open, a list edit racing a letter, host only, no repeats, no more names than places); the draw time (between close and the party, the elves draw once at it, a failed try is reported and not repeated, a draw by hand isn't redone); new links (old stops working, retries are fine, host only); writes that lose a race for an item (sent again after a short pause, `503 busy` if it never clears, a real condition failure never retried).

**Push first, then deploy.** `scripts/deploy.sh` deploys only a checkout that is exactly GitHub's `main`, so the live site never runs code GitHub doesn't have.

**Every change is backward compatible**, by a person or by the auto-fixer (R11 in [AUTOFIX_RULES.md](AUTOFIX_RULES.md)). Links already sent keep working, a page left open keeps working against the new server until it's reloaded, data already in the table stays readable, and what browsers remember (`owlery:links` and the rest) keeps its meaning. Add fields, codes, pages and keys; don't rename or remove them. If something has to go, keep accepting the old form until every party that used it has been deleted (30 days after its gift night).

Lint the template with `.venv/bin/pip install cfn-lint && .venv/bin/cfn-lint template.yaml`.

## Layout

```
backend/app/
  handler.py    Lambda entry points and the router
  services.py   hosting, joining, the guest page, the host page, the sweeper
  draw.py       planning the loop, sealing, committing, splicing
  ideas.py      Claude gift ideas: brief, call, cache, limits
  schema.py     the questions, and validation of everything clients send
  db.py         DynamoDB wrapper and the key layout
  seal.py       KMS sealing of pairs
  limits.py     rate limits and the monthly AI cap
  config.py     settings from environment variables
backend/tests/  pytest + moto
web/            the pages (plain HTML, CSS and ES modules; no build step)
  index.html    host a party          join.html   send a letter
  me.html       a guest's page        host.html   the host's page
  assets/       theme.css, common.js (sky, owl, API, links), letter.js (the questions), one script per page
  robots.txt, sitemap.xml, assets/og.jpg, assets/icon.svg   search and link previews (__SITE__ is filled in at deploy)
dev/serve.py    local server
dev/art/og.svg  source of the link-preview image
loadtest/run.py load test against the live site
scripts/        deploy.sh, invite.sh, set-ai-key.sh
docs/           SPEC.md (what), DESIGN.md (how), API.md, this file
template.yaml   the AWS stack (SAM)
mockups/        the first clickable prototype
```

## Conventions

- Every client value goes through `schema.py`. New fields need a validator and a test.
- Multi-item writes are transactions; anything that can race has a condition. Add the race to the table in DESIGN.md.
- Errors are `ApiError(status, code, message)`: a stable code for the pages, a message a guest can read.
- No inline scripts or `on*=` attributes (the CSP blocks them). Escape user text with `esc()` before it goes into HTML.
- Never log bodies, tokens or answers.

## The two-day plan

| When | What | Status |
|---|---|---|
| **Day 1**, Thu 3 Dec | Backend, the four pages, the hidden candle, tests, local server, AWS template, docs | Done |
| **Day 2**, Fri 4 Dec | +1s out of the draw, collaborators, the host's pairs view, the sock game, search metadata. Deployed to `us-east-1`; load test run (below). Still to do: the smoke test, the Claude key, two phones, GitHub | Mostly done |
| Sat 5 Dec | Host the real party from the front page, share the guest link | |
| Wed 9 Dec, 11:59 pm | Sign-ups close by themselves | |
| Thu 10 Dec | Let in anyone still waiting, block any pairs, press Draw | |
| Thu 24 Dec | Gift night | |
| 30 days later | The sweeper deletes the party | |

### Smoke test on real AWS (about 20 minutes)

1. Host a test party on the site with no code, and turn on +1s. (`scripts/invite.sh 2` makes a code if you're over today's limit.)
2. Open the guest link in a private window and send a letter with a +1, picking "Somewhere else" and typing where. Send another from your phone, and a third.
2a. Add a guest list with those three names and one more. Open the guest link again: only the fourth name is offered. Send a letter as them: they're in straight away. Take a name off and check it can't be used.
2b. Rewrite a line of the invitation and press "Share the invitation" on your phone: your text goes with the guest link at the end. Reload: your edit is still there.
3. On the host page, add a collaborator. Open their link in another private window: they see the guest list and socks, can let people in, and can change the notes and dates (and nothing else in Party details), but there's no draw, no blocks, no pairs, no +1 list.
4. As host: let everyone in, block a pair, cast *Donum Arcanum!*. The +1 isn't drawn and appears in "Your +1 shopping list".
5. Open each guest's link: one giftee each, nobody has themselves, the blocked pair isn't matched. Break the seal, tick Found and Wrapped: the socks go up by one each, and the host's sock line agrees.
6. "Show who has whom" on the host page matches step 5.
7. Ask the elves for ideas once, as a guest and for the +1 (needs the Claude key). Light the unlit candle.
8. CloudTrail → Event history, filter on `Decrypt`: the pairs view shows up as one call per pair.
9. Remove a guest and the collaborator; check both links stop working. Press "New link" for another guest: the old link stops working, the new one opens their page.
9a. Set the draw time a few minutes after closing sign-ups on a test party with 3 guests in: within 15 minutes of it, the elves have drawn.
10. Paste the site's address into a chat app: the preview card shows. `/robots.txt`, `/sitemap.xml`, `/trust.html` and the three guides load.
11. Leave the test party: the sweeper deletes it 30 days after its party date.

## Load test

```bash
eval "$(aws configure export-credentials --format env)"
.venv/bin/python loadtest/run.py
```

The first line hands the CLI's `aws login` session to Python for this terminal (the alternative is `pip install "botocore[crt]"`). The script reads the stack's outputs, writes a throwaway party of 25 guests (the cap) straight into the table through the app's own code (the live site allows only 20 letters per address an hour), then drives everything else through the live site:

| Scenario | What | Passes if |
|---|---|---|
| cap | with 24 guests in, 6 letters for the last place at the same moment (straight against the table) | exactly one gets in, five are told it's full |
| setup | let the 25 guests in, draw | all 25 drawn, no +1s |
| rush | all 25 open their page at the same instant, then break their seal | all 200; each has one giftee, nobody twice, matches the host's pairs |
| tabs | one guest ticks Found from 10 tabs at once | counted once; the party line is exact |
| steady | 10 requests/s for 60 s, pages and API mixed | no errors; API p95 under 1 s |
| spike | 40 requests/s at one route for 10 s | only 200 and 429 (API Gateway's 20/s limit), never 5xx |

It deletes the party at the end (`--cleanup` finishes a crashed run). Options: `--guests`, `--rps`, `--seconds`, `--spike-rps`, `--skip-spike`. It costs a few cents.

### Results, Fri 4 Dec 2026 (us-east-1, from a laptop on the US west coast)

The account allows 10 Lambdas at once (new accounts start at 10, not 1,000); an increase to 1,000 was requested the same day (Service Quotas → AWS Lambda → Concurrent executions; AWS opened a support case for it). All three runs below are at the limit of 10.

| | Run 1: pages didn't retry | Run 2: pages retry API Gateway's 503/429 | Run 3: the-owlery-gift.com, the 25-guest cap |
|---|---|---|---|
| **cap**, 6 letters for the last place at once | (not yet built) | (not yet built) | 1 in, 5 told it's full (after the fix below) |
| **rush**, every guest's page at the same instant, then every seal (30 guests; 25 in run 3) | **16 of 60 got 503** | 60 of 60 OK; 27 needed a retry; slowest page 3.3 s | 50 of 50 OK; 19 needed a retry; slowest page 3.1 s |
| steady, 10/s for 60 s | 600 of 600 OK, API p95 240 to 365 ms | 600 of 600 OK, API p95 235 to 345 ms | 600 of 600 OK, API p95 228 to 351 ms |
| pages (CloudFront) | p50 17 ms | p50 17 ms | p50 17 to 22 ms |
| tabs, Found from 10 tabs | counted once | counted once | counted once |
| spike, 40/s for 10 s | 82 got 429, no 5xx | 96 turned away at first; 8 still 429 after 3 retries; no 5xx | 95 turned away at first; 13 still 429 after 3 retries; no 5xx |
| draw (30, or 25 in run 3) / host's pairs view | 690 ms / 540 ms | 610 ms / 660 ms | 600 ms / 553 ms |
| checks passed | 7 of 11 | 11 of 11 | 13 of 13 |

Run 1's other failed checks followed from the 503s: everything that got through was correct (75 socks = 60 + 14 seals + 1 found).

Run 3's first try found a real bug. When the 6 letters for the last place arrived together, DynamoDB cancelled the ones that collided on the party's record with `TransactionConflict`, not a failed condition. The app didn't expect that, so those guests would have seen "Something went wrong" (a 500) instead of "This party is full". Writes that only lose a race are now sent again after a short random pause (see DESIGN.md, concurrency), with 3 new tests; the rerun above passed.

Once the quota increase is approved, run it again: the rush should need few or no retries. Check with `aws service-quotas get-service-quota --service-code lambda --quota-code L-B99A9384 --region us-east-1`.
