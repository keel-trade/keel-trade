"""A refusal's line for the person, on the card (card audit F4, Q-9793).

Founder (2026-12-16): cards are for the person; tools, CLI and text are for the agent. A card that drew a refusal
drew the agent's message: the study card's refusal row read "A map needs axes: 1 to 3 settings to vary, each
SettingAxis(address, [values], name=…) with an address copied from the strategy's list of settings." (l2-308), and
the backtest, compare, screener and terminal error lines draw ``message`` the same way.

Level 1's refusal shape names the refusal's one cause (``keel.errors.REFUSAL_CAUSES``). With it, every card tool's
refusal serves ``detail.card_words``, the person's line for that cause, unless the server already served one
(``detail.card_words``, or a study's ``detail.cause.words``). The cards draw it in place of the message; the text
block and ``message`` keep the agent's words whole. A refusal with no ``cause`` (level 1 off) is unchanged (QD-86).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


__all__ = [
    "REFUSAL_CARD_FALLBACK",
    "REFUSAL_CARD_WORDS",
    "refusal_card_words",
    "with_card_limit_view",
]

#: One person line per refusal cause (``keel.errors.REFUSAL_CAUSES``, the same keys; a test holds them equal). They
#: describe; none names a plan, a tool, a field or an id.
REFUSAL_CARD_WORDS: dict[str, str] = {
    "plan_limit": "This account's allowance for this is used up until it resets.",
    "slot_limit": "Every slot for this is in use.",
    "clock_limit": "That timeframe is faster than this account's plan runs.",
    "size_limit": "This is larger than one request can run; a smaller one can.",
    "locked_part": "This part is not included in this account's plan.",
    "not_found": "Keel couldn't find what this names.",
    "not_supported_yet": "This isn't available on this account or service yet.",
    "not_on_surface": "This isn't available here; it is in the Keel web app.",
    "invalid_input": "This can't run as asked; your agent has what to change.",
    "conflict": "This changed after it was read; it needs a fresh look.",
    "auth_required": "Your Keel sign-in doesn't cover this.",
    "user_step": "This needs a step only you can take, in the Keel web app.",
    "rate_limited": "Too many requests in a short time; it can run again shortly.",
    "service_error": "Keel couldn't finish this one.",
}

#: A cause this table does not know (a newer server's): still a person line, never the agent's message.
REFUSAL_CARD_FALLBACK = "This didn't run; your agent has the details."


def refusal_card_words(envelope: Mapping[str, Any]) -> dict[str, Any]:
    """``envelope`` with ``detail.card_words`` set to its cause's person line, where it carries level 1's ``cause``
    and neither ``detail.card_words`` nor ``detail.cause.words``; otherwise ``envelope`` unchanged (a copy)."""
    cause = envelope.get("cause")
    if not isinstance(cause, str) or not cause:
        return dict(envelope)
    detail = envelope.get("detail")
    if detail is None:
        detail = {}
    if not isinstance(detail, Mapping):
        return dict(
            envelope
        )  # a detail of another shape is the server's; the card keeps today's line
    said = detail.get("cause") if isinstance(detail.get("cause"), Mapping) else {}
    if detail.get("card_words") or said.get("words"):
        return dict(envelope)
    words = REFUSAL_CARD_WORDS.get(cause, REFUSAL_CARD_FALLBACK)
    return {**envelope, "detail": {**detail, "card_words": words}}


def with_card_limit_view(envelope: Mapping[str, Any]) -> dict[str, Any]:
    """Card audit F6 (Q-9791, founder QD-104): a plan-limit refusal that is not a handoff (a screen's cap, a research
    wall) with the card's plan-free words as ``limit_view`` (``_handoff.card_limit_view``), from the limit block it
    carries (``example``, else ``detail``); the screener card draws them in place of the message, which names plans
    for the agent. A refusal that already carries ``limit_view``, is no plan limit, or whose block the card words
    cannot render is returned as it came; level 1 on or off alike (a plan name on a card breaks ChatGPT §5.1)."""
    from ._channels import is_plan_limit_envelope
    from ._handoff import card_limit_view

    out = dict(envelope)
    if "limit_view" in out or not is_plan_limit_envelope(out):
        return out
    for key in ("example", "detail"):
        info = out.get(key)
        if isinstance(info, Mapping) and isinstance(info.get("unit"), str):
            try:
                view = card_limit_view(dict(info))
            except Exception:  # noqa: BLE001 — a block the card words cannot render keeps today's card (the message)
                return out
            if view.get("headline"):
                out["limit_view"] = view
            return out
    return out
