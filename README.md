# The Owlery

A Secret Santa site for friends old and new. A host sets up a party and shares one link. Guests fill in a short "Pensieve" (this-or-that picks, sliders, a few prompts, allergies) instead of a wishlist. The host lets people in. Once sign-ups close, the host casts ***Donum Arcanum!*** and the house-elves draw names at random. Each Santa opens their own private page to see their giftee's answers, with optional AI gift ideas from Claude.

**Live at [the-owlery-gift.com](https://the-owlery-gift.com).** Anyone can host a party there, up to 3 a day; an invite code skips the limit. To look around with a sample party, run the [local demo](#try-it-locally-no-aws-needed): it comes with a sample party.

<p align="center">
  <img src="docs/screenshots/front.jpg" alt="The front page: The Owlery, how it works in five steps, and the form to host a party" width="49%">
  <img src="docs/screenshots/host.jpg" alt="The host's page: the guest link and an invitation ready to share" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/join.jpg" alt="A guest's view of the party on a phone: date, place, budget and how it works" width="30%">
  &nbsp;&nbsp;
  <img src="docs/screenshots/giftee.jpg" alt="A guest's page after the draw on a phone: who they're Secret Santa to, and what their giftee picked" width="30%">
</p>
<p align="center"><sub>Screenshots from the local demo party. Everyone in it is made up.</sub></p>

- **A guest list.** The host can write who's invited. Then only those names can join, by picking their name on the shared link, and they're in straight away. The host picks how many guests: up to 50 a party.
- **The elves draw by themselves** at a time the host picks, or the host casts the spell by hand.
- **An invitation to share:** drafted from the date, place, budget and deadline, yours to rewrite, ready for WhatsApp or iMessage.
- **+1s.** Guests can bring up to 3 (partner, friend, parent, sibling). A +1 comes along but isn't drawn and doesn't buy anything; the host sees what they like and gets them a gift.
- **Collaborators.** The host can give up to 5 people a co-host link to help run the party, on an honor code: let guests in, keep pairs apart, edit the guest list and details, draw, and make a guest a new link (the host page shows who made each one). Only the host sees who has whom, redraws, removes people after the draw and manages co-hosts. Co-hosts pick their own 6-digit code to get their page back.
- **Who has whom.** Only the host can see the pairs, and only by pressing a button; guests are told this up front. Hosts can keep pairs apart (couples, flatmates).
- **Socks for the elves.** Every step a guest finishes (letter, answers, seal, found a gift, wrapped it) earns the elves a sock. Each step counts once. When everyone has all 5, the elves go free.
- **Lost links.** Guests find their page again from any phone with their name and a 4-digit code, or the host gives them a new private link; hosts get theirs back with a 6-digit host code. Either way the old link stops working.
- **The unlit candle.** One candle on each guest's page isn't lit. Whoever lights it finds the host's secret prize.
- Everything about a party is deleted 30 days after gift night.

| Doc | What's in it |
|---|---|
| [docs/SPEC.md](docs/SPEC.md) | What it does: who can do what, the rules, the sock game, limits |
| [docs/DESIGN.md](docs/DESIGN.md) | How it works: architecture, data model, the draw, concurrency, security, costs |
| [docs/API.md](docs/API.md) | Every endpoint, with requests, responses and errors |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Running it locally, tests, the smoke test, the load test, project layout |

## Try it locally (no AWS needed)

```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/python dev/serve.py --demo
```

Open http://localhost:8787. Hosting needs no code; `local-test` works if you want to try one. `--demo` prints links for a sample party: a host, a collaborator, five guests and two +1s. The API runs against an in-memory fake of AWS, and AI ideas are placeholders.

## Put it on the web

### What you need from AWS

1. **An AWS account.** A personal one. Turn on MFA for the root user, then create a day-to-day IAM admin user (console access, `AdministratorAccess`) and sign in from the CLI with `aws login` as that user. No access keys.
2. **AWS CLI v2 and SAM CLI**, from the official macOS installers: [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) and [SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html). No Docker or Homebrew needed.
3. **A budget alert.** In Billing → Budgets, make a monthly budget of $5 with an email alert. It's free.
4. **Region:** `us-east-1` (the scripts default to it).

### Deploy

```bash
scripts/deploy.sh
```

It packages the API, installs the Anthropic SDK for Lambda, deploys the stack (about 5 minutes the first time; CloudFront takes the longest), uploads the pages and prints your site's address, like `https://d1234abcd.cloudfront.net`.

The live site is always exactly GitHub's `main`: commit and push first, then deploy. In a git checkout, `scripts/deploy.sh` stops if anything isn't committed, if this checkout has commits GitHub doesn't, or if GitHub has commits it doesn't (run `git pull`). That way a deploy never undoes an auto-fix, and an auto-fix never undoes a deploy.

Then:

```bash
scripts/invite.sh
```

prints a host invite code. Anyone can host without one (3 parties a day per address, 300 a day for the site); a code skips those limits, for people who host a lot. People can ask for one on the site's "ask for a code" page (`ask.html`, linked from the code box on the front page).

To be emailed when something breaks, and for each "ask for a code" request, deploy once with your address:

```bash
ALERT_EMAIL=you@example.com scripts/deploy.sh
```

AWS sends two confirmation emails (alerts, requests); click the link in each. Later deploys keep the address. The alarms: any server error, a crash or timeout, Lambda turning requests away, and the sweeper failing or stopping.

### See how it's doing

The stack makes a CloudWatch dashboard: page views by page and by day, business events (parties hosted, letters sent, draws, code requests), API calls by route with speed and errors, alarms, and the bots knocking on the door. Its address is the stack output `DashboardUrl`. Nothing on it holds names, emails, private links or IP addresses.

### Turn on AI gift ideas (optional)

Get an API key from the [Claude Console](https://platform.claude.com/), set a monthly spend limit there, then:

```bash
scripts/set-ai-key.sh
```

It asks for the key without echoing it and stores it in SSM Parameter Store as a SecureString. Until you do this, the "Ask the elves" button says ideas aren't switched on; everything else works.

The default model is Claude Opus 5.5. To spend about 1/40th as much, deploy with `AI_MODEL=claude-haiku-5-5 scripts/deploy.sh`. Refusal fallbacks are switched on (`fallbacks: "default"`), so if the model declines a request, the API retries it on a fallback model inside the same call.

### Let the elves fix reported bugs (optional)

Hosts and co-hosts can report a problem from their page. Claude answers questions on the spot, and a real bug can be fixed, checked and deployed by itself, with no one approving, as long as the fix keeps the [hard rules](docs/AUTOFIX_RULES.md) and two independent AI reviewers both approve it (see [DESIGN.md](docs/DESIGN.md#problem-reports-and-the-auto-fixer) for the checks and the rollback). It needs the AI key above and a GitHub repository. After a deploy (which creates two narrow AWS roles that GitHub signs in to, with no keys stored in GitHub):

```bash
gh api -X PUT "repos/OWNER/REPO/environments/production" --input - <<< '{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}'
gh api -X POST "repos/OWNER/REPO/environments/production/deployment-branch-policies" -f name=main -f type=branch
gh variable set AUTOFIX_AGENT_ROLE_ARN --body "$(aws cloudformation describe-stacks --stack-name owlery --query "Stacks[0].Outputs[?OutputKey=='AutofixAgentRoleArn'].OutputValue" --output text)"
gh variable set AUTOFIX_DEPLOY_ROLE_ARN --body "$(aws cloudformation describe-stacks --stack-name owlery --query "Stacks[0].Outputs[?OutputKey=='AutofixDeployRoleArn'].OutputValue" --output text)"
gh variable set AUTOFIX_ENABLED --body on
```

If your repository isn't this one, deploy with `GITHUB_REPO=OWNER/REPO GITHUB_SUBJECT=...`, where the subject is the `sub_claim_prefix` that `gh api repos/OWNER/REPO/actions/oidc/customization/sub` prints (GitHub names newer repositories by their ids in its sign-in tokens, older ones as `repo:OWNER/REPO`). To stop it: `gh variable set AUTOFIX_ENABLED --body off`. You get an email for every report and every fix shipped, rolled back or turned down. After an auto-fix, `git pull` before you deploy by hand: `scripts/deploy.sh` stops if your checkout is behind.

### The heading font (optional)

Headings use **Magic School** by FontMesa when it's there, and Cormorant Garamond otherwise. Download it yourself from 1001fonts, check its licence covers use on a website, and save it as `web/assets/fonts/magic-school.ttf`. It's in `.gitignore` so it never goes to GitHub.

### Your own domain (optional)

The site works without one, at its `https://dxxxx.cloudfront.net` address. A domain is nicer to share and to find on Google. All in the AWS console:

1. **Register it.** Route 53 → Registered domains → Register domains. A `.com` is about $13 a year (one year is the minimum; you can turn off auto-renew). Route 53 makes a hosted zone for it ($0.50/month). Registration can take up to a day; you get an email to confirm your contact address.
2. **Get a certificate.** Certificate Manager, region **N. Virginia (us-east-1)** (CloudFront only uses certificates from there) → Request → public certificate → your domain (for example `owlery.example.com`) → DNS validation → Request. Open it and press **Create records in Route 53**. It's issued in a few minutes. Certificates are free.
3. **Deploy with it:**
   ```bash
   DOMAIN=owlery.example.com CERT_ARN=arn:aws:acm:us-east-1:... scripts/deploy.sh
   ```
4. **Point the name at the site.** Route 53 → Hosted zones → your domain → Create record → the name → type A → Alias → "Alias to CloudFront distribution" → pick the Owlery's distribution. Do the same for type AAAA.

The pages' search and preview tags switch to the new address on that deploy. Later deploys keep the domain by themselves: `scripts/deploy.sh` reads it back from the stack when `DOMAIN` isn't set.

### Being found on Google

The front page has a description, a link-preview card, structured data, `robots.txt` and `sitemap.xml`, filled in with the site's address at deploy time. Guest, sign-up and host pages are marked `noindex`, and private links never reach a server, so only the front page is listed.

To be listed sooner than Google finds it by itself: [Google Search Console](https://search.google.com/search-console) → Add property → URL prefix → your site's address → verify with the HTML tag method (add the tag to `web/index.html` and redeploy) → Sitemaps → submit `sitemap.xml`. This works best with your own domain. Strangers who find it still need an invite code to host a party.

## What it costs

For 4 or 5 parties of around 15 people:

| Item | Monthly |
|---|---|
| KMS key that seals the draw | $1.00 |
| CloudFront, Lambda, API Gateway, DynamoDB, S3, logs | about $0 (inside the free tiers; a few cents at most) |
| Claude gift ideas, Opus 5.5 | about $0.01 to $0.03 per ask; 225 asks is $2 to $7 for the season |
| Claude gift ideas, Haiku 5.5 | under $0.20 for the season |
| A domain (optional) | about $1 ($13/year for a .com, plus $0.50/month for Route 53) |

So about **$1 a month** while the site exists, plus a few dollars of Claude in December. The site caps AI asks at 300 a month and 3 per Santa. Prices are list prices at the time of writing; check the AWS and Anthropic pricing pages.

To take it down: delete the CloudFormation stack. The table and the KMS key are kept on purpose (so a stray delete can't lose a party mid-December); delete them by hand afterwards, and schedule the key for deletion (it costs $1/month until then).

## Load test

`loadtest/run.py` seeds its own party, sends realistic traffic at the live site, prints latencies and error counts, then deletes everything it made. How to run it, and the last results, are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#load-test).

## A note on names

"Pensieve", "house-elf" and the rest come from the Harry Potter books and are Warner Bros. trademarks. That's fine for a private site among friends; don't sell it. Being listed on Google is fine; advertising it widely makes a takedown more likely.

---

Created by Albus2993, 2026
