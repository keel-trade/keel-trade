"""Lane L1B, L1-18 (Q-3281): a settings-object change (a combiner's weights) is said key by key, on the card and in
the text.

The strategy card drew a dict-valued param change as ``weights [object Object] [object Object]`` on the save
receipt's row (the row draws what it is handed with ``String()``), and the opened pipeline's chip drew the whole
object as JSON, cut by the chip's width before the new value showed. The text cut the JSON at 30 characters.

Seeds (each applied by an exact edit and reversed): ``receiptHunk``'s ``fmtVal`` taken off the pair -> the receipt
arms red with ``[object Object]``; ``expandPair`` returning the whole pair -> the opened-chip arms red;
``_delta_phrase`` returning the whole-object phrase -> the text arms red. The scalar control stays green through all
three.
"""

from __future__ import annotations

import copy

import pytest

from keel.tools.outcomes import _strategy_view as sv
from tests import test_card_hosts_l3e as l3e
from tests._card_draw_r8c import build_cards, require_browser, run_check

OLD = {"momentum": 0.5, "carry": 0.5, "trend": 0.25}
NEW = {"momentum": 0.7, "carry": 0.3, "trend": 0.25}
WIDTHS = (390, 760)


def _dict_change_env() -> dict:
    env = l3e._fixture("strategy_receipt.envelope.json")
    env = copy.deepcopy(env)
    env["view"]["url"] = env["hero_url"]
    env["view"]["change"]["changed"] = [
        {
            "id": "b2",
            "component": "ROC",
            "path": [],
            "params": {"weights": {"old": OLD, "new": NEW}},
        }
    ]
    return env


def _added_dict_env() -> dict:
    """A settings object set where there was none: nothing to compare key by key, so the row says the object."""
    env = _dict_change_env()
    env["view"]["change"]["changed"][0]["params"] = {"weights": {"old": None, "new": NEW}}
    return env


def _scalar_env() -> dict:
    env = copy.deepcopy(l3e._fixture("strategy_receipt.envelope.json"))
    env["view"]["url"] = env["hero_url"]
    return env


@pytest.fixture(scope="module")
def drawn(tmp_path_factory) -> dict:
    require_browser()
    root = tmp_path_factory.mktemp("l1b-dict-change")
    cards = build_cards(root)
    cases: dict = {}
    for name, env in (("dict", _dict_change_env()), ("added", _added_dict_env()), ("scalar", _scalar_env())):
        for width in WIDTHS:
            for opened in (False, True):
                cases[f"{name}/{width}/{'open' if opened else 'row'}"] = {
                    "card": str(cards["strategy-full"]),
                    "width": width,
                    "theme": "light",
                    "host": "claude",
                    "result": l3e._result(env),
                    **({"click": "button.rr-act"} if opened else {}),
                }
    return run_check(cases, root)


def test_the_draw_is_not_vacuous(drawn: dict) -> None:
    assert len(drawn) == 3 * len(WIDTHS) * 2
    for key, probe in drawn.items():
        assert probe["text"], key
        assert not probe["errors"], (key, probe["errors"])


def test_the_receipt_row_says_the_moved_weight(drawn: dict) -> None:
    """At a width where the change shows, the row reads ``weights.momentum 0.5 0.7``, never ``[object Object]``."""
    probe = drawn["dict/760/row"]
    assert "[object Object]" not in probe["text"], probe["text"]
    assert "weights.momentum" in probe["text"], probe["text"]
    assert "0.7" in probe["text"], probe["text"]


def test_a_settings_object_set_where_there_was_none_reads_as_its_value(drawn: dict) -> None:
    """The row draws it as JSON or drops the chip whole when it does not fit (the row's fit rule); opened, the chip
    names it."""
    for width in WIDTHS:
        for state in ("row", "open"):
            text = drawn[f"added/{width}/{state}"]["text"]
            assert "[object Object]" not in text, (width, state, text)
        assert "weights" in drawn[f"added/{width}/open"]["text"], width


def test_the_opened_pipeline_chips_say_each_moved_weight_whole(drawn: dict) -> None:
    """Opened, the block's chips are one per moved key, each short enough to show its new value; the unchanged
    ``trend`` and the parent ``weights`` object are not drawn as a moved value."""
    for width in WIDTHS:
        probe = drawn[f"dict/{width}/open"]
        text = probe["text"]
        assert "[object Object]" not in text, (width, text)
        assert "weights.momentum" in text and "weights.carry" in text, (width, text)
        assert "weights.trend" not in text, (width, text)
        assert '{"momentum"' not in text, (width, text)
        cut = [e for e in probe.get("ellipsis", []) + probe.get("cut", []) if "weights." in str(e)]
        assert not cut, (width, cut)


def test_control_a_scalar_change_draws_as_before(drawn: dict) -> None:
    for width in WIDTHS:
        for state in ("row", "open"):
            text = drawn[f"scalar/{width}/{state}"]["text"]
            assert "[object Object]" not in text
        assert "period" in drawn[f"scalar/{width}/open"]["text"]
    assert "20" in drawn["scalar/760/row"]["text"]


def test_the_text_says_a_settings_object_change_key_by_key() -> None:
    change = {"changed": [{"id": "b2", "component": "ROC", "params": {"weights": {"old": OLD, "new": NEW}}}]}
    lines = "\n".join(sv._change_markdown(change))
    assert "weights.momentum 0.5 → 0.7" in lines, lines
    assert "weights.carry 0.5 → 0.3" in lines, lines
    assert "trend" not in lines, lines
    message = sv.commit_message_from_diff(
        {"changed": [{"component": "ROC", "param_changes": [{"param": "weights", "old": OLD, "new": NEW}]}]}
    )
    assert message is not None and "weights.momentum 0.5 → 0.7" in message, message


def test_control_the_text_says_a_scalar_change_as_before() -> None:
    change = {"changed": [{"id": "b2", "component": "ROC", "params": {"period": {"old": 10, "new": 20}}}]}
    assert any("period 10 → 20" in line for line in sv._change_markdown(change))
    ref = sv._delta_phrase("source", {"$ref": "a"}, {"$ref": "b"})
    assert ref == "source a → b", ref
