"""Round 3b, lane R3b-H: a repeated paper start says it is a repeat (RW-57, item 26), `keel_app_link` of a strategy
names the version going live and the paper books (RW-46, item 18), and a refused delete names no raw route.

Each is level 1 only; off, each answer and refusal is today's.

* The repeat: keel-api answers a keyed start it already made with that start's stored answer, the same bytes, so
  nothing in it could say "repeat". The service marks the replay (`repeat: true`; the line is handed to the service's
  owner in `handoffs/R3b-H.md`); the tool says so first in `book_notes`. A start without the mark is today's.
* The delete: keel-api's refusal for a strategy whose history it keeps said "Archive it instead — POST
  /v1/strategies/{id}/archive …", a route no Keel tool makes. The tool now says plainly that none does and where a
  strategy is archived (its card on the web app's strategies page), with `keel_app_link` as the next call.

Seeded red (2026-12-14, each reverted by reversing the edit; the off arms stayed green): the repeat note dropped reds
the repeat arm; `go_live_basis` not called from `keel_app_link` reds the link arm; `_no_raw_archive_route` returning
at once reds both delete arms.
"""

from __future__ import annotations

import copy

import pytest
from keel.errors import ConflictError
from keel.tools.outcomes import _bootstrap, _toolsets
from keel.tools.outcomes._base import ToolContext


_bootstrap()

ON = _toolsets.Level1State(on=True, capabilities=_toolsets.LEVEL1_CAPABILITIES)
OFF = _toolsets.LEVEL1_OFF
SID = "str_0000000000000000000000000a"
DEP = "dep_0000000000000000000000000b"


@pytest.fixture(autouse=True)
def local(monkeypatch, paper_sdk_released):
    import keel.surface as surface

    monkeypatch.setattr(surface, "_SURFACE", "local-mcp")
    monkeypatch.delenv("KEEL_TOOLSETS", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)


class Paper:
    def __init__(self, answer):
        self.answer = answer
        self.posts = []

    def post(self, path, json=None, **kwargs):
        self.posts.append((path, json, kwargs))
        return copy.deepcopy(self.answer)


START = {
    "deployment_id": DEP,
    "strategy_id": SID,
    "status": "LIVE",
    "schedule": "cron(59 11 * * ? *)",
    "simulated_capital": 1000,
    "book": {
        "applied": {},
        "follows": None,
        "promised": {"terms": [], "rests_on": None, "run_that_would_give_one": None},
    },
}


def _start(answer, state, key="k-1"):
    from keel.tools.outcomes import paper_deploy

    args = {"strategy_id": SID, "simulated_capital": 1000, **({"repeat_key": key} if key else {})}
    with _toolsets.level1_context(state):
        return paper_deploy._handler(args, ToolContext(api_client=Paper(answer))).to_envelope()


def test_a_repeated_start_says_it_is_a_repeat():
    repeat = _start({**START, "repeat": True}, ON)
    assert repeat["repeat"] is True
    assert repeat["book_notes"][0].startswith(
        f"A repeat: an earlier start with the same repeat_key already started {DEP}"
    )
    first = _start(START, ON)
    assert "repeat" not in first and not any("repeat" in n for n in first.get("book_notes", []))


class Reads:
    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def get(self, path, **params):
        self.calls.append(path)
        return copy.deepcopy(self.answers.get(path))


def test_the_app_link_of_a_strategy_names_the_version_and_the_paper_books():
    from keel.tools.outcomes import open_in_app

    client = Reads(
        {
            f"/v1/strategies/{SID}/versions/HEAD/source": {"sequence_number": 2, "commit_id": "cmt_v2"},
            "/v1/deployments": {
                "data": [{"deployment_id": DEP, "strategy_id": SID, "deployed_version_string": "v2",
                          "deployed_commit_id": "cmt_v2", "status": "LIVE"}]
            },
        }
    )  # fmt: skip
    with _toolsets.level1_context(ON):
        on = open_in_app._handler({"id": SID}, ToolContext(api_client=client)).to_envelope()
    assert on["go_live"]["deploys"]["version"] == 2
    assert on["go_live"]["paper_books"][0]["same_version"] is True
    assert f"Paper book {DEP} runs v2: the version going live." in on["go_live"]["words"]
    calls = len(client.calls)
    with _toolsets.level1_context(OFF):
        off = open_in_app._handler({"id": SID}, ToolContext(api_client=client)).to_envelope()
    assert "go_live" not in off and len(client.calls) == calls
    with _toolsets.level1_context(ON):
        backtest = open_in_app._handler(
            {"id": "btr_1"}, ToolContext(api_client=client)
        ).to_envelope()
    assert "go_live" not in backtest  # only a strategy's page is where it goes live


RETAINED = (
    f"Cannot delete strategy {SID}: it holds 3 backtests that the platform retains for audit and will not remove. "
    f"Archive it instead — POST /v1/strategies/{SID}/archive moves it to ARCHIVED and out of your active list. "
    "Retrying the delete will refuse again for the same reason."
)
REFERENCED = (
    f"Cannot delete strategy {SID}: other records still reference it (fk_x). Archive it instead — "
    f"POST /v1/strategies/{SID}/archive."
)


@pytest.mark.parametrize(
    "code, message",
    [("STRATEGY_DELETE_RETAINED_HISTORY", RETAINED), ("STRATEGY_DELETE_REFERENCED", REFERENCED)],
)
def test_a_refused_delete_names_no_raw_route(code, message):
    from keel.tools.outcomes import strategy_delete

    class Refusing:
        def delete(self, path, **params):
            err = ConflictError(message, error_code=code)
            err.detail = {"code": code, "message": message}
            raise err

    def refuse(state):
        with _toolsets.level1_context(state), pytest.raises(ConflictError) as refused:
            strategy_delete._handler({"strategy_id": SID}, ToolContext(api_client=Refusing()))
        return refused.value

    on = refuse(ON)
    said = str(on)
    assert "POST /v1" not in said and "No Keel tool archives a strategy" in said
    assert "out of the active list" in said and said.count("ARCHIVED") == 1
    assert on.recovery_tool == "keel_app_link" and on.recovery_tool_args == {"id": SID}
    off = refuse(OFF)
    assert str(off) == message and off.recovery_tool is None
