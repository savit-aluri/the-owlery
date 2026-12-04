"""Load test the live site: seed a throwaway party, send traffic at it, check the answers, clean up.

    .venv/bin/python loadtest/run.py                       a full party of 25 guests, all scenarios (about 2 minutes)
    .venv/bin/python loadtest/run.py --guests 10 --rps 15  a smaller party, more traffic
    .venv/bin/python loadtest/run.py --cleanup             delete what a crashed run left behind

Needs the AWS CLI signed in (`aws login`) to the account the stack is in. Sign-ups are written through the
app's own code straight into the table, because the live site allows only 20 letters per address an hour;
everything after that (letting guests in, the draw, the pages, ticks) goes through the real site.

Scenarios, in order:
  cap     with 24 guests in, 6 more send letters at the same moment for the last place: exactly one gets it
          (straight against the table, through the app's own code; only with --guests 25, the cap)
  rush    every guest opens their page at the same moment, then breaks their seal (draw night)
  tabs    one guest ticks "Found a gift" from 10 tabs at once; it must count once
  steady  a mix of pages and API calls at --rps for --seconds
  spike   --spike-rps at one API route for 10 s, past API Gateway's 20/s limit: expect 429s, never 5xx

Like the pages, it tries again (up to 3 times, about 3 s) when API Gateway itself turns a request away with
503 or 429; --no-retry shows the raw answers. The report shows both.

It costs a few cents at most. The party is deleted at the end, and if that fails, the sweeper deletes it
30 days after its (fake) party date.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import random
import secrets
import statistics
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import boto3  # noqa: E402

from app.config import Settings  # noqa: E402
from app.errors import ApiError  # noqa: E402
from app.handler import App  # noqa: E402

STATE = Path(__file__).with_name(".last-run.json")  # party id and invite hash only, never links
PROFILE = {"pairs": ["Tea", "Mountains", "Night in", "Savoury", "A good book", "Early bird"],
           "sliders": [30, 70, 40], "shop": "The bookshop", "avoid": ["Nuts"],
           "loved": "Old jazz records", "sun": "Pancakes, a long walk, a nap", "learn": "Pottery",
           "day": "Fresh bread from the bakery"}
MAX_GUESTS = 25  # the site's cap on guests per party (MAX_GUESTS in the stack)
PAGES = ["/", "/join.html", "/me.html", "/host.html", "/assets/theme.css", "/assets/common.js"]
RETRY_DELAYS = [0.4, 0.9, 1.8]  # seconds; the same as RETRY_DELAYS in web/assets/common.js


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# ---------- the stack ----------
class Stack:
    """Where the live site is, from the CloudFormation stack's outputs."""

    def __init__(self, name: str, region: str):
        self.region = region
        stacks = boto3.client("cloudformation", region_name=region).describe_stacks(StackName=name)["Stacks"]
        self.outputs = {o["OutputKey"]: o["OutputValue"] for o in stacks[0].get("Outputs", [])}
        self.site = self.outputs["SiteUrl"].rstrip("/")
        self.table = self.outputs["TableName"]

    def app(self) -> App:
        """The site's own code, pointed at the live table. Used only to write sign-ups and to clean up."""
        settings = Settings(table_name=self.table, kms_key_id="", origin_secret="", anthropic_key_param="",
                            ai_model="", ai_monthly_cap=0, ai_per_giver=3, ai_fake=True, max_people=100,
                            delete_after_days=30)
        return App(settings, resource=boto3.resource("dynamodb", region_name=self.region))


# ---------- HTTP with timings ----------
@dataclass
class Result:
    scenario: str
    route: str
    status: int        # what the guest ends up seeing, after any retries
    ms: float          # including retries and the pauses between them
    body: Any = None
    first: int = 0     # the first answer, before any retry
    tries: int = 1


def gateway_busy(status: int, body: Any) -> bool:
    """API Gateway turned the request away before the app ran (no Lambda free, or over its limit)."""
    return status in (503, 429) and isinstance(body, dict) and "error" not in body and "message" in body


class Client:
    """Keep-alive HTTPS, one connection per thread (like a browser tab), timing every request.
    Like the pages, it tries again when API Gateway itself says it's busy (unless retry is off)."""

    def __init__(self, site: str, retry: bool = True):
        self.host, self.retry = urlparse(site).netloc, retry
        self.local = threading.local()
        self.results: List[Result] = []
        self.lock = threading.Lock()

    def _conn(self) -> http.client.HTTPSConnection:
        if getattr(self.local, "conn", None) is None:
            self.local.conn = http.client.HTTPSConnection(self.host, timeout=30)
        return self.local.conn

    def call(self, scenario: str, method: str, path: str, *, route: str = "", link: str = "",
             body: Any = None, keep: bool = False) -> Result:
        headers = {"user-agent": "owlery-loadtest", "accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["content-type"] = "application/json"
        if link:
            headers["x-santa-link"] = link
        start = time.perf_counter()
        first, tries = 0, 0
        while True:
            tries += 1
            status, raw = self._send(method, path, data, headers)
            parsed: Any = None
            if keep or status >= 400:
                try:
                    parsed = json.loads(raw or b"null")
                except ValueError:
                    parsed = raw[:200].decode(errors="replace")
            first = first or status
            if self.retry and tries <= len(RETRY_DELAYS) and gateway_busy(status, parsed):
                time.sleep(RETRY_DELAYS[tries - 1] * (0.5 + random.random()))
                continue
            break
        ms = (time.perf_counter() - start) * 1000
        result = Result(scenario, route or f"{method} {path}", status, ms, parsed, first, tries)
        with self.lock:
            self.results.append(result)
        return result

    def _send(self, method: str, path: str, data: Optional[bytes], headers: Dict[str, str]) -> Tuple[int, bytes]:
        for attempt in range(2):  # one reconnect if the server closed an idle connection
            conn = self._conn()
            try:
                conn.request(method, path, body=data, headers=headers)
                resp = conn.getresponse()
                return resp.status, resp.read()
            except (http.client.HTTPException, OSError):
                conn.close()
                self.local.conn = None
        return 0, b""

    def ok(self, *args: Any, **kwargs: Any) -> Any:
        result = self.call(*args, keep=True, **kwargs)
        if result.status != 200:
            raise SystemExit(f"{result.route} failed: {result.status} {result.body}")
        return result.body


# ---------- the party ----------
@dataclass
class Party:
    eid: str
    slug: str
    invite_hash: str
    host: str
    guests: Dict[str, str] = field(default_factory=dict)  # name -> private link
    pids: Dict[str, str] = field(default_factory=dict)    # name -> pid


class Seeder:
    def __init__(self, stack: Stack):
        self.stack = stack
        self.app = stack.app()

    def seed(self, count: int) -> Tuple[Party, Optional[Counter]]:
        """Write the party and its guests. With a full party, the last place is raced for (see `cap`)."""
        invite = secrets.token_hex(8)  # the site lowercases codes before hashing them
        STATE.write_text(json.dumps({"eid": "", "inviteHash": sha(invite)}))
        self.app.events.db.table.put_item(Item={"pk": f"INVITE#{sha(invite)}", "sk": "INVITE", "uses": 1})
        now = datetime.now(timezone.utc)
        host = secrets.token_urlsafe(32)
        made = self.app.events.create({
            "inviteCode": invite, "hostTokenHash": sha(host),
            "event": {"title": "Load test party (deleted after the test)", "hostName": "Load test",
                      "where": "Nowhere", "notes": "", "tz": "UTC", "budget": 30, "currency": "USD",
                      "closeAt": (now + timedelta(days=2)).isoformat(timespec="seconds"),
                      "partyAt": (now + timedelta(days=3)).isoformat(timespec="seconds"),
                      "allowFamily": True, "prize": "Nothing, it's a test"}}, ip="loadtest-seed")
        party = Party(made["eventId"], made["slug"], sha(invite), host)
        STATE.write_text(json.dumps({"eid": party.eid, "inviteHash": party.invite_hash}))
        race = count == MAX_GUESTS
        for i in range(1, count + (0 if race else 1)):
            self._join(party, f"Guest {i:02d}", i)
        outcome = self._race(party, count) if race else None
        return party, outcome

    def _join(self, party: Party, name: str, i: int) -> None:
        link = secrets.token_urlsafe(32)
        family = [{"name": f"Plus one {i:02d}", "rel": "Partner", "likes": "Board games"}] if i % 4 == 0 else []
        out = self.app.guests.join(party.slug, {"tokenHash": sha(link), "name": name, "how": "Work",
                                                "family": family, "profile": PROFILE, "aiConsent": False},
                                   ip=f"loadtest-{i}")
        party.guests[name], party.pids[name] = link, out["pid"]

    def _race(self, party: Party, count: int) -> Counter:
        """Six letters for the last place, all at once, each from its own address."""
        start = threading.Barrier(6)

        def one(k: int) -> str:
            start.wait()
            try:
                self._join(party, f"Guest {count:02d} (try {k})", 100 + k)
                return "in"
            except ApiError as err:
                return err.code
        with ThreadPoolExecutor(6) as pool:
            return Counter(pool.map(one, range(1, 7)))

    def cleanup(self) -> bool:
        if not STATE.exists():
            return False
        state = json.loads(STATE.read_text())
        db = self.app.events.db
        meta = db.get(f"EVENT#{state['eid']}", "META") if state["eid"] else None
        if meta:
            self.app.events.delete_event(meta)
        db.delete(f"INVITE#{state['inviteHash']}", "INVITE")
        STATE.unlink()
        return True


# ---------- scenarios ----------
class LoadTest:
    def __init__(self, client: Client, party: Party, args: argparse.Namespace):
        self.c, self.p, self.args = client, party, args
        self.checks: List[Tuple[bool, str]] = []

    def check(self, passed: bool, what: str) -> None:
        self.checks.append((passed, what))
        print(f"  {'PASS' if passed else 'FAIL'}  {what}")

    def cap(self, outcome: Optional[Counter]) -> None:
        if outcome is None:
            print(f"cap: skipped (only with --guests {MAX_GUESTS})")
            return
        print(f"cap: with {MAX_GUESTS - 1} guests in, 6 letters for the last place at the same moment")
        self.check(outcome == Counter({"in": 1, "full": 5}), f"exactly one got in, the rest were told it's full: {dict(outcome)}")
        view = self.c.ok("cap", "GET", "/api/host", route="GET /host", link=self.p.host)
        self.check(view["event"]["guestCount"] == MAX_GUESTS, f"the party holds {view['event']['guestCount']} guests, the cap")

    def setup(self) -> None:
        print("Letting everyone in and drawing, through the live site")
        for name, pid in self.p.pids.items():
            self.c.ok("setup", "POST", f"/api/host/people/{pid}/approve", route="POST /host/people/approve",
                      link=self.p.host)
        view = self.c.ok("setup", "POST", "/api/host/draw", route="POST /host/draw", link=self.p.host)
        self.check(view["draw"]["status"] == "DRAWN" and view["draw"]["drawnCount"] == len(self.p.guests),
                   f"the draw took all {len(self.p.guests)} guests and none of the +1s")

    def rush(self) -> None:
        print("rush: every guest opens their page at once, then breaks their seal")
        links = list(self.p.guests.values())
        with ThreadPoolExecutor(len(links)) as pool:
            pages = list(pool.map(lambda l: self.c.call("rush", "GET", "/api/me", route="GET /me", link=l,
                                                        keep=True), links))
            ticks = list(pool.map(lambda l: self.c.call("rush", "POST", "/api/me/progress", route="POST /me/progress",
                                                        link=l, body={"step": "seal", "done": True}), links))
        retried = sum(r.tries > 1 for r in pages + ticks)
        self.check(all(r.status == 200 for r in pages + ticks),
                   f"{len(pages) + len(ticks)} requests, all 200 in the end ({retried} needed a retry)")
        giftees = Counter(r.body["giving"][0]["giftee"]["name"] for r in pages if r.status == 200 and r.body["giving"])
        mine = {n: pages[i].body["giving"][0]["giftee"]["name"] for i, n in enumerate(self.p.guests)
                if pages[i].status == 200 and pages[i].body["giving"]}
        self.check(len(mine) == len(links) and all(g != n for n, g in mine.items())
                   and set(giftees.values()) == {1} and set(giftees) == set(self.p.guests),
                   "every guest has one giftee, nobody has themselves, nobody is had twice")
        pairs = self.c.ok("rush", "GET", "/api/host/pairs", route="GET /host/pairs", link=self.p.host)["pairs"]
        self.check({r["giver"]: r["giftee"] for r in pairs} == mine, "the host's pairs match what each guest sees")
        self.mine = mine

    def tabs(self) -> None:
        print("tabs: one guest ticks “Found a gift” from 10 tabs at once")
        name, link = next(iter(self.p.guests.items()))
        with ThreadPoolExecutor(10) as pool:
            ticks = list(pool.map(lambda _: self.c.call("tabs", "POST", "/api/me/progress", route="POST /me/progress",
                                                        link=link, body={"step": "found", "done": True}), range(10)))
        codes = Counter(r.status for r in ticks)
        self.check(set(codes) <= {200, 409}, f"10 ticks: {dict(codes)} (200, or 409 stale after 3 lost races)")
        me = self.c.ok("tabs", "GET", "/api/me", route="GET /me", link=link)
        self.check(me["progress"]["mine"]["socks"] == 4, f"{name} has 4 socks: letter, answers, seal, found (once)")
        n = len(self.p.guests)
        party = me["progress"]["party"]
        self.check(party["socks"] == 3 * n + 1 and party["max"] == 5 * n,
                   f"the party line reads {party['socks']} of {party['max']} (expected {3 * n + 1} of {5 * n})")

    def _mixed(self) -> None:
        roll = random.random()
        if roll < 0.30:
            path = random.choice(PAGES)
            self.c.call("steady", "GET", path, route=f"GET page {path}")
        elif roll < 0.50:
            self.c.call("steady", "GET", f"/api/events/{self.p.slug}", route="GET /events/{slug}")
        elif roll < 0.80:
            self.c.call("steady", "GET", "/api/me", route="GET /me", link=random.choice(list(self.p.guests.values())))
        elif roll < 0.90:
            self.c.call("steady", "POST", "/api/me/progress", route="POST /me/progress",
                        link=random.choice(list(self.p.guests.values())), body={"step": "seal", "done": True})
        else:
            self.c.call("steady", "GET", "/api/host", route="GET /host", link=self.p.host)

    def _open_loop(self, rps: float, seconds: float, fn: Any) -> None:
        """Send at a fixed rate whatever the responses do, as real visitors would."""
        total, start = int(rps * seconds), time.perf_counter()
        with ThreadPoolExecutor(64) as pool:
            futures = []
            for i in range(total):
                delay = start + i / rps - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
                futures.append(pool.submit(fn))
            wait(futures)

    def steady(self) -> None:
        print(f"steady: {self.args.rps:g} requests/s for {self.args.seconds} s, pages and API mixed")
        self._open_loop(self.args.rps, self.args.seconds, self._mixed)
        rows = [r for r in self.c.results if r.scenario == "steady"]
        bad = [r for r in rows if r.status != 200]
        api = sorted(r.ms for r in rows if "page" not in r.route and r.status == 200)
        p95 = api[int(len(api) * 0.95) - 1] if api else 0
        self.check(not bad, f"{len(rows)} requests, {len(bad)} not 200" +
                   (f" ({dict(Counter((r.route, r.status) for r in bad))})" if bad else ""))
        self.check(p95 < 1000, f"API p95 {p95:.0f} ms (under 1000 ms)")

    def spike(self) -> None:
        rps = self.args.spike_rps
        print(f"spike: {rps:g} requests/s at GET /events/{{slug}} for 10 s (API Gateway allows 20/s, bursts of 50)")
        self._open_loop(rps, 10, lambda: self.c.call("spike", "GET", f"/api/events/{self.p.slug}",
                                                     route="GET /events/{slug}"))
        rows = [r for r in self.c.results if r.scenario == "spike"]
        firsts, finals = Counter(r.first for r in rows), Counter(r.status for r in rows)
        self.check(set(finals) <= {200, 429}, f"in the end {dict(finals)}: only 200 and 429, no 5xx")
        if rps > 25:
            self.check(firsts.get(429, 0) > 0, f"the API's throttle kicked in: {firsts.get(429, 0)} first answers were 429")


# ---------- the report ----------
def pct(values: List[float], p: float) -> float:
    return values[min(len(values) - 1, max(0, int(round(len(values) * p)) - 1))]


def report(results: List[Result]) -> None:
    groups: Dict[Tuple[str, str], List[Result]] = defaultdict(list)
    for r in results:
        groups[(r.scenario, r.route)].append(r)
    print(f"\n{'scenario':<8} {'route':<34} {'n':>5} {'200':>5} {'4xx':>5} {'429':>5} {'5xx':>4} {'retried':>7} "
          f"{'p50':>6} {'p95':>6} {'p99':>6} {'max':>6}  ms")
    for (scenario, route), rows in groups.items():
        ms = sorted(r.ms for r in rows)
        codes = Counter(r.status for r in rows)
        four = sum(v for k, v in codes.items() if 400 <= k < 500 and k != 429)
        five = sum(v for k, v in codes.items() if k >= 500 or k == 0)
        retried = sum(r.tries > 1 for r in rows)
        print(f"{scenario:<8} {route[:34]:<34} {len(rows):>5} {codes.get(200, 0):>5} {four:>5} {codes.get(429, 0):>5} "
              f"{five:>4} {retried:>7} {pct(ms, .5):>6.0f} {pct(ms, .95):>6.0f} {pct(ms, .99):>6.0f} {ms[-1]:>6.0f}")
    errors = Counter((r.route, r.status, json.dumps(r.body)[:120]) for r in results if r.status not in (200,))
    firsts = Counter((r.route, r.first) for r in results if r.tries > 1)
    if firsts:
        print("\nTurned away by API Gateway at first, then retried:")
        for (route, status), n in firsts.most_common(10):
            print(f"  {n:>4} x {status} {route}")
    if errors:
        print("\nNon-200 answers, after retries:")
        for (route, status, body), n in errors.most_common(10):
            print(f"  {n:>4} x {status} {route}: {body}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stack", default=os.environ.get("STACK", "owlery"))
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--guests", type=int, default=MAX_GUESTS)
    parser.add_argument("--rps", type=float, default=10)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--spike-rps", type=float, default=40)
    parser.add_argument("--skip-spike", action="store_true")
    parser.add_argument("--no-retry", action="store_true", help="don't retry API Gateway's 503/429, unlike the pages")
    parser.add_argument("--cleanup", action="store_true", help="only delete what a crashed run left behind")
    args = parser.parse_args()
    if not 3 <= args.guests <= MAX_GUESTS:
        parser.error(f"--guests must be 3 to {MAX_GUESTS} (the site's cap per party)")

    stack = Stack(args.stack, args.region)
    seeder = Seeder(stack)
    if args.cleanup:
        print("Deleted the last run's party." if seeder.cleanup() else "Nothing to clean up.")
        return 0
    if STATE.exists():
        print("A previous run didn't clean up; doing that first.")
        seeder.cleanup()

    print(f"Site: {stack.site}\nSeeding a party with {args.guests} guests (every 4th brings a +1)")
    started = time.time()
    party, race = seeder.seed(args.guests)
    client = Client(stack.site, retry=not args.no_retry)
    test = LoadTest(client, party, args)
    try:
        test.cap(race)
        test.setup()
        test.rush()
        test.tabs()
        test.steady()
        if not args.skip_spike:
            test.spike()
    finally:
        print("Cleaning up: deleting the test party")
        seeder.cleanup()
    report(client.results)
    failed = [w for ok, w in test.checks if not ok]
    print(f"\n{len(test.checks) - len(failed)} of {len(test.checks)} checks passed in {time.time() - started:.0f} s.")
    for what in failed:
        print(f"  FAILED: {what}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
