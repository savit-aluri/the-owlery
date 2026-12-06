"""Use cases: hosting a party, joining it, the guest page, the host page and the sweeper."""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from botocore.exceptions import ClientError

from . import schema as S
from .config import Settings
from .db import Db, cancel_codes, ev, is_condition_failure
from .draw import DrawService, summary
from .errors import ApiError, bad
from .ideas import GiftIdeas, describe
from . import metrics
from .limits import RateLimiter

log = logging.getLogger(__name__)

SLUG_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
HOUR = 3600
DAY = 86400
CREATE_TRIES = 30  # tries at hosting a party per IP per hour; mistakes in the form only count here
WRONG_CODES = 5    # wrong invite codes per IP per hour, the limit that stops guessing
OPEN_PER_IP = 3      # parties anyone can host without an invite code, per IP per day
OPEN_PER_DAY = 300   # and for the whole site per day: a ceiling on bots and costs (invite codes skip both)
LETTERS_PER_IP = 60  # letters per IP per hour: room for a big party signing up on one office network
HEARD_FROM = {"friend", "guest", "search", "social", "news", "other"}  # "How did you hear about us?" answers
SOURCE_RE = re.compile(r"^[a-z0-9-]{1,24}$")  # ?from= on a link we posted, e.g. "hn" or "plus-ones"
BACKSTOP_DAYS = 400  # item TTL safety net; the sweeper deletes a party 30 days after it
SECRET_KEY = "the-unlit-candle"
PUBLIC_FIELDS = ["title", "hostName", "where", "notes", "partyAt", "closeAt", "drawAt", "tz", "budget", "currency",
                 "allowFamily", "listOnly"]


FIND_TRIES = 5      # wrong codes for one guest before only the host can help (5 in 10,000 to guess)
FIND_PER_IP = 20    # tries at finding a page, per IP per hour
CODE_RE = re.compile(r"^[0-9]{4}$")


def find_code(raw: Any) -> str:
    """A guest's 4-digit code for finding their page from another browser; "" when they didn't pick one."""
    if raw in (None, ""):
        return ""
    if not isinstance(raw, str) or not CODE_RE.match(raw.strip()):
        raise bad("Your code is 4 digits.")
    return raw.strip()


# The host's code is longer, and wrong guesses cost more: the host page shows who has whom, and every guest
# knows the party's link and the host's name. 5 wrong codes in a row pause it for an hour; 20 in all switch it
# off until the host picks a new code on their page (20 guesses in a million).
HOST_CODE_RE = re.compile(r"^[0-9]{6}$")
HOST_FIND_PAUSE = 5
HOST_FIND_MAX = 20


def host_code(raw: Any) -> str:
    """The host's 6-digit code for finding the host page from another browser; "" when they didn't pick one."""
    if raw in (None, ""):
        return ""
    if not isinstance(raw, str) or not HOST_CODE_RE.match(raw.strip()):
        raise bad("Your host code is 6 digits.")
    return raw.strip()


def code_hash(settings: Settings, eid: str, who: str, code: str) -> str:
    """A code kept scrambled with a secret that isn't in the table, so the table alone never gives one away.
    `who` is a guest's pid, or HOST for the host's code."""
    key = (settings.origin_secret or "owlery-find").encode()
    return hmac.new(key, f"{eid}:{who}:{code}".encode(), hashlib.sha256).hexdigest()


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def failed(codes: List[str], index: int) -> bool:
    return index < len(codes) and codes[index] == "ConditionalCheckFailed"


def guest_cap(meta: Dict[str, Any], settings: Settings) -> int:
    """How many guests this party holds: the host's pick, or the site default for parties made before hosts picked."""
    return int(meta.get("maxGuests") or settings.max_guests)


def public_event(meta: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: meta.get(k) for k in PUBLIC_FIELDS}
    out.update(slug=meta["slug"], status=meta["status"])
    return out


def version_key(person: Dict[str, Any]) -> str:
    return f"{person['pid']}:{int(person.get('profileVersion', 1))}"


def how_of(p: Dict[str, Any]) -> str:
    """How they know the host, as people read it: what they typed if they picked "Somewhere else"."""
    return (p.get("howElse") if p.get("how") == S.HOW_ELSE else "") or p.get("how", "")


def next_due(meta: Dict[str, Any]) -> str:
    """When the sweeper next needs to look at this party: sign-ups closing, the elves' draw, or deletion."""
    if meta["status"] == "OPEN":
        return meta["closeAt"]
    if meta["status"] == "LOCKED" and meta.get("drawAt") and not meta.get("autoDrawTried"):
        return meta["drawAt"]
    return meta["deleteAt"]


def giftee_view(p: Dict[str, Any]) -> Dict[str, Any]:
    return {"name": p["name"], "kind": "guest", "how": how_of(p), "profile": p.get("profile", {}),
            "aiOk": bool(p.get("aiConsent"))}


# ---------- the sock game ----------
def live_prog(p: Dict[str, Any], meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A guest's ticks, if they belong to the current draw. A redraw or undo makes old ticks stale."""
    prog = p.get("prog") or {}
    if meta["status"] == "DRAWN" and prog.get("draw") and prog.get("draw") == meta.get("drawId"):
        return prog
    return None


def steps_of(p: Dict[str, Any], meta: Dict[str, Any]) -> Dict[str, bool]:
    prog = live_prog(p, meta) or {}
    gift = prog.get("gift", "")
    return {"letter": True, "answers": S.profile_complete(p.get("profile") or {}), "seal": bool(prog.get("seal")),
            "found": gift in ("found", "wrapped"), "wrapped": gift == "wrapped"}


def party_progress(people: Dict[str, Dict[str, Any]], meta: Dict[str, Any]) -> Dict[str, Any]:
    """The party's sock line: guests who are in, one sock per step each. +1s aren't in the draw."""
    guests = [p for p in people.values() if p["kind"] == "guest" and p["status"] == "APPROVED"]
    steps = {step: 0 for step in S.STEPS}
    for g in guests:
        for step, done in steps_of(g, meta).items():
            steps[step] += done
    socks, most = sum(steps.values()), len(S.STEPS) * len(guests)
    return {"guests": len(guests), "socks": socks, "max": most, "steps": steps,
            "free": bool(guests) and socks == most}


def advance(prog: Dict[str, Any], step: str, done: bool) -> Dict[str, Any]:
    """One tick or untick. Each call moves the count by at most one sock, in order."""
    seal, gift = bool(prog.get("seal")), prog.get("gift", "")
    if step == "seal":
        if not done:
            raise bad("A broken seal stays broken.")
        seal = True
    elif not seal:
        raise ApiError(409, "seal_first", "Break your seal first.")
    elif step == "found":
        if done:
            gift = gift or "found"
        elif gift == "wrapped":
            raise ApiError(409, "unwrap_first", "Untick \u201cWrapped it\u201d first.")
        else:
            gift = ""
    else:  # wrapped
        if done:
            if not gift:
                raise ApiError(409, "found_first", "Tick \u201cFound a gift\u201d first.")
            gift = "wrapped"
        elif gift == "wrapped":
            gift = "found"
    return {"draw": prog["draw"], "seal": seal, "gift": gift}


class Base:
    def __init__(self, settings: Settings, db: Db, clock: Callable[[], float] = time.time):
        self.settings = settings
        self.db = db
        self.clock = clock

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.clock(), timezone.utc).replace(microsecond=0)

    def now_iso(self) -> str:
        return S.iso(self.now())

    def people(self, eid: str) -> Dict[str, Dict[str, Any]]:
        return {p["pid"]: p for p in self.db.query(ev(eid), "PERSON#")}


class Auth:
    def __init__(self, db: Db):
        self.db = db

    def resolve(self, token: str, roles: Tuple[str, ...]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        if not token or not S.TOKEN_RE.match(token):
            raise ApiError(401, "bad_link", "This private link isn't valid.")
        item = self.db.get(f"TOKEN#{sha(token)}", "TOKEN")
        if not item or item.get("role") not in roles or item.get("revoked"):
            raise ApiError(401, "bad_link", "This private link isn't valid any more.")
        meta = self.db.get(ev(item["eid"]), "META")
        if not meta:
            raise ApiError(410, "gone", "This party is over and its data has been deleted.")
        return item, meta


class EventService(Base):
    def __init__(self, settings: Settings, db: Db, limiter: RateLimiter, clock: Callable[[], float] = time.time,
                 draws: Optional[DrawService] = None):
        super().__init__(settings, db, clock)
        self.draws = draws  # for the elves' own draw at the host's draw time
        self.limiter = limiter

    def _delete_at(self, party_at: str) -> str:
        moment = datetime.fromisoformat(party_at.replace("Z", "+00:00"))
        return S.iso(moment + timedelta(days=self.settings.delete_after_days))

    def _wrong_code(self, ip: str, message: str) -> ApiError:
        """Count a wrong invite code against this IP, and the error to send."""
        try:
            self.limiter.hit(f"badcode#{ip}", WRONG_CODES, HOUR)
        except ApiError:
            pass  # two wrong tries at once can land on a full count; the next try is refused up front
        return ApiError(403, "bad_invite", message)

    def create(self, body: Any, ip: str) -> Dict[str, Any]:
        self.limiter.hit(f"create#{ip}", CREATE_TRIES, HOUR)
        if self.limiter.used(f"badcode#{ip}", HOUR) >= WRONG_CODES:
            raise self.limiter.refusal(HOUR, "Too many wrong invite codes.")
        if not isinstance(body, dict) or set(body) - {"inviteCode", "hostTokenHash", "event", "heardFrom", "from",
                                                      "hostCode"}:
            raise bad("Unexpected request.")
        hcode = host_code(body.get("hostCode"))  # optional: pages from before host codes send none
        typed = body.get("inviteCode")
        code = S.invite_code(typed) if typed not in (None, "") else ""
        if typed not in (None, "") and not code:
            raise self._wrong_code(ip, "That invite code doesn't work.")
        host_hash = S.token_hash(body.get("hostTokenHash"))
        details = S.validate_event(body.get("event"), self.now(), require_future_close=True,
                                   default_guests=self.settings.max_guests)
        if not code:  # open hosting: no code needed, within today's limits
            again = self._replayed(host_hash)  # a retry of a party that was made doesn't count twice
            if again:
                return again
            self.limiter.hit(f"open#{ip}", OPEN_PER_IP, DAY, "You've hosted a few parties today.")
            self.limiter.hit("open#site", OPEN_PER_DAY, DAY,
                             "The elves have set up lots of parties today. An invite code skips this limit.")
        eid = secrets.token_hex(8)
        slug = "".join(secrets.choice(SLUG_ALPHABET) for _ in range(10))
        ttl = int(self.clock()) + BACKSTOP_DAYS * 86400
        meta = {"pk": ev(eid), "sk": "META", "eid": eid, "slug": slug, "status": "OPEN", **details,
                "blocks": [], "blocksVersion": 0, "rosterVersion": 0, "detailsVersion": 1, "personCount": 0,
                "drawnCount": 0, "secretCount": 0, "guestCount": 0, "listOnly": False, "guestList": [],
                "guestKeys": [], "listVersion": 0, "hostTokenHash": host_hash, "createdAt": self.now_iso(),
                "deleteAt": self._delete_at(details["partyAt"]), "gsi1pk": "DUE",
                "gsi1sk": f"{details['closeAt']}#{eid}", "ttl": ttl,
                **({"hostFindHash": code_hash(self.settings, eid, "HOST", hcode)} if hcode else {})}
        ops = [
            self.db.op_update(f"INVITE#{sha(code)}", "INVITE", "SET uses = uses - :one",
                              values={":one": 1, ":z": 0}, cond="uses > :z"),
        ] if code else []
        ops += [
            self.db.op_put(meta, cond="attribute_not_exists(pk)"),
            self.db.op_put({"pk": f"SLUG#{slug}", "sk": "SLUG", "eid": eid, "ttl": ttl},
                           cond="attribute_not_exists(pk)"),
            self.db.op_put({"pk": f"TOKEN#{host_hash}", "sk": "TOKEN", "role": "host", "eid": eid, "ttl": ttl},
                           cond="attribute_not_exists(pk)"),
        ]
        try:
            self.db.transact(ops)
        except ClientError as err:
            codes = cancel_codes(err)
            if failed(codes, len(ops) - 1):  # the host's link is taken: a retry of a request that already worked
                again = self._replayed(host_hash)
                if again:
                    return again
                raise ApiError(409, "token_taken", "Reload the page and try again.") from None
            if code and failed(codes, 0):
                raise self._wrong_code(ip, "That invite code doesn't work, or it's used up.") from None
            raise
        heard = body.get("heardFrom")
        source = body.get("from")
        metrics.event("party_hosted", elvesDraw=bool(details.get("drawAt")), plusOnes=bool(details["allowFamily"]),
                      via="code" if code else "open", heardFrom=heard if heard in HEARD_FROM else "",
                      source=source if isinstance(source, str) and SOURCE_RE.match(source) else "")
        return {"eventId": eid, "slug": slug}

    def _replayed(self, host_hash: str) -> Optional[Dict[str, Any]]:
        """The party this host link already made, if any."""
        existing = self.db.get(f"TOKEN#{host_hash}", "TOKEN")
        found = existing and existing.get("role") == "host" and self.db.get(ev(existing["eid"]), "META")
        return {"eventId": found["eid"], "slug": found["slug"], "replayed": True} if found else None

    def by_slug(self, slug: str) -> Dict[str, Any]:
        item = self.db.get(f"SLUG#{slug}", "SLUG", consistent=False) if S.SLUG_RE.match(slug or "") else None
        meta = item and self.db.get(ev(item["eid"]), "META")
        if not meta:
            raise ApiError(404, "no_party", "We couldn't find that party. Check the link with your host.")
        return meta

    def public(self, slug: str) -> Dict[str, Any]:
        meta = self.by_slug(slug)
        out: Dict[str, Any] = {"event": public_event(meta), "schema": S.schema_json()}
        if meta.get("listOnly"):  # names still free to pick; taken ones are left out
            taken = {item["sk"][len("NAME#"):] for item in self.db.query(ev(meta["eid"]), "NAME#")}
            out["guestList"] = [n for n in meta.get("guestList", []) if n.casefold() not in taken]
        return out

    def update_details(self, meta: Dict[str, Any], body: Any) -> Dict[str, Any]:
        if not isinstance(body, dict) or not isinstance(body.get("event"), dict):
            raise bad("Unexpected request.")
        version = body.get("version")
        if not isinstance(version, int) or isinstance(version, bool):
            raise bad("Missing version.")
        changes = body["event"]
        merged = {k: meta.get(k) for k in S.EVENT_FIELDS}
        merged["budget"] = str(meta["budget"])
        merged.update(changes)
        must_be_future = meta["status"] == "OPEN" and changes.get("closeAt", meta["closeAt"]) != meta["closeAt"]
        draw_moved = "drawAt" in changes and (changes.get("drawAt") or "") != (meta.get("drawAt") or "")
        details = S.validate_event(merged, self.now(), require_future_close=must_be_future,
                                   require_future_draw=draw_moved, default_guests=guest_cap(meta, self.settings))
        self._room_for(meta, details["maxGuests"])
        delete_at = self._delete_at(details["partyAt"])
        after = {**meta, **details, "deleteAt": delete_at}
        if draw_moved:  # a new draw time gets a fresh try from the elves
            after.pop("autoDrawTried", None)
        names = {f"#{k}": k for k in details}
        values: Dict[str, Any] = {f":{k}": v for k, v in details.items()}
        values.update({":del": delete_at, ":due": f"{next_due(after)}#{meta['eid']}", ":one": 1, ":ver": version})
        expr = ("SET " + ", ".join(f"#{k} = :{k}" for k in details)
                + ", deleteAt = :del, gsi1sk = :due, detailsVersion = detailsVersion + :one")
        if draw_moved:
            expr += " REMOVE autoDrawTried, autoDrawError"
        # never fewer places than the guests already signed up, or the names on the guest list, even mid-race
        cond = ("detailsVersion = :ver AND (attribute_not_exists(guestCount) OR guestCount <= :maxGuests) "
                "AND (attribute_not_exists(guestList) OR size(guestList) <= :maxGuests)")
        try:
            return self.db.update(ev(meta["eid"]), "META", expr, values=values, names=names, cond=cond)
        except ClientError as err:
            if is_condition_failure(err):
                latest = self.db.get(ev(meta["eid"]), "META")
                if int(latest["detailsVersion"]) == version:
                    self._room_for(latest, details["maxGuests"])
                raise ApiError(409, "stale", "The party details changed in another tab. Reload and try again.") from None
            raise

    @staticmethod
    def _room_for(meta: Dict[str, Any], most: int) -> None:
        """A party can't hold fewer guests than have signed up, or than the names on its guest list."""
        signed = int(meta.get("guestCount", 0))
        if most < signed:
            raise ApiError(409, "too_small", f"{signed} guests have signed up already, so pick {signed} or more.")
        listed = len(meta.get("guestList") or [])
        if most < listed:
            raise ApiError(409, "too_small", f"Your guest list has {listed} names. "
                                             f"Take some off first, or pick {listed} or more.")

    def close(self, meta: Dict[str, Any]) -> None:
        try:
            due = next_due({**meta, "status": "LOCKED"})
            self.db.update(ev(meta["eid"]), "META", "SET #s = :locked, gsi1sk = :due",
                           values={":locked": "LOCKED", ":open": "OPEN", ":due": f"{due}#{meta['eid']}"},
                           names={"#s": "status"}, cond="#s = :open")
        except ClientError as err:
            if is_condition_failure(err):
                raise ApiError(409, "bad_state", "Sign-ups are already closed.") from None
            raise

    def reopen(self, meta: Dict[str, Any]) -> None:
        if meta["closeAt"] <= self.now_iso():
            raise bad("Move the sign-up deadline later first.")
        try:
            self.db.update(ev(meta["eid"]), "META", "SET #s = :open, gsi1sk = :due",
                           values={":locked": "LOCKED", ":open": "OPEN", ":due": f"{meta['closeAt']}#{meta['eid']}"},
                           names={"#s": "status"}, cond="#s = :locked")
        except ClientError as err:
            if is_condition_failure(err):
                raise ApiError(409, "bad_state", "Sign-ups can only reopen before the draw.") from None
            raise

    def sweep(self) -> Dict[str, int]:
        """Close parties past their sign-up deadline, draw at the host's draw time, and delete
        parties 30 days after gift night. Then point each party at the next thing due."""
        now = self.now_iso()
        done = {"closed": 0, "drawn": 0, "deleted": 0}
        for item in self.db.due(now + "~"):
            meta = self.db.get(item["pk"], "META")
            if not meta:
                continue
            if meta["deleteAt"] <= now:
                self.delete_event(meta)
                done["deleted"] += 1
                continue
            if meta["status"] == "OPEN" and meta["closeAt"] <= now:
                try:
                    self.close(meta)
                    done["closed"] += 1
                except ApiError:
                    pass
                meta = self.db.get(item["pk"], "META")
            if (meta["status"] == "LOCKED" and meta.get("drawAt") and meta["drawAt"] <= now
                    and not meta.get("autoDrawTried") and self.draws):
                done["drawn"] += self._auto_draw(meta)
                meta = self.db.get(item["pk"], "META")
            due = f"{next_due(meta)}#{meta['eid']}"
            if meta.get("gsi1sk") != due:  # e.g. drawn by hand before the draw time
                self.db.update(item["pk"], "META", "SET gsi1sk = :due", values={":due": due})
        return done

    def _auto_draw(self, meta: Dict[str, Any]) -> int:
        """The elves draw at the host's draw time. One try: it's marked first, so a draw that can't
        work (too few guests, too many blocks) isn't retried every 15 minutes; the host is told why."""
        try:
            self.db.update(ev(meta["eid"]), "META", "SET autoDrawTried = :t",
                           values={":t": True, ":at": meta["drawAt"], ":locked": "LOCKED"},
                           names={"#s": "status", "#d": "drawAt"},
                           cond="#s = :locked AND #d = :at AND attribute_not_exists(autoDrawTried)")
        except ClientError as err:
            if is_condition_failure(err):
                return 0
            raise
        try:
            self.draws.run(meta["eid"])
            metrics.event("elves_draw", ok=True)
            return 1
        except ApiError as err:
            self.db.update(ev(meta["eid"]), "META", "SET autoDrawError = :m", values={":m": err.message})
            metrics.event("elves_draw", ok=False, why=err.code)
            return 0

    def delete_event(self, meta: Dict[str, Any]) -> None:
        items = self.db.query(ev(meta["eid"]), consistent=False)
        keys = [{"pk": i["pk"], "sk": i["sk"]} for i in items if i["sk"] != "META"]
        keys += [{"pk": f"TOKEN#{i['tokenHash']}", "sk": "TOKEN"} for i in items if i.get("tokenHash")]
        keys += [{"pk": f"SLUG#{meta['slug']}", "sk": "SLUG"}, {"pk": f"TOKEN#{meta['hostTokenHash']}", "sk": "TOKEN"}]
        self.db.batch_delete(keys)
        self.db.delete(ev(meta["eid"]), "META")  # last, so a crash part-way is retried by the next sweep


class GuestService(Base):
    def __init__(self, settings: Settings, db: Db, limiter: RateLimiter, auth: Auth, events: EventService,
                 draws: DrawService, ideas: GiftIdeas, clock: Callable[[], float] = time.time):
        super().__init__(settings, db, clock)
        self.limiter, self.auth, self.events, self.draws, self.ideas = limiter, auth, events, draws, ideas

    def join(self, slug: str, body: Any, ip: str) -> Dict[str, Any]:
        self.limiter.hit(f"join#{ip}", LETTERS_PER_IP, HOUR)
        meta = self.events.by_slug(slug)
        if not isinstance(body, dict) or set(body) - {"tokenHash", "name", "how", "howElse", "family", "profile",
                                                      "aiConsent", "findCode"}:
            raise bad("Unexpected request.")
        th = S.token_hash(body.get("tokenHash"))
        name = S.clean(body.get("name"), "Your name", 40, required=True)
        code = find_code(body.get("findCode"))  # optional: pages from before codes don't send one
        listed = bool(meta.get("listOnly"))
        if listed:  # only names on the host's list, spelled as the host wrote them; they're in straight away
            on_list = {n.casefold(): n for n in meta.get("guestList", [])}
            if name.casefold() not in on_list:
                raise ApiError(403, "not_on_list", f"That name isn't on {meta['hostName']}'s list. "
                                                   f"Pick your name from the list, or ask {meta['hostName']}.")
            name = on_list[name.casefold()]
        status = "APPROVED" if listed else "PENDING"
        how, how_else = S.validate_how(body.get("how"), body.get("howElse"))
        family = S.validate_family(body.get("family"), bool(meta.get("allowFamily")))
        profile = S.validate_profile(body.get("profile"))
        consent = S.flag(body.get("aiConsent", False), "AI consent")
        eid, pid, now, ttl = meta["eid"], secrets.token_hex(6), self.now_iso(), int(meta["ttl"])
        n = 1 + len(family)
        values: Dict[str, Any] = {":n": n, ":open": "OPEN", ":lim": self.settings.max_people - n, ":z": 0, ":one": 1,
                                  ":maxg": self.settings.max_guests}
        # the party's own limit, read in the same step, so a host lowering it at that moment can't let one past
        cond = ("#s = :open AND personCount <= :lim AND (attribute_not_exists(guestCount) "
                "OR guestCount < maxGuests OR (attribute_not_exists(maxGuests) AND guestCount < :maxg)) AND ")
        expr = "SET personCount = personCount + :n, guestCount = if_not_exists(guestCount, :z) + :one"
        if listed:  # checked again here, so a list edit at the same moment can't let a name through
            cond += "listOnly = :t AND contains(guestKeys, :key)"
            values.update({":t": True, ":key": name.casefold()})
            expr += ", rosterVersion = rosterVersion + :one"  # they're in, so a draw in progress must notice
        else:
            cond += "(attribute_not_exists(listOnly) OR listOnly = :f)"
            values[":f"] = False
        ops = [
            self.db.op_update(ev(eid), "META", expr, names={"#s": "status"}, values=values, cond=cond),
            self.db.op_put({"pk": f"TOKEN#{th}", "sk": "TOKEN", "role": "guest", "eid": eid, "pid": pid, "ttl": ttl},
                           cond="attribute_not_exists(pk)"),
            self.db.op_put({"pk": ev(eid), "sk": f"NAME#{name.casefold()}", "pid": pid, "ttl": ttl},
                           cond="attribute_not_exists(pk)"),
            self.db.op_put({"pk": ev(eid), "sk": f"PERSON#{pid}", "pid": pid, "kind": "guest", "name": name,
                            "how": how, "howElse": how_else, "status": status, "profile": profile, "profileVersion": 1,
                            "aiConsent": consent, "tokenHash": th, "createdAt": now, "ttl": ttl,
                            **({"findHash": self._code_hash(eid, pid, code)} if code else {})}),
        ]
        for member in family:
            fid = secrets.token_hex(6)
            ops.append(self.db.op_put({"pk": ev(eid), "sk": f"PERSON#{fid}", "pid": fid, "kind": "family",
                                       "bringerId": pid, "status": status, "profileVersion": 1,
                                       "createdAt": now, "ttl": ttl, **member}))
        try:
            self.db.transact(ops)
        except ClientError as err:
            codes = cancel_codes(err)
            if failed(codes, 1):  # a retry of a letter that already arrived
                existing = self.db.get(f"TOKEN#{th}", "TOKEN")
                if existing and existing.get("eid") == eid and existing.get("role") == "guest":
                    return {"pid": existing["pid"], "replayed": True}
                raise ApiError(409, "token_taken", "Reload the page and try again.") from None
            if failed(codes, 0):
                latest = self.db.get(ev(eid), "META")
                if latest["status"] != "OPEN":
                    raise ApiError(409, "closed", "Sign-ups for this party have closed.") from None
                if bool(latest.get("listOnly")) != listed or (listed and name.casefold() not in latest["guestKeys"]):
                    raise ApiError(409, "list_changed", f"{meta['hostName']} just changed the guest list. "
                                                        "Reload the page and try again.") from None
                most = guest_cap(latest, self.settings)
                if int(latest.get("guestCount", 0)) >= most:
                    raise ApiError(409, "full", f"This party is full: it has room for {most} guests.") from None
                raise ApiError(409, "full", "This party is full.") from None
            if failed(codes, 2):
                raise ApiError(409, "name_taken", f"Someone already signed up as {name}. "
                                                  "Add a last initial so the host can tell you apart.") from None
            raise
        metrics.event("letter_sent", plusOnes=len(family), status=status)
        return {"pid": pid, "status": status}

    def _me(self, token: str) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Dict[str, Any]], Dict[str, Any]]:
        tok, meta = self.auth.resolve(token, ("guest",))
        people = self.people(meta["eid"])
        me = people.get(tok["pid"])
        if not me:
            raise ApiError(410, "gone", "We couldn't find your letter.")
        return tok, meta, people, me

    def me(self, token: str) -> Dict[str, Any]:
        _, meta, people, me = self._me(token)
        eid, pid = meta["eid"], me["pid"]
        family = [p for p in people.values() if p.get("bringerId") == pid]
        found = self.db.get(ev(eid), f"SECRET#{pid}")
        mine = steps_of(me, meta)
        out: Dict[str, Any] = {
            "event": public_event(meta), "schema": S.schema_json(),
            "me": {"pid": pid, "name": me["name"], "how": how_of(me), "status": me["status"],
                   "profile": me.get("profile", {}), "profileVersion": int(me["profileVersion"]),
                   "aiConsent": bool(me.get("aiConsent")), "hasCode": bool(me.get("findHash")),
                   "family": [{"pid": f["pid"], "name": f["name"], "rel": f.get("rel", ""), "likes": f.get("likes", ""),
                               "status": f["status"]} for f in family]},
            "giving": [], "secret": None,
            "progress": {"party": party_progress(people, meta),
                         "mine": {"steps": mine, "socks": sum(mine.values()), "max": len(S.STEPS),
                                  "golden": bool(found)}},
        }
        if meta["status"] == "DRAWN" and me["status"] == "APPROVED":
            gid = self.draws.giftee_of(meta, pid)
            if gid and gid in people:
                giftee = people[gid]
                out["giving"].append({"giverId": pid, "giverName": me["name"], "isMe": True,
                                      "giftee": giftee_view(giftee),
                                      "ideas": self.ideas.cached(eid, pid, version_key(giftee))})
        if found:
            out["secret"] = {"rank": int(found["rank"]), "prize": meta.get("prize", "")}
        return out

    # ---------- finding your page from another browser ----------
    def _code_hash(self, eid: str, pid: str, code: str) -> str:
        return code_hash(self.settings, eid, pid, code)

    def set_code(self, token: str, body: Any) -> Dict[str, Any]:
        """Pick (or change) the 4-digit code from your page. It also clears any wrong tries."""
        _, meta, _, me = self._me(token)
        if me["status"] not in ("PENDING", "APPROVED"):
            raise ApiError(403, "not_in", "Your letter can't be changed any more.")
        if not isinstance(body, dict) or set(body) - {"code"}:
            raise bad("Unexpected request.")
        code = find_code(body.get("code"))
        if not code:
            raise bad("Pick a 4-digit code.")
        self.db.update(ev(meta["eid"]), f"PERSON#{me['pid']}", "SET findHash = :h, findFails = :z",
                       values={":h": self._code_hash(meta["eid"], me["pid"], code), ":z": 0})
        metrics.event("find_code_set")
        return {"hasCode": True}

    def find(self, slug: str, body: Any, ip: str) -> Dict[str, Any]:
        """Your name and code bring you back to your page from any browser. The browser makes a new private link,
        as when the host gives you one, and the old link stops working in the same step. A wrong name and a wrong
        code get the same answer; after FIND_TRIES wrong codes for a name, only the host can help."""
        self.limiter.hit(f"find#{ip}", FIND_PER_IP, HOUR, "Too many tries.")
        meta = self.events.by_slug(slug)
        if not isinstance(body, dict) or set(body) - {"name", "code", "tokenHash"}:
            raise bad("Unexpected request.")
        th = S.token_hash(body.get("tokenHash"))
        name = S.clean(body.get("name"), "Your name", 40, required=True)
        code = find_code(body.get("code"))
        if not code:
            raise bad("Type your 4-digit code.")
        eid, host = meta["eid"], meta["hostName"]
        nope = ApiError(403, "no_match", f"That name and code don't match. Use your name as you sent it, or ask "
                                         f"{host} for a new link.")
        slot = self.db.get(ev(eid), f"NAME#{name.casefold()}")
        person = slot and self.db.get(ev(eid), f"PERSON#{slot['pid']}")
        if not person or person.get("kind") != "guest" or person["status"] not in ("PENDING", "APPROVED") \
                or not person.get("findHash"):
            raise nope
        pid = person["pid"]
        if person["tokenHash"] == th:  # a retry of a request that already worked
            return {"name": person["name"], "replayed": True}
        if int(person.get("findFails", 0)) >= FIND_TRIES:
            raise ApiError(429, "locked", f"Too many wrong codes for this name. Ask {host} for a new link: "
                                          f"they can send it from their page.")
        if not hmac.compare_digest(person["findHash"], self._code_hash(eid, pid, code)):
            self.db.update(ev(eid), f"PERSON#{pid}", "SET findFails = if_not_exists(findFails, :z) + :one",
                           values={":z": 0, ":one": 1})
            metrics.event("find_page", ok=False)
            raise nope
        try:
            self.db.transact([
                self.db.op_put({"pk": f"TOKEN#{th}", "sk": "TOKEN", "role": "guest", "eid": eid, "pid": pid,
                                "ttl": int(meta["ttl"])}, cond="attribute_not_exists(pk)"),
                self.db.op_update(f"TOKEN#{person['tokenHash']}", "TOKEN", "SET revoked = :t", values={":t": True}),
                self.db.op_update(ev(eid), f"PERSON#{pid}", "SET tokenHash = :new, findFails = :z",
                                  values={":new": th, ":old": person["tokenHash"], ":z": 0}, cond="tokenHash = :old"),
            ])
        except ClientError as err:
            cancel_codes(err)
            raise ApiError(409, "stale", "Something changed in the meantime. Try again.") from None
        metrics.event("find_page", ok=True)
        return {"name": person["name"]}

    def update_me(self, token: str, body: Any) -> Dict[str, Any]:
        _, meta, people, me = self._me(token)
        if me["status"] not in ("PENDING", "APPROVED"):
            raise ApiError(403, "not_in", "Your letter can't be changed any more.")
        if not isinstance(body, dict) or set(body) - {"version", "profile", "aiConsent", "family"}:
            raise bad("Unexpected request.")
        version = body.get("version")
        if not isinstance(version, int) or isinstance(version, bool):
            raise bad("Missing version.")
        profile = S.validate_profile(body.get("profile"))
        consent = S.flag(body.get("aiConsent", bool(me.get("aiConsent"))), "AI consent")
        eid, pid = meta["eid"], me["pid"]
        ops = [self.db.op_update(ev(eid), f"PERSON#{pid}",
                                 "SET profile = :p, aiConsent = :c, profileVersion = profileVersion + :one",
                                 values={":p": profile, ":c": consent, ":one": 1, ":v": version,
                                         ":pend": "PENDING", ":appr": "APPROVED"},
                                 names={"#s": "status"}, cond="profileVersion = :v AND (#s = :pend OR #s = :appr)")]
        family_in = body.get("family") or []
        if not isinstance(family_in, list) or len(family_in) > S.MAX_FAMILY:
            raise bad("Family details are malformed.")
        for member in family_in:
            if not isinstance(member, dict):
                raise bad("Family details are malformed.")
            fid = S.person_id(member.get("pid"))
            if people.get(fid, {}).get("bringerId") != pid:
                raise bad("That isn't one of your family members.")
            ops.append(self.db.op_update(ev(eid), f"PERSON#{fid}",
                                         "SET rel = :r, likes = :l, profileVersion = profileVersion + :one",
                                         values={":r": S.choice(member.get("rel") or "", S.RELATIONS, "Relationship",
                                                                allow_empty=True),
                                                 ":l": S.clean(member.get("likes"), "What they like", 160),
                                                 ":one": 1, ":me": pid},
                                         cond="bringerId = :me"))
        try:
            self.db.transact(ops)
        except ClientError as err:
            if failed(cancel_codes(err), 0):
                raise ApiError(409, "stale", "Your answers changed in another tab. Reload to see the latest.") from None
            raise
        return self.me(token)

    def gift_ideas(self, token: str, body: Any) -> Dict[str, Any]:
        tok, meta, people, me = self._me(token)
        if meta["status"] != "DRAWN":
            raise ApiError(409, "not_drawn", "The elves haven't drawn names yet.")
        if not isinstance(body, dict) or set(body) - {"giverId", "fresh"}:
            raise bad("Unexpected request.")
        if body.get("giverId") not in (None, me["pid"]):  # older pages send their own id; nobody else's
            raise ApiError(403, "not_yours", "You can only ask for your own giftee.")
        fresh = S.flag(body.get("fresh", False), "fresh")
        if me["status"] != "APPROVED":
            raise ApiError(403, "not_in", "You're not in the draw.")
        self.limiter.hit(f"ideas#{me['pid']}", 10, 3600)
        gid = self.draws.giftee_of(meta, me["pid"])
        giftee = people.get(gid or "")
        if not giftee:
            raise ApiError(409, "no_giftee", "No giftee yet.")
        if not giftee.get("aiConsent"):
            raise ApiError(403, "no_consent", "Your giftee didn't opt in to AI gift ideas.")
        budget = f"{meta['budget']} {meta['currency']}"
        return self.ideas.suggest(meta["eid"], me["pid"], version_key(giftee), describe(giftee, budget), fresh=fresh)

    def progress(self, token: str, body: Any) -> Dict[str, Any]:
        """Tick or untick a step: broke the seal, found a gift, wrapped it."""
        _, meta, _, me = self._me(token)
        step, done = S.validate_progress(body)
        if meta["status"] != "DRAWN":
            raise ApiError(409, "not_drawn", "The elves haven't drawn names yet.")
        if me["status"] != "APPROVED":
            raise ApiError(403, "not_in", "You're not in the draw.")
        if not self.draws.in_draw(meta, me["pid"]):
            raise ApiError(409, "no_giftee", "You joined after the draw. Your host will draw again to include you.")
        self.limiter.hit(f"progress#{me['pid']}", 120, 3600)
        eid, pid, draw_id = meta["eid"], me["pid"], meta["drawId"]
        current, wrote = me, False
        for _ in range(3):
            stored = live_prog(current, meta)
            base = stored or {"draw": draw_id, "seal": False, "gift": ""}
            new = advance(base, step, done)
            if stored is not None and new == stored:
                break  # already so: a retry, a double click, another tab
            rev = current.get("progRev")
            values: Dict[str, Any] = {":p": new, ":next": int(rev or 0) + 1, ":appr": "APPROVED"}
            cond = "#s = :appr AND "
            if rev is None:
                cond += "attribute_not_exists(progRev)"
            else:
                cond += "progRev = :rev"
                values[":rev"] = rev
            try:
                self.db.update(ev(eid), f"PERSON#{pid}", "SET prog = :p, progRev = :next", values=values,
                               names={"#s": "status"}, cond=cond)
                wrote = True
                break
            except ClientError as err:
                if not is_condition_failure(err):
                    raise
                current = self.db.get(ev(eid), f"PERSON#{pid}") or {}
                if current.get("status") != "APPROVED":
                    raise ApiError(403, "not_in", "You're not in the draw.") from None
        else:
            raise ApiError(409, "stale", "This changed in another tab. Reload and try again.")
        if wrote:
            metrics.event("step", step=step, done=done)
        return self.me(token)

    def secret(self, token: str, body: Any) -> Dict[str, Any]:
        _, meta, _, me = self._me(token)
        if me["status"] != "APPROVED":
            raise ApiError(403, "not_yet", "Nothing happens. Maybe once the host lets you in…")
        if not isinstance(body, dict) or body.get("key") != SECRET_KEY:
            raise bad("Nothing happens.", "nope")
        eid, pid = meta["eid"], me["pid"]
        found = self.db.get(ev(eid), f"SECRET#{pid}")
        if not found:
            # A counter gives each finder a stable place in line, even when two find it in the same second.
            rank = int(self.db.update(ev(eid), "META", "SET secretCount = if_not_exists(secretCount, :z) + :one",
                                      values={":z": 0, ":one": 1})["secretCount"])
            found = {"pk": ev(eid), "sk": f"SECRET#{pid}", "pid": pid, "name": me["name"], "rank": rank,
                     "foundAt": self.now_iso(), "ttl": int(meta["ttl"])}
            try:
                self.db.put(found, cond="attribute_not_exists(pk)")
                metrics.event("secret_found", rank=rank)
            except ClientError as err:  # a double click: keep the first find
                if not is_condition_failure(err):
                    raise
                found = self.db.get(ev(eid), f"SECRET#{pid}")
        return {"rank": int(found["rank"]), "prize": meta.get("prize", "")}


MAX_COLLABORATORS = 5
HOST_ONLY = ApiError(403, "host_only", "Only the host can do that.")


class HostService(Base):
    """The host page. A collaborator (co-host) runs the party alongside the host, on an honor code: they
    let people in, keep pairs apart, edit the guest list and every party detail, close and reopen sign-ups,
    run the first draw, remove people before the draw, make guests new links and see the +1 shopping list.
    Only the host sees who has whom, redraws, removes people after the draw, manages co-hosts and has the
    host code. New links and blocked pairs carry the name of whoever made them, so the host can see."""

    def __init__(self, settings: Settings, db: Db, limiter: RateLimiter, auth: Auth, events: EventService,
                 draws: DrawService, ideas: GiftIdeas, clock: Callable[[], float] = time.time, sns: Any = None):
        super().__init__(settings, db, clock)
        self.limiter, self.auth, self.events, self.draws, self.ideas = limiter, auth, events, draws, ideas
        self._sns = sns

    def _tell_owner(self, subject: str, text: str) -> None:
        """Email the site's owner (the same topic as invite requests and problem reports). Never a code or link."""
        if not self.settings.request_topic_arn:
            log.warning("%s (no REQUEST_TOPIC_ARN, so not emailed): %s", subject, text)
            return
        try:
            if self._sns is None:
                import boto3
                self._sns = boto3.client("sns")
            self._sns.publish(TopicArn=self.settings.request_topic_arn, Subject=subject, Message=text)
        except ClientError:
            log.exception("couldn't email the owner")

    def set_code(self, token: str, body: Any) -> Dict[str, Any]:
        """The host picks (or changes) their 6-digit host code; a co-host, their own 6-digit code. It also
        clears wrong tries and any pause. A co-host's code never touches the host's."""
        tok, meta = self._auth(token, collaborator_ok=True)
        if not isinstance(body, dict) or set(body) - {"code"}:
            raise bad("Unexpected request.")
        code = host_code(body.get("code"))
        if not code:
            raise bad("Pick a 6-digit code.")
        eid = meta["eid"]
        if tok["role"] == "host":
            self.db.update(ev(eid), "META", "SET hostFindHash = :h, hostFindFails = :z REMOVE hostFindLockUntil",
                           values={":h": code_hash(self.settings, eid, "HOST", code), ":z": 0})
            metrics.event("host_code_set")
            return {"hasCode": True}
        cid = tok["cid"]
        try:
            self.db.update(ev(eid), f"COLLAB#{cid}", "SET findHash = :h, findFails = :z REMOVE findLockUntil",
                           values={":h": code_hash(self.settings, eid, f"COLLAB:{cid}", code), ":z": 0},
                           cond="attribute_exists(pk)")
        except ClientError as err:
            if is_condition_failure(err):
                raise ApiError(401, "bad_link", "This private link isn't valid any more.") from None
            raise
        metrics.event("cohost_code_set")
        return {"hasCode": True}

    def find(self, slug: str, body: Any, ip: str) -> Dict[str, Any]:
        """The host's code brings back the host page from any browser: a new host link, made by the browser, and
        the old one stops working in the same step. The owner gets an email every time it works."""
        self.limiter.hit(f"findhost#{ip}", FIND_PER_IP, HOUR, "Too many tries.")
        meta = self.events.by_slug(slug)
        if not isinstance(body, dict) or set(body) - {"code", "tokenHash"}:
            raise bad("Unexpected request.")
        th = S.token_hash(body.get("tokenHash"))
        code = host_code(body.get("code"))
        if not code:
            raise bad("Type your 6-digit host code.")
        eid = meta["eid"]
        nope = ApiError(403, "no_match", "That isn't this party's host code. Check it and try again.")
        if not meta.get("hostFindHash"):
            raise nope
        if meta["hostTokenHash"] == th:  # a retry of a request that already worked
            return {"title": meta["title"], "replayed": True}
        if int(meta.get("hostFindFails", 0)) >= HOST_FIND_MAX:
            raise ApiError(429, "locked", "Too many wrong host codes, so this way back is switched off. If you still "
                                          "have your host link, pick a new host code on your host page.")
        wait = int(meta.get("hostFindLockUntil", 0)) - self.clock()
        if wait > 0:
            raise ApiError(429, "locked", f"Too many wrong host codes. Try again in {max(1, -(-int(wait) // 60))} "
                                          f"minutes.")
        if not hmac.compare_digest(meta["hostFindHash"], code_hash(self.settings, eid, "HOST", code)):
            after = self.db.update(ev(eid), "META", "SET hostFindFails = if_not_exists(hostFindFails, :z) + :one",
                                   values={":z": 0, ":one": 1})
            fails = int(after.get("hostFindFails", 0))
            if fails % HOST_FIND_PAUSE == 0:
                self.db.update(ev(eid), "META", "SET hostFindLockUntil = :u",
                               values={":u": int(self.clock()) + HOUR})
            if fails == HOST_FIND_MAX:
                self._tell_owner("The Owlery: a host code was switched off",
                                 f"Someone typed {HOST_FIND_MAX} wrong host codes for the party \"{meta['title']}\", so "
                                 "finding its host page by code is switched off until the host picks a new code.")
            metrics.event("find_host", ok=False)
            raise nope
        old = meta["hostTokenHash"]
        try:
            self.db.transact([
                self.db.op_put({"pk": f"TOKEN#{th}", "sk": "TOKEN", "role": "host", "eid": eid,
                                "ttl": int(meta["ttl"])}, cond="attribute_not_exists(pk)"),
                self.db.op_update(f"TOKEN#{old}", "TOKEN", "SET revoked = :t", values={":t": True}),
                self.db.op_update(ev(eid), "META",
                                  "SET hostTokenHash = :new, hostFindFails = :z REMOVE hostFindLockUntil",
                                  values={":new": th, ":old": old, ":z": 0}, cond="hostTokenHash = :old"),
            ])
        except ClientError as err:
            cancel_codes(err)
            raise ApiError(409, "stale", "Something changed in the meantime. Try again.") from None
        metrics.event("find_host", ok=True)
        self._tell_owner("The Owlery: a host page was found by its code",
                         f"Someone typed the host code for the party \"{meta['title']}\" and got a new host link. The "
                         "old host link stopped working. Nothing else changed.")
        return {"title": meta["title"]}

    def find_cohost(self, slug: str, body: Any, ip: str) -> Dict[str, Any]:
        """A co-host's name and 6-digit code bring back their co-host page from any browser, with the same limits
        as the host code: a new link made by the browser, the old one stops working, the owner gets an email."""
        self.limiter.hit(f"findhost#{ip}", FIND_PER_IP, HOUR, "Too many tries.")  # shared with the host code
        meta = self.events.by_slug(slug)
        if not isinstance(body, dict) or set(body) - {"name", "code", "tokenHash"}:
            raise bad("Unexpected request.")
        th = S.token_hash(body.get("tokenHash"))
        name = body.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise bad("Type your name as the host added you.")
        code = host_code(body.get("code"))
        if not code:
            raise bad("Type your 6-digit code.")
        eid = meta["eid"]
        nope = ApiError(403, "no_match", "That name and code don't match a co-host of this party. Check them and try again.")
        key = " ".join(name.split()).casefold()
        mine = [c for c in self.db.query(ev(eid), "COLLAB#") if " ".join(c["name"].split()).casefold() == key]
        if not mine:
            raise nope
        for c in mine:
            if c["tokenHash"] == th:  # a retry of a request that already worked
                return {"title": meta["title"], "name": c["name"], "replayed": True}
        coded = [c for c in mine if c.get("findHash")]
        if not coded:
            raise nope
        now = self.clock()
        off = [c for c in coded if int(c.get("findFails", 0)) >= HOST_FIND_MAX]
        ready = [c for c in coded if c not in off and int(c.get("findLockUntil", 0)) <= now]
        if not ready:
            if len(off) == len(coded):
                raise ApiError(429, "locked", "Too many wrong codes, so this way back is switched off. If you still "
                                              "have your co-host link, pick a new code there. If not, ask the host to "
                                              "remove you and add you again.")
            wait = min(int(c.get("findLockUntil", 0)) for c in coded if c not in off) - now
            raise ApiError(429, "locked", f"Too many wrong codes. Try again in {max(1, -(-int(wait) // 60))} minutes.")
        hit = next((c for c in ready if hmac.compare_digest(
            c["findHash"], code_hash(self.settings, eid, f"COLLAB:{c['cid']}", code))), None)
        if hit is None:
            for c in ready:  # a wrong code counts against every co-host with this name
                self._cohost_wrong(meta, c)
            metrics.event("find_cohost", ok=False)
            raise nope
        cid, old = hit["cid"], hit["tokenHash"]
        try:
            self.db.transact([
                self.db.op_put({"pk": f"TOKEN#{th}", "sk": "TOKEN", "role": "collab", "eid": eid, "cid": cid,
                                "ttl": int(meta["ttl"])}, cond="attribute_not_exists(pk)"),
                self.db.op_update(f"TOKEN#{old}", "TOKEN", "SET revoked = :t", values={":t": True}),
                self.db.op_update(ev(eid), f"COLLAB#{cid}", "SET tokenHash = :new, findFails = :z REMOVE findLockUntil",
                                  values={":new": th, ":old": old, ":z": 0}, cond="tokenHash = :old"),
            ])
        except ClientError as err:
            cancel_codes(err)
            raise ApiError(409, "stale", "Something changed in the meantime. Try again.") from None
        metrics.event("find_cohost", ok=True)
        self._tell_owner("The Owlery: a co-host page was found by its code",
                         f"Someone typed a co-host's name and code for the party \"{meta['title']}\" and got a new "
                         "co-host link. The old co-host link stopped working. Nothing else changed.")
        return {"title": meta["title"], "name": hit["name"]}

    def _cohost_wrong(self, meta: Dict[str, Any], c: Dict[str, Any]) -> None:
        """One more wrong code for a co-host: a pause of an hour every 5, switched off at 20 (the owner hears)."""
        eid = meta["eid"]
        try:
            after = self.db.update(ev(eid), f"COLLAB#{c['cid']}", "SET findFails = if_not_exists(findFails, :z) + :one",
                                   values={":z": 0, ":one": 1}, cond="attribute_exists(pk)")
        except ClientError as err:
            if is_condition_failure(err):  # removed in the meantime
                return
            raise
        fails = int(after.get("findFails", 0))
        if fails % HOST_FIND_PAUSE == 0:
            self.db.update(ev(eid), f"COLLAB#{c['cid']}", "SET findLockUntil = :u", values={":u": int(self.clock()) + HOUR})
        if fails == HOST_FIND_MAX:
            self._tell_owner("The Owlery: a co-host code was switched off",
                             f"Someone typed {HOST_FIND_MAX} wrong codes for a co-host of the party \"{meta['title']}\", "
                             "so finding that co-host page by code is switched off until they pick a new code.")

    def _auth(self, token: str, *, collaborator_ok: bool = False) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        tok, meta = self.auth.resolve(token, ("host", "collab"))
        if tok["role"] != "host" and not collaborator_ok:
            raise HOST_ONLY
        return tok, meta

    def who(self, token: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """The host's or a co-host's link and their party, for pages that only need to know who's asking."""
        return self._auth(token, collaborator_ok=True)

    def view(self, token: str) -> Dict[str, Any]:
        tok, meta = self._auth(token, collaborator_ok=True)
        return self._view(meta, tok["role"], tok.get("cid", ""))

    def _actor(self, tok: Dict[str, Any], meta: Dict[str, Any]) -> str:
        """Who did it, by name, for the host page's record of new links and blocked pairs."""
        if tok["role"] == "host":
            return meta["hostName"]
        collab = self.db.get(ev(meta["eid"]), f"COLLAB#{tok['cid']}")
        if not collab:
            raise ApiError(401, "bad_link", "This private link isn't valid any more.")
        return collab["name"]

    def _view(self, meta: Dict[str, Any], role: str, cid: str = "") -> Dict[str, Any]:
        eid = meta["eid"]
        everyone = self.people(eid)
        people = sorted(everyone.values(), key=lambda p: (p["createdAt"], p["pid"]))
        names = {p["pid"]: p["name"] for p in people}
        event = public_event(meta)
        event.update(personCount=int(meta["personCount"]), guestCount=int(meta.get("guestCount", 0)),
                     maxGuests=guest_cap(meta, self.settings))
        out: Dict[str, Any] = {
            "role": role,
            "event": event,
            "people": [{"pid": p["pid"], "name": p["name"], "kind": p["kind"], "how": how_of(p),
                        "rel": p.get("rel", ""), "bringerId": p.get("bringerId", ""), "status": p["status"],
                        "createdAt": p["createdAt"],
                        **({"socks": sum(steps_of(p, meta).values())} if p["kind"] == "guest" else {}),
                        **({"newLink": {"by": p["linkBy"], "at": p["linkAt"]}} if p.get("linkBy") else {})}
                       for p in people],
            "draw": {**summary(meta), "autoDrawTried": bool(meta.get("autoDrawTried")),
                     "autoDrawError": meta.get("autoDrawError", "")},
            "progress": party_progress(everyone, meta),
        }
        event["detailsVersion"] = int(meta["detailsVersion"])  # co-hosts edit the details too
        if role == "host":
            out["hasCode"] = bool(meta.get("hostFindHash"))  # the host's 6-digit code for finding this page again
        else:  # a co-host's own 6-digit code, for finding their co-host page again
            out["hasCode"] = bool((self.db.get(ev(eid), f"COLLAB#{cid}") or {}).get("findHash"))
        finds = sorted(self.db.query(ev(eid), "SECRET#"), key=lambda f: int(f["rank"]))
        event["prize"] = meta.get("prize", "")
        out["blocks"] = [list(b) for b in meta.get("blocks", [])]
        out["blockBy"] = dict(meta.get("blockBy", {}))  # "pidA:pidB" (sorted) -> who kept them apart
        out["secretFinders"] = [{"name": f["name"], "rank": int(f["rank"]), "foundAt": f["foundAt"]} for f in finds]
        out["plusOnes"] = [
            {"pid": p["pid"], "name": p["name"], "rel": p.get("rel", ""), "likes": p.get("likes", ""),
             "bringerId": p.get("bringerId", ""), "bringerName": names.get(p.get("bringerId", ""), ""),
             "status": p["status"], "aiOk": bool(everyone.get(p.get("bringerId", ""), {}).get("aiConsent")),
             "ideas": self.ideas.cached(eid, p["pid"], version_key(p))}
            for p in people if p["kind"] == "family" and p["status"] in ("PENDING", "APPROVED")]
        joined = {p["name"].casefold() for p in people if p["kind"] == "guest" and p["status"] in ("PENDING", "APPROVED")}
        out["guestList"] = {"version": int(meta.get("listVersion", 0)),
                            "names": [{"name": n, "joined": n.casefold() in joined} for n in meta.get("guestList", [])]}
        if role != "host":
            return out
        out["collaborators"] = sorted(({"cid": c["cid"], "name": c["name"], "createdAt": c["createdAt"]}
                                       for c in self.db.query(ev(eid), "COLLAB#")), key=lambda c: c["createdAt"])
        return out

    def pairs(self, token: str) -> Dict[str, Any]:
        """Who has whom. The host only, and only when they ask: each look unseals every pair (KMS logs it)."""
        _, meta = self._auth(token)
        if meta["status"] != "DRAWN":
            raise ApiError(409, "not_drawn", "The elves haven't drawn names yet.")
        names = {pid: p["name"] for pid, p in self.people(meta["eid"]).items()}
        rows = [{"giver": names[g], "giftee": names[r]} for g, r in self.draws.pairs(meta).items()
                if g in names and r in names]
        return {"pairs": sorted(rows, key=lambda r: r["giver"].casefold()), "drawnAt": meta.get("drawnAt")}

    def add_collaborator(self, token: str, body: Any) -> Dict[str, Any]:
        _, meta = self._auth(token)
        th, name = S.validate_collaborator(body)
        eid, cid, ttl = meta["eid"], secrets.token_hex(6), int(meta["ttl"])
        ops = [
            self.db.op_update(ev(eid), "META", "SET collabCount = if_not_exists(collabCount, :z) + :one",
                              values={":z": 0, ":one": 1, ":max": MAX_COLLABORATORS},
                              cond="attribute_not_exists(collabCount) OR collabCount < :max"),
            self.db.op_put({"pk": f"TOKEN#{th}", "sk": "TOKEN", "role": "collab", "eid": eid, "cid": cid, "ttl": ttl},
                           cond="attribute_not_exists(pk)"),
            self.db.op_put({"pk": ev(eid), "sk": f"COLLAB#{cid}", "cid": cid, "name": name, "tokenHash": th,
                            "createdAt": self.now_iso(), "ttl": ttl}),
        ]
        try:
            self.db.transact(ops)
        except ClientError as err:
            codes = cancel_codes(err)
            if failed(codes, 1):  # a retry of a request that already worked
                existing = self.db.get(f"TOKEN#{th}", "TOKEN")
                if existing and existing.get("role") == "collab" and existing.get("eid") == eid:
                    return self.view(token)
                raise ApiError(409, "token_taken", "Reload the page and try again.") from None
            if failed(codes, 0):
                raise ApiError(409, "too_many", f"A party can have up to {MAX_COLLABORATORS} collaborators.") from None
            raise
        metrics.event("cohost_added")
        return self.view(token)

    def remove_collaborator(self, token: str, cid: str) -> Dict[str, Any]:
        _, meta = self._auth(token)
        eid = meta["eid"]
        item = self.db.get(ev(eid), f"COLLAB#{cid}")
        if item:
            try:
                self.db.transact([
                    self.db.op_delete(ev(eid), f"COLLAB#{cid}", cond="attribute_exists(pk)"),
                    self.db.op_update(f"TOKEN#{item['tokenHash']}", "TOKEN", "SET revoked = :t", values={":t": True}),
                    self.db.op_update(ev(eid), "META", "SET collabCount = collabCount - :one",
                                      values={":one": 1, ":z": 0}, cond="collabCount > :z"),
                ])
            except ClientError as err:  # removed twice at once: the first one did it
                if not cancel_codes(err):
                    raise
        return self.view(token)

    def plus_one_ideas(self, token: str, pid: str, body: Any) -> Dict[str, Any]:
        """AI gift ideas for a +1, for the host or a co-host, from the one line their guest wrote about them."""
        _, meta = self._auth(token, collaborator_ok=True)
        if not isinstance(body, dict) or set(body) - {"fresh"}:
            raise bad("Unexpected request.")
        fresh = S.flag(body.get("fresh", False), "fresh")
        people = self.people(meta["eid"])
        plus = people.get(pid)
        if not plus or plus["kind"] != "family" or plus["status"] not in ("PENDING", "APPROVED"):
            raise ApiError(404, "no_person", "We couldn't find that +1.")
        bringer = people.get(plus.get("bringerId", ""), {})
        if not bringer.get("aiConsent"):
            raise ApiError(403, "no_consent", f"{bringer.get('name', 'Their guest')} didn't opt in to AI gift ideas.")
        self.limiter.hit(f"ideas#host#{meta['eid']}", 30, 3600)
        budget = f"{meta['budget']} {meta['currency']}"
        return self.ideas.suggest(meta["eid"], pid, version_key(plus), describe(plus, budget), fresh=fresh)

    def _status_op(self, eid: str, pid: str, new: str, old: str) -> Dict[str, Any]:
        return self.db.op_update(ev(eid), f"PERSON#{pid}", "SET #s = :new", names={"#s": "status"},
                                 values={":new": new, ":old": old}, cond="#s = :old")

    def _transact(self, ops: List[Dict[str, Any]]) -> None:
        try:
            self.db.transact(ops)
        except ClientError as err:
            cancel_codes(err)
            raise ApiError(409, "stale", "Something changed in the meantime. Reload and try again.") from None

    def act(self, token: str, pid: str, action: str) -> Dict[str, Any]:
        tok, meta = self._auth(token, collaborator_ok=True)
        if action == "remove" and tok["role"] != "host" and meta["status"] == "DRAWN":
            raise ApiError(403, "host_only", "After the draw, only the host can remove someone.")
        people = self.people(meta["eid"])
        target = people.get(pid)
        if not target:
            raise ApiError(404, "no_person", "We couldn't find that person.")
        outcome = getattr(self, f"_{action}")(meta, people, target)
        metrics.event("guest", action=outcome or action, kind=target["kind"], by=tok["role"])
        view = self.view(token)
        view["outcome"] = outcome or action
        return view

    def _approve(self, meta: Dict[str, Any], people: Dict[str, Any], target: Dict[str, Any]) -> None:
        if target["kind"] != "guest" or target["status"] != "PENDING":
            raise bad("Only waiting guests can be let in.")
        eid = meta["eid"]
        group = [target] + [p for p in people.values() if p.get("bringerId") == target["pid"] and p["status"] == "PENDING"]
        ops = [self._status_op(eid, p["pid"], "APPROVED", "PENDING") for p in group]
        # After the draw they wait for a redraw; the host page says so.
        ops.append(self.db.op_update(ev(eid), "META", "SET rosterVersion = rosterVersion + :one", values={":one": 1}))
        self._transact(ops)

    def _reject(self, meta: Dict[str, Any], people: Dict[str, Any], target: Dict[str, Any]) -> None:
        if target["kind"] != "guest" or target["status"] != "PENDING":
            raise bad("Only waiting guests can be turned away.")
        eid = meta["eid"]
        group = [target] + [p for p in people.values() if p.get("bringerId") == target["pid"] and p["status"] == "PENDING"]
        ops = [self._status_op(eid, p["pid"], "REJECTED", "PENDING") for p in group]
        ops.append(self.db.op_update(ev(eid), "META",
                                     "SET personCount = personCount - :n, guestCount = if_not_exists(guestCount, :one) - :one",
                                     values={":n": len(group), ":one": 1}))
        ops.append(self.db.op_delete(ev(eid), f"NAME#{target['name'].casefold()}"))
        self._transact(ops)

    def _remove(self, meta: Dict[str, Any], people: Dict[str, Any], target: Dict[str, Any]) -> str:
        if target["status"] not in ("PENDING", "APPROVED"):
            raise bad("They're already out.")
        eid = meta["eid"]
        family = [p for p in people.values()
                  if p.get("bringerId") == target["pid"] and p["status"] in ("PENDING", "APPROVED")]
        group = family + [target] if target["kind"] == "guest" else [target]

        def own_ops(p: Dict[str, Any]) -> List[Dict[str, Any]]:
            ops = [self._status_op(eid, p["pid"], "REMOVED", p["status"])]
            if p["kind"] == "guest":
                ops.append(self.db.op_delete(ev(eid), f"NAME#{p['name'].casefold()}"))
                ops.append(self.db.op_update(f"TOKEN#{p['tokenHash']}", "TOKEN", "SET revoked = :t", values={":t": True}))
            return ops

        outcome = "removed"
        for p in group:  # one transaction each, re-reading the party in case a step undid the draw
            current = self.db.get(ev(eid), "META")
            if current["status"] == "DRAWN":
                try:
                    result = self.draws.splice_out(eid, p["pid"], own_ops(p), guest=p["kind"] == "guest")
                    outcome = "undone" if "undone" in (outcome, result) else result
                except ClientError as err:
                    cancel_codes(err)
                    raise ApiError(409, "stale", "Something changed in the meantime. Reload and try again.") from None
                continue
            self._transact(own_ops(p) + [self.db.op_update(
                ev(eid), "META", "SET personCount = personCount - :one, rosterVersion = rosterVersion + :one, "
                                 "guestCount = if_not_exists(guestCount, :g) - :g",
                names={"#s": "status"}, values={":one": 1, ":drawn": "DRAWN", ":g": int(p["kind"] == "guest")},
                cond="#s <> :drawn")])
        return outcome

    def blocks(self, token: str, body: Any, add: bool) -> Dict[str, Any]:
        tok, meta = self._auth(token, collaborator_ok=True)
        if not isinstance(body, dict):
            raise bad("Unexpected request.")
        a, b = S.person_id(body.get("a")), S.person_id(body.get("b"))
        people = self.people(meta["eid"])
        if a == b or a not in people or b not in people:
            raise bad("Pick two different people.")
        pair = sorted([a, b])
        current = [sorted(x) for x in meta.get("blocks", [])]
        by = dict(meta.get("blockBy", {}))
        key = ":".join(pair)
        if add:
            if people[a]["kind"] != "guest" or people[b]["kind"] != "guest":
                raise bad("Only guests are in the draw, so only guests can be kept apart.")
            if pair in current:
                return self.view(token)
            if len(current) >= 50:
                raise bad("That's a lot of blocked pairs. Remove some first.")
            new = current + [pair]
            by[key] = self._actor(tok, meta)
        else:
            new = [x for x in current if x != pair]
            by.pop(key, None)
        by = {k: v for k, v in by.items() if k.split(":") in new}
        try:
            self.db.update(ev(meta["eid"]), "META",
                           "SET blocks = :b, blockBy = :by, blocksVersion = blocksVersion + :one, "
                           "rosterVersion = rosterVersion + :one",
                           values={":b": new, ":by": by, ":one": 1, ":v": meta["blocksVersion"]}, cond="blocksVersion = :v")
        except ClientError as err:
            if is_condition_failure(err):
                raise ApiError(409, "stale", "The blocked pairs changed in another tab. Reload and try again.") from None
            raise
        return self.view(token)

    def control(self, token: str, action: str) -> Dict[str, Any]:
        tok, meta = self._auth(token, collaborator_ok=action != "redraw")
        if action == "close":
            self.events.close(meta)
        elif action == "reopen":
            self.events.reopen(meta)
        elif action in ("draw", "redraw"):
            self.draws.run(meta["eid"], redraw=action == "redraw")
        metrics.event("host_" + action, by=tok["role"])
        return self.view(token)

    def update(self, token: str, body: Any) -> Dict[str, Any]:
        tok, meta = self._auth(token, collaborator_ok=True)
        changes = body.get("event") if isinstance(body, dict) else None
        self.events.update_details(meta, body)
        metrics.event("details_edited", by=tok["role"], fields=sorted(changes) if isinstance(changes, dict) else [])
        return self.view(token)

    def guest_list(self, token: str, body: Any) -> Dict[str, Any]:
        """Set the guest list. With names, only they can join (picking their name); empty means anyone
        with the guest link can ask. Taking a name off doesn't remove someone who already joined."""
        _, meta = self._auth(token, collaborator_ok=True)
        names = S.validate_guest_list(body, guest_cap(meta, self.settings))
        version = body.get("version")
        if not isinstance(version, int) or isinstance(version, bool):
            raise bad("Missing version.")
        try:
            self.db.update(ev(meta["eid"]), "META",
                           "SET listOnly = :only, guestList = :names, guestKeys = :keys, "
                           "listVersion = if_not_exists(listVersion, :z) + :one",
                           values={":only": bool(names), ":names": names, ":keys": [n.casefold() for n in names],
                                   ":z": 0, ":one": 1, ":ver": version, ":count": len(names)},
                           cond="((attribute_not_exists(listVersion) AND :ver = :z) OR listVersion = :ver) "
                                "AND (attribute_not_exists(maxGuests) OR maxGuests >= :count)")
        except ClientError as err:
            if is_condition_failure(err):  # the list moved, or the party's limit was lowered at that moment
                raise ApiError(409, "stale", "The guest list changed in another tab. Reload and try again.") from None
            raise
        return self.view(token)

    def new_link(self, token: str, pid: str, body: Any) -> Dict[str, Any]:
        """A guest lost their private link (new phone, cleared browser): the host makes them a new one.
        The page makes the link and shows it once; the old link stops working in the same step. The host
        page shows who made it and when: a new link opens the guest's page, so co-hosts use it on their honor."""
        tok, meta = self._auth(token, collaborator_ok=True)
        if not isinstance(body, dict) or set(body) - {"tokenHash"}:
            raise bad("Unexpected request.")
        th = S.token_hash(body.get("tokenHash"))
        eid = meta["eid"]
        person = self.db.get(ev(eid), f"PERSON#{pid}")
        if not person or person["kind"] != "guest" or person["status"] not in ("PENDING", "APPROVED"):
            raise ApiError(404, "no_person", "We couldn't find that guest.")
        if person["tokenHash"] == th:  # a retry of a request that already worked
            return self.view(token)
        by = self._actor(tok, meta)
        try:
            self.db.transact([
                self.db.op_put({"pk": f"TOKEN#{th}", "sk": "TOKEN", "role": "guest", "eid": eid, "pid": pid,
                                "ttl": int(meta["ttl"])}, cond="attribute_not_exists(pk)"),
                self.db.op_update(f"TOKEN#{person['tokenHash']}", "TOKEN", "SET revoked = :t", values={":t": True}),
                self.db.op_update(ev(eid), f"PERSON#{pid}", "SET tokenHash = :new, linkBy = :by, linkAt = :at",
                                  values={":new": th, ":old": person["tokenHash"], ":by": by, ":at": self.now_iso()},
                                  cond="tokenHash = :old"),
            ])
        except ClientError as err:
            cancel_codes(err)
            raise ApiError(409, "stale", "Something changed in the meantime. Reload and try again.") from None
        metrics.event("new_link", by=tok["role"])
        return self.view(token)
