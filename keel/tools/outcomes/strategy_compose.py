"""`keel_strategy_compose` — create, update, validate, or compile a strategy.

Replaces: `strategy_new`, `strategy_validate`, `strategy_compile`,
`strategy_explain`, `strategy_create`, `strategy_update`, `update_strategy`,
`strategy_push`, `pipeline_stage`, and the write portion of the lock tools.

Modes:
    `dry_run=true`  → validate + compile only (local + remote compile,
                      no persistence).
    `dry_run=false` → if `strategy_id` provided: PATCH update; else: POST
                      create.

`description` (optional, ≤2000 chars) is the strategy's THESIS in the
user's own words — what it is for, the market, the edge. It is passed
through to the API's `description` on create and update and shown on the
strategy page, where the user can edit it (Q-1617). It is never the
conversation: the field asks for the thesis, not for what the user said.

Do NOT use to fork an existing strategy — call `keel_strategy_fork`.
Do NOT use to run a backtest — call `keel_backtest_run`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from keel.api_path import seg
from keel.errors import (
    ConflictError,
    EntitlementError,
    KeelError,
    UsageError,
    ValidationError,
)
from keel.hosting import record_outcome

from . import register
from ._base import (
    STRATEGY_NAME_FACT,
    OutcomeResult,
    OutcomeTool,
    ToolContext,
    listed_schema,
    present_choice,
    present_param_schema,
    with_edits,
)
from ._plan_fit import NARROW_PARAM, apply_narrow_recovery, narrowed_fields


#: This tool's `present` default, as its parameter description states it.
PRESENT_DEFAULT = "`receipt` for a dry run, `view` for a save"

#: `refresh_universe` (hip3-markets S06 §5.5.1, §5.6): the save resolves the
#: strategy's Universe again from its declaration. Served on every profile;
#: the CLI's `--refresh-universe` comes from this schema.
REFRESH_UNIVERSE_PARAM: dict[str, Any] = {
    "type": "boolean",
    "default": False,
    "description": (
        "Resolve this strategy's Universe again on this save, from its declaration. "
        "It can change every market in it, for example to accept markets a basket "
        "dropped when it was saved."
    ),
}

#: What a dry run asked to refresh says: it resolves nothing again.
REFRESH_DRY_RUN_NOTE = "A dry run does not resolve again; the save with refresh_universe=true will."

#: A save sent with `refresh_universe` whose response does not say it resolved
#: again (a keel-api that ignores the field, or one mid-roll): never silent.
REFRESH_NOT_APPLIED = (
    "Keel did not resolve the universe again, so the strategy keeps the list it had. "
    "Any other change in this save was saved as usual."
)


def _retry_args(args: dict, source: str) -> dict[str, Any]:
    """The blocked save, as a call that reruns EXACTLY it (Q-1847).

    Every argument the caller passed that this tool declares — `name`,
    `description`, `message`, `parent_version`, `present`, `strategy_id` —
    with the source as `source` (the text this call READ, so a `source_file`
    call resumes on hosted too, where no filesystem exists). The resume used
    to carry only `strategy_id` and `name`: no source at all, so following
    it after the reset raised `missing_input` — the Q-1807 shape (a resume
    that is not the blocked call) in its most complete form. Filtered by the
    tool's own schema so adapter-internal keys never leak into the call.
    """
    from . import get as get_tool

    declared = get_tool("keel_strategy_compose").input_schema["properties"]
    out = {k: v for k, v in args.items() if k in declared and v is not None}
    out.pop("source_file", None)
    out["source"] = source
    return out


def _maybe_compose_quota_handoff(e: EntitlementError, *, retry_args: dict[str, Any]):
    """Plan-cap wall → shared handoff envelope (spec 03 R1).

    Persisting can hit org plan caps (strategy counts, symbols per
    strategy, feature gates); those 403s carry entitlement reasons and
    only a human billing action clears them. Non-quota 403s return None
    so the caller re-raises the original error untouched.
    """
    from ._handoff import maybe_quota_handoff

    return maybe_quota_handoff(
        e,
        blocked_action="strategy_compose",
        retry_call={"tool": "keel_strategy_compose", "args": retry_args},
    )


def _read_source(args: dict) -> str:
    source = args.get("source")
    # Whitespace is no source (Q-2273): a blank `source` passed `if source`
    # and was sent to keel-api as a strategy. It is treated as absent, so the call is
    # refused with the same `missing_input` an omitted source gets.
    if isinstance(source, str) and not source.strip():
        source = None
    source_file = args.get("source_file")
    if source and source_file:
        raise KeelError(
            "Pass exactly one of `source` or `source_file`, not both.",
            error_code="conflicting_inputs",
            exit_code=2,
            suggestion=(
                "Drop whichever you don't need. `source` is inline DSL text; "
                "`source_file` is a path to a .py file containing the DSL."
            ),
        )
    if source:
        return str(source)
    if source_file:
        from keel.hosting import is_hosted

        if is_hosted():
            # No caller filesystem on the hosted server — the file-path
            # convenience is local-only. Fail instructively instead of
            # reading pod paths.
            raise KeelError(
                "`source_file` is not available on the hosted server — there "
                "is no local filesystem here.",
                error_code="usage_error",
                exit_code=2,
                suggestion=(
                    "Pass the DSL text inline via `source='Globals(...)'` instead of a file path."
                ),
            )
        p = Path(str(source_file))
        if not p.exists():
            raise KeelError(
                f"source_file not found: {source_file}",
                error_code="not_found",
                exit_code=3,
                suggestion=(
                    "Verify the path. Use an absolute path or one relative to "
                    "your cwd. For checked-out strategies, the file is at "
                    "`<workspace>/strategy.py` (find via `keel_strategy_workspaces`)."
                ),
            )
        return p.read_text(encoding="utf-8")
    from ._toolsets import is_listed_profile

    if is_listed_profile():
        # The listed schema has no `source_file` (and drops one a frozen
        # catalog still sends), so the refusal names only what it accepts.
        raise KeelError(
            "Missing required input: pass `source` (the strategy's DSL text).",
            error_code="missing_input",
            exit_code=2,
            suggestion=(
                "Pass the DSL text inline as `source`. `keel_components_search` finds "
                "the components for its Pipeline first."
            ),
        )
    raise KeelError(
        "Missing required input: pass either `source` (DSL text) or `source_file` (path).",
        error_code="missing_input",
        exit_code=2,
        suggestion=(
            "Pass inline DSL via `source='Strategy(...)'`, OR a file path via "
            "`source_file='./strategy.py'`. Use `keel_components_search` to "
            "discover components for the DSL body first."
        ),
    )


def _plan_findings(
    source: str, ctx: ToolContext, strategy_id: str | None, served: dict | None
) -> dict[str, Any]:
    """The plan limits this source would meet (spec 02 §C4.2): keel-api's ``plan_findings``, computed after the
    plan-blind DSL validator, warnings only (a finding never blocks composing or saving). Read from the validate
    call the Use context already made, else one validate call. A read that fails is SAID (``plan_check_error``),
    never silently read as "no finding"; the save and the run check the plan themselves either way."""
    from keel.errors import AuthError

    from ._plan_fit import findings_fields

    if served is None:
        body: dict[str, Any] = {"source": source}
        if strategy_id:
            body["strategy_id"] = strategy_id
        try:
            served = ctx.get_client().post("/v1/strategies/validate", json=body)
        except (AuthError, EntitlementError):
            raise
        except KeelError as e:
            return {
                "plan_check_error": (
                    f"The plan check could not run ({e}); the save and the run check the plan themselves."
                )
            }
    if not isinstance(served, dict) or "plan_findings" not in served:
        return {}
    return findings_fields(served.get("plan_findings"))


def _use_context(source: str, ctx: ToolContext, strategy_id: str | None):
    """Read authorized pinned copies; the ordinary local validator still owns its verdict."""
    from pipeline_engine.dsl import DSLParseError, parse_strategy
    from pipeline_engine.dsl.use import collect_use_refs

    try:
        refs = collect_use_refs(parse_strategy(source))
    except DSLParseError:
        return None
    if not refs:
        return None
    body = {"source": source}
    if strategy_id:
        body["strategy_id"] = strategy_id
    return ctx.get_client().post("/v1/strategies/validate", json=body)


def _try_local_validate(
    source: str,
    *,
    pre_save: bool = False,
    base_lock: dict[str, int] | None = None,
    use_context: dict | None = None,
    consumer_id: str | None = None,
) -> dict[str, Any]:
    """Use libs/keel local validator. Returns
    {ok: bool, warnings: [], errors: []}.

    ``pre_save=True`` only for the dry run: the save it previews resolves a
    criteria universe, so UNRESOLVED_UNIVERSE is info there, not a warning
    (review 06 §3.2 #4). The save path keeps full severity.

    ``base_lock`` is the strategy's stored lock on an update: its pins are
    kept for every component the source still uses and new components are
    pinned at latest (``evolve_lock`` semantics), so a strategy valid at its
    own pins is not reported invalid because a newer version of one of its
    components changed its interface (dollar-volume spec 02 §3)."""
    try:
        from keel.tools.local import strategy_lock_generate, strategy_validate
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "warnings": [], "errors": [f"validator-unavailable: {e}"]}
    try:
        lock = None
        use_args = (
            {"expansions": use_context.get("uses", {}), "consumer_id": consumer_id}
            if use_context is not None
            else {}
        )
        try:
            lock = strategy_lock_generate(
                source=source,
                **use_args,
                **({"component_lock": base_lock} if use_context is not None else {}),
            ).get("component_lock")
        except Exception:  # noqa: BLE001, S110 — lock generation optional; validation proceeds without it
            pass
        if lock and base_lock:
            lock = {name: base_lock.get(name, version) for name, version in lock.items()}
        result = (
            strategy_validate(source=source, component_lock=lock, pre_save=pre_save, **use_args)
            if lock
            else strategy_validate(source=source, pre_save=pre_save, **use_args)
        )
        ok = bool(result.get("valid", False))
        return {
            "ok": ok,
            "warnings": result.get("warnings", []) or [],
            "errors": result.get("errors", []) or [],
            "lock": lock,
            "units": result.get("units") or [],
            # Lane P's verdict (Q-9653): why a file with outputs is a screen and not a signal. Read by
            # `saved_as_fields` only; never copied into the answer's `validation` block.
            "signal_shortfall": result.get("signal_shortfall"),
            "info": (result.get("info") or [])
            + [
                issue
                for issue in (use_context or {}).get("issues", [])
                if issue.get("code") in {"USE_SOURCE_REMOVED", "USE_NEWER_VERSION"}
            ],
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "warnings": [], "errors": [str(e)]}


#: K3: a component name as a validation issue writes it, quoted (``'RegimeGate'``) or in backticks.
_NAMED_COMPONENT = re.compile(r"['`]([A-Z][A-Za-z0-9_]*)['`]")
#: K3: the reason the failed dry run's next call gives.
FAILED_READ_REASON = (
    "The full contracts of the components these errors name; each error's own line is its fix."
)


def failed_dry_run_reads(errors: list[Any]) -> dict[str, Any]:
    """K3 (L2-72), level 1 on only: a dry run that failed carries ``contracts``, the one-line contract of every
    component its errors name (in → out, branch types, required parameters; ``components_help.one_line_contract``),
    and ``next_call``, the batch read of those components' full contracts. After 11 type-flow failures in level 2,
    7 were followed by 1 to 3 contract reads before the next write: the read the agent skipped comes back where it
    failed (the stateless form of "a component used with no contract read"). Names come from each error's own words,
    kept only when the bundled registry holds them, in order, at most the batch read's ten. Empty when off, when
    nothing failed or when no error names a component."""
    from ._toolsets import level1_on

    if not errors or not level1_on():
        return {}
    from keel.data.registry import get_component_detail

    from .components_detail_batch import MAX_NAMES
    from .components_help import one_line_contract

    names: list[str] = []
    contracts: list[str] = []
    for issue in errors:
        if not isinstance(issue, dict):
            continue
        words = " ".join(
            str(issue.get(k) or "") for k in ("message", "suggestion", "detail", "component")
        )
        for name in _NAMED_COMPONENT.findall(words) + (
            [str(issue["component"])] if isinstance(issue.get("component"), str) else []
        ):
            if name in names or len(names) >= MAX_NAMES:
                continue
            try:
                detail = get_component_detail(name)
            except KeyError:
                continue
            names.append(name)
            line = one_line_contract(detail)
            if issue.get("code") in _PARAM_CODES:
                forms = param_forms(detail)
                if forms:
                    line += " · " + forms
            contracts.append(line)
    if not names:
        return {}
    return {
        "contracts": contracts,
        "next_call": {
            "tool": "keel_components_get_many",
            "args": {"names": names},
            "reason": FAILED_READ_REASON,
        },
    }


#: The parameter refusals whose fix needs the parameter's form, not only its name (Q-9734).
_PARAM_CODES = frozenset({"UNKNOWN_PARAM", "PARAM_TYPE_MISMATCH"})


def param_forms(detail: dict[str, Any]) -> str:
    """Q-9734 (J08 Sonnet: ``UNKNOWN_PARAM`` said "use one of: ['window']", the next try was ``window=7``, refused
    again as an int): each strategy-tier parameter of a component with its type and, when it has a default, that
    default written as a value (``window: str, e.g. window='7d'``), from the bundled contract. Empty when it has
    none."""
    out = []
    for param in detail.get("parameters") or ():
        if not isinstance(param, dict) or param.get("tier", "strategy") != "strategy":
            continue
        name, kind, default = param.get("name"), param.get("type"), param.get("default")
        if not name:
            continue
        text = f"{name}: {kind}" if kind else str(name)
        if default is not None:
            text += f", e.g. {name}={default!r}"
        out.append(text)
    return "; ".join(out)


#: K6: a top-level declaration, at the start of a line (a declaration is written once, above the Pipeline).
_DECLARED = re.compile(r"^\s*(Execution|Outputs)\s*\(", re.M)
#: K6 (L2-75): what each absent declaration means, in one line each.
NO_EXECUTION_LINE = (
    "No Execution(...): this trades every bar, and execution.* settings (rebalance, buffer) need an "
    "Execution(...) line above the Pipeline."
)
NO_OUTPUTS_LINE = (
    'No Outputs(...): a study cannot read this file\'s own signal; to study it, add Outputs(slots=["<slot>"], '
    'roles={"<slot>": "signal"}) and Store the signal in that slot.'
)


def absent_declarations(source: str | None) -> dict[str, Any]:
    """K6 (L2-75), level 1 on only: ``declarations_absent``, when the file declares neither ``Execution`` nor
    ``Outputs``: it trades every bar and ``execution.*`` settings need an ``Execution`` line (J08 Opus and Haiku then
    had ``set execution.*`` refused), and a study cannot read its own signal without ``Outputs`` (J04 Opus, twice,
    studied Keel's 7- and 28-day momentum in place of the person's 20-day). A strategy (``Execution``) or a screen or
    signal file (``Outputs``) carries nothing, so an ordinary dry run is today's; the study refusal names the
    ``Outputs`` line for a strategy studied as a signal. Empty when off."""
    from ._toolsets import level1_on

    if not isinstance(source, str) or not level1_on() or _DECLARED.search(source):
        return {}
    return {"declarations_absent": [NO_EXECUTION_LINE, NO_OUTPUTS_LINE]}


#: Q-9757 (stand-in analysis F5): what a clean dry run's next call does, as facts, for the surface. FR4-S (BATCH-11):
#: no backtest-cost clause; agents read "one of the plan's backtests" as spending the person's allowance and stopped
#: to ask, and the allowance is already ``keel_account_status``'s and the plan limit answer's.
DRY_RUN_NOTE_NEW_CLI = "Compiled; nothing saved. The same command without --dry-run saves it as version 1 of a new strategy."
DRY_RUN_NOTE_NEW_MCP = "Compiled; nothing saved. The same call with dry_run=false saves it as version 1 of a new strategy."
DRY_RUN_NOTE_NEXT_CLI = (
    "Compiled; nothing saved. The same command without --dry-run saves it as the next version of "
    "{strategy_id}, and its earlier versions stay in its history."
)
DRY_RUN_NOTE_NEXT_MCP = (
    "Compiled; nothing saved. The same call with dry_run=false saves it as the next version of "
    "{strategy_id}, and its earlier versions stay in its history."
)


def dry_run_note(body: dict[str, Any], strategy_id: str | None) -> dict[str, Any]:
    """Q-9757, level 1 on only: ``dry_run_note`` on a dry run that validated with no error and compiled, saying what
    the same source does when saved (a new strategy's version 1, or the next version of ``strategy_id``). The stand-in
    stops (QD-103) were a fork between "nearest version known" and "building it is small"; this is the second half, as
    facts. No cost clause (FR4-S, BATCH-11). Empty when off, when the validation found an error, or when the compile
    refused."""
    from ._toolsets import level1_on

    validation = body.get("validation") or {}
    if (
        not level1_on()
        or body.get("compiled") is not True
        or not validation.get("ok")
        or validation.get("errors")
    ):
        return {}
    from ._surface_hints import usage_hint

    if strategy_id:
        words = usage_hint(DRY_RUN_NOTE_NEXT_CLI, DRY_RUN_NOTE_NEXT_MCP).format(
            strategy_id=strategy_id
        )
    else:
        words = usage_hint(DRY_RUN_NOTE_NEW_CLI, DRY_RUN_NOTE_NEW_MCP)
    return {"dry_run_note": words}


def _error_codes(errors: list[Any]) -> list[str] | None:
    """The rule codes of a validation block's ERRORS, for the audit row (Q-2368).

    Each error the local validator reports is an issue dict carrying its
    catalog ``code`` (``ValidationIssue.to_dict``; a parse failure arrives the
    same way through ``parse_error_issue``). Only the code is taken — never
    the message, the source or an argument — and ``record_outcome`` drops
    anything that is not rule-code shaped. Warnings are left out: they did
    not block the agent. A bare-string error (``validator-unavailable: ...``)
    names no rule and contributes nothing. ``None`` when no error has a code,
    so a valid call records no ``issue_codes`` at all.
    """
    codes = [e["code"] for e in errors if isinstance(e, dict) and isinstance(e.get("code"), str)]
    return codes or None


#: `/v1/strategies/compile`'s refusal prefixes (routers/sdk.py) → the catalog's
#: gate codes. Anything else the compiler refused is COMPILE_FAILED, keel-api's
#: own code for a save that does not compile (Q-2258).
_COMPILE_GATE_CODES = (("Parse error:", "PARSE_ERROR"), ("Lock error:", "LOCK_ERROR"))


def _compile_issue_code(compile_error: str | None) -> str | None:
    """The gate code a dry run's COMPILE-stage refusal records (Q-2563).

    The audit row recorded only the local validator's rule codes (Q-2368), so
    a dry run the server refused after local validation passed — every
    position-factory dry run between v1.183 and this fix — audited
    ``validation_ok: false`` with no code at all, invisible to any census
    keyed on ``issue_codes``. The server's ``errors`` are strings; their
    prefix is the route's own classification, and this is its one reader.
    Recorded only when the local validator named NO rule: a failure the
    validator already coded (a parse error's UNKNOWN_DECLARATION_KEY, a
    PARAM_OUT_OF_RANGE the server also refuses) is one failure, not two.
    ``None`` when nothing was refused.
    """
    if not compile_error:
        return None
    for prefix, code in _COMPILE_GATE_CODES:
        if compile_error.startswith(prefix):
            return code
    return "COMPILE_FAILED"


def _refusal_issue_codes(detail: dict[str, Any] | None) -> list[str]:
    """The rule codes keel-api's REFUSAL of a save names, for the audit row (Q-2564).

    A refused save reaches this tool as a ``KeelError`` whose ``detail`` is
    the server's structured body. Nothing was written, so the success path's
    ``record_outcome`` (``validation_ok`` + the response's error codes,
    Q-2368) never runs, and the row carried only the adapter's ``is_error``:
    a refused ``PARAM_EXPRESSION_NOT_ALLOWED`` save was indistinguishable
    from a call with a bad argument. Read in the order the body is
    authoritative, one failure recorded once:

    * ``validation.errors`` — the compiler's 422 (``COMPILE_FAILED``,
      keel-api ``_compile_failed_detail``) ships the validator's findings on
      the same input; their codes ARE the failure, exactly as the success
      path records them (errors only — ``issues`` there is every issue,
      warnings included);
    * ``issues`` (error severity) — the parse and unknown-Universe-mode 400s
      and the lock-gate 422 carry their one gate issue (Q-1695/Q-2207), the
      first of which is the code keel-api's own ``refusal_code`` stashes;
    * else the body's own ``code`` when the body IS a validation refusal (it
      carries an ``issues`` or ``validation`` slot): a ``COMPILE_FAILED``
      the validator could not name — Q-2563's rule for the dry run: never a
      codeless validation failure, never one failure counted twice.

    Empty for a refusal that judged no source (a 409 ``HEAD_MOVED``, the
    uncoded lock-hash conflict, a 404, an entitlement block): those carry no
    verdict and record none.
    """
    if not isinstance(detail, dict):
        return []
    validation = detail.get("validation")
    if isinstance(validation, dict) and isinstance(validation.get("errors"), list):
        codes = _error_codes(validation["errors"])
        if codes:
            return codes
    issues = detail.get("issues")
    if isinstance(issues, list):
        codes = _error_codes(
            [i for i in issues if isinstance(i, dict) and i.get("severity", "error") == "error"]
        )
        if codes:
            return codes
    code = detail.get("code")
    if isinstance(code, str) and code and ("issues" in detail or "validation" in detail):
        return [code]
    return []


def _record_refused_save(err: KeelError) -> None:
    """A refused save's verdict on the audit row (Q-2564).

    The server judged the source and refused it, so the row says
    ``validation_ok: false`` with the rules the refusal names — the same pair
    the dry run and the successful save record (Q-1840/Q-2368/Q-2563); the
    adapter adds ``is_error`` when the error is re-raised, and the envelope
    ``code`` is the refusal's first code (``errors.translate_http_error``).
    A refusal that judged no source records nothing here.
    """
    codes = _refusal_issue_codes(err.detail)
    if codes:
        record_outcome(validation_ok=False, issue_codes=codes)


def _universe_block(source: str, *, as_stored: bool) -> dict[str, Any] | None:
    """What this source will HOLD, read the one way every runtime reads it
    (``pipeline_engine.universe_symbols``, Q-1147/Q-1504).

    ``as_stored=True`` means ``source`` is the server's HEAD after the save
    (the bake has run: every mode carries ``resolved``); ``False`` means the
    caller's input (dry run), where a manual basket already reads as its
    typed symbols and a criteria mode reports that the save resolves it.
    Never raises — a source the parser rejects has no universe to report,
    and the validation block already carries that verdict.

    The count is the LISTED list (hip3-markets S01 §5.9's caller-role table:
    counts read ``listed_universe_symbols``): a local tool has no org, so it
    never applies the member rule, and the platform's answer is authoritative
    (S00 §3.10). With no builder dex active that is exactly the members list,
    so the block is HEAD's.
    """
    try:
        from pipeline_engine.dsl.parser import parse_strategy
        from pipeline_engine.universe_symbols import listed_universe_symbols

        u = parse_strategy(source).universe
    except Exception:  # noqa: BLE001 — feedback, never a gate
        return None
    if u is None:
        return None
    symbols = listed_universe_symbols(u)
    if u.resolved is not None:
        how = "resolved"
    elif symbols is not None:
        how = "manual_basket"
    else:
        how = "unresolved"
    block: dict[str, Any] = {
        "mode": u.mode,
        "market": u.market,
        "source": how,
        "as_stored": as_stored,
        "resolved_count": len(symbols) if symbols is not None else None,
        "resolved_preview": list(symbols[:8]) if symbols else [],
    }
    classes = _declared_classes(u)
    if classes is not None:
        # The classes the ranking draws from (hip3-markets S06 §5.5.1), only
        # when the declaration names a valid set other than crypto: every
        # universe without one reports HEAD's block.
        block["asset_classes"] = list(classes)
    # The universe-picks fields (design §3.2), AS DECLARED, only when declared:
    # a reader that hid `all` would show a universe with no size at all.
    for key in ("picks", "all", "top_fraction", "min_history", "exclude_tags"):
        value = getattr(u, key, None)
        if value is not None:
            block[key] = value
    if how == "unresolved":
        block["note"] = (
            "No resolved list yet: the save resolves this universe server-side "
            "(a dry run does not save)."
        )
        if u.mode == "top_volume":
            # 3C-30 (J03, W12): the rule, not only that a save resolves it. The list is the save's pick day's, held
            # for every day of every backtest of the version (a run's conditions name that pick day).
            block["note"] += " " + TOP_VOLUME_PICK_RULE
    elif how == "manual_basket":
        block["note"] = (
            "A manual basket holds its `symbols` (minus exclusions, plus "
            "inclusions) that Keel can trade; the save resolves them into "
            "`resolved` and names any it drops."
        )
    return block


#: 3C-30: when a ranked universe's markets are picked, and for how long they are held.
TOP_VOLUME_PICK_RULE = (
    "The save picks the markets by volume as of the day it saves, and every backtest of this version holds that one "
    "list for its whole window, whatever its dates; a market without data at a run's start joins when its data "
    "begins. Each run's conditions name the pick day."
)


def _declared_classes(u: Any) -> tuple[str, ...] | None:
    """A Universe's VALID declared classes other than crypto alone, else None
    (absent, crypto alone, or a value the validator reports as invalid)."""
    from pipeline_engine.dsl.spec import asset_classes_or_invalid

    classes = asset_classes_or_invalid(getattr(u, "asset_classes", None))
    return classes if isinstance(classes, tuple) else None


def _needs_server_resolve(source: str) -> bool:
    """Whether the dry run must ask the server's resolver: the source's
    Universe carries no resolved list yet and either names symbols the server
    must classify (a manual basket, or inclusions) or declares asset classes,
    whose pool only the server can rank (hip3-markets S06 §5.5.1). A universe
    with no class and no named symbol needs no call, as before.

    Q-9505: with ``KEEL_UNIVERSE_PICKS`` on, a flat ranked universe
    (``top_n``) resolves too, so the preview states how many markets the save
    will hold (``top_n=200`` is 179 while the venue lists 179) instead of the
    declared count. A declaration whose DECLARED size is already past the cap
    is not sent: the validator refuses it in this dry run, as the save does."""
    try:
        from pipeline_engine.dsl.parser import parse_strategy
        from pipeline_engine.dsl.spec import universe_over_cap

        u = parse_strategy(source).universe
    except Exception:  # noqa: BLE001 — the validation block carries a parse failure
        return False
    if u is None or u.resolved:
        return False
    if universe_over_cap(u) is not None:
        return False
    return bool(
        (u.mode == "manual" and u.symbols)
        or u.inclusions
        or _declared_classes(u)
        or _uses_pick_model(u)
        or (_picks_on() and u.mode == "top_volume" and u.top_n is not None)
    )


def _uses_pick_model(u: Any) -> bool:
    """Whether the declaration uses the universe-picks model (design §3.2):
    ``picks``, ``all``, ``top_fraction``, ``min_history`` or ``exclude_tags``.
    Such a universe's pool and counts only the server can give, so the dry run
    resolves it as the save will. False for every declaration written before
    the fields existed, which keeps HEAD's dry run for them."""
    from pipeline_engine.dsl.spec import uses_pick_fields

    return bool(uses_pick_fields(u) or getattr(u, "exclude_tags", None))


#: The server refusals a dry run re-raises: the save would be refused with
#: the same code and sentence, so the preview says so instead of a static
#: block. `ASSET_CLASS_UNAVAILABLE` (no market listed in a declared class) and
#: `BUILDER_DEX_NOT_AVAILABLE` (a class Keel does not offer this account) are
#: members of the resolver's nothing-tradeable family (S01 §5.8, S00 §3.1).
_DRY_RUN_REFUSALS = frozenset(
    {
        "UNIVERSE_NOTHING_TRADEABLE",
        "ASSET_CLASS_UNAVAILABLE",
        "BUILDER_DEX_NOT_AVAILABLE",
        # KEEL_UNIVERSE_PICKS off on the server (Q-9335, review N4): the dry run
        # says the save's one sentence instead of a clean "unresolved preview".
        "UNIVERSE_PICKS_NOT_AVAILABLE",
        # The platform cap on a size known only once resolved (`all`,
        # `top_fraction`, inclusions; Q-9494): the save refuses it with this
        # code and sentence, so a dry run that resolved it does too (Q-9505).
        # Until 2026-12-10 it fell to the unresolved preview and the dry run
        # said "valid" for a universe its save refused.
        "UNIVERSE_TOO_LARGE",
    }
)


def _named_additions_prior(source: str, ctx: ToolContext, strategy_id: str | None) -> str | None:
    """The saved source to preview an edit against (Q-9334, G8), or None.

    Only while KEEL_UNIVERSE_PICKS is on, only for an edit (``strategy_id``),
    and only when the source's ranked universe names an inclusion the saved
    one does not: then the save may keep the saved ranking and add the named
    markets, and the dry run must preview exactly that (exist F-04: it showed
    the carried list while the save stored it plus the named). Every other
    dry run is unchanged and makes no extra read."""
    if not strategy_id or not _picks_on():
        return None
    try:
        from pipeline_engine.dsl.parser import parse_strategy

        u = parse_strategy(source).universe
    except Exception:  # noqa: BLE001 — the validation block carries a parse failure
        return None
    if u is None or u.mode not in ("top_volume", "category") or not u.inclusions:
        return None
    head, _sequence = _head_source(ctx.get_client(), strategy_id)
    if head is None:
        return None
    try:
        saved = parse_strategy(head).universe
    except Exception:  # noqa: BLE001 — a HEAD that does not parse previews as before
        return None
    saved_inclusions = set((saved.inclusions or []) if saved is not None else [])
    return head if set(u.inclusions) - saved_inclusions else None


def _dry_run_universe_block(
    source: str, ctx: ToolContext, strategy_id: str | None = None
) -> dict[str, Any] | None:
    """The dry run's universe block, resolved the way the save will resolve it.

    Q-2283 (spec 03 U2/U5): when the Universe names symbols (a manual basket
    or inclusions), the dry run asks the server's resolver — the one every
    save uses — so a HIP-3 or unknown symbol is reported here, not after a
    save and a refused backtest. A basket with nothing tradeable raises the
    server's `UNIVERSE_NOTHING_TRADEABLE` refusal from this call. A criteria
    universe that names nothing is selected from the venue's own listings, so
    the save's resolution is enough and the block stays the static preview —
    unless it declares asset classes (hip3-markets S06 §5.5.1): then the dry
    run resolves too, and the block carries `asset_classes` and the server's
    `class_counts` (how many markets each class got), so a mixed universe's
    split is seen before it is saved. A class refusal
    (`ASSET_CLASS_UNAVAILABLE`, `BUILDER_DEX_NOT_AVAILABLE`) is raised like
    the nothing-tradeable one: the save would be refused the same way.

    The resolve goes through the CALLER's client (a hosted call carries the
    user's credentials). Any other failure leaves the static preview with
    `resolve_error` saying the preview could not resolve — the save resolves
    authoritatively either way; nothing is silently presented as resolved.
    """
    prior = _named_additions_prior(source, ctx, strategy_id)
    if prior is None and not _needs_server_resolve(source):
        return _universe_block(source, as_stored=False)
    from keel.tools.local import universe_resolve

    try:
        resolution = universe_resolve(
            source, client=ctx.get_client(), **({"prior_source": prior} if prior else {})
        )
    except ValidationError as e:
        if getattr(e, "error_code", None) in _DRY_RUN_REFUSALS:
            raise
        return _unresolved_preview(source, str(e))
    except KeelError:
        # Auth / entitlement / transport: the tool's normal error envelope,
        # exactly as the compile call above treats them.
        raise
    except Exception as e:  # noqa: BLE001 — preview only; said, never hidden
        return _unresolved_preview(source, f"{type(e).__name__}: {e}")
    block = _universe_block(resolution["source"], as_stored=False)
    if block is None:
        return None
    if resolution.get("resolution_note"):
        block["note"] = resolution["resolution_note"]
        block["dropped"] = list(resolution.get("dropped") or [])
        _add_bare_name_suggestions(block, ctx)
    if resolution.get("class_counts") is not None:
        block["class_counts"] = dict(resolution["class_counts"])
    written = resolution.get("top_n_written_down")
    if isinstance(written, dict) and _picks_on():
        # Q-9505: the save writes a top_n the venue cannot supply down to the
        # supply (U-02); the preview says so, with the count it will hold.
        block["top_n_written_down"] = dict(written)
        said = (
            f"The venue lists {written.get('achievable')} of the {written.get('requested')} "
            f"markets asked for, so the save holds {written.get('achievable')} and sets top_n "
            "to match."
        )
        block["note"] = f"{block['note']} {said}" if block.get("note") else said
    # universe-picks design §4.5: the one renderer's words and the per-pick
    # counts, the server's verbatim, so the card, the chat and the CLI say the
    # same thing; an older server omits them. `kept_ranking` (G8, Q-9334): the
    # preview kept the saved ranking and added the named markets.
    for key in ("label", "running_text", "pick_counts", "total", "kept_ranking"):
        if resolution.get(key) is not None:
            block[key] = resolution[key]
    return block


def _add_bare_name_suggestions(block: dict[str, Any], ctx: ToolContext) -> None:
    """A did-you-mean for every dropped BARE name the server's note left bare
    (chat M7): ``NVDA`` is listed as ``xyz:NVDA``, ``GOLD`` as ``xyz:GOLD``.

    The server's own suggestion rides its note: since L1-56 (Q-10383) a basket
    of bare names, resolved in HEAD's scope, has its unhinted unknowns
    classified again in the org's builder scope, so the note says
    "did you mean xyz:NVDA?" itself. A keel-api from before that change says
    only "not a Hyperliquid perp symbol Keel recognizes"; for it, this reads the markets
    Keel trades once through the caller's client and matches each bare name
    by ticker, display name or keyword, exactly one match per name; nothing
    is guessed. A note that carries a did-you-mean anywhere proves the server
    classified with the builder vocabulary (one scoped call covers every name),
    so such a note is left alone whole. ``did_you_mean`` maps the typed name to
    its listed symbol, and the note gains one sentence. Advisory: any failure
    leaves the block as it was.
    """
    if not _picks_on():
        # KEEL_UNIVERSE_PICKS off (Q-9335): main's dry run and save, with no
        # extra instruments read.
        return
    bare = [d for d in block.get("dropped") or [] if isinstance(d, str) and ":" not in d]
    note = str(block.get("note") or "")
    if not bare or "did you mean" in note:
        return
    try:
        rows = ctx.get_client().get(
            "/v1/universe/instruments",
            market="perp",
            include_unclassified="true",
            asset_classes=",".join(_asset_classes()),
        )
    except Exception:  # noqa: BLE001 — a hint, never a gate
        return
    if not isinstance(rows, list):
        return
    found: dict[str, str] = {}
    for name in bare:
        matches = sorted({r["symbol"] for r in rows if _row_names(r, name)})
        if len(matches) == 1:
            found[name] = matches[0]
    if not found:
        return
    block["did_you_mean"] = found
    block["note"] = note.rstrip(".") + ". " + _did_you_mean_sentence(found)


def _asset_classes() -> tuple[str, ...]:
    from pipeline_engine.dsl.spec import ASSET_CLASSES

    return ASSET_CLASSES


def _row_names(row: Any, name: str) -> bool:
    """Whether an instruments row is the market a bare ``name`` means: the
    ticker after the prefix, the display name or a keyword, case-insensitive;
    a native symbol never matches (it would have resolved)."""
    if not isinstance(row, dict) or ":" not in str(row.get("symbol", "")):
        return False
    folded = name.casefold()
    ticker = str(row["symbol"]).split(":", 1)[1].casefold()
    display = str(row.get("display_name") or "").casefold()
    keywords = [str(k).casefold() for k in row.get("keywords") or ()]
    return folded == ticker or (bool(display) and folded == display) or folded in keywords


def _did_you_mean_sentence(found: dict[str, str]) -> str:
    pairs = ", ".join(f"{name} is listed as {symbol}" for name, symbol in found.items())
    return f"Did you mean {pairs}? Write the listed symbol."


def _unresolved_preview(source: str, reason: str) -> dict[str, Any] | None:
    block = _universe_block(source, as_stored=False)
    if block is not None:
        block["resolve_error"] = (
            f"The dry run could not preview the resolution ({reason}); the save "
            "resolves this universe server-side."
        )
    return block


def _assert_refreshed(result: Any, strategy_id: Any) -> None:
    """A save sent with `refresh_universe` must say it resolved again
    (`universe_resolution.refreshed: true`, hip3-markets S06 §5.5.1). A
    keel-api that ignores the field (it drops unknown request fields), or a
    roll in progress, answers without it: that is raised, never passed over.
    The save itself stood, so the error names the strategy it wrote."""
    resolution = result.get("universe_resolution") if isinstance(result, dict) else None
    if isinstance(resolution, dict) and resolution.get("refreshed") is True:
        return
    from ._surface_hints import tool_ref

    err = KeelError(
        REFRESH_NOT_APPLIED,
        error_code="universe_refresh_not_applied",
        suggestion=(
            f"Read the strategy back ({tool_ref('keel_strategy_get')}) before trying again: "
            "the save is its latest version, with the list it had."
        ),
    )
    err.detail = {
        "strategy_id": strategy_id,
        "version": (
            result.get("current_sequence") or result.get("version")
            if isinstance(result, dict)
            else None
        ),
    }
    raise err


def _refreshed_note(resolution: dict[str, Any]) -> str:
    """ "Resolved again on this save: {n} markets.", then the server's note."""
    n = resolution.get("resolved_count")
    if not isinstance(n, int):
        n = len(resolution.get("resolved") or [])
    sentence = f"Resolved again on this save: {n} market{'' if n == 1 else 's'}."
    note = resolution.get("note")
    return f"{sentence} {note}" if note else sentence


def _add_refresh_hint(universe: dict[str, Any], validation: dict[str, Any]) -> None:
    """S06 §5.5.1: when validation carries UNIVERSE_CLASS_EXCLUDED, say how
    to resolve again, and that the user decides. Its own field, so it never
    competes with the one `next` line."""
    issues = [*(validation.get("warnings") or []), *(validation.get("errors") or [])]
    if not any(
        isinstance(issue, dict) and issue.get("code") == "UNIVERSE_CLASS_EXCLUDED"
        for issue in issues
    ):
        return
    from ._surface_hints import usage_hint

    how = usage_hint(cli="`--refresh-universe`", mcp="`refresh_universe=true`")
    universe["refresh_hint"] = (
        f"Saving again with {how} refreshes this list; resolving again can change every "
        "market in it."
    )


def _pipeline_name(source: str) -> str | None:
    """`Pipeline([...], name='sv_roc20')` → `"sv_roc20"`, best-effort.

    A dry run has no stored row to read a name from and the emitter's
    graph carries none, so without this the preview receipt introduced
    the user's strategy as `Untitled` seconds after they named it in the
    source they pasted (Q-1717). Never raises: an unparseable source has
    no name to report and the validation block already says why.
    """
    try:
        from pipeline_engine.dsl.parser import parse_strategy

        name = parse_strategy(source).pipeline.name
    except Exception:  # noqa: BLE001 — a render nicety never fails a dry run
        return None
    return name if isinstance(name, str) and name.strip() else None


def _parse_failure(errors: Any) -> dict[str, Any] | None:
    """The validation block's parse failure, or None when the source parsed.

    Read from the issue the local validator already emitted for it
    (`keel.tools.local.parse_error_issue`) rather than by parsing again, so
    the view and `validation.errors` are the SAME issue and cannot describe
    the failure two ways. `DSLParseError.__str__` always opens with
    "Parse error" (its constructor writes the prefix), whatever parse-tier
    code the parser attached.
    """
    for issue in errors or []:
        if isinstance(issue, dict) and str(issue.get("message") or "").startswith("Parse error"):
            return issue
    return None


def _saved_name(ctx: ToolContext, strategy_id: str | None) -> str | None:
    """The stored strategy's name when a dry run edits one, else None.

    One advisory read. A preview of an edit to "HYPE MACD cash" is about
    that strategy, and titling it by the source's `Pipeline(name=…)`
    identifier made it read as something else. Never raises.
    """
    if not strategy_id:
        return None
    try:
        row = ctx.get_client().get(f"/v1/strategies/{seg(strategy_id)}")
    except Exception:  # noqa: BLE001 — a title never fails a dry run
        return None
    name = row.get("name") if isinstance(row, dict) else None
    return name.strip() if isinstance(name, str) and name.strip() else None


#: `name='sv_roc20'` inside the source's `Pipeline(...)` call.
_PIPELINE_NAME_RE = re.compile(r"""\bname\s*=\s*(['"])([^'"\n]{1,200})\1""")


def _declared_pipeline_name(source: str) -> str | None:
    """The `Pipeline(..., name='x')` of a source that does NOT parse.

    `_pipeline_name` asks the parser, which is exactly what a parse failure
    cannot answer — and the R3 card then read "Untitled" beside the name
    the agent had written (Q-1840). A textual read of the LAST `name=` after
    the last `Pipeline(`: the pipeline's own name closes its call, and a
    component parameter called `name` earlier in the list must not win.
    """
    at = source.rfind("Pipeline(")
    if at < 0:
        return None
    found = _PIPELINE_NAME_RE.findall(source[at:])
    return found[-1][1].strip() or None if found else None


def _dry_run_view(
    ctx: ToolContext,
    source: str,
    validation: dict[str, Any],
    hero_url: str | None,
    *,
    size_override: str | None = "receipt",
    strategy_id: str | None = None,
    name: str | None = None,
    universe: dict[str, Any] | None = None,
) -> dict | None:
    """The view for a dry run, from `POST /v1/strategies/parse`.

    `universe` is this dry run's universe block, when it resolved: the card's
    header then shows the RESOLVED count and the server's label (universe-picks
    design §4.5, MIN-5), not the typed symbols' count or the declared cap.

    The parse endpoint is the server's own `spec_to_graph`, which is the
    derivation every other surface reads — so a dry run shows the user
    the SAME picture the save will produce, not a locally-guessed twin.
    Advisory in every direction: no client, no auth, an unparseable
    source ⇒ no view.

    `hero_url` is None when this dry run has no strategy to open
    (Q-1686). `build_view` then omits the view's `View in Keel:` line,
    so the prose an agent reads carries no link either — the picture is
    still worth showing; the link is not, because there is no target.
    """
    from ._strategy_view import build_view

    try:
        parsed = ctx.get_client().post("/v1/strategies/parse", json={"source": source})
    except Exception:  # noqa: BLE001 — a render nicety never fails a dry run
        return None
    if not isinstance(parsed, dict):
        return None
    # What to call this strategy, in the order the answer is most
    # authoritative: the name the caller asked for, then whatever the
    # server's own parse named it, then the `Pipeline(name=…)` in the
    # source itself (Q-1717).
    # The SAVED strategy's name outranks the source's `Pipeline(name=…)`
    # when the dry run edits one: the pipeline name is an identifier
    # (`hype_long_cash_macd`), the strategy name is what the user sees in
    # the app, and a preview titled by the former read as a different thing.
    resolved_name = (
        name or _saved_name(ctx, strategy_id) or parsed.get("name") or _pipeline_name(source)
    )
    graph = parsed.get("graph")
    if (
        isinstance(graph, dict)
        and isinstance(graph.get("universe"), dict)
        and isinstance(universe, dict)
        and universe.get("source") == "resolved"
        and _picks_on()
    ):
        # The header's `total` is the resolved count (design §4.5): a basket
        # that dropped three of four names reads "1", not "4"; the label is
        # the one renderer's words when the server gave them. Off
        # (KEEL_UNIVERSE_PICKS), the card's total is main's.
        graph = {**graph, "universe": dict(graph["universe"])}
        if isinstance(universe.get("resolved_count"), int):
            graph["universe"]["resolved_total"] = universe["resolved_count"]
        if isinstance(universe.get("label"), str) and universe["label"]:
            graph["universe"]["label"] = universe["label"]
    return build_view(
        graph,
        {"status": "PREVIEW", "validation": validation, "name": resolved_name},
        url=hero_url,
        source=source,
        size_override=size_override,
        object_id=strategy_id,
        # A screen's outputs with their units (Q-3637): the validator's own
        # sentences, already in this call's validation block.
        units=validation.get("units"),
    )


#: A save closer than this to the one before it is iteration the user
#: is paying for in versions (BUILD §2.7).
RAPID_SAVE_WINDOW_S = 120


def unchanged_line(version: Any) -> str:
    """The fact an unchanged save states (Q-2102), as its catalogue line.

    keel-api owns the fact (`StrategyResponse.unchanged`: the source matched
    HEAD, so no version was written); this is only its wording. A fact, no
    advice — founder: "just minimal here, dont say dont run or anything".
    """
    current = f" (v{version})" if version is not None else ""
    return f"No changes — source matches the current version{current}."


def _head_version_stamp(client: Any, strategy_id: str) -> tuple[Any, Any]:
    """`(sequence_number, created_at)` of the CURRENT head, or (None, None).

    Read BEFORE the PATCH: the HEAD-source read compose already does
    returns `source, sequence_number, commit_id, source_hash` and no
    timestamp, so the rapid-save line has no other source for "when was
    the last save". Advisory in every direction.
    """
    try:
        rows = client.get(f"/v1/strategies/{seg(strategy_id)}/versions", limit=1)
    except Exception:  # noqa: BLE001 — a hint never fails a save
        return None, None
    if isinstance(rows, dict):
        rows = rows.get("data") or rows.get("items") or []
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None, None
    return rows[0].get("sequence_number"), rows[0].get("created_at")


def _rapid_save_next(previous_sequence: Any, previous_created_at: Any, version: Any) -> str | None:
    """`Saved v4 18s after v3 — …` (BUILD §2.7).

    Every save is a version the user sees in their history; a burst of
    them turns one edit into five rows. The line says so at the moment
    it happens, which is the only moment it lands.
    """
    from datetime import UTC, datetime

    if not isinstance(previous_created_at, str) or not previous_created_at:
        return None
    try:
        stamped = datetime.fromisoformat(previous_created_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamped.tzinfo is None:
        stamped = stamped.replace(tzinfo=UTC)
    elapsed = (datetime.now(UTC) - stamped).total_seconds()
    if elapsed < 0 or elapsed >= RAPID_SAVE_WINDOW_S:
        return None
    if version is None or previous_sequence is None:
        return None
    # A fact and a call (spec 02 §2.4 #1(c), R-23) — never how to iterate:
    # "save once per user-visible step" was method, the chat layer's.
    return (
        f"Saved v{version} {int(elapsed)}s after v{previous_sequence} — each save is "
        "a version in the user's history; dry_run=true previews without saving."
    )


def _no_backtest_next(client: Any, strategy_id: Any) -> str | None:
    """`No backtest of this strategy has been run yet.` (BUILD §2.7 / W5 P1).

    A fact in the indicative (spec 05 R-L4 / D-13 L3): the line states that
    no completed run exists and stops. It used to spell out the call —
    `keel_backtest_run(strategy_id=…) runs the platform's default window …`
    — which is a quota-spending suggestion chained onto a save. Whether to
    run one is the user's call, not the result's. Silent the instant a run
    exists.
    """
    from ._backtest_view import normalized_status
    from ._pagination import extract_paginated

    if not strategy_id:
        return None
    try:
        payload = client.get("/v1/backtests", strategy_id=strategy_id, limit=1)
    except Exception:  # noqa: BLE001 — a hint never fails a save
        return None
    rows, _ = extract_paginated(payload)
    if any(normalized_status(row) == "completed" for row in rows if isinstance(row, dict)):
        return None
    return "No backtest of this strategy has been run yet."


def _is_screen(source: str | None) -> bool:
    """Whether ``source`` is a screen: the file kind keel-api stores it as.

    ``file_kind`` is the one owner (keel-api calls it on every save), so a
    file with ``Outputs(...)`` is a screen here exactly when it is one there.
    A source that does not parse is not a screen — the save that stored it
    would have been refused first.
    """
    if not source:
        return False
    try:
        from pipeline_engine.dsl.parser import parse_strategy
        from pipeline_engine.dsl.spec import file_kind

        return file_kind(parse_strategy(source)) == "screener"
    except Exception:  # noqa: BLE001 — a hint never fails a save
        return False


def screen_not_run_line(strategy_id: Any) -> str:
    """The `next` a saved screen carries (Q-3637), worded once.

    A screen has no values until it runs, so its next step is the run — the
    founder's claude.ai test read "No backtest of this strategy has been run
    yet" here and then called `keel_screener_view` before any run existed.
    The run call is named only where this surface serves screens (R-L4).
    """
    from ._toolsets import screens_served

    line = "This version of the screen has not run yet, so it has no values to view"
    if strategy_id and screens_served():
        return f'{line}; keel_screener_run(strategy_id="{strategy_id}") runs it.'
    return line + "."


def _screen_not_run_next(
    client: Any, strategy_id: Any, version: Any, *, unchanged: bool
) -> str | None:
    """`screen_not_run_line`, unless a completed run of this version exists.

    A save that wrote a version wrote one nothing has run, so only an
    unchanged save (HEAD kept) reads the screen's runs. A read that fails
    says nothing — it cannot tell, the same rule `_no_backtest_next` keeps.
    """
    if not strategy_id:
        return None
    if unchanged:
        try:
            runs = client.get(f"/v1/screeners/{seg(strategy_id)}/runs", limit=10)
        except Exception:  # noqa: BLE001 — a hint never fails a save
            return None
        if not isinstance(runs, list):
            return None
        done = {"completed", "completed_partial"}
        if any(
            isinstance(r, dict)
            and str(r.get("status") or "").lower() in done
            and (version is None or str(r.get("sequence")) == str(version))
            for r in runs
        ):
            return None
    return screen_not_run_line(strategy_id)


def _persisted_change(before: str | None, after: str) -> Any:
    """What this update changed — BOTH halves of the source pair.

    `keel_strategy_diff`'s own `diff_sources` compares the PIPELINE, and
    `_declarations.declarations_between` compares the declarations;
    neither is re-implemented here and neither is optional. Before
    Q-1707 only the pipeline half ran, so an edit to `Globals`,
    `Universe` or `Execution` produced no change block at all (`view.
    change = null`) and a mixed save reported only the component it
    touched — `"1 changed"` beside a silently-moved `bar_offset`.

    The declarations ride under the `declarations` key in the SAME
    `{section: {key: {a, b}}}` shape `keel_backtest_compare` puts on
    its `spec_diff`; `change_from_diff` carries it onto the view.

    Advisory in both halves: no previous source, an unparseable one, or
    a differ failure ⇒ that half is absent and the view degrades — a
    render nicety never fails a save that already succeeded.
    """
    if not before or before == after:
        return None
    try:
        from .strategy_diff import diff_sources

        change = diff_sources(before, after)
    except Exception:  # noqa: BLE001 — a render nicety never fails a save
        return None
    try:
        from ._declarations import declarations_between

        change["declarations"] = declarations_between(before, after)
    except Exception:  # noqa: BLE001, S110 — the pipeline half still stands
        pass
    return change


#: The last resort when neither the caller nor the diff names a change
#: (the before could not be read, or the differ failed). Never empty.
FALLBACK_COMMIT_MESSAGE = "Update strategy source"


def commit_message_for_save(
    given: Any, before: str | None, after: str, *, name: str | None = None
) -> str:
    """The version's message — NEVER empty (Q-1752).

    Every MCP save used to land with an empty `message` in
    strategy.commits, so the version history could not tell a 10% buffer
    variant from a 20% one. Precedence: the caller's `message`; for a
    create, `Create <name>`; else the change itself, worded by the one
    owner of change wording (`commit_message_from_diff`); else a fallback.
    Shared by compose and the workspace push (`keel.workspace.push`).
    """
    if isinstance(given, str) and given.strip():
        return given.strip()
    if before is None:
        return f"Create {name}" if name else FALLBACK_COMMIT_MESSAGE
    from ._strategy_view import commit_message_from_diff

    derived = commit_message_from_diff(_persisted_change(before, after))
    return derived or FALLBACK_COMMIT_MESSAGE


def _stored_lock(client: Any, strategy_id: str) -> tuple[dict[str, int] | None, str | None]:
    """The strategy's stored component lock and keel-api's hash of it.

    Advisory like the HEAD reads below: a failed read sends no lock, which
    keel-api answers by evolving the stored lock itself — the same pins."""
    try:
        strategy = client.get(f"/v1/strategies/{seg(strategy_id)}")
    except Exception:  # noqa: BLE001 — advisory read; the save keeps the stored pins either way
        return None, None
    if not isinstance(strategy, dict):
        return None, None
    lock = strategy.get("component_lock")
    lock_hash = strategy.get("lock_hash")
    return (
        dict(lock) if isinstance(lock, dict) and lock else None,
        lock_hash if isinstance(lock_hash, str) and lock_hash else None,
    )


def _requested_lock(args: dict) -> dict[str, int] | None:
    """The caller's ``component_lock`` — ``{component: version}`` — or None.

    The pins the caller composed at (dollar-volume spec 02 §1/§3, DV13): an
    external agent applies an upgrade by moving a pin here and saving. Any
    other shape is a usage error, never a silent fallback to the stored pins.
    """
    raw = args.get("component_lock")
    if raw is None:
        return None
    if not isinstance(raw, dict) or not all(
        isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
        for k, v in raw.items()
    ):
        raise ValidationError(
            "`component_lock` must map component names to integer versions, "
            'e.g. {"RollingUniverseMask": 2}.',
            input={"component_lock": raw},
        )
    return dict(raw)


def _head_source(client: Any, strategy_id: str) -> tuple[str | None, Any]:
    """The stored HEAD source and its sequence number, best-effort."""
    try:
        head = client.get(f"/v1/strategies/{seg(strategy_id)}/versions/HEAD/source")
    except Exception:  # noqa: BLE001 — advisory read
        return None, None
    if not isinstance(head, dict):
        return None, None
    source = head.get("source")
    return (
        source if isinstance(source, str) and source else None,
        head.get("sequence_number"),
    )


# ── Level 1: a save of settings, the hint, and why a file saved as a screen ─────────────────────────────────

#: The inputs of a save of settings (T9). Each is declared under the `variations` capability, so the
#: guard refuses it for a caller whose service does not list that; any one given makes the call one.
VARIATION_INPUTS: tuple[str, ...] = (
    "settings",
    "settings_from",
    "base",
    "addresses_from",
    "built_from",
)

#: What a save of settings takes beside them. Anything else given with them is a conflict: the
#: variation route resends no source and keeps the strategy's name, thesis and pins.
_VARIATION_ALSO = frozenset({"strategy_id", "dry_run", "message", "present"})


#: What an edit saved from source answers when it was given ``built_from`` and its source matched the saved version
#: (``unchanged``): no new version was made, so there is none to record them on. Every other source save records
#: them: a new strategy on the create (FR1 lane P, J09) and an edit on the update (RW-37, Q-9915: the update route
#: takes ``built_from`` since round 11).
BUILT_FROM_NOT_RECORDED = (
    "built_from was not recorded: the source matched the saved version, so this save made no new version to "
    "record it on."
)


def variation_given(args: dict) -> bool:
    """Whether the call is a save of settings: any of :data:`VARIATION_INPUTS` given. L2-5 (T10, A-4): ``built_from``
    beside ``source`` and no other settings input is a SOURCE save (J09 Opus and Sonnet, W13 Opus were refused "A save
    of `settings` applies them to a saved strategy" with no next call); the save says it did not record
    ``built_from`` (:data:`BUILT_FROM_NOT_RECORDED`). With ``settings`` it stays a save of settings."""
    given = [name for name in VARIATION_INPUTS if args.get(name) is not None]
    # FR1 lane P (J09 wave 2): the CLI's `--source-file` arrives as `source_file`, read into `source` later, so a
    # source given either way makes this a source save.
    if given == ["built_from"] and (
        args.get("source") is not None or args.get("source_file") is not None
    ):
        return False
    return bool(given)


def similar_asked() -> dict[str, str]:
    """The query that asks a create or ``PATCH`` save for lane A6's hint, or ``{}``.

    Asked only when level 1 is on and the service lists ``similar`` (handoffs/A6.md, B-5.md): with it
    off the request is today's, byte for byte, and the hint is never computed."""
    from ._toolsets import level1_on

    return {"include": "similar"} if level1_on() and level1_on("similar") else {}


def saved_as_fields(validation: Any) -> dict[str, Any]:
    """``{"saved_as": {"kind": "screen", …lane P's block}}`` when this file is a screen though some of its
    outputs' roles were declared (Q-9653), else ``{}``.

    The block is ``pipeline_engine.validation_shared.signal_shortfall`` over the validated file's outputs
    (lane P), carried by the local validator as ``signal_shortfall``. Said only when ``meant_signal``: a file
    that declares no role is a screen on purpose, and today's answer for it does not change. Behind level 1;
    the switch is read only when there is something to say."""
    block = validation.get("signal_shortfall") if isinstance(validation, dict) else None
    if (
        not isinstance(block, dict)
        or block.get("meant_signal") is not True
        or not isinstance(block.get("line"), str)
    ):
        return {}
    from ._toolsets import level1_on

    if not level1_on():
        return {}
    return {"saved_as": {"kind": "screen", **block}}


def variation_block(answer: dict[str, Any]) -> dict[str, Any]:
    """The variation route's answer, as the tool serves it: the change in the strategy's own terms.

    ``description`` is keel-api's words for the change; ``settings`` says, for each setting asked for,
    whether it was ``carried``, ``changed``, ``moved``, ``ambiguous`` or ``missing``; ``changes`` is one row
    per value that moved; ``ref`` names the variation (handoffs/A4.md §2)."""
    base = answer.get("base") if isinstance(answer.get("base"), dict) else {}
    block: dict[str, Any] = {
        "ref": answer.get("ref"),
        "base": base.get("ref"),
        "description": answer.get("description"),
        "unchanged": answer.get("unchanged") is True,
        "settings": list(answer.get("settings") or []),
        "changes": list(answer.get("changes") or []),
    }
    version = answer.get("version")
    if isinstance(version, dict) and version.get("ref"):
        block["version"] = version["ref"]
    if answer.get("standing_problems"):
        # Validator problems the BASE already has: never a refusal of this list.
        block["standing_problems"] = answer["standing_problems"]
    # Round 3b (lane R3b-E §2): what the version was built from (RW-37) and each book the save left on an older
    # version, with the call that moves it (RW-46). keel-api serves both on a save; [] when no book was left.
    if answer.get("built_from"):
        block["built_from"] = list(answer["built_from"])
    if "books_left" in answer:
        block["books_left"] = [_book_left(book) for book in answer["books_left"] or []]
    return block


def _book_left(book: Any) -> Any:
    """3D-34 (a1 w12-03b): one book a save left on an older version, as served, with two words changed. A paper
    book's ``status`` is keel-app's word for it (``_paper_status.paper_status_word``: a running one reads "Paper"),
    never the deployment vocabulary's "LIVE", which a reader takes for real capital; keel-api's raw word is left
    alone (``API/services/variations.py``). Its ``next`` is keyed ``args``, as every next call the tools serve,
    in place of the service's ``input``. ``books_left`` is served only on a save of settings (level 1)."""
    if not isinstance(book, dict):
        return book
    out = dict(book)
    if out.get("kind") == "paper" and isinstance(out.get("status"), str):
        from ._paper_status import paper_status_word

        out["status"] = paper_status_word(out["status"])
    nxt = out.get("next")
    if isinstance(nxt, dict) and "input" in nxt and "args" not in nxt:
        out["next"] = {("args" if key == "input" else key): value for key, value in nxt.items()}
    return out


def _variation_conflicts(args: dict) -> list[str]:
    """The inputs given beside a save of settings that it cannot honour."""
    declared = INPUT_SCHEMA["properties"]
    out = []
    for name, value in args.items():
        if name not in declared or name in VARIATION_INPUTS or name in _VARIATION_ALSO:
            continue
        if value is None or value is False or (isinstance(value, str) and not value.strip()):
            continue
        out.append(name)
    return sorted(out)


def _variation_payload(args: dict) -> dict[str, Any]:
    payload: dict[str, Any] = {"set": dict(args.get("settings") or {})}
    if args.get("base") is not None:
        payload["base"] = str(args["base"])
    if args.get("settings_from"):
        given = args["settings_from"]
        payload["from"] = [given] if isinstance(given, str) else list(given)
    if args.get("addresses_from") is not None:
        payload["addresses_from"] = str(args["addresses_from"])
    if args.get("built_from"):
        payload["built_from"] = list(args["built_from"])
    message = args.get("message")
    if isinstance(message, str) and message.strip():
        payload["message"] = message.strip()
    return payload


#: The refusal codes of a setting whose address is not one the version has (`research.addresses.ADDRESS_CODES`, and
#: the variation route's own missing and ambiguous settings).
_ADDRESS_PROBLEMS = ("STUDY_ADDRESS_", "VARIATION_SETTING_MISSING", "VARIATION_SETTING_AMBIGUOUS")


def _point_at_addresses(err: KeelError, strategy_id: str, base: Any, problems: list) -> None:
    """RW-44, L2-16 (round 3b item 24), level 1 only: a save refused for an address names the read that lists the
    version's settings with their addresses (`keel_research_get(subject=…)`) as its next call. Nothing else changes."""
    from ._toolsets import level1_on

    codes = [str(p.get("code") or "") for p in problems if isinstance(p, dict)]
    if not any(code.startswith(_ADDRESS_PROBLEMS) for code in codes) or not level1_on():
        return
    from keel.errors import tool_on_surface

    if not tool_on_surface("keel_research_get"):
        return
    version = str(base).lstrip("v") if base is not None else ""
    pinned = f"@{version}" if version.isdigit() else ""
    subject = f'Strategy("{strategy_id}{pinned}")'
    err.recovery_tool = "keel_research_get"
    err.recovery_tool_args = {"subject": subject}
    err.suggestion = (
        f"{err.suggestion} The version's settings and their addresses are listed by "
        f"keel_research_get(subject={subject!r}); keel_strategy_get's `study_ref` names a version the same way."
    )


def _post_variation(
    client: Any, strategy_id: str, payload: dict[str, Any], hint: dict[str, str]
) -> dict[str, Any]:
    """``POST /v1/strategies/{id}/variations``, with its refusal worded for the agent and its echo checked.

    ``hint`` is :func:`similar_asked`'s query: the route answers ``similar`` once it serves the hint
    (handoffs/D3.md hands it the lines); until then the query is ignored and no hint is relayed."""
    from ._base import require_applied

    try:
        answer = client.post(f"/v1/strategies/{seg(strategy_id)}/variations", json=payload, **hint)
    except KeelError as e:
        _record_refused_save(e)
        detail = e.detail if isinstance(getattr(e, "detail", None), dict) else {}
        problems = detail.get("problems") if isinstance(detail.get("problems"), list) else []
        if detail.get("code") == "VARIATION_REFUSED" and problems:
            # Every problem at once (handoffs/A4.md §2): each names its address and what may be sent.
            lines = []
            for p in problems:
                if not isinstance(p, dict):
                    continue
                words = p.get("fix") or p.get("message") or p.get("code")
                valid = p.get("valid")
                if isinstance(valid, list) and valid:
                    words = f"{words} Valid: {', '.join(str(v) for v in valid[:8])}."
                lines.append(f"{p.get('address') or p.get('code')}: {words}")
            e.suggestion = "Nothing was saved. " + " ".join(lines)
            _point_at_addresses(e, strategy_id, payload.get("base"), problems)
        raise
    if not isinstance(answer, dict):
        answer = {}
    asked = bool(payload.get("set") or payload.get("from"))
    applied = answer.get("applied")
    require_applied(
        "keel_strategy_compose",
        {"settings": payload.get("set") or payload.get("from")} if asked else {},
        {"settings": applied} if isinstance(applied, dict) else None,
    )
    if not isinstance(answer.get("description"), str):
        raise KeelError(
            "Keel answered the save of settings without describing the change, so this result does "
            "not show them applied.",
            error_code="unexpected_response",
        )
    return answer


def _variation_handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    """A save of settings on a named version, or its dry run: ``POST …/variations`` (handoffs/A4.md)."""
    strategy_id = (args.get("strategy_id") or "").strip()
    if not strategy_id:
        raise KeelError(
            "A save of `settings` applies them to a saved strategy: pass `strategy_id`.",
            error_code="missing_input",
            exit_code=2,
            suggestion="Pass `strategy_id` (and `base` for a version other than HEAD).",
        )
    conflicts = _variation_conflicts(args)
    if conflicts:
        names = ", ".join(f"`{n}`" for n in conflicts)
        raise KeelError(
            f"{names} cannot be given with a save of settings: it resends no source and keeps the "
            "strategy's name, thesis and component versions.",
            error_code="conflicting_inputs",
            exit_code=2,
            suggestion=(
                f"Drop {names}, or save the source without `settings`, `settings_from`, `base`, "
                "`addresses_from` and `built_from`."
            ),
        )
    payload = _variation_payload(args)
    dry_run = bool(args.get("dry_run", False)) or ctx.dry_run
    client = ctx.get_client()
    from .open_in_app import app_url_for

    hero_url = app_url_for("strategy", strategy_id, ctx)
    hint = similar_asked()
    if dry_run:
        answer = _post_variation(client, strategy_id, {**payload, "dry_run": True}, hint)
        out = _variation_dry_run(ctx, args, strategy_id, answer, hero_url)
        if hint and isinstance(answer.get("similar"), dict):
            out.extra["similar"] = answer["similar"]
        return out

    previous_source, previous_sequence = _head_source(client, strategy_id)
    _, previous_created_at = _head_version_stamp(client, strategy_id)
    answer = _post_variation(client, strategy_id, payload, hint)
    saved = answer.get("saved") is True
    result = answer.get("strategy") if isinstance(answer.get("strategy"), dict) else None
    if saved and result is None:
        raise KeelError(
            "Keel said it saved the settings but did not return the saved strategy, so this result "
            "does not show the save.",
            error_code="unexpected_response",
            suggestion=f'keel_strategy_get(strategy_id="{strategy_id}") reads what is stored.',
        )
    if not saved:
        # Nothing to save: every value is the one the base already holds (or nothing was asked).
        base = answer.get("base") if isinstance(answer.get("base"), dict) else {}
        result = {
            "strategy_id": strategy_id,
            "unchanged": True,
            "current_sequence": base.get("version"),
        }
    if hint and isinstance(answer.get("similar"), dict):
        # The route serves the hint beside its own answer, not inside today's save answer.
        result = {**result, "similar": answer["similar"]}
    sid = result.get("strategy_id") or strategy_id

    workspace_sync: dict[str, Any] | None = None
    from keel.hosting import is_hosted

    if saved and not is_hosted():
        # The same write-back a source save does (spec 08 R3), from the stored text.
        try:
            from keel.workspace import write_back_after_server_update

            from .strategy_get import read_source

            stored = read_source(client, sid)
            if stored:
                workspace_sync = write_back_after_server_update(
                    sid,
                    source=stored,
                    server_source_hash=result.get("source_hash"),
                    server_sequence=result.get("current_sequence"),
                    server_name=result.get("name"),
                )
        except Exception:  # noqa: BLE001, S110 — advisory write-back; the save already succeeded
            workspace_sync = None

    # `source=""`: the save's tail reads the stored text back and validates THAT (the variation was
    # written server-side), so the placeholder verdict below is replaced whenever the read succeeds.
    unread = {
        "ok": False,
        "errors": ["The saved version was not read back, so it was not validated here."],
        "warnings": [],
        "units": [],
    }
    out = _finish_save(
        ctx,
        client,
        args,
        sid=sid,
        strategy_id=strategy_id,
        result=result,
        source="",
        validation=unread,
        use_context=None,
        use_validation_args={},
        stored_lock=None,
        requested_lock=None,
        upgrade_lock=None,
        create_only_dropped=[],
        workspace_sync=workspace_sync,
        refresh=False,
        previous_source=previous_source,
        previous_sequence=previous_sequence,
        previous_created_at=previous_created_at,
        variation=variation_block(answer),
        similar_was_asked=bool(hint),
    )
    if saved and not out.extra.get("unchanged"):
        # Level 1 (RW-52; round 3b item 22): the run of the version this save made. A save of settings is level 1
        # already; `answer_next_call` adds nothing for a surface that does not list the backtest tool.
        from ._handoff import answer_next_call

        # L2-6 (T14): a screen is run, never backtested; its settings save keeps the screen's run
        screen_run = out.extra.get("next_call")
        nxt = (
            screen_run
            if isinstance(screen_run, dict) and screen_run.get("tool") == "keel_screener_run"
            else answer_next_call(
                "keel_backtest_run",
                # The version made, when the answer names it; else HEAD, which this save just became.
                {
                    "strategy_id": sid,
                    **({"version": v} if (v := out.extra.get("version")) is not None else {}),
                },
                "Runs a backtest of the version this save made.",
            )
        )
        if nxt is not None and nxt.get("tool") == "keel_backtest_run":
            # Q-10663: no backtest offered at 0 left; what is left and when, in its place.
            from ._handoff import backtests_out

            left = backtests_out(ctx)
            if left is not None:
                out.extra["backtests_left"] = left
                nxt = None
        if nxt is not None:
            out.extra["next_call"] = nxt
    return out


def _variation_dry_run(
    ctx: ToolContext, args: dict, strategy_id: str, answer: dict[str, Any], hero_url: str | None
) -> OutcomeResult:
    """A dry run of a save of settings: the description of the change, nothing saved."""
    body: dict[str, Any] = {
        "dry_run": True,
        # The route compiled the varied strategy as a save would (handoffs/A4.md §2).
        "compiled": True,
        "compile_error": None,
        "variation": variation_block(answer),
    }
    varied = answer.get("source")
    validation: dict[str, Any] | None = None
    if isinstance(varied, str) and varied:
        validation = _try_local_validate(varied, pre_save=True)
        body["validation"] = {
            "ok": validation["ok"] and not validation["errors"],
            "errors": validation["errors"],
            "warnings": validation["warnings"],
            **({"units": validation["units"]} if validation.get("units") else {}),
        }
        saved_as = saved_as_fields(validation)
        if saved_as:
            body.update(saved_as)
            body["next"] = saved_as["saved_as"]["line"]
        view = _dry_run_view(
            ctx,
            varied,
            body["validation"],
            hero_url,
            size_override="structure" if present_choice(args) == "view" else "receipt",
            strategy_id=strategy_id,
        )
        if view is not None:
            body["view"] = view
    record_outcome(
        validation_ok=bool(body.get("validation", {}).get("ok", True)),
        issue_codes=_error_codes(body.get("validation", {}).get("errors") or []),
    )
    return OutcomeResult(run_id=strategy_id, hero_url=hero_url, share_url=None, extra=body)


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    if variation_given(args):
        # A list of settings on a named version, no source resent (T9, level 1). The guard has
        # already refused these inputs for a caller whose service does not list `variations`.
        return _variation_handler(args, ctx)
    source = _read_source(args)
    strategy_id: str | None = args.get("strategy_id")
    name: str | None = args.get("name")
    dry_run: bool = bool(args.get("dry_run", False)) or ctx.dry_run
    parent_version: str | None = args.get("parent_version")
    description: str | None = args.get("description")
    requested_lock = _requested_lock(args)

    # On the listed (hosted) surface a save of an EXISTING strategy only
    # appends a version (Q-2265 append-only policy, founder 2026-10-01): its
    # name and thesis are set when it is created here and edited in the Keel
    # app, so this tool never replaces either in place and stays
    # destructiveHint=false honestly. Dropped inputs are SAID in the result,
    # never silently ignored. The full/local profile keeps update semantics.
    from ._toolsets import is_listed_profile

    create_only_dropped: list[str] = []
    if strategy_id and is_listed_profile():
        create_only_dropped = [k for k in ("name", "description") if args.get(k) is not None]
        name = None
        description = None

    # The stored pins of the strategy being updated (spec 02 §1): the save
    # sends them back with their hash, so it keeps them (the server evolves
    # them over the edit) unless someone moved them since, which is a 409.
    stored_lock, stored_lock_hash = (
        _stored_lock(ctx.get_client(), strategy_id) if strategy_id else (None, None)
    )
    # A save whose text IS the planner's upgrade of HEAD (the listed
    # profile's route: the POSITION_UPGRADE_AVAILABLE issue's result_source)
    # is valid only at the planner's lock when the upgrade moved a pin
    # (Q-2448): the stored pins re-evolved keep the old one. It is saved as
    # if the caller had passed that lock; any other save is untouched.
    upgrade_lock: dict[str, Any] | None = None
    if strategy_id and requested_lock is None and stored_lock:
        from ._known_issue import head_upgrade_lock

        upgrade_lock = head_upgrade_lock(
            ctx.get_client(), strategy_id, source, base_lock=stored_lock
        )
        if upgrade_lock is not None:
            requested_lock = dict(upgrade_lock["component_lock"])
    # The pins this save is FOR: the caller's lock laid over the stored one
    # (keel-api evolves the same union), else the stored lock.
    base_lock = (
        {**(stored_lock or {}), **requested_lock} if requested_lock is not None else stored_lock
    )

    # 1. Read authorized Use copies before ordinary local validation. A dry
    # run validates as the save it previews (pre_save), which resolves a criteria universe.
    use_context = _use_context(source, ctx, strategy_id)
    use_validation_args = (
        {"use_context": use_context, "consumer_id": strategy_id} if use_context is not None else {}
    )
    validation = _try_local_validate(
        source, pre_save=dry_run, base_lock=base_lock, **use_validation_args
    )

    # Per the system policy keel-api ships: validation is FEEDBACK, not a
    # gate. The web app editor (JS validator inline) + keel-api strategy
    # POST/PATCH (logs warnings, doesn't block) + chat-api (validate is a
    # separate read-only tool) all surface validation issues to the user
    # without blocking the save. Only parse / compile errors block.
    # Pre-v0.4.x our MCP wrapper was the outlier — it raised on validation
    # errors. Now we match the rest of the system. See
    # `projects/agent-v2/06-prod-readiness-followups.md` for the deeper
    # rationale (Python vs JS validator divergence on per-component
    # input_type literals — fix is to treat the strict literal check as
    # advisory, matching what runtime + JS already accept).

    if dry_run:
        # Optionally hit the server compile endpoint for richer errors.
        # We still try compile even if local validation flagged issues —
        # compile is the source-of-truth gate.
        compiled: dict[str, Any] | None = None
        compile_error: str | None = None
        # L2-7 (T17, RW-58): lane A6's hint on a dry run too, asked only at level 1 (a save already asks); an agent
        # learned of a near copy only after saving one. Off, today's request.
        dry_hint = similar_asked()
        try:
            from keel.tools.remote import strategy_compile

            compiled = strategy_compile(
                source=source,
                component_lock=validation.get("lock"),
                **({"strategy_id": strategy_id} if use_context is not None and strategy_id else {}),
                **({"params": dry_hint} if dry_hint else {}),
            )
        except (UsageError, ValidationError) as e:
            # 400/422 — the compiler rejected the SOURCE. That is the
            # genuine compile verdict this field exists for.
            compile_error = str(e)
        except KeelError:
            # Auth/entitlement/transport failures are NOT compile verdicts
            # (Q-0499/W3-F F6: a role 403 was reported as compiled:false).
            # Re-raise into the tool's normal error envelope so the agent
            # sees auth_failed/insufficient_entitlements + recovery hints.
            raise
        except Exception as e:  # noqa: BLE001 — local best-effort (e.g. lock plumbing) stays non-fatal
            compile_error = str(e)

        # `/v1/strategies/compile` answers a REFUSAL as a 200 whose body is
        # `{compiled: false, errors: [...]}` (routers/sdk.py) — a non-empty
        # dict, so `bool(compiled)` read every refusal as success and a parse
        # error came back `compiled: true, compile_error: null` beside its
        # own error (Q-1840). The verdict is the field, not the body.
        compiled_ok = isinstance(compiled, dict) and compiled.get("compiled", True) is True
        if isinstance(compiled, dict) and not compiled_ok and compile_error is None:
            refused = [str(e) for e in (compiled.get("errors") or []) if e]
            compile_error = "; ".join(refused) or "The compiler refused this source."
        body: dict[str, Any] = {
            "validation": {
                "ok": validation["ok"] and not validation["errors"],
                "errors": validation["errors"],
                "warnings": validation["warnings"],
                **({"info": validation.get("info", [])} if use_context is not None else {}),
                # A screen's output units, read back verbatim (L13 §2a.1);
                # absent for a strategy, so its result is unchanged.
                **({"units": validation["units"]} if validation.get("units") else {}),
            },
            "compiled": compiled_ok,
            "compile_error": compile_error,
            "dry_run": True,
        }
        if dry_hint and compiled_ok and isinstance(compiled.get("similar"), dict):
            body["similar"] = compiled[
                "similar"
            ]  # L2-7: relayed only when asked, as the save relays it
        if upgrade_lock is not None:
            body["lock_changes"] = upgrade_lock["lock_changes"]
        # The audit row's verdict (Q-1840): a dry run that found errors did
        # its job, so it is not `is_error` — but it is not a clean pass. The
        # codes are the validator's rules — or, when the validator named none
        # and the server still refused, the compile stage's gate code
        # (Q-2563): never a codeless failure, never one failure counted twice
        # (a parse failure the validator already named is the same failure
        # the server calls "Parse error:").
        issue_codes = list(_error_codes(body["validation"]["errors"]) or [])
        if not issue_codes and not compiled_ok:
            compile_code = _compile_issue_code(compile_error)
            if compile_code is not None:
                issue_codes.append(compile_code)
        record_outcome(
            validation_ok=bool(body["validation"]["ok"] and compiled_ok),
            issue_codes=issue_codes or None,
        )
        universe = _dry_run_universe_block(source, ctx, strategy_id)
        if universe is not None:
            if args.get("refresh_universe"):
                # S06 §5.5.1: the flag is a save's; a dry run ignores it and says so.
                universe["note"] = " ".join(
                    part for part in (universe.get("note"), REFRESH_DRY_RUN_NOTE) if part
                )
            _add_refresh_hint(universe, body["validation"])
            body["universe"] = universe
        body.update(_plan_findings(source, ctx, strategy_id, use_context))
        # K3 (L2-72): the contracts of what failed, and the read of them (level 1 only)
        body.update(failed_dry_run_reads(body["validation"]["errors"]))
        # K6 (L2-75): what an absent declaration means (level 1 only)
        body.update(absent_declarations(source))
        # Q-9757: what a save and a backtest of this source do and spend (level 1 only)
        body.update(dry_run_note(body, strategy_id))
        saved_as = saved_as_fields(validation)
        if saved_as:
            body.update(saved_as)
            body["next"] = saved_as["saved_as"]["line"]
        from .open_in_app import app_url_for

        # No strategy ⇒ NO LINK (Q-1686). A card's primary action must go
        # somewhere specific; a dry run with no `strategy_id` has nothing
        # to open, so the envelope says so rather than inventing a target.
        # `{app_url}/strategies` reached the card as the one "Open in Keel"
        # action and landed the user on the strategy LIST, which does not
        # contain the thing they were looking at. Every consumer already
        # handles the absence: `to_envelope` drops `hero_url`/`url_line`
        # (_base.py), the card footer is guarded on `view.url`
        # (card-strategy.js), the adapter's fallback row renders its honest
        # no-link line (host-adapter.js), and the CLI prints no URL line.
        hero_url = app_url_for("strategy", strategy_id, ctx) if strategy_id else None
        # A dry run has no stored strategy to read a graph from, so the
        # graph comes from the server's own parse of this source — the
        # same derivation a save would perform. Advisory: no graph, no
        # view, and the validation block still carries the verdict.
        # A dry run is a STEP: `Preview · 5 blocks · valid`, one line
        # that opens in place (BUILD §2.3, decision #3). The whole
        # structure only when the caller says this is the thing they are
        # about to discuss.
        parse_issue = _parse_failure(body["validation"]["errors"])
        if parse_issue is not None:
            # A source that does not parse has no graph for `/parse` to
            # return (it answers 400), so the view comes from the parse
            # failure itself — the same receipt a validation error gets,
            # never the raw envelope (Q-1840).
            from ._strategy_view import build_parse_error_view

            # No link either: the stored strategy (when `strategy_id` names
            # one) is not this source, and a source that does not parse
            # cannot be saved to become one — "Open strategy in Keel" on an
            # error card opened something the user never made (ChatGPT
            # re-test, 2026-09-23).
            hero_url = None
            view = build_parse_error_view(
                parse_issue,
                name=name or _saved_name(ctx, strategy_id) or _declared_pipeline_name(source),
                source=source,
                object_id=strategy_id,
            )
        else:
            view = _dry_run_view(
                ctx,
                source,
                body["validation"],
                hero_url,
                size_override="structure" if present_choice(args) == "view" else "receipt",
                strategy_id=strategy_id,
                name=name,
                universe=body.get("universe"),
            )
        if view is not None:
            body["view"] = view
        return OutcomeResult(
            run_id=strategy_id,
            hero_url=hero_url,
            share_url=None,
            extra=body,
        )

    # 2. Real persist path. Validation issues surface in the response
    # under `validation.errors` / `validation.warnings` but don't block —
    # matches keel-api `_validate_compile_graph` policy (log + proceed).
    # The API runs its own validate + compile: a source that does not
    # compile is REFUSED with 422 `COMPILE_FAILED` and nothing is written
    # (Q-2258) — it reaches the agent as that error envelope, never a save.

    if not strategy_id and not name:
        # POST /v1/strategies requires `name` (min_length=1). Surface a
        # clean error instead of letting keel-api 422.
        raise ValidationError(
            "Creating a new strategy requires `--name`.",
            suggestion="Re-run with --name <slug>, or pass --strategy-id <id> to update an existing strategy.",
            input={"missing": "name"},
        )

    client = ctx.get_client()
    workspace_sync: dict[str, Any] | None = None
    payload: dict[str, Any] = {"source": source}
    if name:
        payload["name"] = name
    if strategy_id:
        # An update keeps the STORED pins, never the bundled registry's
        # latest: honoured by keel-api, that lock would silently move every
        # pin (or roll one back, when this snapshot lags the server). A
        # caller's `component_lock` moves the pins it names — guarded by the
        # same hash of the stored lock it was read against.
        if requested_lock is not None:
            payload["component_lock"] = requested_lock
        elif stored_lock:
            payload["component_lock"] = stored_lock
        if "component_lock" in payload and stored_lock_hash:
            payload["expected_lock_hash"] = stored_lock_hash
    elif requested_lock is not None:
        # A create sends the CALLER's pins only (Q-2270): keel-api now
        # honours `component_lock` on create (refusing a pin the source does
        # not use or that is not registered), so the bundled registry's own
        # lock — which can lag the server — must not ride as if asked for.
        # Unnamed components are pinned at the server's latest.
        payload["component_lock"] = requested_lock
    if parent_version and strategy_id:
        # Update only (Q-1862, spec 03 §2.4): keel-api requires the ref to be
        # HEAD and 409s otherwise. A create has no parent to name.
        payload["parent_version"] = parent_version
    if description is not None:
        # The thesis line, on create AND update (founder Q2, D4 spec §8):
        # a thesis that changes is recorded where the user reads it.
        payload["description"] = description
    if args.get("narrow_to_plan"):
        # The acceptance of a coin-limit refusal's or finding's remedy (spec 02 §C4.3a): the server stores the
        # narrowed version (the most traded coins the plan covers). Absent, nothing narrows.
        payload["narrow_to_plan"] = True
    refresh = bool(args.get("refresh_universe"))
    if refresh:
        # hip3-markets S06 §5.6.2: resolve the Universe again on this save. Sent
        # only when asked, so every other save is the request it always was.
        payload["refresh_universe"] = True

    previous_source: str | None = None
    previous_sequence: Any = None
    previous_created_at: Any = None
    # Lane A6's hint, asked for only at level 1; relayed only when asked (`_finish_save`).
    hint = similar_asked()
    if strategy_id:
        # What the strategy said BEFORE this save — read first, because
        # after the PATCH it is gone. Feeds the view's change block
        # (PLAN §4.2); a read that fails costs the change, nothing more.
        previous_source, previous_sequence = _head_source(client, strategy_id)
        # When the version being replaced was written — the one fact the
        # HEAD-source read does not carry, and the only source for the
        # rapid-save line. Read BEFORE the PATCH, because afterwards the
        # head IS this save.
        _, previous_created_at = _head_version_stamp(client, strategy_id)
        # Every version carries a message (Q-1752): the caller's, else one
        # derived from the change this save makes against HEAD.
        payload["message"] = commit_message_for_save(args.get("message"), previous_source, source)
        if args.get("built_from") and not variation_given(args):
            # RW-37 (L2-44, Q-9915): an edit saved from source records the versions it was built from on the
            # version it makes, as the create does (keel-api refuses a bad reference whole, nothing written).
            payload["built_from"] = [str(r) for r in args["built_from"]]
        # Update existing
        try:
            result = client.patch(f"/v1/strategies/{seg(strategy_id)}", json=payload, **hint)
        except EntitlementError as e:
            handoff = _maybe_compose_quota_handoff(e, retry_args=_retry_args(args, source))
            if handoff is not None:
                raise handoff from e
            raise
        except KeelError as e:
            _record_refused_save(e)
            # hip3-markets S06 §5.5.1 (HM-30, CS-75): a save a live deployment
            # follows that would start a builder dex is the web app's step;
            # relay the server's sentence and link as a handoff.
            from ._handoff import builder_dex_start_handoff

            start_handoff = builder_dex_start_handoff(
                e.detail,
                blocked_action="strategy_compose",
                retry_call={"tool": "keel_strategy_get", "args": {"strategy_id": strategy_id}},
                message=str(e),
            )
            if start_handoff is not None:
                raise start_handoff from e
            # The coin cap (spec 02 §C4.3): the next action is this same save with the remedy's `apply`.
            apply_narrow_recovery(e, "keel_strategy_compose", args)
            detail = e.detail or {}
            if (
                isinstance(e, ConflictError)
                and payload.get("expected_lock_hash")
                and not detail.get("code")
            ):
                # The stored lock moved since this save read it (another
                # writer upgraded a pin): keel-api's uncoded lock-hash 409.
                # Nothing was written; re-running compose re-reads the pins.
                raise ConflictError(
                    "The strategy's component pins changed since this save read them; "
                    "nothing was saved.",
                    suggestion=(
                        "Re-run keel_strategy_compose: it reads the current pins again. "
                        "Pass `component_lock` again only for the pins you mean to move."
                    ),
                ) from e
            if detail.get("code") == "COMPILE_FAILED":
                # Q-2258: keel-api refused the source for not compiling and
                # wrote nothing — the strategy is still the version it names.
                # The message carries the compiler's words; the saved
                # version's source is the base to fix from.
                head = (
                    detail.get("current_head")
                    if isinstance(detail.get("current_head"), dict)
                    else {}
                )
                seq = head.get("sequence_number")
                e.recovery_tool = "keel_strategy_get"
                e.recovery_tool_args = {"strategy_id": strategy_id, "include_source": True}
                e.suggestion = (
                    "This source does not compile, so nothing was saved"
                    + (f"; the strategy is still v{seq}" if seq is not None else "")
                    + ". Fix the error the message names and save again; "
                    "keel_strategy_get returns the saved source to base the fix on."
                )
            if detail.get("code") == "PARENT_VERSION_NOT_HEAD":
                # Spec 03 §2.4 (Q-1862): the save was based on a version that
                # is no longer HEAD. Nothing was written; the recovery is to
                # read HEAD and re-base the change on it.
                head = (
                    detail.get("current_head")
                    if isinstance(detail.get("current_head"), dict)
                    else {}
                )
                seq = head.get("sequence_number")
                stale = f"`parent_version` {parent_version} is not HEAD" + (
                    f" (HEAD is v{seq})" if seq is not None else ""
                )
                # Q-11193: keel-api says what HEAD changed since the version this save named
                # (`changed_since_expected`, computed from the two commits). When neither the source nor
                # the pins moved, the change applies to HEAD as written: the next call is this same save
                # on v{seq}, the agent's to make (never retried here, Q-2227). Anything else, or an answer
                # that does not say, is a read of HEAD's source to re-base on.
                changed = detail.get("changed_since_expected")
                unchanged = (
                    isinstance(changed, dict)
                    and changed.get("source") is False
                    and changed.get("lock") is False
                )
                if unchanged and isinstance(seq, int):
                    e.recovery_tool = "keel_strategy_compose"
                    e.recovery_tool_args = {"strategy_id": strategy_id, "parent_version": f"v{seq}"}
                    e.suggestion = (
                        f"{stale}; nothing was saved. HEAD's source and component pins are the "
                        f"ones this save was based on, so send this same save again with "
                        f'`parent_version="v{seq}"`.'
                    )
                else:
                    e.recovery_tool = "keel_strategy_get"
                    e.recovery_tool_args = {"strategy_id": strategy_id, "include_source": True}
                    if isinstance(seq, int):
                        e.recovery_tool_args["version"] = f"v{seq}"
                    e.suggestion = (
                        f"{stale}; nothing was saved. keel_strategy_get returns HEAD's source: "
                        "re-apply the change to it and save with `parent_version` set to HEAD's "
                        "version."
                        if isinstance(changed, dict) and changed.get("source")
                        else f"{stale}; nothing was saved. keel_strategy_get returns HEAD's source "
                        "to base the change on."
                    )
            raise
        except Exception as e:  # noqa: BLE001
            from ._toolsets import local_tools_registered

            # `keel_strategy_push` is local-only: named only where this
            # server registers it (spec 05 §4 item 7).
            raise KeelError(
                f"Failed to update strategy {strategy_id}: {e}",
                suggestion=(
                    (
                        "If the strategy is checked out locally, prefer the "
                        "lightweight-git flow: edit the file, then "
                        "`keel_strategy_push -m '<msg>'`. "
                        if local_tools_registered()
                        else ""
                    )
                    + "`keel_connection_check` reports whether the API itself is healthy."
                ),
            )
        sid = result.get("strategy_id") or strategy_id

        # Pull-through write-back (spec 08 R3): a server-side update to a
        # strategy checked out ON THIS MACHINE propagates into the local
        # working copy + meta in the same operation, so the checkout never
        # silently goes stale here. Hosted servers have no caller
        # filesystem — the branch is a deliberate no-op there (spec 01 R2).
        # Advisory: a workspace problem must never fail the compose (the
        # server update already succeeded).
        from keel.hosting import is_hosted

        if not is_hosted():
            try:
                from keel.workspace import write_back_after_server_update

                workspace_sync = write_back_after_server_update(
                    sid or strategy_id,
                    source=source,
                    server_source_hash=result.get("source_hash"),
                    server_sequence=result.get("current_sequence"),
                    server_name=result.get("name"),
                )
            except Exception:  # noqa: BLE001, S110 — advisory write-back; compose already succeeded
                workspace_sync = None
    else:
        payload["message"] = commit_message_for_save(args.get("message"), None, source, name=name)
        if args.get("built_from"):
            # FR1 lane P (J09): a new strategy records the versions it was built from on its first version.
            payload["built_from"] = [str(r) for r in args["built_from"]]
        try:
            result = client.post("/v1/strategies", json=payload, **hint)
        except EntitlementError as e:
            handoff = _maybe_compose_quota_handoff(e, retry_args=_retry_args(args, source))
            if handoff is not None:
                raise handoff from e
            raise
        except KeelError as e:
            _record_refused_save(e)
            apply_narrow_recovery(e, "keel_strategy_compose", args)
            raise
        except Exception as e:  # noqa: BLE001
            raise KeelError(
                f"Failed to create strategy: {e}",
                suggestion=(
                    "Re-validate the source locally first via "
                    "`keel_strategy_compose dry_run=True`. If validation "
                    "passes but create fails, run `keel_connection_check`."
                ),
            )
        sid = result.get("strategy_id") or result.get("id")

    return _finish_save(
        ctx,
        client,
        args,
        sid=sid,
        strategy_id=strategy_id,
        result=result,
        source=source,
        validation=validation,
        use_context=use_context,
        use_validation_args=use_validation_args,
        stored_lock=stored_lock,
        requested_lock=requested_lock,
        upgrade_lock=upgrade_lock,
        create_only_dropped=create_only_dropped,
        workspace_sync=workspace_sync,
        refresh=refresh,
        previous_source=previous_source,
        previous_sequence=previous_sequence,
        previous_created_at=previous_created_at,
        similar_was_asked=bool(hint),
    )


def _finish_save(
    ctx: ToolContext,
    client: Any,
    args: dict,
    *,
    sid: Any,
    strategy_id: str | None,
    result: dict[str, Any],
    source: str,
    validation: dict[str, Any],
    use_context: dict | None,
    use_validation_args: dict[str, Any],
    stored_lock: dict[str, int] | None,
    requested_lock: dict[str, int] | None,
    upgrade_lock: dict[str, Any] | None,
    create_only_dropped: list[str],
    workspace_sync: dict[str, Any] | None,
    refresh: bool,
    previous_source: str | None,
    previous_sequence: Any,
    previous_created_at: Any,
    variation: dict[str, Any] | None = None,
    similar_was_asked: bool = False,
) -> OutcomeResult:
    """The answer of a save keel-api has made: what a source save and a variation save both return.

    `result` is today's save answer (``POST``/``PATCH /v1/strategies``, or the variation route's
    ``strategy``). `variation` is the variation route's own description of the change (level 1).
    """
    if refresh:
        _assert_refreshed(result, sid)

    # The source the save STORED — after the server's bake (keel-api bakes
    # `resolved` into every Universe on create/update, Q-1504). Read once
    # and used for everything that describes the saved version: the
    # validation verdict, the universe block, the change block and the
    # Code tab. Before Q-1747 all four read the SUBMITTED source, so every
    # criteria-universe save reported UNRESOLVED_UNIVERSE ("save the
    # strategy to resolve it" — on the save that just resolved it) and a
    # buffer-only edit showed `Universe · resolved [..] → —`.
    from .strategy_get import read_source

    stored_source = read_source(client, sid) if sid else None
    if stored_source and stored_source != source:
        validation = _try_local_validate(
            stored_source,
            base_lock=result.get("component_lock") or stored_lock,
            **use_validation_args,
        )
    saved_source = stored_source or source

    # Surface validation feedback in the response even on successful
    # persist — matches the web app editor pattern where warnings stay
    # visible after save so the agent (and user) can act on them.
    body = {
        "strategy_id": sid,
        "version": result.get("current_sequence") or result.get("version"),
        "validation": {
            "ok": validation["ok"] and not validation["errors"],
            "errors": validation["errors"],
            "warnings": validation["warnings"],
            **({"info": validation.get("info", [])} if use_context is not None else {}),
            **({"units": validation["units"]} if validation.get("units") else {}),
        },
    }
    # What the coin cap kept on a narrowed save, said once (spec 02 §C4.3a).
    body.update(narrowed_fields(result))
    if requested_lock is not None and isinstance(result.get("component_lock"), dict):
        # What was applied, as keel-api stored it: the caller's pins, and
        # every other component the source uses at its stored version.
        body["component_lock"] = result["component_lock"]
    if upgrade_lock is not None:
        # The pins the recognised upgrade moved (keel-api stored them above).
        body["lock_changes"] = upgrade_lock["lock_changes"]
    if create_only_dropped:
        body["note"] = (
            f"{' and '.join('`' + k + '`' for k in create_only_dropped)} not applied: a "
            "strategy's name and thesis are set when it is created; edit them on its "
            "page in the Keel app (`keel_app_link` returns the link)."
        )
    if workspace_sync is not None:
        body["workspace_sync"] = workspace_sync
    if variation is not None:
        # The change in the strategy's own terms, and what became of each setting (level 1, T9).
        body["variation"] = variation
    if similar_was_asked and isinstance(result.get("similar"), dict):
        # Lane A6's hint, served only because this save asked for it (`similar_asked`): context, never a link.
        body["similar"] = result["similar"]
    # keel-api's verdict on this save (Q-2102): it matched HEAD, so no new
    # version exists. Read, never re-derived; absent on every other save.
    unchanged = bool(strategy_id) and result.get("unchanged") is True
    if unchanged:
        body["unchanged"] = True
    # The commit this save minted goes to the audit row ONLY (Q-1617): it
    # is the one linkage id the envelope does not carry, and it must not
    # start to — the result the agent reads is unchanged.
    record_outcome(
        commit_id=result.get("head_commit_id"),
        validation_ok=bool(body["validation"]["ok"]),
        issue_codes=_error_codes(body["validation"]["errors"]),
    )
    # What will trade, read from the STORED source (the save bakes
    # `resolved` for every mode — Q-1504), so the agent sees the list the
    # backtest will run before it submits one.
    universe = (
        _universe_block(stored_source, as_stored=True)
        if stored_source
        else _universe_block(source, as_stored=False)
    )
    # What the save's resolution kept and dropped, and why (Q-2283, spec 03
    # U4) — keel-api's own sentence, in the same response as the write.
    resolution = result.get("universe_resolution") if isinstance(result, dict) else None
    if universe is not None and isinstance(resolution, dict) and resolution.get("note"):
        universe["note"] = resolution["note"]
        universe["dropped"] = [
            d.get("symbol") for d in resolution.get("dropped") or [] if isinstance(d, dict)
        ]
        _add_bare_name_suggestions(universe, ctx)
    if universe is not None and isinstance(resolution, dict):
        # universe-picks design §4.5: the save's label and per-pick counts,
        # when keel-api reports them with the write; `kept_ranking` (G8) says
        # the save added named markets to a ranked list without re-ranking it,
        # and its note is relayed as written.
        for key in ("label", "running_text", "pick_counts", "total", "kept_ranking"):
            if resolution.get(key) is not None:
                universe[key] = resolution[key]
    if universe is not None and refresh and isinstance(resolution, dict):
        # S06 §5.5.1: a refreshed save says so, then the server's note if any.
        universe["note"] = _refreshed_note(resolution)
    if universe is not None:
        _add_refresh_hint(universe, body["validation"])
        body["universe"] = universe

    from ._strategy_view import resize_view
    from .open_in_app import app_url_for
    from .strategy_get import view_for_strategy

    # Same rule on the persist path (Q-1686): a save the API answered with
    # neither `strategy_id` nor `id` has no target either, and the `view`
    # below is already guarded on `sid` for exactly that reason.
    hero_url = app_url_for("strategy", sid, ctx) if sid else None

    # The moment the user has just made something is the moment an id
    # and a link say nothing (Q-1619): read the stored strategy back and
    # carry the view — with the change, when this save had a before.
    screen = _is_screen(saved_source)
    if sid:
        view = view_for_strategy(
            client,
            sid,
            ctx,
            # Stored against stored: the before is HEAD as stored, so the
            # after must be too, or the bake itself reads as an edit.
            diff=_persisted_change(previous_source, saved_source),
            from_version=previous_sequence,
            # Already in hand (read once above): the Code tab shows what the
            # save stored, bake included.
            source=saved_source,
            # The verdict on that stored source (Q-7602): keel-api's read
            # carries none, so without it the header said "valid" beside
            # this response's own validation errors.
            validation=body["validation"],
        )
        if view is not None and screen:
            # What the screen produces, in its units (Q-3637): the card and
            # the text block name each output instead of a backtest line.
            from ._strategy_view import with_outputs
            from .strategy_get import screen_units

            view = with_outputs(view, screen_units(client, sid, body["validation"].get("units")))
        if view is not None:
            # `present="receipt"` is the caller saying this save is an
            # intermediate step. `present="view"` (and the default) leave
            # the size to the EVENT — `choose_size` already answers
            # "structure" for a create and the change for a save, which is
            # exactly what §2.4 asks for.
            if present_choice(args) == "receipt":
                view = resize_view(view, "receipt")
            body["view"] = view

    # The one conditional `next` line (§2.7). A burst of saves is the
    # more urgent thing to say; "no backtest yet" is the next step.
    # An unchanged save wrote no version, so there is no rapid save to report.
    # A screen is run, never backtested (Q-3637), and a screen with no run
    # has nothing to view, so its run line outranks the rapid-save line.
    if screen:
        next_line = _screen_not_run_next(client, sid, body["version"], unchanged=unchanged)
    else:
        next_line = (
            None
            if unchanged
            else _rapid_save_next(previous_sequence, previous_created_at, body["version"])
        )
        if next_line is None:
            next_line = _no_backtest_next(client, sid)
    saved_as = saved_as_fields(validation)
    if saved_as:
        # Saved as a screen though some roles were declared (Q-9653): the caller meant a signal, so the
        # call that makes it one outranks "run the screen".
        body.update(saved_as)
        next_line = saved_as["saved_as"]["line"]
    if next_line:
        body["next"] = next_line
    if args.get("built_from") and not variation_given(args):
        if unchanged:
            # The source matched the saved version: no version was made, so nothing recorded them (said, not dropped)
            body["built_from_note"] = BUILT_FROM_NOT_RECORDED
        else:
            # The create (FR1 lane P, J09) or the update (RW-37, Q-9915) recorded them on the version this save made
            body["built_from"] = [str(r) for r in args["built_from"]]
    if screen and sid and not saved_as and next_line:
        # L2-6 (T14): a saved screen or signal is read by running it, never by a backtest (W07 Opus built one); the
        # sentence above becomes a field (level 1 only; ``answer_next_call`` is None while it is off)
        from ._handoff import answer_next_call

        nxt = answer_next_call(
            "keel_screener_run",
            {"strategy_id": sid},
            "Runs the screen this save made, so its values can be read now.",
        )
        if nxt is not None:
            body["next_call"] = nxt
    if sid and not screen:
        settings = _saved_settings(client, sid, body.get("version"))
        if settings is not None:
            body["settings"] = settings

    return OutcomeResult(
        run_id=sid,
        hero_url=hero_url,
        share_url=None,
        extra=body,
    )


def _saved_settings(client: Any, strategy_id: str, version: Any) -> dict[str, Any] | None:
    """L2-90 (A-19; lane C3's helper, the DSL lane's call, applied by the round L2 integrator): the version this save
    made carries its settings, each address with its value and what it is (``_settings_view.settings_block``), so
    the next save of settings or a variation run needs no read of the whole strategy (W17). One read, level 1 on and
    Research served (the address list is a Research read); a screen has none (a study reads one of its outputs). A
    failed read leaves the save's answer as it was."""
    from ._toolsets import level1_on, research_served

    if not level1_on() or not research_served():
        return None
    from ._settings_view import settings_block
    from .strategy_get import study_ref

    subject = study_ref(strategy_id, version)
    return settings_block(client, subject) if subject is not None else None


#: The tool's input schema — the shared one; the listed profile serves
#: `LISTED_INPUT_SCHEMA` (R-8: one helper, `_base.listed_schema`).
INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "source": {
            "type": "string",
            "description": (
                "The strategy or screen as Keel DSL text: declarations plus one Pipeline of "
                "named components and their parameters, as in the example above. Keel "
                "validates it and saves it to the user's Keel account; nothing runs on the "
                "user's machine. Exactly one of `source` or `source_file` required."
            ),
        },
        "source_file": {
            "type": "string",
            "description": "Path to a .py DSL file. Exactly one of `source` or `source_file` required.",
        },
        "strategy_id": {
            "type": "string",
            "description": (
                "If set, the save adds the next version to this strategy; otherwise a new "
                "strategy is created."
            ),
        },
        "name": {
            "type": "string",
            "minLength": 1,
            "maxLength": 255,
            "description": (
                "The strategy's name: required for a new strategy; on an existing one "
                f"(`strategy_id` set) it sets the name. {STRATEGY_NAME_FACT}"
            ),
        },
        "present": present_param_schema(PRESENT_DEFAULT),
        "dry_run": {
            "type": "boolean",
            "default": False,
            "description": "Only validate + compile, do not persist.",
        },
        "narrow_to_plan": NARROW_PARAM,
        "refresh_universe": REFRESH_UNIVERSE_PARAM,
        "parent_version": {
            "type": "string",
            "minLength": 1,
            "maxLength": 200,
            "description": "Optional commit/version ref this update is based on.",
        },
        "component_lock": {
            "type": "object",
            "additionalProperties": {"type": "integer"},
            "description": (
                "Optional component versions to save at, e.g. "
                '{"RollingUniverseMask": 2}; on an update, components it does not name keep '
                "their saved version; on a create, they start at the latest version, and a "
                "pin for a component the source does not use is refused. The result's "
                "`component_lock` is the lock that was saved."
            ),
        },
        "description": {
            "type": "string",
            "maxLength": 2000,
            "description": (
                "The strategy's thesis in the user's own words — one or two "
                "sentences on what this strategy is for, which market, and the "
                "edge it expects (not a transcript of the conversation). "
                "Shown on the strategy page in the Keel app, where the user can "
                "edit it. Pass it on create, and again whenever the thesis changes."
            ),
        },
        "message": {
            "type": "string",
            "maxLength": 200,
            "description": (
                "One line naming what this version changes (e.g. `rebalance "
                "buffer 10% → 20%`) — its label in the version history. "
                "Omitted: derived from the change."
            ),
        },
        # Level 1 (T9): a save of settings on a named version, with no source resent. Any one of these
        # makes the call one; it needs `strategy_id` and takes no `source`.
        "settings": {
            "type": "object",
            "description": (
                "Settings to save on top of `base`, by address → value, with no `source` resent: "
                '{"step[2].period": 30, "universe.top_n": 20, "globals.target_timeframe": "4h"}. '
                "Needs `strategy_id`. The result's `variation` describes the change and says, for "
                "each setting, whether it was carried, changed, moved, ambiguous or missing."
            ),
            "x-level1": "variations",
        },
        "settings_from": {
            # Round 3b item 16 (RW-47): one reference or a list of them. The MCP servers took a list only, so one
            # reference sent as a string was refused ("Input should be a valid list") while the CLI took a string.
            "type": ["array", "string"],
            "items": {"type": "string"},
            "description": (
                "A study's cell, stop or weights by reference, read as settings, one or a list: "
                "`stu_…@1/out:<step>/cell:{lookback=12}`, `stu_…@1/out:<step>.weights/row:<mix>`."
            ),
            "x-level1": "variations",
        },
        "base": {
            # 3D-26 (b1 mcp-14-01, a2 h-67): a number or a string, as `version` on a run takes. FastMCP validates
            # against the signature synthesised from this type, so `"string"` alone refused `base=2` ("Input should
            # be a valid string"); `_variation_payload` sends it as its decimal string. The description is unchanged.
            "type": ["integer", "string"],
            "description": (
                "The version the settings apply to: a sequence number, `v3`, `HEAD~1`, a tag or a "
                "commit id. Omitted: HEAD. The new version is saved on HEAD's line."
            ),
            "x-level1": "variations",
        },
        "addresses_from": {
            "type": "string",
            "description": (
                "The version whose addresses `settings` were copied from, when it is not `base`; "
                "each setting is carried onto `base`."
            ),
            "x-level1": "variations",
        },
        "built_from": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "References of the versions this one was built from (`str_…@3`), recorded as its "
                "sources after `base`."
            ),
            "x-level1": "variations",
        },
    },
    "required": [],
}

#: The listed twin: the declared omissions of `_base.LISTED_SCHEMA_OMISSIONS`.
LISTED_INPUT_SCHEMA: dict[str, Any] = listed_schema(
    "keel_strategy_compose",
    INPUT_SCHEMA,
    descriptions={
        # Required on this server (Q-2268): the listed schema omits
        # `source_file`, the only alternative, so `source` is in the listed
        # `required` list (`_base.LISTED_REQUIRED_ADDITIONS`, the one declared
        # exception to R-8's shared `required`).
        "source": (
            "The strategy as Keel DSL text: declarations plus one Pipeline of named "
            "components and their parameters, as in the example above. Keel validates "
            "it and saves it to the user's Keel account; nothing runs on the user's "
            "machine."
        ),
        # Create-only on this surface (Q-2265): a save of an existing strategy
        # appends a version and changes nothing else about it.
        "name": (
            "The new strategy's name, required when creating one (no `strategy_id`). "
            "Used only on create: an existing strategy is renamed in the Keel app. "
            f"{STRATEGY_NAME_FACT}"
        ),
        "description": (
            "The new strategy's thesis in the user's own words — one or two sentences "
            "on what it is for, which market, and the edge it expects (not a transcript "
            "of the conversation). Used only on create; the user edits it on the "
            "strategy page in the Keel app."
        ),
    },
)


#: The description every profile shares (the listed base serves exactly this).
_DESCRIPTION_BASE = (
    "Saves a strategy from Keel DSL source, new or as its next version "
    "(`strategy_id`); components come from `keel_components_search` and "
    "`keel_components_get_many`. `dry_run=true` validates and compiles without "
    "saving. Each save of the source adds a new version to the strategy's history "
    "and makes it the latest; nothing is deleted, and its earlier versions and "
    "their backtests stay in its history.\n"
    "\n"
    "Declarations, then one Pipeline:\n"
    "Globals(target_timeframe='1d')\n"
    "Universe(mode='top_volume', top_n=30, market='perp')\n"
    "Execution(rebalance='buffered', buffer_threshold=0.2, buffer_mode='relative', rebalance_method='to_edge')\n"
    "Pipeline([\n"
    "    PriceDataLoader(),\n"
    "    ROC(period=20),\n"
    "    ForecastScaler(avg_abs_target=10.0),\n"
    "    ForecastCapper(limit=20.0),\n"
    "    ForecastWeightNormalizer(target_leverage=1.0),\n"
    "], name='my_strategy')\n"
    "A forecast's sign is its "
    "direction (positive long, negative short); polarity is trend-following by "
    "default, and a mean-reversion signal is the inverted one. A `1d` bar closes "
    "at 00:00 UTC; `bar_offset` moves that close, and with it every result.\n"
    "\n"
    "Unsupported Universe symbols are dropped and named in `universe.note`."
)

#: The description's last sentence as every profile publishes it today
#: (`_DESCRIPTION_BASE` ends with it), and its replacement in the caller's live
#: claims text (hip3-markets S06 §5.5.1, S00 §3.8; universe-picks design §4.5).
#: The head sentence states only what is true for a caller without xyz: it no
#: longer promised HIP-3 support "coming soon" after xyz went live (audit P2,
#: QD-112), so the live sentence is now LIVE_DELTA characters LONGER than it;
#: the live totals are unchanged by that cut. The listed surface's size ceilings
#: (test_xyz_compose_copy) leave NO room over HEAD's total (the screens+research
#: surface sits at its 15,000 ceiling), so the picks clause is paid for by a shorter
#: dropped-names clause and `keel_help universe_selection` carries the grammar. The
#: example above stays crypto (HM-3).
_HEAD_LAST_SENTENCE = "Unsupported Universe symbols are dropped and named in `universe.note`."
_LIVE_LAST_SENTENCE = (
    "Dropped: `universe.note`. `asset_classes` (top_volume): crypto (default), "
    "stocks, indices, commodities, fx; `picks`: a count per class."
)
#: Main's live sentence, served while ``KEEL_UNIVERSE_PICKS`` is off (the prod
#: state), so no caller is offered `picks` where the API refuses it.
_LIVE_LAST_SENTENCE_HEAD = (
    "Dropped symbols are named in `universe.note`. `asset_classes` (top_volume): crypto "
    "(default), stocks, indices, commodities, fx."
)


def _picks_on() -> bool:
    from pipeline_engine.universe_picks_switch import universe_picks_enabled

    return universe_picks_enabled()


#: What the `source` parameter's text gains in the live claims text (S06
#: §5.5.1, S06-AC20's text clause): S07a's `what_works_listed` claim, then the
#: prefix and keep-the-classes sentences.
_LIVE_SOURCE_TAIL = (
    " {what_works_listed} Name a single market outside crypto with its prefix (`xyz:NVDA`). "
    "A top_volume universe with no `asset_classes` is crypto: keep `asset_classes` in the "
    "source when you edit a universe that has them."
)


def live_description(text: str, live_claims: Mapping[str, str]) -> str:
    """``text`` (a published description) in the caller's live claims text:
    HEAD's last sentence replaced. It must occur exactly once, so a moved
    sentence raises rather than publishing HEAD's text to a live caller."""
    count = text.count(_HEAD_LAST_SENTENCE)
    if count != 1:
        raise ValueError(
            f"keel_strategy_compose: the description's last sentence occurs {count} times"
        )
    return text.replace(
        _HEAD_LAST_SENTENCE, _LIVE_LAST_SENTENCE if _picks_on() else _LIVE_LAST_SENTENCE_HEAD
    )


def live_input_schema(schema: dict[str, Any], live_claims: Mapping[str, str]) -> dict[str, Any]:
    """``schema`` (a published input schema) in the caller's live claims text:
    the `source` parameter's text gains :data:`_LIVE_SOURCE_TAIL` with S07a's
    claim rendered. A copy; the shared schema is never mutated."""
    from pipeline_engine.reference.system.assemble import render_claims

    props = schema.get("properties") or {}
    source = props.get("source")
    if not isinstance(source, dict) or not isinstance(source.get("description"), str):
        raise ValueError("keel_strategy_compose: the schema has no `source` text to extend")
    tail = render_claims(
        _LIVE_SOURCE_TAIL, live_claims, source="strategy_compose._LIVE_SOURCE_TAIL"
    )
    live_source = {**source, "description": source["description"] + tail}
    return {**schema, "properties": {**props, "source": live_source}}


#: The one paragraph that teaches a screen (screeners L13 §2a.1): the full
#: profile always carries it; the listed profile only with the screens flag on.
SCREEN_PARAGRAPH = (
    "A screen is the same file with `Outputs(slots=[...])` in place of `Execution(...)`: "
    'one to three outputs, each written by `Store("name")`, and no weights. Its result '
    "states each output's unit. A saved screen has no values until `keel_screener_run` "
    "runs it; its view (sort, top-N) is `keel_screener_view_set`."
)

#: The listed schema while the screens flag is on: the `source` copy names a screen.
LISTED_SCREENS_INPUT_SCHEMA: dict[str, Any] = listed_schema(
    "keel_strategy_compose",
    INPUT_SCHEMA,
    descriptions={
        "source": (
            "The strategy or screen as Keel DSL text: declarations plus one Pipeline of "
            "named components and their parameters, as in the example above. Keel "
            "validates it and saves it to the user's Keel account; nothing runs on the "
            "user's machine."
        ),
        "name": LISTED_INPUT_SCHEMA["properties"]["name"]["description"],
        "description": LISTED_INPUT_SCHEMA["properties"]["description"]["description"],
    },
)

#: Level 1, the hosted connector (QD-85): this tool's reviewed listed copy differs by host, so its new copy
#: is edits to the copy each host is served (`_base.listed_level1_text`), instructions to the model taken out
#: and no fact cut; served only to a caller whose block says `hosted_definitions: "new"`. The last sentence
#: stays word for word: `live_description` replaces it for a caller with live claims and refuses a moved one.
_LISTED_LEVEL1_EDITS = (
    (
        (
            "Saves a strategy from Keel DSL source, new or as its next version "
            "(`strategy_id`); components come from `keel_components_search` and "
            "`keel_components_get_many`."
        ),
        # agent-surface-quality (spec 01 §3, lane K1): one sentence says when it applies. It names no other tool
        # and no handling of the answer (the 2026-09-23 flag was on this description, Q-1804).
        (
            "Builds or changes a strategy from Keel DSL source, saved new or as its next version "
            "(`strategy_id`); components: `keel_components_search`, `keel_components_get_many`. Use this when "
            "the person describes a trading idea to build or asks for a change to a strategy they have: a change "
            "saves as its next version."
        ),
    ),
    # Q-11050: the same facts in fewer words (room for keel_backtest_cancel and keel_shares_list on hosted).
    (
        "Each save of the source adds a new version to the strategy's history and makes it the latest; nothing "
        "is deleted, and its earlier versions and their backtests stay in its history.",
        "Each save adds the latest version; nothing is deleted, and earlier versions and their backtests stay in "
        "its history.",
    ),
)


#: RW-44 (round 3b item 24): where a version's settings are listed with their addresses.
ADDRESSES_SENTENCE = (
    "A version's settings and their addresses, the names `settings` takes, are listed by `keel_research_get` with "
    "`subject` set to the version's `study_ref` from `keel_strategy_get`."
)


STRATEGY_COMPOSE = register(
    OutcomeTool(
        name="keel_strategy_compose",
        listed_level1_description=_LISTED_LEVEL1_EDITS,
        # Level 1, the CLI and the local server only (RW-44, round 3b item 24): where the addresses `settings` takes
        # are read. Never the hosted copy (QD-85: no hosted description text is added).
        # The hosted text's edits apply here too (ASQ-18: one text per consumer), then the two local paragraphs.
        level1_description=with_edits(
            _DESCRIPTION_BASE
            + "\n\n"
            + SCREEN_PARAGRAPH
            + "\n\n"
            + "A same-machine local checkout is written back (`workspace_sync`) unless it "
            "has local edits; server HEAD is the source of truth." + "\n\n" + ADDRESSES_SENTENCE,
            _LISTED_LEVEL1_EDITS,
        ),
        required_action="strategy.create",
        rate_tier="mutation",
        cli_path=("strategy", "compose"),
        toolset="backtest",
        # grounded-in: system/chat/tool_usage.md:21-25 (compose only AFTER the
        # two-step discovery); system/reasoning_principles.md:3 +
        # system/tool_usage.md:1-3 ("Pipeline Completeness" — must reach
        # WeightSeries; never persist/backtest incomplete);
        # system/chat/collaboration.md §4/§6 (iterate don't rewrite; never
        # backtest incomplete); context-architecture-design §1.1(2) +
        # strategy-creation skill + system/trading_domain.md:5,22-28 +
        # system/universe_selection.md (DEFAULTS).
        description=(
            _DESCRIPTION_BASE
            + "\n\n"
            + SCREEN_PARAGRAPH
            + "\n\n"
            + "A same-machine local checkout is written back (`workspace_sync`) unless it "
            "has local edits; server HEAD is the source of truth."
        ),
        # Listed-profile copy (agent-surface-cleanup spec 01 §2.5, R-4): the
        # SAME text minus the one surface fact a hosted caller cannot act on
        # — there is no local checkout to write back to. Register is never a
        # reason for an override. The forecast-sizer, FixedWeightSizer and
        # branch-sizing sentences left when their validator rules were armed
        # (G-B; NORMALIZER_BEFORE_CONCAT at WARNING, Q-1869).
        listed_description=_DESCRIPTION_BASE,
        # The listed screens flag's copy (screeners L13): the base plus the one
        # paragraph that teaches a screen; with the flag off the listed profile
        # publishes `listed_description`, the base's bytes.
        listed_screens_description=_DESCRIPTION_BASE + "\n\n" + SCREEN_PARAGRAPH,
        listed_screens_title="Save Strategy or Screen",
        listed_screens_input_schema=LISTED_SCREENS_INPUT_SCHEMA,
        input_schema=INPUT_SCHEMA,
        listed_input_schema=LISTED_INPUT_SCHEMA,
        annotations={
            "title": "Save Strategy",
            "readOnlyHint": False,
            "destructiveHint": False,
            # Without `strategy_id` every call creates a NEW strategy, and
            # every save is a new version (Q-1748) — not idempotent.
            "idempotentHint": False,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
