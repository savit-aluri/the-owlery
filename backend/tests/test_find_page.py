"""Finding your page from another browser: your name and a 4-digit code give you a new private link."""
from __future__ import annotations

from typing import Any, Dict

from conftest import Party, new_token, profile, token_hash


def letter(name: str, code: str = "") -> Dict[str, Any]:
    token = new_token()
    body = {"tokenHash": token_hash(token), "name": name, "how": "Work", "family": [], "profile": profile(),
            "aiConsent": False, **({"findCode": code} if code else {})}
    return {"token": token, "body": body}


def send(party: Party, name: str, code: str = "") -> str:
    out = letter(name, code)
    party.c.ok("POST", f"/api/events/{party.slug}/join", out["body"])
    party.guests[name] = out["token"]
    return out["token"]


def find(party: Party, name: str, code: str, ip: str = "203.0.113.9") -> Dict[str, Any]:
    token = new_token()
    out = party.c.call("POST", f"/api/events/{party.slug}/find",
                       {"name": name, "code": code, "tokenHash": token_hash(token)}, ip=ip)
    out["token"] = token
    return out


def test_your_name_and_code_bring_you_back_and_the_old_link_stops(client):
    party = Party(client)
    old = send(party, "Priya Shah", "4821")
    assert party.me("Priya Shah")["me"]["hasCode"] is True
    found = find(party, "  priya SHAH ", "4821")  # the name is read loosely, as when it was checked for clashes
    assert found["status"] == 200 and found["body"]["name"] == "Priya Shah"
    assert client.ok("GET", "/api/me", token=found["token"])["me"]["name"] == "Priya Shah"
    assert client.call("GET", "/api/me", token=old)["status"] == 401


def test_a_wrong_name_and_a_wrong_code_get_the_same_answer(client):
    party = Party(client)
    send(party, "Priya", "4821")
    wrong_code, no_one = find(party, "Priya", "1111"), find(party, "Nobody", "4821")
    assert wrong_code["status"] == no_one["status"] == 403
    assert wrong_code["body"] == no_one["body"] and wrong_code["body"]["error"] == "no_match"


def test_after_five_wrong_codes_only_the_host_or_the_guest_can_unlock_it(client):
    party = Party(client)
    send(party, "Priya", "4821")
    for guess in ["0000", "1111", "2222", "3333", "4444"]:
        assert find(party, "Priya", guess, ip="198.51.100.1")["status"] == 403
    locked = find(party, "Priya", "4821", ip="198.51.100.2")
    assert locked["status"] == 429 and locked["body"]["error"] == "locked"
    # the guest's own link still works, and picking a code again unlocks it
    client.ok("PUT", "/api/me/code", {"code": "7305"}, token=party.guests["Priya"])
    assert find(party, "Priya", "7305")["status"] == 200


def test_old_letters_have_no_code_until_the_guest_picks_one(client):
    party = Party(client)
    token = send(party, "Sam")  # a page from before codes sends none: still accepted
    assert party.me("Sam")["me"]["hasCode"] is False
    assert find(party, "Sam", "1234")["status"] == 403
    client.ok("PUT", "/api/me/code", {"code": "1234"}, token=token)
    assert find(party, "Sam", "1234")["status"] == 200


def test_codes_are_four_digits_and_kept_scrambled(client, aws):
    party = Party(client)
    for bad in ["12a4", "123", "12345", 1234]:
        out = client.call("POST", f"/api/events/{party.slug}/join", letter("Bad", bad)["body"])
        assert out["status"] == 400, bad
    send(party, "Priya", "4821")
    items = aws["resource"].Table("santa-test").scan()["Items"]
    assert not any(v == "4821" for item in items for v in item.values())
    hashes = [item["findHash"] for item in items if "findHash" in item]
    assert len(hashes) == 1 and len(hashes[0]) == 64


def test_removed_or_turned_away_guests_cant_come_back_this_way(client):
    party = Party(client)
    send(party, "Priya", "4821")
    client.ok("POST", f"/api/host/people/{party.pid('Priya')}/reject", token=party.host)
    assert find(party, "Priya", "4821")["status"] == 403


def test_a_retry_after_a_blip_gives_the_same_answer(client):
    party = Party(client)
    send(party, "Priya", "4821")
    token = new_token()
    body = {"name": "Priya", "code": "4821", "tokenHash": token_hash(token)}
    first = client.call("POST", f"/api/events/{party.slug}/find", body)
    again = client.call("POST", f"/api/events/{party.slug}/find", body)
    assert first["status"] == again["status"] == 200 and again["body"].get("replayed")
    assert client.ok("GET", "/api/me", token=token)["me"]["name"] == "Priya"


def test_each_address_gets_twenty_tries_an_hour(client):
    party = Party(client)
    send(party, "Priya", "4821")
    for _ in range(20):
        find(party, "Nobody", "0000", ip="192.0.2.77")
    assert find(party, "Priya", "4821", ip="192.0.2.77")["status"] == 429
    assert find(party, "Priya", "4821", ip="192.0.2.78")["status"] == 200
