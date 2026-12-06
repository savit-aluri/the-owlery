"""Finding a co-host page from another browser: the co-host's name and their own 6-digit code give a new co-host
link, with the host code's limits: an hour's pause after 5 wrong in a row, switched off after 20 until they pick
a new code, 20 tries an hour per address (shared with the host code), and an email to the owner."""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, List, Tuple

import pytest

from conftest import Client, event_body, new_token, token_hash
from app.handler import App

TOPIC = "arn:aws:sns:us-east-1:123456789012:owner"


class FakeSns:
    def __init__(self) -> None:
        self.sent: List[Dict[str, Any]] = []

    def publish(self, **kwargs: Any) -> None:
        self.sent.append(kwargs)


@pytest.fixture
def sns() -> FakeSns:
    return FakeSns()


@pytest.fixture
def client(aws, settings, clock, sns) -> Client:
    return Client(App(replace(settings, request_topic_arn=TOPIC), resource=aws["resource"], kms=aws["kms"], sns=sns,
                      clock=clock))


def party_with_cohost(client: Client, code: str = "731904", name: str = "Priya") -> Tuple[str, str, str]:
    host = new_token()
    slug = client.ok("POST", "/api/events", {"inviteCode": "jingle-bells", "hostTokenHash": token_hash(host),
                                             "event": event_body(), "hostCode": "482913"})["slug"]
    collab = new_token()
    client.ok("POST", "/api/host/collaborators", {"tokenHash": token_hash(collab), "name": name}, token=host)
    if code:
        client.ok("PUT", "/api/host/code", {"code": code}, token=collab)
    return host, slug, collab


def find(client: Client, slug: str, name: str, code: str, ip: str = "203.0.113.9") -> Dict[str, Any]:
    token = new_token()
    out = client.call("POST", f"/api/events/{slug}/find-cohost",
                      {"name": name, "code": code, "tokenHash": token_hash(token)}, ip=ip)
    out["token"] = token
    return out


def test_a_co_hosts_name_and_code_bring_back_their_page_and_the_old_link_stops(client, sns):
    host, slug, old = party_with_cohost(client)
    found = find(client, slug, "  priya ", "731904")  # the name is read loosely
    assert found["status"] == 200 and found["body"]["name"] == "Priya"
    view = client.ok("GET", "/api/host", token=found["token"])
    assert view["role"] == "collab" and view["hasCode"] is True
    assert client.call("GET", "/api/host", token=old)["status"] == 401
    assert client.ok("GET", "/api/host", token=host)["role"] == "host"  # the host is untouched
    assert len(sns.sent) == 1 and "co-host" in sns.sent[0]["Message"]
    assert "731904" not in str(sns.sent) and found["token"] not in str(sns.sent)


def test_a_wrong_name_a_wrong_code_and_no_code_get_the_same_answer(client):
    _, slug, _ = party_with_cohost(client)
    _, slug2, _ = party_with_cohost(client, code="")
    answers = [find(client, slug, "Priya", "000000"), find(client, slug, "Nobody", "731904"),
               find(client, slug2, "Priya", "731904")]
    assert {a["status"] for a in answers} == {403} and len({str(a["body"]) for a in answers}) == 1
    assert answers[0]["body"]["error"] == "no_match"


def test_codes_dont_cross_between_host_and_co_host(client):
    _, slug, _ = party_with_cohost(client)
    assert find(client, slug, "Priya", "482913")["status"] == 403  # the host's code isn't Priya's
    token = new_token()
    as_host = client.call("POST", f"/api/events/{slug}/find-host", {"code": "731904", "tokenHash": token_hash(token)})
    assert as_host["status"] == 403  # and Priya's code isn't the host's


def test_five_wrong_codes_pause_it_for_an_hour(client, clock):
    _, slug, _ = party_with_cohost(client)
    for guess in ["000000", "111111", "222222", "333333", "444444"]:
        assert find(client, slug, "Priya", guess)["status"] == 403
    paused = find(client, slug, "Priya", "731904")
    assert paused["status"] == 429 and paused["body"]["error"] == "locked" and "minutes" in paused["body"]["message"]
    clock.now += 3601
    assert find(client, slug, "Priya", "731904")["status"] == 200


def test_twenty_wrong_codes_switch_it_off_until_a_new_code(client, clock, sns):
    _, slug, collab = party_with_cohost(client)
    for i in range(20):
        find(client, slug, "Priya", f"{i:06d}", ip=f"198.51.100.{i}")
        clock.now += 3601
    off = find(client, slug, "Priya", "731904")
    assert off["status"] == 429 and "switched off" in off["body"]["message"]
    assert any("switched off" in s["Message"] for s in sns.sent)
    client.ok("PUT", "/api/host/code", {"code": "620185"}, token=collab)  # they still had their link
    assert find(client, slug, "Priya", "620185")["status"] == 200


def test_a_removed_co_host_cant_come_back_this_way(client):
    host, slug, _ = party_with_cohost(client)
    cid = client.ok("GET", "/api/host", token=host)["collaborators"][0]["cid"]
    client.ok("POST", f"/api/host/collaborators/{cid}/delete", token=host)
    assert find(client, slug, "Priya", "731904")["status"] == 403


def test_a_retry_after_a_blip_gets_the_same_answer(client):
    _, slug, _ = party_with_cohost(client)
    token = new_token()
    body = {"name": "Priya", "code": "731904", "tokenHash": token_hash(token)}
    first = client.call("POST", f"/api/events/{slug}/find-cohost", body)
    again = client.call("POST", f"/api/events/{slug}/find-cohost", body)
    assert first["status"] == again["status"] == 200 and again["body"].get("replayed")
    assert client.ok("GET", "/api/host", token=token)["role"] == "collab"


def test_co_host_codes_are_six_digits_and_kept_scrambled(client, aws):
    _, _, collab = party_with_cohost(client)
    for bad in ["12345", "1234567", "12a456", 123456]:
        assert client.call("PUT", "/api/host/code", {"code": bad}, token=collab)["status"] == 400, bad
    items = aws["resource"].Table("santa-test").scan()["Items"]
    assert not any(v == "731904" for item in items for v in item.values())
    assert [len(i["findHash"]) for i in items if i["sk"].startswith("COLLAB#")] == [64]


def test_tries_per_address_are_shared_with_the_host_code(client):
    _, slug, _ = party_with_cohost(client)
    for _ in range(20):
        client.call("POST", "/api/events/zzzzzzzzzz/find-host", {"code": "000000", "tokenHash": token_hash(new_token())},
                    ip="192.0.2.77")
    assert find(client, slug, "Priya", "731904", ip="192.0.2.77")["status"] == 429
    assert find(client, slug, "Priya", "731904", ip="192.0.2.78")["status"] == 200
