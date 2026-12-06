# The Owlery: product spec

A Secret Santa site for friends old and new, with a Harry Potter look (visuals and headings only; the questions are plain). A host sets up a party and shares one link. Guests send a short "letter" (a Pensieve of indirect questions) instead of a wishlist. The host lets people in. House-elves draw names in secret. Each guest opens their own private page to see their giftee's answers.

Created by Albus2993, 2026.

## People

| Who | How they get in | What they're for |
|---|---|---|
| **Host** | Anyone, from the front page (3 parties a day; an invite code skips the limits). Makes a party and a private host link | Runs the party |
| **Collaborator** (co-host) | The host makes them a private link | Helps run the party, on their honor: everything but who has whom, redrawing, removing people after the draw and managing co-hosts |
| **Guest** | The party's guest link (with a guest list, they pick their name from it); sending a letter gives them a private link | In the draw: gives one gift, gets one gift |
| **+1** | Added by their guest on the letter (name, relation, "what do they like?") | Comes along, **not in the draw**. Doesn't buy anything. The host gets them a gift. |

A +1 can be a Partner, Friend, Mom, Dad, Sibling or Other family. Up to 3 per guest, if the host allows +1s.

## Hosting, and invite codes

Anyone can host from the front page with no code: up to 3 parties a day from one address, and up to 300 a day for the whole site, a ceiling on bots and costs. A double tap or a retry of a party that was made doesn't count twice. An invite code skips both limits; it sits in a "Have an invite code?" box under the form.

The front page also asks, optionally, where the host heard of The Owlery (a guest, a friend, search, social media, news, other). That answer, and which page sent them (`?from=` on links from the guides, the trust page, guest pages and the sign-up page), is counted on the owner's dashboard and never kept with the party.

People who host a lot can ask for a code on `ask.html` (linked from the code box): their name, their email and an optional note. The site's owner gets an email, makes a code with `scripts/invite.sh` and replies by hand. The owner's address is never shown, and requests are deleted after 30 days.

## Who can do what

| | Host | Collaborator | Guest |
|---|---|---|---|
| Share and check the guest link, and write and send the invitation | ✓ | ✓ | |
| Make and prune the guest list | ✓ | ✓ | |
| Give a guest a new private link (lost link); the host page shows who made it | ✓ | ✓ | |
| See the guest list (names, how they know the host, status, socks) | ✓ | ✓ | |
| Let guests in or turn them away | ✓ | ✓ | |
| See the party's sock line | ✓ | ✓ | ✓ (once let in) |
| Remove someone before the draw | ✓ | ✓ | |
| Remove someone after the draw | ✓ | | |
| Keep pairs apart ("restrictions"); the host page shows who | ✓ | ✓ | |
| Close, reopen, draw | ✓ | ✓ | |
| Redraw | ✓ | | |
| See who has whom (on request) | ✓ | | |
| +1 shopping list and AI ideas for +1s | ✓ | ✓ | |
| Change the notes for guests and the dates (gift night, sign-ups close, the elves' draw) | ✓ | ✓ | |
| Change the name, place, budget, currency and +1s; set the secret prize, see who found it | ✓ | ✓ | |
| Add or remove collaborators | ✓ | | |
| Report a problem to the elves | ✓ | ✓ | |
| See their own giftee and that giftee's answers | | | ✓ |
| Tick "Found a gift" and "Wrapped it" | | | ✓ |
| Ask for AI gift ideas for their giftee (if the giftee opted in) | | | ✓ |
| Edit their own answers and their +1s' relation and likes | | | ✓ |

Nobody else sees a guest's answers: the host page never shows them, and other guests never see them. Only that guest's Santa does.

Co-hosts work on an honor code. A new link opens that guest's own page (their answers and, after the draw, their giftee), so it's for a guest who lost theirs. Each new link and each blocked pair carries the name of whoever made it, and the host page shows it.

## The season (Christmas 2026)

| When | What |
|---|---|
| Sat 5 Dec | Host the party, share the guest link |
| Until Wed 9 Dec, 11:59 pm | Guests send letters; host or collaborators let them in |
| Wed 9 Dec, 11:59 pm | Sign-ups close by themselves |
| Thu 10 Dec, 7 pm (the host picks) | The elves draw by themselves, or the host casts *Donum Arcanum!* by hand. Before then: let in anyone still waiting, keep pairs apart |
| 10 to 24 Dec | Guests break their seal, shop, tick found and wrapped |
| Thu 24 Dec, evening | Gift night |
| 30 days later | Everything about the party is deleted |

## Rules

**Signing up.** One letter per guest; names are unique within a party (ignoring case). Sending the same letter twice (a double tap, a retry) makes one guest. The host picks how many guests the party holds (**3 to 50**, 25 to start with) when they set it up, and can change it later in Party details, never below the guests who've signed up or the names on the guest list; co-hosts can too. +1s don't count towards it (each guest can bring up to 3). The letter after the last place is told the party is full, even if several arrive at the same moment. Turning a guest away or removing them frees their place. The name box asks for a real name (nobody can shop for "Captain Tinsel"). "How do you know the host?" offers Friend, School, Work, Family, A friend of a friend or Somewhere else; Somewhere else opens a box to say where. The +1 question says +1s are mostly for parents and family who don't swap gifts: anyone who'll bring a gift sends their own letter. Sign-ups close at the deadline or when the host closes them; the host can reopen before the draw if the deadline is moved later.

**The guest list.** The host can write the names of everyone they're inviting (up to the party's guest limit). With a list, only those people can join: the guest link shows the names not yet taken, each guest picks theirs, and they're in straight away (with their +1s), no approval needed. A taken name drops off the list. Someone could pick another person's name; the real person finds it gone and tells the host, who removes the impostor, which frees the name. The host can add or prune names at any time; taking a name off doesn't remove someone who already joined. An empty list means anyone with the link can ask to join and the host lets them in.

**Letting in.** Without a list, guests start as Waiting. Letting a guest in also lets in their +1s. Turning one away frees their name.

**The draw time.** The host can pick when the elves draw (suggested: 10 December, 7 pm), after sign-ups close and before the party. At that time (within 15 minutes) the elves draw the guests who are in; waiting guests aren't drawn. They try once: if the draw can't work (fewer than 3 guests, too many blocks), the host page says why and the host draws by hand. Drawing by hand earlier is fine; the elves then leave it alone. A new draw time gets a new try. No draw time: the host draws by hand.

**The invitation.** The host page drafts a message from the party's name, date, place, budget and sign-up deadline. The host (or a co-host) can rewrite any of it in the box; the guest link is added at the end when they share it to a chat app or copy it. Edits are kept in that browser. If the party details change after an edit, the page says so and offers to start again from the details.

**Reporting a problem.** At the bottom of the host page, the host or a co-host can tell the elves what went wrong. Their browser, time zone and the page's recent errors go with it, never a private link. Claude sorts it at once and the answer shows on the page: a how-to question gets told where to click; a feature request is noted; a real bug is queued for the auto-fixer, which fixes it with no one approving by hand, as long as the fix keeps the hard rules in [AUTOFIX_RULES.md](AUTOFIX_RULES.md) and two independent AI reviewers both approve it (see DESIGN.md). The site's owner gets an email for every report and for every fix that ships, is rolled back or is turned down. Reports are deleted after 30 days.

**Lost links.** A guest's private link is the key to their page. When they send their letter they also pick a 4-digit code (guests who signed up before codes are asked to pick one on their page). If they lose the link, or open the invitation on another phone, "Find my page" on the invitation takes their name and code and gives them a new link; the old one stops working at once. A wrong name and a wrong code get the same answer, 5 wrong codes lock that name, and each address gets 20 tries an hour. The host can always press "New link" next to their name and send them a new one instead.

Hosts pick a 6-digit host code when they make the party (parties made before host codes pick one on the host page). If the host loses their link, "Find my page" on the guest link has an "I'm the host" switch: the host code gives a new host link and the old one stops working. The code is longer than a guest's and wrong guesses cost more, because the host page shows who has whom and every guest knows the party's link: 5 wrong codes in a row pause it for an hour, and 20 in all switch it off until the host picks a new code on their page. The site's owner gets an email whenever a host page is found this way, or switched off.

Co-hosts pick their own 6-digit code on their co-host page (it's separate from the host code). With "I'm a co-host" in Find my page, their name and that code give a new co-host link, with the same limits and owner emails as the host code. A co-host with no code, or whose code was switched off, asks the host, who removes them and adds them again.

**Saving links.** Right after a letter is sent or a party is made, the page asks people to text or email the link to themselves, and the guest and host pages keep a reminder up until they do. An unfinished letter is kept on that device (never the code) until it's sent, sign-ups close, or 30 days pass.

**The draw.** Only guests who are in are drawn; waiting guests and +1s are not. The draw is one random loop (A gives to B, B to C, … back to A), so nobody draws themselves and every guest gives and gets exactly one gift. Blocked pairs never draw each other either way. It needs at least 3 guests. If no loop fits the blocks, the host is told to unblock a pair or let more guests in. Drawing twice changes nothing; *redraw* gives everyone a new giftee.

**After the draw.**
- Removing a guest: their Santa takes over their giftee; nobody else changes. If that would break a block or leave fewer than 3, the draw is undone and the host draws again.
- Removing a +1 changes no pairs.
- A guest let in after the draw waits for a redraw.
- A new block applies at the next draw.

**Who has whom.** The host can see every pair, only when they press "Show who has whom" and confirm. If the host is in the draw, this also shows them their own Santa. Guests are told up front, on the sign-up page, that only the host can see who has whom.

## The sock game

The house-elves do the work, and they work for socks. Each guest who is in can earn **5 socks**, one per step:

| Step | Earned when |
|---|---|
| Letter | The guest is in (their letter arrived) |
| Answers | Every this-or-that picked, a shop chosen, every written prompt answered |
| Seal | They broke the seal on their giftee (after the draw) |
| Found | They ticked "Found a gift" |
| Wrapped | They ticked "Wrapped it" (only after "Found") |

- **The party's line** is all socks from guests who are in, out of 5 per guest. It's shown to the host, collaborators and every guest who is in, as a bar with a count per step. It never shows who has whom.
- **A guest's own line** shows their 5 steps and what to do next. The host and collaborators see each guest's count (for example 3/5), never their giftee.
- **Each step counts once.** A double tap, a retry or a second tab never adds a sock twice. Each tick or untick moves the count by at most one, in order: you can't tick Found before breaking the seal, or Wrapped before Found, and you untick Wrapped before Found. A broken seal stays broken.
- **Resets.** A redraw (or an undone draw) gives everyone a new giftee, so Seal, Found and Wrapped start again. When a Santa takes over a removed guest's giftee, only that Santa's three after-draw socks start again.
- **Who counts.** Waiting guests see their own socks but don't count towards the party's line. Removed or turned-away guests' socks leave the line. +1s don't earn socks.
- **The elves go free** when every guest who is in has all 5 socks: socks fly up the page once on each device.
- **The golden sock.** A guest who lights the unlit candle (below) gets a golden sock on their own line. It doesn't count towards the 5, and the party line doesn't mention it, so nobody is tipped off.

## AI gift ideas

- **For guests:** "Ask the elves for gift ideas" under their giftee's answers, only if the giftee ticked the AI box on their letter. 3 asks per Santa.
- **For the host:** the same button next to each +1, only if the guest who brought them ticked the AI box.
- **What's sent to Claude:** the answers (or the +1's "likes" line), the relation for a +1, and the budget. No names, links or contact details.
- **What comes back:** five ideas, each with a title, one reason that names the answer it came from, and a rough price.
- Ideas are kept until the giftee changes their answers. The whole site makes at most 300 asks a month. A failed ask doesn't count.

## The unlit candle

One side candle in each guest's sky has no flame. Three quick taps light it and show the host's secret prize. Only guests who are in can find it. The host sees who found it, in order.

## Being found

- The front page has a description, a preview card for link sharing (WhatsApp, iMessage, Slack), structured data, a sitemap and robots.txt, so search engines can list it.
- The sign-up page has its own preview card ("You're invited to a Secret Santa") and isn't indexed. Guest and host pages aren't indexed.
- Private links live after `#`, so they're never sent to a server, a search engine or a preview bot.
- Three short guides answer what people search for, each with a button to host: keeping couples apart (`secret-santa-exclusions.html`), plus-ones (`secret-santa-plus-ones.html`) and no sign-up (`secret-santa-no-sign-up.html`). They're in the sitemap.
- `trust.html`, "How we keep your party safe", sets out the privacy promises and how bugs get fixed under the hard rules. It's linked from the front, host, sign-up and guide pages, and the auto-fixer may never edit it (R6).
- A guest's page ends with "Host your own Secret Santa", and the sign-up page with "Host your own party".
## Limits

| | |
|---|---|
| Guests per party | The host picks, 3 to 50 (25 to start with) |
| People per party (+1s included) | 200 |
| Names on a guest list | The party's guest limit |
| +1s per guest | 3 |
| Collaborators per party | 5 |
| Blocked pairs per party | 50 |
| AI asks per Santa, per +1, per site per month | 3, 3, 300 |
| Parties hosted without a code | 3 per IP per day, 300 a day for the site |
| Wrong invite codes / tries at hosting / letters, per IP per hour | 5 / 30 / 60 (mistakes in the party details aren't wrong codes; 60 letters so a big party can sign up on one office network) |
| Requests for an invite code | 3 per IP per hour, 40 a day for the site; one per email per 30 days |
| Ticks per guest per hour | 120 |

## Done means

Each rule above has an automated test in `backend/tests/` (119 tests, the auto-fixer's hard rules included), the load test passes against the live site (including the race for the last place), and the smoke test in DEVELOPMENT.md passes.
