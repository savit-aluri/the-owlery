"""Finding the host page from another browser: the host's 6-digit code gives a new host link. Wrong codes cost
more than a guest's: an hour's pause after 5 in a row, and switched off after 20 until the host picks a new code."""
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


def host_party(client: Client, code: str = "482913") -> Tuple[str, str]:
    host = new_token()
    out = client.ok("POST", "/api/events", {"inviteCode": "jingle-bells", "hostTokenHash": token_hash(host),
                                            "event": event_body(), **({"hostCode": code} if code else {})})
    return host, out["slug"]


def find(client: Client, slug: str, code: str, ip: str = "203.0.113.9") -> Dict[str, Any]:
    token = new_token()
    out = client.call("POST", f"/api/events/{slug}/find-host", {"code": code, "tokenHash": token_hash(token)}, ip=ip)
    out["token"] = token
    return out


def test_the_host_code_brings_back_the_host_page_and_the_old_link_stops(client, sns):
    host, slug = host_party(client)
    assert client.ok("GET", "/api/host", token=host)["hasCode"] is True
    found = find(client, slug, "482913")
    assert found["status"] == 200 and found["body"]["title"] == "Friends Christmas 2026"
    assert client.ok("GET", "/api/host", token=found["token"])["role"] == "host"
    assert client.call("GET", "/api/host", token=host)["status"] == 401
    # the owner hears about it, without the code or any link
    assert len(sns.sent) == 1 and "Friends Christmas 2026" in sns.sent[0]["Message"]
    assert "482913" not in str(sns.sent) and found["token"] not in str(sns.sent)


def test_a_wrong_code_and_a_party_without_one_get_the_same_answer(client):
    _, slug = host_party(client)
    _, bare = host_party(client, code="")
    wrong, none = find(client, slug, "111111"), find(client, bare, "482913")
    assert wrong["status"] == none["status"] == 403 and wrong["body"] == none["body"]
    assert wrong["body"]["error"] == "no_match"


def test_five_wrong_codes_pause_it_for_an_hour(client, clock):
    _, slug = host_party(client)
    for guess in ["000000", "111111", "222222", "333333", "444444"]:
        assert find(client, slug, guess, ip="198.51.100.1")["status"] == 403
    paused = find(client, slug, "482913", ip="198.51.100.2")
    assert paused["status"] == 429 and paused["body"]["error"] == "locked" and "60 minutes" in paused["body"]["message"]
    clock.now += 3601
    assert find(client, slug, "482913", ip="198.51.100.2")["status"] == 200


def test_twenty_wrong_codes_switch_it_off_until_the_host_picks_a_new_one(client, clock, sns):
    host, slug = host_party(client)
    for i in range(20):
        if i and i % 5 == 0:
            clock.now += 3601
        assert find(client, slug, f"{i:06d}", ip=f"198.51.100.{i}")["status"] == 403
    clock.now += 3601
    off = find(client, slug, "482913")
    assert off["status"] == 429 and "switched off" in off["body"]["message"]
    assert any("switched off" in m["Subject"] for m in sns.sent)
    client.ok("PUT", "/api/host/code", {"code": "731905"}, token=host)
    assert find(client, slug, "482913")["status"] == 403
    assert find(client, slug, "731905")["status"] == 200


def test_older_parties_pick_a_code_on_the_host_page(client):
    host, slug = host_party(client, code="")
    assert client.ok("GET", "/api/host", token=host)["hasCode"] is False
    client.ok("PUT", "/api/host/code", {"code": "905113"}, token=host)
    assert client.ok("GET", "/api/host", token=host)["hasCode"] is True
    assert find(client, slug, "905113")["status"] == 200


def test_a_co_host_picks_their_own_code_and_never_touches_the_host_code(client):
    host, slug = host_party(client)
    collab = new_token()
    client.ok("POST", "/api/host/collaborators", {"tokenHash": token_hash(collab), "name": "Priya"}, token=host)
    assert client.ok("GET", "/api/host", token=collab)["hasCode"] is False  # their own code, not the host's
    client.ok("PUT", "/api/host/code", {"code": "123456"}, token=collab)
    assert client.ok("GET", "/api/host", token=collab)["hasCode"] is True
    assert find(client, slug, "123456")["status"] == 403  # not a host code
    assert find(client, slug, "482913")["status"] == 200  # the host's code still works


def test_host_codes_are_six_digits_and_kept_scrambled(client, aws):
    for bad in ["12345", "1234567", "12a456", 123456]:
        out = client.call("POST", "/api/events", {"inviteCode": "jingle-bells", "hostTokenHash": token_hash(new_token()),
                                                  "event": event_body(), "hostCode": bad})
        assert out["status"] == 400, bad
    host, _ = host_party(client)
    assert client.call("PUT", "/api/host/code", {"code": "1234"}, token=host)["status"] == 400
    items = aws["resource"].Table("santa-test").scan()["Items"]
    assert not any(v == "482913" for item in items for v in item.values())
    assert [len(i["hostFindHash"]) for i in items if "hostFindHash" in i] == [64]


def test_a_retry_after_a_blip_gets_the_same_answer(client):
    _, slug = host_party(client)
    token = new_token()
    body = {"code": "482913", "tokenHash": token_hash(token)}
    first = client.call("POST", f"/api/events/{slug}/find-host", body)
    again = client.call("POST", f"/api/events/{slug}/find-host", body)
    assert first["status"] == again["status"] == 200 and again["body"].get("replayed")
    assert client.ok("GET", "/api/host", token=token)["role"] == "host"


def test_each_address_gets_twenty_tries_an_hour(client):
    _, slug = host_party(client)
    for _ in range(20):
        find(client, "zzzzzzzzzz", "000000", ip="192.0.2.77")
    assert find(client, slug, "482913", ip="192.0.2.77")["status"] == 429
    assert find(client, slug, "482913", ip="192.0.2.78")["status"] == 200
