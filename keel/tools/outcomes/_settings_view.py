"""A version's settings, compact: each settable address with its value and what it is (L2-90, A-19).

No answer listed a strategy's settable addresses with their values, so agents read the 35 to 47 KB strategy, a study
or a diff to find ``step[i].param`` before a ``set`` or a variation (11 calls, 250,000 characters in the audit).
This module renders the address list keel-api already computes (``GET /v1/research/addresses``, served from
``research.addresses``, the one owner of what an address is) as one short line a setting::

    pipeline.step[2].period = 20 (ROC period)

It computes no address itself. Three answers carry it, each with level 1 on: the strategy read
(``strategy_get.py``), a save (``strategy_compose.py``, the DSL lane's) and a run of a version (``backtest_run.py``,
lane C1's); each adds one call to :func:`settings_block`.
"""

from __future__ import annotations

import json
from typing import Any


#: The address read (07 §4.12), the one the strategy read's ``addresses`` pointer names.
ADDRESSES_PATH = "/v1/research/addresses"
#: Rows one read asks for. A strategy of a few steps has tens; past this the block says how many are left and names
#: the read that pages them.
SETTINGS_ROWS_MAX = 60


def _value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def setting_line(row: dict[str, Any]) -> str | None:
    """One row as ``address = value (label)``; a row that cannot be set says why after a dash. None for a row with
    no address."""
    address = row.get("address")
    if not isinstance(address, str) or not address:
        return None
    line = f"{address} = {_value(row.get('value'))}"
    label = row.get("label")
    if isinstance(label, str) and label and label != address:
        line += f" ({label})"
    if row.get("settable") is False:
        said = row.get("why_not_words") or row.get("why_not")
        bound = row.get("bound_to")
        if isinstance(bound, list) and bound:
            said = (
                f"{said}; bound to {', '.join(str(b) for b in bound)}"
                if said
                else f"bound to {', '.join(map(str, bound))}"
            )
        line += f" — not settable{': ' + str(said) if said else ''}"
    return line


def settings_from_page(page: Any, subject: str) -> dict[str, Any] | None:
    """The ``settings`` block of an address page: ``{"lines": [...], "shown": n, "total": N}``, and ``more`` (the
    read that pages the rest) when the page holds fewer than all. None for a page with no rows."""
    if not isinstance(page, dict):
        return None
    rows = [row for row in page.get("data") or [] if isinstance(row, dict)]
    lines = [line for line in (setting_line(row) for row in rows) if line is not None]
    if not lines:
        return None
    total = page.get("rows_total")
    total = int(total) if isinstance(total, int) and total >= len(lines) else len(lines)
    block: dict[str, Any] = {"lines": lines, "shown": len(lines), "total": total}
    cursor = (
        (page.get("pagination") or {}).get("cursor")
        if isinstance(page.get("pagination"), dict)
        else None
    )
    if total > len(lines):
        args: dict[str, Any] = {"subject": subject}
        if cursor:
            args["cursor"] = cursor
        block["more"] = [
            {
                "tool": "keel_research_get",
                "args": args,
                "adds": f"the other {total - len(lines)} settings",
            }
        ]
    return block


def settings_block(client: Any, subject: str) -> dict[str, Any] | None:
    """``subject``'s settings (``Strategy("str_…@3")``, the version's ``study_ref``) read from keel-api's address
    list, or None when the read answers nothing (an older service, Research not served to this account, a version
    whose settings have no single address). A failed read never fails the answer that carries the block."""
    try:
        page = client.get(ADDRESSES_PATH, subject=subject, limit=SETTINGS_ROWS_MAX)
    except Exception:  # noqa: BLE001 - an optional block: the answer it rides on stands without it
        return None
    return settings_from_page(page, subject)


__all__ = [
    "ADDRESSES_PATH",
    "SETTINGS_ROWS_MAX",
    "setting_line",
    "settings_block",
    "settings_from_page",
]
