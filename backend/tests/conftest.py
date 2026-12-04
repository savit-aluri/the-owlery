"""Shared fixtures: a moto-backed table and KMS key, an App, and helpers that act like the pages."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
from typing import Any, Dict, Optional

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import Settings  # noqa: E402
from app.handler import App  # noqa: E402

NOW = 1796000000.0  # 2026-11-30T00:53:20Z


def make_table(resource: Any, name: str) -> None:
    resource.create_table(
        TableName=name, BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("pk", "sk", "gsi1pk", "gsi1sk")],
        GlobalSecondaryIndexes=[{
            "IndexName": "GSI1",
            "KeySchema": [{"AttributeName": "gsi1pk", "KeyType": "HASH"}, {"AttributeName": "gsi1sk", "KeyType": "RANGE"}],
            "Projection": {"ProjectionType": "KEYS_ONLY"}}],
    )


def add_invite(resource: Any, table: str, code: str, uses: int = 3) -> None:
    digest = hashlib.sha256(code.strip().lower().encode()).hexdigest()
    resource.Table(table).put_item(Item={"pk": f"INVITE#{digest}", "sk": "INVITE", "uses": uses})


class Clock:
    def __init__(self, now: float = NOW):
        self.now = now

    def __call__(self) -> float:
        return self.now


class Client:
    """Calls the App the way API Gateway would."""

    def __init__(self, app: App):
        self.app = app

    def call(self, method: str, path: str, body: Any = None, token: str = "", ip: str = "203.0.113.9") -> Dict[str, Any]:
        headers = {"content-type": "application/json", "cloudfront-viewer-address": f"{ip}:443"}
        if token:
            headers["x-santa-link"] = token
        event = {"rawPath": path, "requestContext": {"http": {"method": method, "sourceIp": "10.0.0.1"}},
                 "headers": headers, "body": json.dumps(body) if body is not None else None}
        out = self.app(event)
        return {"status": out["statusCode"], "body": json.loads(out["body"])}

    def ok(self, method: str, path: str, body: Any = None, token: str = "") -> Dict[str, Any]:
        out = self.call(method, path, body, token)
        assert out["status"] == 200, out
        return out["body"]


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def event_body(**over: Any) -> Dict[str, Any]:
    body = {"title": "Friends Christmas 2026", "hostName": "Sam", "where": "Sam's flat",
            "partyAt": "2026-12-24T19:00:00-05:00", "closeAt": "2026-12-09T23:59:00-05:00",
            "tz": "America/New_York", "budget": 30, "currency": "USD", "allowFamily": True,
            "notes": "Bring a snack", "prize": "A box of fancy chocolates"}
    body.update(over)
    return body


def profile(**over: Any) -> Dict[str, Any]:
    out = {"pairs": ["Tea", "Beach", "", "Sweet", "A good book", "Night owl"], "sliders": [30, 70, 50],
           "shop": "The bookshop", "avoid": ["Nuts"], "avoidElse": "", "loved": "Jazz records",
           "sun": "Pancakes and a long walk", "learn": "Pottery", "day": "Fresh bread"}
    out.update(over)
    return out


@pytest.fixture
def aws():
    with mock_aws():
        os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
        resource = boto3.resource("dynamodb", region_name="us-east-1")
        make_table(resource, "santa-test")
        add_invite(resource, "santa-test", "JINGLE-BELLS")
        kms = boto3.client("kms", region_name="us-east-1")
        key = kms.create_key()["KeyMetadata"]["KeyId"]
        yield {"resource": resource, "kms": kms, "key": key}


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def settings(aws) -> Settings:
    return Settings(table_name="santa-test", kms_key_id=aws["key"], origin_secret="", anthropic_key_param="",
                    ai_model="claude-opus-5-5", ai_monthly_cap=5, ai_per_giver=2, ai_fake=True,
                    max_people=10, delete_after_days=30)


@pytest.fixture
def client(aws, settings, clock) -> Client:
    return Client(App(settings, resource=aws["resource"], kms=aws["kms"], clock=clock))


class Party:
    """A hosted party with helpers for joining and hosting."""

    def __init__(self, client: Client, **over: Any):
        self.c = client
        self.host = new_token()
        out = client.ok("POST", "/api/events", {"inviteCode": "jingle-bells", "hostTokenHash": token_hash(self.host),
                                                "event": event_body(**over)})
        self.slug = out["slug"]
        self.guests: Dict[str, str] = {}

    def join(self, name: str, family: Optional[list] = None, consent: bool = True) -> str:
        token = new_token()
        body = {"tokenHash": token_hash(token), "name": name, "how": "Work", "family": family or [],
                "profile": profile(), "aiConsent": consent}
        self.c.ok("POST", f"/api/events/{self.slug}/join", body)
        self.guests[name] = token
        return token

    def view(self) -> Dict[str, Any]:
        return self.c.ok("GET", "/api/host", token=self.host)

    def pid(self, name: str) -> str:
        return next(p["pid"] for p in self.view()["people"] if p["name"] == name)

    def approve_all(self) -> None:
        for p in self.view()["people"]:
            if p["kind"] == "guest" and p["status"] == "PENDING":
                self.c.ok("POST", f"/api/host/people/{p['pid']}/approve", token=self.host)

    def me(self, name: str) -> Dict[str, Any]:
        return self.c.ok("GET", "/api/me", token=self.guests[name])
