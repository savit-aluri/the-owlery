"""The host's guest list, the guest limit (the host picks it, 25 unless they do), the elves' draw time,
"Somewhere else", and new links."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any, Dict, List, Optional

import pytest
from botocore.exceptions import ClientError

from app.handler import App
from conftest import Client, Party, event_body, new_token, profile, token_hash

CLOSE = "2026-12-09T23:59:00-05:00"
DRAW = "2026-12-10T12:00:00-05:00"


def at(moment: str) -> float:
    return datetime.fromisoformat(moment).timestamp()


def send(party: Party, name: str, family: Optional[list] = None, **extra: Any) -> Dict[str, Any]:
    token = new_token()
    body = {"tokenHash": token_hash(token), "name": name, "how": "Work", "family": family or [],
            "profile": profile(), "aiConsent": False, **extra}
    out = party.c.call("POST", f"/api/events/{party.slug}/join", body)
    if out["status"] == 200:
        party.guests[out["body"].get("name", name)] = token
        party.guests[name] = token
    return out


def set_list(party: Party, names: List[str], token: str = "") -> Dict[str, Any]:
    version = party.view()["guestList"]["version"]
    return party.c.call("PUT", "/api/host/guest-list", {"version": version, "names": names}, token=token or party.host)


def public(party: Party) -> Dict[str, Any]:
    return party.c.ok("GET", f"/api/events/{party.slug}")


@pytest.fixture
def small(aws, settings, clock) -> Client:
    """A site whose parties hold 3 guests."""
    return Client(App(replace(settings, max_guests=3), resource=aws["resource"], kms=aws["kms"], clock=clock))


# ---------- "Somewhere else" ----------
def test_somewhere_else_can_say_where(client):
    party = Party(client)
    send(party, "Ann", how="Somewhere else", howElse="Book club")
    send(party, "Ben", how="Work", howElse="ignored unless Somewhere else")
    send(party, "Cat")
    hows = {p["name"]: p["how"] for p in party.view()["people"]}
    assert hows == {"Ann": "Book club", "Ben": "Work", "Cat": "Work"}
    party.approve_all()
    party.c.ok("POST", "/api/host/draw", token=party.host)
    santa = next(n for n in ["Ben", "Cat"] if party.me(n)["giving"][0]["giftee"]["name"] == "Ann")
    assert party.me(santa)["giving"][0]["giftee"]["how"] == "Book club"
    assert party.me("Ann")["me"]["how"] == "Book club"


# ---------- the cap ----------
def test_a_party_holds_up_to_the_cap_of_guests_and_plus_ones_dont_count(small):
    party = Party(small)
    send(party, "Ann", family=[{"name": "Raj", "rel": "Partner", "likes": ""}])
    send(party, "Ben")
    send(party, "Cat")
    out = send(party, "Dee")
    assert out["status"] == 409 and out["body"]["error"] == "full" and "room for 3 guests" in out["body"]["message"]
    view = party.view()
    assert view["event"]["guestCount"] == 3 and view["event"]["maxGuests"] == 3


def test_turning_away_or_removing_a_guest_frees_a_place(small):
    party = Party(small)
    for n in ["Ann", "Ben", "Cat"]:
        send(party, n)
    party.c.ok("POST", f"/api/host/people/{party.pid('Ann')}/reject", token=party.host)
    assert send(party, "Dee")["status"] == 200
    party.c.ok("POST", f"/api/host/people/{party.pid('Ben')}/remove", token=party.host)
    assert send(party, "Eve")["status"] == 200
    assert send(party, "Fay")["body"]["error"] == "full"
    assert party.view()["event"]["guestCount"] == 3


def test_removing_a_plus_one_keeps_the_guest_count(small):
    party = Party(small)
    send(party, "Ann", family=[{"name": "Raj", "rel": "Partner", "likes": ""}])
    send(party, "Ben")
    party.c.ok("POST", f"/api/host/people/{party.pid('Raj')}/remove", token=party.host)
    assert party.view()["event"]["guestCount"] == 2


def test_removing_after_the_draw_frees_a_place_too(small):
    party = Party(small)
    for n in ["Ann", "Ben", "Cat"]:
        send(party, n)
    party.approve_all()
    party.c.ok("POST", "/api/host/draw", token=party.host)
    out = party.c.ok("POST", f"/api/host/people/{party.pid('Ann')}/remove", token=party.host)
    assert out["outcome"] == "undone"  # 2 left can't be drawn
    assert out["event"]["guestCount"] == 2


def details(party: Party, token: str = "", **event: Any) -> Dict[str, Any]:
    version = party.view()["event"]["detailsVersion"]
    return party.c.call("PUT", "/api/host/event", {"version": version, "event": event}, token=token or party.host)


def test_the_host_picks_how_many_guests_and_plus_ones_still_dont_count(client):
    party = Party(client, maxGuests=4)
    send(party, "Ann", family=[{"name": "Raj", "rel": "Partner", "likes": ""}])
    for n in ["Ben", "Cat", "Dee"]:
        assert send(party, n)["status"] == 200
    out = send(party, "Eve")
    assert out["status"] == 409 and out["body"]["error"] == "full" and "room for 4 guests" in out["body"]["message"]
    assert party.view()["event"]["maxGuests"] == 4


def test_the_limit_is_a_whole_number_from_3_to_50(client):
    for bad in [2, 51, 25.5, "30", True, -1]:
        out = client.call("POST", "/api/events", {"inviteCode": "jingle-bells", "hostTokenHash": token_hash(new_token()),
                                                   "event": event_body(maxGuests=bad)})
        assert out["status"] == 400 and "from 3 to 50" in out["body"]["message"], bad
    assert Party(client, maxGuests=3).view()["event"]["maxGuests"] == 3
    assert Party(client, maxGuests=50).view()["event"]["maxGuests"] == 50
    assert Party(client).view()["event"]["maxGuests"] == 25  # left out: the site's default


def test_parties_made_before_hosts_picked_keep_the_default(small, aws):
    party = Party(small)
    table = aws["resource"].Table("santa-test")
    meta = next(i for i in table.scan()["Items"] if i["sk"] == "META" and i.get("slug") == party.slug)
    table.update_item(Key={"pk": meta["pk"], "sk": "META"}, UpdateExpression="REMOVE maxGuests")
    for n in ["Ann", "Ben", "Cat"]:
        assert send(party, n)["status"] == 200
    assert "room for 3 guests" in send(party, "Dee")["body"]["message"]
    assert party.view()["event"]["maxGuests"] == 3
    assert details(party, notes="Bring a snack")["status"] == 200  # an old page saving details sends no limit
    assert party.view()["event"]["maxGuests"] == 3


def test_the_host_or_a_co_host_can_change_the_limit_but_not_below_who_signed_up(client):
    party = Party(client, maxGuests=3)
    for n in ["Ann", "Ben", "Cat"]:
        send(party, n)
    assert send(party, "Dee")["body"]["error"] == "full"
    assert details(party, maxGuests=5)["status"] == 200
    assert send(party, "Dee")["status"] == 200
    low = details(party, maxGuests=3)
    assert low["status"] == 409 and low["body"]["error"] == "too_small"
    assert low["body"]["message"] == "4 guests have signed up already, so pick 4 or more."
    assert details(party, maxGuests=4)["status"] == 200
    assert send(party, "Eve")["body"]["error"] == "full"
    party.c.ok("POST", f"/api/host/people/{party.pid('Ann')}/reject", token=party.host)
    assert details(party, maxGuests=3)["status"] == 200  # turning someone away makes room to lower it
    collab = new_token()
    party.c.ok("POST", "/api/host/collaborators", {"tokenHash": token_hash(collab), "name": "Priya"}, token=party.host)
    assert details(party, token=collab, maxGuests=6)["status"] == 200
    assert party.view()["event"]["maxGuests"] == 6


def test_the_limit_and_the_guest_list_keep_in_step(client):
    party = Party(client, maxGuests=5)
    assert set_list(party, ["Alex", "Bea", "Cy", "Dot", "Ed"])["status"] == 200
    out = set_list(party, ["Alex", "Bea", "Cy", "Dot", "Ed", "Flo"])
    assert out["status"] == 400 and "room for 5 guests" in out["body"]["message"]
    low = details(party, maxGuests=4)
    assert low["status"] == 409 and "guest list has 5 names" in low["body"]["message"]
    assert details(party, maxGuests=6)["status"] == 200
    assert set_list(party, ["Alex", "Bea", "Cy", "Dot", "Ed", "Flo"])["status"] == 200


def test_one_address_can_send_60_letters_an_hour(client, clock):
    party = Party(client, maxGuests=3)
    def letter(i: int, ip: str) -> int:
        body = {"tokenHash": token_hash(new_token()), "name": f"Guest {i}", "how": "Work", "family": [],
                "profile": profile(), "aiConsent": False}
        return party.c.call("POST", f"/api/events/{party.slug}/join", body, ip=ip)["status"]
    codes = [letter(i, "198.51.100.7") for i in range(60)]
    assert codes.count(200) == 3 and codes.count(409) == 57  # an office on one network: all 60 get an answer
    assert letter(60, "198.51.100.7") == 429
    assert letter(61, "198.51.100.8") == 409  # another address still gets through (to a full party)
    clock.now += 3601
    assert letter(62, "198.51.100.7") == 409


# ---------- the guest list ----------
def test_with_a_list_only_listed_names_join_and_they_are_in_at_once(client):
    party = Party(client)
    assert set_list(party, ["Alex", "Bea", "Cy"])["status"] == 200
    assert public(party)["event"]["listOnly"] is True
    assert public(party)["guestList"] == ["Alex", "Bea", "Cy"]

    out = send(party, "alex", family=[{"name": "Pat", "rel": "Mom", "likes": "Gardening"}])
    assert out["status"] == 200 and out["body"]["status"] == "APPROVED"
    people = {p["name"]: p["status"] for p in party.view()["people"]}
    assert people == {"Alex": "APPROVED", "Pat": "APPROVED"}  # spelled as the host wrote it; the +1 is in too

    assert public(party)["guestList"] == ["Bea", "Cy"]  # taken names drop off the list
    out = send(party, "Zed")
    assert out["status"] == 403 and out["body"]["error"] == "not_on_list"
    assert send(party, "Alex")["body"]["error"] == "name_taken"
    assert [n for n in party.view()["guestList"]["names"] if n["joined"]] == [{"name": "Alex", "joined": True}]


def test_the_host_can_prune_the_list_and_an_empty_list_opens_the_link(client):
    party = Party(client)
    set_list(party, ["Alex", "Bea"])
    send(party, "Alex")
    set_list(party, ["Alex"])  # Bea pruned
    assert send(party, "Bea")["body"]["error"] == "not_on_list"
    set_list(party, [])
    assert public(party)["event"]["listOnly"] is False and "guestList" not in public(party)
    out = send(party, "Bea")
    assert out["status"] == 200 and out["body"]["status"] == "PENDING"  # open again: the host lets her in
    assert {p["name"] for p in party.view()["people"]} == {"Alex", "Bea"}  # pruning didn't remove Alex


def test_a_list_edit_at_the_same_moment_as_a_join_wins(client, monkeypatch):
    party = Party(client)
    set_list(party, ["Alex", "Cy"])
    stale = client.app.events.by_slug(party.slug)
    set_list(party, ["Alex"])  # Cy is taken off while Cy's letter is on its way
    monkeypatch.setattr(client.app.events, "by_slug", lambda slug: stale)
    out = send(party, "Cy")
    assert out["status"] == 409 and out["body"]["error"] == "list_changed"
    assert all(p["name"] != "Cy" for p in party.view()["people"])


def test_list_rules(client, small):
    party = Party(client)
    assert set_list(party, ["Alex", "alex"])["status"] == 400
    assert set_list(party, ["Alex", ""])["status"] == 400
    version = party.view()["guestList"]["version"]
    party.c.ok("PUT", "/api/host/guest-list", {"version": version, "names": ["Alex"]}, token=party.host)
    stale = party.c.call("PUT", "/api/host/guest-list", {"version": version, "names": ["Bea"]}, token=party.host)
    assert stale["status"] == 409 and stale["body"]["error"] == "stale"
    collab = new_token()
    party.c.ok("POST", "/api/host/collaborators", {"tokenHash": token_hash(collab), "name": "Priya"}, token=party.host)
    assert set_list(party, ["Bea"], token=collab)["status"] == 200  # co-hosts keep the list too
    assert [n["name"] for n in party.c.ok("GET", "/api/host", token=collab)["guestList"]["names"]] == ["Bea"]
    tiny = Party(small)
    assert set_list(tiny, ["A1", "B2", "C3", "D4"])["status"] == 400  # more names than places


# ---------- the elves' draw time ----------
def test_draw_time_must_sit_between_close_and_the_party(client):
    party = Party(client)
    view = party.view()
    edit = lambda draw_at: party.c.call("PUT", "/api/host/event", {  # noqa: E731
        "version": party.view()["event"]["detailsVersion"], "event": {"drawAt": draw_at}}, token=party.host)
    assert edit("2026-12-08T12:00:00-05:00")["status"] == 400  # before sign-ups close
    assert edit("2026-12-26T12:00:00-05:00")["status"] == 400  # after the party
    assert edit(DRAW)["status"] == 200
    assert party.view()["event"]["drawAt"] == "2026-12-10T17:00:00Z"
    assert edit("")["status"] == 200 and party.view()["event"]["drawAt"] == ""
    assert view["event"]["drawAt"] == ""


def test_the_elves_draw_by_themselves_at_the_draw_time(client, clock):
    party = Party(client, drawAt=DRAW)
    for n in ["Ann", "Ben", "Cat"]:
        send(party, n)
    party.approve_all()
    clock.now = at("2026-12-10T00:10:00-05:00")  # sign-ups have closed; not yet the draw time
    assert client.app.events.sweep() == {"closed": 1, "drawn": 0, "deleted": 0}
    assert party.view()["draw"]["status"] == "LOCKED"
    clock.now = at("2026-12-10T12:10:00-05:00")
    assert client.app.events.sweep() == {"closed": 0, "drawn": 1, "deleted": 0}
    view = party.view()
    assert view["draw"]["status"] == "DRAWN" and view["draw"]["drawnCount"] == 3
    assert client.app.events.sweep() == {"closed": 0, "drawn": 0, "deleted": 0}  # nothing more till deletion


def test_a_draw_that_cant_work_is_tried_once_and_the_host_is_told(client, clock):
    party = Party(client, drawAt=DRAW)
    send(party, "Ann")
    send(party, "Ben")
    party.approve_all()
    clock.now = at("2026-12-10T12:10:00-05:00")
    assert client.app.events.sweep() == {"closed": 1, "drawn": 0, "deleted": 0}
    draw = party.view()["draw"]
    assert draw["status"] == "LOCKED" and draw["autoDrawTried"] and "3" in draw["autoDrawError"]
    assert client.app.events.sweep() == {"closed": 0, "drawn": 0, "deleted": 0}  # not retried
    send_late = party.c.ok("PUT", "/api/host/event", {"version": party.view()["event"]["detailsVersion"],
                                                      "event": {"drawAt": "2026-12-11T12:00:00-05:00"}},
                           token=party.host)
    assert not send_late["draw"]["autoDrawTried"]  # a new time gets a new try


def test_a_draw_by_hand_before_the_draw_time_is_left_alone(client, clock):
    party = Party(client, drawAt=DRAW)
    for n in ["Ann", "Ben", "Cat"]:
        send(party, n)
    party.approve_all()
    party.c.ok("POST", "/api/host/draw", token=party.host)
    pairs = party.c.ok("GET", "/api/host/pairs", token=party.host)["pairs"]
    clock.now = at("2026-12-10T12:10:00-05:00")
    assert client.app.events.sweep() == {"closed": 0, "drawn": 0, "deleted": 0}
    assert party.c.ok("GET", "/api/host/pairs", token=party.host)["pairs"] == pairs  # no redraw


# ---------- a new private link ----------
def test_the_host_or_a_co_host_can_give_a_guest_a_new_link(client):
    party = Party(client)
    send(party, "Ann")
    old = party.guests["Ann"]
    fresh = new_token()
    path = f"/api/host/people/{party.pid('Ann')}/new-link"
    party.c.ok("POST", path, {"tokenHash": token_hash(fresh)}, token=party.host)
    party.c.ok("POST", path, {"tokenHash": token_hash(fresh)}, token=party.host)  # a retry is fine
    assert party.c.call("GET", "/api/me", token=old)["status"] == 401
    assert party.c.ok("GET", "/api/me", token=fresh)["me"]["name"] == "Ann"
    ann = next(p for p in party.view()["people"] if p["name"] == "Ann")
    assert ann["newLink"]["by"] == "Sam"  # the host page shows who made it
    # a co-host can make one too, on their honor: the host page shows their name
    collab = new_token()
    party.c.ok("POST", "/api/host/collaborators", {"tokenHash": token_hash(collab), "name": "Priya"}, token=party.host)
    third = new_token()
    out = party.c.ok("POST", path, {"tokenHash": token_hash(third)}, token=collab)
    assert next(p for p in out["people"] if p["name"] == "Ann")["newLink"]["by"] == "Priya"
    assert party.c.call("GET", "/api/me", token=fresh)["status"] == 401
    assert party.c.ok("GET", "/api/me", token=third)["me"]["name"] == "Ann"


# ---------- writes that lose a race for an item ----------
def conflict(*reasons: str) -> ClientError:
    return ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "Transaction cancelled"},
                        "CancellationReasons": [{"Code": r} for r in reasons]}, "TransactWriteItems")


def clash(client, monkeypatch, times: int) -> List[float]:
    """Make the next `times` transactions lose a race; returns the pauses taken between tries."""
    db = client.app.guests.db
    real, left, pauses = db.client.transact_write_items, [times], []

    def send(**kwargs: Any) -> Any:
        if left[0] > 0:
            left[0] -= 1
            raise conflict("TransactionConflict", "None", "None")
        return real(**kwargs)

    monkeypatch.setattr(db.client, "transact_write_items", send)
    monkeypatch.setattr(db, "sleep", pauses.append)
    return pauses


def test_a_letter_that_loses_a_race_is_sent_again(client, monkeypatch):
    party = Party(client)
    pauses = clash(client, monkeypatch, times=2)
    assert send(party, "Ann")["status"] == 200
    assert len(pauses) == 2 and all(0 < p < 0.1 for p in pauses)  # two short random pauses, then through
    assert [p["name"] for p in party.view()["people"]] == ["Ann"]


def test_a_write_that_keeps_losing_says_busy_and_changes_nothing(client, monkeypatch):
    party = Party(client)
    clash(client, monkeypatch, times=99)
    out = send(party, "Ann")
    assert out["status"] == 503 and out["body"]["error"] == "busy"
    monkeypatch.undo()
    assert party.view()["people"] == [] and party.view()["event"]["guestCount"] == 0


def test_only_a_pure_race_is_retried():
    from app.db import lost_race
    assert lost_race(conflict("TransactionConflict", "None"))
    assert not lost_race(conflict("TransactionConflict", "ConditionalCheckFailed"))  # a real "no" wins
    assert not lost_race(conflict("None", "ConditionalCheckFailed"))
    assert lost_race(ClientError({"Error": {"Code": "TransactionConflictException"}}, "UpdateItem"))
    assert not lost_race(ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem"))
