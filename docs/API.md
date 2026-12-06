# API

All routes are under `/api`, JSON in and out, served from the same address as the pages.

**Private links** go in the `X-Santa-Link` header (the part of the link after `#`). Never in the URL.

**Errors** look like this, with a stable `error` code and a `message` safe to show people:

```json
{"error": "name_taken", "message": "Someone already signed up as Alex. Add a last initial so the host can tell you apart."}
```

| Status | Means |
|---|---|
| 400 | Something in the request is wrong (`invalid`, `bad_token`, `bad_person`, `bad_json`, `nope`) |
| 401 | The private link isn't valid (`bad_link`) |
| 403 | Not allowed (`bad_invite`, `host_only`, `not_on_list`, `not_yours`, `not_in`, `no_consent`, `not_yet`, `forbidden`, `no_match`) |
| 404 | No such party, person or route (`no_party`, `no_person`, `not_found`) |
| 405 | Wrong method for the route (`method`) |
| 409 | Conflicts with the current state (`closed`, `full`, `name_taken`, `stale`, `bad_state`, `roster_changed`, `draw_impossible`, `ideas_busy`, `not_drawn`, `no_giftee`, `token_taken`, `too_many`, `seal_first`, `found_first`, `unwrap_first`, `list_changed`) |
| 410 | The party's data has been deleted (`gone`) |
| 413 | Body over 16 KB (`too_big`) |
| 429 | Slow down (`slow_down`, `ideas_used`, `locked`) |
| 502 / 503 | Gift ideas unavailable (`ai_failed`, `ai_declined`, `ai_busy`, `ai_cap`, `ai_off`) |
| 503 | `busy`: a write kept colliding with other writes to the same party for about a second. Nothing was saved; try again. |

API Gateway can also answer **503 or 429 by itself**, before the app runs (no Lambda free, or over 20 requests/s). Those bodies are `{"message": "..."}` with no `error`. Nothing happened, so any request can be sent again: the pages retry up to 3 times (after about 0.4, 0.9 and 1.8 s, with jitter), then show "The elves are swamped right now".

## Public

### `GET /events/{slug}`
The party as guests see it, plus the questions. `drawAt` is when the elves draw by themselves (`""` if the host draws by hand). With a guest list (`listOnly: true`), `guestList` holds the names still free to pick; taken names are left out.

```json
{"event": {"slug": "na62fc38vb", "status": "OPEN", "title": "Friends' Christmas Swap", "hostName": "Sam",
           "where": "Sam's place", "notes": "", "partyAt": "2026-12-25T00:00:00Z", "closeAt": "2026-12-10T04:59:00Z",
           "drawAt": "2026-12-11T00:00:00Z", "tz": "America/New_York", "budget": 30, "currency": "USD",
           "allowFamily": true, "listOnly": true},
 "guestList": ["Finn", "Gwen"],
 "schema": {"pairs": [["Tea", "Coffee"], ...], "sliders": [["Homebody", "Adventurer"], ...],
            "shops": [{"n": "The bookshop", "d": "Books, journals, a quiet corner", "a": "#2f5d8a"}, ...],
            "how": [...], "avoid": [...], "relations": ["Partner", "Friend", "Mom", "Dad", "Sibling", "Other family"],
            "prompts": [{"id": "loved", "label": "...", "max": 120, "long": false, "ph": "..."}, ...],
            "currencies": [...], "maxFamily": 3}}
```

### `POST /events`
Host a party. `hostTokenHash` is the SHA-256 (hex) of the host link the browser made. Repeating the same request returns the same party with `"replayed": true`.

```json
{"inviteCode": "abcd-efgh-jkmn", "hostTokenHash": "<64 hex>", "hostCode": "604217", "heardFrom": "guest", "from": "plus-ones",
 "event": {"title": "...", "hostName": "...", "where": "...", "notes": "...",
           "partyAt": "2026-12-24T19:00:00-05:00", "closeAt": "2026-12-09T23:59:00-05:00",
           "drawAt": "2026-12-10T19:00:00-05:00", "tz": "America/New_York",
           "budget": 30, "currency": "USD", "allowFamily": true, "prize": "A box of fancy chocolates",
           "maxGuests": 25}}
```
→ `{"eventId": "...", "slug": "na62fc38vb"}`

`maxGuests` is how many guests the party holds (+1s don't count): a whole number from 3 to 50, `400 invalid` otherwise. It's optional (older pages don't send it); without it the party holds 25.

`hostCode` is optional in the API (older pages don't send it) and 6 digits when given (`400 invalid` otherwise): it lets the host get their page back from another browser (see `POST /events/{slug}/find-host`). It's kept only as an HMAC with a secret that isn't in the table. The home page asks for one.

`inviteCode` is optional. Without one, each IP can host 3 parties a day and the whole site 300 a day; past that is `429 slow_down`, saying when to come back (a code skips both). A retry of a party that was already made is answered before the limits are checked, so it doesn't count. `heardFrom` (`friend`, `guest`, `search`, `social`, `news` or `other`) and `from` (a page tag: up to 24 lowercase letters, digits or dashes) are optional, only counted in the `party_hosted` log line and never stored; anything else counts as blank.

The code is read loosely: any case, spaces, and missing or odd dashes (`ABCD EFGH JKMN` and `abcdefghjkmn` both work). A wrong or used-up code is `403 bad_invite`. Each IP gets 5 wrong codes an hour, then `429 slow_down` even for a right one, until the hour turns over; the message says how many minutes are left. Mistakes in the party details (`400`) don't count as wrong codes, only toward 30 tries an hour.

### `POST /invite-requests`
Ask the site's owner for an invite code, which skips the daily limits on hosting (the page `ask.html`, linked from the front page's code box).

```json
{"name": "Priya", "email": "priya@example.com", "note": "Office swap, about 15 people", "website": ""}
```
→ `{"ok": true}`, or `{"ok": true, "again": true}` if this email already asked in the last 30 days (no second email to the owner). The owner gets an email through SNS and replies by hand. `website` is a hidden field: if it's filled in (a bot), the answer is the same but nothing is kept or sent. Only accepted requests count toward the limits: 3 an hour per IP, 40 a day for the whole site (`429 slow_down`, saying when to come back). `503 not_sent` if the email couldn't go; nothing is kept, so sending again works.

### `POST /events/{slug}/join`
Send a letter. Idempotent on `tokenHash`. `family` is the guest's +1s (up to 3, only if the party allows them): they come along but aren't drawn. `howElse` is kept only when `how` is "Somewhere else" (up to 40 characters).

`findCode` is optional: 4 digits the guest picks so they can find their page again from another browser (see `POST /events/{slug}/find`). It's kept only as an HMAC with a secret that isn't in the table. The join page asks for one; letters from older pages without it are still accepted.

With a guest list, `name` must be on it (ignoring capitals; it's stored as the host spelled it) and the guest is `APPROVED` straight away, with their +1s; otherwise `403 not_on_list`. If the host edits the list at that moment, `409 list_changed`. A party holds as many guests as its host picked (`maxGuests`, 25 unless they changed it; +1s don't count): `409 full`. One address can send 60 letters an hour (`429`).

```json
{"tokenHash": "<64 hex>", "name": "Alex", "how": "Somewhere else", "howElse": "Book club", "aiConsent": true,
 "family": [{"name": "Pat", "rel": "Mom", "likes": "Gardening and mystery novels"}],
 "profile": {"pairs": ["Tea", "", "Night in", "", "", ""], "sliders": [30, 70, 40], "shop": "The bookshop",
             "avoid": ["Nuts"], "avoidElse": "", "loved": "...", "sun": "...", "learn": "...", "day": "..."}}
```
→ `{"pid": "a1b2c3d4e5f6", "status": "PENDING"}` (`"APPROVED"` with a guest list)

### `POST /events/{slug}/find`
"Find my page": a guest who lost their link, or is on another phone, gets a new one with their name and 4-digit code. The browser makes the new link, as for a letter; the old link stops working in the same step.

`{"name": "Alex", "code": "4821", "tokenHash": "<64 hex>"}` → `{"name": "Alex"}`

| Rule | Error |
|---|---|
| The name (read loosely, as for name clashes) must be a guest who's waiting or in and has picked a code; a wrong name and a wrong code get the same answer | `403 no_match` |
| After 5 wrong codes for a name, only a new code from the guest's page or a new link from the host helps | `429 locked` |
| 20 tries an hour per IP | `429 slow_down` |
| Sent again with the same `tokenHash` after it worked | `{"name": "Alex", "replayed": true}` |
| The link changed at the same moment | `409 stale` |

### `POST /events/{slug}/find-host`
"Find my host page": the host's 6-digit code gives a new host link, made by the browser; the old one stops working in the same step. The site's owner is emailed every time it works (the party's title, never the code or a link).

`{"code": "604217", "tokenHash": "<64 hex>"}` → `{"title": "Friends' Christmas Swap"}`

| Rule | Error |
|---|---|
| A wrong code, and a party with no host code, get the same answer | `403 no_match` |
| 5 wrong codes in a row pause it for an hour | `429 locked` (says how many minutes are left) |
| 20 wrong codes in all switch it off until the host picks a new code on their page; the owner is emailed | `429 locked` |
| 20 tries an hour per IP | `429 slow_down` |
| Sent again with the same `tokenHash` after it worked | `{"title": "...", "replayed": true}` |
| The host link changed at the same moment | `409 stale` |

### `POST /events/{slug}/find-cohost`
"Find my co-host page": a co-host's name (as the host added them, read loosely) and their own 6-digit code give a new co-host link, made by the browser; the old one stops working in the same step. Same limits as the host code, and the owner is emailed every time it works.

`{"name": "Priya", "code": "731904", "tokenHash": "<64 hex>"}` → `{"title": "Friends' Christmas Swap", "name": "Priya"}`

| Rule | Error |
|---|---|
| A wrong name, a wrong code, and a co-host with no code get the same answer | `403 no_match` |
| 5 wrong codes in a row pause it for an hour; 20 in all switch it off until they pick a new code (the owner is emailed) | `429 locked` |
| 20 tries an hour per IP, shared with `find-host` | `429 slow_down` |
| Sent again with the same `tokenHash` after it worked | `{"title": "...", "name": "...", "replayed": true}` |
| The co-host link changed at the same moment | `409 stale` |

## Guest (`X-Santa-Link: <guest link>`)

### `GET /me`
```json
{"event": {...public event...}, "schema": {...},
 "me": {"pid": "...", "name": "Alex", "how": "Work", "status": "APPROVED", "profile": {...}, "profileVersion": 2,
        "aiConsent": true, "hasCode": true,
        "family": [{"pid": "...", "name": "Pat", "rel": "Mom", "likes": "...", "status": "APPROVED"}]},
 "giving": [{"giverId": "...", "giverName": "Alex", "isMe": true,
             "giftee": {"name": "Dee", "kind": "guest", "how": "Family", "profile": {...}, "aiOk": true},
             "ideas": null}],
 "secret": null,
 "progress": {"party": {"guests": 5, "socks": 17, "max": 25, "free": false,
                        "steps": {"letter": 5, "answers": 5, "seal": 4, "found": 2, "wrapped": 1}},
              "mine": {"steps": {"letter": true, "answers": true, "seal": true, "found": false, "wrapped": false},
                       "socks": 3, "max": 5, "golden": false}}}
```
`giving` is empty until the draw, and for a guest let in after it. Otherwise it holds exactly one entry: this guest's giftee (always a guest; +1s aren't drawn). `family` lists the +1s this guest brought. `progress.party` counts guests who are in; `mine.golden` is true once this guest has lit the unlit candle (it isn't one of the 5).

### `PUT /me`
Edit answers. `version` is `me.profileVersion`; a stale one gets `409 stale`. Returns the same as `GET /me`.
```json
{"version": 2, "profile": {...}, "aiConsent": true, "family": [{"pid": "...", "rel": "Mom", "likes": "..."}]}
```

### `PUT /me/code`
Pick or change the 4-digit code for "Find my page" (guests who sent a letter before codes have none: `me.hasCode` is false). It also clears any wrong tries. `{"code": "4821"}` → `{"hasCode": true}`. Only while the guest is waiting or in (`403 not_in`).

### `POST /me/ideas`
`{"fresh": false}` → `{"ideas": [{"title": "...", "why": "...", "price": "$25"}], "left": 2}`.
Cached until the giftee changes their answers; `fresh: true` asks again (3 asks per Santa). `giverId` is accepted for older pages but must be the guest's own id (`403 not_yours`). `403 no_consent` if the giftee didn't opt in.

### `POST /me/progress`
Tick or untick a step. The body says the state wanted, not a change, so repeating it is harmless.

`{"step": "seal" | "found" | "wrapped", "done": true}` → the same as `GET /me`.

| Rule | Error |
|---|---|
| Only after the draw, for a guest who is in and was drawn | `409 not_drawn`, `403 not_in`, `409 no_giftee` |
| A broken seal can't be unbroken | `400 invalid` |
| Found and Wrapped need the seal broken | `409 seal_first` |
| Wrapped needs Found; untick Wrapped before Found | `409 found_first`, `409 unwrap_first` |
| Another tab changed it 3 times in a row | `409 stale` |
| 120 ticks an hour per guest | `429 slow_down` |

### `POST /me/secret`
`{"key": "the-unlit-candle"}` → `{"rank": 1, "prize": "A box of fancy chocolates"}`. Approved guests only; asking again returns the same rank.

## Host and collaborators (`X-Santa-Link: <host or collaborator link>`)

### `GET /host`
What everyone on this page sees:
```json
{"role": "host",
 "event": {...public event..., "personCount": 7, "guestCount": 5, "maxGuests": 25},
 "people": [{"pid": "...", "name": "Alex", "kind": "guest", "how": "Work", "rel": "", "bringerId": "",
             "status": "APPROVED", "createdAt": "...", "socks": 3},
            {"pid": "...", "name": "Pat", "kind": "family", "how": "", "rel": "Mom", "bringerId": "<Alex's pid>",
             "status": "APPROVED", "createdAt": "..."}],
 "draw": {"status": "DRAWN", "drawnCount": 5, "drawnAt": "...", "autoDrawTried": false, "autoDrawError": ""},
 "progress": {...same as progress.party on GET /me...}}
```
`role` is `host` or `collab`. `kind: family` is a +1. Only guests have `socks`. A guest given a new link by the host or a co-host has `"newLink": {"by": "Priya", "at": "..."}`. Never includes answers or pairs. `how` is what the guest typed if they picked "Somewhere else". `autoDrawTried` is set once the elves have tried to draw at `drawAt`; if it didn't work, `autoDrawError` says why and the host draws by hand.

The host and co-hosts also get:
```json
{"event": {..., "prize": "A box of fancy chocolates", "detailsVersion": 1},
 "hasCode": true,
 "blocks": [["<pid>", "<pid>"]],
 "blockBy": {"<pid>:<pid>": "Priya"},
 "secretFinders": [{"name": "Alex", "rank": 1, "foundAt": "..."}],
 "plusOnes": [{"pid": "...", "name": "Pat", "rel": "Mom", "likes": "Gardening and mystery novels",
               "bringerId": "...", "bringerName": "Alex", "status": "APPROVED", "aiOk": true, "ideas": null}],
 "guestList": {"version": 2, "names": [{"name": "Alex", "joined": true}, {"name": "Gwen", "joined": false}]}}
```
Only the host also gets `"collaborators": [{"cid": "a1b2c3d4e5f6", "name": "Priya", "createdAt": "..."}]`. `hasCode` is the caller's own code: the host code for the host, the co-host's own code for a co-host. `blockBy` names who kept each pair apart (pairs blocked before Dec 6, 2026 have no entry). Every action below returns this same view (as the caller's role sees it).

`PUT /host/code`: `{"code": "604217"}` → `{"hasCode": true}`. The host picks or changes the 6-digit host code; a co-host, their own 6-digit code (it never touches the host's). Clears wrong tries and any pause. `hasCode` is false for parties made before host codes and co-hosts added before co-host codes.

| Route | Body | Does | Collaborator? |
|---|---|---|---|
| `POST /host/people/{pid}/approve` | | Let a guest (and their +1s) in | ✓ |
| `POST /host/people/{pid}/reject` | | Turn a waiting guest away | ✓ |
| `POST /host/people/{pid}/remove` | | Take someone out; adds `"outcome"`: `removed`, or after the draw `spliced` or `undone` | Before the draw only |
| `PUT /host/event` | `{"version": 1, "event": {...fields to change...}}` | Edit details, including `drawAt` (`""` to draw by hand) and `maxGuests`. `409 stale` if the version moved. `409 too_small` if `maxGuests` is below the guests who've signed up or the names on the guest list. | ✓ |
| `PUT /host/guest-list` | `{"version": 2, "names": ["Alex", "Bea"]}` | Set the guest list, up to `maxGuests` names, no repeats. Empty means anyone with the link can ask. Taking a name off doesn't remove someone who joined. `409 stale` if the version moved. | ✓ |
| `POST /host/people/{pid}/new-link` | `{"tokenHash": "<64 hex>"}` | A new private link for a guest who lost theirs. The page makes it and shows it once; the old one stops working at once. Idempotent on `tokenHash`. The guest's row then shows who made it and when (`newLink`). | ✓ (on their honor: the link opens the guest's page) |
| `POST /host/blocks` | `{"a": "<pid>", "b": "<pid>"}` | Keep two guests apart (records who, in `blockBy`) | ✓ |
| `POST /host/blocks/delete` | `{"a": "<pid>", "b": "<pid>"}` | Unblock | ✓ |
| `POST /host/close` | | Close sign-ups | ✓ |
| `POST /host/reopen` | | Reopen (before the draw, deadline in the future) | ✓ |
| `POST /host/draw` | | Close sign-ups if open, then draw the guests who are in. Repeating it changes nothing. | ✓ |
| `POST /host/redraw` | | Draw again: every guest gets a new giftee | |
| `POST /host/collaborators` | `{"tokenHash": "<64 hex>", "name": "Priya"}` | Add a collaborator. The page makes the link and shows it once. Idempotent on `tokenHash`; up to 5 (`409 too_many`). | |
| `POST /host/collaborators/{cid}/delete` | | Remove a collaborator; their link stops working | |

A collaborator calling a route without a ✓ gets `403 host_only`. Before Dec 6, 2026 co-hosts could only let people in, turn them away and change the notes and dates.

### `GET /host/pairs`
Host only. Unseals every pair (each one a KMS call, recorded in CloudTrail), so the page asks first and never refreshes it by itself.
```json
{"pairs": [{"giver": "Alex", "giftee": "Dee"}, {"giver": "Bea", "giftee": "Eli"}], "drawnAt": "..."}
```
`409 not_drawn` before the draw.

### `POST /host/reports`
Host or collaborator. Report a problem: `{"text": "...", "context": {"page", "ua", "tz", "lang", "screen", "errors": [up to 5]}}` → `{"kind": "bug|how_to|feature|not_a_problem|unsorted", "reply": "...", "queued": true}`. Claude sorts it and writes the reply; a bug is queued for the auto-fixer with a brief that holds nobody's words or details (`AUTOFIX` partition). The report is kept 30 days and emailed to the owner. `unsorted` means the AI call failed or the monthly AI cap is used up: it's still stored and emailed. Text up to 1,500 characters. 5 a day per party, 30 a day for the site (`429 slow_down`). Guests can't report (`401`).

### `POST /host/plus-ones/{pid}/ideas`
Host or collaborator. AI gift ideas for a +1, from the relation and the "what do they like?" line. `{"fresh": false}` → `{"ideas": [...], "left": 2}`, cached like a Santa's.
`404 no_person` if it isn't a +1 who is waiting or in; `403 no_consent` if the guest who brought them didn't opt in. 30 asks an hour per party.
