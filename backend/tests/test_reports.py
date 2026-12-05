"""Problem reports: hosts and co-hosts only, sorted by Claude (faked here), bugs queued without the report's words."""
from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, Dict, List

import pytest

from app.handler import App
from conftest import Client, Party, new_token, token_hash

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
def app(aws, settings, clock, sns) -> App:
    return App(replace(settings, request_topic_arn=TOPIC), resource=aws["resource"], kms=aws["kms"], sns=sns, clock=clock)


@pytest.fixture
def client(app) -> Client:  # overrides the shared one: this App emails through the fake SNS
    return Client(app)


def items(aws, prefix: str) -> List[Dict[str, Any]]:
    return [i for i in aws["resource"].Table("santa-test").scan()["Items"] if i["pk"].startswith(prefix)]


def cohost(client: Client, party: Party) -> str:
    link = new_token()
    client.ok("POST", "/api/host/collaborators", {"tokenHash": token_hash(link), "name": "Priya"}, token=party.host)
    return link


CTX = {"page": "host", "ua": "Mozilla/5.0 (iPhone)", "tz": "Asia/Kolkata", "errors": ["TypeError: x is undefined"]}


def test_a_question_gets_an_answer_and_nothing_is_queued(client, sns, aws):
    party = Party(client)
    out = client.ok("POST", "/api/host/reports", {"text": "Where do I change the party description?", "context": CTX},
                    token=party.host)
    assert out["kind"] == "how_to" and out["reply"] and not out["queued"]
    assert len(items(aws, "REPORT#")) == 1 and items(aws, "AUTOFIX") == []
    assert len(sns.sent) == 1 and "how to" in sns.sent[0]["Subject"]
    assert "Where do I change the party description?" in sns.sent[0]["Message"]


def test_a_cohost_bug_is_queued_without_the_reporters_words(client, sns, aws):
    party = Party(client)
    text = "Broken: Priya Raman can't save the time for 12 Holly Lane"
    out = client.ok("POST", "/api/host/reports", {"text": text, "context": CTX}, token=cohost(client, party))
    assert out["kind"] == "bug" and out["queued"]
    [queued] = items(aws, "AUTOFIX")
    assert queued["status"] == "QUEUED" and queued["brief"]
    assert "Priya" not in json.dumps(queued, default=str) and "Holly" not in json.dumps(queued, default=str)
    [stored] = items(aws, "REPORT#")
    assert stored["role"] == "collab" and stored["text"] == text and stored["kind"] == "bug"
    assert stored["context"]["errors"] == ["TypeError: x is undefined"]
    assert "Queued for the auto-fixer" in sns.sent[0]["Message"] and text in sns.sent[0]["Message"]


def test_only_hosts_and_cohosts_can_report(client):
    party = Party(client)
    guest = party.join("Ann")
    assert client.call("POST", "/api/host/reports", {"text": "bug"}, token=guest)["status"] == 401
    assert client.call("POST", "/api/host/reports", {"text": "bug"})["status"] == 401


def test_reports_are_checked_and_limited(client, aws):
    party = Party(client)
    report = lambda body: client.call("POST", "/api/host/reports", body, token=party.host)  # noqa: E731
    assert report({"text": ""})["status"] == 400
    assert report({"text": "x" * 1501})["status"] == 400
    assert report({"text": "hi", "evil": 1})["status"] == 400
    assert report({"text": "hi", "context": "nope"})["status"] == 400
    out = report({"text": "hi", "context": {"errors": [f"e{i}" for i in range(9)] + [7], "ua": "u" * 900, "x": "y"}})
    assert out["status"] == 200
    ctx = items(aws, "REPORT#")[0]["context"]
    assert ctx["errors"] == ["e0", "e1", "e2", "e3", "e4"] and len(ctx["ua"]) == 300 and "x" not in ctx
    for _ in range(4):
        assert report({"text": "hi"})["status"] == 200
    out = report({"text": "hi"})
    assert out["status"] == 429 and "a lot of reports for one party" in out["body"]["message"]


def test_when_triage_fails_the_owner_still_hears_and_nothing_is_queued(app, client, sns, aws):
    def down(text: str, facts: Dict[str, Any]) -> Dict[str, str]:
        raise RuntimeError("Claude is down")

    app.reports.triage = down
    party = Party(client)
    out = client.ok("POST", "/api/host/reports", {"text": "The draw button is broken"}, token=party.host)
    assert out["kind"] == "unsorted" and not out["queued"] and "site's owner" in out["reply"]
    assert items(aws, "AUTOFIX") == [] and len(items(aws, "REPORT#")) == 1
    assert "couldn't sort it" in sns.sent[0]["Message"]
    usage = items(aws, "USAGE#")
    assert not usage or int(usage[0]["calls"]) == 0  # a failed call doesn't use up the AI cap


def test_a_triage_that_asks_for_more_than_a_fix_is_not_queued(app, client, aws):
    app.reports.triage = lambda text, facts: {"kind": "feature", "title": "Export", "reply": "Noted.",
                                              "fix_brief": "Add an endpoint that returns every party's guests."}
    party = Party(client)
    out = client.ok("POST", "/api/host/reports", {"text": "bug: please add a way to download everyone's data"},
                    token=party.host)
    assert out["kind"] == "feature" and not out["queued"] and items(aws, "AUTOFIX") == []
    assert items(aws, "REPORT#")[0]["fixBrief"] == ""


def test_blank_and_non_text_errors_are_skipped_before_keeping_five():
    from app.reports import validate_report
    errors = ["", "  ", 7, None, "\n", "TypeError: x is undefined"] + [f"e{i}" for i in range(6)]
    ctx = validate_report({"text": "hi", "context": {"errors": errors}})["context"]
    assert ctx["errors"] == ["TypeError: x is undefined", "e0", "e1", "e2", "e3"]
    long_one = validate_report({"text": "hi", "context": {"errors": ["", "y" * 400]}})["context"]["errors"]
    assert long_one == ["y" * 300]
