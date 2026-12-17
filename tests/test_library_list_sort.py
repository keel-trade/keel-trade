"""`keel_library_list` answers "the best library strategy" in one call (R10A item 2).

An agent wanting the best Library entry read the whole list, about 10.8k characters, to find one row. The tool takes
two optional, additive arguments: ``sort: "sharpe"`` orders the rows by the entry's published Sharpe (highest first,
an entry with none last) and ``limit`` keeps the first N. With neither, the answer is the whole library in its own
order, as before. The tool's description states both as facts.

SEEDS (2026-12-16, each reverted by reversing the edit):

* ``_sorted_rows`` returning ``rows`` before sorting: the order arms red; the no-argument control stays green.
* ``_sorted_rows`` ignoring ``limit``: the one-row arm reds.
"""

from __future__ import annotations

import pytest
import respx
from httpx import Response
from keel.errors import UsageError
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext


_bootstrap()

API = "https://api.test.keel"


def _entry(slug: str, sharpe: float | None) -> dict:
    return {
        "slug": slug,
        "name": slug.title(),
        "category": "trend",
        "risk_band": "balanced",
        "headline": {} if sharpe is None else {"sharpe": sharpe},
        "default_variant_id": f"{slug}-default",
    }


LIBRARY = {
    "import_id": "imp_1",
    "data_as_of": "2026-12-01",
    "count": 4,
    "entries": [
        _entry("alpha", 0.8),
        _entry("beta", None),
        _entry("gamma", 1.9),
        _entry("delta", 1.2),
    ],
}


@pytest.fixture()
def _api(monkeypatch):
    monkeypatch.setenv("KEEL_API_KEY", "test-key")
    monkeypatch.setenv("KEEL_API_URL", API)
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    monkeypatch.setattr("keel.client.time.sleep", lambda *_: None)
    with respx.mock:
        respx.get(f"{API}/v1/library").mock(return_value=Response(200, json=LIBRARY))
        yield


def _list(args: dict) -> dict:
    return OUTCOMES["keel_library_list"].handler(args, ToolContext()).to_envelope()


def test_no_argument_is_the_whole_library_in_its_order(_api):
    """Control: today's answer, row for row, with no sort or cut fields."""
    env = _list({})
    assert [e["slug"] for e in env["entries"]] == ["alpha", "beta", "gamma", "delta"]
    assert env["count"] == 4
    assert "shown" not in env and "sorted_by" not in env


def test_sort_by_sharpe_puts_the_highest_first_and_an_unmeasured_entry_last(_api):
    env = _list({"sort": "sharpe"})
    assert [e["slug"] for e in env["entries"]] == ["gamma", "delta", "alpha", "beta"]
    assert env["sorted_by"] == "published sharpe, highest first"
    assert env["count"] == 4 and env["shown"] == 4


def test_the_best_entry_is_one_row(_api):
    env = _list({"sort": "sharpe", "limit": 1})
    assert [e["slug"] for e in env["entries"]] == ["gamma"]
    assert env["entries"][0]["headline"] == {"sharpe": 1.9}
    # the whole library's size is still said, so one row never reads as the library
    assert env["count"] == 4 and env["shown"] == 1


def test_limit_alone_keeps_the_library_order(_api):
    env = _list({"limit": 2})
    assert [e["slug"] for e in env["entries"]] == ["alpha", "beta"]
    assert env["shown"] == 2 and "sorted_by" not in env


def test_an_unknown_sort_is_refused_never_ignored(_api):
    """The declared enum is refused by name before the handler (``_declared_choices``, the one owner)."""
    with pytest.raises(UsageError, match="`sort` must be one of `sharpe`"):
        _list({"sort": "return"})


def test_the_schema_is_additive_and_the_description_states_it():
    tool = OUTCOMES["keel_library_list"]
    props = tool.input_schema["properties"]
    assert set(props) == {"sort", "limit"}
    assert not tool.input_schema.get("required")
    assert props["sort"]["enum"] == ["sharpe"]
    assert (props["limit"]["minimum"], props["limit"]["maximum"]) == (1, 50)
    text = tool.description
    assert '`sort: "sharpe"` puts the highest published Sharpe first' in text
    assert "`limit` keeps the first N" in text
