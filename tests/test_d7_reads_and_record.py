"""The new reads and the record tool at level 1 (tool spec T1, T4, T10, T17; lane D7).

What the lane added, each held dark by lane D1's switch:

* ``keel_find`` (``find.py``): one required ``question``; the hosted connector's one level 1 read (QD-85). Seven
  questions go to ``POST /v1/find``; ``overview``, ``get`` and ``markets`` are answered by the same code as
* ``keel_overview`` (``overview.py``), ``keel_get`` (``get.py``) and ``keel_markets`` (``markets.py``), the CLI's
  and the local server's own tools;
* ``keel_record`` (``record.py``): one append-only record, the hosted connector's one level 1 write;
* ``keel_strategy_notes_add``'s level 1 input ``about``: the note is written into the one list of records.

Every arm drives the real handler (through the tool's level 1 guard, ``TOOL.handler``) over a recording client; no
arm talks to a network. Each refusal arm asserts that no request was made.

Seeded (2026-12-14, each reverted by reversing the edit): see ``handoffs/D7.md``.
"""

from __future__ import annotations

import ast
import importlib
import sys
from pathlib import Path

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _toolsets
from keel.tools.outcomes._base import ToolContext


MODULES = {
    "keel_get": "keel.tools.outcomes.get_by_ref",
    "keel_overview": "keel.tools.outcomes.overview",
    "keel_markets": "keel.tools.outcomes.markets",
    "keel_record": "keel.tools.outcomes.record",
    "keel_find": "keel.tools.outcomes.find",
}
ALL = frozenset({"find", "overview", "records"})
ON = _toolsets.Level1State(on=True, capabilities=ALL)
ON_NO_OVERVIEW = _toolsets.Level1State(on=True, capabilities=frozenset({"find", "records"}))
ON_NO_RECORDS = _toolsets.Level1State(on=True, capabilities=frozenset({"find", "overview"}))
OFF = _toolsets.LEVEL1_OFF
WT = Path(__file__).resolve().parents[4]
#: A refusal before any request: the tool's own (usage_error) or the declared bound's (argument_out_of_range).
REFUSED = {"usage_error", "argument_out_of_range"}


@pytest.fixture(scope="module")
def tools():
    """The five modules, as the coordinator's bootstrap lines will import them. Until those lines land each is
    imported here and taken back out afterwards (``OUTCOMES``, the level 1 declarations, ``sys.modules``)."""
    added = []
    for name, module in MODULES.items():
        if module in sys.modules:
            continue
        assert name not in OUTCOMES
        importlib.import_module(module)
        added.append((name, module))
    try:
        yield {name: OUTCOMES[name] for name in MODULES}
    finally:
        for name, module in added:
            OUTCOMES.pop(name, None)
            _toolsets._LEVEL1_DECLARED.pop(name, None)
            sys.modules.pop(module, None)


class Client:
    """Records every call; answers each path from ``answers`` (a value, or a callable of the call)."""

    def __init__(self, answers):
        self.answers = answers
        self.calls: list[tuple] = []

    def _answer(self, method, path, payload):
        self.calls.append((method, path, payload))
        answer = self.answers[(method, path)]
        return answer(payload) if callable(answer) else answer

    def get(self, path, **params):
        return self._answer("GET", path, params)

    def post(self, path, json=None, **params):
        return self._answer("POST", path, json)


def call(tool, args, client, state=ON):
    with _toolsets.level1_context(state):
        return tool.handler(args, ToolContext(api_client=client)).to_envelope()


# ── The declarations ───────────────────────────────────────────────────────────────────────────────────────────


def test_each_tool_is_declared_as_the_spec_says(tools):
    expect = {
        "keel_find": (("find",), "find", True, "backtest.research.read"),
        "keel_get": (("get",), "find", True, "backtest.research.read"),
        "keel_overview": (("overview",), "overview", True, "backtest.research.read"),
        "keel_markets": (("markets",), None, True, "strategy.read"),
        "keel_record": (("record",), "records", False, "backtest.research.update"),
    }
    assert set(tools) == set(expect)
    for name, (cli_path, capability, read, action) in expect.items():
        tool = tools[name]
        assert tool.cli_path == cli_path, name
        assert tool.level1 == _toolsets.Level1(capability), name
        assert tool.level1.local_only is False, name
        assert tool.annotations["readOnlyHint"] is read, name
        assert tool.annotations["destructiveHint"] is False, name
        assert tool.required_action == action, name
    assert tools["keel_record"].rate_tier == "mutation"
    assert tools["keel_record"].annotations["idempotentHint"] is False


def test_off_every_tool_is_refused_before_any_request(tools):
    for name, tool in tools.items():
        client = Client({})
        with pytest.raises(KeelError) as refused:
            call(
                tool,
                {"question": "facets", "kind": "finding", "refs": ["str_x"]},
                client,
                state=OFF,
            )
        assert refused.value.error_code == "tool_not_found", name
        assert refused.value.detail["reason"] == "level1_off", name
        assert client.calls == [], name


def test_the_record_tool_is_off_where_records_is_not_listed(tools):
    client = Client({})
    with pytest.raises(KeelError) as refused:
        call(tools["keel_record"], {"kind": "finding"}, client, state=ON_NO_RECORDS)
    assert refused.value.detail["reason"] == "level1_off"
    assert client.calls == []


def test_the_hosted_descriptions_name_facts_and_fit_the_floor(tools):
    from keel.tools.outcomes import find, record

    from tests.test_listed_screens import DESCRIPTION_MAX_CHARS
    from tests.test_policy_scan import FORBIDDEN_TEXT_RE

    for text in (find.LISTED_DESCRIPTION, record.LISTED_DESCRIPTION):
        assert 200 <= len(text) <= DESCRIPTION_MAX_CHARS
        lowered = text.lower()
        # ASQ-7 (2026-12-21): "Use this when …" is the directories' own shape, so "use when" left this list; the
        # money words are the hosted copy law's (ASQ-8: "funding" and "trading" pass, "fund" and "trade" do not).
        for word in ("ask the user", "should", "must"):
            assert word not in lowered, word
        assert not FORBIDDEN_TEXT_RE.search(text), FORBIDDEN_TEXT_RE.search(text)
    # keel_find's hosted copy names all ten questions (tool spec §3.2: "the description names all seven").
    for question in find.QUESTIONS:
        assert question in find.LISTED_DESCRIPTION, question
    assert (
        "sets a strategy aside or retires it changes the stage Keel shows"
        in record.LISTED_DESCRIPTION
    )
    assert "sets a strategy aside or retires it changes the stage Keel shows" in record.DESCRIPTION
    assert record.INPUT_SCHEMA["properties"]["fact"]["description"] == (
        "One short fact about the thing, at most 500 characters: a measure and a threshold, for example. Not a "
        "transcript, not what was said, not reasoning."
    )
    # No repeat-safe key: keel-api's write takes none (handoffs/C1.md §10).
    assert not {"idempotency_key", "client_reference", "key"} & set(
        record.INPUT_SCHEMA["properties"]
    )


# ── keel_get ──────────────────────────────────────────────────────────────────────────────────────────────────


GET_ANSWER = {
    "cards": [
        {
            "ref": "str_a@3",
            "kind": "version",
            "name": "Momentum BTC",
            "at": "2026-12-01T10:00:00+00:00",
        },
        {"ref": "dep_x", "found": False, "why": "not_found", "detail": "Nothing you can read."},
    ],
    "asked": 2,
    "found": 1,
}


def test_get_reads_the_cards_in_the_order_asked(tools):
    client = Client({("POST", "/v1/get"): GET_ANSWER})
    out = call(tools["keel_get"], {"refs": [" str_a@3 ", "dep_x"]}, client)
    assert client.calls == [("POST", "/v1/get", {"refs": ["str_a@3", "dep_x"]})]
    assert [c["ref"] for c in out["cards"]] == ["str_a@3", "dep_x"]
    assert out["asked"] == 2 and out["found"] == 1
    assert out["words"] == "Not read: dep_x (not_found)."


def test_get_takes_one_reference_as_a_string(tools):
    one = {"cards": [GET_ANSWER["cards"][0]], "asked": 1, "found": 1}
    client = Client({("POST", "/v1/get"): one})
    out = call(tools["keel_get"], {"refs": "str_a@3"}, client)
    assert client.calls[0][2] == {"refs": ["str_a@3"]}
    assert out["found"] == 1 and "words" not in out


@pytest.mark.parametrize("refs", [[], ["  "], [f"str_{i}" for i in range(26)], ["x" * 4097]])
def test_get_refuses_what_the_route_would_before_any_request(tools, refs):
    client = Client({})
    with pytest.raises(KeelError) as refused:
        call(tools["keel_get"], {"refs": refs}, client)
    assert refused.value.error_code in REFUSED
    assert client.calls == []


def test_get_refuses_an_answer_whose_cards_do_not_match_the_ask(tools):
    client = Client({("POST", "/v1/get"): {"cards": [], "asked": 0, "found": 0}})
    with pytest.raises(KeelError) as refused:
        call(tools["keel_get"], {"refs": ["str_a"]}, client)
    assert refused.value.error_code == "invalid_response"


# ── keel_overview ─────────────────────────────────────────────────────────────────────────────────────────────


def overview_answer(_params=None):
    return {
        "schema": "keel.overview/1",
        "as_of": "2026-12-14T15:00:00+00:00",
        "max_bytes": 8192,
        "running": {
            "total": 40,
            "books": [],
            "more": {
                "count": 28,
                "list": {"question": "facets", "where": {"kind": "book", "stage": "running"}},
            },
        },
        "folded": {
            "total": 2,
            "stages": [
                {
                    "stage": "tested",
                    "count": 2,
                    "list": {"question": "facets", "where": {"stage": "tested", "had_book": False}},
                    "sittings": [
                        {
                            "sitting": "2026-12-01T10:05Z",
                            "count": 2,
                            "shapes": [
                                {
                                    "shape": "r1-9f2c1a2b3c4d",
                                    "count": 2,
                                    "list": {
                                        "question": "facets",
                                        "where": {"shape": "r1-9f2c1a2b3c4d"},
                                    },
                                    "table": {"tool": "keel_strategy_diff", "members_of": "list"},
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        "changed": {
            "since": {"applied": "last_write", "at": "2026-12-14T09:12:00+00:00", "given": None},
            "more": {"count": 0, "list": {"question": "result_exists", "config": "str_a@3"}},
        },
    }


def test_overview_serves_every_list_as_the_keel_find_call_that_makes_it(tools):
    client = Client({("GET", "/v1/overview"): overview_answer})
    out = call(tools["keel_overview"], {"since": "btr_x"}, client)
    assert client.calls == [("GET", "/v1/overview", {"since": "btr_x"})]
    assert out["running"]["more"]["list"] == {
        "tool": "keel_find",
        "args": {"question": "facets", "where": {"kind": "book", "stage": "running"}},
    }
    shape = out["folded"]["stages"][0]["sittings"][0]["shapes"][0]
    assert shape["list"]["tool"] == "keel_find" and shape["list"]["args"]["where"] == {
        "shape": "r1-9f2c1a2b3c4d"
    }
    assert shape["table"] == {
        "tool": "keel_strategy_diff",
        "members_of": "list",
    }  # not a find body: untouched
    # the service's result_exists is the tool's exists
    assert out["changed"]["more"]["list"]["args"]["question"] == "exists"
    assert out["changed"]["since"] == {
        "applied": "last_write",
        "at": "2026-12-14T09:12:00+00:00",
        "given": None,
    }


def test_overview_without_since_sends_none(tools):
    client = Client({("GET", "/v1/overview"): overview_answer})
    call(tools["keel_overview"], {}, client)
    assert client.calls == [("GET", "/v1/overview", {})]


def test_overview_refuses_an_answer_of_another_schema(tools):
    client = Client({("GET", "/v1/overview"): {"schema": "keel.brief/1"}})
    with pytest.raises(KeelError) as refused:
        call(tools["keel_overview"], {}, client)
    assert refused.value.error_code == "invalid_response"


# ── keel_find ─────────────────────────────────────────────────────────────────────────────────────────────────


def find_echo(body):
    return {"question": body["question"], "cards": [{"ref": "str_a", "kind": "strategy"}], "total": 61,
            "next_cursor": "c2"}  # fmt: skip


@pytest.mark.parametrize(
    ("args", "body"),
    [
        (
            {"question": "facets", "where": {"kind": "strategy"}},
            {"question": "facets", "where": {"kind": "strategy"}},
        ),
        ({"question": "like", "ref": "str_a@3"}, {"question": "like", "ref": "str_a@3"}),
        (
            {"question": "near", "ref": "btr_x", "limit": 5},
            {"question": "near", "ref": "btr_x", "limit": 5},
        ),
        (
            {"question": "since", "since": "2026-12-01T00:00:00+00:00"},
            {"question": "since", "since": "2026-12-01T00:00:00+00:00"},
        ),  # fmt: skip
        (
            {"question": "exists", "config": "str_a@3", "on": {"conditions_of": "btr_x"}},
            {"question": "result_exists", "config": "str_a@3", "on": {"conditions_of": "btr_x"}},
        ),  # fmt: skip
        ({"question": "tried", "ref": "str_a"}, {"question": "tried", "ref": "str_a"}),
        (
            {"question": "measures", "family": "sharpe"},
            {"question": "measures", "family": "sharpe"},
        ),
    ],
)
def test_find_sends_the_services_seven_questions_as_asked(tools, args, body):
    client = Client({("POST", "/v1/find"): find_echo})
    out = call(tools["keel_find"], args, client)
    assert client.calls == [("POST", "/v1/find", body)]
    assert out["question"] == args["question"]  # `exists`, never the service's `result_exists`
    assert out["total"] == 61 and len(out["cards"]) == 1
    assert out["next"] == {"tool": "keel_find", "args": {**args, "cursor": "c2"}}


def test_find_serves_no_next_on_the_last_page(tools):
    client = Client(
        {("POST", "/v1/find"): {"question": "near", "cards": [], "total": 0, "next_cursor": None}}
    )
    out = call(tools["keel_find"], {"question": "near", "ref": "btr_x"}, client)
    assert "next" not in out


@pytest.mark.parametrize(
    "args",
    [
        {"question": "near", "ref": "btr_x", "refs": ["str_a"]},  # an input no find question takes
        {"question": "facets", "pick": {"mode": "manual"}},
        {"question": "overview", "ref": "str_a"},  # an input overview does not take
        {"question": "get", "refs": ["str_a"], "since": "btr_x"},
        {"question": "markets", "ref": "str_a"},
        # agent-surface-quality Q5: free text alone answers the overview; with another input it is still refused
        {"question": "everything", "ref": "str_a"},
    ],
)
def test_find_refuses_an_input_its_question_does_not_take_before_any_request(tools, args):
    client = Client({})
    with pytest.raises(KeelError) as refused:
        call(tools["keel_find"], args, client)
    assert refused.value.error_code in REFUSED
    assert client.calls == []


def test_find_answers_overview_get_and_markets_with_the_same_code_as_their_tools(tools):
    client = Client(
        {
            ("GET", "/v1/overview"): overview_answer,
            ("POST", "/v1/get"): GET_ANSWER,
            ("GET", "/v1/universe/instruments"): INSTRUMENTS,
            ("POST", "/v1/universe/resolve"): RANKED,
        }
    )
    over = call(tools["keel_find"], {"question": "overview", "since": "btr_x"}, client)
    assert over["question"] == "overview" and over["schema"] == "keel.overview/1"
    assert over["running"]["more"]["list"]["tool"] == "keel_find"
    got = call(tools["keel_find"], {"question": "get", "refs": ["str_a@3", "dep_x"]}, client)
    assert (
        got["question"] == "get"
        and got["found"] == 1
        and got["words"].startswith("Not read: dep_x")
    )
    markets = call(tools["keel_find"], {"question": "markets", "limit": 2}, client)
    assert markets["question"] == "markets" and [m["symbol"] for m in markets["markets"]] == [
        "BTC",
        "ETH",
    ]
    assert markets["next"] == {
        "tool": "keel_find",
        "args": {"question": "markets", "limit": 2, "cursor": "m:2"},
    }
    assert [c[1] for c in client.calls] == [
        "/v1/overview",
        "/v1/get",
        "/v1/universe/instruments",
        "/v1/universe/resolve",
    ]


def test_find_refuses_overview_where_the_service_does_not_list_it(tools):
    client = Client({})
    with pytest.raises(KeelError) as refused:
        call(tools["keel_find"], {"question": "overview"}, client, state=ON_NO_OVERVIEW)
    assert refused.value.error_code == "usage_error"
    assert refused.value.detail == {
        "reason": "level1_input_unsupported",
        "inputs": ["question"],
        "capabilities": ["overview"],
    }
    assert client.calls == []


# ── keel_markets ──────────────────────────────────────────────────────────────────────────────────────────────


INSTRUMENTS = [
    {
        "symbol": "ETH",
        "tags": [],
        "status": "active",
        "asset_class": "crypto",
        "history_start": "2023-01-01T00:00:00",
    },
    {
        "symbol": "NEWCOIN",
        "tags": [],
        "status": "active",
        "asset_class": "crypto",
        "history_start": None,
    },
    {
        "symbol": "BTC",
        "tags": [],
        "status": "active",
        "asset_class": "crypto",
        "history_start": "2022-06-01T00:00:00",
    },
]
RANKED = {
    "resolved": ["BTC", "ETH"],
    "as_of": "2025-06-01T00:00:00+00:00",
    "rankings": {
        "BTC": {"rank": 1, "trailing_notional": 9.0e9},
        "ETH": {"rank": 2, "trailing_notional": 4.0e9},
    },
}


def test_markets_lists_volume_and_listing_day_most_traded_first(tools):
    client = Client(
        {("GET", "/v1/universe/instruments"): INSTRUMENTS, ("POST", "/v1/universe/resolve"): RANKED}
    )
    out = call(tools["keel_markets"], {"as_of": "2025-06-01", "lookback": "30d"}, client)
    assert client.calls == [
        ("GET", "/v1/universe/instruments", {"asset_classes": "crypto"}),
        (
            "POST",
            "/v1/universe/resolve",
            {
                "mode": "top_volume",
                "top_n": 200,
                "lookback": "30d",
                "as_of": "2025-06-01T00:00:00+00:00",
            },
        ),
    ]
    assert [m["symbol"] for m in out["markets"]] == ["BTC", "ETH", "NEWCOIN"]
    assert out["markets"][0] == {
        "symbol": "BTC",
        "status": "active",
        "listed_since": "2022-06-01T00:00:00",
        "volume": 9.0e9,
        "volume_rank": 1,
        "asset_class": "crypto",
    }
    assert out["markets"][2]["volume"] is None and out["markets"][2]["volume_rank"] is None
    assert out["total"] == 3 and out["ranked"] == 2 and out["next_cursor"] is None
    assert out["as_of"] == "2025-06-01T00:00:00+00:00" and out["lookback"] == "30d"


def test_markets_pages_the_list_with_a_cursor(tools):
    client = Client(
        {("GET", "/v1/universe/instruments"): INSTRUMENTS, ("POST", "/v1/universe/resolve"): RANKED}
    )
    first = call(tools["keel_markets"], {"limit": 2}, client)
    second = call(tools["keel_markets"], {"limit": 2, "cursor": first["next_cursor"]}, client)
    assert first["next_cursor"] == "m:2" and second["next_cursor"] is None
    assert [m["symbol"] for m in first["markets"] + second["markets"]] == ["BTC", "ETH", "NEWCOIN"]


def test_markets_says_so_when_the_service_serves_no_ranking(tools):
    client = Client(
        {
            ("GET", "/v1/universe/instruments"): INSTRUMENTS,
            ("POST", "/v1/universe/resolve"): {"resolved": []},
        }
    )
    out = call(tools["keel_markets"], {}, client)
    assert out["ranked"] == 0 and "does not serve the volume ranking" in out["words"]


def test_markets_reads_the_coins_a_rule_picks_as_of_a_day(tools):
    answer = {**RANKED, "count": 2, "snapshot_note": "The pool as of 2025-06-01.", "warnings": None}
    client = Client({("POST", "/v1/universe/resolve"): answer})
    pick = {"mode": "top_volume", "top_n": 2, "lookback": "7d"}
    out = call(tools["keel_markets"], {"pick": pick, "as_of": "2025-06-01T00:00:00Z"}, client)
    assert client.calls == [
        ("POST", "/v1/universe/resolve", {**pick, "as_of": "2025-06-01T00:00:00+00:00"})
    ]
    assert out["coins"] == ["BTC", "ETH"] and out["count"] == 2
    assert out["snapshot_note"] == "The pool as of 2025-06-01." and "warnings" not in out


@pytest.mark.parametrize(
    "args",
    [
        {
            "pick": {"mode": "top_volume", "top": 20}
        },  # a selector a rule does not take: the route would drop it
        {"pick": {"top_n": 20}},  # no mode
        {"pick": {"mode": "manual"}, "lookback": "30d"},  # the list's input beside a pick
        {"as_of": "June 2025"},
        {"as_of": "2025-06-01T00:00:00"},  # an instant with no zone
        {"cursor": "c2"},  # another question's cursor
        {"limit": 51},
        {"lookback": "1d"},
    ],
)
def test_markets_refuses_what_it_cannot_send_before_any_request(tools, args):
    client = Client({})
    with pytest.raises(KeelError) as refused:
        call(tools["keel_markets"], args, client)
    assert refused.value.error_code in REFUSED
    assert client.calls == []


def test_a_pick_takes_exactly_a_universe_declarations_selectors(tools):
    from keel.tools.outcomes.markets import PICK_KEYS

    source = WT / "libs" / "db" / "queries" / "universe_resolver.py"
    if not source.exists():
        pytest.skip("not in the monorepo: universe_resolver.py is not beside this SDK")
    tree = ast.parse(source.read_text())
    selectors = next(
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and getattr(node.targets[0], "id", None) == "DECLARATION_SELECTORS"
    )
    declared = {elt.value for elt in selectors.elts}
    assert len(declared) > 10  # not vacuous
    assert PICK_KEYS == declared


# ── keel_record ───────────────────────────────────────────────────────────────────────────────────────────────


def stored(body):
    record = {
        "record_id": "rec_01",
        "origin": "record",
        "kind": body["kind"],
        "about": {"kind": "version", "ref": body["about"]["ref"]} if "about" in body else None,
        "choice": body.get("choice"),
        "fact": body.get("fact"),
        "rests_on": body.get("rests_on", []),
        "author_role": "agent",
        "source": "cli",
        "created_at": "2026-12-14T10:00:00+00:00",
    }
    if "prefers" in body:
        record["about"] = {"kind": "account", "ref": None}
        record["prefers"] = body["prefers"]
    return record


def test_a_record_sends_only_what_was_given_and_says_where_it_went(tools):
    client = Client({("POST", "/v1/records"): stored})
    out = call(
        tools["keel_record"],
        {
            "kind": "finding",
            "about": " str_a@3 ",
            "fact": "Sharpe 1.3 after costs.",
            "rests_on": ("btr_x",),
        },
        client,
    )
    assert client.calls == [
        (
            "POST",
            "/v1/records",
            {
                "kind": "finding",
                "about": {"ref": "str_a@3"},
                "fact": "Sharpe 1.3 after costs.",
                "rests_on": ["btr_x"],
            },
        )
    ]
    assert out["record"]["record_id"] == "rec_01"
    assert out["where"] == "Saved on str_a@3 (version)."
    assert out["next"] == {"tool": "keel_find", "args": {"question": "get", "refs": ["rec_01"]}}


@pytest.mark.parametrize(("choice", "stage"), [("set_aside", "set aside"), ("retire", "retired")])
def test_a_decision_that_sets_aside_or_retires_says_the_stage_moved(tools, choice, stage):
    client = Client({("POST", "/v1/records"): stored})
    out = call(
        tools["keel_record"], {"kind": "decision", "about": "str_a", "choice": choice}, client
    )
    assert out["where"].endswith(f"The stage Keel shows for its strategy is now {stage}.")
    keep = call(
        tools["keel_record"], {"kind": "decision", "about": "str_a", "choice": "keep"}, client
    )
    assert "stage" not in keep["where"]  # control arm: a keep moves nothing


def test_a_preference_answers_with_the_preferences_in_force(tools):
    prefs = {
        "preferences": [{"name": "costs", "value": {"fees": 0.0005}, "record_id": "rec_01"}],
        "names": [],
    }
    client = Client({("POST", "/v1/records"): stored, ("GET", "/v1/records/preferences"): prefs})
    out = call(
        tools["keel_record"],
        {"kind": "preference", "prefers": {"name": "costs", "value": {"fees": 0.0005}}},
        client,
    )
    assert [c[1] for c in client.calls] == ["/v1/records", "/v1/records/preferences"]
    assert "about" not in client.calls[0][2]
    assert out["preferences_in_force"] == prefs["preferences"]
    assert out["where"] == "Saved on the account as the costs preference; earlier versions stay."


@pytest.mark.parametrize(
    "args",
    [
        {"kind": "finding", "about": "str_a", "fact": "x" * 501},
        {
            "kind": "finding",
            "about": "str_a",
            "fact": "f",
            "rests_on": [f"btr_{i}" for i in range(6)],
        },
        {"kind": "verdict", "about": "str_a"},  # not a kind (the declared enum refuses it)
    ],
)
def test_a_record_refuses_what_c1_would_before_any_request(tools, args):
    client = Client({})
    with pytest.raises(KeelError):
        call(tools["keel_record"], args, client)
    assert client.calls == []


def test_a_record_answer_without_an_id_is_not_read_as_written(tools):
    client = Client({("POST", "/v1/records"): {"detail": "?"}})
    with pytest.raises(KeelError) as refused:
        call(tools["keel_record"], {"kind": "finding", "about": "str_a", "fact": "f"}, client)
    assert refused.value.error_code == "invalid_response"


# ── keel_strategy_notes_add: a note on any reference ──────────────────────────────────────────────────────────


def notes_tool():
    from keel.tools.outcomes import strategy_memory

    return strategy_memory.STRATEGY_MEMORY_WRITE


MEMORY = ("POST", "/v1/strategies/str_a/memory")


def test_the_hosted_note_schema_is_todays(tools):
    tool = notes_tool()
    assert "about" in tool.input_schema["properties"]
    assert (
        "about" not in tool.listed_input_schema["properties"]
    )  # hosted: a record is keel_record (QD-85)
    # Q-11050 trimmed one sentence of the hosted level 1 copy to fit keel_backtest_cancel and keel_shares_list in
    # the budget; that trim only shortens. Agent-surface-quality (spec 01 §3, lane K1) added a second edit: when a
    # note applies and the record it is not, which lengthens the text by design (ASQ-10 raised the budget). Neither
    # brings `about` onto hosted.
    # Review C M3 (2026-12-21) added a third: the hosted text opens "Adds a note …", in the third person.
    trim, opening, when = tool.listed_level1_description
    assert opening == (
        "Add a note to a strategy's saved notes,",
        "Adds a note to a strategy's saved notes,",
    )
    assert len(trim[1]) < len(trim[0])
    assert when[1].startswith(when[0].split(". ")[0]) and "Use this when" in when[1]
    assert "`keel_record`" in when[1] and when[1].endswith("Each call appends one note;")
    assert not any("about" in new for _, new in (trim, when))


def test_off_a_note_is_todays_call(tools):
    client = Client({MEMORY: {"memory_id": "mem_1", "created_at": "t"}})
    out = call(
        notes_tool(), {"strategy_id": "str_a", "note": "Baseline Sharpe 1.1."}, client, state=OFF
    )
    assert client.calls == [
        ("POST", "/v1/strategies/str_a/memory", {"note": "Baseline Sharpe 1.1.", "role": "agent"})
    ]
    assert out["memory_id"] == "mem_1" and "record" not in out


def test_off_about_is_refused_before_any_request(tools):
    client = Client({})
    for state in (OFF, ON_NO_RECORDS):
        with pytest.raises(KeelError) as refused:
            call(
                notes_tool(),
                {"strategy_id": "str_a", "note": "n", "about": "btr_x"},
                client,
                state=state,
            )
        assert refused.value.detail["reason"] == "level1_input_unsupported"
    assert client.calls == []


def test_a_note_with_about_is_a_record_in_the_one_list(tools):
    client = Client({("POST", "/v1/records"): stored})
    out = call(
        notes_tool(),
        {"strategy_id": "str_a", "note": "Gap 12 bps on day 9.", "about": "dep_x"},
        client,
    )
    assert client.calls == [
        (
            "POST",
            "/v1/records",
            {"kind": "finding", "about": {"ref": "dep_x"}, "fact": "Gap 12 bps on day 9."},
        )
    ]
    assert out["memory_id"] == "rec_01" and out["record"]["about"]["ref"] == "dep_x"
    # control arm: the same call without `about`, level 1 on, is today's
    today = Client({MEMORY: {"memory_id": "mem_1"}})
    call(notes_tool(), {"strategy_id": "str_a", "note": "Gap 12 bps on day 9."}, today)
    assert today.calls[0][1] == "/v1/strategies/str_a/memory"


@pytest.mark.parametrize(
    "args",
    [
        {"strategy_id": "str_a", "note": "x" * 501, "about": "dep_x"},
        {"strategy_id": "str_a", "note": "n", "about": "dep_x", "role": "user"},
    ],
)
def test_a_note_that_cannot_be_a_record_is_refused_before_any_request(tools, args):
    client = Client({})
    with pytest.raises(KeelError) as refused:
        call(notes_tool(), args, client)
    assert refused.value.error_code in REFUSED
    assert client.calls == []


def test_a_record_that_does_not_echo_its_reference_is_not_read_as_written(tools):
    def no_about(body):
        return {**stored(body), "about": None}

    client = Client({("POST", "/v1/records"): no_about})
    with pytest.raises(KeelError) as refused:
        call(notes_tool(), {"strategy_id": "str_a", "note": "n", "about": "dep_x"}, client)
    assert refused.value.error_code == "unexpected_response"
