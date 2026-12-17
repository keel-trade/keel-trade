"""`keel universe set` and `keel universe resolve` under the universe-picks design (§4.5).

- `set` takes `--picks` (JSON), `--all`, `--top-fraction`, `--min-history` and
  `--exclude-tags`, writes them into the declaration and sends them to the
  resolver; `--exclude-tags` is a choice over the DSL's tag vocabulary.
- `resolve` prints the server's `label`, `class_counts` and `pick_counts`: in the
  write-back payload, and on stderr for the piped form (the source stays on
  stdout, pipeable).

Controls: a `set` with none of the flags writes HEAD's declaration and sends
HEAD's body; a server that reports no label leaves the payload HEAD's.

Seed (in process): `_pick_count_line` without its floor arm renders the same
line for a floored and an unfloored pick (the test asserts they differ).
"""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner
from keel.cli.main import cli  # first: the commands module imports main's helpers

from keel.cli.commands.universe import _pick_count_line  # noqa: E402 (after main, see above)
from pipeline_engine.dsl import parse_strategy
from pipeline_engine.dsl.spec import UNIVERSE_TAGS




@pytest.fixture(autouse=True)
def _universe_picks_on(monkeypatch):
    """KEEL_UNIVERSE_PICKS on: this module pins the picks words (the ON arm); the OFF
    arm, main's words, is ``libs/pipeline_engine/universe_picks_switch_off_test.py``."""
    from pipeline_engine import universe_picks_switch as _sw

    monkeypatch.setenv(_sw.ENV_VAR, "on")
    _sw.reset_universe_picks_switch()
    yield
    _sw.reset_universe_picks_switch()


STRATEGY = (
    'Globals(target_timeframe="1d")\n'
    'Universe(mode="top_volume", top_n=30)\n'
    'Execution(rebalance="every_bar")\n'
    "Pipeline([\n    PriceDataLoader(),\n    ROC(period=8),\n])\n"
)

PICK_COUNTS = [
    {"classes": ["crypto"], "size": {"top_n": 50}, "min_history": None, "pool": 179, "after_history_floor": 179, "taken": 50},
    {"classes": ["stocks"], "size": {"top_n": 10}, "min_history": "180d", "pool": 107, "after_history_floor": 84, "taken": 10},
]


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def stub_api(monkeypatch):
    captured: dict = {}
    answer: dict = {
        "resolved": ["BTC", "ETH", "xyz:NVDA"],
        "resolved_at": "2026-12-07T00:00:00+00:00",
        "count": 3,
    }

    class _StubClient:
        def post(self, path: str, json: dict):
            captured["path"] = path
            captured["body"] = json
            return dict(answer)

    monkeypatch.setattr("keel.client.KeelClient", _StubClient)
    captured["answer"] = answer
    return captured


def _json_body(output: str) -> dict:
    """The JSON payload: the runner mixes stderr (a resolve warning line) into the output."""
    return json.loads(output[output.index("{") :])


def _universe(path) -> object:
    return parse_strategy(path.read_text()).universe


def test_set_writes_two_picks_and_sends_them(runner, tmp_path, stub_api):
    path = tmp_path / "s.strategy"
    path.write_text(STRATEGY)
    picks = [{"classes": ["crypto"], "top_n": 50}, {"classes": ["stocks"], "top_n": 10}]
    result = runner.invoke(
        cli, ["universe", "set", str(path), "--mode", "top_volume", "--picks", json.dumps(picks)]
    )
    assert result.exit_code == 0, result.output
    assert _universe(path).picks == picks
    assert stub_api["body"]["picks"] == picks and "top_n" not in stub_api["body"]


def test_set_all_stocks_with_a_floor_and_a_tag(runner, tmp_path, stub_api):
    path = tmp_path / "s.strategy"
    path.write_text(STRATEGY)
    result = runner.invoke(
        cli,
        [
            "universe", "set", str(path), "--mode", "top_volume", "--asset-classes", "stocks",
            "--all", "--min-history", "180d", "--exclude-tags", "leveraged_etf",
        ],
    )
    assert result.exit_code == 0, result.output
    u = _universe(path)
    assert u.all is True and u.top_n is None and u.min_history == "180d"
    assert u.exclude_tags == ["leveraged_etf"] and u.asset_classes == ["stocks"]
    body = stub_api["body"]
    assert body["all"] is True and body["min_history"] == "180d"
    assert body["exclude_tags"] == ["leveraged_etf"] and body["asset_classes"] == ["stocks"]


def test_set_top_half_of_commodities(runner, tmp_path, stub_api):
    path = tmp_path / "s.strategy"
    path.write_text(STRATEGY)
    result = runner.invoke(
        cli,
        ["universe", "set", str(path), "--mode", "top_volume", "--asset-classes", "commodities",
         "--top-fraction", "0.5"],
    )
    assert result.exit_code == 0, result.output
    assert _universe(path).top_fraction == 0.5
    assert stub_api["body"]["top_fraction"] == 0.5


def test_set_refuses_a_tag_outside_the_vocabulary_and_bad_picks_json(runner, tmp_path):
    path = tmp_path / "s.strategy"
    path.write_text(STRATEGY)
    bad_tag = runner.invoke(
        cli, ["universe", "set", str(path), "--mode", "top_volume", "--exclude-tags", "leveraged"]
    )
    assert bad_tag.exit_code == 2
    for tag in UNIVERSE_TAGS:
        assert tag in bad_tag.output
    bad_json = runner.invoke(
        cli, ["universe", "set", str(path), "--mode", "top_volume", "--picks", "not json"]
    )
    assert bad_json.exit_code == 2 and "--picks must be a JSON list" in bad_json.output
    assert path.read_text() == STRATEGY  # nothing written


def test_set_without_the_flags_sends_heads_body(runner, tmp_path, stub_api):
    """Control (rule 7)."""
    path = tmp_path / "s.strategy"
    path.write_text(STRATEGY)
    result = runner.invoke(cli, ["universe", "set", str(path), "--mode", "top_volume", "--top-n", "30"])
    assert result.exit_code == 0, result.output
    assert stub_api["body"] == {"mode": "top_volume", "market": "perp", "top_n": 30}
    assert not {"picks", "all", "top_fraction", "min_history", "exclude_tags"} & set(stub_api["body"])


def test_resolve_prints_the_label_and_the_counts(runner, tmp_path, stub_api):
    stub_api["answer"].update(
        label="Top 50 crypto + Top 10 stocks · 6+ months listed",
        class_counts={"crypto": 2, "stocks": 1},
        pick_counts=PICK_COUNTS,
        total=3,
    )
    path = tmp_path / "s.strategy"
    path.write_text(STRATEGY)
    written = runner.invoke(cli, ["universe", "resolve", str(path)])
    assert written.exit_code == 0, written.output
    payload = _json_body(written.output)
    assert payload["label"] == "Top 50 crypto + Top 10 stocks · 6+ months listed"
    assert payload["class_counts"] == {"crypto": 2, "stocks": 1}
    assert payload["pick_counts"] == PICK_COUNTS
    assert payload["resolved_count"] == 3

    piped = runner.invoke(cli, ["universe", "resolve", "-"], input=STRATEGY)
    assert piped.exit_code == 0, piped.output
    err = piped.stderr if hasattr(piped, "stderr") else ""
    out = piped.output
    text = err or out
    assert "universe: Top 50 crypto + Top 10 stocks · 6+ months listed" in text
    assert "classes: crypto 2, stocks 1" in text
    assert "pick: crypto: 50 of 179" in text
    assert "pick: stocks: 10 of 84 with 180d listed (107 listed)" in text
    assert "Universe(" in out  # the source still reaches stdout


def test_resolve_against_an_older_server_is_heads_payload(runner, tmp_path, stub_api):
    """Control and non-vacuity: the three keys come from the server alone."""
    path = tmp_path / "s.strategy"
    path.write_text(STRATEGY)
    result = runner.invoke(cli, ["universe", "resolve", str(path)])
    assert result.exit_code == 0, result.output
    payload = _json_body(result.output)
    assert not {"label", "class_counts", "pick_counts"} & set(payload)


def test_seed_the_count_line_without_its_floor_arm(monkeypatch):
    """SEED: a line that ignores the floor says "10 of 107" for a floored pick."""
    floored, plain = PICK_COUNTS[1], PICK_COUNTS[0]
    assert _pick_count_line(floored) == "stocks: 10 of 84 with 180d listed (107 listed)"
    assert _pick_count_line(plain) == "crypto: 50 of 179"

    def seeded(row: dict) -> str:
        classes = " + ".join(row["classes"])
        return f"{classes}: {row['taken']} of {row['pool']}"

    assert seeded(floored) == "stocks: 10 of 107"  # the red arm: the floor is lost
    assert seeded(plain) == _pick_count_line(plain)  # the control arm agrees
