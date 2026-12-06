# Design

What the site does, and who can do what, is in [SPEC.md](SPEC.md). This is how it works.

## Goals

1. Anyone with the link can ask to join and the host (or a collaborator) decides who's in, or the host writes a guest list and only those names can join, straight in.
2. No wishlists: Santas infer a gift from indirect answers, optionally helped by Claude.
3. The draw is random. Only the host can see who has whom, and only when they ask; collaborators and guests never.
4. +1s come along but aren't drawn; the host gets them a gift. Hosts can keep any pair of guests apart.
5. A sock game that rewards finishing each step, counted exactly once.
6. Reusable: any number of hosts. Built for 4 or 5 parties of about 15 people, fine at a hundred.
7. Cheapest reasonable hosting, nothing to patch, data deleted after the party.

Out of scope: accounts and passwords, email, payments, a mobile app.

## Architecture

```
browser ──► CloudFront ──┬──► S3 (private, via OAC)      the pages, robots.txt, sitemap.xml, preview image
                         └──► /api/* ──► HTTP API ──► Lambda (Python 3.13, arm64)
                                                        ├── DynamoDB (one table)
                                                        ├── KMS (seals the draw)
                                                        ├── SSM (Anthropic key)
                                                        └── Claude API (gift ideas)
EventBridge, every 15 min ──► Lambda "sweep": closes sign-ups at the deadline,
                                              deletes parties 30 days after gift night
```

One origin for pages and API, so no CORS. CloudFront adds a secret `X-Origin-Verify` header (the stack's UUID); the Lambda refuses requests without it, so the raw API Gateway address is useless on its own. Everything is in `template.yaml` (AWS SAM). `scripts/deploy.sh` fills the site's address into the pages' search and preview tags (`__SITE__`) before uploading them. It also stamps each deploy onto script and stylesheet addresses (`assets/join.js?v=<deploy time>`, and the same on every `import`). Browsers keep files for 5 minutes, so without the stamp a page opened just before a deploy could load a new script next to an old cached one that lacks what it needs, and show nothing.

## Who is who: private links, not accounts

| Who | Link | Role on the token |
|---|---|---|
| Host | Anyone hosts from the front page (3 a day per IP, 300 a day for the site; an invite code from `scripts/invite.sh` skips both), which creates a party and a **host link** | `host` |
| Collaborator | The host makes a **collaborator link** on the host page | `collab` |
| Guest | The public **guest link** lets them send a letter, which creates their **private link** | `guest` |

A private link is 32 random bytes made in the browser. The server stores only its SHA-256, so the database can't be turned back into links. The link lives after `#`, which browsers never send to a server or put in a `Referer`; pages send it in an `X-Santa-Link` header. Removing a guest or a collaborator revokes their link.

Host and collaborator open the same page. `GET /api/host` returns `role` and leaves out the collaborators list for a collaborator; every host-only route (who has whom, redraw, co-hosts) answers a collaborator with `403 host_only`, and so does removing someone after the draw. A collaborator may edit every party detail, including the guest limit. A party's time zone is set when it's created and never changes; the details form shows and reads times in that zone (named under the dates), so a host or co-host somewhere else still edits party time. The page hides the sections the API didn't send.

## Data model

One DynamoDB table, on-demand, `pk`/`sk` strings:

| pk | sk | What |
|---|---|---|
| `EVENT#<eid>` | `META` | details (including `drawAt`, and `maxGuests`, the host's guest limit; parties made before it hold 25), status, `rosterVersion`, `drawId`, blocked pairs (and `blockBy`: who blocked each, by name), the guest list (`listOnly`, `guestList`, `guestKeys`, `listVersion`), the elves' draw (`autoDrawTried`, `autoDrawError`), counters (`personCount`, `guestCount`, `secretCount`, `collabCount`), and for "Find my host page" `hostFindHash` (an HMAC of the 6-digit host code), `hostFindFails` and `hostFindLockUntil` |
| `EVENT#<eid>` | `PERSON#<pid>` | a guest (answers, how they know the host and `howElse`, consent, status, `tokenHash`, `linkBy`/`linkAt` (who made their last new link, and when), `prog`, `progRev`, and for "Find my page" `findHash` (an HMAC of the 4-digit code with a secret that isn't in the table) and `findFails`) or a +1 (`kind: family`, name, relation, likes, `bringerId`) |
| `EVENT#<eid>` | `NAME#<name>` | keeps guest names unique in a party |
| `EVENT#<eid>` | `DRAW#<drawId>#GIVER#<pid>` | who that guest gives to, sealed with KMS |
| `EVENT#<eid>` | `IDEAS#<pid>` | cached AI ideas and asks used, for a Santa or (host) for a +1 |
| `EVENT#<eid>` | `SECRET#<pid>` | found the unlit candle, with a rank |
| `EVENT#<eid>` | `COLLAB#<cid>` | a collaborator: name, token hash, and for "Find my co-host page" `findHash` (an HMAC of their 6-digit code over `<eid>:COLLAB:<cid>:<code>`), `findFails`, `findLockUntil` |
| `SLUG#<slug>` | `SLUG` | guest link → party |
| `TOKEN#<sha256>` | `TOKEN` | private link → role, party, person or collaborator |
| `INVITE#<sha256>` | `INVITE` | invite code, uses left |
| `USAGE#<yyyymm>` | `GLOBAL` | AI calls this month |
| `RL#<key>` | `<window>` | rate-limit counters (fixed windows); some are keyed by IP address, and each expires (TTL) two windows after it's made |
| `ASK#<sha256 of email>` | `ASK` | a request for an invite code: name, email, note; deleted after 30 days (TTL) |

GSI1 (`gsi1pk = "DUE"`, `gsi1sk = "<when>#<eid>"`) lists parties by their next deadline, so the sweeper reads only what's due. The next deadline (`next_due`) is sign-ups closing while open, then the draw time if there is one and the elves haven't tried yet, then deletion. After handling a party, the sweeper re-points it at its next deadline, so a party drawn by hand early simply moves on to its deletion date. Every item also carries a `ttl` 400 days out as a backstop.

Party states: `OPEN` → `LOCKED` (sign-ups closed) → `DRAWN`. Close and reopen move between the first two; redraw stays in `DRAWN`.

## The draw

1. Lock the party (`OPEN` → `LOCKED`) so nobody new can join.
2. Take every **guest** who is `APPROVED`. +1s are never drawn.
3. Plan **one loop**: A → B → C → … → A. Nobody draws themselves and no blocked pair sits next to each other. Random shuffles first (uniform over valid loops); a randomised backtracking search covers tightly constrained groups. Impossible groups (fewer than 3, too many blocks) get a clear error.
4. Seal each pair with KMS, using the party, draw and giver as encryption context, and write them under a new `drawId`. They're invisible until step 5.
5. **Commit**: one conditional update sets `status = DRAWN, drawId = <new>` only if the party is still `LOCKED` and `rosterVersion` hasn't moved. If someone was let in or blocked meanwhile, the draw fails cleanly and the host tries again. Leftover staged pairs are harmless and expire.

A loop makes dropping out easy: if a guest leaves after the draw, their Santa takes over their giftee and nobody else changes ("splice"). In the same transaction, that Santa's after-draw socks reset (their giftee changed). If the splice would pair a blocked pair or leave fewer than 3, the draw is undone and the host draws again. Removing a +1 touches no pairs.

### The elves' draw time

Every 15 minutes the sweeper closes sign-ups that are past their deadline and, for a closed party past its `drawAt`, draws. It first sets `autoDrawTried` with a condition (still `LOCKED`, same `drawAt`, not tried), so two sweeper runs can't both draw and a draw that can't work isn't retried every 15 minutes; then it runs the normal draw. A failure's message is kept in `autoDrawError` for the host page. Moving `drawAt` clears both, for a fresh try. A host who drew by hand first is left alone (the party is `DRAWN`, not `LOCKED`).

### Who can see the pairs

The table holds pairs only sealed. Each guest's page unseals only that guest's own pair. The host page never unseals anything until the host presses "Show who has whom", which calls `GET /api/host/pairs` (host token only). That unseals every pair, and each unseal is a KMS `Decrypt` call recorded in CloudTrail. Collaborators get `403`, guests `401`.

Anyone with full access to the AWS account could also call KMS directly; CloudTrail records that too. Guests are told on the sign-up page that the host can see who has whom.

## The sock game

Socks are **worked out, never counted up**. A guest's 5 steps come from what's stored:

| Step | From |
|---|---|
| letter | the guest exists |
| answers | `schema.profile_complete(profile)` |
| seal, found, wrapped | `PERSON.prog = {draw, seal, gift}`, but only if `prog.draw` is the party's current `drawId` |

The party's line sums the steps over guests who are `APPROVED`. Because nothing is incremented, a retry, a double tap or a second tab can't add a sock twice, and removing someone takes their socks with them.

Ticks go through `POST /api/me/progress` with a step and a target state (`done: true/false`), not a delta, so repeating a request is a no-op. `advance()` allows one change at a time, in order (seal → found → wrapped; untick in reverse). The write is a compare-and-set on `progRev`; if another tab got there first, it re-reads and tries again (up to 3 times), usually finding there's nothing left to do.

Resets need no mass update: a redraw or undo changes `drawId`, which makes every old `prog` stale. A splice removes the affected Santa's `prog` and bumps `progRev` in the same transaction.

## Correctness under concurrency and retries

| Risk | Defence |
|---|---|
| Double-click or retry on "send letter", "host party", "add collaborator" | The browser makes the link once per attempt; its hash is the idempotency key. A replay returns the first result. |
| Two people take the same name at once | `NAME#` item with `attribute_not_exists`, in the same transaction as the person. |
| Joining as the party fills or closes | `personCount` and `status` checked in the same transaction. |
| Host edits from two tabs | `detailsVersion` / `blocksVersion` / `profileVersion` compare-and-set; the loser gets "reload and try again". |
| Roster changes during a draw | `rosterVersion` checked at commit. |
| Two AI asks at once | A 60-second lease per Santa (or +1), plus `used < 3`, in one conditional update. |
| Two candle finders in the same second | An atomic counter hands out ranks. |
| A tick from a stale tab | Target-state requests, `progRev` compare-and-set, re-read and retry. Tested with a forced stale read. |
| A tick racing a redraw | The tick records the `drawId` it saw; if that's no longer current, it simply doesn't count. |
| A sixth collaborator, or two adds at once | `collabCount < 5` checked in the same transaction as the new token. |
| Several letters for the last place | `guestCount < maxGuests` checked in the same transaction as the new guest (against the stored limit, so a host lowering it at that moment can't let one past; a lower limit is itself conditional on `guestCount` and the guest list's size); every way out (turned away, removed, spliced, undone) gives the place back in its own transaction. The load test races 6 letters for the last place on the live table. |
| Two writes to the same item at the same instant | DynamoDB cancels a transaction that collides with another one on an item (`TransactionConflict`, or `TransactionConflictException` for a single write) without applying any of it. Every write goes through `Db._write`, which sends such a write again after a short random pause (25, 50, 100, 200, 400 ms, each times 0.5 to 1.5). Conditions are checked afresh, so the losers get their real answer ("full", "name taken"). A write whose condition really failed is never retried. If the item stays busy for about a second: `503 busy`, nothing saved. Found by the load test's last-place race. |
| A list edit while a letter is on its way | The letter's transaction also checks `listOnly` and `contains(guestKeys, name)`, so a name taken off a moment earlier can't get in (`list_changed`). Taken names are already unique via `NAME#`. |
| A guest list letter during a draw | It's let in at once, so it bumps `rosterVersion` like a host approval; a draw committing at that moment fails cleanly and is retried. |
| "Find my page" sent twice, or racing a new link from the host | Same as a new link: the new token is put with `attribute_not_exists`, the swap is conditional on the old `tokenHash` (`409 stale` if it moved), and a retry with the same hash answers `replayed`. Wrong codes count in `findFails`; at 5 the name is locked until the guest picks a new code from their page. |
| "Find my host page" sent twice, or racing another | The same steps on `META.hostTokenHash`: the new host token is put with `attribute_not_exists`, the old one revoked, and the swap is conditional on the old hash (`409 stale`); a retry with the same hash answers `replayed`. Wrong codes are counted with an atomic add, so a burst can't slip past the pause at 5 or the switch-off at 20. |
| "New link" pressed twice, or retried | The new token is put with `attribute_not_exists`; the person's `tokenHash` swap is conditional on the old one; a retry with the same hash is a no-op. |
| Two sweeper runs at the draw time | `autoDrawTried` is set with a condition before drawing: only one run draws. |
| Removing a collaborator twice at once | The delete is conditional; the loser's transaction cancels and is ignored. |
| Sweeper crashes half-way through deleting | `META` is deleted last, so the next run finishes the job. |

All reads that decide something are strongly consistent. Multi-item changes are DynamoDB transactions.

## Validation and limits

Everything from a client is checked in `backend/app/schema.py`: known fields only, NFKC-normalised text with control and bidi characters stripped, length caps, choices from fixed lists, times with a time zone, budget 1 to 10,000. Bodies over 16 KB are refused. Limits are in [SPEC.md](SPEC.md#limits); API Gateway also throttles at 20 requests/s, burst 50.

## Security notes

- Pages: strict Content Security Policy (scripts only from the site, no inline script), HSTS, `frame-ancestors 'none'`, `Referrer-Policy: no-referrer`. All user text is escaped before it touches the page. Guest and host pages carry `noindex`.
- Lambda role: this table, this KMS key, this one SSM parameter. Nothing else.
- The Anthropic key never leaves SSM except into Lambda memory. Answers sent to Claude carry no names and are marked as data, not instructions, and only for guests who opted in.
- Logs record method, route shape and error code. Never bodies, tokens or answers.
- S3 is private; only this CloudFront distribution can read it.

## Failure handling

- AWS busy: when API Gateway turns a request away itself (503: no Lambda free; 429: over 20/s), our code never ran, so the pages try again up to 3 times over about 3 s, with jitter. They tell the two apart by the body: API Gateway's has only a `message`, ours always has an `error` code, and ours are never retried. The load test (DEVELOPMENT.md) measured it: with the account's 10-Lambda limit, 30 pages opened at once went from 16 failures to none.
- Claude down, slow (25 s timeout) or rate-limited: a friendly message, the ask is given back, and nothing is cached.
- Claude refuses: refusal fallbacks are on (`server-side-fallback-2026-07-01`, `fallbacks: "default"`); if the whole chain refuses, a friendly message.
- A tick that fails leaves the checkbox as the server has it; the page shows the server's answer, never its own guess.
- Unknown errors: a 500 with a generic message; details only in CloudWatch (kept 14 days).
- Data loss: point-in-time recovery on the table, deletion protection on, and the table and key are kept if the stack is deleted.
- Being told: CloudWatch alarms email the owner (SNS topic `AlertTopic`, address set at deploy time as `ALERT_EMAIL`, never in the code) when the API answers any 5xx in 5 minutes, the API function crashes or times out, Lambda throttles 5 or more requests in 5 minutes, the sweeper fails, or the sweeper hasn't run for an hour. Each alarm also emails when it clears. Text messages can be added to the same topic once the account has an approved toll-free number.

## Metrics

Three sources, one CloudWatch dashboard (`owlery`, linked from the stack's `DashboardUrl` output):

| Source | What | Kept |
|---|---|---|
| CloudFront access logs, delivered as JSON to the `CdnLogs` log group | every page and file served: path, status, browser, referring site, country, bytes, time taken. No IP address, query string or cookie. API paths do include party slugs and person ids, so the log group stays private to the account. | 30 days |
| One JSON line per API call (`backend/app/metrics.py`, `t: "req"`) | route with ids blanked (`POST /api/host/people/{id}/approve`), status, error code, milliseconds | 90 days |
| One JSON line per business event (`t: "biz"`) | `party_hosted` (with `via`: code or open, `heardFrom`, `source`), `letter_sent`, `guest` (let in, turned away, removed; by host or co-host), `drawn`, `elves_draw`, `host_close`/`reopen`/`draw`/`redraw`, `details_edited`, `step` (a sock), `secret_found`, `cohost_added`, `ai_ideas`, `code_requested`, `sweep` | 90 days |

Page views are GETs of `/` or an `.html` page answered 2xx/3xx, minus browsers that name themselves as bots or link previewers (WhatsApp, Slack and others fetch a page to draw a preview). The dashboard's log widgets are Logs Insights queries, so there are no custom metrics to pay for; each refresh scans a few MB.

Two widgets show where new hosts come from: `party_hosted` by `via`, `heardFrom` (the front page's optional question) and `source` (`?from=` on links from the guides, the trust page, guest pages and the sign-up page, kept for the visit in `sessionStorage`), and parties per day, open or with a code. Neither answer is stored with the party.

## Problem reports and the auto-fixer

Hosts and co-hosts report problems from their page (`POST /api/host/reports`). Claude triages each one with a short guide to how the site is meant to work: a bug, a how-to, a feature request, or not a problem. The reporter sees its reply at once. Only a bug is queued, and only with a `fix_brief` that triage writes without names, addresses or anyone's words. A report asking for new abilities, data exports or different access rules is a feature, never a bug. The report itself stays in the table (30 days) and the owner's inbox.

`.github/workflows/autofix.yml` runs every 30 minutes and takes at most 3 bugs a day, one at a time. No person approves a fix. Instead, every fix must keep the hard rules in [AUTOFIX_RULES.md](AUTOFIX_RULES.md) (R1 to R11): the fixer reads them first, the script checks every changed line against them, and two reviewers judge the change by them.

| Job | Can reach | Does |
|---|---|---|
| take | the Claude key and the AUTOFIX queue (role `AutofixAgentRole`) | finds the oldest queued bug |
| fix | the same | Claude Code (`claude -p --bare`, edits and the two test runners only) writes a failing test and the fix |
| check | no AWS, read-only repo | allowed files only (`web/` pages and scripts, `backend/app/`, tests, docs; never the stack, scripts, workflows, dependencies or test fixtures), at most 400 lines, no deletions, no network calls, code from strings, secrets or other risky code; every changed line, added or removed, against R1 to R6 (no table, key or expiry changes; no access changes; no limit loosened; nothing new logged, emailed, sent to the AI or kept in the browser; nothing from outside; no edits to the rules, their test or the trust page) and R11 (no name that links, open pages or saved data depend on may disappear: API fields, error codes, paths, element ids, page links), each refusal naming its rule; then the new test must fail on the old code and every test must pass with the fix |
| review | the Claude key | two Claude reviewers, asked separately, each read only the diff, its title and the rules, never the report or each other's verdict: one judges security and privacy, the other correctness and scope. The fix goes on only if both approve; one no, an unreadable answer or a refusal stops it (`consensus` in `scripts/autofix.py`) |
| ship | the "production" environment (`AutofixDeployRole`: the queue, the pages bucket, the two functions' code, alarms, the owner's email) | commits as "Owlery auto-fixer", pushes to main, deploys (pages with `scripts/build_web.sh`, functions with `update-function-code`), then watches for 15 minutes: any new alarm or two failed site checks rolls the pages and functions back and reverts the commit |
| finish | the same | marks the bug and emails the owner when a fix isn't shipped (with the change attached) |

The jobs that run code the fixer wrote (fix, check) can only reach what the fixer already had. The jobs that can deploy never run that code, and text from a report reaches them only through environment variables. GitHub signs in to AWS with OIDC: no AWS keys live in GitHub, and only jobs in the `production` environment, which is limited to `main`, can take the deploy role. `scripts/deploy.sh` deploys only a checkout that is exactly GitHub's `main` (nothing uncommitted, nothing unpushed, nothing to pull), so the live site always matches `main`: a manual deploy can't undo an auto-fix, and an auto-fix's deploy can't undo a manual one. What's left is a cleverly worded report steering the fixer into a harmful change that passes every check; the hard rules, the risky-code scan and two reviewers that never see the report make that hard, not impossible. `backend/tests/test_autofix_rules.py` keeps the rules page and the script in step and tries a sample change against each rule. The first real fix shipped on 5 December 2026 (`3d348d1`) and held through its watch.

Off switch: the repository variable `AUTOFIX_ENABLED` (anything but `on`). Dry run: start the workflow by hand with "dry run" ticked; it does everything but push and deploy.

## Costs

About $1/month for the KMS key, plus $2/month for the toll-free number once SMS alerts are on. Logs, the dashboard (one of three free), the alarms (five of ten free) and alert emails stay in free tiers or cost cents at this size; everything else sits inside AWS free tiers at this size. Claude is pay-per-ask: about $0.01 to $0.03 an ask on Opus 5.5, much less on Haiku 5.5. Each problem report costs one triage call (counted in the same monthly AI cap); each auto-fix try is a Claude Code run plus one review, capped at 3 tries a day. GitHub Actions is free for a public repository. Details in the README.

## Alternatives considered

| Instead of | Why not |
|---|---|
| Cognito logins | Friends won't make accounts for a Secret Santa; private links are simpler and safe enough here. |
| Email (SES) | Needs domain verification and sandbox approval; links shared in group chats work fine. |
| WAF | $5+/month; rate limits in DynamoDB and API throttling cover this size. |
| A server (EC2, Lightsail) or PythonAnywhere | Something to patch and pay for all year. |
| Storing pairs in plain text | Anyone reading the table could see them, collaborators' access couldn't be enforced, and nothing would record a look. |
| Counting socks with `ADD socks 1` | A retry or a second tab would count twice, and removals would need matching subtractions. Deriving them from stored state can't drift. |
| Drawing +1s too | Asked against: a +1 is a guest's partner or parent along for the evening, not a player. |
| One-time invite links per guest | Stronger (only the person with the link could join as that name), but the host would have to send every guest their own link. The guest list with one shared link was judged enough, because the host can prune impostors. |
| Logins (Cognito, email codes) | Every guest would make an account and verify an email; the site would need to send mail. A 256-bit private link is as strong as a long password; the host's "New link" covers lost links. |
