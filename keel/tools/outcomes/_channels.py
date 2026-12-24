"""The channel contract — ONE owner of where each result field goes.

Agent-surface-cleanup spec 02 §2.1–§2.2. A Keel tool result has four homes
for a field, and the assignment is a declared table, never a per-tool
decision:

* ``content[0].text`` — a RENDERING (``view.markdown`` + the catalogue
  lines, ``_mcp_adapter.operational_lines``), not a home of its own;
* ``structuredContent`` — the compact typed envelope (``structured``);
* ``_meta["keel/card"]`` — what only the card draws (``card``): series,
  tiles, render hints, raw metric dumps, presigned URLs;
* envelope only — never over MCP (``drop``): a second copy of a fact another
  home already carries (the CLI human renderer still reads it from the
  envelope dict, which is untouched).

Rules (spec 02 §2.1): every field of a view tool's envelope is in exactly
one of ``structured`` / ``card`` / ``drop`` (R1, guarded by
``tests/test_channels.py`` G1); an error envelope rides WHOLE in
``structuredContent`` with an empty card (R-27, Q-1806); nothing in the card
is needed to read the result (R4).

**The probe gate (spec 02 §2.7, LANES.md).** No host has yet been shown to
hand ``_meta["keel/card"]`` to a card iframe, so the MOVE of the ``card``
rows out of ``structuredContent`` ships behind :data:`CARD_META_ENV`,
default OFF: off, the card rows stay in ``structuredContent`` (today's
shape — every host keeps working) and no ``keel/card`` key is emitted; on,
they move. ``drop`` rows leave in both states (they are duplicates). The
other two probe-gated changes — non-view tools as one text block with no
``structuredContent`` (:data:`NONVIEW_TEXT_ENV`) and retiring the ``card:``
line (:data:`CARD_LINE_RETIRED_ENV`) — are flags here too, each fully built and
tested both ways. Both default OFF: the card line is served (it was retired by
default from R10A item 3, 2026-12-16, until agent-surface-quality restored it on
2026-12-21: claude.ai drops the server instructions that carried its fact).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any


__all__ = [
    "CARD_LINE_RETIRED_ENV",
    "CARD_META_ENV",
    "CARD_META_KEY",
    "CHANNEL_MAP",
    "ERROR_FIELDS",
    "KIND_BY_TOOL",
    "LEVEL1_ERROR_FIELDS",
    "LEVEL1_TEXT_LINES",
    "LEVEL1_TEXT_ONLY_WITH",
    "NONVIEW_TEXT_ENV",
    "ChannelSpec",
    "card_line_retired",
    "card_meta_move",
    "card_meta_unread",
    "is_error_envelope",
    "is_plan_issues_envelope",
    "kind_for_tool",
    "level1_lines",
    "nonview_text_only",
    "partition",
    "study_issue_codes",
    "unassigned_paths",
]

_log = logging.getLogger(__name__)

#: Probe arm 1 (spec 02 §2.7): move the `card` rows into `_meta["keel/card"]`.
CARD_META_ENV = "KEEL_CARD_META_MOVE"
#: Probe arm 3 (R5, R-25): non-view tools return one text block, no
#: `structuredContent`, no `outputSchema`; reading material renders as markdown.
NONVIEW_TEXT_ENV = "KEEL_NONVIEW_TEXT_ONLY"
#: Probe arm 2 (§2.6, R-9): retire `CARD_SHOWN_LINE`.
CARD_LINE_RETIRED_ENV = "KEEL_CARD_LINE_RETIRED"

#: The `_meta` key a card reads its card-only data from.
CARD_META_KEY = "keel/card"

_TRUE = frozenset({"1", "true", "yes", "on"})


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in _TRUE


def card_meta_move() -> bool:
    """Probe arm 1 — default OFF."""
    return _flag(CARD_META_ENV)


def nonview_text_only() -> bool:
    """Probe arm 3 — default OFF."""
    return _flag(NONVIEW_TEXT_ENV)


def card_line_retired() -> bool:
    """Probe arm 2 — default OFF: ``CARD_SHOWN_LINE`` opens every card answer.

    R10A item 3 (QD-117, 2026-12-16) retired the line by default because the head of the server instructions says
    its fact once ("When a result carries `view`, the card the host draws already shows names, ids and links").
    The usage review of 2026-12-21 (report H) found claude.ai drops the server instructions, so on that host the
    fact arrived nowhere the model reads; agent-surface-quality (spec 01 §4 K, ASQ-10) restored the line, as a
    fact about the card and nothing about the reply. ``KEEL_CARD_LINE_RETIRED=1`` retires it again (the probe's
    other arm). The dry run's own line (``DRAFT_CHECK_LINE``) is not this arm: it says what THAT answer's card
    leaves out."""
    return _flag(CARD_LINE_RETIRED_ENV)


@dataclass(frozen=True)
class ChannelSpec:
    """One kind's assignment: dotted paths per home.

    A path is a top-level key (``curve``), a view member (``view.tiles``), a
    nested member (``metadata.graph``, ``reference.series``) or a member of
    each element of a list (``view.runs[].curve``). ``conditional_card``
    names card paths that stay ``structured`` when their predicate says the
    caller asked for them (``view.source`` with ``include_source``).
    ``open`` kinds place undeclared keys in ``structured`` silently (the live
    kind, whose envelope is not reworked — R-21).
    """

    structured: frozenset[str]
    card: frozenset[str] = frozenset()
    drop: frozenset[str] = frozenset()
    conditional_card: dict[str, Callable[[dict], bool]] = field(default_factory=dict)
    open: bool = False
    #: A kind whose structured home is BOUNDED, not merely partitioned (the
    #: study card, 07 §3.3, RL-58): applied to the copy before the rows move,
    #: e.g. a list becomes its counts. The envelope (CLI, API) is untouched.
    reduce: Callable[[dict], dict] | None = None
    #: D-352 (5): a null member of an object leaves structuredContent (the card reads an absent member and a null
    #: one alike; a model reads neither). A null inside a list keeps its place. The envelope (CLI, API) and the
    #: card dict are untouched.
    omit_nulls: bool = False
    #: D-359 (5) (a): the kind's card rows leave structuredContent whatever the probe flag says. The study kind asks
    #: keel-api for its card (``card=full``) on every profile, so with the flag off (its default, the local full
    #: profile) card_data rode into model context: 12,743 B a study read against 13 §3.5's 8,000.
    always_move_card: bool = False
    #: F43 (open list L1-11, Q-10231): card rows that leave structuredContent for ``_meta["keel/card"]`` while level 1
    #: is on for the caller, whatever the probe flag says: data only the card draws (a compare's run curves; an
    #: eight-run answer sat at 24,847 of its 25,000 pin with them). Not the stored-metrics blocks, whose facts a
    #: model that reads structuredContent keeps (ChatGPT; the no-card cut keeps their unrestated members). Off, the
    #: answer is today's bytes (QD-86). Every card merges ``_meta["keel/card"]`` back where it reads.
    level1_card: frozenset[str] = frozenset()
    #: MCP-FINAL S2 (13 §3.5): a structuredContent bound in bytes, kept at RUNTIME: past it, ``fit_steps`` move members to
    #: the card in order until it fits (``_fit``), never failing the call. 0: unbounded.
    structured_max: int = 0
    fit_steps: tuple[tuple[str, ...], ...] = ()
    #: Level 1 (quant-direction-and-plans lane D8): paths a tool serves only while level 1 is on for the caller. Their
    #: home is ``structured``, the answer the model reads (tool spec T16: never only the card's side block). Kept apart
    #: from ``structured`` because that set is also the kind's PUBLISHED output schema (``test_channel_schemas``), which
    #: must stay today's bytes while level 1 is off; ``_output_schemas.output_schema_for`` declares these only when
    #: level 1 is on. Partitioning needs nothing more: a key no row moves stays structured, and with level 1 off no
    #: envelope carries one.
    level1_structured: frozenset[str] = frozenset()
    #: Round L2 (I-1, L2-32): the fit order for a caller level 1 is on for, when it differs from ``fit_steps``.
    level1_fit_steps: tuple[tuple[str, ...], ...] = ()
    #: Round L2 (I-1, W11): members the caller asked for by name, never counted against ``structured_max`` and never
    #: moved by a fit step (a plan's ``document``, asked for with ``show_source``): the bound keeps what the answer
    #: adds readable, it does not cut what the caller asked to read.
    fit_exempt: frozenset[str] = frozenset()


def _without_nulls(value: Any) -> Any:
    """``value`` with every ``None`` member of every object removed, recursively; list items keep their places."""
    if isinstance(value, dict):
        return {k: _without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_without_nulls(v) for v in value]
    return value


#: The shared error set (spec 02 §2.2): every kind's output schema carries it,
#: and an error envelope rides whole in `structuredContent`. The spec names
#: sixteen; the plan-wall handoff (`_handoff.HandoffRequired.to_envelope`)
#: carries six more, and they are part of the SAME refusal envelope, so they
#: are listed here rather than left to be discovered at runtime.
ERROR_FIELDS: frozenset[str] = frozenset(
    {
        "code",
        "message",
        "what_was_expected",
        "example",
        "suggested_next_action",
        "detail",
        "exit_code",
        "retryable",
        "docs_url",
        "limit_details",
        "limit_view",
        "resume",
        "quota",
        "quota_notice",
        "error_message",
        "info",
        # The handoff envelope (`HandoffRequired.to_envelope`).
        "blocked_action",
        "reason",
        "required_actor",
        "action_url",
        "cost",
        "talking_points",
    }
)

#: Level 1's one refusal shape (lane D2, ``keel.errors.refusal_shape``): added beside :data:`ERROR_FIELDS` on every
#: refusal while level 1 is on for the caller. A refusal rides whole in ``structuredContent`` and, as JSON, in the
#: text block, so the model reads all four wherever it reads the refusal. Apart from :data:`ERROR_FIELDS` because that
#: set is every kind's published error schema, today's bytes while level 1 is off.
LEVEL1_ERROR_FIELDS: frozenset[str] = frozenset({"cause", "refused", "allowed", "next_call"})

#: Every envelope may carry these (`OutcomeResult.to_envelope`).
_BASE = frozenset({"share_url", "run_id", "hero_url", "url_line", "resource_uri", "next"})

#: The ownership hint fields (`_ownership.ownership_envelope_fields` and
#: its honest-absence twin).
_OWNERSHIP = frozenset(
    {
        "ownership_resource_uri",
        "ownership_status",
        "next_recommended_action",
        "missing_evidence",
        "live_readiness_blockers",
        "projection_available",
        "unavailable_code",
        "unavailable_reason",
    }
)

_ELECTION = frozenset({"view.object", "view.at", "view.seq"})

_BACKTEST = ChannelSpec(
    structured=_BASE
    | _OWNERSHIP
    | _ELECTION
    | frozenset(
        {
            "status",
            "strategy_id",
            "strategy_name",
            "commit_id",
            "sequence_number",
            "engine",
            "queued_at",
            "started_at",
            "completed_at",
            "execution_time_s",
            "summary_metrics",
            "window",
            "window_note",
            "window_adjusted",
            "strategy_config",
            "quota",
            "quota_notice",
            # The paper/live timeframe heads-up (doc 07 §5, D-14).
            "floor_notice",
            # What one study runs, on the fifth run of a strategy in 30 minutes (Q-8761 part 1).
            "sweep_note",
            "remaining",
            "good_result",
            "realism",
            # The money it needs to trade as backtested (design doc 14 §11);
            # full profile only (LISTED_OUTPUT_OMISSIONS).
            "capital_guide",
            "reference",
            "few_fills_note",
            # The basket's coverage (founder ruling 2026-12-07): the worker's
            # BASKET_PARTIAL note as one line; `window.full_basket` is its rerun.
            "basket",
            "exposure",
            # Which way the positions went (R-003).
            "sides",
            # The capital and costs a run's numbers were computed at (Q-2270).
            "cost_model",
            "slice",
            # The period table (Q-2565): model-read numbers, no card draws it.
            "periods",
            "notes",
            "status_url",
            "tearsheet_url",
            "info",
            "error_message",
            "deploy",
            "terminal",
            "timed_out",
            "polls",
            "watched_for_s",
            "next_action",
            "sync_note",
            "auto_pushed_commit_id",
            "view.kind",
            "view.size",
            "view.name",
            "view.version",
            "view.status",
            "view.window",
            "view.metrics",
            "view.net_of",
            "view.error",
            "view.config",
            "view.window_note",
            "view.exposure_line",
            "view.sides_line",
            # Q-10632: which way the run's carry went, in words (view.metrics.carry has the P&L sign).
            "view.carry_line",
            # What the counts are, and why a win rate is not measured (R-009).
            "view.count_basis",
            "view.markdown",
        }
    ),
    card=frozenset(
        {
            "curve",
            "render",
            "metrics_raw",
            "results_url",
            "results_url_expires_in_s",
            "reference.series",
            "view.url_line",
            "view.tiles",
            "view.more_tiles",
        }
    ),
    drop=frozenset({"period", "nudge"}),
    # Level 1 (lanes D4, B-5, B-4, C3; handoffs/D4.md "for lane D8"): a completed run's conditions and coverage, its
    # volatility and where trading starts, its P&L by source, the measure behind each number, what was tried, the
    # series or totals asked for, the reads that failed, and a run's echo of the inputs it applied. `series` is asked
    # for by name and paged by `start`/`end`, so it is never bounded off to the card (T16 names "a backtest's daily
    # series" among what an agent must not lose there).
    level1_structured=frozenset(
        {
            "conditions",
            "volatility",
            "by_source",
            "measures",
            "tried",
            "series",
            "totals",
            "level1_not_read",
            "applied",
            "applied_line",
            "variation",
            "view.counts_line",
            # Round 3b (lane R3b-B, L2-14, L2-25): fees as a share of gross P&L, in Keel's words; where two measures
            # of one family meet, each one's definition.
            "fee_share",
            "measure_lines",
            # Round 3c (lane R3c-C): the unit of each return served (3C-25), a run that repeats a stored result
            # (3C-8), why the signed results link is not served (3C-26), the window a slice applied (3C-33: served
            # for every account, declared here so today's published schema keeps its bytes), and the before-live
            # count beside the blockers (3C-28).
            "units",
            "repeat_of",
            # D-04 (Q-2439): an identical re-run answered from the stored run (served to every account).
            "reused",
            "results_url_note",
            "window_line",
            "readiness_line",
            # Round 3d (integrator, I-3): a finished run's next call (3D-32: the summarize that adds its funding
            # split; 3D-16: the same run on its source's pick day, from a variation's echo), and a variation run's
            # own reference and words in the view's detail (round 3b item 3; the local server warned on it).
            "next_call",
            "view.variation",
            # Round L2 (integrator, I-1): the optional reads (L2-21 to L2-23, L2-26: `more`, each `{tool, args, adds}`,
            # never a next call), the carry in words beside the metrics (L2-24), the orders a day (L2-22), a finished
            # run's settings (L2-90), and for a client that draws no card what its answer leaves out (L2-93, I-13).
            "more",
            "funding_words",
            "activity",
            "settings",
            "left_out",
        }
    ),
)

_COMPARISON = ChannelSpec(
    structured=_BASE
    | _ELECTION
    | frozenset(
        {
            "strategy_id",
            "summary_text",
            "spec_diffs",
            "spec_diff_error",
            "comparability_warnings",
            "quota",
            "quota_notice",
            "reference",
            # Q-2223: every asked hold line's numbers (label, ret_pct, dd_pct,
            # span) stay model-visible; its series rides the card below, as
            # `reference.series` does.
            "references",
            "cost_model",
            # The runs' period tables aligned by period (Q-2565).
            "periods",
            "view.kind",
            "view.size",
            "view.name",
            "view.window",
            "view.baseline",
            "view.deltas",
            "view.warnings",
            "view.notes",
            "view.overlap",
            "view.rows",
            "view.runs",
            "view.error",
            "view.markdown",
        }
    ),
    card=frozenset(
        {
            "render",
            "metrics_raw_a",
            "metrics_raw_b",
            "metrics_raw_by_run",
            "reference.series",
            "references[].series",
            "view.url_line",
            "view.runs[].curve",
            # The two-id legacy key: byte-for-byte `spec_diffs[1]`, which the
            # model keeps (Q-1894). Card-routed, not dropped, so the flag-OFF
            # shape every frozen connector holds is unchanged.
            "spec_diff",
        }
    ),
    drop=frozenset(
        {
            "run_a",
            "run_b",
            "runs",
            "performance",
            "cost_profile",
            "performance_by_run",
            "cost_profile_by_run",
        }
    ),
    # Level 1 (lanes D4, B-6, C6b; handoffs/D4.md and C6b.md "for lane D8"): the service's "comparable" verdict per
    # run, the pairs lined up over their shared days, each run's P&L by source, what was tried, the reads that failed;
    # and a read of books and results together (`mode`, `together`, `lines`). The read together is asked for by its
    # inputs (`members`), so `together` is never bounded off to the card either.
    level1_structured=frozenset(
        {
            "comparable",
            "lined_up",
            "by_source_by_run",
            "tried",
            "level1_not_read",
            "mode",
            "together",
            "lines",
            # Round 3b (lane R3b-B, L2-14): each run's fees as a share of its gross P&L.
            "fee_share_by_run",
            # Round 3c (lane R3c-C): what a set of three or more runs leaves out and where it is read (3C-23), and
            # Keel's compare study of the versions (3C-24; its `next_call` is the refusal shape's key).
            "left_out",
            "study_compare",
            # Round 3d (lane D, 3D-29): the different-windows warning a period-on-purpose verdict supersedes.
            "comparability_superseded",
            # Round L2 (integrator, I-1): the optional reads (L2-57: the set read of runs of two or more strategies).
            "more",
            # Fix round 3 (lane P3, Q-9758): where a decision about the compared strategy is kept.
            "decision_home",
            # Level 3 (lane L3B, F-C1): the coins the runs trade, which the compare card draws.
            "coins",
        }
    ),
    level1_card=frozenset({"view.runs[].curve"}),
)


#: "Trim for model, keep for cards" (founder, 2026-09-23; Q-1894): the
#: strategy row's storage plumbing — keys, hashes, the lock, lifecycle
#: bookkeeping — and the members `view` already carries for the model (the
#: name, the evidence's run window and version). The model keeps every id,
#: the description, status, deploy and provenance facts; the card keeps all
#: of it (its `normalizeView` reads `name` and the `latest_backtest_*`
#: members as fallbacks, restored by the `_meta` merge). Card rows move only
#: under the probe flag, so the flag-OFF shape is byte-identical.
_STRATEGY_METADATA_PLUMBING: frozenset[str] = frozenset(
    f"metadata.{member}"
    for member in (
        "name",
        "s3_key",
        "component_lock",
        "source_hash",
        "head_source_hash",
        "library_source_hash",
        "created_via",
        "backtest_state",
        "journey_projection",
        "deployment_schedule",
        "visibility",
        "latest_backtest_start_date",
        "latest_backtest_end_date",
        "latest_backtest_sequence",
    )
)


def _source_requested(envelope: dict) -> bool:
    """`view.source` is the model's when the caller asked for the source
    (`include_source=true` puts it at the top level too) or the result is a
    dry run's own source (Q-1840); otherwise it is the card's Code tab."""
    return envelope.get("dry_run") is True or "source" in envelope


_STRATEGY = ChannelSpec(
    structured=_BASE
    | _OWNERSHIP
    | _ELECTION
    | frozenset(
        {
            "strategy_id",
            "version",
            "parent",
            "validation",
            # A compose save that matched HEAD (Q-2102).
            "unchanged",
            "compiled",
            "compile_error",
            "dry_run",
            "universe",
            "workspace_sync",
            "quota",
            "quota_notice",
            # Plans v3 (spec 02 §C4.2, §C4.3a): the limits this source would meet (compose's dry run), what the
            # coin cap kept on a save, and their one line each; names only.
            "plan_findings",
            "plan_findings_notice",
            "plan_check_error",
            "plan_narrowed",
            "plan_narrowed_notice",
            "library_facts",
            "reference",
            "fork_note",
            "metadata",
            # include_source / include_versions (strategy_get).
            "source",
            "source_error",
            "versions",
            "versions_error",
            # Q-8741: the version as a study subject (strategy_get).
            "study_ref",
            # fork / library fork / library get / diff / restore facts.
            "description_error",
            "name",
            "slug",
            "category",
            "risk_band",
            "headline",
            "default_variant_id",
            "entry_version",
            "data_as_of",
            "stale",
            "backtest_window",
            "variants",
            "source_slug",
            "variant_id",
            "is_default_variant",
            "mode",
            "ref_a",
            "ref_b",
            "added",
            "removed",
            "changed",
            "reordered",
            "component_version_changes",
            # The declaration half of a diff (Q-1898).
            "declarations",
            "summary_text",
            "error",
            "restored_from_ref",
            # Which version the restore brought back (Q-2270); a model-read
            # number beside the ref it was asked for (Q-2572).
            "restored_from_sequence",
            "new_sequence",
            "new_commit_id",
            "sync_note",
            "info",
            "view.kind",
            "view.name",
            "view.version",
            "view.status",
            "view.validation",
            "view.header",
            "view.change",
            "view.evidence",
            # No evidence, and why, by backtest_state (R-009).
            "view.evidence_note",
            # What a screen produces, each output with its unit (Q-3637):
            # the model reads it, and the card draws it as the Outputs list.
            "view.outputs",
            "view.size",
            "view.status_text",
            # Q-10630: the strategy's running paper books (strategy get), in one line and as rows.
            "view.paper_line",
            "paper",
            "view.previous_version",
            "view.head_version",
            "head_summary",
            # The strategy's newest run ids (Q-2269): what the model reads to
            # pick a run for summarize / compare / share; no card draws it.
            "recent_runs",
            "view.marks",
            "view.error",
            "view.parse_error",
            "view.markdown",
        }
    ),
    card=frozenset(
        {
            "render",
            "metadata.latest_backtest_metrics",
            "view.url_line",
            "view.structure",
            "view.categories",
            "view.source",
        }
    )
    | _STRATEGY_METADATA_PLUMBING,
    drop=frozenset({"metadata.graph", "metadata.source"}),
    conditional_card={"view.source": _source_requested},
    # Round 3b (lane R3b-H, items 24, 32, 33): where a version's addresses are read (strategy get), the paper slots
    # a fork or library read leaves (`paper_slots`), and the curves a library entry read left out (`curves`). Each
    # only while level 1 is on; today's published schema does not move.
    # Round 3c (lane R3c-C, 3C-28): the before-live count beside the blockers.
    level1_structured=frozenset(
        {
            "addresses",
            "paper_slots",
            "curves",
            "readiness_line",
            # Round 3d (integrator, I-3): the keys round 3b gave text lines (RW-60) and no home, so the local
            # server warned on each: a save of settings' change, the similar-strategy hint, where a version stands
            # (strategy get) and a fork's family and what it carried (strategy fork), and the reads that failed.
            "variation",
            "similar",
            "stage",
            "books",
            "had_book",
            "family",
            "carried",
            "not_carried",
            "parts",
            "standing_error",
            "family_error",
            # Round L2 (integrator, I-1): a failed dry run's contracts of what failed and its read (K3, L2-72), a
            # save's next call (L2-6, and round 3b's run of the version made), what absent declarations mean (K6,
            # L2-75), a source save's built_from not recorded (L2-5), a version's settings (L2-90), and a Keel
            # library block read in place of a strategy (L2-86: the block read's keys and its one line).
            "contracts",
            "next_call",
            "declarations_absent",
            "built_from_note",
            # Q-11063: the variation runs `recent_runs` leaves out (strategy get), counted, with their ids.
            "recent_runs_left_out",
            "settings",
            "words",
            "block",
            "kind",
            "scope",
            "share_id",
            "outputs",
            "lineage",
            # Fix round 3 (lane P3, Q-9757): what a clean dry run's save and backtest do and spend.
            "dry_run_note",
            # Q-10663: a save at 0 backtests left: the count and the reset in place of the backtest call.
            "backtests_left",
        }
    ),
)

_STATUS = ChannelSpec(
    structured=_BASE
    | frozenset(
        {
            "authenticated",
            "app_url",
            "api_url",
            "profile",
            "capabilities",
            "identity",
            "identity_error",
            "entitlements",
            "entitlements_error",
            "anonymous",
            "pending_claim",
            # Full profile only (R-22); absent on listed by construction.
            "toolsets_loaded",
            "workflow_routes",
            "view.kind",
            "view.size",
            "view.markdown",
            "view.object",
            "view.at",
            "view.seq",
        }
    ),
    # `live_monitoring_allowed` / `live_trading_allowed` are CLI-envelope only
    # (Q-1964): a field NAMED "live trading allowed: false" read to ChatGPT as
    # a session permission. `capabilities` carries the fact on MCP.
    drop=frozenset(
        {"tools_visible", "surface_hints", "live_monitoring_allowed", "live_trading_allowed"}
    ),
    # Round 3b (lane R3b-H, item 32): the backtest allowance and the paper slots, in keel_plan_usage's own words.
    # Q-10634: `left_off`, the overview read a return visit opens with.
    # agent-surface-quality (lane K1): `first_step`, the library read for an account with no paper strategy running.
    level1_structured=frozenset({"limits", "left_off", "first_step"}),
)

_LIVE = ChannelSpec(
    structured=frozenset(),
    card=frozenset({"curve", "equity", "history", "render", "positions[].curve"}),
    open=True,
)


def _study_reduce(envelope: dict) -> dict:
    """07 §3.3's bound: a study read's lists become counts and its check rows
    keep 5 (``_research_view.structured_study``); a plan keeps its step list
    (the plan has no card, and its steps are what it would run)."""
    from ._research_view import structured_study

    if envelope.get("plan_id") is not None:
        return envelope
    card_data = envelope.get("card_data")
    if (
        isinstance(card_data, dict)
        and card_data.get("rows")
        and isinstance(envelope.get("studies"), list)
    ):
        envelope = {
            **envelope,
            "studies": [
                {k: v for k, v in row.items() if k != "card_summary"}
                if isinstance(row, dict)
                else row
                for row in envelope["studies"]
            ],
        }
    reduced = structured_study(envelope)
    view = envelope.get("view")
    if isinstance(view, dict):
        reduced["view"] = dict(view)  # view.markdown leaves by the drop row
    _drop_uniform_results(reduced)
    _drop_read_tried_why(reduced)
    return reduced


def _drop_read_tried_why(reduced: dict) -> None:
    """Q-10946 (lane WORDS2): a read's served ``counts.versions_tried.why`` (keel-api ``run_set_counts``, level 1 on)
    leaves structuredContent: the model read that reason with the plan (``versions_tried.why``, printed after the
    work line), and repeating it on every read would spend about 330 B of the 8,000 B bound on each. The envelope
    (CLI ``--json``, the app) keeps it. An empty ``why`` (level 1 off, an older keel-api) stays: today's bytes."""
    counts = reduced.get("counts")
    vt = counts.get("versions_tried") if isinstance(counts, dict) else None
    if isinstance(vt, dict) and vt.get("why"):
        kept = {k: v for k, v in vt.items() if k != "why"}
        reduced["counts"] = {**counts, "versions_tried": kept}


def _drop_uniform_results(reduced: dict) -> None:
    """MCP-FINAL S2: a check row's ``result`` names the result its bar reads. When every row names the same one, the
    study's own subject (its card's footer subject, else its title), it says nothing the study does not: a title of up
    to 200 characters was repeated on each of the five rows. A Compare's rows name different results and keep them."""
    rows = (
        (reduced.get("checks") or {}).get("rows")
        if isinstance(reduced.get("checks"), dict)
        else None
    )
    if not isinstance(rows, list) or not rows:
        return
    # a summary row (luck.summary) reads no one result and serves ``result: null``: it names nothing, so it does not
    # make the rows non-uniform (staging's Checks all carry one, so a set with None never dropped anything)
    named = {r.get("result") for r in rows if isinstance(r, dict) and r.get("result") is not None}
    card = reduced.get("card_summary") if isinstance(reduced.get("card_summary"), dict) else {}
    subject = (card.get("footer") or {}).get("subject") or card.get("title")
    if not subject and isinstance(reduced.get("study"), dict):
        subject = reduced["study"].get("title")
    if len(named) == 1 and subject and named == {subject}:
        for r in rows:
            if isinstance(r, dict):
                r.pop("result", None)


#: The study kind's structured fields: every research envelope field (07 §3.1,
#: §3.3's channel table, the plan, the data page, the brief, the list).
_STUDY_FIELDS = frozenset(
    {
        "study",
        "footing",
        "counts",
        "stale",
        "links",
        "draft",
        # RI-483: the read an edit of its source is made on (keel_research_get).
        "base",
        "progress",
        "not_measured",
        "card_summary",
        "checks",
        "steps",
        "views",
        "notes",
        "notes_total",
        # SV-36 (63deac5b4a): an Entries study's fixed inputs line on the study read
        "entries_inputs_words",
        "saved",
        "page",
        "can_run",
        "can_retry",
        "subjects",
        "quota",
        "quota_notice",
        "plan_id",
        "expires_at",
        "class",
        "writes",
        "linked_reason",
        "issues",
        "runs",
        "addresses_carried",
        "addresses_changed",
        "addresses_moved",
        "estimate",
        "allowance",
        "run_allowed",
        # Research spec 14 §3.2 (Q-8790, Q-8791): every plan answer says `ready`; `scope` is what the account's
        # plan runs (it names no plan); `plan_fit` is the finding when the plan does not fit.
        "ready",
        "scope",
        "plan_fit",
        # Q-8754: a chart read of a step that is still running answers the study with `done: false`
        "done",
        "limits",
        "locked",
        "versions_tried",
        "preview",
        "words",
        "pagination",
        "facts",
        "subject",
        "rows_total",
        "by_reason",
        "studies",
        "studies_total",
        "by_state",
        "projects",
        "projects_total",
        "families_total",
        "set_aside",
        "set_aside_total",
        "planned",
        "planned_total",
        "paper_and_live",
        "paper_and_live_total",
        # RI-592: served fields that had no home, so they only warned: the plan's
        # paged children (07 §3.5), the add-plan's rows (04 §1.7, RI-385), a map
        # data page's filling grid (D-158) and the share read's Keel fact (RI-235).
        "children",
        "added",
        "refused",
        "filling",
        "by_keel",
        # RI-592: a project read through keel_research_get (D-189, D-177): as
        # served today, now homed
        "project_id",
        "name",
        "question",
        "archived",
        "items",
        "items_total",
        # WL-SV-08 (13 §2.1, D8): the one-row receipt's served line (addresses, project) and a project's page; a
        # plan's proposed edit (keel-api's PlanResponse.edit).
        "card_line",
        "link",
        "edit",
        # SERVE's preview read: what the preview changes against the kept version.
        "preview_delta",
        "view.kind",
        "view.size",
        # 13 §2.1 (WL-AG-10): the card picks its layout by it.
        "view.mode",
        "view.version",
    }
)

#: RI-610 (measured, 13 §3.5): a list row keeps, in structuredContent, what the model reads a row by: its id, kind,
#: title and state words (the text names each row too). Everything else a row carries is the card's: measured on
#: keel-api's own list read, a 25-row page of bare rows was 8,575 B (343 B a row) before any card, and a v2 card
#: per row adds about 2.4 KB each. The card's paths are each row's own (same length as `studies`), so the adapter's
#: merge puts them back by index.
_LIST_ROW_CARD = frozenset(
    f"studies[].{field}"
    for field in (
        "card_summary",
        "state",
        "headline",
        "set_aside",
        "archived",
        "maker",
        "project_ids",
        "notes_total",
        "finished_at",
        "version",
        "card_version",
        "plan_id",
        "stale",
    )
)

#: F123 (open list L1-57; Q-10237): the list row facts a client that draws no card keeps in structuredContent (I-13):
#: its state, version, when it finished, whether it is set aside, archived or stale, who made it, and its headline. For
#: such a client the card block is never sent (``card_meta_unread``), so these rode nowhere a model reads; the row
#: cards themselves (``card_summary``, about 2.4 KB a row) still leave.
_LIST_ROW_NO_CARD_KEPT = frozenset(
    f"studies[].{field}"
    for field in (
        "state",
        "version",
        "finished_at",
        "set_aside",
        "archived",
        "stale",
        "maker",
        "headline",
    )
)

#: D-363 (2b) (ENGINE 910e68d3fd): a check row's "Your bars: stricter · looser" lens and the template default's words
#: are the app's and the card's (the bar editor), never the model's: a reply quotes the row's bar and value words. In
#: structuredContent they put five real fixtures back over 13 §3.5's 8,000 B (chk_v3 reads 8,029, run-partial 8,491).
#: They ride ``_meta["keel/card"]`` on the reduced rows, so the card's merge puts them back by index.
_CHECK_ROW_CARD = frozenset(
    f"checks.rows[].{field}"
    # CARD-FIX: a row's `sample_line` (D-347, the app's sample line) repeats its `sample_words` on every real row (the
    # D9 string the text quotes); with the lead naming its misses, run-partial read 8,017 B of structuredContent.
    # MCP-FINAL S2: a row's raw ``interval`` ({lo, hi, level, method}) and ``sample`` ({first_day, ...}) dicts are the
    # card's; the model reads the served ``interval_words`` and ``sample_words`` (D9: one string per number) and keeps
    # the raw ``value`` (13 §3.2: raw values stay for an agent that needs precision). A real 7-bar Trader Check spent
    # ~517 B a row against 13 §3.5's ≈ 290.
    for field in ("stricter", "looser", "bar_default_words", "sample_line", "interval", "sample")
)

#: CARD-RENDER (13 §3.5): four real staging plan results read 8,265-14,386 B of structuredContent against 8,000
#: (``filled`` 3.2 KB, ``source`` 2.8 KB, ``words`` 2.5 KB). A plan keeps what the model plans and runs by (its id,
#: steps, counts, issues, the work, count and wall words); these are the card's or the app's, never the model's:
#: ``filled`` and ``words.filled`` (what the template filled in: the footing and the steps say it), the plan card's
#: line and its no-plan-name count and wall (D-381 (1)), and the app's proposal-strip note. A plan's ``source``
#: leaves by the drop row (D-353: structuredContent never carries a source; up to 131,072 B, so not the card's
#: either: the card draws none).
_PLAN_CARD = frozenset(
    {
        "filled",
        "words.filled",
        "words.card_line",
        "words.card_allowance",
        "words.card_limit",
        # Level 3 (lane L3B, F-C9): the plan card's runs-without line; the text writes the same sentence.
        "words.card_runs_without",
        # Card audit F3 (lane L3E, Q-9792): what does not count, drawn in the plan card's Show steps.
        "words.card_free_actions",
        "words.strip",
        # each step's run words, for the plan card's step list (the text writes the counts itself)
        "steps[].words",
    }
)

_STUDY = ChannelSpec(
    structured=_BASE | _ELECTION | _STUDY_FIELDS,
    # The headline's one home is card_summary; the text carries each measure's
    # interval; view.markdown is rendered into `content` (07 §3.3). RI-592:
    # `mix` (RI-013's `{ref, included}`) is the app's mix row; it names no
    # subject key, so an agent makes a signal by the mix subject's key, never
    # by this, and its up-to-50 refs stay out of the budget. `coin_choices` is
    # New study's Coins row (06 §3.10): the app's, never an agent's. `runs_on` (WL-SV-31) is the home's per-template
    # capability line on a list read, the app's too. `holds_words` (L2-21, Q-10361) is said once, leading the
    # finished study's `next_call.reason` (`_research_commands.study_next_call`).
    drop=frozenset(
        {"headline", "view.markdown", "mix", "coin_choices", "runs_on", "source", "holds_words"}
    ),
    # D-332 (6), 13 §3.1, §3.8 (WL-AG-09): the card's own data rides `_meta["keel/card"]`, read by no model: the
    # thumb (up to 3,000 B; a real chk_v3 read was 8,051 B of structuredContent with it), `card_data` on its own
    # top-level key (RI-612: the adapter's merge drops array items past the structured array's length, so 40 card
    # rows can never ride at `checks.rows`), and a list read's per-row cards (RI-610), the same length as the
    # structured `studies`, so they merge back by index. `_study_reduce` drops those row cards outright once the
    # list serves `card_data.rows` (13 §3.5: the card reads those, never both).
    # A data read's rows (`data`, and the library's items) are written whole in the text block (07 §3.2 rule 4,
    # raw values included) and ride the card for the chart card: CARDUI measured a Map's view-0 page at 12,230 B of
    # structuredContent with its 25 rows in it. The page's facts and cursor stay.
    # R4 (06 §3.5): a top row's sparkline is the thumb's own series, card data like the thumb, never the model's.
    card=frozenset({"card_summary.thumb", "card_summary.top5.rows[].spark", "card_data", "data"})
    | _LIST_ROW_CARD
    | _CHECK_ROW_CARD
    | _PLAN_CARD,
    reduce=_study_reduce,
    # D-352 (5): CARDUI measured six real fixtures over 13 §3.5's 8,000 B, 125 B of each chk_v3 read being
    # `prop_target_words: null` on every check row.
    omit_nulls=True,
    always_move_card=True,
    structured_max=8_000,
    # Least read first; each step's members move to the card (the card draws them as before), the text block is
    # untouched (built from the envelope), and the model keeps the study, its counts, links, can_run and the bars'
    # count and met.
    # Q-8999 item 4: `checks.rows_note` (one sentence saying the text lists every check row) goes first, so the
    # note never costs a study a member it kept before; `checks.rows_total` stays whatever moves.
    # Q-8999 item 5 (lane P1's finding, Q-8990 B): a row's `withheld_reason` is the only place structuredContent
    # says WHY a check has no number ("not measured" beside nothing, on the journeys' Free Check). It used to leave
    # first, with the row's raw `bar` and `op`. Those two repeat `bar_words` and still go first; the card's top rows
    # and its tiles' samples (which repeat the check rows and their `sample_words`) go next; the reason goes after.
    # AF F13: `page` (how the app groups the views, never the model's) leaves before the reason and the rows here too:
    # with level 1 off the same `next` line cost a 9-check read every check row.
    fit_steps=(
        ("checks.rows_note",),
        ("checks.rows[].bar", "checks.rows[].op"),
        ("card_summary.numbers[].sample", "card_summary.top5"),
        ("page",),
        ("checks.rows[].withheld_reason",),
        ("footing", "words", "progress"),
        ("checks.rows", "card_summary.numbers"),
    ),
    # Round L2 (I-1, L2-32; lane C2): with level 1 every check row stays (``structured_study``), so the rows go last
    # and the reason a check has no number is kept past the footing: W40's eight rows fit at 7,986 B this way, where
    # today's order moves ``withheld_reason`` first and loses it.
    # Q-10581: level 1's view rows (L2-91, ~80 B a view; a Check has 13) leave before the reasons and the rows. The
    # text block says each view by what it holds and keel_research_get(view=) reads one; a real 9-check Check read
    # (11.5 KB with Q-10361's next call) otherwise gave up every check row, so Claude Code's model read none.
    # AF F8: ``page`` (how the app groups the views, 503 B on that read) leaves after them for the same reason: the
    # ``next`` line of agent-surface-quality (565 B) put the read back over, and every check row left again.
    level1_fit_steps=(
        ("checks.rows_note",),
        ("checks.rows[].bar", "checks.rows[].op"),
        ("card_summary.numbers[].sample", "card_summary.top5"),
        ("card_summary.numbers",),
        ("footing", "words", "progress"),
        ("views.rows",),
        ("page",),
        ("checks.rows[].withheld_reason",),
        ("checks.rows",),
    ),
    # Round L2 (I-1; T41, the local warning on a level 1 study read): the study's set of configs, what was tried and
    # its families, the views that had no data, the settings a version applied (keel-api's level 1 keys, served when
    # asked), and the document a plan was built from when ``show_source`` asks for it (W11: ``source`` is the text
    # block's, so Claude Code, which reads the structured answer, never had it).
    # Q-11068: a chart or output read of a part with no results answers the study with that part's state (`part`).
    level1_structured=frozenset(
        {
            "tried",
            "config_set",
            "versions_tried_by_family",
            "no_data",
            "applied",
            "document",
            "part",
        }
    ),
    fit_exempt=frozenset({"document"}),
)

#: kind → its channel spec (spec 02 §3).
CHANNEL_MAP: dict[str, ChannelSpec] = {
    "screener": ChannelSpec(
        structured=_BASE
        | frozenset(
            {
                "view",
                "screener",
                "run",
                "in_flight",
                "headline",
                "manifest",
                "latest_top",
                "labels",
                "passing",
                "actions",
                "copy",
                # keel_screener_view(include_view_source=true), L13 §2a.3.
                "view_source",
                # A screen run spends a backtest run: the submit's counters
                # (`quota` / `quota_notice` are error-set fields), Q-3634.
                "remaining",
                # The ranked output over every coin with a value (keel-api's
                # `completed.range`, Q-3638/Q-3639): small, and the one fact
                # about the coins below the shown rows.
                "range",
                # keel_screener_view_set: the PUT's answer about the write —
                # the revision saved, the view check, the output units.
                "revision",
                "check",
                "units",
                # Plans v3 (spec 02 §C4.3a): what the coin cap kept, and its one line.
                "plan_narrowed",
                "plan_narrowed_notice",
            }
        ),
        card=frozenset({"latest", "hero", "graphs"}),
        # Level 1 (lane S2): a screen's rows by page (`rows`: columns, rows, total, cursor) and the plan's meter.
        level1_structured=frozenset({"rows", "meter"}),
    ),
    "backtest": _BACKTEST,
    "comparison": _COMPARISON,
    "strategy": _STRATEGY,
    "status": _STATUS,
    "live": _LIVE,
    "study": _STUDY,
}

#: tool → kind. The 12 markdown view tools (three kinds + status) and the
#: card-backed live tools: the monitor (spec 02 §2.2) and the two paper writes
#: (Q-7603).
KIND_BY_TOOL: dict[str, str] = {
    # Research (07 §3.3): the five view tools draw the study kind.
    "keel_research_plan": "study",
    "keel_research_run": "study",
    "keel_research_get": "study",
    "keel_research_view_set": "study",
    "keel_research_brief": "study",
    "keel_screener_run": "screener",
    "keel_screener_view": "screener",
    "keel_screener_view_set": "screener",
    "keel_backtest_run": "backtest",
    "keel_backtest_watch": "backtest",
    "keel_backtest_summarize": "backtest",
    "keel_backtest_compare": "comparison",
    "keel_strategy_get": "strategy",
    "keel_strategy_compose": "strategy",
    "keel_strategy_fork": "strategy",
    "keel_strategy_diff": "strategy",
    "keel_library_get": "strategy",
    "keel_library_fork": "strategy",
    "keel_strategy_restore": "strategy",
    "keel_account_status": "status",
    "keel_live_monitor": "live",
    # A paper run's start and its lifecycle writes draw the live card's paper
    # receipt (Q-7603; S06 §3.5.6, no new card kind), so they take the
    # monitor's registration mode: the envelope rides as structuredContent and
    # the `render` block moves to the card, leaving the text block as before.
    "keel_paper_deploy": "live",
    "keel_paper_control": "live",
}


#: Level 1 (lane D8; tool spec T16): the keys a level 1 answer adds, as lines of the TEXT block, in this order. On
#: claude.ai the text block is the only thing the model reads (``_mcp_adapter.view_tool_result``: Part C probe (e)),
#: and a view tool's text is ``view.markdown`` plus the catalogue lines, so a key that rides only in
#: ``structuredContent`` is not read there. ``(key, label, covered_by)``: ``covered_by`` names a key whose line
#: already says this one (``applied_line`` words ``applied`` and ``variation``). A key no level 1 answer carries
#: yields no line, so with level 1 off the text is today's bytes. ``series`` and ``together`` are last: long, and
#: asked for by name.
LEVEL1_TEXT_LINES: dict[str, tuple[tuple[str, str, str | None], ...]] = {
    "backtest": (
        ("applied_line", "applied", None),
        ("applied", "applied", "applied_line"),
        ("variation", "variation", "applied_line"),
        ("conditions", "conditions", None),
        ("tried", "tried", None),
        ("by_source", "by source", None),
        ("totals", "totals", None),
        ("volatility", "volatility", None),
        # Round L2 (integrator, I-1): the orders a day (L2-22).
        ("activity", "orders", None),
        ("measures", "measures", None),
        ("level1_not_read", "not read", None),
        ("fee_share", "fee share", None),
        # Round L2 (integrator, I-1): the carry in words (L2-24).
        ("funding_words", "carry", None),
        ("measure_lines", "measures defined", None),
        # Round 3c (lane R3c-C): the keys whose words the model must read (3C-25, 3C-8, 3C-26, 3C-28), and the
        # window a slice applied (3C-33), which the lane served for every account: a slice's text says it off too.
        ("window_line", "window", None),
        ("units", "units", None),
        ("repeat_of", "repeat", None),
        # D-04 (Q-2439): an identical re-run answered from the stored run, in keel-api's words.
        ("reused", "reused", None),
        ("results_url_note", "results link", None),
        ("readiness_line", "readiness", None),
        # Round 3d (integrator): a finished run's next call (3D-32, 3D-16).
        ("next_call", "next", None),
        # Round L2 (integrator, I-1): a finished run's settings (L2-90), the optional reads (L2-21 to L2-23, L2-26)
        # and, for a client that draws no card, what the answer leaves out (L2-93).
        ("settings", "settings", None),
        ("more", "more", None),
        ("left_out", "left out", None),
        ("series", "series", None),
    ),
    "comparison": (
        # agent-surface-quality (lane K2, spec 01 §3): where the comparison's conclusion is kept, with its call, is
        # the first level 1 line, not the last (report I §2.3: character 5,808 of 13,747). Fix round 3 (Q-9758).
        ("decision_home", "decision", None),
        ("comparable", "comparable", None),
        ("lined_up", "lined up", None),
        ("by_source_by_run", "by source", None),
        ("tried", "tried", None),
        # Level 3 (lane L3B, F-C1): the coins the runs trade, the words the compare card draws.
        ("coins", "coins", None),
        ("level1_not_read", "not read", None),
        ("fee_share_by_run", "fee share", None),
        # Round 3c (lane R3c-C, 3C-23, 3C-24).
        ("study_compare", "compare study", None),
        ("left_out", "left out", None),
        # Round 3d (lane D, 3D-29): said by the `comparable` line ("on purpose"), never as the warning it replaces.
        ("comparability_superseded", "superseded", "comparable"),
        # Round L2 (integrator, I-1): the optional reads (L2-57).
        ("more", "more", None),
    ),
    # Round 3b item 27 (RW-60): the strategy kind's level 1 keys. A config diff's verdict and its settings that
    # differ (`summary_text`, only beside `level`: see LEVEL1_TEXT_ONLY_WITH), a save of settings' change
    # (`variation`), the similar-strategy hint (`similar`), where a version stands (`stage`, `books`, `had_book`,
    # `family`, `parts`, from strategy get), a fork's family and what it carried, and a standing or family read that
    # failed. Each is served only while level 1 is on (strategy_diff.config_diff_wanted, strategy_compose,
    # strategy_get.standing_fields, strategy_fork.fork_family_fields).
    "strategy": (
        ("summary_text", "diff", None),
        ("variation", "variation", None),
        ("similar", "similar", None),
        ("stage", "stage", None),
        ("books", "books", None),
        ("had_book", "had a book", "books"),
        ("family", "family", None),
        ("carried", "carried", None),
        ("not_carried", "not carried", None),
        ("parts", "parts", None),
        ("standing_error", "not read", None),
        ("family_error", "not read", None),
        # Round 3b (lane R3b-H): where addresses are read, the paper slots left, the curves left out.
        ("addresses", "addresses", None),
        ("paper_slots", "paper slots", None),
        ("curves", "curves", None),
        ("readiness_line", "readiness", None),
        # Round L2 (integrator, I-1): a failed dry run's contracts (K3), what absent declarations mean (K6), a source
        # save's built_from not recorded (L2-5), a version's settings (L2-90), and a save's next call (L2-6, K3).
        ("contracts", "contracts", None),
        ("declarations_absent", "declarations", None),
        ("built_from_note", "built from", None),
        # A config diff's `settings` are the rows its `diff` line already says (beside `level`).
        ("settings", "settings", "level"),
        ("next_call", "next", None),
        # Q-10663: a save at 0 backtests left offers no backtest; the count and the reset in its place.
        ("backtests_left", "backtests left", None),
        # Fix round 3 (lane P3, Q-9757).
        ("dry_run_note", "dry run", None),
        # Q-11063: the variation runs `recent_runs` leaves out, in their served words.
        ("recent_runs_left_out", "runs left out", None),
    ),
    # Round 3b (lane R3b-H, item 32): the allowance and the paper slots.
    "status": (
        ("limits", "limits", None),
        # agent-surface-quality (lane K1): the first step of an account with no paper strategy running.
        ("first_step", "first step", None),
        # Q-10634: where things stood, the overview read a return visit opens with.
        ("left_off", "left off", None),
    ),
}

#: ``(kind, key) → a level 1 key``: a row whose key today's answer carries too, said only beside that level 1 key.
#: The step diff (level 1 off) carries `summary_text` already drawn in its view; the config diff's verdict is the same
#: key beside `level`, which only the level 1 diff serves (strategy_diff._config_diff), and its view draws no change.
LEVEL1_TEXT_ONLY_WITH: dict[tuple[str, str], str] = {("strategy", "summary_text"): "level"}

#: ``(kind, key) → members``: a block whose text line is these members joined, in order (lane C1, round L2: L2-26 left
#: the joined ``line`` out of a run's ``conditions``, which said its ``words`` and its ``first_trading_day_line``; the
#: text block, claude.ai's only channel, keeps both sentences). A block without the first member takes the usual rule.
LEVEL1_TEXT_JOINED: dict[tuple[str, str], tuple[str, ...]] = {
    ("backtest", "conditions"): ("words", "first_trading_day_line"),
}

#: The member a level 1 block says itself in, first found wins: Keel's own words, never re-worded here.
_WORDS_MEMBERS = ("line", "words", "sentence")


def _variation_text(value: Any) -> str | None:
    """R3b-int:198 (open list L1-45): a save of settings' ``variation`` in one sentence, from its served words: the
    change (``description``), then each setting named and what became of it. Compact JSON was twice as long."""
    if not isinstance(value, dict):
        return None
    parts = [str(value.get("description") or "").strip().rstrip(".")]
    if value.get("unchanged") is True:
        parts.append("the same as its base, so no version was saved")
    said = [
        f"{s.get('named')} {s.get('status')}"
        for s in value.get("settings") or []
        if isinstance(s, dict) and s.get("named") and s.get("status")
    ]
    if said:
        parts.append("settings: " + ", ".join(said))
    text = "; ".join(p for p in parts if p)
    return f"{text}." if text else None


_MATCH_WORDS = {"same_shape": "same shape", "one_part_different": "one part different"}


def _similar_text(value: Any) -> str | None:
    """R3b-int:198 (open list L1-45): the similar-strategy hint in one sentence: each strategy's reference, how it
    matches and how many settings differ, then how many of the account's strategies were looked at."""
    if not isinstance(value, dict):
        return None
    rows = []
    for item in value.get("strategies") or []:
        if not isinstance(item, dict) or not item.get("ref"):
            continue
        bits = [
            _MATCH_WORDS.get(str(item.get("match")), str(item.get("match") or "").replace("_", " "))
        ]
        if item.get("part"):
            bits.append(f"its {item['part']} differs")
        differ = item.get("settings_differ")
        if isinstance(differ, int) and not isinstance(differ, bool):
            bits.append(
                f"{differ} setting{'' if differ == 1 else 's'} differ{'s' if differ == 1 else ''}"
            )
        rows.append(f"{item['ref']} ({', '.join(b for b in bits if b)})")
    looked, bound = value.get("looked_at"), value.get("bound")
    scope = (
        f"all {looked} of the account's other strategies looked at"
        if value.get("complete") and isinstance(looked, int)
        else f"the newest {looked} of the account's other strategies looked at (at most {bound})"
        if isinstance(looked, int)
        else ""
    )
    if not rows:
        return f"None alike; {scope}." if scope else None
    return "; ".join(rows) + (f"; {scope}." if scope else ".")


def _more_text(value: Any) -> str | None:
    """agent-surface-quality (lane K2): a run's, a summary's or a compare's ``more`` as calls and what each adds
    (``_backtest_steps.more_text``), in place of compact JSON; a value it cannot word falls back to the block."""
    from ._backtest_steps import more_text

    return more_text(value)


def _volatility_text(value: Any) -> str | None:
    """agent-surface-quality (lane K2): a summary's realised volatility as its figure, measure and days
    (``_backtest_steps.volatility_text``), in place of compact JSON."""
    from ._backtest_steps import volatility_text

    return volatility_text(value)


#: ``(kind, key) → renderer``: a level 1 block said in a sentence of its own served members, where the block has no
#: words member of its own (L1-45).
LEVEL1_TEXT_RENDER: dict[tuple[str, str], Any] = {
    ("strategy", "variation"): _variation_text,
    ("strategy", "similar"): _similar_text,
    ("backtest", "more"): _more_text,
    ("comparison", "more"): _more_text,
    ("backtest", "volatility"): _volatility_text,
}


def _compact(value: Any) -> str:
    import json

    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str)


def _level1_text(value: Any) -> str | None:
    """One level 1 value as its line's text: a string as served; a block by its own words (``line``, ``words``,
    ``sentence``, or its ``lines`` joined); a list item by item, a result's id before its words; anything else as
    compact JSON (every number as served). ``None`` for an empty value."""
    if value is None or value == [] or value == {}:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        for member in _WORDS_MEMBERS:
            words = value.get(member)
            if isinstance(words, str) and words.strip():
                return words.strip()
        lines = value.get("lines")
        if isinstance(lines, list) and lines and all(isinstance(x, str) for x in lines):
            return " ".join(x.strip() for x in lines)
        return _compact(value)
    if isinstance(value, list):
        if all(isinstance(x, str) for x in value):
            return ", ".join(value)
        parts = []
        for item in value:
            text = _level1_text(item)
            if text is None:
                continue
            ref = item.get("backtest_id") if isinstance(item, dict) else None
            has_words = isinstance(item, dict) and any(
                isinstance(item.get(m), str) for m in _WORDS_MEMBERS
            )
            parts.append(f"{ref}: {text}" if ref and has_words else text)
        return "; ".join(parts) or None
    return _compact(value)


def level1_lines(envelope: Any, kind: str | None) -> list[str]:
    """The text block's level 1 lines for one success envelope of ``kind`` (:data:`LEVEL1_TEXT_LINES`), each
    ``"<label>: <text>"``. Empty for an error envelope, a kind with no level 1 lines, and every envelope a caller level
    1 is off for (none of its keys is there; a key today's answer carries too is said only beside its level 1 key,
    :data:`LEVEL1_TEXT_ONLY_WITH`). The view's own markdown already carries ``view.counts_line``."""
    rows = LEVEL1_TEXT_LINES.get(kind or "")
    if not rows or not isinstance(envelope, dict) or is_error_envelope(envelope):
        return []
    lines = []
    for key, label, covered_by in rows:
        if key not in envelope or (covered_by is not None and envelope.get(covered_by)):
            continue
        beside = LEVEL1_TEXT_ONLY_WITH.get((kind or "", key))
        if beside is not None and beside not in envelope:
            continue
        joined = LEVEL1_TEXT_JOINED.get((kind or "", key))
        value = envelope[key]
        render = LEVEL1_TEXT_RENDER.get((kind or "", key))
        if render is not None and render(value):
            text = render(value)
        elif joined and isinstance(value, dict) and isinstance(value.get(joined[0]), str):
            text = " ".join(
                str(value[m]).strip()
                for m in joined
                if isinstance(value.get(m), str) and str(value[m]).strip()
            )
        else:
            text = _level1_text(value)
        if text:
            lines.append(f"{label}: {text}")
    return lines


def kind_for_tool(tool_name: str | None) -> str | None:
    return KIND_BY_TOOL.get(tool_name or "")


def is_error_envelope(envelope: Any) -> bool:
    """A spec §13.5 error envelope (`KeelError.to_envelope`, `envelope_error`,
    the handoff): `code` + `message` + `suggested_next_action`, no `view`."""
    return (
        isinstance(envelope, dict)
        and "view" not in envelope
        and isinstance(envelope.get("code"), str)
        and "message" in envelope
        and "suggested_next_action" in envelope
    )


#: The codes a plan limit refuses with (mcp-conversion D-8, `keel.errors.QUOTA_CODES`): carried as the envelope's own
#: code, or under ``detail.code`` / ``example.code`` beside ``insufficient_entitlements`` (a quota 403, a research wall).
PLAN_LIMIT_CODES = frozenset({"quota_exhausted", "quota_cap_reached", "plan_feature_unavailable"})
#: A plan limit refused under its own code: the screen refresh floor (the plan's fastest auto-refresh, a 403), the
#: coins per screen (a 422, plans v3 spec 02 §C4.3) and the paper/live timeframe floor (a 422 wherever no tool turns
#: it into a handoff). Spec 02 §F G9: a plan limit is never a failed call.
PLAN_LIMIT_OWN_CODES = frozenset(
    {"SCREENER_REFRESH_BELOW_FLOOR", "SCREEN_COINS_OVER_PLAN", "SERVING_CLOCK_BELOW_PLAN_FLOOR"}
)


def is_plan_limit_envelope(envelope: Any) -> bool:
    """An error envelope whose refusal is a PLAN LIMIT (Q-7927): an expected outcome the person can read, not a
    failed call. The MCP adapter leaves ``isError`` off for it, so Claude's listing health badge (which counts
    ``isError: true`` results) does not read a spent allowance as a broken tool; the envelope itself, its code, words
    and "don't retry" instruction, is unchanged.

    One of: a handoff that carries a ``limit_view`` (a backtest or paper wall: a quota or the paper floor); a quota
    code as the envelope's own code; ``insufficient_entitlements`` with a quota code under ``detail`` or ``example``
    (a quota 403, a research wall); a plan-limit code of the API's own (the screen refresh floor). A scope-missing
    403, a sign-in handoff, a 404 or a 5xx stays an error."""
    if not is_error_envelope(envelope):
        return False
    code = envelope.get("code")
    if code == "handoff_required":
        return isinstance(envelope.get("limit_view"), dict)
    if code in PLAN_LIMIT_CODES or code in PLAN_LIMIT_OWN_CODES:
        return True
    if code == "insufficient_entitlements":
        for key in ("detail", "example"):
            inner = envelope.get(key)
            if isinstance(inner, dict) and inner.get("code") in PLAN_LIMIT_CODES:
                return True
    return False


#: Every code of the study validator's catalog (``libs/research/rules.py``, pinned to research spec 01 §7.2).
STUDY_CODE_PREFIX = "STUDY_"


def study_issue_codes(detail: Any) -> list[str]:
    """The study catalog codes of a refusal's error issues (``detail.issues``), in the order served, each once.
    Empty for a refusal that carries no such issue: a note (``severity`` other than ``error``) is not one."""
    issues = detail.get("issues") if isinstance(detail, dict) else None
    codes: list[str] = []
    for issue in issues if isinstance(issues, list) else []:
        if not isinstance(issue, dict) or issue.get("severity", "error") != "error":
            continue
        code = issue.get("code")
        if isinstance(code, str) and code.startswith(STUDY_CODE_PREFIX) and code not in codes:
            codes.append(code)
    return codes


def is_plan_issues_envelope(envelope: Any) -> bool:
    """A study plan the checker or the planner did not accept (research spec 14 SC-2, Q-8790): a compile that found
    issues in what the caller wrote, which is a RESULT, not a failed call, as a strategy dry run that finds issues
    is. The MCP adapter leaves ``isError`` off for it and records ``validation_ok: false`` with the issue codes
    (``_mcp_adapter.error_outcome``); the envelope, its code, its words and ``retryable`` are unchanged.

    The envelope says so itself: ``ready`` is ``false`` at its top level (stamped for a plan tool's call and
    ``keel_research_run``'s direct form by ``_research_commands.plan_not_ready``, on the MCP wire only) AND
    ``detail.issues`` carries at least one error issue of the study catalog. Both halves are required, so a
    malformed request (``usage_error``), an uncoded 422 (``validation_failed``), a plan limit and every outage are
    not this."""
    if not is_error_envelope(envelope) or envelope.get("ready") is not False:
        return False
    return bool(study_issue_codes(envelope.get("detail")))


# ── Path helpers ──────────────────────────────────────────────────────


def _split(path: str) -> list[str]:
    return path.split(".")


def _pop_path(obj: Any, parts: list[str]) -> Any:
    """Remove `parts` from `obj` (in place); return what was removed, keeping
    its original nesting (a list member returns a per-index list)."""
    if not parts or not isinstance(obj, dict):
        return None
    head, rest = parts[0], parts[1:]
    if head.endswith("[]"):
        items = obj.get(head[:-2])
        if not isinstance(items, list):
            return None
        taken = [_pop_path(item, rest) if isinstance(item, dict) else None for item in items]
        if not any(t is not None for t in taken):
            return None
        return {head[:-2]: [({} if t is None else t) for t in taken]}
    if head not in obj:
        return None
    if not rest:
        return {head: obj.pop(head)}
    inner = _pop_path(obj[head], rest)
    return None if inner is None else {head: inner}


def _merge(into: dict, extra: dict) -> None:
    """Deep, path-preserving merge (the card's own rule, host-adapter.js)."""
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(into.get(key), dict):
            _merge(into[key], value)
        elif isinstance(value, list) and isinstance(into.get(key), list):
            for index, item in enumerate(value):
                if index < len(into[key]) and isinstance(item, dict):
                    if isinstance(into[key][index], dict):
                        _merge(into[key][index], item)
        else:
            into[key] = value


def unassigned_paths(envelope: dict, kind: str) -> list[str]:
    """Top-level keys and `view.*` members no home claims (G1's subject)."""
    spec = CHANNEL_MAP[kind]
    if spec.open or is_error_envelope(envelope):
        return []
    declared = spec.structured | spec.level1_structured | spec.card | spec.drop
    tops = {p.split(".")[0].removesuffix("[]") for p in declared}
    views = {p for p in declared if p.startswith("view.")}
    missing = []
    for key in envelope:
        if key == "view":
            view = envelope["view"]
            # A bare `view` row claims the whole object (the screener spec's
            # one home for its view); only member rows are checked one by one.
            if "view" in declared:
                continue
            if isinstance(view, dict):
                for member in view:
                    if f"view.{member}" not in views and not any(
                        p.startswith(f"view.{member}[]") for p in declared
                    ):
                        missing.append(f"view.{member}")
            continue
        if key not in tops and key not in ERROR_FIELDS and key not in LEVEL1_ERROR_FIELDS:
            missing.append(key)
    return missing


def _bytes(value: Any) -> int:
    import json

    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str).encode())


def _fit(
    structured: dict,
    card: dict,
    spec: ChannelSpec,
    kind: str,
    extra_steps: tuple[tuple[str, ...], ...] = (),
) -> None:
    """MCP-FINAL S2 (13 §3.5): structuredContent past ``spec.structured_max`` (a 200-character title, its subject's
    name on every row, a linked study and a Draft) gives members to the card step by step (``spec.fit_steps``) until it
    fits; a step that moves nothing is skipped. Never raises: a call never fails on its size. Logged with what moved."""

    def measured() -> int:
        if not spec.fit_exempt:
            return _bytes(structured)
        return _bytes({k: v for k, v in structured.items() if k not in spec.fit_exempt})

    size = measured()
    if size <= spec.structured_max:
        return
    steps = spec.fit_steps
    if spec.level1_fit_steps:
        from ._toolsets import level1_on

        if level1_on():
            steps = spec.level1_fit_steps
    moved: list[str] = []
    for step in steps + extra_steps:
        for path in step:
            taken = _pop_path(structured, _split(path))
            if taken is not None:
                _merge(card, taken)
                moved.append(path)
        if measured() <= spec.structured_max:
            break
    _log.warning(
        "channel map: %s structuredContent %s B over %s B; moved %s to the card (now %s B)",
        kind, size, spec.structured_max, moved, measured(),
    )  # fmt: skip


# ── A client that draws no card (round L2, I-13: L2-31, L2-93; audit A-15, A-16) ──────────────────────────────────────

#: The one sentence a no-card answer's ``left_out`` opens with (L2-93).
NO_CARD_LEFT_OUT_LINE = (
    "This answer leaves out what only a card draws (fields), for a client that declares no MCP Apps support; a "
    "client that draws cards gets them."
)

#: L2-93: where a left-out block's facts are read, added to its words (the series read holds each day's equity).
NO_CARD_READS: dict[str, str] = {
    "curve.points": 'each day\'s equity is in the daily series: keel_backtest_summarize with series="daily"',
}

#: L2-93: the blocks whose members are kept where no other part of the answer says them (a stored metric with no
#: twin in ``summary_metrics``, ``view.metrics``, ``fee_share`` and the rest); the whole block rides the card.
_TRIMMED_BLOCKS = frozenset({"metrics_raw", "metrics_raw_a", "metrics_raw_b", "metrics_raw_by_run"})


def no_card_blocks(kind: str) -> tuple[tuple[str, str], ...]:
    """``(path, words)`` of what only a card draws in a ``kind`` answer: the CLI's compact cut of the kind's tools
    (3D-27, ``_cli_adapter.CLI_COMPACT_CUTS``), one list for both surfaces. Empty for a kind with no such list."""
    from ._cli_adapter import CLI_COMPACT_CUTS

    tool = {"backtest": "keel_backtest_run", "comparison": "keel_backtest_compare"}.get(kind)
    return CLI_COMPACT_CUTS.get(tool, ()) if tool else ()


def _leaves(value: Any) -> list[Any]:
    """Every scalar inside ``value`` (dict values and list items, recursively); a None is no fact and is skipped."""
    if isinstance(value, dict):
        return [leaf for v in value.values() for leaf in _leaves(v)]
    if isinstance(value, list):
        return [leaf for v in value for leaf in _leaves(v)]
    return [] if value is None else [value]


def _fact_key(leaf: Any) -> Any:
    """One scalar as a comparable fact: a number by its magnitude to 9 significant digits (a drawdown is served
    signed in one block and unsigned in another), a bool and a string as served."""
    if isinstance(leaf, bool) or not isinstance(leaf, (int, float)):
        return ("s", str(leaf))
    return ("n", float(f"{abs(float(leaf)):.9g}"))


def unrestated(block: Any, elsewhere: Any) -> Any:
    """``block`` (a stored-metrics dict, or a list of them) with each member left out whose every fact
    ``elsewhere`` already says (L2-93: a fact leaves only when the answer keeps it in another member). A member that
    carries any fact said nowhere else is kept whole. None when nothing is left."""
    said = {_fact_key(leaf) for leaf in _leaves(elsewhere)}
    if isinstance(block, list):
        kept_list = [unrestated(item, elsewhere) for item in block]
        return kept_list if any(item is not None for item in kept_list) else None
    if not isinstance(block, dict):
        return None if block is None or _fact_key(block) in said else block
    kept = {
        key: value
        for key, value in block.items()
        if any(_fact_key(leaf) not in said for leaf in _leaves(value))
    }
    return kept or None


def card_meta_unread() -> bool:
    """FR3 item 35 (W40-w2 Sonnet ``36``): whether this call's ``_meta["keel/card"]`` is left out of the result. True
    only on the LOCAL server for a no-card client (level 1 on, and the client's ``initialize`` declared capabilities
    without the MCP Apps extension, :func:`._toolsets.no_card_client`): such a session draws no card, and no model
    reads ``_meta``, so the card's data was bytes nobody read (17.6 KB of a 49.8 KB backtest receipt on the wire: the
    curve's points, the stored metrics, the render and view blocks).

    The hosted server keeps the card for the same reading. There the capabilities ride each request, and a claude.ai
    chat's main conversation omits the extension while it still draws the card of a tool whose listing names one
    (host-features research A12): the no-card cut moves blocks to the card exactly so that card still finds them."""
    from keel.hosting import is_hosted

    from ._toolsets import no_card_client

    return no_card_client() and not is_hosted()


def _no_card_cut(structured: dict, card: dict, kind: str) -> None:
    """L2-93 (A-16), a no-card client with level 1 on: the blocks only a card draws leave the structured answer for
    the card (where a card client that read as no-card still finds them: hosted only, the local server sends no card
    to a no-card session, :func:`card_meta_unread`), each named in ``left_out`` with where its
    facts are read; a stored-metrics block keeps the members no other part of the answer says. A compare that
    already left fields out (3C-23) keeps its own ``left_out`` and gains these."""
    left: dict[str, str] = {}
    taken_blocks: dict[str, Any] = {}
    for path, words in no_card_blocks(kind):
        taken = _pop_path(structured, _split(path))
        if taken is None:
            continue
        _merge(card, deepcopy(taken))
        if path in _TRIMMED_BLOCKS:
            taken_blocks[path] = taken[path]
        read = NO_CARD_READS.get(path)
        left[path] = f"{words}; {read}" if read else words
    for path, block in taken_blocks.items():
        kept = unrestated(block, structured)
        if kept is not None:
            structured[path] = kept
            left[path] += "; its members no other part of this answer says are kept here"
    if not left:
        return
    before = structured.get("left_out")
    if isinstance(before, dict) and isinstance(before.get("fields"), dict):
        line = before.get("line")
        structured["left_out"] = {
            **before,
            "line": f"{line} {NO_CARD_LEFT_OUT_LINE}"
            if isinstance(line, str)
            else NO_CARD_LEFT_OUT_LINE,
            "fields": {**before["fields"], **left},
        }
    else:
        structured["left_out"] = {"line": NO_CARD_LEFT_OUT_LINE, "fields": left}


def partition(
    envelope: dict,
    kind: str,
    *,
    move_card: bool | None = None,
) -> tuple[dict, dict]:
    """`(structuredContent, _meta["keel/card"])` for one envelope.

    An error envelope is structured whole, card empty (R-27). Otherwise the
    `drop` rows leave, and — when the probe arm is on — the `card` rows move
    to the card dict, keeping their original paths so the card's deep merge
    puts them back where it reads them. Off, the card dict is empty and the
    card rows stay structured. An undeclared field is structured and logged,
    never silently lost (spec 02 §3).
    """
    if kind not in CHANNEL_MAP or is_error_envelope(envelope):
        return envelope, {}
    spec = CHANNEL_MAP[kind]
    if move_card is None:
        move_card = card_meta_move()
    # I-13: a client that declared it draws no card, with level 1 on (``_toolsets.no_card_client``); every other
    # caller's answer is today's.
    no_card = False
    if kind in ("study", "backtest", "comparison"):
        from ._toolsets import no_card_client

        no_card = no_card_client()
    # L2-31: for that client a data page's rows stay in the structured answer (the last thing a fit moves).
    card_rows = (
        spec.card - {"data"} - _LIST_ROW_NO_CARD_KEPT if no_card and kind == "study" else spec.card
    )
    extra_steps: tuple[tuple[str, ...], ...] = (("data",),) if no_card and kind == "study" else ()
    structured = deepcopy(envelope)
    if spec.reduce is not None:
        structured = spec.reduce(structured)
    for path in sorted(spec.drop):
        _pop_path(structured, _split(path))
    card: dict = {}
    if move_card or spec.always_move_card:
        for path in sorted(card_rows):
            predicate = spec.conditional_card.get(path)
            if predicate is not None and predicate(envelope):
                continue
            taken = _pop_path(structured, _split(path))
            if taken is not None:
                _merge(card, taken)
    elif spec.level1_card:
        from ._toolsets import level1_on

        if level1_on():
            for path in sorted(spec.level1_card):
                taken = _pop_path(structured, _split(path))
                if taken is not None:
                    _merge(card, taken)
    if no_card and kind == "study" and "data" in structured:
        from ._research_view import no_card_data

        # each row trimmed to its axes, values and reference; the facts without what the rows restate (lane C2)
        structured = no_card_data(structured)
    elif no_card and kind in ("backtest", "comparison"):
        _no_card_cut(structured, card, kind)
    if spec.omit_nulls:
        structured = _without_nulls(structured)
    if spec.structured_max:
        _fit(structured, card, spec, kind, extra_steps)
    if not spec.open:
        for path in unassigned_paths(structured, kind):
            _log.warning("channel map: %s field %r has no declared home", kind, path)
    return structured, card
