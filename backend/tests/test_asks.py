"""The "ask for an invite code" page: requests are emailed to the owner once, and limited."""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, List

import pytest
from botocore.exceptions import ClientError

from app.handler import App
from conftest import Client

TOPIC = "arn:aws:sns:us-east-1:123456789012:requests"


class FakeSns:
    def __init__(self) -> None:
        self.sent: List[Dict[str, Any]] = []
        self.fail = 0

    def publish(self, **kwargs: Any) -> None:
        if self.fail:
            self.fail -= 1
            raise ClientError({"Error": {"Code": "InternalError", "Message": "down"}}, "Publish")
        self.sent.append(kwargs)


@pytest.fixture
def sns() -> FakeSns:
    return FakeSns()


@pytest.fixture
def asker(aws, settings, clock, sns) -> Client:
    return Client(App(replace(settings, request_topic_arn=TOPIC), resource=aws["resource"], kms=aws["kms"],
                      sns=sns, clock=clock))


def ask(client: Client, email: str, ip: str = "203.0.113.9", **extra: Any) -> Dict[str, Any]:
    return client.call("POST", "/api/invite-requests",
                       {"name": "Priya", "email": email, "note": "Office swap, about 15 people", **extra}, ip=ip)


def stored(aws) -> List[Dict[str, Any]]:
    items = aws["resource"].Table("santa-test").scan()["Items"]
    return [i for i in items if i["pk"].startswith("ASK#")]


def test_a_request_is_emailed_to_the_owner_once(asker, sns, aws):
    out = ask(asker, "priya@example.com")
    assert out["status"] == 200 and not out["body"].get("again")
    assert len(sns.sent) == 1 and sns.sent[0]["TopicArn"] == TOPIC
    text = sns.sent[0]["Message"]
    assert "Priya" in text and "priya@example.com" in text and "about 15 people" in text
    again = ask(asker, "  PRIYA@example.com ")  # the same person, typed differently
    assert again["status"] == 200 and again["body"]["again"]
    assert len(sns.sent) == 1 and len(stored(aws)) == 1
    assert int(stored(aws)[0]["ttl"]) > 0  # deleted by itself after 30 days


def test_bad_requests_and_bots_send_nothing(asker, sns, aws):
    assert ask(asker, "not-an-email")["status"] == 400
    assert asker.call("POST", "/api/invite-requests", {"email": "a@example.com"})["status"] == 400  # no name
    assert asker.call("POST", "/api/invite-requests", {"name": "A", "email": "a@example.com", "x": 1})["status"] == 400
    bot = ask(asker, "bot@example.com", website="https://spam.example")
    assert bot["status"] == 200  # a bot can't tell it was ignored
    assert sns.sent == [] and stored(aws) == []


def test_requests_are_limited_per_place_and_per_day(asker, sns, aws):
    for i in range(3):
        assert ask(asker, f"p{i}@example.com")["status"] == 200
    out = ask(asker, "p3@example.com")
    assert out["status"] == 429 and out["body"]["message"] == "Too many requests from here. Try again in 7 minutes."
    for i in range(37):  # 40 a day across the site
        assert ask(asker, f"q{i}@example.com", ip=f"198.51.100.{i}")["status"] == 200
    out = ask(asker, "late@example.com", ip="192.0.2.1")
    assert out["status"] == 429 and "a lot of requests today" in out["body"]["message"]
    assert len(sns.sent) == 40 and len(stored(aws)) == 40  # the refused one isn't kept, so it can ask tomorrow


def test_a_request_that_couldnt_be_emailed_can_be_sent_again(asker, sns, aws):
    sns.fail = 1
    out = ask(asker, "priya@example.com")
    assert out["status"] == 503 and out["body"]["error"] == "not_sent"
    assert stored(aws) == []
    again = ask(asker, "priya@example.com")
    assert again["status"] == 200 and not again["body"].get("again") and len(sns.sent) == 1


def test_without_a_topic_requests_are_kept_and_logged(client, aws):
    out = client.call("POST", "/api/invite-requests", {"name": "Priya", "email": "priya@example.com"})
    assert out["status"] == 200 and len(stored(aws)) == 1
