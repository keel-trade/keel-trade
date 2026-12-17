"""Level 1 enum values: a value an existing tool's enum gains only while the caller's service lists its capability.

Lane D6 §1 (round 3, lane R3-E). ``keel_paper_control``'s ``action`` gains ``replace`` while the caller's
``/v1/me`` block lists ``books_events``; the action's description is then the level 1 one. Off (no block, an older
service, an account that is not on, the capability not listed), the published enum, the CLI's choices and the
declared-choices refusal are today's, byte for byte.

One table, read by every place an enum is served or enforced, so they cannot disagree:

- the served schema (``_mcp_adapter.effective_input_schema``, the local server and every adapter reading it);
- the CLI's flag choices (``_cli_adapter._cli_input_schema``);
- the declared-choices check (``_declared_choices._allowed``), which otherwise refuses the value before the
  handler on every surface.

The hosted connector and the listed profile keep the reviewed schema: no level 1 enum value is served or accepted
there (``handoffs/D6.md`` §6: "no level 1 input and no ``replace`` on hosted"). A new row is one line in
:data:`LEVEL1_ENUM_PARAMS` and one in :func:`_table`.
"""

from __future__ import annotations

from typing import Any


__all__ = ["LEVEL1_ENUM_PARAMS", "level1_enum_view", "served_level1_values"]

#: ``(tool, parameter)`` whose enum has level 1 values. Kept as names so no tool module is imported until a schema
#: of that tool is served.
LEVEL1_ENUM_PARAMS: frozenset[tuple[str, str]] = frozenset({("keel_paper_control", "action")})


def _table() -> dict[tuple[str, str], tuple[dict[str, str], str]]:
    """``(tool, parameter)`` -> (``{value: capability}``, the parameter's description while a value is served).
    The values live with their tool (``paper_control.PAPER_CONTROL_LEVEL1_ACTIONS``)."""
    from .paper_control import (
        PAPER_CONTROL_LEVEL1_ACTION_DESCRIPTION,
        PAPER_CONTROL_LEVEL1_ACTIONS,
    )

    return {
        ("keel_paper_control", "action"): (
            PAPER_CONTROL_LEVEL1_ACTIONS,
            PAPER_CONTROL_LEVEL1_ACTION_DESCRIPTION,
        )
    }


def _off_surface() -> bool:
    """The hosted connector and the listed profile serve the reviewed schema only."""
    from keel.hosting import is_hosted

    from ._toolsets import is_listed_profile

    return is_listed_profile() or is_hosted()


def served_level1_values(tool_name: str, param: str) -> tuple[list[Any], str | None]:
    """The level 1 values ``tool_name``'s ``param`` takes for THIS caller now, and the parameter's description while
    any is served; ``([], None)`` when none (off, the capability not listed, the hosted or listed surface)."""
    if (tool_name, param) not in LEVEL1_ENUM_PARAMS or _off_surface():
        return [], None
    from ._toolsets import level1_state

    values, description = _table()[(tool_name, param)]
    state = level1_state()
    served = [value for value, capability in values.items() if state.supports(capability)]
    return served, (description if served else None)


def level1_enum_view(tool_name: str, schema: dict) -> dict:
    """``schema`` with each level 1 enum value appended (and its parameter's level 1 description) while this caller
    is served it. The same object when nothing is served, so no published schema moves for a caller who is off."""
    if tool_name == "keel_backtest_compare":
        # Round 3b item 11 (RW-28): `members` alone; the same object when `members` is not served.
        from .backtest_compare import level1_compare_schema

        schema = level1_compare_schema(schema)
    props = schema.get("properties") or {}
    changed: dict[str, dict] = {}
    for tool, param in LEVEL1_ENUM_PARAMS:
        if tool != tool_name or not isinstance(props.get(param), dict):
            continue
        values, description = served_level1_values(tool, param)
        if not values:
            continue
        spec = props[param]
        enum = list(spec.get("enum") or [])
        changed[param] = {
            **spec,
            "enum": enum + [value for value in values if value not in enum],
            **({"description": description} if description else {}),
        }
    if not changed:
        return schema
    return {**schema, "properties": {**props, **changed}}
