"""The auto-fixer's hard rules: docs/AUTOFIX_RULES.md and scripts/autofix.py say the same thing, and the script
refuses the changes the rules say need a human. The auto-fixer itself may never edit this file (R6)."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import List, Sequence, Set

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import autofix  # noqa: E402

TEST = ("A", "backend/tests/test_x.py")


def diff(path: str, removed: Sequence[str] = (), added: Sequence[str] = ()) -> str:
    lines = [f"--- a/{path}", f"+++ b/{path}", "@@ -1 +1 @@"] + [f"-{x}" for x in removed] + [f"+{x}" for x in added]
    return "\n".join(lines) + "\n"


def problems(path: str, removed: Sequence[str] = (), added: Sequence[str] = ()) -> List[str]:
    """What the script says about a change to `path` that comes with a test, as a fix should."""
    return autofix.diff_problems([("M", path), TEST],
                                 diff(path, removed, added) + diff(TEST[1], added=["def test_x(): assert True"]))


def rules_of(found: List[str]) -> Set[str]:
    return {p.split(" ", 1)[0] for p in found}


def test_the_page_and_the_script_list_the_same_rules():
    page = (ROOT / "docs" / "AUTOFIX_RULES.md").read_text()
    assert dict(re.findall(r"^### (R\d+)\. (.+)$", page, re.M)) == autofix.RULES
    enforced = ({*autofix.FORBIDDEN.values()} | {r for r, *_ in autofix.GUARDED} | {r for r, *_ in autofix.LIMIT_LINES})
    assert enforced <= set(autofix.RULES)
    assert "docs/AUTOFIX_RULES.md" in autofix.PROMPT  # the fixer reads them first


def test_a_plain_bug_fix_passes():
    # The first fix the auto-fixer shipped (Dec 5): same limits, filtered in a different order.
    assert problems("backend/app/reports.py",
                    ['        ctx["errors"] = [S.clean(e, "error", 10_000)[:300] for e in errors[:5] if e.strip()]'],
                    ['        real = [e for e in errors if isinstance(e, str) and e.strip()]',
                     '        ctx["errors"] = [S.clean(e, "error", 10_000)[:300] for e in real[:5]]']) == []
    assert problems("web/assets/me.js", ["  const n = list.length - 1;"], ["  const n = list.length;"]) == []
    assert problems("web/join.html", ['<p>Sign-ups close soon.</p>'], ['<p>Sign-ups close on the day shown.</p>']) == []


@pytest.mark.parametrize("path, removed, added, rid", [
    # R1: stored data
    ("backend/app/db.py", ["x"], ["y"], "R1"),
    ("backend/app/services.py", [], ['        self.db.put({"pk": ev(eid), "sk": "NOTE", "text": text})'], "R1"),
    ("backend/app/services.py", ['    "ttl": ttl,'], ['    "ttl": ttl + 86400,'], "R1"),
    ("backend/app/asks.py", ['        cond="attribute_not_exists(pk)")'], ['        cond=None)'], "R1"),
    # R2: who can see or do what
    ("backend/app/draw.py", ["x"], ["y"], "R2"),
    ("backend/app/handler.py", ["x"], ["y"], "R2"),
    ("backend/app/services.py", ["        tok = self._auth(token, collaborator_ok=False)"],
     ["        tok = self._auth(token, collaborator_ok=True)"], "R2"),
    ("backend/app/services.py", [], ['        out["giftee"] = person'], "R2"),
    ("web/assets/common.js", [], ["  headers['x-santa-link'] = location.hash.slice(1);"], "R2"),
    # R3: limits and checks
    ("backend/app/limits.py", ["x"], ["y"], "R3"),
    ("backend/app/services.py", ["OPEN_PER_IP = 3"], ["OPEN_PER_IP = 30"], "R3"),
    ("backend/app/services.py", ['        self.limiter.hit(f"join#{ip}", 20, 3600)'], [], "R3"),
    ("backend/app/schema.py", ['    name = S.clean(raw.get("name"), "Your name", 40)'],
     ['    name = S.clean(raw.get("name"), "Your name", 400)'], "R3"),
    ("web/index.html", ['<input type="text" id="title" maxlength="60">'], ['<input type="text" id="title">'], "R3"),
    # R4: privacy, logs and deletion
    ("backend/app/metrics.py", ["x"], ["y"], "R4"),
    ("backend/app/services.py", [], ["        print(body)"], "R4"),
    ("backend/app/services.py", [], ['        metrics.event("letter_sent", name=name)'], "R4"),
    ("backend/app/services.py", ["        return S.iso(moment + timedelta(days=self.settings.delete_after_days))"],
     ["        return S.iso(moment + timedelta(days=365))"], "R4"),
    ("web/assets/join.js", [], ["  localStorage.setItem('answers', JSON.stringify(answers));"], "R4"),
    # R5: nothing new from outside
    ("template.yaml", ["x"], ["y"], "R5"),
    ("scripts/autofix.py", ["x"], ["y"], "R5"),
    (".github/workflows/autofix.yml", ["x"], ["y"], "R5"),
    ("backend/requirements.txt", ["x"], ["y"], "R5"),
    ("backend/app/ideas.py", [], ["import requests"], "R5"),
    ("web/assets/me.js", [], ["  navigator.sendBeacon('https://example.net/x', data);"], "R5"),
    # R11: backward compatible
    ("backend/app/services.py", ['            raise ApiError(409, "name_taken", "That name is taken.")'],
     ['            raise ApiError(409, "taken", "That name is taken.")'], "R11"),
    ("backend/app/services.py", ['        return {"eventId": eid, "slug": slug}'], ['        return {"id": eid, "slug": slug}'], "R11"),
    ("web/assets/join.js", ["      joined = await api('POST', `/events/${slug}/join`, {body});"],
     ["      joined = await api('POST', `/events/${slug}/letter`, {body});"], "R11"),
    ("web/join.html", ['<input type="text" id="mylink" readonly>'], ['<input type="text" id="link" readonly>'], "R11"),
    ("web/index.html", ['<a href="trust.html">How we keep it safe</a>'], ['<a href="safety.html">How we keep it safe</a>'], "R11"),
    # R6: the rules can't change themselves
    ("docs/AUTOFIX_RULES.md", ["x"], ["y"], "R6"),
    ("web/trust.html", ["x"], ["y"], "R6"),
    ("backend/tests/test_autofix_rules.py", ["x"], ["y"], "R6"),
])
def test_changes_that_need_a_human(path, removed, added, rid):
    assert rid in rules_of(problems(path, removed, added))


def test_names_may_move_or_be_added_but_not_disappear():
    files = [("M", "backend/app/services.py"), TEST]
    moved = diff("backend/app/services.py", ['        out = {"eventId": eid}'], ['        out = {"slug": slug, "eventId": eid}'])
    assert "R11" not in rules_of(autofix.diff_problems(files, moved + diff(TEST[1], added=["x = 1"])))
    dropped = diff("backend/app/services.py", ['        out = {"eventId": eid}'], ['        out = {}'])
    assert "R11" in rules_of(autofix.diff_problems(files, dropped + diff(TEST[1], added=["x = 1"])))
    # still used elsewhere in the file as it would ship: fine
    after = {"backend/app/services.py": 'def other():\n    return {"eventId": 1}\n'}
    assert "R11" not in rules_of(autofix.diff_problems(files, dropped + diff(TEST[1], added=["x = 1"]), after=after))


def test_a_fix_is_small_tested_and_deletes_nothing():
    code = diff("web/assets/me.js", ["  a = 1;"], ["  a = 2;"])
    assert "R7" in rules_of(autofix.diff_problems([("M", "web/assets/me.js")], code))  # no test
    assert "R7" in rules_of(autofix.diff_problems([("D", "web/assets/me.js"), TEST], ""))
    assert "R7" in rules_of(autofix.diff_problems([TEST], diff(TEST[1], added=["x = 1"])))  # only a test
    assert "R7" in rules_of(autofix.diff_problems([("M", "web/assets/me.js"), TEST], code, lines=401))
    assert rules_of(autofix.diff_problems([], "")) == {"R7"}


def test_tests_may_use_the_table_and_print_but_never_hold_a_secret():
    files = [("M", "web/assets/me.js"), TEST]
    change = diff("web/assets/me.js", ["  a = 1;"], ["  a = 2;"]) + diff(TEST[1], added=[
        '    aws["resource"].Table("t").put_item(Item={"pk": "x"})', "    print(out)"])
    assert autofix.diff_problems(files, change) == []
    fake_key = "sk-" + "ant-" + "a" * 24  # built here so this file never holds one
    change += diff(TEST[1], added=[f'KEY = "{fake_key}"'])
    assert rules_of(autofix.diff_problems(files, change)) == {"R8"}


def test_both_reviewers_must_approve():
    yes = {"approve": True, "summary": "Fine.", "risks": []}
    assert set(autofix.REVIEWERS) == {"security", "scope"}
    assert autofix.consensus({"security": yes, "scope": yes})
    assert not autofix.consensus({"security": yes, "scope": {**yes, "approve": False}})  # one no stops it
    assert not autofix.consensus({"security": yes})  # a missing reviewer
    assert not autofix.consensus({"security": yes, "scope": {}})  # an unreadable verdict or a refusal
    assert not autofix.consensus({"security": yes, "scope": {**yes, "approve": "yes"}})  # only a real yes counts
