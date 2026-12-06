"""Lambda entry points: `handle` serves /api/* behind CloudFront, `sweep` runs every 15 minutes.

Routes (private links travel in the X-Santa-Link header, never in a URL):
  GET  /api/events/{slug}                 public party details and the questions
  POST /api/events                        host a party (open within daily limits; an invite code skips them)
  POST /api/invite-requests               ask the site's owner for an invite code
  POST /api/events/{slug}/join            send your letter (with an optional 4-digit code)
  POST /api/events/{slug}/find            your name and code: a new private link to your page, from any browser
  POST /api/events/{slug}/find-host       the host's 6-digit code: a new host link, from any browser
  POST /api/events/{slug}/find-cohost     a co-host's name and 6-digit code: a new co-host link, from any browser
  GET  /api/me        PUT /api/me         your page; edit your answers
  PUT  /api/me/code                       pick or change your 4-digit code
  POST /api/me/ideas                      AI gift ideas for your giftee
  POST /api/me/secret                     the hidden candle
  POST /api/me/progress                   tick a step: broke the seal, found a gift, wrapped it
  GET  /api/host      PUT /api/host/event the host or co-host page (a co-host sees less); edit party details
  POST /api/host/people/{pid}/{approve|reject|remove}   (co-hosts: remove only before the draw)
  POST /api/host/blocks                   block a pair      POST /api/host/blocks/delete  unblock
  POST /api/host/{close|reopen|draw|redraw}  (redraw: host only)
  GET  /api/host/pairs                    who has whom (host only)
  POST /api/host/collaborators            add one   POST /api/host/collaborators/{cid}/delete  remove (host only)
  POST /api/host/plus-ones/{pid}/ideas    AI gift ideas for a +1
  PUT  /api/host/guest-list               the party's guest list
  PUT  /api/host/code                     pick or change this page's 6-digit code (the host's, or a co-host's own)
  POST /api/host/people/{pid}/new-link    a new private link for a guest who lost theirs (the page shows who made it)
  POST /api/host/reports                  report a problem (host or co-host): sorted by Claude, bugs queued
"""
from __future__ import annotations

import base64
import hmac
import json
import logging
import re
import time
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

import boto3

from . import metrics
from .asks import InviteRequests
from .config import Settings
from .db import Db
from .draw import DrawService
from .errors import ApiError
from .ideas import GiftIdeas
from .limits import RateLimiter
from .reports import ProblemReports
from .seal import Sealer
from .services import Auth, EventService, GuestService, HostService

log = logging.getLogger()
log.setLevel(logging.INFO)
MAX_BODY = 16 * 1024


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError(f"Can't encode {type(value).__name__}")


def respond(status: int, body: Any) -> Dict[str, Any]:
    return {"statusCode": status,
            "headers": {"content-type": "application/json", "cache-control": "no-store"},
            "body": json.dumps(body, default=_json_default, separators=(",", ":"))}


class App:
    """Wires the services together and routes one HTTP API (payload v2) request."""

    def __init__(self, settings: Settings, resource: Any = None, kms: Any = None, ssm: Any = None,
                 sns: Any = None, clock: Callable[[], float] = time.time):
        self.settings = settings
        db = Db(settings.table_name, resource)
        limiter = RateLimiter(db, clock)
        auth = Auth(db)
        draws = DrawService(db, Sealer(settings.kms_key_id, kms), clock)
        self.events = EventService(settings, db, limiter, clock, draws=draws)
        self.guests = GuestService(settings, db, limiter, auth, self.events, draws, GiftIdeas(settings, db, ssm), clock)
        self.host = HostService(settings, db, limiter, auth, self.events, draws, self.guests.ideas, clock, sns=sns)
        self.asks = InviteRequests(settings, db, limiter, sns, clock)
        self.reports = ProblemReports(settings, db, limiter, self.guests.ideas._anthropic, sns, clock)
        self.routes: List[Tuple[str, "re.Pattern[str]", Callable[..., Any]]] = [
            ("GET", re.compile(r"^/api/events/([a-z2-9]{10})$"), lambda r, slug: self.events.public(slug)),
            ("POST", re.compile(r"^/api/events$"), lambda r: self.events.create(r.json(), r.ip)),
            ("POST", re.compile(r"^/api/invite-requests$"), lambda r: self.asks.ask(r.json(), r.ip)),
            ("POST", re.compile(r"^/api/events/([a-z2-9]{10})/join$"),
             lambda r, slug: self.guests.join(slug, r.json(), r.ip)),
            ("POST", re.compile(r"^/api/events/([a-z2-9]{10})/find$"),
             lambda r, slug: self.guests.find(slug, r.json(), r.ip)),
            ("POST", re.compile(r"^/api/events/([a-z2-9]{10})/find-host$"),
             lambda r, slug: self.host.find(slug, r.json(), r.ip)),
            ("POST", re.compile(r"^/api/events/([a-z2-9]{10})/find-cohost$"),
             lambda r, slug: self.host.find_cohost(slug, r.json(), r.ip)),
            ("GET", re.compile(r"^/api/me$"), lambda r: self.guests.me(r.token())),
            ("PUT", re.compile(r"^/api/me/code$"), lambda r: self.guests.set_code(r.token(), r.json())),
            ("PUT", re.compile(r"^/api/me$"), lambda r: self.guests.update_me(r.token(), r.json())),
            ("POST", re.compile(r"^/api/me/ideas$"), lambda r: self.guests.gift_ideas(r.token(), r.json())),
            ("POST", re.compile(r"^/api/me/secret$"), lambda r: self.guests.secret(r.token(), r.json())),
            ("POST", re.compile(r"^/api/me/progress$"), lambda r: self.guests.progress(r.token(), r.json())),
            ("GET", re.compile(r"^/api/host$"), lambda r: self.host.view(r.token())),
            ("PUT", re.compile(r"^/api/host/event$"), lambda r: self.host.update(r.token(), r.json())),
            ("PUT", re.compile(r"^/api/host/code$"), lambda r: self.host.set_code(r.token(), r.json())),
            ("POST", re.compile(r"^/api/host/people/([0-9a-f]{12})/(approve|reject|remove)$"),
             lambda r, pid, action: self.host.act(r.token(), pid, action)),
            ("POST", re.compile(r"^/api/host/blocks$"), lambda r: self.host.blocks(r.token(), r.json(), add=True)),
            ("POST", re.compile(r"^/api/host/blocks/delete$"),
             lambda r: self.host.blocks(r.token(), r.json(), add=False)),
            ("POST", re.compile(r"^/api/host/(close|reopen|draw|redraw)$"),
             lambda r, action: self.host.control(r.token(), action)),
            ("GET", re.compile(r"^/api/host/pairs$"), lambda r: self.host.pairs(r.token())),
            ("POST", re.compile(r"^/api/host/collaborators$"),
             lambda r: self.host.add_collaborator(r.token(), r.json())),
            ("POST", re.compile(r"^/api/host/collaborators/([0-9a-f]{12})/delete$"),
             lambda r, cid: self.host.remove_collaborator(r.token(), cid)),
            ("POST", re.compile(r"^/api/host/plus-ones/([0-9a-f]{12})/ideas$"),
             lambda r, pid: self.host.plus_one_ideas(r.token(), pid, r.json())),
            ("PUT", re.compile(r"^/api/host/guest-list$"), lambda r: self.host.guest_list(r.token(), r.json())),
            ("POST", re.compile(r"^/api/host/people/([0-9a-f]{12})/new-link$"),
             lambda r, pid: self.host.new_link(r.token(), pid, r.json())),
            ("POST", re.compile(r"^/api/host/reports$"),
             lambda r: self.reports.report(*self.host.who(r.token()), r.json())),
        ]

    def __call__(self, event: Dict[str, Any]) -> Dict[str, Any]:
        request = Request(event)
        started = time.perf_counter()
        route, status, error = "other", 500, "server"  # an unknown path is logged as "other", never as typed
        try:
            self._check_origin(request)
            for method, pattern, fn in self.routes:
                match = pattern.match(request.path)
                if match and method == request.method:
                    route = f"{method} {route_label(request.path, match)}"
                    out = respond(200, fn(request, *match.groups()))
                    status, error = 200, ""
                    return out
            if any(p.match(request.path) for _, p, _ in self.routes):
                raise ApiError(405, "method", "That method isn't allowed here.")
            raise ApiError(404, "not_found", "Nothing here.")
        except ApiError as err:
            status, error = err.status, err.code
            if err.status >= 500:
                log.warning("api error %s %s %s", request.method, request.route_name(), err.code)
            return respond(err.status, {"error": err.code, "message": err.message})
        except Exception:  # never leak internals; the log has the stack (no bodies, no tokens)
            log.exception("unhandled %s %s", request.method, request.route_name())
            return respond(500, {"error": "server", "message": "Something went wrong on our side. Try again."})
        finally:
            metrics.request(route, status, error, started)

    def _check_origin(self, request: "Request") -> None:
        secret = self.settings.origin_secret
        if secret and not hmac.compare_digest(request.headers.get("x-origin-verify", ""), secret):
            raise ApiError(403, "forbidden", "Use the site's own address.")


def route_label(path: str, match: "re.Match[str]") -> str:
    """The route with its ids and slugs blanked ("/api/host/people/{id}/approve"), safe to log and group by."""
    out, end = [], 0
    for i in range(1, (match.lastindex or 0) + 1):
        start, stop = match.span(i)
        if stop - start >= 10:  # slugs (10) and ids (12); actions like "approve" are kept
            out.append(path[end:start] + "{id}")
            end = stop
    return "".join(out) + path[end:]


class Request:
    def __init__(self, event: Dict[str, Any]):
        http = event.get("requestContext", {}).get("http", {})
        self.method = http.get("method", "GET").upper()
        self.path = event.get("rawPath", "/")
        self.headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
        self.ip = self._ip(http)
        self._body = event.get("body") or ""
        self._base64 = bool(event.get("isBase64Encoded"))

    def _ip(self, http: Dict[str, Any]) -> str:
        viewer = self.headers.get("cloudfront-viewer-address", "")  # "203.0.113.9:443" or "[2001:db8::1]:443"
        if viewer:
            return viewer.rsplit(":", 1)[0].strip("[]")
        return http.get("sourceIp", "unknown")

    def route_name(self) -> str:
        """The path with ids blanked out, safe to log."""
        return re.sub(r"/[0-9a-z]{10,}", "/{id}", self.path)

    def json(self) -> Any:
        raw = self._body
        if self._base64:
            raw = base64.b64decode(raw).decode("utf-8", "replace")
        if len(raw) > MAX_BODY:
            raise ApiError(413, "too_big", "That's too much text.")
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except ValueError:
            raise ApiError(400, "bad_json", "The request wasn't valid JSON.") from None

    def token(self) -> str:
        # A custom header: CloudFront forwards it to the API (it won't forward Authorization
        # with caching off). "Authorization: Bearer" also works for local tools.
        link = self.headers.get("x-santa-link", "").strip()
        auth = self.headers.get("authorization", "")
        return link or (auth[7:].strip() if auth.lower().startswith("bearer ") else "")


_app: Optional[App] = None


def _get_app() -> App:
    global _app
    if _app is None:
        _app = App(Settings.from_env())
    return _app


def handle(event: Dict[str, Any], context: Any = None) -> Dict[str, Any]:
    return _get_app()(event)


def sweep(event: Any = None, context: Any = None) -> Dict[str, int]:
    done = _get_app().events.sweep()
    log.info("sweep %s", done)
    if any(done.values()):
        metrics.event("sweep", **done)
    return done
