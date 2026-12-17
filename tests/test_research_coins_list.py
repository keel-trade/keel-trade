"""Q-8741: a study's coins may be sent as a list of names, which keel-api reads as those coins chosen by hand.

Agents hand-wrote ``coins`` as a whole ``Coins(...)`` call and were refused for its shape (STUDY_SYNTAX,
STUDY_COINS_HOW_MISSING, prod 2026-11-20..12-02). keel-api's template form now takes ``coins`` as a list of names
too, writes ``Coins([...], chosen=ByHand())`` and says so in the plan (``research_backend.template_shorthand``). Here:
the tool schema declares both shapes, the MCP signature admits both (``_json_type_to_py``'s union arm, Q-8739), a
list reaches keel-api as that list, text as typed; the CLI's ``--coins`` is text, so a JSON list written as text is
sent as the list (``research_plan.plan_body``, as its ``--costs`` JSON object is). Nothing else is guessed: text that
is not a JSON list of names goes as typed, and keel-api judges it as before.

SEEDS (each reversed by reversing the edit, files sha-identical after; recorded in the commit body):
- the schema's array branch replaced by a second string branch: the two MCP list arms and the schema arm red
  (FastMCP refuses the list); the text arms stay green.
- ``plan_body``'s list read dropped: the two text-list arms red; the as-typed controls stay green.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes.research_plan import plan_body

from tests.test_mcp_argument_shape import _call, _envelope


SUBJECT = 'Strategy("str_abc@3")'


def _sent(sent: list) -> dict:
    (request,) = [s for s in sent if s[1] == "/v1/research/plans"]
    return request[2]["json"]


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_a_list_of_coins_reaches_keel_api_as_that_list(tool) -> None:
    result, sent = _call(
        tool, {"template": "check", "subjects": [SUBJECT], "coins": ["BTC", "ETH"]}
    )
    assert _sent(sent)["coins"] == ["BTC", "ETH"]
    assert _envelope(result).get("code") != "usage_error"


@pytest.mark.parametrize("tool", ["keel_research_plan", "keel_research_run"])
def test_coins_text_is_sent_as_typed(tool) -> None:
    for text in ('Coins(["BTC", "ETH"], chosen=ByHand())', 'Coins(["BTC", "ETH"])'):
        _result, sent = _call(tool, {"template": "check", "subjects": [SUBJECT], "coins": text})
        assert _sent(sent)["coins"] == text


def test_a_value_of_neither_shape_is_still_refused_before_keel_api() -> None:
    result, sent = _call(
        "keel_research_plan", {"template": "check", "subjects": [SUBJECT], "coins": 12345}
    )
    assert sent == [] and _envelope(result)["code"] == "usage_error"


def test_the_schema_declares_both_shapes() -> None:
    from keel.tools.outcomes._output_schemas import RESEARCH_INPUT_SCHEMAS

    for tool in ("keel_research_plan", "keel_research_run"):
        coins = RESEARCH_INPUT_SCHEMAS[tool]["properties"]["coins"]
        assert [b["type"] for b in coins["oneOf"]] == ["string", "array"]
        assert coins["oneOf"][1]["items"]["type"] == "string" and coins["oneOf"][1]["minItems"] == 1


@pytest.mark.parametrize(
    ("typed", "sent"),
    [
        ('["BTC", "ETH"]', ["BTC", "ETH"]),  # the CLI's --coins, a JSON list as text
        (' ["BTC"]', ["BTC"]),
        ("[BTC, ETH]", "[BTC, ETH]"),  # not JSON: as typed, refused by keel-api in its words
        ("[]", "[]"),  # no names: as typed
        ('["BTC", 3]', '["BTC", 3]'),  # not names: as typed
        ('Coins(["BTC"], chosen=ByHand())', 'Coins(["BTC"], chosen=ByHand())'),
    ],
)
def test_the_cli_text_list_is_read_as_the_list_and_nothing_else_is(typed, sent) -> None:
    assert plan_body({"template": "check", "subjects": [SUBJECT], "coins": typed})["coins"] == sent
