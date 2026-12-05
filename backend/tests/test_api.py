"""End-to-end API flows against moto: hosting, joining, approving, blocking, drawing, splicing."""
from __future__ import annotations

import json

from conftest import Party, add_invite, event_body, new_token, profile, token_hash


def test_host_a_party_and_see_it_publicly(client):
    party = Party(client)
    public = client.ok("GET", f"/api/events/{party.slug}")
    assert public["event"]["title"] == "Friends Christmas 2026"
    assert public["event"]["partyAt"] == "2026-12-25T00:00:00Z"
    assert "prize" not in public["event"]  # the prize stays secret until someone finds the candle
    assert public["schema"]["maxFamily"] == 3


def test_bad_invite_code_is_refused(client):
    out = client.call("POST", "/api/events", {"inviteCode": "nope-nope", "hostTokenHash": token_hash(new_token()),
                                              "event": event_body()})
    assert out["status"] == 403 and out["body"]["error"] == "bad_invite"


def test_invite_code_runs_out(client):
    for _ in range(3):
        Party(client)
    out = client.call("POST", "/api/events", {"inviteCode": "JINGLE-BELLS",
                                              "hostTokenHash": token_hash(new_token()), "event": event_body()})
    assert out["body"]["error"] == "bad_invite"


def host_try(client, code="jingle-bells", ip="203.0.113.9", **event):
    return client.call("POST", "/api/events", {"inviteCode": code, "hostTokenHash": token_hash(new_token()),
                                               "event": event_body(**event)}, ip=ip)


def test_invite_codes_forgive_case_spaces_and_dashes(client, aws):
    add_invite(aws["resource"], "santa-test", "qrst-wxyz-2345", uses=3)
    for typed in ["QRST WXYZ 2345", "qrstwxyz2345", " qrst\u2013wxyz\u20132345 "]:  # \u2013: a phone's en dash
        assert host_try(client, typed)["status"] == 200, typed
    assert host_try(client, "qrst-wxyz-2345")["body"]["error"] == "bad_invite"  # all three uses gone


def test_mistakes_in_the_form_dont_count_as_wrong_codes(client):
    for _ in range(8):  # more than the old limit of 5 tries an hour
        assert host_try(client, closeAt="2026-11-01T00:00:00Z")["status"] == 400
    assert host_try(client)["status"] == 200


def test_wrong_codes_are_capped_per_ip_and_say_when_to_come_back(client, clock):
    for _ in range(5):
        assert host_try(client, "wxyz-wxyz-wxyz")["body"]["error"] == "bad_invite"
    blocked = host_try(client)  # even the right code waits now
    assert blocked["status"] == 429 and blocked["body"]["error"] == "slow_down"
    assert blocked["body"]["message"] == "Too many wrong invite codes. Try again in 7 minutes."  # 00:53:20 -> 01:00
    assert host_try(client, ip="198.51.100.7")["status"] == 200  # someone else isn't affected
    clock.now += 7 * 60
    assert host_try(client)["status"] == 200  # a new hour, a fresh count


def test_create_is_idempotent(client):
    token = new_token()
    body = {"inviteCode": "jingle-bells", "hostTokenHash": token_hash(token), "event": event_body()}
    first = client.ok("POST", "/api/events", body)
    second = client.ok("POST", "/api/events", body)
    assert second["slug"] == first["slug"] and second.get("replayed")


def test_anyone_can_host_without_a_code_within_daily_limits(client):
    for _ in range(3):
        assert host_try(client, code="")["status"] == 200
    out = host_try(client, code="")
    assert out["status"] == 429 and out["body"]["message"].startswith("You've hosted a few parties today.")
    assert host_try(client, code="", ip="198.51.100.7")["status"] == 200  # someone else isn't affected
    assert host_try(client)["status"] == 200  # an invite code skips the limit
    body = {"hostTokenHash": token_hash(new_token()), "event": event_body()}  # no inviteCode key at all
    assert client.call("POST", "/api/events", body, ip="192.0.2.44")["status"] == 200


def test_the_whole_site_has_a_daily_ceiling_on_open_hosting(client, monkeypatch):
    from app import services
    monkeypatch.setattr(services, "OPEN_PER_DAY", 2)
    assert host_try(client, code="", ip="192.0.2.1")["status"] == 200
    assert host_try(client, code="", ip="192.0.2.2")["status"] == 200
    out = host_try(client, code="", ip="192.0.2.3")
    assert out["status"] == 429 and "An invite code skips this limit." in out["body"]["message"]
    assert host_try(client, ip="192.0.2.3")["status"] == 200


def test_an_open_retry_gives_back_the_same_party(client):
    body = {"inviteCode": "", "hostTokenHash": token_hash(new_token()), "event": event_body()}
    first = client.ok("POST", "/api/events", body)
    for _ in range(3):  # a double tap or a retry doesn't use up the day's limit
        again = client.ok("POST", "/api/events", body)
        assert again["slug"] == first["slug"] and again.get("replayed")
    assert host_try(client, code="")["status"] == 200


def test_where_hosts_heard_of_us_is_counted_not_stored(client, aws, capsys):
    body = {"hostTokenHash": token_hash(new_token()), "event": event_body(), "heardFrom": "guest", "from": "hn"}
    out = client.ok("POST", "/api/events", body)
    body = {"hostTokenHash": token_hash(new_token()), "event": event_body(), "heardFrom": "<b>", "from": "x" * 99}
    client.ok("POST", "/api/events", body)
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()
              if line.startswith("{") and '"party_hosted"' in line]
    assert [(e["via"], e["heardFrom"], e["source"]) for e in events] == [("open", "guest", "hn"), ("open", "", "")]
    stored = [i for i in aws["resource"].Table("santa-test").scan()["Items"] if i.get("slug") == out["slug"]]
    assert stored and all("heardFrom" not in i and "from" not in i and "source" not in i for i in stored)


def test_party_details_are_validated(client):
    token = token_hash(new_token())
    out = client.call("POST", "/api/events", {"inviteCode": "jingle-bells", "hostTokenHash": token,
                                              "event": event_body(closeAt="2026-12-30T00:00:00Z")})
    assert out["status"] == 400 and "close before" in out["body"]["message"]
    out = client.call("POST", "/api/events", {"inviteCode": "jingle-bells", "hostTokenHash": token,
                                              "event": event_body(where="")})
    assert out["status"] == 400


def test_join_is_idempotent_and_names_are_unique(client):
    party = Party(client)
    token = new_token()
    body = {"tokenHash": token_hash(token), "name": "Alex", "profile": profile(), "aiConsent": True}
    first = client.ok("POST", f"/api/events/{party.slug}/join", body)
    again = client.ok("POST", f"/api/events/{party.slug}/join", body)
    assert again["pid"] == first["pid"] and again.get("replayed")
    clash = client.call("POST", f"/api/events/{party.slug}/join",
                        {"tokenHash": token_hash(new_token()), "name": "alex", "profile": profile()})
    assert clash["status"] == 409 and clash["body"]["error"] == "name_taken"


def test_profile_validation(client):
    party = Party(client)
    out = client.call("POST", f"/api/events/{party.slug}/join",
                      {"tokenHash": token_hash(new_token()), "name": "Bo", "profile": profile(shop="Narnia")})
    assert out["status"] == 400
    out = client.call("POST", f"/api/events/{party.slug}/join",
                      {"tokenHash": token_hash(new_token()), "name": "Bo", "profile": profile(learn="x" * 401)})
    assert out["status"] == 400


def test_party_fills_up(client):
    party = Party(client)  # max_people is 10 in tests
    for i in range(8):
        party.join(f"Guest {i}")
    out = client.call("POST", f"/api/events/{party.slug}/join",
                      {"tokenHash": token_hash(new_token()), "name": "Late", "profile": profile(),
                       "family": [{"name": "Mum", "rel": "Mom", "likes": "Gardening"},
                                  {"name": "Dad", "rel": "Dad", "likes": "Crosswords"}]})
    assert out["body"]["error"] == "full"


def test_full_flow_with_plus_ones_and_blocks(client):
    party = Party(client)
    party.join("Alex", family=[{"name": "Pat", "rel": "Mom", "likes": "Gardening and mystery novels"}])
    for name in ["Bea", "Cy", "Dee"]:
        party.join(name)
    pending = party.me("Alex")
    assert pending["me"]["status"] == "PENDING" and pending["giving"] == []
    party.approve_all()
    view = party.view()
    assert {p["status"] for p in view["people"]} == {"APPROVED"}  # Alex's +1 comes in with Alex

    bea, cy = party.pid("Bea"), party.pid("Cy")
    party.c.ok("POST", "/api/host/blocks", {"a": bea, "b": cy}, token=party.host)
    assert party.view()["blocks"] == [sorted([bea, cy])]

    drawn = party.c.ok("POST", "/api/host/draw", token=party.host)
    assert drawn["draw"]["status"] == "DRAWN" and drawn["draw"]["drawnCount"] == 4  # guests only

    receivers = []
    for guest in ["Alex", "Bea", "Cy", "Dee"]:
        giving = party.me(guest)["giving"]
        assert len(giving) == 1 and giving[0]["isMe"]  # nobody shops for a +1 through the draw
        g = giving[0]
        receivers.append(g["giftee"]["name"])
        assert g["giftee"]["name"] != g["giverName"]
        assert {g["giverName"], g["giftee"]["name"]} != {"Bea", "Cy"}
    assert sorted(receivers) == ["Alex", "Bea", "Cy", "Dee"]  # every guest gets exactly one gift; Pat isn't drawn
    plus = party.view()["plusOnes"]
    assert [(x["name"], x["bringerName"], x["likes"]) for x in plus] == [("Pat", "Alex", "Gardening and mystery novels")]


def test_draw_is_idempotent_and_redraw_changes_draw_id(client):
    party = Party(client)
    for name in ["A1", "B1", "C1", "D1"]:
        party.join(name)
    party.approve_all()
    first = party.c.ok("POST", "/api/host/draw", token=party.host)
    again = party.c.ok("POST", "/api/host/draw", token=party.host)
    assert first["draw"]["drawnAt"] == again["draw"]["drawnAt"]
    redone = party.c.ok("POST", "/api/host/redraw", token=party.host)
    assert redone["draw"]["status"] == "DRAWN"


def test_host_cannot_draw_impossible_group(client):
    party = Party(client)
    party.join("Solo", family=[{"name": "Ma", "rel": "Mom", "likes": ""}, {"name": "Pa", "rel": "Dad", "likes": ""}])
    party.join("Other")
    party.approve_all()
    out = party.c.call("POST", "/api/host/draw", token=party.host)
    assert out["status"] == 409 and out["body"]["error"] == "draw_impossible"


def test_remove_after_draw_splices_or_undoes(client):
    party = Party(client)
    for name in ["A", "B", "C", "D", "E"]:
        party.join(name)
    party.approve_all()
    party.c.ok("POST", "/api/host/draw", token=party.host)
    out = party.c.ok("POST", f"/api/host/people/{party.pid('C')}/remove", token=party.host)
    assert out["outcome"] == "spliced" and out["draw"]["drawnCount"] == 4
    removed = party.c.call("GET", "/api/me", token=party.guests["C"])
    assert removed["status"] == 401  # their private link stops working
    receivers = sorted(g["giftee"]["name"] for n in "ABDE" for g in party.me(n)["giving"])
    assert receivers == ["A", "B", "D", "E"]
    out = party.c.ok("POST", f"/api/host/people/{party.pid('A')}/remove", token=party.host)
    assert out["outcome"] == "spliced"
    out = party.c.ok("POST", f"/api/host/people/{party.pid('B')}/remove", token=party.host)  # only 2 would be left
    assert out["outcome"] == "undone" and out["draw"]["status"] == "LOCKED"


def test_guest_edits_answers_with_version_check(client):
    party = Party(client)
    token = party.join("Eli")
    me = party.me("Eli")
    edited = client.ok("PUT", "/api/me", {"version": me["me"]["profileVersion"], "profile": profile(shop="The games shop")},
                       token=token)
    assert edited["me"]["profile"]["shop"] == "The games shop"
    stale = client.call("PUT", "/api/me", {"version": me["me"]["profileVersion"], "profile": profile()}, token=token)
    assert stale["status"] == 409


def test_ai_ideas_cache_and_limit(client):
    party = Party(client)
    for name in ["F", "G", "H"]:
        party.join(name)
    party.approve_all()
    party.c.ok("POST", "/api/host/draw", token=party.host)
    me = party.me("F")
    giver = me["giving"][0]["giverId"]
    first = client.ok("POST", "/api/me/ideas", {"giverId": giver}, token=party.guests["F"])
    assert len(first["ideas"]) == 5 and first["left"] == 1
    cached = client.ok("POST", "/api/me/ideas", {"giverId": giver}, token=party.guests["F"])
    assert cached["left"] == 1
    client.ok("POST", "/api/me/ideas", {"giverId": giver, "fresh": True}, token=party.guests["F"])
    used_up = client.call("POST", "/api/me/ideas", {"giverId": giver, "fresh": True}, token=party.guests["F"])
    assert used_up["status"] == 429
    assert party.me("F")["giving"][0]["ideas"]["ideas"]


def test_ai_needs_consent(client):
    party = Party(client)
    for name in ["P", "Q", "R"]:
        party.join(name, consent=False)
    party.approve_all()
    party.c.ok("POST", "/api/host/draw", token=party.host)
    giver = party.me("P")["giving"][0]["giverId"]
    out = client.call("POST", "/api/me/ideas", {"giverId": giver}, token=party.guests["P"])
    assert out["status"] == 403 and out["body"]["error"] == "no_consent"


def test_hidden_candle(client):
    party = Party(client)
    party.join("Finder")
    party.join("Second")
    nope = client.call("POST", "/api/me/secret", {"key": "the-unlit-candle"}, token=party.guests["Finder"])
    assert nope["status"] == 403  # not approved yet
    party.approve_all()
    wrong = client.call("POST", "/api/me/secret", {"key": "guess"}, token=party.guests["Finder"])
    assert wrong["status"] == 400
    found = client.ok("POST", "/api/me/secret", {"key": "the-unlit-candle"}, token=party.guests["Finder"])
    assert found == {"rank": 1, "prize": "A box of fancy chocolates"}
    second = client.ok("POST", "/api/me/secret", {"key": "the-unlit-candle"}, token=party.guests["Second"])
    assert second["rank"] == 2  # same second as the first find, still second in line
    again = client.ok("POST", "/api/me/secret", {"key": "the-unlit-candle"}, token=party.guests["Finder"])
    assert again["rank"] == 1
    assert [f["name"] for f in party.view()["secretFinders"]] == ["Finder", "Second"]
    assert party.me("Finder")["secret"]["prize"] == "A box of fancy chocolates"


def test_host_edits_details(client):
    party = Party(client)
    view = party.view()
    out = client.ok("PUT", "/api/host/event", {"version": view["event"]["detailsVersion"],
                                               "event": {"where": "The Crown, upstairs room"}}, token=party.host)
    assert out["event"]["where"] == "The Crown, upstairs room"
    stale = client.call("PUT", "/api/host/event", {"version": view["event"]["detailsVersion"],
                                                   "event": {"where": "Elsewhere"}}, token=party.host)
    assert stale["status"] == 409


def test_close_reopen_and_sweeper(client, clock):
    party = Party(client)
    party.c.ok("POST", "/api/host/close", token=party.host)
    out = client.call("POST", f"/api/events/{party.slug}/join",
                      {"tokenHash": token_hash(new_token()), "name": "Late", "profile": profile()})
    assert out["body"]["error"] == "closed"
    party.c.ok("POST", "/api/host/reopen", token=party.host)
    clock.now += 11 * 86400  # past the Dec 9 close
    assert client.app.events.sweep() == {"closed": 1, "drawn": 0, "deleted": 0}
    clock.now += 50 * 86400  # past party + 30 days
    assert client.app.events.sweep() == {"closed": 0, "drawn": 0, "deleted": 1}
    assert client.call("GET", f"/api/events/{party.slug}")["status"] == 404
    assert client.call("GET", "/api/host", token=party.host)["status"] == 401


def test_links_and_origin(client, settings):
    assert client.call("GET", "/api/me", token="short")["status"] == 401
    assert client.call("GET", "/api/me", token=new_token())["status"] == 401
    assert client.call("GET", "/api/nothing")["status"] == 404
    assert client.call("DELETE", "/api/me")["status"] == 405
    party = Party(client)
    assert client.call("GET", "/api/host", token=party.guests.get("x", new_token()))["status"] == 401


def test_origin_secret_is_enforced(aws, clock):
    from app.config import Settings
    from app.handler import App
    from conftest import Client

    locked = Settings(table_name="santa-test", kms_key_id=aws["key"], origin_secret="s3cret", anthropic_key_param="",
                      ai_model="m", ai_monthly_cap=1, ai_per_giver=1, ai_fake=True, max_people=10,
                      delete_after_days=30)
    out = Client(App(locked, resource=aws["resource"], kms=aws["kms"], clock=clock)).call("GET", "/api/events/abcdefghjk")
    assert out["status"] == 403
