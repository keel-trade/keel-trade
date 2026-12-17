"""Hosted keel_backtest_compare with `members` (round 3d item 3D-13; walks a1, a2, b1).

The hosted server builds its tools once, with the reviewed definitions, so its per-call checks held every caller to
the reviewed schema: `backtest_ids` required, two at least. A caller served the NEW definitions was published a
schema where `members` stands in for `backtest_ids` (`backtest_compare.level1_compare_schema`), and every call with
`members` alone was refused "missing required argument(s): backtest_ids"; with `members` and one id, "`backtest_ids`
takes at least 2 item(s)".

- The per-call required check: `_base.LISTED_REQUIRED_UNLESS_LEVEL1` has a row for compare (`members` stands in for
  `backtest_ids`), read by `listed_required_now` for a NEW caller on the listed profile only.
- The bounds check (`_declared_bounds`) reads the schema as this caller is served it: the level 1 view of the
  profile's schema, laid over it. Off, the reviewed definitions, or a service without `comparable`: today's schema,
  so today's refusals.

No description text changes (QD-85). Every arm builds no network request (the suite's airlock).
"""

from __future__ import annotations

import json

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from keel.tools.outcomes._base import listed_required_now
from keel.tools.outcomes._declared_bounds import enforce_declared_bounds


_bootstrap()

TOOL = "keel_backtest_compare"
NEW = _toolsets.Level1State(
    on=True, capabilities=frozenset({"comparable"}), hosted_definitions="new"
)
REVIEWED = _toolsets.Level1State(on=True, capabilities=frozenset({"comparable"}))
NEW_WITHOUT_COMPARABLE = _toolsets.Level1State(
    on=True, capabilities=frozenset({"find"}), hosted_definitions="new"
)
OFF = _toolsets.LEVEL1_OFF
NOT_NEW = [OFF, REVIEWED, NEW_WITHOUT_COMPARABLE]
NOT_NEW_IDS = ["off", "reviewed", "new-without-comparable"]


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setenv(_toolsets.SERVER_PROFILE_ENV, "listed")


@pytest.fixture
def full(monkeypatch):
    monkeypatch.delenv(_toolsets.SERVER_PROFILE_ENV, raising=False)


def _reached(monkeypatch):
    """Stub the read together so a call that passes every check is seen, and nothing is sent."""
    from keel.tools.outcomes import backtest_compare

    def reached(*_args, **_kwargs):
        raise KeelError("reached the read together", error_code="usage_error", exit_code=2)

    monkeypatch.setattr(backtest_compare, "_together", reached)


def _hosted_call(state, **kwargs) -> dict:
    """One call through the hosted adapter's handler, built the way the hosted server builds it (once, with the
    reviewed definitions: level 1 off at build), then called by a caller in ``state``."""
    from keel.tools.outcomes._mcp_adapter import _make_handler

    with _toolsets.level1_context(OFF):
        handler = _make_handler(OUTCOMES[TOOL], frozenset({"always", "backtest"}))
    with _toolsets.level1_context(state):
        return json.loads(handler(**kwargs))


# ── The per-call required check ────────────────────────────────────────────────────────────────────────────────


def test_the_compare_row_names_members_as_the_stand_in():
    from keel.tools.outcomes._base import LISTED_REQUIRED_UNLESS_LEVEL1

    assert LISTED_REQUIRED_UNLESS_LEVEL1[TOOL] == {"backtest_ids": ("members",)}
    # Compare declares no listed schema of its own: the listed profile serves its shared schema.
    listed_schema = OUTCOMES[TOOL].listed_input_schema or OUTCOMES[TOOL].input_schema
    assert listed_schema["required"] == ["backtest_ids"]
    assert listed_schema["properties"]["members"]["x-level1"] == "comparable"


def test_a_new_call_with_members_is_not_held_to_backtest_ids(listed):
    with _toolsets.level1_context(NEW):
        assert listed_required_now(TOOL, ["backtest_ids"], {"members": ["paper"]}) == set()
        assert listed_required_now(TOOL, ["backtest_ids"], {"members": None}) == {"backtest_ids"}
        assert listed_required_now(TOOL, ["backtest_ids"], {}) == {"backtest_ids"}


@pytest.mark.parametrize("state", [OFF, REVIEWED], ids=["off", "reviewed"])
def test_every_other_caller_is_held_to_backtest_ids(listed, state):
    with _toolsets.level1_context(state):
        assert listed_required_now(TOOL, ["backtest_ids"], {"members": ["paper"]}) == {
            "backtest_ids"
        }


def test_new_without_comparable_is_refused_by_the_guard_not_sent(listed, monkeypatch):
    """A NEW caller whose service does not list `comparable` is relieved of `backtest_ids` as the compose row is,
    and its `members` is then refused by `level1_guard` in its own words, before any request."""
    _reached(monkeypatch)
    envelope = _hosted_call(NEW_WITHOUT_COMPARABLE, members=["paper"])
    assert envelope["message"] != "reached the read together"
    assert "not supported by this Keel service" in envelope["message"], envelope["message"]


def test_hosted_members_alone_reaches_the_handler(listed, monkeypatch):
    """Red before: "missing required argument(s): backtest_ids" (a1 h-w20-01, a2 h-14, b1 h-17-01)."""
    _reached(monkeypatch)
    envelope = _hosted_call(NEW, members=["paper"])
    assert "missing required" not in envelope["message"], envelope["message"]
    assert envelope["message"] == "reached the read together"


def test_hosted_members_and_one_id_reaches_the_handler(listed, monkeypatch):
    """Red before: "`backtest_ids` takes at least 2 item(s) (got 1)" (a1 h-w20-03, a2 h-15)."""
    _reached(monkeypatch)
    envelope = _hosted_call(NEW, members=["dep_1"], backtest_ids=["btr_1"])
    assert "at least 2" not in envelope["message"], envelope["message"]
    assert envelope["message"] == "reached the read together"


def test_hosted_off_members_alone_is_refused_as_today(listed, monkeypatch):
    """Off: the required check fires first, in today's words."""
    _reached(monkeypatch)
    envelope = _hosted_call(OFF, members=["paper"])
    assert "missing required argument(s): backtest_ids" in envelope["message"]


def test_hosted_reviewed_members_alone_is_refused_as_today(listed, monkeypatch):
    _reached(monkeypatch)
    envelope = _hosted_call(REVIEWED, members=["paper"])
    assert "missing required argument(s): backtest_ids" in envelope["message"]


# ── The item-count check reads the schema this caller is served ──────────────────────────────────────────────────


def test_bounds_new_listed_take_one_id_with_members(listed):
    with _toolsets.level1_context(NEW):
        enforce_declared_bounds(OUTCOMES[TOOL], {"members": ["dep_1"], "backtest_ids": ["btr_1"]})


def test_bounds_full_profile_level1_on_take_one_id_with_members(full):
    """The CLI and the local server: the same schema the caller is published (minItems 1 while `members` is)."""
    with _toolsets.level1_context(
        _toolsets.Level1State(on=True, capabilities=frozenset({"comparable"}))
    ):
        enforce_declared_bounds(OUTCOMES[TOOL], {"members": ["dep_1"], "backtest_ids": ["btr_1"]})


@pytest.mark.parametrize("state", NOT_NEW, ids=NOT_NEW_IDS)
def test_bounds_every_other_listed_caller_refuses_one_id_as_today(listed, state):
    with _toolsets.level1_context(state), pytest.raises(KeelError) as raised:
        enforce_declared_bounds(OUTCOMES[TOOL], {"backtest_ids": ["btr_1"]})
    assert raised.value.error_code == "argument_out_of_range"
    assert str(raised.value).startswith("`backtest_ids` takes at least 2 item(s) (got 1).")


def test_bounds_off_full_profile_refuses_one_id_as_today(full):
    with _toolsets.level1_context(OFF), pytest.raises(KeelError) as raised:
        enforce_declared_bounds(OUTCOMES[TOOL], {"backtest_ids": ["btr_1"]})
    assert str(raised.value).startswith("`backtest_ids` takes at least 2 item(s) (got 1).")


@pytest.mark.parametrize("profile", ["listed", "full"])
def test_bounds_off_read_todays_schema_for_every_tool(monkeypatch, profile):
    """Off arm, byte for byte: for every registered tool the schema the bounds read is today's (non-vacuous: the
    tools counted, and some declare a level 1 input)."""
    from keel.tools.outcomes import _declared_bounds
    from keel.tools.outcomes._base import level1_inputs

    if profile == "listed":
        monkeypatch.setenv(_toolsets.SERVER_PROFILE_ENV, "listed")
    else:
        monkeypatch.delenv(_toolsets.SERVER_PROFILE_ENV, raising=False)
    marked = 0
    with _toolsets.level1_context(OFF):
        for tool in OUTCOMES.values():
            raw = (
                tool.listed_input_schema
                if profile == "listed" and tool.listed_input_schema is not None
                else tool.input_schema
            )
            assert json.dumps(
                _declared_bounds._effective_schema(tool), sort_keys=True
            ) == json.dumps(raw, sort_keys=True), tool.name
            marked += bool(level1_inputs(tool.input_schema))
    assert len(OUTCOMES) > 20 and marked > 0
