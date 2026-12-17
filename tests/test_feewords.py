"""FEEWORDS (founder, 2026-12-17): wherever a fee is read, it says what it is made of (Q-10985).

"it should be fine, backtest is just default but people can always run others and studies, and it should just be
clear, that is all, and what the fee is made up [of]". A backtest's default fee is Hyperliquid's taker fee; paper and
live add Keel's builder fee. Paper's fee line said "4.5 bp venue + 3 bp Keel's builder fee" and the backtest's said
"fees 4.5 bps", so an agent set them side by side and read the 3 bp as a mismatch. keel-api now serves the one owner's
words (``pipeline_engine.backtest_config.fee_makeup``) on every run read (``fee_makeup.words``) and on the book read
(``fees.test_is``); these lines read them, never a copy. No number moves.

SEED (recorded in the commit): ``cost_model_block`` ignoring ``fee_makeup`` reds the run and CLI arms, and
``fees_line`` ignoring ``test_is`` reds the paper arm; the controls (an older service that serves neither) stay green.

The listed connector (Q-10985, lane FIXCI3): D-12 keeps "builder fee" off the listed surface (the G4 commerce scan),
so there the same sentences name the fee by the owner's neutral ``KEEL_FEE`` (``_toolsets.served_fee_words``). SEED:
``served_fee_words`` returning its input on every profile reds the two listed arms and the G4 runtime scan; the
full-profile arms above stay green.
"""

from __future__ import annotations

import click
from click.testing import CliRunner
from keel.tools.outcomes import _cli_adapter, _toolsets
from keel.tools.outcomes._backtest_view import cost_model_block
from keel.tools.outcomes._paper_book import fees_line

from tests import _surface_fixtures as sf
from tests.test_cli_json_golden import ON, envelope, result_of


WORDS = "Hyperliquid's taker fee, without Keel's builder fee, which paper and live add"
SERVED = {"backtest_config": {}, "fee_makeup": {"rate": 0.00045, "words": WORDS}}


def test_a_run_says_its_fee_is_the_taker_fee_without_keels_builder_fee():
    line = cost_model_block(SERVED)["line"]
    assert line == (
        "$10,000 starting capital · fees 4.5 bps and slippage 4.5 bps per fill (platform defaults); "
        f"the fee is {WORDS}"
    )


def test_control_an_older_service_that_serves_no_makeup_keeps_todays_line():
    line = cost_model_block({"backtest_config": {}})["line"]
    assert (
        line
        == "$10,000 starting capital · fees 4.5 bps and slippage 4.5 bps per fill (platform defaults)"
    )


def test_the_cli_prints_what_the_fee_is_made_of():
    env = envelope("l2-298-backtest-summarize")
    env["cost_model"] = cost_model_block(SERVED)
    answer = result_of(env)

    @click.command()
    def show():
        _cli_adapter._render(answer, "human", tool_name="keel_backtest_summarize")

    with _toolsets.level1_context(ON):
        out = CliRunner().invoke(show)
    assert out.exception is None, out.exception
    assert f"the fee is {WORDS}" in out.output


PAPER = {
    "paper_bps": 7.5,
    "venue_bps": 4.5,
    "builder_bps": 3.0,
    "test": "btr_test",
    "test_bps": 4.5,
}


def test_a_paper_book_says_its_test_charged_no_builder_fee():
    line = fees_line({**PAPER, "test_is": WORDS})
    assert line == (
        "Fee per fill on a native market: paper charges 7.5 bp (4.5 bp venue + 3 bp Keel's builder fee); its test "
        f"btr_test charged 4.5 bp ({WORDS}), 3 bp less."
    )


def test_control_a_paper_book_on_an_older_service_reads_as_before():
    assert fees_line(PAPER).endswith("its test btr_test charged 4.5 bp, 3 bp less.")


LISTED_WORDS = "Hyperliquid's taker fee, without Keel's fee, which paper and live add"


def test_on_the_listed_connector_a_run_says_keels_fee():
    with sf.listed_env():
        line = cost_model_block(SERVED)["line"]
    assert line.endswith(f"; the fee is {LISTED_WORDS}")
    assert "builder fee" not in line


def test_on_the_listed_connector_a_paper_book_says_keels_fee():
    with sf.listed_env():
        line = fees_line({**PAPER, "test_is": WORDS})
    assert line == (
        "Fee per fill on a native market: paper charges 7.5 bp (4.5 bp venue + 3 bp Keel's fee); its test "
        f"btr_test charged 4.5 bp ({LISTED_WORDS}), 3 bp less."
    )
