"""Counters that cap traffic and AI spend, enforced with conditional writes."""
from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Callable

from botocore.exceptions import ClientError

from .db import Db, is_condition_failure
from .errors import ApiError


class RateLimiter:
    """Fixed-window limiter: at most `limit` hits per `window` seconds per key."""

    def __init__(self, db: Db, clock: Callable[[], float] = time.time):
        self.db = db
        self.clock = clock

    def refusal(self, window: int, what: str = "Too many tries.") -> ApiError:
        """A 429 that says when the window turns over (windows start on the clock: the hour, for an hour)."""
        minutes = max(1, math.ceil((window - self.clock() % window) / 60))
        wait = ("a minute" if minutes == 1 else f"{minutes} minutes" if minutes < 120
                else f"{math.ceil(minutes / 60)} hours")
        return ApiError(429, "slow_down", f"{what} Try again in {wait}.")

    def used(self, key: str, window: int) -> int:
        item = self.db.get(f"RL#{key}", str(int(self.clock() // window)))
        return int(item["count"]) if item else 0

    def hit(self, key: str, limit: int, window: int, what: str = "Too many tries.") -> None:
        now = self.clock()
        slot = int(now // window)
        try:
            self.db.update(f"RL#{key}", str(slot), "SET #c = if_not_exists(#c, :z) + :one, #t = :ttl",
                           values={":z": 0, ":one": 1, ":lim": limit, ":ttl": int(now) + 2 * window},
                           names={"#c": "count", "#t": "ttl"},
                           cond="attribute_not_exists(#c) OR #c < :lim")
        except ClientError as err:
            if is_condition_failure(err):
                raise self.refusal(window, what) from None
            raise


class UsageMeter:
    """Counts AI calls per calendar month and refuses past the cap."""

    def __init__(self, db: Db, cap: int):
        self.db = db
        self.cap = cap

    @staticmethod
    def _month() -> str:
        return datetime.now(timezone.utc).strftime("%Y%m")

    def take(self) -> None:
        try:
            self.db.update(f"USAGE#{self._month()}", "GLOBAL", "SET calls = if_not_exists(calls, :z) + :one",
                           values={":z": 0, ":one": 1, ":cap": self.cap},
                           cond="attribute_not_exists(calls) OR calls < :cap")
        except ClientError as err:
            if is_condition_failure(err):
                raise ApiError(503, "ai_cap", "The elves are out of ideas for this month.") from None
            raise

    def give_back(self) -> None:
        self.db.update(f"USAGE#{self._month()}", "GLOBAL", "SET calls = calls - :one",
                       values={":one": 1, ":z": 0}, cond="calls > :z")
