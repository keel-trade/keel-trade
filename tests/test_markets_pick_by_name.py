"""A market by its name in a pick (agent-surface-quality Q6; report N §2.4).

``pick`` with ``gold``, ``nvda`` and ``bitcoin`` resolved none of them: each was dropped while the right market sat
in the warning ("did you mean xyz:GOLD?"). keel-api now serves each unknown symbol's one did-you-mean as data
(``suggestions``); the read asks once more with those markets and says what it read each name as (``applied``).

SEED (reversed by reversing the edit): ``_applicable`` returning ``{}`` -> the name arm reds (one call, the names
dropped); the no-suggestion control stays green.

F4 (staging verification, 2026-12-21): a pick of names ONLY (``["gold"]``, ``["bitcoin"]``) is refused whole by the
service (UNIVERSE_NOTHING_TRADEABLE, each name's did-you-mean in its ``symbols`` block) and was answered with that
refusal and ``next_call: null``; it now asks once more with the suggestions when every name has one, and otherwise
stays the refusal with a ready call. A name whose market was already named ("bitcoin" beside "BTC") was left in the
pick, so the answer said "Dropped bitcoin — … did you mean BTC?" while holding BTC; it is now read as BTC.
SEED (run 2026-12-21, reversed by reversing the exact edit): ``_refusal_applicable`` returning ``{}`` -> the two
names-only arms red (the refusal raised, one call); the ready-call arms and the other-refusal control stay green.
``_applicable`` back to ``hints[sym] not in named`` -> the already-named arm reds (bitcoin re-asked).
"""

from __future__ import annotations

import json

import pytest
from keel.errors import KeelError, translate_http_error
from keel.tools.outcomes.markets import LIST_CLASSES, read_pick


class _Client:
    def __init__(self, answers):
        self.answers = list(answers)
        self.bodies = []

    def post(self, path, json=None, **_kw):
        assert path == "/v1/universe/resolve"
        self.bodies.append(json)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _nothing_tradeable(listing: dict[str, str | None]) -> KeelError:
    """keel-api's 422 for a named pick with nothing Keel trades (``UniverseNothingTradeable.to_dict``), through the
    SDK's one HTTP error reader, as the client raises it."""
    body = {
        "detail": {
            "code": "UNIVERSE_NOTHING_TRADEABLE",
            "message": "None of the requested symbols can be traded on Keel, so this universe would be empty.",
            "symbols": {
                sym: {"status": "unknown", "suggestion": hint} for sym, hint in listing.items()
            },
        }
    }
    return translate_http_error(422, json.dumps(body))


def test_a_name_is_read_as_its_market_and_says_so():
    first = {
        "resolved": ["BTC"],
        "dropped": ["gold", "bitcoin"],
        "suggestions": {"gold": "xyz:GOLD", "bitcoin": "BTC"},
        "warnings": ["gold: unknown, did you mean xyz:GOLD?"],
    }
    second = {"resolved": ["xyz:GOLD", "BTC"], "count": 2}
    client = _Client([first, second])
    out = read_pick(
        client,
        {"pick": {"mode": "manual", "symbols": ["gold", "BTC", "bitcoin"]}},
        tool="keel_find",
    )
    # bitcoin's market is already named: bitcoin is read as it, and BTC is asked for once (F4)
    assert client.bodies[1]["symbols"] == ["xyz:GOLD", "BTC"]
    assert out["applied"] == {"gold": "xyz:GOLD", "bitcoin": "BTC"}
    assert out["applied_note"] == "'gold' was read as xyz:GOLD, 'bitcoin' as BTC."
    assert out["coins"] == ["xyz:GOLD", "BTC"] and out["count"] == 2


def test_a_name_whose_market_is_named_is_never_said_dropped():
    first = {
        "resolved": ["BTC"],
        "dropped": ["bitcoin"],
        "suggestions": {"bitcoin": "BTC"},
        "resolution_note": "Dropped bitcoin — unknown symbol, did you mean BTC?",
    }
    client = _Client([first, {"resolved": ["BTC"], "count": 1}])
    out = read_pick(
        client, {"pick": {"mode": "manual", "symbols": ["BTC", "bitcoin"]}}, tool="keel_find"
    )
    assert client.bodies[1]["symbols"] == ["BTC"]
    assert out["applied"] == {"bitcoin": "BTC"}
    assert "resolution_note" not in out and "dropped" not in out
    assert out["coins"] == ["BTC"]


def test_names_only_are_all_applied():
    first = {"resolved": [], "dropped": ["bitcoin"], "suggestions": {"bitcoin": "BTC"}}
    client = _Client([first, {"resolved": ["BTC"]}])
    out = read_pick(client, {"pick": {"mode": "manual", "symbols": ["bitcoin"]}}, tool="keel_find")
    assert client.bodies[1]["symbols"] == ["BTC"] and out["applied"] == {"bitcoin": "BTC"}


def test_control_no_suggestion_is_one_call_and_no_note():
    client = _Client([{"resolved": ["BTC"], "dropped": ["zzz"]}])
    out = read_pick(
        client, {"pick": {"mode": "manual", "symbols": ["BTC", "zzz"]}}, tool="keel_find"
    )
    assert len(client.bodies) == 1 and "applied" not in out


@pytest.mark.parametrize(("name", "market"), [("gold", "xyz:GOLD"), ("bitcoin", "BTC")])
def test_a_pick_of_one_name_is_read_as_its_market(name, market):
    client = _Client([_nothing_tradeable({name: market}), {"resolved": [market], "count": 1}])
    out = read_pick(client, {"pick": {"mode": "manual", "symbols": [name]}}, tool="keel_find")
    assert len(client.bodies) == 2 and client.bodies[1]["symbols"] == [market]
    assert out["coins"] == [market] and out["applied"] == {name: market}
    assert out["applied_note"] == f"{name!r} was read as {market}."


def test_names_only_each_with_a_suggestion_are_all_read():
    refusal = _nothing_tradeable({"gold": "xyz:GOLD", "bitcoin": "BTC"})
    client = _Client([refusal, {"resolved": ["xyz:GOLD", "BTC"], "count": 2}])
    out = read_pick(
        client,
        {"pick": {"mode": "manual", "symbols": ["gold", "bitcoin"]}, "as_of": "2026-12-01"},
        tool="keel_find",
    )
    assert client.bodies[1]["symbols"] == ["xyz:GOLD", "BTC"]
    assert client.bodies[1]["as_of"] == client.bodies[0]["as_of"]  # the same instant
    assert out["applied"] == {"gold": "xyz:GOLD", "bitcoin": "BTC"}


def test_a_name_with_no_suggestion_stays_a_refusal_with_a_ready_call():
    client = _Client([_nothing_tradeable({"gold": "xyz:GOLD", "qqqzz": None})])
    with pytest.raises(KeelError) as caught:
        read_pick(
            client, {"pick": {"mode": "manual", "symbols": ["gold", "qqqzz"]}}, tool="keel_find"
        )
    err = caught.value
    assert len(client.bodies) == 1  # nothing guessed
    assert err.error_code == "UNIVERSE_NOTHING_TRADEABLE"
    assert err.next_call["tool"] == "keel_find"
    assert err.next_call["args"] == {
        "question": "markets",
        "pick": {"mode": "manual", "symbols": ["xyz:GOLD"]},
    }
    assert "'gold' as xyz:GOLD" in err.next_call["reason"] and "'qqqzz'" in err.next_call["reason"]


def test_no_suggestion_at_all_is_a_refusal_whose_ready_call_lists_the_markets():
    client = _Client([_nothing_tradeable({"qqqzz": None})])
    with pytest.raises(KeelError) as caught:
        read_pick(client, {"pick": {"mode": "manual", "symbols": ["qqqzz"]}}, tool="keel_markets")
    assert caught.value.next_call["tool"] == "keel_markets"
    assert caught.value.next_call["args"] == {"asset_classes": list(LIST_CLASSES)}


def test_control_another_refusal_is_raised_as_it_is():
    other = translate_http_error(
        422,
        json.dumps({"detail": {"code": "INVALID_UNIVERSE", "message": "top_n must be positive."}}),
    )
    client = _Client([other])
    with pytest.raises(KeelError) as caught:
        read_pick(client, {"pick": {"mode": "top_volume", "top_n": 0}}, tool="keel_find")
    assert caught.value is other and caught.value.next_call is None and len(client.bodies) == 1
