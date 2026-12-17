"""Q-9505: a dry run says what the save will do about the universe's size.

- **A universe its save refuses for size is refused by the dry run.** The
  server's resolver refuses a list past the 200-market cap (``UNIVERSE_TOO_LARGE``,
  Q-9494). The dry run used to fall back to the unresolved preview and say
  "valid" (MCP.md journey 2: all crypto + all stocks, 286). It now raises the
  save's code and sentence, like the nothing-tradeable refusals.
- **A declared size past the cap is not sent.** The validator already refuses
  it in the dry run, as the save does; no resolve call is made.
- **A flat ``top_n`` previews the resolved count** with ``KEEL_UNIVERSE_PICKS``
  on: ``top_n=200`` resolves the 179 the venue lists, the block says 179 and
  that the save sets top_n to match. Off (the prod state) the dry run is
  main's: no resolve call and the static block.

Proof it can fail (seeded 2026-12-10, each reversed): dropping
``UNIVERSE_TOO_LARGE`` from ``_DRY_RUN_REFUSALS`` reds exactly the two refusal
arms (the dry run answers "valid" with a ``resolve_error``); dropping the
``_picks_on() and u.mode == "top_volume"`` arm of ``_needs_server_resolve``
reds exactly ``test_a_flat_top_n_previews_the_resolved_count``. The off,
under-cap and not-sent controls stay green under both.
"""

from __future__ import annotations

import pytest
from keel.errors import ValidationError

from pipeline_engine import universe_picks_switch as sw

from . import test_compose_class_universe as cu


_outcomes = cu._outcomes
stub_validation = cu.stub_validation
_Client = cu._Client
_RESOLVE = cu._RESOLVE
_dry_run = cu._dry_run
_resolution = cu._resolution
_src = cu._src

ALL_BOTH = _src(
    'Universe(mode="top_volume", picks=[{"classes": ["crypto"], "all": True}, '
    '{"classes": ["stocks"], "all": True}])'
)
INCLUDED_PAST = _src(
    'Universe(mode="top_volume", top_n=195, inclusions=["A1", "A2", "A3", "A4", "A5", "A6"])'
)
FLAT_200 = _src('Universe(mode="top_volume", top_n=200)')
BASKET_201 = _src("Universe(symbols=[" + ", ".join(f'"C{i:03d}"' for i in range(201)) + "])")


def _names(n: int) -> list[str]:
    return [f"C{i:03d}" for i in range(n)]


@pytest.fixture
def picks(monkeypatch):
    """KEEL_UNIVERSE_PICKS on (the staging state), reset on both sides."""
    monkeypatch.setenv(sw.ENV_VAR, "on")
    sw.reset_universe_picks_switch()
    yield
    monkeypatch.delenv(sw.ENV_VAR, raising=False)
    sw.reset_universe_picks_switch()


@pytest.fixture
def picks_off(monkeypatch):
    monkeypatch.delenv(sw.ENV_VAR, raising=False)
    sw.reset_universe_picks_switch()
    yield
    sw.reset_universe_picks_switch()


def _too_large(count: int) -> ValidationError:
    return ValidationError(
        f"A universe can hold at most 200 markets; this one asks for {count}. "
        "Lower the picks' sizes, or drop a pick.",
        error_code="UNIVERSE_TOO_LARGE",
    )


@pytest.mark.parametrize(
    "source,switch,count",
    [(ALL_BOTH, "picks", 286), (INCLUDED_PAST, "picks_off", 201)],
    ids=["all-crypto-and-stocks", "inclusions-past-the-cap"],
)
def test_a_universe_its_save_refuses_for_size_fails_the_dry_run(
    stub_validation, request, source, switch, count
):
    request.getfixturevalue(switch)
    client = _Client({_RESOLVE: _too_large(count)})
    with pytest.raises(ValidationError) as exc:
        _dry_run(source, client)
    assert exc.value.error_code == "UNIVERSE_TOO_LARGE"
    assert str(exc.value).startswith(
        f"A universe can hold at most 200 markets; this one asks for {count}."
    )
    assert len(client.resolves()) == 1


def test_CONTROL_a_universe_at_the_cap_previews_its_count(stub_validation, picks):
    client = _Client({_RESOLVE: _resolution(_names(200))})
    u = _dry_run(ALL_BOTH, client)["universe"]
    assert u["source"] == "resolved" and u["resolved_count"] == 200
    assert "resolve_error" not in u


def test_a_declared_size_past_the_cap_is_not_sent(stub_validation, picks):
    """The validator refuses a 201-name basket in this dry run; the server is
    not asked to resolve what neither will keep."""
    client = _Client()
    _dry_run(BASKET_201, client)
    assert client.resolves() == []


def test_a_flat_top_n_previews_the_resolved_count(stub_validation, picks):
    """MCP.md journey 2: ``top_n=200`` previewed as 200 while 179 crypto perps
    exist. The preview now holds the count the save will store."""
    client = _Client({_RESOLVE: _resolution(_names(179), supply_before_filters=179)})
    u = _dry_run(FLAT_200, client)["universe"]
    assert [b["top_n"] for b in client.resolves()] == [200]
    assert u["source"] == "resolved" and u["resolved_count"] == 179
    assert u["top_n_written_down"] == {
        "requested": 200,
        "achievable": 179,
        "reason": "venue can supply 179 of 200 requested assets",
    }
    assert u["note"] == (
        "The venue lists 179 of the 200 markets asked for, so the save holds 179 and sets "
        "top_n to match."
    )


def test_CONTROL_off_a_flat_top_n_dry_run_is_mains(stub_validation, picks_off):
    client = _Client()
    u = _dry_run(FLAT_200, client)["universe"]
    assert client.resolves() == []
    assert u["source"] == "unresolved" and u["resolved_count"] is None
    assert "top_n_written_down" not in u
