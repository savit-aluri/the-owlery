"""The draw: one random loop of guests, sealed, committed with a single conditional write.

Only guests are drawn. A guest's +1s come along to the party but stay out of the draw:
the host sees what they like and gets them something.

Why one loop (A -> B -> C -> ... -> A): nobody can draw themselves, and if someone drops
out after the draw, their giver simply takes over their giftee (a "splice").
"""
from __future__ import annotations

import secrets
import time
from collections import Counter
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from botocore.exceptions import ClientError

from . import metrics
from .db import Db, ev, is_condition_failure
from .errors import ApiError
from .seal import Sealer


class DrawImpossible(Exception):
    pass


class Rules:
    """Who may give to whom: not yourself, not your own household, not a blocked pair."""

    def __init__(self, people: Iterable[Dict[str, Any]], blocks: Iterable[Sequence[str]]):
        self.household = {p["pid"]: p.get("bringerId") or p["pid"] for p in people}
        self.blocks = {frozenset(b) for b in blocks}

    def allowed(self, giver: str, giftee: str) -> bool:
        return (giver != giftee
                and self.household.get(giver) != self.household.get(giftee)
                and frozenset((giver, giftee)) not in self.blocks)


def plan_cycle(ids: Sequence[str], allowed: Callable[[str, str], bool], rng: Any = None,
               tries: int = 4000, step_limit: int = 200_000,
               households: Optional[Dict[str, str]] = None) -> List[str]:
    """Return a random cyclic order where each person gives to the next one.

    Random shuffles first (uniform over valid loops); a randomised backtracking search
    covers tightly constrained groups. Raises DrawImpossible when no loop exists.
    """
    rng = rng or secrets.SystemRandom()
    n = len(ids)
    if n < 3:
        raise DrawImpossible("The draw needs at least 3 people.")
    if households:
        biggest = max(Counter(households[i] for i in ids).values())
        if biggest * 2 > n:
            raise DrawImpossible("One family is more than half the group, so they'd have to draw each other.")
    order = list(ids)
    for _ in range(tries):
        rng.shuffle(order)
        if all(allowed(order[i], order[(i + 1) % n]) for i in range(n)):
            return list(order)
    rng.shuffle(order)
    start = order[0]
    path, used, steps = [start], {start}, [0]

    def extend() -> bool:
        if len(path) == n:
            return allowed(path[-1], start)
        options = [x for x in order if x not in used and allowed(path[-1], x)]
        rng.shuffle(options)
        for x in options:
            steps[0] += 1
            if steps[0] > step_limit:
                return False
            path.append(x)
            used.add(x)
            if extend():
                return True
            path.pop()
            used.discard(x)
        return False

    if extend():
        return path
    raise DrawImpossible("No draw fits these blocked pairs. Unblock a pair or let more guests in.")


def new_draw_id() -> str:
    return f"{int(time.time() * 1000):x}{secrets.token_hex(3)}"


def summary(meta: Dict[str, Any]) -> Dict[str, Any]:
    return {"status": meta["status"], "drawnCount": int(meta.get("drawnCount", 0)),
            "drawnAt": meta.get("drawnAt")}


class DrawService:
    def __init__(self, db: Db, sealer: Sealer, clock: Callable[[], float] = time.time):
        self.db = db
        self.sealer = sealer
        self.clock = clock

    def _now_iso(self) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock()))

    def _approved(self, eid: str) -> List[Dict[str, Any]]:
        """Guests who are in. +1s (kind "family") are never drawn."""
        return [p for p in self.db.query(ev(eid), "PERSON#") if p["status"] == "APPROVED" and p["kind"] == "guest"]

    def run(self, eid: str, *, redraw: bool = False) -> Dict[str, Any]:
        meta = self.db.get(ev(eid), "META")
        if meta["status"] == "DRAWN" and not redraw:
            return summary(meta)  # already done: running it again changes nothing
        if meta["status"] == "OPEN":
            try:
                self.db.update(ev(eid), "META", "SET #s = :locked, gsi1sk = :due",
                               values={":locked": "LOCKED", ":open": "OPEN", ":due": f"{meta['deleteAt']}#{eid}"},
                               names={"#s": "status"}, cond="#s = :open")
            except ClientError as err:
                if not is_condition_failure(err):
                    raise
            meta = self.db.get(ev(eid), "META")
        expected = "DRAWN" if redraw else "LOCKED"
        if meta["status"] == "DRAWN" and not redraw:
            return summary(meta)
        if meta["status"] != expected:
            raise ApiError(409, "bad_state", "The party isn't ready for that.")

        people = self._approved(eid)
        rules = Rules(people, meta.get("blocks", []))
        try:
            order = plan_cycle([p["pid"] for p in people], rules.allowed, households=rules.household)
        except DrawImpossible as err:
            raise ApiError(409, "draw_impossible", str(err)) from None

        draw_id = new_draw_id()
        n = len(order)
        self.db.batch_put({"pk": ev(eid), "sk": f"DRAW#{draw_id}#GIVER#{giver}", "ttl": int(meta["ttl"]),
                           "sealed": self.sealer.seal(eid, draw_id, giver, order[(i + 1) % n])}
                          for i, giver in enumerate(order))
        # The commit point: pairs staged above are invisible until META points at draw_id.
        values = {":drawn": "DRAWN", ":d": draw_id, ":at": self._now_iso(), ":n": n,
                  ":v": meta["rosterVersion"]}
        cond = "#s = :locked AND rosterVersion = :v"
        if redraw:
            cond = "#s = :drawn AND drawId = :old AND rosterVersion = :v"
            values[":old"] = meta["drawId"]
        else:
            values[":locked"] = "LOCKED"
        try:
            meta = self.db.update(ev(eid), "META", "SET #s = :drawn, drawId = :d, drawnAt = :at, drawnCount = :n",
                                  values=values, names={"#s": "status"}, cond=cond)
        except ClientError as err:
            if not is_condition_failure(err):
                raise
            latest = self.db.get(ev(eid), "META")
            if latest["status"] == "DRAWN" and not redraw:
                return summary(latest)
            raise ApiError(409, "roster_changed", "The guest list changed while drawing. Try again.") from None
        metrics.event("drawn", redraw=redraw, guests=n)
        return summary(meta)

    def giftee_of(self, meta: Dict[str, Any], giver: str) -> Optional[str]:
        item = self.db.get(ev(meta["eid"]), f"DRAW#{meta['drawId']}#GIVER#{giver}")
        if not item:
            return None
        return self.sealer.open(meta["eid"], meta["drawId"], giver, item["sealed"])

    def in_draw(self, meta: Dict[str, Any], giver: str) -> bool:
        """Whether this guest has a giftee in the current draw, without unsealing it."""
        return bool(self.db.get(ev(meta["eid"]), f"DRAW#{meta['drawId']}#GIVER#{giver}"))

    def pairs(self, meta: Dict[str, Any]) -> Dict[str, str]:
        prefix = f"DRAW#{meta['drawId']}#GIVER#"
        out = {}
        for item in self.db.query(ev(meta["eid"]), prefix):
            giver = item["sk"][len(prefix):]
            out[giver] = self.sealer.open(meta["eid"], meta["drawId"], giver, item["sealed"])
        return out

    def splice_out(self, eid: str, pid: str, extra_ops: List[Dict[str, Any]], *, guest: bool = True) -> str:
        """Take one person out of a finished draw. Returns "removed", "spliced" or "undone".

        Normally their giver takes over their giftee ("spliced"), so nobody else's giftee changes.
        If that would pair a household or a blocked pair, or leave fewer than 3, the draw is
        undone instead and the host draws again. `extra_ops` (marking the person removed) commit
        in the same transaction; they must not touch META.
        """
        meta = self.db.get(ev(eid), "META")
        draw_id = meta["drawId"]
        pairs = self.pairs(meta)
        if pid not in pairs:  # approved after the draw, still waiting, or a +1
            self.db.transact(extra_ops + [self._meta_op(meta, "", guest)])
            return "removed"
        giftee = pairs[pid]
        giver = next(g for g, r in pairs.items() if r == pid)
        everyone = self.db.query(ev(eid), "PERSON#")
        if len(pairs) - 1 < 3 or not Rules(everyone, meta.get("blocks", [])).allowed(giver, giftee):
            undo = ("SET #s = :locked, drawnCount = :z, personCount = personCount - :one, "
                    "rosterVersion = rosterVersion + :one, guestCount = if_not_exists(guestCount, :one) - :one "
                    "REMOVE drawId, drawnAt")
            self.db.transact(extra_ops + [self.db.op_update(
                ev(eid), "META", undo, names={"#s": "status"},
                values={":locked": "LOCKED", ":z": 0, ":one": 1, ":d": draw_id}, cond="drawId = :d")])
            return "undone"
        ops = extra_ops + [
            self.db.op_put({"pk": ev(eid), "sk": f"DRAW#{draw_id}#GIVER#{giver}", "ttl": int(meta["ttl"]),
                            "sealed": self.sealer.seal(eid, draw_id, giver, giftee)}),
            self.db.op_delete(ev(eid), f"DRAW#{draw_id}#GIVER#{pid}"),
            # Their Santa has a new giftee: the seal, "found" and "wrapped" socks start again.
            self.db.op_update(ev(eid), f"PERSON#{giver}", "SET progRev = if_not_exists(progRev, :z) + :one REMOVE prog",
                              values={":z": 0, ":one": 1}),
            self._meta_op(meta, "drawnCount = drawnCount - :one, ", True),
        ]
        self.db.transact(ops)
        return "spliced"

    def _meta_op(self, meta: Dict[str, Any], extra: str, guest: bool) -> Dict[str, Any]:
        return self.db.op_update(ev(meta["eid"]), "META",
                                 f"SET {extra}personCount = personCount - :one, rosterVersion = rosterVersion + :one, "
                                 "guestCount = if_not_exists(guestCount, :g) - :g",
                                 values={":one": 1, ":d": meta["drawId"], ":g": int(guest)}, cond="drawId = :d")
