"""What the caller's plan includes, as the words the tool list carries (research spec 14 §3.7, SC-1; Q-8791).

``keel_research_plan``'s ``template`` field lists the five study types alike to every caller, so an agent could
not tell what the account runs from the place it chooses (production 2026-12-02: an agent read "Study types on
Free: Check." about 90 seconds before planning a Map). The hosted tool list appends one sentence to that field's
description for the caller. It names the study types the account's plan includes by the keys the enum spells, and
no plan (SC-6: a description names no other plan).

One owner for the sentence: the hosted list rewrite (services/mcp-server) calls :func:`template_description_for`
with the ``included`` list keel-api's ``scope.study_types.included`` serves (``platform_auth.pricing.research_block``).
"""

from __future__ import annotations

from collections.abc import Sequence

from ._output_schemas import RESEARCH_INPUT_SCHEMAS


__all__ = ["TEMPLATE_KEYS", "template_description_for", "template_field_words"]

#: The study types as ``keel_research_plan.template``'s enum spells them, in the catalog's order.
TEMPLATE_KEYS: tuple[str, ...] = tuple(
    RESEARCH_INPUT_SCHEMAS["keel_research_plan"]["properties"]["template"]["enum"]
)


def template_field_words(included: Sequence[str]) -> str:
    """The sentence after the ``template`` field's words for one caller: ``This account's plan includes: check.``

    The keys are the enum's own, in the catalog's order whatever order ``included`` came in; a key the enum does not
    spell is not a value the field takes, so it is not named. No study type included (or nothing served) is the
    empty string: the field's description is then left as it is."""
    if isinstance(included, str):
        return ""
    sent = {str(key) for key in included or ()}
    keys = [key for key in TEMPLATE_KEYS if key in sent]
    return f"This account's plan includes: {', '.join(keys)}." if keys else ""


def template_description_for(base: str, included: Sequence[str]) -> str:
    """``base`` (the ``template`` field's description) with :func:`template_field_words` after it; ``base``
    unchanged when there is nothing to say."""
    words = template_field_words(included)
    return f"{base.rstrip()} {words}" if words else base
