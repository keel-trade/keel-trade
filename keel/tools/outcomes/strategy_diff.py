"""`keel_strategy_diff` — diff two strategy sources or two remote versions.

Replaces: `strategy_diff` (local) + `strategy_version_diff` (remote).

Two modes:
    - File-pair: `ref_a` + `ref_b` are file paths (local DSL files).
    - Version-pair: `strategy_id` set; `ref_a` + `ref_b` are commit/tag refs.

Do NOT use to fetch the source — call `keel_strategy_get` first if needed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

from keel.api_path import seg
from keel.errors import KeelError

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext
from .open_in_app import app_url_for


def _summarize_changes(
    *,
    added: list,
    removed: list,
    modified: list,
    reordered: list,
    version_bumps: dict,
) -> str | None:
    """Build a one-line summary from the structural diff arrays.

    The server's diff response has rich detail but no narrative text. An
    agent or user reading the envelope shouldn't have to scan five arrays
    to learn "ROC's period went from 20 to 42" — synthesize a line that
    quotes the most informative bits.
    """
    parts: list[str] = []
    if added:
        names = ", ".join(_step_name(s) for s in added[:3])
        more = f" (+{len(added) - 3} more)" if len(added) > 3 else ""
        parts.append(f"added {len(added)}: {names}{more}")
    if removed:
        names = ", ".join(_step_name(s) for s in removed[:3])
        more = f" (+{len(removed) - 3} more)" if len(removed) > 3 else ""
        parts.append(f"removed {len(removed)}: {names}{more}")
    if modified:
        # Quote the first param-change for each modified step so the user
        # sees the actual delta inline (e.g. "ROC.period 20→42").
        bits: list[str] = []
        for step in modified[:3]:
            name = _step_name(step)
            param_changes = step.get("param_changes") if isinstance(step, dict) else None
            if isinstance(param_changes, dict) and param_changes:
                pname, change = next(iter(param_changes.items()))
                if isinstance(change, (list, tuple)) and len(change) == 2:
                    bits.append(f"{name}.{pname} {change[0]}→{change[1]}")
                    continue
            bits.append(name)
        more = f" (+{len(modified) - 3} more)" if len(modified) > 3 else ""
        parts.append(f"modified {len(modified)}: {', '.join(bits)}{more}")
    if reordered:
        parts.append(f"reordered {len(reordered)}")
    if version_bumps:
        parts.append(f"component versions bumped: {len(version_bumps)}")
    if not parts:
        return "Identical — no structural changes between the two versions."
    return "; ".join(parts) + "."


def diff_sources(source_a: str, source_b: str) -> dict[str, Any]:
    """The structural diff between two DSL sources, in envelope keys.

    The ONE source-pair diff in the SDK. `keel_strategy_diff`'s file
    mode is this function, and `keel_strategy_compose` calls it to learn
    what an update changed — neither re-implements the translation from
    `pipeline_engine.dsl.differ`'s shape to the envelope's
    `added/removed/changed/reordered/summary_text` keys.

    Raises whatever the local differ raises; callers that treat a diff
    as advisory catch it.
    """
    from keel.tools.local import strategy_diff as local_diff

    result = local_diff(source_a=source_a, source_b=source_b)
    added = result.get("added", []) or []
    removed = result.get("removed", []) or []
    modified = result.get("changed", []) or result.get("modified", []) or []
    reordered = result.get("reordered", []) or []
    version_bumps = result.get("component_version_changes", {}) or {}
    return {
        "added": added,
        "removed": removed,
        "changed": modified,
        "reordered": reordered,
        "component_version_changes": version_bumps,
        "summary_text": (
            result.get("summary_text")
            or result.get("summary")
            or _summarize_changes(
                added=added,
                removed=removed,
                modified=modified,
                reordered=reordered,
                version_bumps=version_bumps,
            )
        ),
        "error": result.get("error"),
    }


def _step_name(step) -> str:
    if isinstance(step, dict):
        return str(step.get("step_name") or step.get("name") or step.get("component") or "?")
    return str(step)


def _read_path_or_source(value: str) -> str:
    from keel.hosting import is_hosted

    if not is_hosted():
        # Local file paths are a LOCAL-mode convenience only. A hosted
        # server has no caller filesystem — reading pod paths here would
        # be both wrong and an information-disclosure hole.
        p = Path(value)
        if p.exists() and p.is_file():
            return p.read_text(encoding="utf-8")
    # Treat as already-DSL string only if multi-line; else error out
    if "\n" in value:
        return value
    if is_hosted():
        raise KeelError(
            f"Diff ref is not multi-line DSL: {value!r}. File paths are not "
            "available on the hosted server.",
            error_code="not_found",
            exit_code=3,
            suggestion=(
                "On the hosted server each ref must be either multi-line DSL "
                "text, or (with `strategy_id=...`) a server version ref "
                "(sequence number, commit_id, or tag — find via "
                "`keel_strategy_history`)."
            ),
        )
    raise KeelError(
        f"Diff input not found and not multi-line DSL: {value!r}",
        error_code="not_found",
        exit_code=3,
        suggestion=(
            "Each ref must be either: (a) a path to a .py file, or "
            "(b) multi-line DSL text. For comparing two SERVER versions, "
            "pass `strategy_id=...` AND set each ref to a sequence number, "
            "commit_id, or tag (e.g. `ref_a=3 ref_b=7`)."
        ),
    )


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    ref_a: str = (args.get("ref_a") or "").strip()
    ref_b: str = (args.get("ref_b") or "").strip()
    strategy_id: str | None = args.get("strategy_id")
    if not ref_a or not ref_b:
        raise KeelError(
            "Both `ref_a` and `ref_b` are required.",
            error_code="missing_refs",
            exit_code=2,
            suggestion=(
                "Two modes: (a) file-pair → both refs are .py paths or DSL "
                "strings; (b) version-pair → also pass `strategy_id` and set "
                "both refs to sequence numbers / commit_ids / tags "
                "(find via `keel_strategy_history`)."
            ),
        )

    level1_sent = [name for name in LEVEL1_INPUTS if args.get(name) is not None]
    if level1_sent and not config_diff_wanted(ref_a, ref_b, strategy_id, args):
        names = ", ".join(f"`{n}`" for n in level1_sent)
        raise KeelError(
            f"{names} compare saved configs: pass `strategy_id` with two versions, or two references "
            "(`str_…@3`). A file or DSL text has no addresses to set.",
            error_code="usage_error",
            exit_code=2,
            suggestion="Save the source first (keel_strategy_compose), then compare its versions.",
        )
    if config_diff_wanted(ref_a, ref_b, strategy_id, args):
        # Level 1 (T9, Q-9637): any two configs on keel-api's corrected diff, which looks inside branches,
        # nested pipelines, factories and shared values. The old route below stays for an older service.
        return _config_diff(args, ctx, ref_a, ref_b, strategy_id)

    if strategy_id:
        # Remote version-diff
        client = ctx.get_client()
        try:
            result = client.post(
                f"/v1/strategies/{seg(strategy_id)}/versions/diff",
                json={"ref_a": ref_a, "ref_b": ref_b},
            )
        except KeelError:
            raise
        except Exception as e:  # noqa: BLE001
            raise KeelError(
                f"Failed to compute version diff: {e}",
                suggestion=(
                    "Verify both refs exist via `keel_strategy_history "
                    f"{strategy_id}`. Common cause: one ref is a stale "
                    "sequence_number from before a restore reset HEAD."
                ),
            )

        # The keel-api wraps the structural diff under a `changes` dict
        # with keys `added_steps`, `removed_steps`, `modified_steps`,
        # `reordered_steps`, `unchanged_steps`, `component_version_changes`.
        # Hoist the meaningful arrays + synthesize a summary so callers
        # don't need a translation table or empty fallbacks.
        changes = result.get("changes") if isinstance(result, dict) else {}
        changes = changes if isinstance(changes, dict) else {}
        added = changes.get("added_steps", [])
        removed = changes.get("removed_steps", [])
        modified = changes.get("modified_steps", [])
        reordered = changes.get("reordered_steps", [])
        version_bumps = changes.get("component_version_changes", {}) or {}

        extra: dict[str, Any] = {
            "mode": "version",
            "strategy_id": strategy_id,
            "ref_a": ref_a,
            "ref_b": ref_b,
            "added": added,
            "removed": removed,
            "changed": modified,
            "reordered": reordered,
            "component_version_changes": version_bumps,
            "summary_text": _summarize_changes(
                added=added,
                removed=removed,
                modified=modified,
                reordered=reordered,
                version_bumps=version_bumps,
            ),
        }
        # The declaration half (Q-1898): the server's diff compares steps only,
        # so a Globals/Universe/Execution edit read "Identical". Both versions'
        # sources are read once and diffed with the same `_declarations` the
        # compose change view uses.
        payload_a = _version_payload(client, strategy_id, ref_a)
        source_a = _payload_source(payload_a)
        # `ref_b` is the side the view draws, so it also brings its own
        # verdict (Q-7610): absent, the view reads "valid" for any source.
        payload_b = _version_payload(client, strategy_id, ref_b, include="validation")
        source_b = _payload_source(payload_b)
        if source_a and source_b:
            _add_declarations(extra, source_a, source_b)
        if not source_b:
            # The diff above stands (keel-api resolved both refs); only the
            # drawing of `ref_b` is missing, and the result says so rather
            # than going quiet (Q-7657).
            extra["source_error"] = (
                f"Version {ref_b!r} was not read, so the change is not drawn; "
                "the step diff above is complete."
            )
        # `?compare=a..b` was never read by any page; `version` is a param the
        # editor genuinely honours, so the link opens the side it diffed TO.
        hero_url = app_url_for("strategy", strategy_id, ctx, query={"version": ref_b})
        view = _version_view(
            source_b,
            extra,
            hero_url,
            name=_strategy_name(client, strategy_id),
            validation=payload_b.get("validation") if payload_b else None,
            from_version=_payload_sequence(payload_a),
            to_version=_payload_sequence(payload_b),
        )
        if view is not None:
            extra["view"] = view
        return OutcomeResult(
            run_id=strategy_id,
            hero_url=hero_url,
            share_url=None,
            extra=extra,
        )

    # Local file-pair mode
    source_a = _read_path_or_source(ref_a)
    source_b = _read_path_or_source(ref_b)
    try:
        # Local diff has its own shape (top-level lists); `diff_sources`
        # translates it to the same envelope keys the version-diff
        # branch produces, so callers get one shape regardless of mode.
        result = diff_sources(source_a, source_b)
    except ImportError as e:
        raise KeelError(
            f"Local diff unavailable: {e}",
            suggestion=(
                "The local diff helper failed to import — likely a missing "
                "dependency in the SDK install. Pass `strategy_id=...` to "
                "use the server-side diff instead, or run `keel_connection_check`."
            ),
        )
    except Exception as e:  # noqa: BLE001
        raise KeelError(
            f"Diff failed: {e}",
            suggestion=(
                "Both sources must be valid Keel DSL — run "
                "`keel_strategy_compose dry_run=True` on each first to surface "
                "the syntax error. For comparing server versions instead, "
                "pass `strategy_id` so refs become sequence numbers."
            ),
        )

    extra = {"mode": "file", "ref_a": ref_a, "ref_b": ref_b}
    extra.update({k: v for k, v in result.items() if k != "error"})
    _add_declarations(extra, source_a, source_b)
    result = {**result, **{k: extra[k] for k in ("declarations", "summary_text") if k in extra}}

    # The change, drawn (PLAN §4.2). The "after" source is the subject:
    # a diff answers "did it change the way I meant", which is a
    # question about what the strategy IS now.
    view = _diff_view(source_b, result)
    if view is not None:
        extra["view"] = view

    return OutcomeResult(
        run_id=None,
        hero_url=None,
        share_url=None,
        extra=extra,
    )


# ── Level 1: what differs between any two configs (T9, X6; handoffs/A4.md §4) ──────────────────────────────

#: A reference to a saved strategy, as lane A3 writes one (`str_…`, `str_…@3`, `str_…@3{…}`).
_STRATEGY_REF = re.compile(r"^str_[0-9A-Za-z]+(@|$)")

#: How many rows of the settings table the one-line summary quotes: every row (L1-16, R3b-int:196). The text block's
#: `settings` line is left out beside the diff line (`_channels`, covered by `level`), so a cap here left the rows past
#: it out of the text the model reads. ``None`` quotes all.
SUMMARY_ROWS: int | None = None


def config_diff_wanted(ref_a: str, ref_b: str, strategy_id: str | None, args: dict) -> bool:
    """Whether this call goes to ``POST /v1/strategies/diff``.

    Only when level 1 is on and the service lists ``variations``, and only for a call that names saved
    configs: two versions of one strategy (``strategy_id``), or two references (``str_…@n``, of one
    strategy or two). A file pair or two DSL texts is today's local diff. The switch is read only for a call
    that could go there, so a file pair never reads it."""
    named = bool(strategy_id) or (_STRATEGY_REF.match(ref_a) and _STRATEGY_REF.match(ref_b))
    if not named:
        return False
    from ._toolsets import level1_on

    return level1_on() and level1_on("variations")


def _side_ref(ref: str, strategy_id: str | None) -> str:
    """One side as a reference: a reference as given, else ``<strategy_id>@<version spelling>``, the
    spelling kept as written and percent-encoded (lane A3: ``#3`` is ``@%233``)."""
    if _STRATEGY_REF.match(ref) or not strategy_id:
        return ref
    return f"{strategy_id}@{quote(ref, safe='~')}"


def _side(ref: str, strategy_id: str | None, settings: Any) -> str | dict[str, Any]:
    side_ref = _side_ref(ref, strategy_id)
    if isinstance(settings, dict) and settings:
        return {"ref": side_ref, "set": dict(settings)}
    return side_ref


def _row_words(row: dict[str, Any]) -> str:
    a = row.get("a") if isinstance(row.get("a"), dict) else {}
    b = row.get("b") if isinstance(row.get("b"), dict) else {}
    name = row.get("setting") or b.get("address") or a.get("address") or "?"
    return f"{name}: {_value_words(a.get('value'))} → {_value_words(b.get('value'))}"


def _value_words(value: Any) -> str:
    return json.dumps(value) if isinstance(value, (dict, list, str)) else str(value)


def config_summary(answer: dict[str, Any]) -> str:
    """One line: keel-api's verdict, then the settings that differ, then what it could not pair."""
    parts = [str(answer.get("words") or "").strip()]
    rows = [r for r in answer.get("settings") or [] if isinstance(r, dict)]
    if rows:
        shown = rows if SUMMARY_ROWS is None else rows[:SUMMARY_ROWS]
        quoted = "; ".join(_row_words(r) for r in shown)
        more = f" (+{len(rows) - len(shown)} more)" if len(rows) > len(shown) else ""
        parts.append(f"{len(rows)} setting{'' if len(rows) == 1 else 's'} differ: {quoted}{more}.")
    ambiguous = [r for r in answer.get("ambiguous") or [] if isinstance(r, dict)]
    if ambiguous:
        # L1-16 (R3b-int:196): which settings, said here, since the line is the text block's only words for them.
        which = "; ".join(_ambiguous_words(r) for r in ambiguous)
        parts.append(
            f"{len(ambiguous)} could not be paired ({which}); `pairs` says which address in a is which in b."
        )
    structure = answer.get("structure") if isinstance(answer.get("structure"), dict) else {}
    only_a = [x for x in structure.get("only_in_a") or [] if isinstance(x, dict)]
    only_b = [x for x in structure.get("only_in_b") or [] if isinstance(x, dict)]
    only = len(only_a) + len(only_b)
    if only:
        sides = "; ".join(
            f"only in {side}: {', '.join(_one_sided_words(x) for x in rows)}"
            for side, rows in (("a", only_a), ("b", only_b))
            if rows
        )
        parts.append(
            f"{only} step{'' if only == 1 else 's'} or shared value{'' if only == 1 else 's'} on one side only "
            f"({sides})."
        )
    pins = [p for p in structure.get("pins") or [] if isinstance(p, dict) and p.get("component")]
    if pins:
        moved = ", ".join(f"{p['component']} v{p.get('a')} → v{p.get('b')}" for p in pins)
        parts.append(f"Component versions differ: {moved}.")
    return " ".join(p for p in parts if p)


def _ambiguous_words(row: dict[str, Any]) -> str:
    """One group the diff could not pair: ``EWMA window: 2 in a, 2 in b``."""
    name = " ".join(str(x) for x in (row.get("component"), row.get("param")) if x) or "?"
    a, b = row.get("a") or [], row.get("b") or []
    return f"{name}: {len(a)} in a, {len(b)} in b"


def _one_sided_words(row: dict[str, Any]) -> str:
    """One step or shared value one side has: its setting's label (else its component) at its place."""
    name = row.get("setting") or row.get("component") or "?"
    where = row.get("where")
    return f"{name} ({where})" if where else str(name)


def _config_diff(
    args: dict, ctx: ToolContext, ref_a: str, ref_b: str, strategy_id: str | None
) -> OutcomeResult:
    from ._base import level1_given, require_applied

    client = ctx.get_client()
    body: dict[str, Any] = {
        "a": _side(ref_a, strategy_id, args.get("settings_a")),
        "b": _side(ref_b, strategy_id, args.get("settings_b")),
    }
    if isinstance(args.get("pairs"), dict) and args["pairs"]:
        body["pairs"] = dict(args["pairs"])
    answer = client.post("/v1/strategies/diff", json=body)
    if not isinstance(answer, dict) or not isinstance(answer.get("level"), str):
        raise KeelError(
            "Keel answered the diff without its verdict, so this result is not a comparison.",
            error_code="unexpected_response",
        )
    # The echo: a side sent with settings must come back as that variation (its reference carries them).
    sent = {
        k: v
        for k, v in level1_given(INPUT_SCHEMA, args).items()
        if k in ("settings_a", "settings_b")
    }
    echoed = {
        name: side["ref"]
        for name, key in (("settings_a", "a"), ("settings_b", "b"))
        if isinstance(side := answer.get(key), dict) and "{" in str(side.get("ref") or "")
    }
    require_applied("keel_strategy_diff", sent, echoed)
    extra: dict[str, Any] = {
        "mode": "config",
        "ref_a": ref_a,
        "ref_b": ref_b,
        **({"strategy_id": strategy_id} if strategy_id else {}),
        "a": answer.get("a"),
        "b": answer.get("b"),
        "level": answer["level"],
        "same": answer.get("same"),
        "words": answer.get("words"),
        "changed_by_class": answer.get("changed"),
        "settings": answer.get("settings") or [],
        "ambiguous": answer.get("ambiguous") or [],
        "structure": answer.get("structure") or {},
        "parts": answer.get("parts") or {},
        "summary_text": config_summary(answer),
    }
    b_side = answer.get("b") if isinstance(answer.get("b"), dict) else {}
    b_sid, b_version = b_side.get("strategy_id"), b_side.get("version")
    hero_url = None
    if isinstance(b_sid, str) and b_sid:
        query = {"version": b_version} if b_version is not None else None
        hero_url = app_url_for("strategy", b_sid, ctx, query=query)
        if b_version is not None and not (isinstance(body["b"], dict)):
            # The "after" side drawn, as the version diff draws it; a variation has no stored text to draw.
            payload_b = _version_payload(client, b_sid, str(b_version), include="validation")
            view = _version_view(
                _payload_source(payload_b),
                {},
                hero_url,
                name=_strategy_name(client, b_sid),
                validation=payload_b.get("validation") if payload_b else None,
                to_version=_payload_sequence(payload_b),
            )
            if view is not None:
                extra["view"] = view
    return OutcomeResult(
        run_id=strategy_id or (b_sid if isinstance(b_sid, str) else None),
        hero_url=hero_url,
        share_url=None,
        extra=extra,
    )


def _version_payload(client: Any, strategy_id: str, ref: str, **params: Any) -> dict | None:
    """keel-api's read of one version (`{source, ..., validation?}`), or
    None — advisory, never fails the diff."""
    try:
        payload = client.get(
            f"/v1/strategies/{seg(strategy_id)}/versions/{seg(ref)}/source", **params
        )
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return None
    return payload if isinstance(payload, dict) else None


def _payload_source(payload: dict | None) -> str | None:
    source = payload.get("source") if isinstance(payload, dict) else None
    return source if isinstance(source, str) and source else None


def _payload_sequence(payload: dict | None) -> int | None:
    """The sequence number keel-api resolved a ref to (`3`, `v3`, a tag or a
    commit id alike), so the view labels the version the server read rather
    than re-parsing the ref (Q-7657: `v3` read no label)."""
    seq = payload.get("sequence_number") if isinstance(payload, dict) else None
    return seq if isinstance(seq, int) and not isinstance(seq, bool) else None


def _add_declarations(extra: dict, source_a: str, source_b: str) -> None:
    """Put the declaration half of the diff on the envelope (Q-1898).

    The step differ compares the PIPELINE only, so two strategies that
    differed only in `Globals(bar_offset=…)` — R4's −7.1% vs +44.6% pair —
    came back "Identical". `declarations` is `_declarations`' own
    `{section: {key: {a, b}}}` block (the shape compose's change view and
    `keel_backtest_compare`'s `spec_diff` carry), and the summary names each
    moved declaration beside the step tally. Advisory: a source that does
    not parse leaves the step diff as it was.
    """
    try:
        from ._declarations import declarations_between
        from ._strategy_view import _change_summary

        declarations = declarations_between(source_a, source_b)
    except Exception:  # noqa: BLE001 — the step half still stands
        return
    if not declarations:
        return
    extra["declarations"] = declarations
    blocks_touched = sum(len(extra.get(k) or []) for k in ("added", "removed", "changed"))
    summary = _change_summary(extra, declarations, blocks_touched)
    if summary:
        extra["summary_text"] = summary


def _strategy_name(client: Any, strategy_id: str) -> str | None:
    """The strategy's name for the card title — advisory, never fails the
    diff (the card read "Untitled" because no name reached it, Q-2273)."""
    try:
        row = client.get(f"/v1/strategies/{seg(strategy_id)}")
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return None
    name = row.get("name") if isinstance(row, dict) else None
    return name if isinstance(name, str) and name.strip() else None


def _version_view(
    source: str | None,
    diff: dict,
    hero_url: str,
    *,
    name: str | None = None,
    validation: Any = None,
    from_version: int | None = None,
    to_version: int | None = None,
) -> dict | None:
    """The view for a version-pair diff: `ref_b`'s own graph, marked up.

    `ref_b` is read explicitly rather than taken from the strategy's
    HEAD — a diff between two old versions must not draw the current
    one and mark it with someone else's change. `validation` is `ref_b`'s
    own verdict as keel-api served it (Q-7610); absent, the header keeps
    the documented "compiled, so valid" fallback.
    """
    if not source:
        return None
    try:
        from pipeline_engine.dsl.emitter import spec_to_graph
        from pipeline_engine.dsl.parser import parse_strategy

        from ._strategy_view import build_view, change_from_diff

        graph = spec_to_graph(parse_strategy(source)).to_dict()
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return None
    # A ref may be a sequence number, `vN`, a tag, or a commit id; the
    # header shows the VERSION keel-api resolved it to (its read's
    # `sequence_number`), never the ref, so a commit id never reaches it.
    numbered = from_version is not None and to_version is not None
    change = change_from_diff(
        diff,
        graph,
        from_version=from_version if numbered else None,
        to_version=to_version if numbered else None,
    )
    metadata: dict[str, Any] = {"version": to_version} if to_version is not None else {}
    if name:
        metadata["name"] = name
    if isinstance(validation, dict):
        metadata["validation"] = validation
    return build_view(graph, metadata, change=change, url=hero_url)


def _diff_view(source_after: str, diff: dict) -> dict | None:
    """The view for a file-pair diff: the "after" graph, marked up.

    Local-mode only — the graph is derived here because there is no
    stored strategy to read one from. Advisory: a source the parser
    rejects yields no view, and the diff envelope is unchanged.
    """
    try:
        from pipeline_engine.dsl.emitter import spec_to_graph
        from pipeline_engine.dsl.parser import parse_strategy

        from ._strategy_view import build_view, change_from_diff

        graph = spec_to_graph(parse_strategy(source_after)).to_dict()
    except Exception:  # noqa: BLE001 — a render nicety never fails a tool call
        return None
    return build_view(graph, {}, change=change_from_diff(diff, graph))


#: The level 1 inputs (T9): each side as a variation, and the caller's pairing of what could not be told apart.
#: They exist only while the service lists `variations` (handoffs/A4.md §4).
LEVEL1_INPUTS: dict[str, dict] = {
    "settings_a": {
        "type": "object",
        "description": (
            "Settings applied to the `ref_a` side before comparing, by address → value: that side is "
            "then a variation (`str_…@3{step[2].period=7}`)."
        ),
        "x-level1": "variations",
    },
    "settings_b": {
        "type": "object",
        "description": "Settings applied to the `ref_b` side before comparing, as `settings_a`.",
        "x-level1": "variations",
    },
    "pairs": {
        "type": "object",
        "description": (
            "Which address in a is which in b, for settings the result lists under `ambiguous`: "
            '{"step[2].branch[fast].step[0].window": "step[2].branch[quick].step[0].window"}.'
        ),
        "x-level1": "variations",
    },
}


#: The listed (hosted, file-free) parameter copy (Q-1898): the shared
#: schema says "File path (file mode)", which a hosted caller cannot use —
#: the hosted refs are version refs (with `strategy_id`) or DSL source text,
#: and the source-text mode is how two DIFFERENT strategies are compared.
LISTED_INPUT_SCHEMA: dict = {
    "type": "object",
    "required": ["ref_a", "ref_b"],
    "properties": {
        "ref_a": {
            "type": "string",
            "description": (
                "The 'before' side: a version ref (sequence number, tag or commit id) "
                "with `strategy_id`, else DSL source text."
            ),
        },
        "ref_b": {
            "type": "string",
            "description": (
                "The 'after' side: a version ref with `strategy_id`, else DSL source text."
            ),
        },
        "strategy_id": {
            "type": "string",
            "description": "If set, diff two versions of this strategy.",
        },
        **LEVEL1_INPUTS,
    },
}


INPUT_SCHEMA: dict = {
    "type": "object",
    "required": ["ref_a", "ref_b"],
    "properties": {
        "ref_a": {
            "type": "string",
            "description": "File path (file mode) or version ref (version mode).",
        },
        "ref_b": {
            "type": "string",
            "description": "File path (file mode) or version ref (version mode).",
        },
        "strategy_id": {
            "type": "string",
            "description": "If set, diff two versions of this strategy.",
        },
        **LEVEL1_INPUTS,
    },
}

#: The CLI's and the local server's description while level 1 is on: today's, plus the corrected diff.
LEVEL1_DESCRIPTION = (
    "What changed between two strategies or two versions of one (versions: "
    "`keel_strategy_history`; several runs' results: `keel_backtest_compare`). "
    "Use this when the person asks what an edit changed or how two versions or two strategies differ. "
    "Two saved configs (versions with `strategy_id`, or references `str_…@n` of one strategy or "
    "two, each optionally with settings) answer the level at which they are the same (text, "
    "program, computation, form, shape), what changed by class, and one table of every setting "
    "that differs, inside branches, nested pipelines and factories too. Without `strategy_id` "
    "or references, each ref is a local file path or DSL source."
)


#: Level 1, the hosted connector (QD-85): the reviewed listed copy with its instructions to the model
#: taken out and no fact cut, served only to a caller whose block says `hosted_definitions: "new"`.
#: agent-surface-quality (spec 01 §3, lane K1): the hosted copy says when the tool applies and what it is not for.
_LISTED_LEVEL1_STRATEGY_DIFF = (
    "Shows what changed between two strategies or two versions of one (versions: `keel_strategy_history`; "
    "several runs' results: `keel_backtest_compare`). Use this when the person asks what an edit changed or "
    "how two versions or two strategies differ. Added, removed and modified steps, parameter and declaration "
    "changes (`ROC.period 20→42`) and reordering, as a diff card. With `strategy_id` the refs are versions; "
    "without it each is DSL source, so two strategies diff by their sources (from `keel_strategy_get`)."
)

STRATEGY_DIFF = register(
    OutcomeTool(
        name="keel_strategy_diff",
        listed_level1_description=_LISTED_LEVEL1_STRATEGY_DIFF,
        required_action="strategy.read",
        cli_path=("strategy", "diff"),
        toolset="read-only",
        # grounded-in: system/chat/collaboration.md:52-69 (§4 iterate, one
        # change at a time — confirm you changed ONLY what you intended);
        # system/chat/component_versioning.md:13-end ("Component Version
        # Awareness" — note when a component version changed);
        # system/chat/tool_usage.md:8 (state analysis — what actually differs
        # between two versions).
        description=(
            "What changed between two strategies or two versions of one (versions: "
            "`keel_strategy_history`; several runs' results: `keel_backtest_compare`). "
            "Reports added, removed and modified steps, "
            "parameter and declaration changes (`ROC.period 20→42`) and reordering, "
            "drawn as a diff card. With `strategy_id` the refs are "
            "versions; without it each is a local file path or DSL source, so two "
            "strategies diff by their sources (from `keel_strategy_get`)."
        ),
        # Listed-profile copy (agent-surface-cleanup spec 01 §2.5, R-4): the same
        # text minus one surface fact — the hosted server has no local files, so file mode is not offered
        # there.
        listed_description=(
            "What changed between two strategies or two versions of one (versions: "
            "`keel_strategy_history`; several runs' results: `keel_backtest_compare`). "
            "It reports added, removed and modified steps, "
            "parameter and declaration changes (`ROC.period 20→42`) and reordering, "
            "drawn as a diff card. With `strategy_id` the refs are "
            "versions; without it each is DSL source, so two strategies diff by their "
            "sources (from `keel_strategy_get`)."
        ),
        listed_input_schema=LISTED_INPUT_SCHEMA,
        input_schema=INPUT_SCHEMA,
        level1_description=LEVEL1_DESCRIPTION,  # carries the hosted copy's "Use this when" sentence (ASQ-18)
        annotations={
            "title": "Compare Strategy Versions",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        handler=_handler,
    )
)
