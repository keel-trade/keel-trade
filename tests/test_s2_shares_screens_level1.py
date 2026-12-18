"""Share links and screens at level 1 in the SDK (tool spec T14, T20; lane S2).

What the lane added to the outcome files it owns, each held dark by lane D1's switch:

* ``_share_ref``: a share link, or ``share/<id>``, is read as its id (a link never begins with ``-``);
* ``keel_screener_view`` / ``keel_screener_run``: rows by page (``cursor``), a total, and what is left of the meter;
* ``keel_share_create``: ``expires_at`` on a study and a paper run, sent in the create itself (3C-9: one call, no
  expiry PUT and no clean-up DELETE, which the hosted connector's scopes never allowed);
* ``keel_shares_list`` (``shares_list.py``): the account's links.

Off must equal today: with level 1 off, and with level 1 on for a caller whose service does not list ``screens`` or
``shares``, every answer, call and refusal is today's. Where today's call has no reason to read the switch (a bare
share id, a share's create with no expiry) the arm also proves the switch is never read; since level 3 item 6 the
one read a made link takes is the answer's page (``share_create.share_hero_url``: ``/share-links`` with ``shares``,
the shared thing's page otherwise), which those arms stub and ``test_the_answers_page_is_the_share_links_page_with_
shares`` drives.

Every arm drives the real handler over a recording client; no arm talks to a network (the suite's airlock).

Seeded (2026-12-14, each reverted by reversing the edit):

* ``read_rows`` returning ``None`` always reds the four paged arms (page one, page two, the run's first page, the
  in-flight meter); the off arms stay green.
* ``rows_on`` returning ``True`` for every caller reds ``test_off_the_screen_tools_are_todays`` and
  ``test_off_a_run_is_todays`` (the rows route is read with level 1 off).
* (3C-9, 2026-12-15) the study create dropping ``expires_at`` from its body reds ``test_a_study_link_takes_an_expiry``;
  ``applied_expiry`` returning the asked instant without the echo reds
  ``test_a_create_that_does_not_confirm_the_expiry_is_named`` (both targets); the off arm stays green.
* ``share_argument`` reading the switch for a bare id reds ``test_a_bare_id_never_reads_the_switch``.
* (level 3 integrator, 2026-12-16) ``share_hero_url`` returning ``/share-links`` for every caller reds
  ``test_the_answers_page_is_the_share_links_page_with_shares`` on its off and on-elsewhere arms; reading the switch
  first in ``_handler`` reds ``test_without_an_expiry_no_share_reads_the_switch`` and the strategy control.

Recovery lane (2026-12-14, after the capability names reached ``_toolsets.LEVEL1_CAPABILITIES`` as pending): the
"is the name in the SDK's list" guards were removed from the code, so the arms that set the SDK's list went too.
Seeded again on that code, each reverted by reversing the edit:

* ``shares_on`` returning ``True`` reds ``test_off_an_expiry_on_a_study_or_paper_link_is_refused_as_today``;
* ``screener_follow`` sending ``args["share_id"]`` unparsed reds ``test_the_screen_share_tools_take_a_link``
  for ``keel_screener_follow`` only (the off arm and the other two tools stay green).
"""

from __future__ import annotations

import copy
import importlib
import sys

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import (
    OUTCOMES,
    _bootstrap,
    _screener_view,
    _share_ref,
    _toolsets,
    share_create,
)
from keel.tools.outcomes import screener_run as run_tool
from keel.tools.outcomes import screener_view as view_tool
from keel.tools.outcomes._base import ToolContext, check_level1_inputs, level1_inputs

from . import screener_view_fixtures as fx


_bootstrap()

RUN = "res_01hzzzzzzzzzzzzzzzzzzzzzzz"
SHARE = "RLPLF4EaUX7IlFFP5hBRmk"
ON = _toolsets.Level1State(on=True, capabilities=frozenset({"screens", "shares"}))
ON_ELSEWHERE = _toolsets.Level1State(on=True, capabilities=frozenset({"overview"}))


@pytest.fixture
def no_switch_read(monkeypatch):
    """The switch must not be read at all: any read fails the test."""

    def read(*_a, **_k):
        raise AssertionError("the level 1 switch was read")

    monkeypatch.setattr(_toolsets, "level1_state", read)
    monkeypatch.setattr(_toolsets, "level1_on", read)


# ── A share link where an id goes ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("given", "share_id"),
    [
        (SHARE, SHARE),
        (f"  {SHARE}  ", SHARE),
        (f"https://app.usekeel.io/share/{SHARE}", SHARE),
        (f"https://app.usekeel.io/share/{SHARE}?ref=AB12&ch=study-0a1b", SHARE),
        (f"https://usekeel.io/share/{SHARE}/card/1", SHARE),
        (f"https://api.usekeel.io/s/{SHARE}", SHARE),
        (f"http://localhost:3002/share/{SHARE}#top", SHARE),
        (f"share/{SHARE}", SHARE),
        (f"/share/{SHARE}", SHARE),
        (f"s/{SHARE}", SHARE),
        (f"app.usekeel.io/share/{SHARE}?ref=X", SHARE),
        # an id that begins with "-" (url-safe base64): the path form carries it past a CLI's option parser
        ("share/-dXjURKqWPs8CZ4eXdqAI", "-dXjURKqWPs8CZ4eXdqAI"),
        ("https://app.usekeel.io/share/-dXjURKqWPs8CZ4eXdqAI", "-dXjURKqWPs8CZ4eXdqAI"),
    ],
)
def test_a_link_is_read_as_its_id(given, share_id):
    assert _share_ref.share_id_of(given) == share_id
    assert not share_id.startswith("-") or not given.startswith("-")


@pytest.mark.parametrize(
    "given",
    [
        "https://app.usekeel.io/strategies/str_01abc",  # a link to some other page
        "https://app.usekeel.io/share/",  # no id
        "share/short",  # not an id's shape
        "str_01hzzzzzzzzzzzzzzzzzzzzzzz/extra",
        "",
        None,
        42,
    ],
)
def test_what_is_not_a_share_comes_back_unchanged(given):
    assert _share_ref.share_id_of(given) == given


def test_a_bare_id_never_reads_the_switch(no_switch_read):
    assert _share_ref.share_argument(SHARE) == SHARE
    assert _share_ref.share_argument(None) is None
    assert _share_ref.share_argument("not a share at all") == "not a share at all"


def test_a_link_is_an_id_only_while_level_1_is_on():
    link = f"https://app.usekeel.io/share/{SHARE}?ref=AB12"
    with _toolsets.level1_context(_toolsets.LEVEL1_OFF):
        assert _share_ref.share_argument(link) == link  # today's call: sent as given
    with _toolsets.level1_context(ON_ELSEWHERE):
        assert _share_ref.share_argument(link) == SHARE


# ── Screens: rows by page, and the meter ───────────────────────────────────────────────────────────────────────


def _page(offset=0, total=60, n=25):
    rows = [[f"C{offset + i:03d}", 100.0 - (offset + i), 1.0, 2.0] for i in range(n)]
    end = offset + n
    return {
        "schema": "keel.screener.rows/1",
        "run_id": RUN,
        "as_of_ms": 1765670400000,
        "ranked_by": "funding_now",
        "order": "desc",
        "filtered": False,
        "columns": ["asset", "funding_now", "b", "c"],
        "rows": rows,
        "total": total,
        "offset": offset,
        "limit": 25,
        "next_cursor": f"cur{end}" if end < total else None,
        "meter": [
            {
                "unit": "backtest_runs",
                "label": "backtests",
                "limit": 2000,
                "used": 2,
                "remaining": 1998,
                "unlimited": False,
                "tier": "ok",
            }
        ],
    }


class Reads:
    """An envelope, a rows route and a meter; every call is recorded with its query."""

    def __init__(self, envelope=None, pages=None):
        self.calls: list[tuple[str, dict]] = []
        self.envelope = copy.deepcopy(envelope if envelope is not None else fx.nofilter())
        self.envelope.setdefault("run", {})["run_id"] = RUN
        self.pages = pages or {None: _page(0), "cur25": _page(25), "cur50": _page(50, n=10)}

    def get(self, path, **params):
        self.calls.append((path, params))
        if path.endswith("/envelope"):
            return self.envelope
        if path.endswith("/rows"):
            return self.pages[params.get("cursor")]
        if path == "/v1/screener-meter":
            return {"meter": _page()["meter"]}
        raise AssertionError(f"an unexpected read: {path}")


def _paths(client):
    return [path for path, _ in client.calls]


def _view(args, client):
    return view_tool._handler(args, ToolContext(api_client=client)).to_envelope()


def test_off_the_screen_tools_are_todays():
    """Off, and on for a service that does not list ``screens``: the envelope alone is read, and the answer is
    exactly what ``build_result`` gives with no page."""
    client = Reads()
    for state in (_toolsets.LEVEL1_OFF, ON_ELSEWHERE):
        client.calls.clear()
        with _toolsets.level1_context(state):
            served = _view({"run_id": RUN}, client)
        assert _paths(client) == [f"/v1/result-runs/{RUN}/envelope"]
        today = _screener_view.build_result(copy.deepcopy(client.envelope), ToolContext())
        assert served == today.to_envelope()


def test_the_cursor_is_declared_as_the_switch_reads_it():
    properties = _screener_view.paged_properties()
    assert set(properties) == {"cursor"} and properties["cursor"]["x-level1"] == "screens"
    schema = {"type": "object", "properties": {**_screener_view.SUBJECT, **properties}}
    check_level1_inputs("keel_screener_view", schema)  # never required, no default, top level
    assert level1_inputs(schema) == {"cursor": "screens"}
    # On the registered tools: the view takes it; the run does not (its answer is the first page). The run's one
    # level 1 input is a one-off run's title (Q-10710).
    assert level1_inputs(OUTCOMES["keel_screener_view"].input_schema) == {"cursor": "screens"}
    assert level1_inputs(OUTCOMES["keel_screener_run"].input_schema) == {"name": "screens"}
    check_level1_inputs("keel_screener_run", OUTCOMES["keel_screener_run"].input_schema)


def test_rows_come_by_page_with_a_total_and_the_meter():
    client = Reads()
    with _toolsets.level1_context(ON):
        first = _view({"run_id": RUN, "ranked_by": "funding_now"}, client)
    assert _paths(client) == [f"/v1/result-runs/{RUN}/envelope", f"/v1/result-runs/{RUN}/rows"]
    assert client.calls[1][1] == {
        "ranked_by": "funding_now"
    }  # the envelope's own ranking, no cursor
    assert first["rows"]["total"] == 60 and first["rows"]["offset"] == 0
    assert len(first["rows"]["rows"]) == 25 and first["rows"]["next_cursor"] == "cur25"
    assert first["meter"][0]["remaining"] == 1998
    text = first["view"]["markdown"]
    assert "| 1 | C000 |" in text and "| 25 | C024 |" in text and "| 26 |" not in text
    assert (
        f'Rows 1 to 25 of 60. Next page: keel_screener_view with run_id="{RUN}" and cursor="cur25".'
        in text
    )
    assert "Backtests: 1,998 of 2,000 left." in text
    assert "more ranked — see Keel" not in text  # the paging line replaces it
    assert text.splitlines()[-1].startswith("View in Keel: ")


def test_paging_reads_every_row_to_the_end():
    client = Reads()
    seen, cursor, pages = [], None, 0
    with _toolsets.level1_context(ON):
        while True:
            args = {"run_id": RUN, **({"cursor": cursor} if cursor else {})}
            answer = _view(args, client)
            seen += [row[0] for row in answer["rows"]["rows"]]
            pages += 1
            cursor = answer["rows"]["next_cursor"]
            if cursor is None:
                break
            assert pages < 10
    assert pages == 3 and len(seen) == 60 == answer["rows"]["total"] and len(set(seen)) == 60
    text = answer["view"]["markdown"]
    assert "| 51 | C050 |" in text and "| 60 | C059 |" in text  # numbered from the page's offset
    assert "Rows 51 to 60 of 60." in text and "Next page" not in text


def test_a_shared_screen_is_not_paged():
    client = Reads()
    with _toolsets.level1_context(ON):
        served = _view({"share_id": SHARE}, client)
        assert _paths(client) == [f"/v1/screener-shares/{SHARE}/envelope"]
        assert "rows" not in served
        with pytest.raises(KeelError, match="not paged"):
            _view({"share_id": SHARE, "cursor": "cur25"}, client)
        # a share link is read as its id
        client.calls.clear()
        _view({"share_id": f"https://app.usekeel.io/share/{SHARE}?ref=AB"}, client)
        assert _paths(client) == [f"/v1/screener-shares/{SHARE}/envelope"]


def test_a_rows_answer_of_another_shape_is_refused():
    client = Reads(pages={None: {"schema": "something/else", "rows": []}})
    with _toolsets.level1_context(ON), pytest.raises(KeelError) as refused:
        _view({"run_id": RUN}, client)
    assert refused.value.error_code == "invalid_response"


class Runs(Reads):
    """A submit that completes at once, or stays queued."""

    def __init__(self, status="COMPLETED", fail_rows=False, **kw):
        super().__init__(**kw)
        self.status, self.fail_rows, self.posts = status, fail_rows, []

    def post(self, path, json=None, headers=None):
        self.posts.append(path)
        return {"run_id": RUN, "status": self.status}

    def get(self, path, **params):
        if path == f"/v1/result-runs/{RUN}":
            self.calls.append((path, params))
            return {"run_id": RUN, "status": self.status}
        if self.fail_rows and path.endswith("/rows"):
            self.calls.append((path, params))
            raise KeelError("the store is busy", error_code="server_error")
        return super().get(path, **params)


SOURCE = 'Globals(target_timeframe="1d")\nUniverse(top_n=5)\nOutputs(x=Close())\n'


def _run(client, **args):
    return run_tool._handler(
        {"source": SOURCE, **args}, ToolContext(api_client=client)
    ).to_envelope()


def test_a_run_answers_its_first_page_and_the_meter():
    client = Runs()
    with _toolsets.level1_context(ON):
        answer = _run(client)
    assert client.posts == ["/v1/result-runs"]  # one run
    assert _paths(client)[-1] == f"/v1/result-runs/{RUN}/rows"
    assert answer["rows"]["total"] == 60 and len(answer["rows"]["rows"]) == 25
    assert answer["meter"][0]["remaining"] == 1998
    text = answer["view"]["markdown"]
    assert f'Returned rows 1 to 25 of 60. Next page: keel_screener_view with run_id="{RUN}"' in text
    assert "Backtests: 1,998 of 2,000 left." in text


def test_a_run_still_in_flight_says_what_is_left():
    client = Runs(status="RUNNING")
    with _toolsets.level1_context(ON):
        answer = _run(client, wait=False)
    assert _paths(client) == ["/v1/screener-meter"]
    assert answer["meter"][0]["remaining"] == 1998 and "rows" not in answer
    assert "Backtests: 1,998 of 2,000 left." in answer["view"]["markdown"]


def test_a_failed_rows_read_never_fails_the_run():
    client = Runs(fail_rows=True)
    with _toolsets.level1_context(ON):
        answer = _run(client)
    assert answer["run_id"] == RUN and "rows" not in answer and client.posts == ["/v1/result-runs"]


def test_off_a_run_is_todays():
    for state in (_toolsets.LEVEL1_OFF, ON_ELSEWHERE):
        client = Runs()
        with _toolsets.level1_context(state):
            answer = _run(client)
        assert _paths(client) == [f"/v1/result-runs/{RUN}/envelope"]
        assert "rows" not in answer and "meter" not in answer


# ── Shares: an expiry on a study link and a paper link ─────────────────────────────────────────────────────────

STUDY = "stu_01hzzzzzzzzzzzzzzzzzzzzzzz"
PAPER = "dep_01hzzzzzzzzzzzzzzzzzzzzzzz"
STUDY_SHARE = "Sd" + "a" * 21
PAPER_SHARE = "papershare00000000001"
WHEN = "2099-01-01T00:00:00Z"


class Shares:
    """The create routes, recorded in order. A create sent ``expires_at`` echoes the instant applied (keel-api writes
    it in the create's own transaction, 3C-9) unless ``echo`` is off; any second call (an expiry PUT, a DELETE) is a
    failure: no tool makes one."""

    def __init__(self, echo=True):
        self.calls: list[tuple[str, str, dict | None]] = []
        self.echo = echo

    def get(self, path, headers=None, **params):
        self.calls.append(("GET", path, None))
        return {"venue": {"capital_class": "practice"}}

    def post(self, path, json=None, **params):
        self.calls.append(("POST", path, json))
        expiry = {"expires_at": WHEN} if self.echo and (json or {}).get("expires_at") else {}
        if "/research/studies/" in path:
            return {"share_id": STUDY_SHARE, "study_id": STUDY, "version": 2, "views": [0, 1],
                    "show_author": False, "url": f"https://app.usekeel.io/share/{STUDY_SHARE}",
                    **expiry}  # fmt: skip
        return {"share_id": PAPER_SHARE, "share_type": "paper", "include_source": False,
                "permission": "view", **expiry}  # fmt: skip

    def put(self, path, json=None):
        raise AssertionError(f"a second call was made: PUT {path}")

    def delete(self, path, **params):
        raise AssertionError(f"a second call was made: DELETE {path}")


def _share(args, client):
    return share_create._handler(args, ToolContext(api_client=client)).to_envelope()


STUDY_REFUSAL = (
    "A study share never shows the study's source: expires_at cannot be set. Nothing was published."
)
PAPER_REFUSAL = "`expires_at` is not available for a paper run share; nothing was published."


def test_off_an_expiry_on_a_study_or_paper_link_is_refused_as_today():
    """Off, and on for a service that does not list ``shares``: today's words, and nothing is sent."""
    client = Shares()
    for state in (_toolsets.LEVEL1_OFF, ON_ELSEWHERE):
        with _toolsets.level1_context(state):
            for target, words in ((STUDY, STUDY_REFUSAL), (PAPER, PAPER_REFUSAL)):
                with pytest.raises(KeelError) as refused:
                    _share({"target_id": target, "expires_at": WHEN}, client)
                assert str(refused.value) == words
    assert client.calls == []


@pytest.fixture
def hero_stubbed(monkeypatch):
    """The answer's page is the one read a made link takes (level 3 item 6); stubbed here, so the arm proves the
    create itself reads no switch, and driven by ``test_the_answers_page_is_the_share_links_page_with_shares``."""
    monkeypatch.setattr(share_create, "share_hero_url", lambda target_type, target_id, ctx: "https://app.test/x")


def test_without_an_expiry_no_share_reads_the_switch(no_switch_read, hero_stubbed):
    client = Shares()
    study = _share({"target_id": STUDY}, client)
    paper = _share({"target_id": PAPER}, client)
    assert [c[0] for c in client.calls] == ["POST", "GET", "POST"]  # today's calls, no PUT
    assert "expires_at" not in study and paper.get("expires_at") is None


def test_the_answers_page_is_the_share_links_page_with_shares(monkeypatch):
    """Level 3 item 6 (Q-9785): ``/share-links`` lists every link and ends any, so with ``shares`` a made link's
    answer links it. It is keel-app's 404 for a level 1 off account, so off, and on for a service that does not list
    ``shares``, the answer links the shared thing's page as before (F-A1), with today's calls."""
    monkeypatch.delenv("KEEL_APP_URL", raising=False)
    origin = "https://app.example.test"
    for state, page in (
        (_toolsets.LEVEL1_OFF, f"{origin}/paper/{PAPER}"),
        (ON_ELSEWHERE, f"{origin}/paper/{PAPER}"),
        (ON, f"{origin}/share-links"),
    ):
        client = Shares()
        with _toolsets.level1_context(state):
            answer = share_create._handler(
                {"target_id": PAPER}, ToolContext(api_client=client, app_url=origin)
            ).to_envelope()
        assert answer["hero_url"] == page, (state, answer["hero_url"])
        assert [(verb, path) for verb, path, _ in client.calls] == [
            ("GET", f"/v1/deployments/{PAPER}"),
            ("POST", f"/v1/paper/{PAPER}/share-links"),
        ]
        assert answer["url_line"].startswith("Share link: ")


def test_a_study_link_takes_an_expiry():
    client = Shares()
    with _toolsets.level1_context(ON):
        answer = _share({"target_id": STUDY, "expires_at": WHEN, "views": [0, 1]}, client)
    assert client.calls == [
        (
            "POST",
            f"/v1/research/studies/{STUDY}/shares",
            {"show_author": False, "views": [0, 1], "expires_at": "2099-01-01T00:00:00+00:00"},
        ),
    ]
    assert answer["expires_at"] == WHEN and answer["share_id"] == STUDY_SHARE
    lines = answer["view"]["markdown"].splitlines()
    assert lines[-2] == f"The link stops working at {WHEN}."
    assert lines[-1].startswith("Share link: ")


def test_a_paper_link_takes_an_expiry():
    client = Shares()
    with _toolsets.level1_context(ON):
        answer = _share({"target_id": PAPER, "expires_at": WHEN}, client)
    assert [(verb, path) for verb, path, _ in client.calls] == [
        ("GET", f"/v1/deployments/{PAPER}"),
        ("POST", f"/v1/paper/{PAPER}/share-links"),
    ]
    # today's body plus the expiry, which the paper route writes in the create's own transaction (3C-9)
    assert client.calls[1][2] == {
        "include_strategy_source": False,
        "expires_at": "2099-01-01T00:00:00+00:00",
    }
    assert answer["expires_at"] == WHEN and answer["share_type"] == "paper"


@pytest.mark.parametrize("target", [STUDY, PAPER])
def test_a_create_that_does_not_confirm_the_expiry_is_named(target):
    """A create that answers without the instant made a link that does not expire: the refusal names it, and no
    second call is made to fix it (the hosted connector could not make one)."""
    client = Shares(echo=False)
    with _toolsets.level1_context(ON), pytest.raises(KeelError) as refused:
        _share({"target_id": target, "expires_at": WHEN}, client)
    assert refused.value.error_code == "share_expiry_not_set"
    share_id = STUDY_SHARE if target == STUDY else PAPER_SHARE
    assert share_id in str(refused.value) and "does not expire" in str(refused.value)
    assert [verb for verb, _, _ in client.calls if verb in ("PUT", "DELETE")] == []


def test_a_past_expiry_is_refused_before_anything_is_published():
    client = Shares()
    with _toolsets.level1_context(ON):
        for target in (STUDY, PAPER):
            with pytest.raises(KeelError) as refused:
                _share({"target_id": target, "expires_at": "2020-01-01T00:00:00Z"}, client)
            assert refused.value.error_code == "invalid_expires_at"
    assert [c for c in client.calls if c[0] in ("POST", "PUT")] == []


def test_a_strategy_links_expiry_is_still_its_create_field(no_switch_read, hero_stubbed):
    """The control: a strategy link's expiry rides its create call, as today, and reads no switch."""

    class Strategy(Shares):
        def post(self, path, json=None, **params):
            self.calls.append(("POST", path, json))
            return {
                "share_id": "stratshare0000000001x",
                "share_type": "strategy",
                "expires_at": WHEN,
            }

    client = Strategy()
    answer = _share({"target_id": "str_01hzzzzzzzzzzzzzzzzzzzzzzz", "expires_at": WHEN}, client)
    assert [c[0] for c in client.calls] == ["POST"]
    assert client.calls[0][2]["expires_at"] == "2099-01-01T00:00:00+00:00"
    assert answer["expires_at"] == WHEN


# ── The account's links ────────────────────────────────────────────────────────────────────────────────────────

MODULE = "keel.tools.outcomes.shares_list"


@pytest.fixture
def shares_list():
    """``shares_list.py`` as the coordinator's bootstrap line imports it. Before that line lands, the module is
    imported here and taken back out afterwards (``OUTCOMES``, the level 1 declarations, ``sys.modules``) so no
    other test sees a tool the registry does not list yet."""
    if MODULE in sys.modules:
        yield sys.modules[MODULE]
        return
    assert "keel_shares_list" not in OUTCOMES
    module = importlib.import_module(MODULE)
    try:
        yield module
    finally:
        OUTCOMES.pop("keel_shares_list", None)
        _toolsets._LEVEL1_DECLARED.pop("keel_shares_list", None)
        sys.modules.pop(MODULE, None)


def _links(n, start=0, kind="study"):
    return [
        {
            "share_id": f"share{start + i:016d}",
            "kind": kind,
            "url": f"https://app.usekeel.io/share/share{start + i:016d}",
            "target": {"type": kind, "id": f"stu_{i}", "name": f"Study {start + i}"},
            "created_at": "2026-12-14T10:00:00Z",
            "expires_at": "2027-01-01T00:00:00Z" if i == 0 else None,
            "ended_at": "2026-12-14T11:00:00Z" if i == 1 else None,
            "state": "ended" if i == 1 else "active",
            "end": {"method": "DELETE", "path": f"/v1/research/shares/share{start + i:016d}"},
        }
        for i in range(n)
    ]


class Links:
    def __init__(self):
        self.calls: list[dict] = []
        self.pages = {
            None: {"data": _links(25), "limit": 25, "next_cursor": "next1"},
            "next1": {"data": _links(3, start=25, kind="paper"), "limit": 25, "next_cursor": None},
        }

    def get(self, path, **params):
        assert path == "/v1/share-links", path
        self.calls.append(params)
        return self.pages[params.get("cursor")]


def test_the_list_pages_the_accounts_links(shares_list):
    tool = shares_list.TOOL
    assert tool.name == "keel_shares_list" and tool.cli_path == ("share", "list")
    assert tool.level1 == _toolsets.Level1("shares")  # hostable since Q-11050
    assert tool.annotations["readOnlyHint"] is True and tool.annotations["destructiveHint"] is False
    assert tool.required_action == "sharing.read"
    client = Links()
    first = shares_list._handler({}, ToolContext(api_client=client)).to_envelope()
    assert client.calls == [{"limit": 25}]
    assert len(first["links"]) == 25 and first["next_cursor"] == "next1"
    text = first["view"]["markdown"].splitlines()
    assert text[0] == "25 share links on this page, 24 active."
    # 3D-25: the link is on the share root keel_share_create answers on this surface (production's public root),
    # not the app base keel-api built it from.
    assert text[1] == (
        "study: Study 0 · active · made 2026-12-14 · expires 2027-01-01"
        " · https://usekeel.io/share/share0000000000000000"
    )
    assert "· ended · made 2026-12-14 · ended 2026-12-14 ·" in text[2]
    assert "· no expiry ·" in text[3]
    assert 'More: keel_shares_list with cursor="next1".' in text
    second = shares_list._handler({"cursor": "next1"}, ToolContext(api_client=client)).to_envelope()
    assert client.calls[-1] == {"limit": 25, "cursor": "next1"}
    assert len(second["links"]) == 3 and second["next_cursor"] is None
    assert second["view"]["markdown"].splitlines()[1].startswith("paper run: Study 25 · ")
    assert not any(line.startswith("More:") for line in second["view"]["markdown"].splitlines())
    assert len(first["links"]) + len(second["links"]) == 28  # every link, once


def test_an_answer_of_another_shape_is_refused(shares_list):
    class Odd:
        def get(self, path, **params):
            return {"links": []}

    with pytest.raises(KeelError) as refused:
        shares_list._handler({}, ToolContext(api_client=Odd()))
    assert refused.value.error_code == "invalid_response"


# ── The screen tools that take a share: a link where the id goes ───────────────────────────────────────────────


class ShareCalls:
    """Records every call the screen share tools make (path and body); answers enough for each to finish."""

    def __init__(self):
        self.calls: list[tuple[str, object]] = []

    @property
    def paths(self):
        return [path for path, _ in self.calls]

    def _share(self):
        return {"share_id": SHARE, "url": f"https://app.usekeel.io/share/{SHARE}", "note": "n",
                "presentation_revision": 1, "controls": {"top": 5}, "items": []}  # fmt: skip

    def get(self, path, **params):
        self.calls.append((path, None))
        return self._share()

    def patch(self, path, json=None):
        self.calls.append((path, json))
        return self._share()

    def post(self, path, json=None):
        self.calls.append((path, json))
        return self._share()

    def put(self, path, json=None):
        self.calls.append((path, json))
        return self._share()


@pytest.mark.parametrize(
    ("tool", "extra", "first_path"),
    [
        ("keel_screener_describe", {"note": "One sentence."}, f"/v1/screener-shares/{SHARE}"),
        ("keel_screener_follow", {}, "/v1/screen-follows"),
        (
            "keel_screener_follow_view_set",
            {"controls": {"top": 5}},
            f"/v1/screen-follows/{SHARE}/view",
        ),
    ],
)
def test_the_screen_share_tools_take_a_link(tool, extra, first_path):
    link = f"https://app.usekeel.io/share/{SHARE}?ref=AB12"
    handler = OUTCOMES[tool].handler
    # On: the link is read as its id, so the call is exactly the one a bare id makes.
    on, bare = ShareCalls(), ShareCalls()
    with _toolsets.level1_context(ON_ELSEWHERE):
        handler({"share_id": link, **extra}, ToolContext(api_client=on))
    with _toolsets.level1_context(_toolsets.LEVEL1_OFF):
        handler({"share_id": SHARE, **extra}, ToolContext(api_client=bare))
    assert on.calls == bare.calls and on.paths[0] == first_path
    # Off: the value is used as given, today's call: a link is not one path segment, so a route that puts the id
    # in its path refuses it before any request, and one that sends it in a body sends the link unparsed.
    off = ShareCalls()
    with _toolsets.level1_context(_toolsets.LEVEL1_OFF):
        try:
            handler({"share_id": link, **extra}, ToolContext(api_client=off))
        except KeelError:
            assert off.calls == []
    assert off.calls != bare.calls
    assert not off.calls or off.calls[0] == ("/v1/screen-follows", {"share_id": link})
