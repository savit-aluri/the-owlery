"""People asking the site's owner for a host invite code (the "ask for a code" page).

A request is kept for 30 days, one per email address, and emailed to the owner through SNS. The owner
replies by hand with a code from scripts/invite.sh. Nobody else sees requests, and the owner's own
address never reaches the page.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from botocore.exceptions import ClientError

from . import schema as S
from . import metrics
from .config import Settings
from .db import Db, is_condition_failure
from .errors import ApiError, bad
from .limits import RateLimiter

log = logging.getLogger()
HOUR, DAY = 3600, 86400
PER_IP = 3      # requests an hour from one place
PER_DAY = 40    # requests a day across the site, so a flood can't bury the owner's inbox
KEEP_DAYS = 30
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[a-z]{2,24}$")
FIELDS = {"name", "email", "note", "website"}  # website: a hidden field only bots fill in


def validate_ask(raw: Any) -> Optional[Dict[str, str]]:
    """The request, or None for a bot (it filled the hidden field and gets the usual answer)."""
    if not isinstance(raw, dict) or set(raw) - FIELDS:
        raise bad("Unexpected request.")
    if raw.get("website"):
        return None
    name = S.clean(raw.get("name"), "Your name", 40, required=True)
    email = S.clean(raw.get("email"), "Your email", 254, required=True).lower()
    if not EMAIL_RE.match(email):
        raise bad("That email doesn't look right.")
    note = S.clean(raw.get("note"), "The note", 300, multiline=True)
    return {"name": name, "email": email, "note": note}


class InviteRequests:
    def __init__(self, settings: Settings, db: Db, limiter: RateLimiter, sns: Any = None,
                 clock: Callable[[], float] = time.time):
        self.settings, self.db, self.limiter, self.clock = settings, db, limiter, clock
        self._sns = sns

    @property
    def sns(self) -> Any:
        if self._sns is None:
            import boto3
            self._sns = boto3.client("sns")
        return self._sns

    def ask(self, body: Any, ip: str) -> Dict[str, Any]:
        req = validate_ask(body)  # typos cost nothing: only real requests count toward the limits
        if req is None:
            return {"ok": True}
        self.limiter.hit(f"ask#{ip}", PER_IP, HOUR, "Too many requests from here.")
        now = self.clock()
        key = hashlib.sha256(req["email"].encode()).hexdigest()
        item = {"pk": f"ASK#{key}", "sk": "ASK", **req,
                "createdAt": datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "ttl": int(now) + KEEP_DAYS * DAY}
        try:
            self.db.put(item, cond="attribute_not_exists(pk)")
        except ClientError as err:
            if is_condition_failure(err):  # asked already: one email to the owner is enough
                return {"ok": True, "again": True}
            raise
        try:
            self.limiter.hit("ask#site", PER_DAY, DAY, "The owls have had a lot of requests today.")
            self._tell_owner(req)
        except Exception:
            self.db.delete(item["pk"], "ASK")  # not sent, so let them try again
            raise
        metrics.event("code_requested", note=bool(req["note"]))
        return {"ok": True}

    def _tell_owner(self, req: Dict[str, str]) -> None:
        text = (f"{req['name']} would like an invite code to host a party on The Owlery.\n\n"
                f"Their email: {req['email']}\n"
                f"Their note: {req['note'] or '(none)'}\n\n"
                "To say yes, make a code with scripts/invite.sh and email it to them.\n"
                f"This request is deleted after {KEEP_DAYS} days.")
        if not self.settings.request_topic_arn:
            log.warning("invite code request (no REQUEST_TOPIC_ARN, so not emailed):\n%s", text)
            return
        try:
            self.sns.publish(TopicArn=self.settings.request_topic_arn,
                             Subject="The Owlery: someone asked for an invite code", Message=text)
        except ClientError:
            log.exception("couldn't email an invite code request")
            raise ApiError(503, "not_sent", "The owls couldn't carry that just now. Try again in a minute.") from None
