"""The one prod switch for the universe-picks feature: ``KEEL_UNIVERSE_PICKS``.

Founder rule (2026-12-07): the picks feature (per-class ``picks``, ``all``,
``top_fraction``, ``min_history``, ``exclude_tags``; the one label renderer's
new words; the header ``total`` as the resolved count; G8) is ON in staging
and OFF in prod until the founder says. OFF equals main exactly:

- a declaration using any of the five new fields is refused with one plain
  sentence (:data:`UNIVERSE_PICKS_NOT_AVAILABLE_WORDS`) at the API boundary
  (keel-api's save gate and ``POST /v1/universe/resolve``);
- labels stay HEAD's words ("Top 30 by volume · Crypto"), with no "+ N named";
- the card header's ``total`` stays what main shows;
- G8 is off, so a save behaves as main;
- ``/resolve`` carries no ``pick_counts``;
- chat and the SDK/MCP serve the pre-picks live text, so no agent offers what
  the API refuses.

The switch is read ONCE per process (:func:`universe_picks_enabled` caches
the first read), is OFF when unset, and a misspelt value fails the process at
startup: every service that reads it calls :func:`validate_universe_picks_switch`
in its lifespan (keel-api, chat-api, mcp-server). ``on`` / ``off`` are the
only values. This module is stdlib-only and vendored into the SDK.

Quick Start:
    >>> from pipeline_engine.universe_picks_switch import universe_picks_enabled
    >>> universe_picks_enabled() in (True, False)
    True
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any


__all__ = [
    "ENV_VAR",
    "PICK_MODEL_FIELD_NAMES",
    "UNIVERSE_PICKS_NOT_AVAILABLE_CODE",
    "UNIVERSE_PICKS_NOT_AVAILABLE_WORDS",
    "UniversePicksSwitchError",
    "declared_pick_fields",
    "reset_universe_picks_switch",
    "universe_picks_enabled",
    "validate_universe_picks_switch",
]

ENV_VAR = "KEEL_UNIVERSE_PICKS"
_VALUES = {"on": True, "off": False}

#: The five Universe fields the switch gates (design §3.2; the DSL's
#: ``PICK_MODEL_FIELDS`` plus ``exclude_tags``).
PICK_MODEL_FIELD_NAMES: tuple[str, ...] = (
    "picks",
    "all",
    "top_fraction",
    "min_history",
    "exclude_tags",
)

#: The refusal's code and its one plain sentence (user-facing: no internals).
UNIVERSE_PICKS_NOT_AVAILABLE_CODE = "UNIVERSE_PICKS_NOT_AVAILABLE"
UNIVERSE_PICKS_NOT_AVAILABLE_WORDS = "Per-class picks aren't available yet."


class UniversePicksSwitchError(RuntimeError):
    """``KEEL_UNIVERSE_PICKS`` holds a value other than ``on`` / ``off``."""


def _read() -> bool:
    raw = os.environ.get(ENV_VAR)
    if raw is None or raw == "":
        return False
    value = _VALUES.get(raw.strip().lower())
    if value is None:
        raise UniversePicksSwitchError(
            f"{ENV_VAR} must be 'on' or 'off' (unset means off); got {raw!r}"
        )
    return value


_cached: bool | None = None


def universe_picks_enabled() -> bool:
    """Whether the picks feature is on, read once per process (OFF when unset)."""
    global _cached
    if _cached is None:
        _cached = _read()
    return _cached


def validate_universe_picks_switch() -> bool:
    """Read the switch at startup; a misspelt value raises
    :class:`UniversePicksSwitchError` so the process fails before serving.
    Returns the value read."""
    global _cached
    _cached = _read()
    return _cached


def reset_universe_picks_switch() -> None:
    """Test seam: forget the cached read so the next call re-reads the env."""
    global _cached
    _cached = None


def _get(declaration: Any, name: str) -> Any:
    if isinstance(declaration, Mapping):
        return declaration.get(name)
    return getattr(declaration, name, None)


def declared_pick_fields(declaration: Any) -> tuple[str, ...]:
    """The pick-model fields ``declaration`` sets (a ``UniverseSpec``, a
    universe dict or a request model), in :data:`PICK_MODEL_FIELD_NAMES`
    order; empty for every declaration main accepts today. ``None`` and an
    empty ``exclude_tags`` list are "not set" (the DSL reads both as absent)."""
    out = []
    for name in PICK_MODEL_FIELD_NAMES:
        value = _get(declaration, name)
        if value is None:
            continue
        if name == "exclude_tags" and isinstance(value, (list, tuple)) and not value:
            continue
        out.append(name)
    return tuple(out)
