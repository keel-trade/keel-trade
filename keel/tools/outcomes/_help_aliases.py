"""Product questions ``keel_help`` had no page to land on (agent-surface-quality Q7; report N §2.3).

The help index is the strategy language's reference, so questions about the product itself got the nearest words
instead: "how do I go live" answered data freshness and maker fees, "paper trading" research steps, "getting
started" a backtest-window rule, "how do I save a note" research verbs, "minimum order size" a rolling low, and
``mcp`` / ``cli`` nothing (Q-11191 left them open). A bare rule code (``UNIVERSE_NOTHING_TRADEABLE``) answered three
unrelated passages while ``rule:UNIVERSE_NOTHING_TRADEABLE`` existed.

:data:`QUESTION_ALIASES` names, for each such question, the addresses that answer it, best first; ``keel_help``
serves the first one this caller is served (the listed profile hides ``skill:deploy-and-monitor`` from a reader not
served its level 1 text, so each list ends with an address served everywhere). Read only after a doc's own name and
the declared aliases miss, so neither ever shadows a doc. A phrase matches whole words of the question, in order,
with ``-`` and ``_`` read as spaces.

What no page says yet: the venue's order minimum. Its alias reads how execution sends orders (the difference to the
target each bar); the minimum itself is filed for a page (see the lane Q handoff).
"""

from __future__ import annotations

import re
from collections.abc import Callable


__all__ = ["QUESTION_ALIASES", "RULE_CODE", "question_address"]

#: (phrases, addresses): the first phrase found in a question picks its addresses; the first served address answers.
QUESTION_ALIASES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        (
            "go live",
            "going live",
            "goes live",
            "live trading",
            "trade live",
            "trading live",
            "real money",
            "real capital",
            "deploy live",
            "take it live",
            "run it live",
        ),
        ("skill:deploy-and-monitor", "operating_core"),
    ),
    (
        (
            "paper trading",
            "paper trade",
            "papertrade",
            "on paper",
            "paper book",
            "paper run",
            "forward test",
            "paper",
        ),
        ("skill:deploy-and-monitor", "operating_core"),
    ),
    (
        (
            "getting started",
            "get started",
            "how to start",
            "where do i start",
            "where to start",
            "first steps",
            "quick start",
            "quickstart",
            "new to keel",
            "first strategy",
        ),
        ("skill:strategy-creation", "strategy_paths"),
    ),
    (
        ("save a note", "add a note", "write a note", "notes", "note"),
        ("skill:backtest-and-analyze", "preferences"),
    ),
    (
        (
            "minimum order",
            "order minimum",
            "min order",
            "minimum trade",
            "smallest order",
            "minimum notional",
        ),
        ("capability_boundaries#how-execution-actually-works",),
    ),
    (("mcp", "mcp server"), ("operating_core",)),
    (("cli", "command line"), ("operating_core",)),
    # F4 (staging: "gold" and "gold and stocks" were a hard not_found): a market-class question reads the markets
    # topic (the caller's live claims: what Keel trades beyond crypto, xyz:GOLD and the rest), and where that is not
    # served, Universe Selection (the Market paragraph: what a Universe may hold). No singular "equity" or "commodity":
    # the alias runs before the search, and "equity curve" or "commodity channel index" are strategy questions.
    (
        (
            "gold",
            "silver",
            "oil",
            "stocks",
            "stock",
            "equities",
            "indices",
            "commodities",
            "fx",
            "forex",
            "currencies",
            "asset class",
            "asset classes",
            "tradfi",
        ),
        ("markets", "universe_selection"),
    ),
)

#: A validation rule code as the rules index writes it (``UNIVERSE_NOTHING_TRADEABLE``, ``TYPE_MISMATCH``).
RULE_CODE = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")


def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))) + " "


def question_address(topic: str, served: Callable[[str], bool]) -> str | None:
    """The first served address :data:`QUESTION_ALIASES` names for ``topic``, or None."""
    said = _words(topic)
    for phrases, addresses in QUESTION_ALIASES:
        if any(f" {p} " in said for p in phrases):
            return next((a for a in addresses if served(a)), None)
    return None
