"""+1s, collaborators, the host's view of the pairs, and the sock game (every +1 sock counted once)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from conftest import Party, new_token, profile, token_hash

FULL = profile(pairs=["Tea", "Beach", "Night in", "Sweet", "A good book", "Night owl"])
GUEST_ONLY = {"blocks", "secretFinders", "plusOnes", "collaborators"}


def join(party: Party, name: str, prof: Optional[Dict[str, Any]] = None, family: Optional[list] = None,
         consent: bool = True) -> str:
    token = new_token()
    party.c.ok("POST", f"/api/events/{party.slug}/join",
               {"tokenHash": token_hash(token), "name": name, "how": "Work", "family": family or [],
                "profile": prof or FULL, "aiConsent": consent})
    party.guests[name] = token
    return token


def drawn_party(client, names=("A", "B", "C", "D")) -> Party:
    party = Party(client)
    for n in names:
        join(party, n)
    party.approve_all()
    party.c.ok("POST", "/api/host/draw", token=party.host)
    return party


def tick(party: Party, name: str, step: str, done: bool = True) -> Dict[str, Any]:
    return party.c.call("POST", "/api/me/progress", {"step": step, "done": done}, token=party.guests[name])


def socks(party: Party, name: str) -> int:
    return party.me(name)["progress"]["mine"]["socks"]


def add_collab(party: Party, name: str = "Priya") -> str:
    token = new_token()
    party.c.ok("POST", "/api/host/collaborators", {"tokenHash": token_hash(token), "name": name}, token=party.host)
    return token


# ---------- +1s ----------
def test_plus_ones_can_be_partners_and_friends_and_stay_out_of_the_draw(client):
    party = Party(client)
    join(party, "Ann", family=[{"name": "Raj", "rel": "Partner", "likes": "Climbing"},
                               {"name": "Kim", "rel": "Friend", "likes": "Board games"}])
    for n in ["Ben", "Cat"]:
        join(party, n)
    party.approve_all()
    out = party.c.ok("POST", "/api/host/draw", token=party.host)
    assert out["draw"]["drawnCount"] == 3
    givers = [g["giverName"] for n in ["Ann", "Ben", "Cat"] for g in party.me(n)["giving"]]
    gets = [g["giftee"]["name"] for n in ["Ann", "Ben", "Cat"] for g in party.me(n)["giving"]]
    assert sorted(givers) == sorted(gets) == ["Ann", "Ben", "Cat"]
    assert {(x["name"], x["rel"]) for x in party.view()["plusOnes"]} == {("Raj", "Partner"), ("Kim", "Friend")}


def test_only_guests_can_be_kept_apart(client):
    party = Party(client)
    join(party, "Ann", family=[{"name": "Raj", "rel": "Partner", "likes": ""}])
    join(party, "Ben")
    out = party.c.call("POST", "/api/host/blocks", {"a": party.pid("Raj"), "b": party.pid("Ben")}, token=party.host)
    assert out["status"] == 400 and "Only guests" in out["body"]["message"]


def test_removing_a_plus_one_after_the_draw_changes_no_pairs(client):
    party = Party(client)
    join(party, "Ann", family=[{"name": "Raj", "rel": "Partner", "likes": ""}])
    for n in ["Ben", "Cat"]:
        join(party, n)
    party.approve_all()
    party.c.ok("POST", "/api/host/draw", token=party.host)
    before = party.c.ok("GET", "/api/host/pairs", token=party.host)["pairs"]
    out = party.c.ok("POST", f"/api/host/people/{party.pid('Raj')}/remove", token=party.host)
    assert out["outcome"] == "removed" and out["draw"]["status"] == "DRAWN"
    assert party.c.ok("GET", "/api/host/pairs", token=party.host)["pairs"] == before


def test_host_gift_ideas_for_a_plus_one(client):
    party = Party(client)
    join(party, "Ann", family=[{"name": "Raj", "rel": "Partner", "likes": "Climbing"}])
    join(party, "Ben", family=[{"name": "Lou", "rel": "Dad", "likes": "Crosswords"}], consent=False)
    raj, lou = party.pid("Raj"), party.pid("Lou")
    first = party.c.ok("POST", f"/api/host/plus-ones/{raj}/ideas", {}, token=party.host)
    assert len(first["ideas"]) == 5
    assert next(x for x in party.view()["plusOnes"] if x["pid"] == raj)["ideas"]["ideas"]  # cached on the page
    no = party.c.call("POST", f"/api/host/plus-ones/{lou}/ideas", {}, token=party.host)
    assert no["status"] == 403 and no["body"]["error"] == "no_consent"
    not_plus = party.c.call("POST", f"/api/host/plus-ones/{party.pid('Ann')}/ideas", {}, token=party.host)
    assert not_plus["status"] == 404


def test_the_ai_brief_has_no_names():
    from app.ideas import describe
    brief = describe({"kind": "family", "name": "Raj", "rel": "Partner", "likes": "Climbing"}, "30 USD")
    assert "Raj" not in brief and "partner" in brief and "Climbing" in brief


# ---------- who has whom ----------
def test_host_can_see_the_pairs_and_guests_only_their_own(client):
    party = drawn_party(client)
    pairs = party.c.ok("GET", "/api/host/pairs", token=party.host)["pairs"]
    assert sorted(p["giver"] for p in pairs) == ["A", "B", "C", "D"]
    for row in pairs:
        assert party.me(row["giver"])["giving"][0]["giftee"]["name"] == row["giftee"]
    assert "pairs" not in party.view()  # the normal host page doesn't unseal anything
    guest = party.c.call("GET", "/api/host/pairs", token=party.guests["A"])
    assert guest["status"] == 401


def test_pairs_need_a_draw(client):
    party = Party(client)
    out = party.c.call("GET", "/api/host/pairs", token=party.host)
    assert out["status"] == 409 and out["body"]["error"] == "not_drawn"


# ---------- collaborators ----------
def test_collaborator_can_let_people_in_and_nothing_more(client):
    party = Party(client)
    join(party, "Ann", family=[{"name": "Raj", "rel": "Partner", "likes": "Climbing"}])
    for n in ["Ben", "Cat", "Dan"]:
        join(party, n)
    collab = add_collab(party)
    view = party.c.ok("GET", "/api/host", token=collab)
    assert view["role"] == "collab" and not GUEST_ONLY & set(view)
    assert "prize" not in view["event"] and "likes" not in str(view["people"])
    party.c.ok("POST", f"/api/host/people/{party.pid('Ann')}/approve", token=collab)
    party.c.ok("POST", f"/api/host/people/{party.pid('Dan')}/reject", token=collab)
    for n in ["Ben", "Cat"]:
        party.c.ok("POST", f"/api/host/people/{party.pid(n)}/approve", token=collab)
    ann, ben = party.pid("Ann"), party.pid("Ben")
    forbidden = [
        ("POST", f"/api/host/people/{ben}/remove", None), ("POST", "/api/host/blocks", {"a": ann, "b": ben}),
        ("POST", "/api/host/blocks/delete", {"a": ann, "b": ben}), ("POST", "/api/host/draw", None),
        ("POST", "/api/host/redraw", None), ("POST", "/api/host/close", None), ("POST", "/api/host/reopen", None),
        ("PUT", "/api/host/event", {"version": 1, "event": {"title": "Mine now"}}), ("GET", "/api/host/pairs", None),
        ("POST", "/api/host/collaborators", {"tokenHash": token_hash(new_token()), "name": "Eve"}),
        ("POST", f"/api/host/plus-ones/{party.pid('Raj')}/ideas", {}),
    ]
    for method, path, body in forbidden:
        out = party.c.call(method, path, body, token=collab)
        assert out["status"] == 403 and out["body"]["error"] == "host_only", (path, out)
    assert party.view()["draw"]["status"] == "OPEN"  # nothing slipped through


def test_collaborator_can_change_the_notes_and_dates_and_nothing_else(client):
    party = Party(client)
    collab = add_collab(party)
    view = party.c.ok("GET", "/api/host", token=collab)
    assert view["event"]["detailsVersion"] == 1 and "prize" not in view["event"]
    edit = {"notes": "Ugly jumpers. Dinner at 7:30", "partyAt": "2026-12-23T19:00:00-05:00",
            "closeAt": "2026-12-08T23:59:00-05:00", "drawAt": "2026-12-09T12:00:00-05:00"}
    out = party.c.ok("PUT", "/api/host/event", {"version": 1, "event": edit}, token=collab)
    assert out["role"] == "collab" and "prize" not in out["event"]
    host = party.view()["event"]
    assert host["detailsVersion"] == 2 and host["notes"] == edit["notes"]
    assert (host["partyAt"], host["closeAt"], host["drawAt"]) == (
        "2026-12-24T00:00:00Z", "2026-12-09T04:59:00Z", "2026-12-09T17:00:00Z")
    kept = {k: host[k] for k in ("title", "hostName", "where", "tz", "budget", "currency", "allowFamily", "prize")}
    assert kept["where"] == "Sam's flat" and kept["tz"] == "America/New_York"
    others = {"title": "Mine now", "hostName": "Priya", "where": "My place", "tz": "Asia/Kolkata", "budget": 5,
              "currency": "INR", "allowFamily": False, "prize": "Nothing"}
    for field, value in others.items():  # one host-only field is enough to refuse the whole edit
        out = party.c.call("PUT", "/api/host/event", {"version": 2, "event": {"notes": "Hijack", field: value}},
                           token=collab)
        assert out["status"] == 403 and out["body"]["error"] == "host_only", (field, out)
    stale = party.c.call("PUT", "/api/host/event", {"version": 1, "event": {"notes": "Old tab"}}, token=collab)
    assert stale["status"] == 409
    late_draw = party.c.call("PUT", "/api/host/event", {"version": 2, "event": {"drawAt": "2026-12-26T12:00:00-05:00"}},
                             token=collab)
    assert late_draw["status"] == 400  # the same date rules as the host's
    after = party.view()["event"]
    assert after["detailsVersion"] == 2 and after["notes"] == edit["notes"]
    assert {k: after[k] for k in kept} == kept


def test_collaborators_are_idempotent_capped_and_revocable(client):
    party = Party(client)
    token = new_token()
    body = {"tokenHash": token_hash(token), "name": "Priya"}
    party.c.ok("POST", "/api/host/collaborators", body, token=party.host)
    again = party.c.ok("POST", "/api/host/collaborators", body, token=party.host)  # a retry adds nobody
    assert [c["name"] for c in again["collaborators"]] == ["Priya"]
    for i in range(4):
        add_collab(party, f"Helper {i}")
    over = party.c.call("POST", "/api/host/collaborators", {"tokenHash": token_hash(new_token()), "name": "Six"},
                        token=party.host)
    assert over["status"] == 409 and over["body"]["error"] == "too_many"
    cid = again["collaborators"][0]["cid"]
    after = party.c.ok("POST", f"/api/host/collaborators/{cid}/delete", token=party.host)
    assert "Priya" not in [c["name"] for c in after["collaborators"]]
    assert party.c.call("GET", "/api/host", token=token)["status"] == 401  # their link stops working
    party.c.ok("POST", f"/api/host/collaborators/{cid}/delete", token=party.host)  # twice is fine
    add_collab(party, "Back to five")  # the freed place can be used again


def test_collaborator_link_is_not_a_guest_link(client):
    party = Party(client)
    collab = add_collab(party)
    assert party.c.call("GET", "/api/me", token=collab)["status"] == 401


# ---------- the sock game ----------
def test_sign_up_socks_and_who_counts(client):
    party = Party(client)
    join(party, "Full")
    join(party, "Half", prof=profile())  # one this-or-that left blank
    join(party, "Waits")
    for n in ["Full", "Half"]:
        party.c.ok("POST", f"/api/host/people/{party.pid(n)}/approve", token=party.host)
    assert party.me("Full")["progress"]["mine"]["steps"] == {"letter": True, "answers": True, "seal": False,
                                                            "found": False, "wrapped": False}
    assert socks(party, "Half") == 1 and socks(party, "Waits") == 2  # waiting guests see their own socks
    line = party.view()["progress"]
    assert line["guests"] == 2 and line["socks"] == 3 and line["max"] == 10  # only guests who are in
    guest_view = party.me("Full")["progress"]["party"]
    assert guest_view == line


def test_answering_everything_earns_the_answers_sock(client):
    party = Party(client)
    token = join(party, "Half", prof=profile())
    me = party.me("Half")
    party.c.ok("PUT", "/api/me", {"version": me["me"]["profileVersion"], "profile": FULL}, token=token)
    assert socks(party, "Half") == 2


def test_each_step_earns_exactly_one_sock(client):
    party = drawn_party(client)
    assert socks(party, "A") == 2
    assert tick(party, "A", "found")["body"]["error"] == "seal_first"
    assert tick(party, "A", "seal")["status"] == 200 and socks(party, "A") == 3
    assert tick(party, "A", "seal")["status"] == 200 and socks(party, "A") == 3  # again: no extra sock
    assert tick(party, "A", "wrapped")["body"]["error"] == "found_first"
    for _ in range(3):  # double clicks and retries
        assert tick(party, "A", "found")["status"] == 200
    assert socks(party, "A") == 4
    assert tick(party, "A", "wrapped")["status"] == 200 and socks(party, "A") == 5
    assert tick(party, "A", "found", done=False)["body"]["error"] == "unwrap_first"
    assert tick(party, "A", "seal", done=False)["status"] == 400
    assert tick(party, "A", "wrapped", done=False)["status"] == 200 and socks(party, "A") == 4
    assert tick(party, "A", "found", done=False)["status"] == 200 and socks(party, "A") == 3
    assert party.view()["progress"]["steps"] == {"letter": 4, "answers": 4, "seal": 1, "found": 0, "wrapped": 0}
    a = next(p for p in party.view()["people"] if p["name"] == "A")
    assert a["socks"] == 3


def test_a_stale_tab_does_not_double_count(client, monkeypatch):
    party = drawn_party(client)
    tick(party, "A", "seal")
    guests = party.c.app.guests
    stale = guests._me(party.guests["A"])  # what a slow request read before the next tick landed
    tick(party, "A", "found")
    real = guests._me
    calls = {"n": 0}

    def first_stale(token):
        calls["n"] += 1
        return stale if calls["n"] == 1 else real(token)

    def rev() -> int:
        return int(guests._me(party.guests["A"])[3]["progRev"])

    before = rev()
    monkeypatch.setattr(guests, "_me", first_stale)
    out = tick(party, "A", "found")  # its write loses the race, re-reads, finds it already done
    monkeypatch.undo()
    assert out["status"] == 200 and socks(party, "A") == 4
    assert rev() == before  # the stale write was refused, not applied a second time


def test_progress_rules(client):
    party = Party(client)
    for n in ["A", "B", "C"]:
        join(party, n)
    assert tick(party, "A", "seal")["body"]["error"] == "not_drawn"
    party.approve_all()
    join(party, "Late")
    party.c.ok("POST", "/api/host/draw", token=party.host)
    assert tick(party, "Late", "seal")["status"] == 403  # still waiting
    party.c.ok("POST", f"/api/host/people/{party.pid('Late')}/approve", token=party.host)
    assert tick(party, "Late", "seal")["body"]["error"] == "no_giftee"  # let in after the draw
    bad = party.c.call("POST", "/api/me/progress", {"step": "bought", "done": True}, token=party.guests["A"])
    assert bad["status"] == 400
    extra = party.c.call("POST", "/api/me/progress", {"step": "seal", "socks": 99}, token=party.guests["A"])
    assert extra["status"] == 400


def test_redraw_starts_the_after_draw_socks_again(client):
    party = drawn_party(client)
    for step in ["seal", "found", "wrapped"]:
        tick(party, "A", step)
    assert socks(party, "A") == 5
    party.c.ok("POST", "/api/host/redraw", token=party.host)
    assert socks(party, "A") == 2  # a new giftee: break the new seal
    assert tick(party, "A", "seal")["status"] == 200 and socks(party, "A") == 3


def test_a_splice_resets_only_the_santa_who_got_a_new_giftee(client):
    party = drawn_party(client, names=("A", "B", "C", "D", "E"))
    for n in "ABCDE":
        tick(party, n, "seal")
        tick(party, n, "found")
    pairs = {p["giver"]: p["giftee"] for p in party.c.ok("GET", "/api/host/pairs", token=party.host)["pairs"]}
    santa_of_c = next(g for g, r in pairs.items() if r == "C")
    out = party.c.ok("POST", f"/api/host/people/{party.pid('C')}/remove", token=party.host)
    assert out["outcome"] == "spliced"
    for n in "ABDE":
        assert socks(party, n) == (2 if n == santa_of_c else 4), n
    line = party.view()["progress"]
    assert line["guests"] == 4 and line["socks"] == 4 * 4 - 2  # C's socks left with C


def test_a_full_line_frees_the_elves(client):
    party = drawn_party(client, names=("A", "B", "C"))
    for n in "ABC":
        for step in ["seal", "found", "wrapped"]:
            tick(party, n, step)
    line = party.view()["progress"]
    assert line["socks"] == line["max"] == 15 and line["free"]
    tick(party, "B", "wrapped", done=False)
    assert not party.view()["progress"]["free"]


def test_the_golden_sock_is_personal(client):
    party = drawn_party(client, names=("A", "B", "C"))
    party.c.ok("POST", "/api/me/secret", {"key": "the-unlit-candle"}, token=party.guests["A"])
    assert party.me("A")["progress"]["mine"]["golden"] and not party.me("B")["progress"]["mine"]["golden"]
    assert "golden" not in party.me("B")["progress"]["party"]  # others aren't tipped off
