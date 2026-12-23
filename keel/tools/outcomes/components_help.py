"""`keel_components_get` — full schema for one component.

Per spec §4 (lines 280-281): collapses `strategy_component_detail` +
the per-component slice of `dsl_reference` / `strategy_examples` /
`composition_patterns` into one tool the agent calls once it knows
which component it wants to wire up.

The data source is the bundled `keel/data/registry.json`. The planned
`GET /v1/components/{name}` endpoint never shipped; the handler still
tries the API first and falls back to bundled, so bundled data is the
path in practice.

Do NOT use to discover components — use `keel_components_search`.
"""

from __future__ import annotations

import re
from typing import Any

from keel.api_path import seg
from keel.errors import KeelError, NotFoundError

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext
from ._param_range import RANGE_NOTE, param_range
from ._surface_hints import tool_ref, usage_hint


def _extract_examples(detail: dict) -> list[str]:
    """Pull example snippets out of a component's description blob.

    The bundled registry stores descriptions as multi-paragraph
    markdown-ish text. Each component typically has an `Example:`
    block of one or two pipeline snippets. We extract those so the
    agent doesn't have to scan the whole description.
    """
    desc = (detail.get("description") or "").strip()
    if not desc:
        return []

    examples: list[str] = []
    in_block = False
    buf: list[str] = []
    for line in desc.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("example"):
            if buf:
                examples.append("\n".join(buf).strip())
                buf = []
            in_block = True
            continue
        if in_block:
            if not stripped and buf:
                examples.append("\n".join(buf).strip())
                buf = []
                in_block = False
                continue
            if stripped:
                buf.append(stripped)
    if buf:
        examples.append("\n".join(buf).strip())

    return [e for e in examples if e][:2]


def _extract_pitfalls(detail: dict) -> list[str]:
    """Surface "pitfall" / "warning" / "note" lines from the description."""
    desc = (detail.get("description") or "").strip()
    if not desc:
        return []

    pitfalls: list[str] = []
    for line in desc.splitlines():
        stripped = line.strip()
        low = stripped.lower()
        if low.startswith(("warning:", "note:", "pitfall:", "caution:")):
            pitfalls.append(stripped)
    return pitfalls[:5]


#: Plain-words legality condition per transfer direction
#: (dsl-multi-timeframe-clocks spec 01 §5.1/§5.2, surfaced per spec 02 §9.2
#: item 6). Sourced from the declared `clock_transfer`, NEVER regex-mined
#: from the docstring.
_CLOCK_LEGALITY: dict[str, str] = {
    "synth": (
        "Mints the entry clock — everything downstream inherits it until "
        "another clock-changing component re-clocks the branch."
    ),
    "resample": (
        "Legal only fine → coarse: the target period must be a whole "
        "multiple of the input period. Aggregating 1h bars to 1d is fine; "
        "asking for 5min out of 1h is an upsample and is rejected."
    ),
    "project": (
        "Legal only coarse → fine: the input period must be a whole "
        "multiple of the target period. Holds the last COMPLETED coarse "
        "bar across the finer grid, so no future information leaks back."
    ),
    "keep": "Leaves the bar clock untouched — output is on the input's clock.",
}

#: The one thing every clock-changing component must say it does NOT do
#: (R7-I13). Without it the predictable agent error is "I moved the branch
#: to 4h, so the clock system will adjust my lookback".
_CLOCK_NEVER = (
    "Never rescales parameters: an integer lookback is a count of BARS on "
    "whatever clock the branch is on (`ROC(period=6)` is 6 hours at 1h and "
    "24 hours at 4h). Re-clocking a branch does not re-interpret it — "
    "restate the window yourself."
)


def _clock_block(detail: dict) -> dict | None:
    """The Clock block (spec 02 §9.2 item 6), or None for `keep` components.

    Every field is read from the registration surface: `clock_transfer`
    gives the direction and the parameter that names the target clock;
    `declaration_refs` says whether that parameter is wired to `Globals`
    (so it tracks the declaration) or must be passed explicitly.
    """
    from keel.data.registry import clock_direction_of, clock_transfer_of

    direction = clock_direction_of(detail)
    if direction == "keep":
        return None

    transfer = clock_transfer_of(detail) or {}
    src = transfer.get("src")
    decl_refs = detail.get("declaration_refs") or {}
    optional_refs = detail.get("optional_declaration_refs") or {}

    if src and src in decl_refs:
        clock_source = (
            f"`{src}` is declaration-backed — bound to `{decl_refs[src]}`, "
            f"so it tracks the declaration and cannot drift."
        )
    elif src and src in optional_refs:
        clock_source = (
            f"`{src}` is explicit; it may optionally be wired to `{optional_refs[src]}` instead."
        )
    elif src:
        clock_source = f"`{src}` is explicit — you pass the target clock."
    else:
        clock_source = "The target clock is fixed by the component."

    block = {
        "direction": direction,
        "clock_source": clock_source,
        "legality": _CLOCK_LEGALITY[direction],
        "never": _CLOCK_NEVER,
    }
    if transfer.get("off"):
        block["bar_offset"] = (
            f"Grid phase comes from `{transfer['off']}` "
            f"(`{optional_refs.get(transfer['off'], 'globals.bar_offset')}`)."
        )
    return block


def _shape_detail(detail: dict) -> dict:
    """Project the bundled registry record into the outcome shape, without its ledger ids (3C-41)."""
    clock = _clock_block(detail)
    if clock is not None:
        return without_ledger_ids(
            {**_shape_detail_base(detail), "clock": clock, **wiring_fields(detail)}
        )
    return without_ledger_ids({**_shape_detail_base(detail), **wiring_fields(detail)})


def _types_words(value: Any) -> str:
    return " or ".join(str(v) for v in value) if isinstance(value, list) else str(value)


def branch_types_line(detail: dict) -> str | None:
    """K2 (L2-71): what each branch of a composer must carry, from the registry's ``composer_inputs`` (what the
    validator checks the wiring against): ``signal_key: ForecastSeries · index_key: GlobalSeries or SignalSeries``,
    or, for a composer whose every branch carries one type, ``every branch: ForecastSeries``. ``None`` for a
    component that is not a composer. Type flow across a composer's branches was the top compile failure in level 2
    (11 failed writes in 9 runs), 4 of 7 after a contract read that did not show it."""
    inputs = detail.get("composer_inputs")
    if not inputs:
        return None
    if isinstance(inputs, dict):
        return " · ".join(f"{key}: {_types_words(types)}" for key, types in inputs.items())
    return f"every branch: {_types_words(inputs)}"


def wiring_fields(detail: dict) -> dict[str, Any]:
    """K2 (L2-71): ``branches`` (:func:`branch_types_line`) and ``slot_reads`` (the registry's
    ``implicit_slot_reads``, the stored slots the component reads with no input wired), each only when the component
    has it. Level 1 on only: off, the contract is today's, byte for byte."""
    from ._toolsets import level1_on

    if not level1_on():
        return {}
    out: dict[str, Any] = {}
    line = branch_types_line(detail)
    if line:
        out["branches"] = line
    reads = detail.get("implicit_slot_reads")
    if isinstance(reads, list) and reads:
        out["slot_reads"] = [str(r) for r in reads]
    return out


def one_line_contract(detail: dict) -> str:
    """K3 (L2-72), K5: one component's contract in one line, from its registry record: ``RegimeGate: dict →
    ForecastSeries; branches signal_key: ForecastSeries · index_key: GlobalSeries or SignalSeries; needs signal_key,
    index_key, condition``. The input and output types, the branch types (a composer), the slots it reads, and the
    parameters with no default. Never a cut contract: the full read is ``keel_components_get_many``."""
    parts = [f"{detail.get('name')}: {detail.get('input_type')} → {detail.get('output_type')}"]
    line = branch_types_line(detail)
    if line:
        parts.append(f"branches {line}")
    reads = detail.get("implicit_slot_reads")
    if isinstance(reads, list) and reads:
        parts.append(f"reads slots {', '.join(str(r) for r in reads)}")
    params = detail.get("parameters")
    if params is None and isinstance(detail.get("versions"), dict):
        latest = detail["versions"].get(str(detail.get("latest") or detail.get("version")))
        params = latest.get("parameters") if isinstance(latest, dict) else None
    needed = [
        str(p.get("name"))
        for p in params or []
        if isinstance(p, dict) and p.get("required") and p.get("default") is None
    ]
    if needed:
        parts.append(f"needs {', '.join(needed)}")
    return "; ".join(parts)


#: 3C-41 (J03-opus): component docstrings cite Keel's internal ledger ("Zero vs NaN (Q-2369):"), and a read served
#: them to the person. A parenthesis holding only ids, or an id closing a parenthesis (", Q-2369)"), is left out at
#: serve time; the source docstrings are not edited (the generated registries would move). An id inside a sentence
#: ("See Q-1017: ...") is left as written: cutting it would break the sentence.
_LEDGER_PAREN = re.compile(r" ?\((?:Q-\d{3,5}(?:, *|; *| and )?)+\)")
_LEDGER_TAIL = re.compile(r", *Q-\d{3,5}(?=\))")
#: A field whose value IS a ledger id: a deprecated component's ``known_issue`` names its entry on purpose.
_LEDGER_ID_FIELDS = frozenset({"known_issue"})


def without_ledger_ids(value: Any) -> Any:
    """``value`` with the ledger-id parentheses of :data:`_LEDGER_PAREN` taken out of every string, at any depth,
    except under :data:`_LEDGER_ID_FIELDS`. Copied; nothing cached is changed."""
    if isinstance(value, str):
        return _LEDGER_TAIL.sub("", _LEDGER_PAREN.sub("", value))
    if isinstance(value, dict):
        return {k: v if k in _LEDGER_ID_FIELDS else without_ledger_ids(v) for k, v in value.items()}
    if isinstance(value, list):
        return [without_ledger_ids(v) for v in value]
    return value


def _with_ranges(parameters: list) -> tuple[list, bool]:
    """Each parameter plus its labelled ``range`` (Q-2242), copied — the
    registry cache's dicts are never mutated. Returns whether any carried one."""
    out: list = []
    any_range = False
    for p in parameters:
        if isinstance(p, dict):
            rng = param_range(p.get("constraints"))
            if rng is not None:
                p = {**p, "range": rng}
                any_range = True
        out.append(p)
    return out, any_range


def _shape_detail_base(detail: dict) -> dict:
    """The clock-independent part of the outcome shape."""
    parameters, any_range = _with_ranges(detail.get("parameters") or [])
    shaped = {
        "name": detail.get("name"),
        "category": detail.get("category"),
        "sub_category": detail.get("sub_category"),
        "description": (detail.get("description") or "").strip(),
        "input_type": detail.get("input_type"),
        "output_type": detail.get("output_type"),
        "parameters": parameters,
        "param_constraints": detail.get("param_constraints") or [],
        "usage_hint": detail.get("usage_hint"),
        "deterministic": detail.get("deterministic"),
        "version": detail.get("version"),
        "latest": detail.get("latest"),
        "status": detail.get("status"),
        "examples": _extract_examples(detail),
        "pitfalls": _extract_pitfalls(detail),
    }
    if any_range:
        shaped["range_note"] = RANGE_NOTE
    shaped.update(_position_block(detail))
    shaped.update(deprecation_record(detail))
    return shaped


#: The clock a factory's documented example is expanded on (a ``window=``
#: needs one); stated in the ``expands_to_note`` so the text is never read
#: as clock-independent.
_EXAMPLE_CLOCK = ("1h", 60)


def _position_block(detail: dict) -> dict:
    """The position-layer declarations (spec 03-R62), keep-by-omission.

    ``binding`` (the role), ``trade_safe`` (this latest version's
    certification), ``preserves_size``; for a registered factory its
    ``factory_expansion`` template and ``expands_to`` — the long form, as DSL
    text, of the documented example arguments (03-R51).
    """
    out: dict[str, Any] = {}
    for key in ("binding", "trade_safe", "preserves_size", "factory_expansion"):
        if detail.get(key) is not None and detail.get(key) is not False:
            out[key] = detail[key]
    template = detail.get("factory_expansion")
    if template:
        example = next(iter(_extract_examples(detail)), None)
        text = _expands_to(detail.get("name") or "", template, example)
        if text is not None:
            out["expands_to"] = text
            out["expands_to_note"] = (
                f"The long form of {example} on a {_EXAMPLE_CLOCK[0]} clock under a "
                "TradeManager(prices='ohlcv'): what validation, the canvas and the "
                "compiled strategy hold."
            )
    return out


def _expands_to(name: str, template: list, example: str | None) -> str | None:
    """Render a factory's expansion at its example's literal arguments."""
    import ast

    from pipeline_engine.binding import expand_factory

    if not example:
        return None
    try:
        call = ast.parse(example.strip(), mode="eval").body
    except SyntaxError:
        return None
    if not isinstance(call, ast.Call) or getattr(call.func, "id", None) != name:
        return None
    args = {kw.arg: ast.literal_eval(kw.value) for kw in call.keywords if kw.arg}
    steps = expand_factory(
        name,
        template,
        args,
        kappa_minutes=_EXAMPLE_CLOCK[1],
        kappa_token=_EXAMPLE_CLOCK[0],
        prices_slot="ohlcv",
    )
    return _render_steps(steps)


def _render_steps(steps: list) -> str:
    parts: list[str] = []
    for st in steps:
        if "parallel" in st:
            inner = ", ".join(f"{k!r}: [{_render_steps(v)}]" for k, v in st["parallel"].items())
            parts.append("{" + inner + "}")
        elif "load" in st:
            parts.append(f"Load({st['load']!r})")
        else:
            kw = ", ".join(f"{k}={v!r}" for k, v in st["params"].items())
            parts.append(f"{st['component']}({kw})")
    return ", ".join(parts)


def deprecation_record(detail: dict) -> dict:
    """A deprecated component's full deprecation record (position-layer 04-R26).

    ``replacement`` (the successor's name), ``replacement_shape`` (``{head,
    text, recipe}`` — the agent-facing line and the recipe id; the DSL
    fragments stay in the bundled registry for the planner) and
    ``known_issue`` (``{id, summary}``). Empty for an active component and
    keep-by-omission for each key, so every other record is byte-identical.
    """
    if detail.get("status") != "deprecated":
        return {}
    out: dict = {}
    if detail.get("replacement"):
        out["replacement"] = detail["replacement"]
    shape = detail.get("replacement_shape")
    if isinstance(shape, dict) and shape.get("head"):
        out["replacement_shape"] = {
            k: shape.get(k) for k in ("head", "text", "recipe") if shape.get(k) is not None
        }
    issue = detail.get("known_issue")
    if isinstance(issue, dict) and issue.get("id"):
        out["known_issue"] = {"id": issue.get("id"), "summary": issue.get("summary")}
    return out


def _detail_via_api(ctx: ToolContext, name: str) -> dict | None:
    """Try `GET /v1/components/{name}`; return None on any failure.

    The endpoint exists (it needs `component.read`) and returns the server's CURRENT record; on None the
    bundled registry answers, which is this wheel's release snapshot and can
    trail the server's versions (Q-2500). Offline callers keep working.
    """
    try:
        client = ctx.get_client()
    except Exception:  # noqa: BLE001
        return None
    if not client.has_credentials:
        # Signed out, the call would only be refused: the bundle answers.
        return None

    try:
        resp = client.get(f"/v1/components/{seg(name)}")
    except KeelError as exc:
        if exc.error_code == "rate_limited":
            raise  # Q-2494: a 429 is the caller's to see, never a silent fallback
        return None
    except Exception:  # noqa: BLE001 — component detail fetch best-effort → None on failure
        return None

    if isinstance(resp, dict) and resp.get("name"):
        return resp
    return None


#: Q4: the line a read served under another name carries (the name to write in the DSL is the served one).
SERVED_NOTE = "There is no component {asked!r}; this is {name}, the name to write."
#: F2 (review of Q4): the line a read served at one edit carries. One letter can be another indicator (``VWMA`` is
#: not ``EWMA``), so it states the distance and that it may differ, never that this is the component asked for.
NEAR_NOTE = (
    "There is no component {asked!r}. The nearest name is {name}, one letter away; it may be a different "
    "indicator. {search} finds components by what they do."
)
#: The shortest asked name read at one edit. Four- and five-letter names one letter from a registered one are often
#: other indicators (``VWMA``/``EWMA``, ``ATRP``/``ATR``, ``ROCP``/``ROCR``/``ROC``), so they are not served: they
#: answer not_found, whose suggestion names the search.
ONE_EDIT_MIN = 6


def served_name(name: str) -> tuple[str, str] | None:
    """:func:`confident_name` with how it was found: ``(name, how)``, ``how`` one of ``registered``, ``case``,
    ``alias`` or ``one_edit``; None when no one component is sure."""
    from keel.data.registry import get_components_dump
    from keel.search.score import alias_map, one_edit
    from pipeline_engine.dsl.component_names import COMPONENT_NAME_HINTS

    names = [c["name"] for c in get_components_dump()]
    if name in names:
        return name, "registered"
    folded = name.strip().lower()
    for reg in names:
        if reg.lower() == folded:
            return reg, "case"
    if folded in {k.lower() for k, hint in COMPONENT_NAME_HINTS.items() if hint.pattern}:
        return None  # a pattern name is a recipe, never one component (its not_found carries the recipe)
    targets = alias_map().get(folded, ())
    if len(targets) == 1 and targets[0] in names:
        return targets[0], "alias"
    if len(folded) < ONE_EDIT_MIN:
        return None
    near = [reg for reg in names if one_edit(folded, reg.lower())]
    return (near[0], "one_edit") if len(near) == 1 else None


def confident_name(name: str) -> str | None:
    """Q4 (report N: ``keel_components_get ema`` answered not_found with "Did you mean: EWMA?", a second call to read
    the answer it already knew): the one registered component an unknown ``name`` surely means, else None. Sure is:
    the same name in another case (``rsi``); a curated hint with one target and no recipe (``EMA`` is ``EWMA``,
    ``RateOfChange`` is ``ROC``; a pattern name such as ``EWMAC`` is a recipe, not a component, and stays not found);
    an abbreviation of the search's (``fvg``); or, for a name of at least :data:`ONE_EDIT_MIN` letters, exactly one
    registered name one edit away (``SuperTrnd``). A name the bundled registry holds is returned as is. The DSL is
    unchanged: a hint never resolves a name in a strategy."""
    found = served_name(name)
    return found[0] if found is not None else None


def _detail_bundled(name: str) -> dict:
    """Read one component from the bundled registry. Raises on miss."""
    from keel.data.registry import get_component_detail, get_components_dump
    from pipeline_engine.dsl.component_names import (
        render_component_name_suggestion,
        suggest_component_names,
    )

    try:
        return get_component_detail(name)
    except KeyError as e:
        # The one hint owner (Q-2449): the real name for a case slip, a
        # synonym or a spelled-out abbreviation, the recipe for a pattern
        # name the docs teach (`EWMAC`), else an honest no-match.
        names = [c["name"] for c in get_components_dump()]
        hint = render_component_name_suggestion(name, suggest_component_names(name, names))
        raise NotFoundError(
            f"Component {name!r} not found in registry.",
            suggestion=f"{hint} Run `keel_components_search` to list available components.",
        ) from e


#: 3C-36 (W14-local-opus: the no-trade band could not be found): the four declarations a file states above its one
#: Pipeline are no registered component, so a read of one answered "not found". Each answers with its parameters, read
#: from the DSL's own definitions (``EXECUTION_PARAM_META``, the ``*Spec`` dataclasses), and the help topic that
#: teaches it. Exact names only; ``(description, help topic)``.
DECLARATIONS: dict[str, tuple[str, str]] = {
    "Execution": (
        "A strategy file's declaration of how target weights become trades: when the engine trades (`rebalance`) "
        "and, when buffered, the no-trade band (`buffer_threshold`, `buffer_mode`, `rebalance_method`). Not a "
        "component: it is written once, above the file's Pipeline, as `Execution(...)`. A screen declares Outputs "
        "in its place.",
        "dsl_syntax",
    ),
    "Globals": (
        "A file's pipeline-wide settings: the clock the strategy runs on (`target_timeframe`) and, only when asked "
        "for, a bar close other than the timeframe's own boundary (`bar_offset`). Not a component: it is written "
        "once, above the file's Pipeline, as `Globals(...)`.",
        "dsl_syntax",
    ),
    "Universe": (
        "A file's markets: named symbols, or a rule (top by volume, categories, picks) that the save resolves to a "
        "list. Not a component: it is written once, above the file's Pipeline, as `Universe(...)`.",
        "universe_selection",
    ),
    "Outputs": (
        "A screen file's stored slots, in order (`slots`), and what each one is (`roles`). A screen declares "
        "Outputs in place of Execution. Not a component: it is written once, above the file's Pipeline, as "
        "`Outputs(...)`.",
        "screener",
    ),
}

#: Execution's ``EXECUTION_PARAM_META`` types, as the component tables name them.
_META_TYPES = {"select": "str", "number": "float"}
_RANGE_KEYS = ("min", "max", "min_exclusive", "max_exclusive", "typical", "step")


def _execution_parameters() -> list[dict[str, Any]]:
    from pipeline_engine.dsl.spec import EXECUTION_PARAM_META

    params: list[dict[str, Any]] = []
    for name, meta in EXECUTION_PARAM_META.items():
        param: dict[str, Any] = {
            "name": name,
            "type": _META_TYPES.get(meta.get("type"), meta.get("type")),
            "default": meta.get("default"),
            "required": False,
            "description": meta.get("description"),
        }
        if meta.get("options"):
            param["options"] = list(meta["options"])
        constraints = {k: meta[k] for k in _RANGE_KEYS if k in meta}
        if constraints:
            param["constraints"] = constraints
        if meta.get("modes"):
            param["read_in_modes"] = list(meta["modes"])
        if meta.get("required_for"):
            param["required_in_modes"] = list(meta["required_for"])
        params.append(param)
    return params


def _spec_parameters(name: str) -> list[dict[str, Any]]:
    """The declaration's inputs, read off its ``*Spec`` dataclass: never its parse position, a resolution's outputs
    or a deprecated alias (``spec.UNIVERSE_*`` say which those are)."""
    import dataclasses

    from pipeline_engine.dsl import spec

    cls = {"Globals": spec.GlobalsSpec, "Universe": spec.UniverseSpec, "Outputs": spec.OutputsSpec}[
        name
    ]
    skip = {
        "location",
        *spec.UNIVERSE_RESOLUTION_FIELDS,
        *spec.UNIVERSE_POSITIONAL_FIELDS,
        *spec.UNIVERSE_FIELD_ALIASES,
    }
    params: list[dict[str, Any]] = []
    for f in dataclasses.fields(cls):
        if f.name in skip:
            continue
        required = f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
        params.append(
            {
                "name": f.name,
                "type": str(f.type),
                "default": None if required else f.default,
                "required": required,
            }
        )
    return params


def declaration_detail(name: str) -> dict[str, Any] | None:
    """The read of one of :data:`DECLARATIONS`, or ``None`` for any other name (3C-36)."""
    if name not in DECLARATIONS:
        return None
    description, topic = DECLARATIONS[name]
    parameters = _execution_parameters() if name == "Execution" else _spec_parameters(name)
    return {
        "name": name,
        "category": "declaration",
        "description": description,
        "parameters": parameters,
        "help_topic": topic,
        "next_call": {"tool": "keel_help", "args": {"topic": topic}},
    }


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    name = (args.get("name") or "").strip()
    if not name:
        raise KeelError(
            "Missing required `name` argument.",
            error_code="missing_name",
            exit_code=2,
            suggestion=usage_hint(
                "Pass a component name, e.g. `keel components compose-help RSI`.",
                'Pass a component name, e.g. `name="RSI"`; `keel_components_search` finds names.',
            ),
        )

    declaration = declaration_detail(name)
    if declaration is not None:
        return OutcomeResult(run_id=None, hero_url=None, share_url=None, extra=declaration)

    asked = name
    how = "registered"
    detail = _detail_via_api(ctx, name)
    if detail is None:
        found = served_name(name)
        if found is not None and found[0] != name:
            name, how = found
            detail = _detail_via_api(ctx, name)
        if detail is None:
            detail = _detail_bundled(name)

    shaped: dict[str, Any] = _shape_detail(detail)
    if name != asked:
        shaped = {
            "asked": asked,
            "served": name,
            "note": (
                NEAR_NOTE.format(asked=asked, name=name, search=tool_ref("keel_components_search"))
                if how == "one_edit"
                else SERVED_NOTE.format(asked=asked, name=name)
            ),
            **shaped,
        }

    return OutcomeResult(
        run_id=None,
        hero_url=f"{ctx.app_url}/components/{name}",
        share_url=None,
        resource_uri=f"keel://components/{name}/schema",
        extra=shaped,
    )


#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_COMPONENTS_GET = (
    "Reads one known pipeline component in full; several at once are `keel_components_get_many`. Use this "
    "when one part's exact settings, types or slots are needed. Its parameters, types, slots, examples and "
    "pitfalls: the exact names a `ComponentRef(...)` passed to `keel_strategy_compose` has to match. A `name` in another case, a known alias, or one "
    "letter off a name of six letters or more is answered with the registered name, the one to write, and the "
    "answer says so. Not for finding a component by concept (`keel_components_search`)."
)

COMPONENTS_COMPOSE_HELP = register(
    OutcomeTool(
        name="keel_components_get",
        listed_level1_description=_LISTED_LEVEL1_COMPONENTS_GET,
        # The CLI and the local server, level 1 on: the same text (ASQ-18).
        level1_description=_LISTED_LEVEL1_COMPONENTS_GET,
        required_action="component.read",
        cli_path=("components", "compose-help"),
        toolset="read-only",
        # grounded-in: system/chat/tool_usage.md:23 (single-component detail
        # is the call for a lone edit); system/chat/collaboration.md:77-79
        # (§6 — read the full param list incl. slot params before wiring a
        # component in).
        description=(
            "Reads one known pipeline component in full; several at once are "
            "`keel_components_get_many`. Its parameter list, type "
            "signature, slot reads and writes, examples and common pitfalls: the exact "
            "names, types and slots a `ComponentRef(...)` in the DSL passed to "
            "`keel_strategy_compose` has to match. `name` is case-sensitive. Discovering "
            "components is `keel_components_search`."
        ),
        input_schema={
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "Component name (case-sensitive), e.g. `RSI`, `RollingZScoreTransform`."
                    ),
                    "x-cli-positional": True,
                },
            },
        },
        annotations={
            "title": "Read a Strategy Component",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
