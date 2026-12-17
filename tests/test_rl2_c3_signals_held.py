"""Lane C3 of round L2: L2-51 (T22), a strategy search says what signals it left out (level 1 on)."""

from __future__ import annotations

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets


_bootstrap()
ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))


# ── L2-51 (T22): a strategy search says what signals it left out ──


class _SearchClient:
    """keel-api's strategies list: strategies by default, the account's signals with kind=signal."""

    def __init__(self, signals):
        self.signals = signals
        self.calls: list[dict] = []

    def get(self, path, **params):
        assert path == "/v1/strategies", path
        self.calls.append(params)
        if params.get("kind") == "signal":
            return {"data": self.signals, "pagination": {"has_more": False, "cursor": None}}
        return {
            "data": [
                {
                    "strategy_id": "str_a",
                    "name": "BTC trend",
                    "kind": "strategy",
                    "current_sequence": 2,
                }
            ],
            "pagination": {"has_more": False, "cursor": None},
        }


def _search(client, state, query="carry"):
    from keel.tools.outcomes._base import ToolContext

    with _toolsets.level1_context(state):
        return (
            OUTCOMES["keel_strategy_search"]
            .handler({"query": query}, ToolContext(api_client=client))
            .to_envelope()
        )


def test_a_search_on_an_account_with_a_saved_signal_names_it():
    client = _SearchClient([{"strategy_id": "str_s", "name": "carry 7d", "kind": "signal"}])
    out = _search(client, ON)
    assert out["words"] == (
        "This account also holds 1 signal matching 'carry', which this list leaves out: "
        'keel_research_get(library="mine") lists them.'
    )
    assert out["more"] == [
        {"tool": "keel_research_get", "args": {"library": "mine"}, "adds": "this account's signals"}
    ]
    assert client.calls[1] == {"kind": "signal", "limit": 20, "search": "carry"}
    assert len(out["results"]) == 1  # the list itself is unchanged


def test_no_signal_no_line_and_off_no_read():
    out = _search(_SearchClient([]), ON)
    assert "words" not in out and "more" not in out
    client = _SearchClient([{"strategy_id": "str_s", "name": "carry 7d", "kind": "signal"}])
    out = _search(client, _toolsets.LEVEL1_OFF)
    assert "words" not in out and len(client.calls) == 1  # off: today's one read
