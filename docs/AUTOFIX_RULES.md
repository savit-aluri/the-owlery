# The auto-fixer's hard rules

The auto-fixer (`.github/workflows/autofix.yml`, `scripts/autofix.py`) fixes bugs that hosts and co-hosts report, and ships them with no person approving. These rules say what it may never do on its own. A fix that would need to break one isn't shipped: the owner gets an email saying it needs a human, with the proposed change attached, and nothing on the site changes.

Each fix passes five layers, in order. An earlier layer can't be overruled by a later one.

1. **The fixer's instructions.** Claude Code reads this page first and stops (`NOT_FIXABLE`) if the fix would break a rule.
2. **The script's checks.** Plain code, no AI: it checks every file and every changed line, added or removed, against the rules below. It can't be argued with.
3. **The tests.** A new test must fail on the old code and pass with the fix, and every other test must pass too.
4. **Two independent AI reviewers.** Both must approve (see R9).
5. **Live watch.** 15 minutes of alarms and site checks after it goes live, with an automatic rollback (see R10).

`backend/tests/test_autofix_rules.py` keeps this page and the script in step: every rule here has its check in the script, and the other way round.

### R1. Stored data stays as it is

*Protects:* every party's data, and the site's ability to read it.
A fix may not change what is stored or how: no new, renamed or removed fields, keys, indexes or expiry times, and no change to how the site reads or writes its table. Changes like these (a schema change or a data migration) can't be undone by a rollback, because the data is already written.
*Checked by the script:* `backend/app/db.py` is off limits, and in the rest of `backend/app/` any changed line that reads or writes the table, names a key or an expiry, or builds a database expression needs a human. The stack (`template.yaml`), where the table and its indexes live, is off limits under R5.

### R2. Who can see or do what stays as it is

*Protects:* the secret draw, guests' letters and every private link.
A fix may not change who can see or do what: hosts, co-hosts, guests and strangers keep exactly their access. Nobody but the host ever sees who has whom, guest answers reach only their Santa, and private links never appear in an address, a log or a page.
*Checked by the script:* the draw (`draw.py`), the sealing of secrets (`seal.py`) and the request handling with its routes and origin check (`handler.py`) are off limits. Elsewhere, any changed line about roles, access checks, link hashes, the public view of a party, giftees, or how the browser reads, sends or remembers a private link needs a human.

### R3. Limits and checks are never loosened

*Protects:* the service from abuse and runaway costs, and customers from spam.
A fix may not raise or remove a limit, a cap or a check: rate limits, the AI cap, guest and +1 limits, text lengths, or any setting.
*Checked by the script:* `config.py` and `limits.py` are off limits. Elsewhere, any changed line that sets a module-level constant, touches the rate limiter or the AI meter, changes a length in a validation call, or changes a form's `maxlength`, `min`, `max` or `required` needs a human.

### R4. Privacy, logs and deletion stay as they are

*Protects:* customers' personal details.
A fix may not change what is logged, emailed, sent to the AI or kept in the browser, or when data is deleted (30 days after gift night; reports after 30 days).
*Checked by the script:* `metrics.py` is off limits. Elsewhere, any changed line that logs, prints, emails, sends to the AI, stores in the browser, or deals with deletion dates and the sweeper needs a human.

### R5. Nothing new from outside

*Protects:* the service from supply-chain and data-leak risks.
A fix may only change the site's own pages, scripts, styles, server code, tests and docs. It may not touch the stack, permissions, the deploy and fix scripts, the workflows or dependencies, and it may not add network calls, outside addresses, tracking, code built from strings or hidden code.
*Checked by the script:* files outside the allowed list are refused, and a list of risky patterns (network calls, `eval`, outside URLs, inline scripts and the like) is refused in any added line that ships.

### R6. The rules can't change themselves

*Protects:* every rule above.
A fix may not edit these rules, the test that keeps them in step with the script, or the public promises on the trust page. The script and the workflows are already off limits under R5.
*Checked by the script:* `docs/AUTOFIX_RULES.md`, `backend/tests/test_autofix_rules.py` and `web/trust.html` are off limits.

### R7. One small, tested fix

*Protects:* the service from surprise changes.
A fix changes at most 400 lines, deletes no files, adds no binary files, and comes with a test that fails before the fix and passes after it. Every other test must still pass. A change that only touches tests or docs isn't a fix.
*Checked by the script and the tests.*

### R8. No secrets

*Protects:* the service's keys and accounts.
A fix may not contain anything that looks like a key, a token or a private key, in any file, tests included.
*Checked by the script.*

### R9. Two independent reviewers must agree

*Protects:* against the one thing a script can't see: a change that is legal line by line but wrong as a whole.
After the script and the tests pass, two separate AI reviewers read only the change, its title and these rules. Neither sees the bug report or the other's verdict. One judges security and privacy, the other correctness and scope (does it fix exactly the bug, and change nothing else for hosts and guests). The fix ships only if both approve. One "no", an unreadable verdict or a refusal stops it. There's no majority vote and no tie-break, so a single concern is enough to stop a fix.
*Checked by the script* (`consensus` in `scripts/autofix.py`).

### R10. Watched, reversible and capped

*Protects:* the live site while a fix lands.
At most 3 fixes a day, one at a time. Only the `main` branch can deploy, through a GitHub environment that holds the only deploy role. After a fix goes live it's watched for 15 minutes, and a new alarm or two failed site checks roll back the pages, the server code and the commit by themselves. The owner gets an email for every outcome, and one setting (`AUTOFIX_ENABLED`) turns the auto-fixer off.
*Checked by the workflow and the script.*

### R11. Every change is backward compatible

*Protects:* everyone mid-party: links already sent, pages already open, answers already saved.
A fix must keep working with everything that exists before it ships: every host, co-host and guest link already sent; pages still open in someone's browser, which keep running the old scripts against the new server until they reload; the data already in the table; and what browsers remember on the device. So it may add to the site's names (API fields, error codes, pages, the elements the pages look up, the keys browsers keep) but never rename or remove one.
*Checked by the script and by both reviewers:* in the code that ships, a name the old code used that disappears from its file needs a human: quoted keys and error codes in the server code and the pages' scripts, API paths, element ids and form names, and links between pages.

## What always needs a human

Anything that isn't backward compatible, any change to stored data or its shape, to who can see or do what, to the draw, to limits or costs, to privacy, logging or deletion, any new feature, any new dependency or outside service, and any change to the stack, permissions, scripts, workflows or these rules.

## Changing the rules

Only a person can, with a commit to `main`. Change this page, `scripts/autofix.py` and `backend/tests/test_autofix_rules.py` together, or the tests fail.
