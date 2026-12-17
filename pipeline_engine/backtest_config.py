"""Canonical financial configuration for every backtest boundary and engine."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


#: The most gross leverage (sum of |weight| on a bar) the platform runs, in a
#: backtest and live alike (Q-2440, founder ruling 2026-10-05). A bar whose
#: target weights sum past it is scaled down pro-rata to it, and the backtest
#: says so in a run warning. ``LeverageCap(max_leverage=...)`` accepts at most
#: this. ONE owner: the live planner (``execution.engine_planner``, whose
#: images carry no pipeline_engine) mirrors it, pinned equal by its test.
#: ``BacktestConfig.leverage`` is a separate account-margin model.
PLATFORM_MAX_GROSS_LEVERAGE = 10.0

#: The most gross weight one builder dex may carry on a bar (HM-8, founder
#: 2026-11-23): an account's xyz notional is capped at 1x account value, in a
#: backtest, on paper and live alike, applied after the platform gross cap by
#: ``execution.builder_dex_cap`` (S04a §5.6.3). ONE owner: that module mirrors
#: it for images without pipeline_engine, pinned equal by
#: ``execution/engine_planner_test``. Native weights are never scaled by it.
PLATFORM_MAX_BUILDER_DEX_GROSS = 1.0


class BacktestConfig(BaseModel):
    """Validated backtest financial settings with existing engine defaults.

    ``as_overrides`` preserves which values the caller explicitly supplied so
    API, database, and queue payloads can remain sparse while both execution
    engines resolve the same defaults from this model.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    init_cash: float = Field(
        default=10_000.0,
        ge=0.0,
        le=1_000_000_000.0,
        allow_inf_nan=False,
        description="Starting capital, in dollars (default 10000).",
    )
    fees: float = Field(
        default=0.00045,
        ge=0.0,
        le=1.0,
        allow_inf_nan=False,
        description="Fee rate per fill, as a decimal (default 0.00045).",
    )
    slippage: float = Field(
        default=0.00045,
        ge=0.0,
        le=1.0,
        allow_inf_nan=False,
        description="Adverse slippage per fill, as a decimal (default 0.00045).",
    )
    leverage: float = Field(
        default=20.0,
        gt=0.0,
        le=100.0,
        allow_inf_nan=False,
        description=(
            "Account margin cap (max 100). Positions are sized by the pipeline; "
            "this only bounds borrowing. Default 20."
        ),
    )

    def as_overrides(self) -> dict[str, float]:
        """Return only settings explicitly supplied by the caller."""
        return self.model_dump(exclude_unset=True)


#: What a backtest's fee is made of (lane FEEWORDS; founder, 2026-12-17: "it should just be clear, that is all, and
#: what the fee is made up [of]"). A backtest's default fee is Hyperliquid's taker fee; paper and live charge that plus
#: Keel's builder fee, so the same word "fee" named two things and an agent read the gap as a mismatch. ONE owner:
#: keel-api serves :func:`fee_makeup` on every read of a run (``fee_makeup``) and in a run's costs sentence, and the
#: SDK, the CLI and keel-app read what it serves, never a copy. No number moves.
FEE_IS_TAKER = "Hyperliquid's taker fee"
FEE_IS_SET = "the rate set for this run"
#: The builder fee's name, which every sentence below and research's footing words (``research.page_facts``) read.
BUILDER_FEE = "Keel's builder fee"
BUILDER_FEE_LEFT_OUT = f"without {BUILDER_FEE}, which paper and live add"
BUILDER_FEE_ADDED = f"with {BUILDER_FEE} charged on top"
#: The same fee as the listed connector names it (Q-10985, lane FIXCI3): D-12 keeps the term "builder fee" off every
#: listed agent surface (the SDK's G4 commerce scan, `\bbuilder fees?\b`), so the Claude and ChatGPT directory
#: connector says what the fee is made of with this neutral name; every other surface keeps :data:`BUILDER_FEE`.
KEEL_FEE = "Keel's fee"


def listed_fee_words(words: str) -> str:
    """``words`` (any sentence built here) as the listed connector serves it: :data:`BUILDER_FEE` named
    :data:`KEEL_FEE`. The same sentence with one name swapped, never a second wording."""
    return words.replace(BUILDER_FEE, KEEL_FEE)


def fee_makeup(fees: float, *, builder_included: bool = False) -> str:
    """What a run's fee rate ``fees`` is made of, in words: Hyperliquid's taker fee when it is the default rate, else
    the rate the run was given; and whether Keel's builder fee is in it. A user backtest charges no builder fee
    (``builder_included`` False); a paper parity reference charges it on top of its venue rate (True)."""
    default = BacktestConfig.model_fields["fees"].default
    base = FEE_IS_TAKER if math.isclose(fees, default, rel_tol=1e-9, abs_tol=0.0) else FEE_IS_SET
    return f"{base}, {BUILDER_FEE_ADDED if builder_included else BUILDER_FEE_LEFT_OUT}"


def adapt_legacy_initial_capital(config: Mapping[str, Any]) -> dict[str, Any]:
    """Map the SDK's one documented legacy alias to the canonical key.

    This is intentionally opt-in at the SDK boundary. API, queue, chat, and
    executor inputs accept canonical keys only.
    """
    adapted = dict(config)
    if "initial_capital" not in adapted:
        return adapted
    if "init_cash" in adapted:
        raise ValueError("backtest config cannot contain both initial_capital and init_cash")
    adapted["init_cash"] = adapted.pop("initial_capital")
    return adapted


__all__ = [
    "PLATFORM_MAX_BUILDER_DEX_GROSS",
    "PLATFORM_MAX_GROSS_LEVERAGE",
    "BUILDER_FEE",
    "BUILDER_FEE_ADDED",
    "BUILDER_FEE_LEFT_OUT",
    "FEE_IS_SET",
    "FEE_IS_TAKER",
    "KEEL_FEE",
    "BacktestConfig",
    "adapt_legacy_initial_capital",
    "fee_makeup",
    "listed_fee_words",
]
