"""Run the whole site on your laptop: the pages, and the API on an in-memory fake of AWS (moto).

    .venv/bin/python dev/serve.py            then open http://localhost:8787
    .venv/bin/python dev/serve.py --demo     also hosts a sample party with four guests

Nothing touches real AWS, and AI gift ideas are placeholders (AI_FAKE). Data is gone when you stop it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

from app.config import Settings  # noqa: E402
from app.handler import App  # noqa: E402

INVITE = "local-test"
CSP = ("default-src 'self'; script-src 'self'; connect-src 'self'; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; "
       "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'")


def setup_aws():
    resource = boto3.resource("dynamodb")
    resource.create_table(
        TableName="santa-dev", BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("pk", "sk", "gsi1pk", "gsi1sk")],
        GlobalSecondaryIndexes=[{"IndexName": "GSI1", "Projection": {"ProjectionType": "KEYS_ONLY"},
                                 "KeySchema": [{"AttributeName": "gsi1pk", "KeyType": "HASH"},
                                               {"AttributeName": "gsi1sk", "KeyType": "RANGE"}]}])
    digest = hashlib.sha256(INVITE.encode()).hexdigest()
    resource.Table("santa-dev").put_item(Item={"pk": f"INVITE#{digest}", "sk": "INVITE", "uses": 50})
    key = boto3.client("kms").create_key()["KeyMetadata"]["KeyId"]
    settings = Settings(table_name="santa-dev", kms_key_id=key, origin_secret="", anthropic_key_param="",
                        ai_model="claude-opus-5-5", ai_monthly_cap=100, ai_per_giver=3, ai_fake=True,
                        max_people=100, delete_after_days=30)
    return App(settings)


def call(app, method, path, body=None, link=""):
    headers = {"content-type": "application/json"}
    if link:
        headers["x-santa-link"] = link
    out = app({"rawPath": path, "requestContext": {"http": {"method": method, "sourceIp": "127.0.0.1"}},
               "headers": headers, "body": json.dumps(body) if body is not None else None})
    data = json.loads(out["body"])
    if out["statusCode"] != 200:
        raise SystemExit(f"demo setup failed: {method} {path}: {data}")
    return data


def demo(app, port):
    """A party hosted by Sam: five guests (two bring a +1) and a collaborator, Priya."""
    year = time.gmtime().tm_year
    host = secrets.token_urlsafe(32)
    ev = call(app, "POST", "/api/events", {
        "inviteCode": INVITE, "hostTokenHash": hashlib.sha256(host.encode()).hexdigest(),
        "event": {"title": "Friends' Christmas Swap", "hostName": "Sam", "where": "Sam's place, 12 Holly Lane",
                  "partyAt": f"{year}-12-24T19:00:00-05:00", "closeAt": f"{year}-12-09T23:59:00-05:00",
                  "drawAt": f"{year}-12-10T19:00:00-05:00",
                  "tz": "America/New_York", "budget": 30, "currency": "USD", "allowFamily": True,
                  "notes": "Ugly jumpers encouraged.", "prize": "A box of fancy chocolates"}})
    guests = {}
    samples = [
        ("Alex", "Work", [{"name": "Pat", "rel": "Mom", "likes": "Gardening and mystery novels"}],
         {"pairs": ["Tea", "Mountains", "Night in", "Savoury", "A good book", "Early bird"], "sliders": [30, 70, 40],
          "shop": "The bookshop", "avoid": ["Nuts"], "loved": "Old jazz records", "sun": "Pancakes, a long walk, a nap",
          "learn": "Pottery", "day": "Fresh bread from the bakery"}),
        ("Bea", "School", [{"name": "Jo", "rel": "Partner", "likes": "Climbing, hot sauce, sci-fi audiobooks"}], {"pairs": ["Coffee", "Beach", "Night out", "Sweet", "A good series", "Night owl"],
                               "sliders": [80, 40, 20], "shop": "The sports shop", "loved": "Bouldering",
                               "avoid": ["Strong scents"]}),
        ("Cy", "Somewhere else", [], {"pairs": ["Tea", "", "Night in", "Sweet", "", ""], "sliders": [20, 90, 85],
                                            "shop": "The vintage market", "day": "A handwritten note"}),
        ("Dee", "Family", [], {"shop": "The games shop", "learn": "Chess openings", "avoid": ["Alcohol", "More mugs"]}),
        ("Eli", "Work", [], {"pairs": ["Coffee", "Mountains", "Night out", "Savoury", "A good book", "Early bird"],
                             "sliders": [60, 50, 30], "shop": "The garden centre", "loved": "Sourdough",
                             "sun": "Farmers market, then soup", "learn": "Bonsai", "day": "A sunny window seat"}),
    ]
    for name, how, family, profile in samples:
        token = secrets.token_urlsafe(32)
        call(app, "POST", f"/api/events/{ev['slug']}/join",
             {"tokenHash": hashlib.sha256(token.encode()).hexdigest(), "name": name, "how": how,
              "howElse": "Book club" if how == "Somewhere else" else "", "family": family,
              "profile": profile, "aiConsent": name != "Cy"})
        guests[name] = token
    collab = secrets.token_urlsafe(32)
    call(app, "POST", "/api/host/collaborators", {"tokenHash": hashlib.sha256(collab.encode()).hexdigest(),
                                                   "name": "Priya"}, link=host)
    base = f"http://localhost:{port}"
    print(f"\nDemo party (all five guests waiting for approval):")
    print(f"  Host page:  {base}/host.html#{host}")
    print(f"  Priya (collaborator): {base}/host.html#{collab}")
    print(f"  Guest link: {base}/join.html#{ev['slug']}")
    for name, token in guests.items():
        print(f"  {name + ':':<11} {base}/me.html#{token}")


class Handler(SimpleHTTPRequestHandler):
    app: App = None  # set in main

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "web"), **kwargs)

    def end_headers(self):
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _api(self):
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length).decode() if length else None
        event = {"rawPath": self.path.split("?")[0], "body": body,
                 "requestContext": {"http": {"method": self.command, "sourceIp": self.client_address[0]}},
                 "headers": {k.lower(): v for k, v in self.headers.items()}}
        out = self.app(event)
        payload = out["body"].encode()
        self.send_response(out["statusCode"])
        for k, v in out["headers"].items():
            self.send_header(k, v)
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api()
        path = self.path.split("?")[0].split("#")[0]
        if path == "/":
            path = "/index.html"
        file = ROOT / "web" / path.lstrip("/")
        if file.suffix in (".html", ".xml", ".txt") and file.is_file() and (ROOT / "web") in file.resolve().parents:
            # Fill in the site's address the way scripts/deploy.sh does.
            body = file.read_text().replace("__SITE__", f"http://localhost:{self.server.server_port}").encode()
            kind = {".html": "text/html", ".xml": "application/xml", ".txt": "text/plain"}[file.suffix]
            self.send_response(200)
            self.send_header("content-type", f"{kind}; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None
        return super().do_GET()

    def do_POST(self):
        return self._api()

    def do_PUT(self):
        return self._api()

    def log_message(self, fmt, *args):  # keep private links out of the console
        sys.stderr.write("%s %s\n" % (self.command, self.path.split("#")[0]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    with mock_aws():
        Handler.app = setup_aws()
        Handler.extensions_map.update({".js": "text/javascript", ".css": "text/css"})
        print(f"The Owlery on http://localhost:{args.port}  (invite code: {INVITE})")
        if args.demo:
            demo(Handler.app, args.port)
        ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
