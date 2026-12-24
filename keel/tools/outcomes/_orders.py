"""What a call would use before it is made, and what pays for it: the ``dry_run`` and ``funding`` inputs (agentic-finance
contracts, "SDK, CLI and tool names"), shared by every tool that spends an allowance.

A dry run asks keel-api for the same request with ``dry_run`` set. The service resolves the inputs, says whether a
finished run already answers them, and what the call would use, and does nothing else. This module only renders that
answer, and refuses one that does not say it was a dry run: an older service would have run the call.

``funding`` (``plan`` or ``x402``) says what pays for one call. Absent, the client's configured choice, else the
service's default for the owner (the plan for a person, x402 for a wallet). It is never switched on a failure. It is an
input of the CLI and the local server only: a listed connector never publishes it and refuses it
(``_base.LISTED_REFUSED_ARGUMENTS``), and its answers never name a price or a payment (ASQ-7 to ASQ-15).
"""

from __future__ import annotations

from typing import Any

from keel.config import FUNDINGS
from keel.errors import KeelError

from ._base import LEVEL1_INPUT_KEY, ToolContext, level1_input_refusal


__all__ = [
    "DRY_RUN_INPUT",
    "FUNDING_INPUT",
    "NOTHING_RAN",
    "ORDERS_CAPABILITY",
    "asked_dry_run",
    "cost_words",
    "dry_run_answer",
    "funding_given",
    "off_listed",
    "order_fields",
]

#: The capability keel-api lists once the compute routes take ``dry_run`` and ``X-Keel-Funding`` and ``GET /v1/work``
#: answers (``_toolsets.LEVEL1_CAPABILITIES``).
ORDERS_CAPABILITY = "orders"

DRY_RUN_INPUT: dict[str, Any] = {
    "type": "boolean",
    "description": "true: what this call would do and use, with nothing run. Omitted: it runs.",
    LEVEL1_INPUT_KEY: ORDERS_CAPABILITY,
}

FUNDING_INPUT: dict[str, Any] = {
    "type": "string",
    "enum": list(FUNDINGS),
    "description": (
        "What pays for this call: plan (the plan's allowance) or x402 (a payment from the configured wallet). "
        "Omitted: the configured choice, else the account's default. Never switched if one fails."
    ),
    LEVEL1_INPUT_KEY: ORDERS_CAPABILITY,
}

NOTHING_RAN = "Nothing ran, nothing was saved and nothing was used."

#: What a unit is called in a cost line, singular and plural. A unit with no row is refused, never guessed.
_UNIT_WORDS: dict[str, tuple[str, str]] = {
    "indicator_cells": ("indicator value", "indicator values"),
    "backtest_runs": ("backtest", "backtests"),
    "backtest_compute_seconds": ("second of backtest time", "seconds of backtest time"),
    "research_studies": ("study", "studies"),
    "research_compute_seconds": ("second of research time", "seconds of research time"),
    "paper_strategies_max": ("paper strategy slot", "paper strategy slots"),
}


def off_listed() -> bool:
    """Whether this surface may name what pays (the CLI, a local server). The hosted connector and the listed profile
    may not."""
    from keel.hosting import is_hosted

    from ._toolsets import is_listed_profile

    return not (is_listed_profile() or is_hosted())


def asked_dry_run(
    tool_name: str, args: dict, ctx: ToolContext, *, capability: str = ORDERS_CAPABILITY
) -> bool:
    """Whether the caller asked for a dry run. The CLI moves ``--dry-run`` onto the context before the level 1 guard
    reads the arguments, so the service's support is checked here too: an unsupported dry run is refused, never run."""
    asked = args.get("dry_run") is True or bool(getattr(ctx, "dry_run", False))
    if asked:
        from ._toolsets import level1_on

        if not level1_on(capability):
            raise level1_input_refusal(tool_name, ["dry_run"], {"dry_run": capability})
    return asked


def funding_given(tool_name: str, args: dict, ctx: ToolContext) -> dict[str, str]:
    """``{"funding": …}`` for the client call when the caller named one, else ``{}``. Refused on a listed surface:
    dropping it would run the call on a source the caller did not choose.

    ``KEEL_FUNDING=plan`` is a limit for a model: its argument may choose the plan over a payment, never a payment
    over the plan (Q-11283). A person's ``--funding`` still wins over their own setting."""
    value = args.get("funding")
    if value is None:
        return {}
    if not off_listed():
        raise level1_input_refusal(tool_name, ["funding"], {"funding": ORDERS_CAPABILITY})
    from keel.config import FUNDING_ENV, FUNDING_PLAN, FUNDING_X402, funding_choice

    chosen = funding_choice(value)
    if (
        chosen == FUNDING_X402
        and ctx.model_call
        and ctx.get_client().configured_funding == FUNDING_PLAN
    ):
        raise KeelError(
            "This Keel server is set to run on the plan only, so it did not pay for this run.",
            error_code="funding_not_allowed",
            suggestion=f"Leave funding out to use the plan. To allow payments, its owner removes {FUNDING_ENV}=plan.",
        )
    return {"funding": chosen} if chosen else {}


def _unread(what: str) -> KeelError:
    return KeelError(
        f"Keel's answer does not say {what}, so it is not shown as a dry run.",
        error_code="invalid_response",
        suggestion="Try the same dry run again later.",
    )


def _amount(unit: str, amount: Any) -> str:
    if unit not in _UNIT_WORDS or isinstance(amount, bool) or not isinstance(amount, (int, float)):
        raise _unread("what the call would use")
    one, many = _UNIT_WORDS[unit]
    return f"{amount:,} {one if amount == 1 else many}"


def cost_words(cost: Any, *, unit: str) -> str:
    """What the call would use, in one sentence, from the served ``cost``: ``units`` (a number of ``unit``, or a number
    for each unit) or a wallet's ``quote``. A cost this SDK cannot read raises: it is never shown as free."""
    if not isinstance(cost, dict):
        raise _unread("what the call would use")
    units = cost.get("units")
    if units is not None:
        given = units if isinstance(units, dict) else {unit: units}
        said = [_amount(name, amount) for name, amount in given.items() if amount]
        if not said:
            return "It would use nothing."
        return f"It would use {' and '.join(said)} from the plan's allowance."
    quote = cost.get("quote")
    price = quote.get("price_usd") if isinstance(quote, dict) else None
    if not off_listed() or not isinstance(price, str) or not price:
        raise _unread("what the call would use")
    until = quote.get("expires_at")
    return f"It would cost ${price} in USDC{f', a quote held until {until}' if until else ''}."


def _reuse_words(reused: Any) -> str | None:
    if not reused:
        return None
    ref = (
        next(
            (
                reused[k]
                for k in ("id", "backtest_id", "study_id", "deployment_id")
                if reused.get(k)
            ),
            None,
        )
        if isinstance(reused, dict)
        else (reused if isinstance(reused, str) else None)
    )
    named = f" ({ref})" if ref else ""
    state = reused.get("state") if isinstance(reused, dict) else None
    if state not in (None, "delivered"):
        return f"The same work is already under way{named}, so the call would return it."
    return f"A finished run already answers this{named}, so the call would return it."


def order_fields(answer: Any, client: Any) -> dict[str, Any]:
    """What a call that ran says about its order, off the listed connector only: the ``order_id`` ``keel work`` reads
    and, when a wallet paid, the payment. A stored result that was returned instead made no payment."""
    if not off_listed():
        return {}
    out: dict[str, Any] = {}
    order_id = answer.get("order_id") if isinstance(answer, dict) else None
    if isinstance(order_id, str) and order_id:
        out["order_id"] = order_id
    paid = getattr(client, "last_payment", None)
    if isinstance(paid, dict):
        out["payment"] = {k: paid[k] for k in ("price_usd", "network", "payer") if paid.get(k)}
    return out


def dry_run_answer(
    tool_name: str,
    answer: Any,
    args: dict,
    *,
    unit: str,
    notes: str | None = None,
) -> dict[str, Any]:
    """The envelope fields of a dry run: what would run, what it would use, and the call that runs it.

    ``notes`` are sentences said after what it would use."""
    if not isinstance(answer, dict) or answer.get("dry_run") is not True:
        err = KeelError(
            f"Keel did not confirm this {tool_name} call was a dry run, so it may have run.",
            error_code="unexpected_response",
            suggestion="Look for a new run before calling again.",
        )
        err.detail = {"reason": "dry_run_not_confirmed"}
        raise err
    if answer.get("effects"):
        raise _unread("that nothing would be left behind")
    cost = answer.get("cost")
    words = cost_words(cost, unit=unit)
    reuse = _reuse_words(answer.get("reused"))
    served = {k: v for k, v in cost.items() if off_listed() or k == "units"}
    out: dict[str, Any] = {
        "dry_run": True,
        "summary": " ".join(w for w in (NOTHING_RAN, reuse, words, notes) if w),
        "resolved": answer.get("resolved") or {},
        "cost": served,
    }
    if answer.get("reused"):
        out["reused"] = answer["reused"]
    from ._handoff import answer_next_call

    call = answer_next_call(
        tool_name,
        {k: v for k, v in args.items() if k != "dry_run" and v is not None},
        "The same call without `dry_run` runs it.",
    )
    if call is not None:
        out["next_call"] = call
    return out
