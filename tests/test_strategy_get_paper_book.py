"""Q-10630 (L4-09 Sonnet's fail, BASELINE-SUMMARY product defect 7): a strategy running a paper book read as never
deployed.

keel-api's strategy row counts real-capital deployments only (S01 §3.7), so `keel_strategy_get` on a strategy whose
only book is paper served `status: DRAFT`, `deployed_*: null`, `is_live: false` and nothing about the book. On day 3
the agent read it and told the person v4 "isn't running as a paper strategy"
(`L4-09-sonnet-l1off-j1/sessions/3/answers/02-keel_strategy_get.json`). The read now carries the strategy's running
paper books: `paper` (rows and words), `view.paper_line` in the text every host relays, and `status_text` "On paper".

Driven through the REAL handler and the REAL adapter, with the recorded strategy envelope as keel-api's row.

SEED (2026-12-17, reverted by reversing the edit): `paper_books` inverts its strategy filter (`==` in place of `!=`)
-> 4 red: the three book arms (this strategy's book dropped) and the control's other-strategy arm (another strategy's
book kept); the failed-read arm stays green.
"""

from __future__ import annotations

import json
import pathlib
from unittest.mock import MagicMock


HERE = pathlib.Path(__file__).resolve().parent
RECORDED = json.loads((HERE / "fixtures" / "channels" / "strategy_get.envelope.json").read_text())
SID = RECORDED["metadata"]["id"]
HEAD = RECORDED["metadata"]["current_sequence"]
HEAD_SOURCE = RECORDED["view"]["source"]["text"]


def _book(dep: str, version: str, status: str = "LIVE", strategy: str = SID) -> dict:
    return {
        "deployment_id": dep,
        "strategy_id": strategy,
        "status": status,
        "deployed_version_string": version,
        "deployed_at": "2026-12-16T02:54:00Z",
        "capital_class": "practice",
    }


def _get(books: list[dict] | None, *, read_fails: bool = False) -> tuple[dict, list]:
    from keel.tools.outcomes import _bootstrap, get
    from keel.tools.outcomes._base import ToolContext

    _bootstrap()
    client = MagicMock()
    asked: list = []

    def fake_get(path, **kw):
        if path == f"/v1/strategies/{SID}":
            row = dict(RECORDED["metadata"])
            # keel-api's real-capital-only fields, as L4-09's answer served them.
            row.update(
                status="DRAFT",
                deployed_sequence=None,
                deployed_version_string=None,
                deployed_at=None,
            )
            return row
        if path.endswith("/source"):
            return {"source": HEAD_SOURCE, "sequence_number": HEAD}
        if path == "/v1/deployments":
            asked.append(kw)
            if read_fails:
                raise RuntimeError("deployments down")
            return {"data": books or [], "pagination": {}}
        if path == "/v1/backtests":
            return {"data": [], "pagination": {}}
        return {}

    client.get.side_effect = fake_get
    ctx = ToolContext(api_client=client, app_url="https://app.usekeel.io", is_tty=False)
    args = {"strategy_id": SID, "skip_readiness": True}
    return get("keel_strategy_get").handler(args, ctx).to_envelope(), asked


def _text(envelope: dict) -> str:
    from keel.tools.outcomes._mcp_adapter import view_tool_result

    return view_tool_result(json.dumps(envelope, default=str), "keel_strategy_get").content[0].text


def test_a_strategy_on_paper_says_so_in_every_channel():
    env, asked = _get([_book("dep_paper1", f"v{HEAD}")])
    # One read, of this strategy's paper books only (S2: narrowed by its id; the rows are still kept to it).
    assert asked == [{"capital_class": "practice", "limit": 100, "strategy_id": SID}]
    assert env["paper"]["books"] == [
        {
            "book": "dep_paper1",
            "version": f"v{HEAD}",
            "state": "running",
            "since": "2026-12-16T02:54:00Z",
        }
    ]
    words = env["paper"]["words"]
    assert words.startswith(
        f"On paper (simulated): book dep_paper1 (v{HEAD}, running, since Dec 16)."
    )
    assert "real-capital deployments only" in words
    view = env["view"]
    assert view["paper_line"] in view["markdown"]
    assert view["status_text"].startswith("On paper · ")
    # The text a host relays (claude.ai's only channel) says it too.
    assert "On paper (simulated): book dep_paper1" in _text(env)


def test_a_book_on_an_older_version_names_the_newest():
    """L4-09 day 2: the book ran v2 while the strategy's newest was v4."""
    env, _ = _get([_book("dep_paper1", "v2", status="PAUSED")])
    words = env["paper"]["words"]
    assert "dep_paper1 (v2, paused, since Dec 16)" in words
    assert f"The newest version is v{HEAD}; a book keeps its version until it is updated." in words


def test_several_books_are_each_named():
    env, _ = _get([_book("dep_a", f"v{HEAD}"), _book("dep_b", "v2")])
    assert env["paper"]["words"].startswith("On paper (simulated): 2 books, dep_a (")
    assert [b["book"] for b in env["paper"]["books"]] == ["dep_a", "dep_b"]


def test_no_paper_book_leaves_the_answer_as_it_was():
    """Control: no book, or only another strategy's book: no `paper`, no line, the status text unchanged."""
    for books in ([], [_book("dep_other", "v1", strategy="str_someoneelse")]):
        env, _ = _get(books)
        assert "paper" not in env
        assert "paper_line" not in env["view"]
        assert env["view"]["status_text"].startswith("Draft")


def test_a_failed_read_is_said_and_the_read_stands():
    env, _ = _get(None, read_fails=True)
    assert env["paper"] == {
        "books": [],
        "error": "This strategy's paper books were not read (deployments down).",
    }
    assert env["view"]["version"] == HEAD
