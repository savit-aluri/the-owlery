"""The questions guests answer, and validation for everything clients send.

This module is the single source of truth for the questions: the pages fetch it
through GET /api/events/{slug} and render from it.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Tuple

from .errors import bad

PAIRS = [["Tea", "Coffee"], ["Mountains", "Beach"], ["Night in", "Night out"],
         ["Sweet", "Savoury"], ["A good book", "A good series"], ["Early bird", "Night owl"]]
SLIDERS = [["Homebody", "Adventurer"], ["Practical", "Sentimental"], ["Minimalist", "Collector"]]
SHOPS = [
    {"n": "The sweet shop", "d": "Treats, fizzy things, the pick and mix", "a": "#c2416b"},
    {"n": "The bookshop", "d": "Books, journals, a quiet corner", "a": "#2f5d8a"},
    {"n": "The sports shop", "d": "Kit, gear, anything active", "a": "#9a3b1e"},
    {"n": "The vintage market", "d": "Old, handmade, one of a kind", "a": "#4a3424"},
    {"n": "The garden centre", "d": "Plants, pets, living things", "a": "#3f6b3a"},
    {"n": "The games shop", "d": "Board games, puzzles, gadgets", "a": "#d0661e"},
]
HOW = ["Friend", "School", "Work", "Family", "A friend of a friend", "Somewhere else"]
HOW_ELSE = "Somewhere else"  # picking it opens a box to say where
AVOID = ["Nuts", "Dairy", "Gluten", "Alcohol", "Chocolate", "Strong scents",
         "Ornaments and clutter", "More mugs"]
RELATIONS = ["Partner", "Friend", "Mom", "Dad", "Sibling", "Other family"]  # a +1 comes along; never drawn
CURRENCIES = ["USD", "EUR", "GBP", "INR", "CAD", "AUD"]
PROMPTS = [
    {"id": "loved", "label": "Something you've loved lately", "max": 120, "long": False,
     "ph": "A song, a show, a book, a café down the road…"},
    {"id": "sun", "label": "Describe a perfect slow Sunday", "max": 400, "long": True,
     "ph": "Late breakfast, a long walk, a film I've seen ten times…"},
    {"id": "learn", "label": "Something you keep meaning to learn or try", "max": 400, "long": True,
     "ph": "Pottery, sourdough, the guitar hiding in my cupboard…"},
    {"id": "day", "label": "A small thing that always makes your day", "max": 400, "long": True,
     "ph": "Fresh bread, a good playlist, a handwritten note…"},
]
MAX_FAMILY = 3
FEWEST_GUESTS = 3  # a host picks how many guests their party holds (+1s don't count): the draw needs 3
MOST_GUESTS = 50  # and at most this many; with up to 3 +1s each, a party stays within MAX_PEOPLE (200)

TOKEN_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
ID_RE = re.compile(r"^[0-9a-f]{12}$")
SLUG_RE = re.compile(r"^[a-z2-9]{10}$")
TZ_RE = re.compile(r"^[A-Za-z0-9_+\-/]{1,64}$")
_INVISIBLE = re.compile("[\u0000-\u0008\u000b-\u001f\u007f-\u009f​-‏‪-‮⁦-⁩]")


def schema_json() -> Dict[str, Any]:
    return {"pairs": PAIRS, "sliders": SLIDERS, "shops": SHOPS, "how": HOW, "avoid": AVOID,
            "relations": RELATIONS, "prompts": PROMPTS, "currencies": CURRENCIES,
            "maxFamily": MAX_FAMILY}


def clean(value: Any, field: str, max_len: int, *, required: bool = False,
          multiline: bool = False) -> str:
    """Normalise text: NFKC, strip invisible/control characters, collapse spaces, cap length."""
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise bad(f"{field} must be text.")
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", value))
    if multiline:
        lines = [" ".join(line.split()) for line in text.splitlines()]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    else:
        text = " ".join(text.split())
    if required and not text:
        raise bad(f"{field} is required.")
    if len(text) > max_len:
        raise bad(f"{field} is too long (at most {max_len} characters).")
    return text


def choice(value: Any, options: List[str], field: str, *, allow_empty: bool = False) -> str:
    if allow_empty and value in ("", None):
        return ""
    if not isinstance(value, str) or value not in options:
        raise bad(f"{field} has an unexpected value.")
    return value


def flag(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise bad(f"{field} must be true or false.")
    return value


def invite_code(value: Any) -> str:
    """An invite code as stored (lower case, xxxx-xxxx-xxxx), forgiving how people type it: any case,
    spaces, or missing or odd dashes. Other shapes (like a test code) are kept as typed. "" if hopeless."""
    if not isinstance(value, str):
        return ""
    code = value.strip().lower()
    bare = re.sub(r"[^a-z0-9]", "", code)
    if len(bare) == 12:
        return f"{bare[:4]}-{bare[4:8]}-{bare[8:]}"
    return code if 4 <= len(code) <= 40 else ""


def token_hash(value: Any) -> str:
    if not isinstance(value, str) or not TOKEN_HASH_RE.match(value):
        raise bad("The private link is malformed.", "bad_token")
    return value


def person_id(value: Any) -> str:
    if not isinstance(value, str) or not ID_RE.match(value):
        raise bad("Unknown person.", "bad_person")
    return value


def utc_time(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        raise bad(f"{field} must be a date and time.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise bad(f"{field} must be a date and time.") from None
    if parsed.tzinfo is None:
        raise bad(f"{field} needs a time zone.")
    return parsed.astimezone(timezone.utc).replace(microsecond=0)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def money(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise bad("Budget must be a number.")
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except Exception:
        raise bad("Budget must be a number.") from None
    if not Decimal("1") <= amount <= Decimal("10000"):
        raise bad("Budget must be between 1 and 10,000.")
    return amount.normalize() if amount == amount.to_integral() else amount


EVENT_FIELDS = {"title", "hostName", "where", "notes", "partyAt", "closeAt", "drawAt", "tz",
                "budget", "currency", "allowFamily", "prize", "maxGuests"}


def guest_limit(value: Any, default: int) -> int:
    """How many guests the party holds. Left out (pages from before the host picked it): the site's default."""
    if value in (None, ""):
        return default
    if (isinstance(value, bool) or not isinstance(value, (int, float, Decimal)) or value != int(value)
            or not FEWEST_GUESTS <= value <= MOST_GUESTS):
        raise bad(f"Most guests: pick a number from {FEWEST_GUESTS} to {MOST_GUESTS}.")
    return int(value)


def validate_event(raw: Any, now: datetime, *, require_future_close: bool,
                   require_future_draw: bool = True, default_guests: int = 25) -> Dict[str, Any]:
    """Validate the whole set of party details (create, or current details merged with an edit).
    drawAt is optional: when set, the elves draw by themselves then (after sign-ups close).
    maxGuests is optional too: without it the party holds default_guests."""
    if not isinstance(raw, dict):
        raise bad("Party details must be an object.")
    unknown = set(raw) - EVENT_FIELDS
    if unknown:
        raise bad("Unknown fields: " + ", ".join(sorted(unknown)))
    party_at = utc_time(raw.get("partyAt"), "When")
    close_at = utc_time(raw.get("closeAt"), "Sign-ups close")
    tz = raw.get("tz") or "UTC"
    if not isinstance(tz, str) or not TZ_RE.match(tz):
        raise bad("Time zone is invalid.")
    if close_at >= party_at:
        raise bad("Sign-ups must close before the party.")
    if require_future_close and close_at <= now:
        raise bad("Sign-ups must close in the future.")
    if party_at > now + timedelta(days=366):
        raise bad("The party must be within a year.")
    draw_at = utc_time(raw["drawAt"], "The elves draw") if raw.get("drawAt") else None
    if draw_at and not close_at <= draw_at < party_at:
        raise bad("The elves draw after sign-ups close and before the party.")
    if draw_at and require_future_draw and draw_at <= now:
        raise bad("Pick a draw time in the future, or draw now from the Draw card.")
    return {
        "title": clean(raw.get("title"), "Party name", 60, required=True),
        "hostName": clean(raw.get("hostName"), "Your name", 40, required=True),
        "where": clean(raw.get("where"), "Where", 120, required=True),
        "notes": clean(raw.get("notes"), "Notes", 300, multiline=True),
        "partyAt": iso(party_at),
        "closeAt": iso(close_at),
        "drawAt": iso(draw_at) if draw_at else "",
        "tz": tz,
        "budget": money(raw.get("budget")),
        "currency": choice(raw.get("currency") or "USD", CURRENCIES, "Currency"),
        "allowFamily": flag(raw.get("allowFamily", True), "Allow family"),
        "prize": clean(raw.get("prize"), "Secret prize", 120),
        "maxGuests": guest_limit(raw.get("maxGuests"), default_guests),
    }


def validate_profile(raw: Any) -> Dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise bad("Answers must be an object.")
    allowed = {"pairs", "sliders", "shop", "avoid", "avoidElse"} | {p["id"] for p in PROMPTS}
    unknown = set(raw) - allowed
    if unknown:
        raise bad("Unknown fields: " + ", ".join(sorted(unknown)))
    pairs_in = raw.get("pairs") or []
    sliders_in = raw.get("sliders") or []
    avoid_in = raw.get("avoid") or []
    if not isinstance(pairs_in, list) or len(pairs_in) > len(PAIRS):
        raise bad("This-or-that answers are malformed.")
    if not isinstance(sliders_in, list) or len(sliders_in) > len(SLIDERS):
        raise bad("Slider answers are malformed.")
    if not isinstance(avoid_in, list) or len(avoid_in) > len(AVOID):
        raise bad("The avoid list is malformed.")
    pairs = [choice(pairs_in[i] if i < len(pairs_in) else "", opts, f"Question {i + 1}", allow_empty=True)
             for i, opts in enumerate(PAIRS)]
    sliders = []
    for i in range(len(SLIDERS)):
        val = sliders_in[i] if i < len(sliders_in) else 50
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not 0 <= val <= 100:
            raise bad("Sliders go from 0 to 100.")
        sliders.append(int(round(val)))
    profile: Dict[str, Any] = {
        "pairs": pairs,
        "sliders": sliders,
        "shop": choice(raw.get("shop") or "", [s["n"] for s in SHOPS], "Shop", allow_empty=True),
        "avoid": sorted({choice(a, AVOID, "Avoid") for a in avoid_in}, key=AVOID.index),
        "avoidElse": clean(raw.get("avoidElse"), "Anything else to avoid", 120),
    }
    for p in PROMPTS:
        profile[p["id"]] = clean(raw.get(p["id"]), p["label"], p["max"], multiline=p["long"])
    return profile


def validate_family(raw: Any, allowed: bool) -> List[Dict[str, str]]:
    if raw in (None, []):
        return []
    if not allowed:
        raise bad("This party isn't taking family members.")
    if not isinstance(raw, list) or len(raw) > MAX_FAMILY:
        raise bad(f"You can bring up to {MAX_FAMILY} family members.")
    family = []
    for i, member in enumerate(raw):
        if not isinstance(member, dict) or set(member) - {"name", "rel", "likes"}:
            raise bad("Family details are malformed.")
        family.append({
            "name": clean(member.get("name"), f"Family member {i + 1}'s name", 40, required=True),
            "rel": choice(member.get("rel") or "", RELATIONS, "Relationship", allow_empty=True),
            "likes": clean(member.get("likes"), "What they like", 160),
        })
    return family


# ---------- the sock game ----------
# Each guest in the draw can earn one sock per step. Socks are worked out from what is stored
# (never counted up), so a retry, a double click or a second tab can't add one twice.
STEPS = ["letter", "answers", "seal", "found", "wrapped"]
PROGRESS_STEPS = ["seal", "found", "wrapped"]  # the ones a guest ticks; the first two come from their letter


def profile_complete(profile: Dict[str, Any]) -> bool:
    """Every this-or-that picked, a shop chosen, every prompt answered (sliders always have a value)."""
    pairs = profile.get("pairs") or []
    return (len(pairs) == len(PAIRS) and all(pairs) and bool(profile.get("shop"))
            and all(profile.get(p["id"]) for p in PROMPTS))


def validate_progress(raw: Any) -> Tuple[str, bool]:
    if not isinstance(raw, dict) or set(raw) - {"step", "done"}:
        raise bad("Unexpected request.")
    return choice(raw.get("step"), PROGRESS_STEPS, "Step"), flag(raw.get("done", True), "done")


def validate_collaborator(raw: Any) -> Tuple[str, str]:
    if not isinstance(raw, dict) or set(raw) - {"tokenHash", "name"}:
        raise bad("Unexpected request.")
    return token_hash(raw.get("tokenHash")), clean(raw.get("name"), "Their name", 40, required=True)


def validate_how(how: Any, how_else: Any) -> Tuple[str, str]:
    """How a guest knows the host, and, for "Somewhere else", where (typed)."""
    picked = choice(how or "", HOW, "How you know the host", allow_empty=True)
    where = clean(how_else, "Where you know the host from", 40) if picked == HOW_ELSE else ""
    return picked, where


def validate_guest_list(raw: Any, max_names: int) -> List[str]:
    """The host's guest list. With names on it, only those people can join; empty means anyone
    with the guest link can ask and the host lets them in."""
    if not isinstance(raw, dict) or set(raw) - {"version", "names"}:
        raise bad("Unexpected request.")
    names_in = raw.get("names") or []
    if not isinstance(names_in, list):
        raise bad("Names must be a list.")
    if len(names_in) > max_names:
        raise bad(f"A party has room for {max_names} guests, so the list holds up to {max_names} names.")
    names: List[str] = []
    seen = set()
    for value in names_in:
        name = clean(value, "Each name", 40, required=True)
        if name.casefold() in seen:
            raise bad(f"{name} is on the list twice. Add a last initial to tell them apart.")
        seen.add(name.casefold())
        names.append(name)
    return names
