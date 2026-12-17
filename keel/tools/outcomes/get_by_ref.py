"""`keel_get`: one or several things by reference, of any kind, one card each (level 1, tool spec T17; lane D7).

A thing could be read only by the tool of its own kind, and many kinds had none: a record, a book's slot, a
portfolio, a study's cell, a part of a strategy. This reads keel-api's ``POST /v1/get`` (lane C4,
``handoffs/C4.md`` §3): 1 to 25 references, answered in the order asked, each as a card or as a miss in its place
(``{"ref", "found": false, "why", "detail"}``). A miss is never a failed call.

- A read: the route writes no row, starts nothing and records no visit.
- It exists only while level 1 is on and the service lists ``find`` (the capability that gates ``/v1/get``).
- On the hosted connector the same read is ``keel_find`` with ``question="get"`` (QD-85): this tool is not in
  ``LISTED_LEVEL1_TOOLS``, so the hosted server never lists it. :func:`read_cards` is the one code both use.

REGISTRATION (the coordinator's, ``handoffs/D7.md``): the module's line in ``OUT/__init__.py::_bootstrap``, its
rows in ``_tool_classes.py`` and ``_annotation_justifications.py``.
"""

# grounded-in: handoffs/C4.md §2 (a card) and §3 (POST /v1/get); system/tool_usage.md (a read returns stored state).

from __future__ import annotations

import re
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, UsageError

from . import register
from ._base import Level1, OutcomeResult, OutcomeTool, ToolContext


#: The capability that gates ``POST /v1/get`` (and ``POST /v1/find``) in keel-api.
FIND_CAPABILITY = "find"
#: The route's bounds (``schemas/graph.py``: 1 to 25 references, each at most 4,096 characters).
REFS_MAX = 25
REF_MAX_CHARS = 4096


def normalise_refs(value: Any, *, tool: str, name: str = "refs") -> list[str]:
    """The references as the route takes them: a list of 1 to 25 non-empty strings, each stripped.

    A single string is one reference (the CLI's ``--refs x`` and a model that sends a bare string). Anything the
    route would refuse is refused here first, before any request, with the input named."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)) or not value:
        raise UsageError(
            f"`{name}` is one to {REFS_MAX} references; none was given, so nothing was read.",
            suggestion=f'{tool} with {name}=["str_…@3", "dep_…"].',
            input={name: value},
        )
    refs: list[str] = []
    for item in value:
        text = item.strip() if isinstance(item, str) else ""
        if not text or len(text) > REF_MAX_CHARS:
            raise UsageError(
                f"Each of `{name}` is a reference of 1 to {REF_MAX_CHARS} characters; {item!r} is not. "
                "Nothing was read.",
                suggestion="A reference as another answer returned it (its `ref`).",
                input={name: value},
            )
        refs.append(text)
    if len(refs) > REFS_MAX:
        raise UsageError(
            f"`{name}` holds {len(refs)} references; a call reads at most {REFS_MAX}. Nothing was read.",
            suggestion=f"Split them over calls of at most {REFS_MAX}.",
            input={name: value},
        )
    return refs


def read_cards(client: Any, refs: list[str]) -> dict[str, Any]:
    """``POST /v1/get`` for ``refs``: ``{cards, asked, found}``, the cards in the order asked.

    The answer is checked for its shape, so a card is never read out of order or a miss read as a thing."""
    answer = client.post("/v1/get", json={"refs": refs})
    cards = answer.get("cards") if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(cards) != len(refs):
        raise KeelError(
            "The get answer has an unsupported shape; nothing was read from it.",
            error_code="invalid_response",
        )
    cards = [library_card(client, card) for card in cards]
    found = sum(1 for card in cards if isinstance(card, dict) and card.get("found") is not False)
    return {"cards": cards, "asked": len(refs), "found": found}


#: A strategy or version reference (``str_…``, ``str_…@1``): the form ``signals search`` returns a library signal by.
_BLOCK_REF = re.compile(r"(str_[A-Za-z0-9_-]+)(?:@(\d+))?")


def library_block(client: Any, ref: str) -> dict[str, Any] | None:
    """L2-86 (A-25): the block read of ``ref`` (``GET /v1/blocks/{id}``, ``keel_blocks_get``'s route) when ``ref`` is
    a ``str_…`` id or version, or None. A Keel library signal is a block of Keel's own account: ``signals search``
    returns it by its ``str_…`` id, and the strategy and get reads, scoped to the caller's account, answer it as not
    found (J04 m1b: 3 calls before ``keel blocks get`` read it). The blocks read serves the library."""
    match = _BLOCK_REF.fullmatch(ref.strip()) if isinstance(ref, str) else None
    if match is None:
        return None
    block_id, version = match.group(1), match.group(2)
    try:
        block = client.get(
            f"/v1/blocks/{seg(block_id)}", **({"version": int(version)} if version else {})
        )
    except Exception:  # noqa: BLE001 - a second read for a miss: when it answers nothing, the miss stands
        return None
    if not isinstance(block, dict) or block.get("block") != block_id:
        return None
    return block


def library_card(client: Any, card: Any) -> Any:
    """A miss whose reference is a block the blocks read serves (a Keel library signal), as that block's card: its
    ``ref`` as asked, its kind, name, scope and outputs, and ``more`` naming the read of its source. Any other card
    is returned as it came."""
    if not (
        isinstance(card, dict) and card.get("found") is False and card.get("why") == "not_found"
    ):
        return card
    ref = card.get("ref")
    block = library_block(client, ref)
    if block is None:
        return card
    out: dict[str, Any] = {"ref": ref}
    for key in ("kind", "name", "scope", "block", "outputs"):
        if block.get(key) is not None:
            out[key] = block[key]
    out["more"] = [
        {
            "tool": "keel_blocks_get",
            "args": {"block": block["block"]},
            "adds": "its source and versions",
        }
    ]
    return out


def misses_line(cards: list[Any]) -> str | None:
    """One sentence naming each reference that was not read, and why; None when every one was."""
    missed = [
        f"{card.get('ref')} ({card.get('why')})"
        for card in cards
        if isinstance(card, dict) and card.get("found") is False
    ]
    if not missed:
        return None
    return "Not read: " + ", ".join(missed) + "."


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    refs = normalise_refs(args.get("refs"), tool="keel_get")
    body = read_cards(ctx.get_client(), refs)
    words = misses_line(body["cards"])
    if words:
        body["words"] = words
    return OutcomeResult(extra=body)


INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["refs"],
    "properties": {
        "refs": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": REFS_MAX,
            "description": (
                "1 to 25 references, each as an answer returned it: a strategy or version (`str_…`, `str_…@3`), a "
                "run (`btr_…`), a study or its output (`stu_…@1/out:…`), a book (`dep_…`), a slot (`slot:dep_…`), a "
                "portfolio (`pfo:paper`), a record (`rec_…`), a project (`prj_…`), a family (`fam:str_…`), a "
                "comparison (`cmp(…)`)."
            ),
        },
    },
}

DESCRIPTION = (
    "Read one or several things by reference, of any kind, one card each in the order asked: a strategy or a "
    "version, a part of one, a run, a study or one of its outputs, a book, a slot, a portfolio, a record, a "
    "project, a family, a comparison. A reference that names nothing this account can read is a card with "
    "`found: false` and why, never a failed call. Every card carries its `ref`, which every tool that takes a "
    'reference accepts. A read: it stores nothing. The same read is `keel_find` with `question="get"`.'
)

TOOL = register(
    OutcomeTool(
        name="keel_get",
        cli_path=("get",),
        toolset="read-only",
        description=DESCRIPTION,
        input_schema=INPUT_SCHEMA,
        annotations={
            "title": "Get Things by Reference",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
        required_action="backtest.research.read",
        # Exists only while level 1 is on and the service lists `find`. Not in LISTED_LEVEL1_TOOLS: on the hosted
        # connector the same read is keel_find's `get` question (QD-85).
        level1=Level1(FIND_CAPABILITY),
    )
)
