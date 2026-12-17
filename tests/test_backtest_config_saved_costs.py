"""What an omitted ``config`` means on a backtest run (Q-10940).

keel-api applies the account's saved costs and cash to every fee, slippage and starting-capital value a run neither
gives nor copies (``routers/backtests.py`` ``saved_defaults``, RW-41), and only then the platform defaults. The
parameter's description said "Omitted, the platform defaults apply", so ``keel backtest run --help`` contradicted the
run it described (L4-10: the help read "platform defaults" while the run applied the saved costs).

The description is hosted text (the listed surface), so it may not grow (QD-85): the new words fit in the old length.

SEED (recorded in the commit): the old sentence put back reds ``test_an_omitted_config_names_the_saved_costs_first``
and the CLI arm; the length arm and the alias control stay green.

Q-10985 (lane FEEWORDS2; founder, 2026-12-17: "what the fee is made up [of]"): the defaults it falls back to carry no
Keel builder fee, which paper and live add, and the words are one character shorter than Q-10940's. SEED: Q-10940's
sentence put back reds the builder-fee arm and the CLI arm; the length arm and the alias control stay green.
"""

from __future__ import annotations

import click
from click.testing import CliRunner
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._cli_adapter import register_all
from keel.tools.outcomes.backtest_run import _sdk_backtest_config_schema


_bootstrap()

#: The description before Q-10940, the length the hosted surface already spent on it.
OLD = (
    "Optional cost-model settings for this run: starting capital, fee rate and slippage rate. "
    "Omitted, the platform defaults apply."
)
#: Q-10940's description, which Q-10985's may not outgrow (hosted text, no growth).
Q10940 = (
    "This run's starting capital, fee rate and slippage rate. Omitted, the saved costs and "
    "cash apply, else the platform defaults."
)


def _description() -> str:
    return _sdk_backtest_config_schema()["description"]


def test_an_omitted_config_names_the_saved_costs_first() -> None:
    text = _description()
    assert "saved costs" in text and "the defaults" in text
    assert text.index("saved costs") < text.index("the defaults")
    assert "the platform defaults apply" not in text


def test_the_defaults_say_they_carry_no_builder_fee() -> None:
    assert _description().endswith("else the defaults (no Keel builder fee).")


def test_the_hosted_words_do_not_grow() -> None:
    assert len(_description()) <= len(Q10940) <= len(OLD)


def test_the_cli_help_says_the_same() -> None:
    root = click.Group("keel")
    register_all(root, OUTCOMES)
    out = CliRunner().invoke(root, ["backtest", "run", "--help"], terminal_width=400)
    assert out.exit_code == 0, out.output
    flat = " ".join(out.output.split())
    assert "Omitted, saved costs and cash apply, else the defaults (no Keel builder fee)." in flat
    assert "the platform defaults apply" not in flat


def test_control_the_deprecated_alias_is_unchanged() -> None:
    schema = _sdk_backtest_config_schema()
    assert schema["properties"]["initial_capital"]["deprecated"] is True
