"""Host walk 2026-12-17 (release build dev-4bb2fd3), lane CARDS: the compare card and the run strip.

D8 (Q-10715): "Compare my last two backtests" on claude.ai compared three runs of ONE saved version (the original,
a run at double costs, a run with a later start). Every column and legend entry read "v1"; only the prose told them
apart. The label is the SDK's (`view.runs[i].label`), and a one-strategy compare named runs only by version and what
the version changed, which three runs of one version share. Each envelope here comes from the REAL
`keel_backtest_compare` handler (keel-api faked at `KeelClient.get`), and the card arms draw it in real Chromium on the
full and the listed compare card (the hosted connector serves the listed twin) through
``tests/fixtures/cards/c_walk1217_compare_check.mjs``. The card arms skip (never silently pass) without node or
Playwright.

Proofs it can fail (run 2026-12-17, each reversed by reversing the exact edit; recorded in the ledger entries):

* D8: `labels = _tell_runs_apart(labels, details)` made `labels = labels` in `backtest_compare.py` -> the label,
  markdown, settings and both card arms red ("v1" three times, 4 red); the controls (level 1 off, versions,
  cross-strategy, the counts) green.
* D11: `middleTruncate` in `host-adapter-listed.js` returned to the character cut (the word candidates skipped) ->
  the listed strip arms red ("Top-20 ro…/short)"); the full arms, the short-name control and the cut-happened count
  green.

D11 (Q-10716): the run strips read "Top-20 ro…/short)" and "Top-20 mo…ntrol)": the adapters' middle cut (Q-1780)
counted characters, so both of its cuts landed inside words. A cut name is now whole words around one ellipsis, on
the full and the listed backtest card (the hosted strips are the listed twin's).

Proof it is not vacuous: the card drew one column, one legend entry and one narrow block per run, and the sources
really resolved (the spec diffs say "identical"): counts no seed moves.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
from unittest.mock import patch

import pytest
from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _toolsets
from keel.tools.outcomes import backtest_compare as _bt_cmp_mod  # noqa: F401
from keel.tools.outcomes._base import ToolContext
from keel.widgets import build_card_html


HERE = pathlib.Path(__file__).resolve().parent
CHECK = HERE / "fixtures" / "cards" / "c_walk1217_compare_check.mjs"
PLAYWRIGHT = HERE.parents[3] / "services" / "keel-app" / "node_modules" / "playwright"

_SRC = """\
Globals(target_timeframe="1d")
Universe(mode="dynamic", top_n=20)
Execution(rebalance="every_bar")
Pipeline([
    PriceDataLoader(timeframe="1d"),
    TimeSeriesMeanReversionForecast(k=20),
    ForecastScaler(),
    ForecastWeightNormalizer(),
])
"""
NAME = "Top-20 rolling momentum (long/short)"
#: The walk's three runs: the baseline at double costs, a later start, the original.
WALK = (
    ("2024-07-27", {"fees": 0.0009, "slippage": 0.0009}),
    ("2024-09-30", {}),
    ("2024-07-27", {}),
)
WANT = ["v1 · 2× costs", "v1 · from Sep 30, 2024", "v1"]
#: Level 1 as the walk's hosted caller had it (the compare's `comparable` read; QD-117: every flag on).
ON = _toolsets.Level1State(on=True, capabilities=frozenset({"comparable"}))
OFF = _toolsets.LEVEL1_OFF


def _detail(i: int, start: str, config: dict, *, seq: int = 1, sid: str = "str_top20") -> dict:
    return {
        "id": f"btr_{sid}_{i}",
        "status": "COMPLETED",
        "strategy_id": sid,
        "strategy_name": NAME,
        "sequence_number": seq,
        "commit_id": f"c_{sid}_{seq}",
        "engine": "native",
        "start_date": start,
        "end_date": "2026-12-17",
        "queued_at": f"2026-12-17T08:0{i}:00Z",
        "backtest_config": config,
        "metrics": {
            "sharpe_ratio": 0.47 + 0.1 * i,
            "total_return": 30.0 + 5 * i,
            "max_drawdown": -56.1 + i,
            "win_rate": 37.4 + i,
        },
    }


def _curve(i: int) -> dict:
    points = [
        {"t": f"2025-{m:02d}-01T00:00:00", "equity": 10000.0 * (1 + 0.01 * m * (i + 1))}
        for m in range(1, 13)
    ]
    return {"points": points, "start": "2025-01-01", "end": "2025-12-01", "source_points": 12}


def _envelope(details: list[dict], message: str = "Create " + NAME, state=ON) -> dict:
    by_id = {d["id"]: (i, d) for i, d in enumerate(details)}

    def fake_get(path, **_kw):
        if path.startswith("/v1/backtests/") and path.endswith("/curve"):
            return _curve(by_id[path.split("/")[3]][0])
        if path.startswith("/v1/backtests/"):
            return by_id[path.rsplit("/", 1)[1]][1]
        for d in details:
            base = f"/v1/strategies/{d['strategy_id']}/versions/{d['commit_id']}"
            if path == f"{base}/source":
                return {"source": _SRC}
            if path == base:
                return {"message": message}
        if path.startswith("/v1/strategies/") or path.startswith("/v1/backtests/"):
            raise AssertionError(f"unexpected GET {path}")
        # A level 1 read this test does not serve (the comparable verdict): not read, named as such.
        raise KeelError(f"not served here: {path}", error_code="not_found")

    ctx = ToolContext(is_tty=False, app_url="https://app.usekeel.io")
    with patch("keel.client.KeelClient.get", side_effect=fake_get), _toolsets.level1_context(state):
        return (
            OUTCOMES["keel_backtest_compare"]
            .handler({"backtest_ids": [d["id"] for d in details]}, ctx)
            .to_envelope()
        )


def _walk_envelope() -> dict:
    return _envelope([_detail(i, start, config) for i, (start, config) in enumerate(WALK)])


def _labels(env: dict) -> list[str]:
    return [run["label"] for run in env["view"]["runs"]]


# ── D8: the labels (Q-10715) ───────────────────────────────────────────


def test_d8_the_walks_set_is_three_runs_of_one_version() -> None:
    """Non-vacuity: one strategy, one version, the sources resolved and identical, so nothing but the run's own
    facts can tell the runs apart: counts no label seed moves."""
    env = _walk_envelope()
    assert env["strategy_id"] == "str_top20"
    assert len(env["view"]["runs"]) == 3
    assert [(d or {}).get("pipeline", {}).get("summary") for d in env["spec_diffs"][1:]] == [
        "identical",
        "identical",
    ], env["spec_diffs"]


def test_d8_runs_of_one_version_are_named_by_what_each_departs_in() -> None:
    """The original reads "v1", the variants their difference, in the envelope, the model's markdown and the
    summary line."""
    env = _walk_envelope()
    assert _labels(env) == WANT
    markdown = env["view"]["markdown"]
    assert all(label in markdown for label in WANT), markdown
    assert all(label in env["summary_text"] for label in WANT), env["summary_text"]


def test_d8_runs_equal_in_everything_are_told_apart_by_order() -> None:
    """Nothing of their own differs: the order rule every repeated label already had (earlier, later)."""
    same = _envelope([_detail(0, "2024-07-27", {}), _detail(1, "2024-07-27", {})])
    assert _labels(same) == ["v1 (earlier)", "v1 (later)"]


def test_d8_control_level1_off_is_todays_answer() -> None:
    """CONTROL (green through the seed): off, nothing is relabelled (the answer is today's, as the variation
    names' rule)."""
    off = _envelope(
        [_detail(i, start, config) for i, (start, config) in enumerate(WALK)], state=OFF
    )
    assert _labels(off) == ["v1", "v1", "v1"]


def test_d8_control_labels_that_already_differ_do_not_move() -> None:
    """CONTROL (green through the seed): a compare of versions keeps "v1" / "v2" though their windows differ; a
    cross-strategy compare keeps its strategy-name rule."""
    versions = _envelope(
        [_detail(0, "2024-07-27", {}, seq=1), _detail(1, "2024-09-30", {}, seq=2)], message="save"
    )
    assert _labels(versions) == ["v1", "v2"]
    cross = _envelope(
        [_detail(0, "2024-07-27", {}, sid="str_aaa"), _detail(1, "2024-07-27", {}, sid="str_bbb")]
    )
    assert _labels(cross) == [f"{NAME} · v1 (earlier)", f"{NAME} · v1 (later)"]


def test_d8_settings_that_do_not_move_together_are_named_each() -> None:
    """Fees alone doubled reads as fees, not as "costs"; a capital change reads as capital."""
    env = _envelope(
        [
            _detail(0, "2024-07-27", {}),
            _detail(1, "2024-07-27", {"fees": 0.0009}),
            _detail(2, "2024-07-27", {"init_cash": 50000}),
        ]
    )
    assert _labels(env) == ["v1", "v1 · 9 bps fees", "v1 · $50,000 capital"]


# ── The cards draw it (full and listed twins) ──────────────────────────


def _card(profile: str, kind: str) -> str:
    saved = os.environ.get("KEEL_SERVER_PROFILE")
    try:
        if profile == "listed":
            os.environ["KEEL_SERVER_PROFILE"] = "listed"
        else:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        return build_card_html(kind)
    finally:
        if saved is None:
            os.environ.pop("KEEL_SERVER_PROFILE", None)
        else:
            os.environ["KEEL_SERVER_PROFILE"] = saved


PROFILES = ("full", "listed")


#: The walk's two strip names (claude.ai prompt 1) and the widths a strip is drawn at, a phone to a wide chat.
STRIP_NAMES = (NAME, "Top-20 momentum, today's coins (control)")
STRIP_WIDTHS = (400, 481, 560, 640)


def _strip(name: str) -> dict:
    env = json.loads(
        (HERE / "fixtures" / "cards" / "c_bt_receipt_completed.envelope.json").read_text()
    )
    env["view"]["name"] = name
    env["strategy_name"] = name
    return env


def _arms() -> list[dict]:
    walk = _walk_envelope()
    arms = []
    for profile in PROFILES:
        arms += [
            {"arm": f"cmp-wide/{profile}", "card": f"compare.{profile}", "width": 768, "env": walk},
            {
                "arm": f"cmp-narrow/{profile}",
                "card": f"compare.{profile}",
                "width": 400,
                "env": walk,
            },
            # CONTROL: a short name is shown whole.
            {
                "arm": f"strip-short/{profile}",
                "card": f"backtest.{profile}",
                "width": 560,
                "env": _strip("Momentum"),
            },
        ]
        for i, name in enumerate(STRIP_NAMES):
            for width in STRIP_WIDTHS:
                arms.append(
                    {
                        "arm": f"strip-{i}/{profile}/{width}",
                        "card": f"backtest.{profile}",
                        "width": width,
                        "env": _strip(name),
                    }
                )
    return arms


@pytest.fixture(scope="module")
def drawn(tmp_path_factory) -> dict:
    if shutil.which("node") is None:
        pytest.skip("node is not installed; what a card shows is a DOM rule")
    if not PLAYWRIGHT.exists():
        pytest.skip(f"Playwright is not installed at {PLAYWRIGHT}")
    work = tmp_path_factory.mktemp("walk1217-compare")
    for profile in PROFILES:
        for kind in ("compare", "backtest"):
            (work / f"{kind}.{profile}.html").write_text(_card(profile, kind), encoding="utf-8")
    (work / "arms.json").write_text(json.dumps(_arms()), encoding="utf-8")
    proc = subprocess.run(
        ["node", str(CHECK), "--cards", str(work), "--arms", str(work / "arms.json")],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=HERE.parents[4],
    )
    if not proc.stdout.strip():
        pytest.fail(f"the walk check produced no measurements.\n{proc.stderr[-2000:]}")
    return json.loads(proc.stdout)


@pytest.mark.parametrize("profile", PROFILES)
def test_d8_the_card_drew_every_run(drawn: dict, profile: str) -> None:
    """Non-vacuity: three columns, three legend entries, three narrow blocks."""
    wide, narrow = drawn[f"cmp-wide/{profile}"], drawn[f"cmp-narrow/{profile}"]
    assert len(wide["columns"]) == 3 and len(wide["legend"]) == 3, wide
    assert len(narrow["leads"]) == 3, narrow


@pytest.mark.parametrize("profile", PROFILES)
def test_d8_each_column_and_legend_entry_names_its_run(drawn: dict, profile: str) -> None:
    wide, narrow = drawn[f"cmp-wide/{profile}"], drawn[f"cmp-narrow/{profile}"]
    assert wide["columns"] == WANT, wide
    assert wide["legend"] == WANT, wide
    assert [lead.replace("BASELINE", "").strip() for lead in narrow["leads"]] == WANT, narrow


# ── D11: run strip names cut at word ends (Q-10716) ────────────────────


def _whole_words(shown: str, full: str) -> bool:
    """`shown` is `full`, or whole words of its start, an ellipsis, then whole words of its end (either side may be
    empty only at the end)."""
    if shown == full:
        return True
    parts = shown.split("…")
    if len(parts) != 2 or not parts[0]:
        return False
    head, tail = parts
    words = full.split()
    heads = {" ".join(words[:h]).rstrip(" ,·:;(–-") for h in range(1, len(words))}
    tails = {""} | {" ".join(words[-t:]) for t in range(1, len(words))}
    return head in heads and tail in tails


@pytest.mark.parametrize("profile", PROFILES)
def test_d11_a_long_strip_name_was_really_cut(drawn: dict, profile: str) -> None:
    """Non-vacuity: at a phone's width both walk names are too long for the strip, so the cut runs (a count no
    seed moves: the seed changes HOW a name is cut, not whether)."""
    for i in range(len(STRIP_NAMES)):
        rr = drawn[f"strip-{i}/{profile}/400"]["rrName"]
        assert rr is not None and rr["full"] == STRIP_NAMES[i], rr
        assert rr["shown"] != rr["full"], rr


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("width", STRIP_WIDTHS)
def test_d11_a_cut_strip_name_keeps_whole_words(drawn: dict, profile: str, width: int) -> None:
    for i, name in enumerate(STRIP_NAMES):
        rr = drawn[f"strip-{i}/{profile}/{width}"]["rrName"]
        assert _whole_words(rr["shown"], name), (width, rr)
        assert not rr["clipped"], (width, rr)
        assert rr["title"] == name, rr  # the whole name stays reachable


@pytest.mark.parametrize("profile", PROFILES)
def test_d11_control_a_short_name_is_shown_whole(drawn: dict, profile: str) -> None:
    rr = drawn[f"strip-short/{profile}"]["rrName"]
    assert rr["shown"] == "Momentum" and not rr["clipped"], rr
