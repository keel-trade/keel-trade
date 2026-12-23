"""`keel_components_get_many` — fetch full detail for many components in one call.

Per the canonical compose workflow: after `keel_components_search` returns
a set of candidates, agents should batch-fetch the full spec for ALL
components they plan to wire into a pipeline. Verifying input/output
types, slot reads/writes, parameter constraints, and signature
compatibility BEFORE drafting DSL prevents the common "wrong-shape
component, dry-run fails, agent flails" loop.

This is the per-MCP/CLI port of chat-api's `strategy_component_detail_batch`
(the upstream `pipeline_engine.mcp.tools` module). Same return shape: a dict keyed
by component name. Unknown names return `{"error": "..."}` entries
rather than failing the whole call — partial success is preferred over
all-or-nothing.
"""

from __future__ import annotations

import json
from typing import Any

from keel.errors import KeelError

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext
from ._surface_hints import usage_hint


#: Names per call (Q-2273 L7). Thirty full contracts came to 109 KB of text,
#: past Claude's 25k-token tool-result limit; ten stay well inside it.
MAX_NAMES = 10
#: Contract text per call. The ten LARGEST contracts are ~108 KB, so the
#: name cap alone does not bound the result: once the contracts returned
#: reach this budget, the rest are named and left for a call of their own.
#: Q-9733: 60,000 let eight ordinary contracts through at 51,133 served
#: characters (J08 Sonnet), which Claude Code moved out of the model's view
#: (the same host cut that halved ``keel_series``'s page, Q-9711); half of it
#: keeps the served answer, with its envelope and escaping, under that cut.
TEXT_BUDGET = 30_000
OMITTED_CODE = "omitted_for_size"


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    raw_names = args.get("names") or []
    # Accept either a list (canonical) OR a comma-separated string (CLI
    # convenience — Click multi=True returns tuples but if a single
    # `--names a,b,c` form ever reaches here, normalize.)
    if isinstance(raw_names, str):
        names: list[str] = [n.strip() for n in raw_names.split(",") if n.strip()]
    else:
        names = [str(n).strip() for n in raw_names if str(n).strip()]
    # One contract per distinct name: fifty `ROC`s were fifty reads and fifty
    # copies of one table (Q-2273 L7). Order is kept; names are case-sensitive.
    names = list(dict.fromkeys(names))
    if len(names) > MAX_NAMES:
        raise KeelError(
            f"At most {MAX_NAMES} component names per call (got {len(names)} distinct).",
            error_code="usage_error",
            exit_code=2,
            suggestion=(
                f"Pass the first {MAX_NAMES} names now and the rest in another call; "
                "nothing was read."
            ),
            input={"names": names},
        )

    if not names:
        raise KeelError(
            "Missing required `names` argument — pass a list of "
            "component names (e.g. `names=['ROC', 'EWMA', 'ForecastScaler']`).",
            error_code="missing_names",
            exit_code=2,
            suggestion=usage_hint(
                "Run `keel components describe-batch ROC EWMA ForecastScaler`.",
                "Pass `names=['ROC', 'EWMA']`; `keel_components_search` finds names.",
            ),
        )

    # Reuse the single-detail handler for each name. Errors per component
    # (KeyError / NotFoundError) become `{"error": "..."}` entries
    # instead of aborting the whole batch — agents typically want a
    # partial result they can act on.
    from ._backtest_view import parallel_map
    from .components_help import _handler as _single_handler

    def _one(name: str) -> dict[str, Any]:
        try:
            return _single_handler({"name": name}, ctx).to_envelope()
        except KeelError as e:
            # Keep partial — surface the per-component error as data.
            return {
                "error": str(e),
                "error_code": getattr(e, "error_code", "error"),
                "suggestion": getattr(e, "suggestion", None),
            }
        except Exception:  # noqa: BLE001
            return {"error": "Unexpected error reading this component."}

    # The reads run concurrently (they were one sequential GET per name).
    results: dict[str, Any] = dict(zip(names, parallel_map(_one, names), strict=True))

    # Bound the result's size (Q-2273 L7): every contract that fits is
    # returned whole, in the order asked; one that would carry the result
    # past TEXT_BUDGET is named and left out. The first is always returned.
    from ._surface_hints import tool_ref

    used = 0
    for name, entry in results.items():
        if "error" in entry:
            continue
        size = len(json.dumps(entry, default=str))
        if used and used + size > TEXT_BUDGET:
            results[name] = {
                "error": (
                    "Left out to keep this result within what a host shows; "
                    f"read it with {tool_ref('keel_components_get')}."
                ),
                "error_code": OMITTED_CODE,
            }
            continue
        used += size

    extra: dict[str, Any] = {
        "components": results,
        "found": sum(1 for r in results.values() if "error" not in r),
        "missing": sum(
            1 for r in results.values() if "error" in r and r.get("error_code") != OMITTED_CODE
        ),
        "omitted": sum(1 for r in results.values() if r.get("error_code") == OMITTED_CODE),
        "names_requested": names,
    }
    extra.update(left_out_page(results))
    return OutcomeResult(
        run_id=None,
        hero_url=f"{ctx.app_url}/components",
        share_url=None,
        extra=extra,
    )


def left_out_page(results: dict[str, Any]) -> dict[str, Any]:
    """L2-10 (T19), level 1 on only: the contracts left out for size, as ``left_out`` (their names) and the one call
    that reads them all (``next_call``, a ``keel_components_get_many`` of exactly those): a page by size, never a cut
    contract (QD-92: full contracts). J08 Opus asked for ten and the answer reached 114 KB with its text; the bound
    left each omitted name to be read one ``keel_components_get`` at a time. Empty when off or when nothing was left
    out."""
    from ._toolsets import level1_on

    rest = [
        n for n, r in results.items() if isinstance(r, dict) and r.get("error_code") == OMITTED_CODE
    ]
    if not rest or not level1_on():
        return {}
    return {
        "left_out": rest,
        "next_call": {
            "tool": "keel_components_get_many",
            "args": {"names": rest},
            "reason": "The contracts left out to keep this answer within what a host shows, in one call.",
        },
    }


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
#: Q-11050: the contract list is `keel_components_get`'s own (its description lists it), so it is named, not repeated.
#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_COMPONENTS_GET_MANY = (
    "Fetches the full contracts of several components in one call, each as `keel_components_get` reads one "
    "(finding them is `keel_components_search`), with found / missing counts. Use this when a search has "
    "named the candidates, before writing them into a strategy: each contract has the input and output types, "
    "the required settings and the slots it reads. An unknown name is reported as missing, not a failed call."
)

COMPONENTS_DETAIL_BATCH = register(
    OutcomeTool(
        name="keel_components_get_many",
        listed_level1_description=_LISTED_LEVEL1_COMPONENTS_GET_MANY,
        # The CLI and the local server, level 1 on: the same text (ASQ-18).
        level1_description=_LISTED_LEVEL1_COMPONENTS_GET_MANY,
        required_action="component.read",
        cli_path=("components", "describe-batch"),
        toolset="read-only",
        # grounded-in: system/chat/tool_usage.md:21-25 (two-step discovery,
        # new + iterative); system/chat/collaboration.md:39-47 (batch-fetch ALL incl.
        # standard components; plan from real type signatures/slots, not
        # names or pattern memory).
        description=(
            "Fetch the full contract of SEVERAL components in one call — one component "
            "alone is `keel_components_get`. Each entry carries the parameter list, type "
            "signature, slot reads and writes and examples — what a pipeline's wiring is "
            "checked against. Candidates come from `keel_components_search`. "
            "The result gives each name's contract with found / missing counts; an "
            "unknown name is reported as missing, not a failed call."
        ),
        input_schema={
            "type": "object",
            "required": ["names"],
            "properties": {
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": MAX_NAMES,
                    "x-cli-positional": True,  # accept `... describe-batch ROC EWMA Z`
                    "description": (
                        "Component names to look up, up to 10 per call. Case-sensitive — "
                        "matched exactly against the registry (e.g. `['ROC', 'EWMA', "
                        "'ForecastScaler']`)."
                    ),
                },
            },
        },
        annotations={
            "title": "Read Strategy Components",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
