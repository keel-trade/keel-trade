"""The strategy tools at level 1 (tool spec §3.1, T3 T9 T18; lane D3).

What the lane added to the outcome files it owns, each held dark by lane D1's switch:

* ``keel_strategy_compose``: a save of settings on a named version with no source resent (``settings``,
  ``settings_from``, ``base``, ``addresses_from``, ``built_from``) on lane A4's route, its dry run, and the
  change described (``variation``); lane A6's hint (``similar``) on a source save; lane P's line when a file
  is saved as a screen though some of its roles were declared (``saved_as``, Q-9653);
* ``keel_strategy_diff``: any two saved configs on lane A4's corrected diff (Q-9637), with each side
  optionally a variation and the caller's ``pairs``;
* ``keel_strategy_get``: the stage, the books, the family and the parts, from lane C4's card;
* ``keel_strategy_fork`` and ``keel_library_fork``: the family the fork is in and what it carried.

Off must equal today: with level 1 off, and with level 1 on for a caller whose service does not list the
capability, every call and answer is today's. Every arm drives the real handler over a recording client; no
arm talks to a network.

``similar`` is not yet a name the SDK knows (handoffs/D3.md hands the line to the coordinator), so the arms
that need it add it to the SDK's list for the test (``knows_similar``); once the line lands that is a no-op.

Seeded (2026-12-14, each reverted by reversing the edit):

* ``config_diff_wanted`` answering ``False`` always reds the four arms that reach the corrected diff; the off
  arms stay green.
* ``similar_asked`` dropping its capability check reds ``test_off_a_save_is_todays`` (the hint is asked for a
  service that does not list it); the on arms stay green.
* ``saved_as_fields`` dropping its ``meant_signal`` check reds
  ``test_a_screen_that_declares_no_role_is_not_told_it_meant_a_signal``.
* ``standing_fields`` dropping its switch check reds ``test_off_get_reads_no_card`` only.
* the save's tail relaying ``similar`` it did not ask for reds ``test_off_a_save_is_todays`` only (found by
  that arm on its first run: the tail relayed whatever the service sent).
"""

from __future__ import annotations

from typing import Any

import pytest
from keel.errors import KeelError, ValidationError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes import library as library_tool
from keel.tools.outcomes import strategy_diff as diff_tool
from keel.tools.outcomes._base import ToolContext


_bootstrap()

SID = "str_01hzzzzzzzzzzzzzzzzzzzzzza"
OTHER = "str_01hzzzzzzzzzzzzzzzzzzzzzzb"
SOURCE = "Globals(target_timeframe='1d')\nPipeline([PriceDataLoader(), ROC(period=20)], name='x')\n"
VARIED = SOURCE.replace("period=20", "period=30")

OFF = _toolsets.LEVEL1_OFF
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))
ON_VARIATIONS = _toolsets.Level1State(on=True, capabilities=frozenset({"variations"}))
ON_SIMILAR = _toolsets.Level1State(on=True, capabilities=frozenset({"similar"}))
ON_FIND = _toolsets.Level1State(on=True, capabilities=frozenset({"find"}))

SHORTFALL = {
    "inferred": ["carry_7d"],
    "declared": ["carry_63d"],
    "meant_signal": True,
    "roles": {"carry_7d": "signal", "carry_63d": "signal"},
    "line": (
        "This file is a screen, not a signal: the role of carry_7d is inferred. A signal declares every "
        'output\'s role: Outputs(slots=["carry_7d", "carry_63d"], roles={"carry_7d": "signal", '
        '"carry_63d": "signal"}).'
    ),
}

HINT = {
    "strategies": [
        {
            "ref": f"{OTHER}@3",
            "name": "BTC trend, slower",
            "match": "same_shape",
            "part": None,
            "settings_differ": 2,
            "last_run_at": None,
            "has_had_book": False,
        }
    ],
    "looked_at": 4,
    "bound": 200,
    "complete": True,
}


class Recorder:
    """A KeelClient twin: records every call, answers from canned payloads keyed by path."""

    def __init__(self, *, gets=None, posts=None, patches=None):
        self.gets = dict(gets or {})
        self.posts = dict(posts or {})
        self.patches = dict(patches or {})
        self.calls: list[tuple[str, str, Any, dict]] = []

    def _answer(self, table, path):
        payload = table.get(path, {})
        if isinstance(payload, Exception):
            raise payload
        return payload

    def get(self, path, **params):
        self.calls.append(("GET", path, None, params))
        return self._answer(self.gets, path)

    def post(self, path, json=None, **params):
        self.calls.append(("POST", path, json, params))
        return self._answer(self.posts, path)

    def patch(self, path, json=None, **params):
        self.calls.append(("PATCH", path, json, params))
        return self._answer(self.patches, path)

    def paths(self, method=None):
        return [p for m, p, _, _ in self.calls if method is None or m == method]

    def sent(self, method, path):
        hits = [(j, q) for m, p, j, q in self.calls if m == method and p == path]
        assert hits, f"no {method} {path}; calls: {self.paths()}"
        return hits[-1]


@pytest.fixture
def knows_similar(monkeypatch):
    """The SDK's list with ``similar`` in it, as the coordinator's line makes it."""
    monkeypatch.setattr(
        _toolsets, "LEVEL1_CAPABILITIES", _toolsets.LEVEL1_CAPABILITIES | {"similar"}
    )


@pytest.fixture
def validator(monkeypatch):
    """The local validator, answering ``valid`` and whatever shortfall the test sets."""
    from keel.tools import local

    said: dict[str, Any] = {"shortfall": None}

    def validate(**_kwargs):
        return {
            "valid": True,
            "errors": [],
            "warnings": [],
            "units": [],
            "signal_shortfall": said["shortfall"],
        }

    monkeypatch.setattr(local, "strategy_validate", validate)
    monkeypatch.setattr(local, "strategy_lock_generate", lambda **_k: {"component_lock": None})
    return said


@pytest.fixture
def no_switch_read(monkeypatch):
    def read(*_a, **_k):
        raise AssertionError("the level 1 switch was read")

    monkeypatch.setattr(_toolsets, "level1_state", read)
    monkeypatch.setattr(_toolsets, "level1_on", read)


def _ctx(client):
    return ToolContext(api_client=client)


def _run(tool, args, client, state):
    with _toolsets.level1_context(state):
        return OUTCOMES[tool].handler(args, _ctx(client)).to_envelope()


# ── keel_strategy_compose: a source save ───────────────────────────────────────────────────────────────────


def _save_client(**extra_patch):
    return Recorder(
        gets={
            f"/v1/strategies/{SID}/versions/HEAD/source": {"source": SOURCE, "sequence_number": 2}
        },
        patches={
            f"/v1/strategies/{SID}": {"strategy_id": SID, "current_sequence": 3, **extra_patch}
        },
    )


def test_off_a_save_is_todays(validator, knows_similar):
    """Off, and on for a service that does not list ``similar``: no ``include`` is sent and no hint is
    served, though the service (here) would give one. Off, the screen line is not said either, though the
    validator has one to give; it needs no capability, so on it is said (the next arm)."""
    validator["shortfall"] = SHORTFALL
    for state in (OFF, ON_ELSEWHERE):
        client = _save_client(similar=HINT)
        out = _run("keel_strategy_compose", {"source": SOURCE, "strategy_id": SID}, client, state)
        _, params = client.sent("PATCH", f"/v1/strategies/{SID}")
        assert params == {}
        assert "similar" not in out and "variation" not in out
        assert ("saved_as" in out) is (state is ON_ELSEWHERE)
        assert not any(p.endswith("/variations") for p in client.paths())


def test_a_save_asks_for_the_hint_and_serves_it(validator, knows_similar):
    client = _save_client(similar=HINT)
    out = _run("keel_strategy_compose", {"source": SOURCE, "strategy_id": SID}, client, ON_SIMILAR)
    _, params = client.sent("PATCH", f"/v1/strategies/{SID}")
    assert params == {"include": "similar"}
    assert out["similar"] == HINT
    assert out["similar"]["strategies"], "the hint names at least one strategy"


def test_a_create_asks_for_the_hint(validator, knows_similar):
    client = Recorder(posts={"/v1/strategies": {"strategy_id": SID, "current_sequence": 1}})
    _run("keel_strategy_compose", {"source": SOURCE, "name": "x"}, client, ON_SIMILAR)
    _, params = client.sent("POST", "/v1/strategies")
    assert params == {"include": "similar"}


def test_a_screen_saved_though_roles_were_declared_says_why(validator):
    """Q-9653: the save answer carries lane P's line, and the call that makes the file a signal is `next`."""
    validator["shortfall"] = SHORTFALL
    client = _save_client()
    out = _run(
        "keel_strategy_compose", {"source": SOURCE, "strategy_id": SID}, client, ON_ELSEWHERE
    )
    assert out["saved_as"] == {"kind": "screen", **SHORTFALL}
    assert out["next"] == SHORTFALL["line"]
    assert "signal_shortfall" not in out["validation"]


def test_a_dry_run_of_such_a_screen_says_why(validator, monkeypatch):
    from keel.tools import remote

    monkeypatch.setattr(remote, "strategy_compile", lambda **_k: {"compiled": True})
    validator["shortfall"] = SHORTFALL
    client = Recorder(posts={"/v1/strategies/compile": {"compiled": True}})
    out = _run(
        "keel_strategy_compose",
        {"source": SOURCE, "strategy_id": SID, "dry_run": True},
        client,
        ON_ELSEWHERE,
    )
    assert out["saved_as"]["line"] == SHORTFALL["line"]
    assert out["next"] == SHORTFALL["line"]


def test_a_screen_that_declares_no_role_is_not_told_it_meant_a_signal(validator):
    validator["shortfall"] = {**SHORTFALL, "declared": [], "meant_signal": False}
    out = _run(
        "keel_strategy_compose",
        {"source": SOURCE, "strategy_id": SID},
        _save_client(),
        ON_ELSEWHERE,
    )
    assert "saved_as" not in out


def test_off_the_screen_line_is_not_said(validator):
    validator["shortfall"] = SHORTFALL
    out = _run("keel_strategy_compose", {"source": SOURCE, "strategy_id": SID}, _save_client(), OFF)
    assert "saved_as" not in out
    assert out.get("next") != SHORTFALL["line"]


# ── keel_strategy_compose: a save of settings ──────────────────────────────────────────────────────────────

VARIATIONS = f"/v1/strategies/{SID}/variations"
CHANGE = {
    "address": "step[1].period",
    "setting": "Period (ROC)",
    "class": "quantity",
    "part": "rule",
    "component": "ROC",
    "param": "period",
    "from": 20,
    "to": 30,
    "written": True,
    "words": "Period (ROC): 20 → 30",
}
SETTING = {
    "named": "step[1].period",
    "address": "step[1].period",
    "status": "carried",
    "value": 30,
    "source": "set",
}


def _variation_answer(**over):
    answer = {
        "base": {"ref": f"{SID}@3", "strategy_id": SID, "version": 3, "commit_id": "cmt_3"},
        "ref": f"{SID}@3{{step[1].period=30}}",
        "applied": {"step[1].period": 30},
        "settings": [SETTING],
        "changes": [CHANGE],
        "description": "Period (ROC): 20 → 30",
        "unchanged": False,
    }
    answer.update(over)
    return answer


def _variation_client(answer):
    return Recorder(
        gets={
            f"/v1/strategies/{SID}/versions/HEAD/source": {"source": SOURCE, "sequence_number": 3}
        },
        posts={VARIATIONS: answer},
    )


def test_settings_save_one_version_with_no_source_resent(validator):
    answer = _variation_answer(
        dry_run=False,
        saved=True,
        version={"ref": f"{SID}@4", "version": 4, "commit_id": "cmt_4"},
        strategy={"strategy_id": SID, "current_sequence": 4},
    )
    client = _variation_client(answer)
    out = _run(
        "keel_strategy_compose",
        {"strategy_id": SID, "settings": {"step[1].period": 30}, "base": "3", "message": "slower"},
        client,
        ON_VARIATIONS,
    )
    body, _ = client.sent("POST", VARIATIONS)
    assert body == {"set": {"step[1].period": 30}, "base": "3", "message": "slower"}
    assert "PATCH" not in {m for m, *_ in client.calls}
    assert out["version"] == 4
    assert out["variation"]["description"] == "Period (ROC): 20 → 30"
    assert out["variation"]["settings"][0]["status"] == "carried"
    assert out["variation"]["version"] == f"{SID}@4"
    assert len(out["variation"]["changes"]) == 1


def test_a_study_cell_and_its_sources_are_sent_as_the_list(validator):
    cell = "stu_01hzzzzzzzzzzzzzzzzzzzzzzz@1/out:map/cell:{lookback=12}"
    client = _variation_client(_variation_answer(dry_run=True, saved=False, version=None))
    _run(
        "keel_strategy_compose",
        {
            "strategy_id": SID,
            "settings_from": [cell],
            "built_from": [f"{OTHER}@2"],
            "addresses_from": "2",
            "dry_run": True,
        },
        client,
        ON_VARIATIONS,
    )
    body, _ = client.sent("POST", VARIATIONS)
    assert body == {
        "set": {},
        "from": [cell],
        "addresses_from": "2",
        "built_from": [f"{OTHER}@2"],
        "dry_run": True,
    }


def test_a_dry_run_of_settings_describes_the_change_and_saves_nothing(validator):
    validator["shortfall"] = None
    client = _variation_client(
        _variation_answer(source=VARIED, dry_run=True, saved=False, version=None)
    )
    out = _run(
        "keel_strategy_compose",
        {"strategy_id": SID, "settings": {"step[1].period": 30}, "dry_run": True},
        client,
        ON_VARIATIONS,
    )
    body, _ = client.sent("POST", VARIATIONS)
    assert body["dry_run"] is True
    assert out["dry_run"] is True
    assert out["variation"]["description"] == "Period (ROC): 20 → 30"
    assert out["validation"]["ok"] is True
    assert client.paths("PATCH") == []


def test_settings_that_change_nothing_save_nothing(validator):
    client = _variation_client(
        _variation_answer(
            changes=[], description="", unchanged=True, saved=False, dry_run=False, version=None
        )
    )
    out = _run(
        "keel_strategy_compose",
        {"strategy_id": SID, "settings": {"step[1].period": 20}},
        client,
        ON_VARIATIONS,
    )
    assert out["unchanged"] is True
    assert out["version"] == 3
    assert out["variation"]["unchanged"] is True


def test_off_settings_are_refused_before_any_request(validator):
    for state in (OFF, ON_ELSEWHERE):
        client = _variation_client(_variation_answer())
        with pytest.raises(KeelError) as refused:
            _run(
                "keel_strategy_compose",
                {"strategy_id": SID, "settings": {"step[1].period": 30}},
                client,
                state,
            )
        assert refused.value.detail["reason"] == "level1_input_unsupported"
        assert client.calls == []


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ({"settings": {"step[1].period": 30}}, "missing_input"),
        ({"strategy_id": SID, "settings": {"a": 1}, "source": SOURCE}, "conflicting_inputs"),
        ({"strategy_id": SID, "base": "2", "component_lock": {"ROC": 1}}, "conflicting_inputs"),
    ],
)
def test_a_save_of_settings_refuses_what_it_cannot_honour(validator, args, code):
    client = _variation_client(_variation_answer())
    with pytest.raises(KeelError) as refused:
        _run("keel_strategy_compose", args, client, ON_VARIATIONS)
    assert refused.value.error_code == code
    assert client.calls == []


def test_a_refused_list_names_every_problem(validator):
    refusal = ValidationError("2 of 2 settings cannot be applied to v3.")
    refusal.detail = {
        "code": "VARIATION_REFUSED",
        "problems": [
            {
                "code": "VARIATION_SETTING_AMBIGUOUS",
                "address": "step[2].window",
                "fix": "Name one of the two places.",
                "valid": [
                    "step[2].branch[fast].step[0].window",
                    "step[2].branch[slow].step[0].window",
                ],
            },
            {"code": "STUDY_ADDRESS_NOT_FOUND", "address": "step[9].x", "message": "No step 9."},
        ],
    }
    client = _variation_client(refusal)
    with pytest.raises(KeelError) as refused:
        _run(
            "keel_strategy_compose",
            {"strategy_id": SID, "settings": {"step[2].window": 5, "step[9].x": 1}},
            client,
            ON_VARIATIONS,
        )
    words = refused.value.suggestion
    assert words.startswith("Nothing was saved.")
    assert "step[2].branch[fast].step[0].window" in words and "No step 9." in words


def test_an_answer_that_does_not_confirm_the_list_is_refused(validator):
    answer = _variation_answer(saved=True, strategy={"strategy_id": SID, "current_sequence": 4})
    del answer["applied"]
    with pytest.raises(KeelError) as refused:
        _run(
            "keel_strategy_compose",
            {"strategy_id": SID, "settings": {"step[1].period": 30}},
            _variation_client(answer),
            ON_VARIATIONS,
        )
    assert refused.value.error_code == "unexpected_response"


# ── keel_strategy_diff ─────────────────────────────────────────────────────────────────────────────────────

DIFF = "/v1/strategies/diff"
DIFF_ANSWER = {
    "a": {"ref": f"{SID}@1", "strategy_id": SID, "version": 1},
    "b": {"ref": f"{SID}@2", "strategy_id": SID, "version": 2},
    "same": {"text": False, "program": False, "computation": False, "form": True, "shape": True},
    "level": "form",
    "words": "The same but for their numbers.",
    "changed": {"quantity": 2, "choice": 0, "clock": 0, "coin_rule": 0, "execution": 0},
    "settings": [
        {
            "setting": "Window (EWMA)",
            "class": "quantity",
            "part": "rule",
            "a": {"address": "step[2].branch[slow].step[0].window", "value": 50},
            "b": {"address": "step[2].branch[slow].step[0].window", "value": 30},
            "aligned": "same",
        },
        {
            "setting": "Window (EWMA)",
            "class": "quantity",
            "part": "rule",
            "a": {"address": "step[2].branch[fast].step[0].window", "value": 20},
            "b": {"address": "step[2].branch[fast].step[0].window", "value": 10},
            "aligned": "same",
        },
    ],
    "ambiguous": [],
    "structure": {"only_in_a": [], "only_in_b": [], "pins": []},
    "parts": {"rule": "form"},
}


def test_off_a_version_diff_is_todays():
    for state in (OFF, ON_ELSEWHERE):
        client = Recorder(posts={f"/v1/strategies/{SID}/versions/diff": {"changes": {}}})
        out = _run(
            "keel_strategy_diff", {"strategy_id": SID, "ref_a": "1", "ref_b": "2"}, client, state
        )
        assert DIFF not in client.paths()
        assert out["mode"] == "version"


def test_two_versions_differing_inside_a_branch_are_not_identical():
    """Q-9637: the walk's EWMA 20/50 → 10/30, inside branches, reads as two settings that differ."""
    client = Recorder(posts={DIFF: DIFF_ANSWER})
    out = _run(
        "keel_strategy_diff",
        {"strategy_id": SID, "ref_a": "1", "ref_b": "2"},
        client,
        ON_VARIATIONS,
    )
    body, _ = client.sent("POST", DIFF)
    assert body == {"a": f"{SID}@1", "b": f"{SID}@2"}
    assert f"/v1/strategies/{SID}/versions/diff" not in client.paths()
    assert out["mode"] == "config"
    assert out["level"] == "form"
    assert len(out["settings"]) == 2
    assert out["changed_by_class"]["quantity"] == 2
    assert "Identical" not in out["summary_text"]
    assert (
        "2 settings differ: Window (EWMA): 50 → 30; Window (EWMA): 20 → 10." in out["summary_text"]
    )


def test_two_strategies_and_a_variation_go_to_the_corrected_diff():
    answer = {
        **DIFF_ANSWER,
        "b": {"ref": f"{OTHER}@3{{step[4].threshold=0.1}}", "strategy_id": OTHER},
    }
    client = Recorder(posts={DIFF: answer})
    _run(
        "keel_strategy_diff",
        {
            "ref_a": f"{SID}@1",
            "ref_b": f"{OTHER}@3",
            "settings_b": {"step[4].threshold": 0.1},
            "pairs": {"step[2].a": "step[2].b"},
        },
        client,
        ON_VARIATIONS,
    )
    body, _ = client.sent("POST", DIFF)
    assert body == {
        "a": f"{SID}@1",
        "b": {"ref": f"{OTHER}@3", "set": {"step[4].threshold": 0.1}},
        "pairs": {"step[2].a": "step[2].b"},
    }


def test_a_version_spelling_is_kept_as_written_and_encoded():
    client = Recorder(posts={DIFF: DIFF_ANSWER})
    _run(
        "keel_strategy_diff",
        {"strategy_id": SID, "ref_a": "HEAD~1", "ref_b": "#3"},
        client,
        ON_VARIATIONS,
    )
    body, _ = client.sent("POST", DIFF)
    assert body == {"a": f"{SID}@HEAD~1", "b": f"{SID}@%233"}


def test_a_side_sent_as_a_variation_must_come_back_as_one():
    client = Recorder(posts={DIFF: DIFF_ANSWER})  # b's ref carries no settings
    with pytest.raises(KeelError) as refused:
        _run(
            "keel_strategy_diff",
            {"strategy_id": SID, "ref_a": "1", "ref_b": "2", "settings_b": {"step[1].period": 7}},
            client,
            ON_VARIATIONS,
        )
    assert refused.value.error_code == "unexpected_response"


def test_settings_on_a_file_pair_are_refused():
    with pytest.raises(KeelError) as refused:
        _run(
            "keel_strategy_diff",
            {"ref_a": SOURCE, "ref_b": VARIED, "settings_a": {"step[1].period": 7}},
            Recorder(),
            ON_VARIATIONS,
        )
    assert refused.value.error_code == "usage_error"


def test_a_file_pair_never_reads_the_switch(no_switch_read):
    out = diff_tool._handler({"ref_a": SOURCE, "ref_b": VARIED}, _ctx(Recorder()))
    assert out.to_envelope()["mode"] == "file"


# ── keel_strategy_get ──────────────────────────────────────────────────────────────────────────────────────

CARD = {
    "ref": f"{SID}@HEAD",
    "kind": "version",
    "stage": "on_paper",
    "books": ["dep_01hzzzzzzzzzzzzzzzzzzzzzzz"],
    "had_book": True,
    "family": f"fam:{OTHER}",
    "forked_from": OTHER,
    "library": None,
    "clock": "1d",
    "coin_rule": "top_volume 30",
    "components": ["PriceDataLoader", "ROC"],
    "shape": "r1-0123456789ab",
    "identity": {"computation": "r1-c", "form": "r1-f", "shape": "r1-s"},
}


def _get_client(card=CARD):
    return Recorder(
        gets={f"/v1/strategies/{SID}": {"strategy_id": SID, "name": "x"}},
        posts={"/v1/get": card if isinstance(card, Exception) else {"cards": [card]}},
    )


def test_off_get_reads_no_card():
    for state in (OFF, ON_ELSEWHERE):
        client = _get_client()
        out = _run("keel_strategy_get", {"strategy_id": SID, "skip_readiness": True}, client, state)
        assert "/v1/get" not in client.paths()
        assert "stage" not in out and "family" not in out


def test_get_says_where_the_strategy_stands():
    client = _get_client()
    out = _run("keel_strategy_get", {"strategy_id": SID, "skip_readiness": True}, client, ON_FIND)
    body, _ = client.sent("POST", "/v1/get")
    assert body == {"refs": [f"{SID}@HEAD"]}
    assert out["stage"] == "on_paper"
    assert out["books"] == CARD["books"]
    assert out["family"] == {"ref": f"fam:{OTHER}", "forked_from": OTHER, "library": None}
    assert out["parts"]["components"] == ["PriceDataLoader", "ROC"]
    assert out["parts"]["identity"]["form"] == "r1-f"


def test_a_failed_card_read_never_fails_the_get():
    client = _get_client(KeelError("boom"))
    out = _run("keel_strategy_get", {"strategy_id": SID, "skip_readiness": True}, client, ON_FIND)
    assert "boom" in out["standing_error"]
    assert out["recent_runs"] == []


# ── keel_strategy_fork, keel_library_fork ─────────────────────────────────────────────────────────────────

NEW = "str_01hzzzzzzzzzzzzzzzzzzzzzzc"


def test_off_a_fork_reads_no_card():
    for state in (OFF, ON_ELSEWHERE):
        client = Recorder(posts={f"/v1/strategies/{SID}/fork": {"strategy_id": NEW, "name": "x"}})
        out = _run("keel_strategy_fork", {"source": SID, "present": "receipt"}, client, state)
        assert "/v1/get" not in client.paths()
        assert "family" not in out and "carried" not in out


def test_a_fork_of_your_own_strategy_is_in_its_family():
    card = {
        "ref": NEW,
        "kind": "strategy",
        "family": f"fam:{SID}",
        "forked_from": SID,
        "library": None,
    }
    client = Recorder(
        posts={
            f"/v1/strategies/{SID}/fork": {
                "strategy_id": NEW,
                "name": "x (Fork)",
                "forked_from_version_hash": "abc123",
            },
            "/v1/get": {"cards": [card]},
        }
    )
    out = _run("keel_strategy_fork", {"source": SID}, client, ON_FIND)
    assert out["family"] == {"ref": f"fam:{SID}", "new": False, "forked_from": SID, "library": None}
    assert out["carried"] == {"source": SID, "version_hash": "abc123", "name": "x (Fork)"}
    assert "backtests" in out["not_carried"]


def test_a_library_fork_starts_a_family_that_records_its_source(monkeypatch):
    monkeypatch.setattr(library_tool, "_created_via", lambda: "mcp")
    card = {
        "ref": NEW,
        "kind": "strategy",
        "family": f"fam:{NEW}",
        "forked_from": None,
        "library": "btc-trend",
    }
    client = Recorder(
        posts={
            "/v1/library/btc-trend/fork": {
                "strategy_id": NEW,
                "name": "BTC trend",
                "source_slug": "btc-trend",
                "entry_version": "2026-12-01",
                "variant_id": "default",
                "applied": [],
            },
            "/v1/get": {"cards": [card]},
        }
    )
    out = _run("keel_library_fork", {"slug": "btc-trend"}, client, ON_FIND)
    assert out["family"]["new"] is True
    assert out["family"]["library"] == "btc-trend"
    assert out["carried"]["source"] == "keel/btc-trend"
    assert "settings" not in out["carried"]


def test_a_save_of_settings_asks_for_the_hint_and_relays_it_once_served(validator, knows_similar):
    """The variation route serves the hint once handoffs/D3.md's lines land; until then the query is
    ignored there and nothing is relayed (`test_off_a_save_is_todays` holds the off half)."""
    answer = _variation_answer(
        saved=True,
        version={"ref": f"{SID}@4", "version": 4, "commit_id": "cmt_4"},
        strategy={"strategy_id": SID, "current_sequence": 4},
        similar=HINT,
    )
    both = _toolsets.Level1State(on=True, capabilities=frozenset({"variations", "similar"}))
    client = _variation_client(answer)
    out = _run(
        "keel_strategy_compose",
        {"strategy_id": SID, "settings": {"step[1].period": 30}},
        client,
        both,
    )
    _, params = client.sent("POST", VARIATIONS)
    assert params == {"include": "similar"}
    assert out["similar"] == HINT
    client = _variation_client(answer)
    out = _run(
        "keel_strategy_compose",
        {"strategy_id": SID, "settings": {"step[1].period": 30}},
        client,
        ON_VARIATIONS,
    )
    assert client.sent("POST", VARIATIONS)[1] == {}
    assert "similar" not in out
