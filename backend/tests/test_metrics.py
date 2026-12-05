"""Metric lines: one per API request and per business event, with nothing personal in them."""
from __future__ import annotations

import json
from typing import Any, Dict, List

from conftest import Party, new_token, profile, token_hash


def lines(capsys) -> List[Dict[str, Any]]:
    out = capsys.readouterr().out
    return [json.loads(line) for line in out.splitlines() if line.startswith('{"t":')]


def test_requests_are_logged_by_route_without_ids_names_or_links(client, capsys):
    party = Party(client)
    guest = new_token()
    client.ok("POST", f"/api/events/{party.slug}/join",
              {"tokenHash": token_hash(guest), "name": "Alexandra Quill", "profile": profile()})
    client.ok("POST", "/api/host/collaborators", {"tokenHash": token_hash(new_token()), "name": "Priya"},
              token=party.host)
    pid = party.pid("Alexandra Quill")
    client.ok("POST", f"/api/host/people/{pid}/approve", token=party.host)
    assert client.call("GET", "/api/no/such/page/secret-ish")["status"] == 404
    assert client.call("GET", "/api/me", token="not-a-real-link-but-long-enough-to-check")["status"] == 401
    out = lines(capsys)
    reqs = [(x["route"], x["status"]) for x in out if x["t"] == "req"]
    assert ("POST /api/events", 200) in reqs
    assert ("POST /api/events/{id}/join", 200) in reqs
    assert ("POST /api/host/collaborators", 200) in reqs  # a long word isn't mistaken for an id
    assert ("POST /api/host/people/{id}/approve", 200) in reqs
    assert ("other", 404) in reqs and ("GET /api/me", 401) in reqs
    assert all(isinstance(x["ms"], int) for x in out if x["t"] == "req")
    text = json.dumps(out)
    for private in (party.slug, party.host, guest, pid, "Alexandra", "Priya", "secret-ish", "jingle-bells"):
        assert private not in text, private


def test_business_events_follow_the_party(client, capsys):
    party = Party(client)
    for name in ["Ann", "Ben", "Cat"]:
        party.join(name, family=[{"name": "Raj", "rel": "Partner", "likes": "Tea"}] if name == "Ann" else None)
    party.approve_all()
    client.ok("POST", "/api/host/draw", token=party.host)
    client.ok("PUT", "/api/host/event", {"version": party.view()["event"]["detailsVersion"],
                                          "event": {"notes": "Dinner at 7"}}, token=party.host)
    client.ok("POST", "/api/me/progress", {"step": "seal", "done": True}, token=party.guests["Ann"])
    client.ok("POST", "/api/me/progress", {"step": "seal", "done": True}, token=party.guests["Ann"])  # a repeat
    client.ok("POST", "/api/invite-requests", {"name": "Dana", "email": "dana@example.com"})
    events = [x for x in lines(capsys) if x["t"] == "biz"]
    names = [x["e"] for x in events]
    assert names.count("party_hosted") == 1 and names.count("letter_sent") == 3
    assert {"e": "letter_sent", "plusOnes": 1, "status": "PENDING", "t": "biz"} in events
    assert names.count("guest") == 3 and all(x["by"] == "host" for x in events if x["e"] == "guest")
    assert {"t": "biz", "e": "drawn", "redraw": False, "guests": 3} in events and "host_draw" in names
    assert {"t": "biz", "e": "details_edited", "by": "host", "fields": ["notes"]} in events
    assert names.count("step") == 1  # the repeat changed nothing, so it isn't counted
    assert "code_requested" in names
    assert "dana@example.com" not in json.dumps(events) and "Raj" not in json.dumps(events)
