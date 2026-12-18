"""What a LISTED result keeps of keel-api's rows (Q-2268, round 3).

OpenAI's app review asks a directory connector to "remove … telemetry/internal
identifiers (… internal account IDs …)" from what the model receives. keel-api
rows carry storage and tenancy plumbing — the org id, an exchange-account id,
a config id, storage keys, content hashes, the component lock — beside the
facts a user asked for. On the listed profile each tool that passes such a
row through returns an ALLOW-LISTED projection of it instead; the CLI and the
local server keep the whole row (their callers script against it).

Allow-lists rather than deny-lists wherever the row has a schema: a field
keel-api adds tomorrow stays off the listed surface until someone names it
here. The one deny-list (:data:`LISTED_INTERNAL_KEYS`) is for the live views
whose payloads vary by view; it is applied recursively and only on listed.

Every list here was checked against what the cards read
(`keel/widgets/assets/card-*.js`): a field a card draws is kept.
"""

from __future__ import annotations

from typing import Any, Iterable


#: `keel_strategy_get.metadata` on listed — the strategy's own facts, its
#: version, its evidence summary and whether it is running. Not kept: the
#: org id, storage key, source / lock / library hashes, the component lock,
#: the deployment id and schedule, the library import id and the in-app
#: journey projection. `metadata.graph` and `metadata.source` are not kept
#: either — `view` carries the structure and `include_source` the source.
LISTED_STRATEGY_METADATA_FIELDS: tuple[str, ...] = (
    "strategy_id",
    "id",
    "name",
    "strategy_name",
    "description",
    "status",
    "visibility",
    "tags",
    "fork_count",
    "forked_from_name",
    "library_entry_name",
    "library_source_slug",
    "created_at",
    "updated_at",
    "current_sequence",
    "head_commit_id",
    "compilation_error",
    "validation",
    # The pinned components that are deprecated, derived by keel-api from the
    # HEAD lock (position-layer spec 04-R24): component, version, known issue
    # and replacement text — agent context for the upgrade (D-29), no hash.
    "deprecations",
    "deployed_sequence",
    "deployed_version_string",
    "deployed_at",
    "backtest_state",
    "backtest_run_count",
    # The strategy card's evidence fallback (`evidenceFromMeta`).
    "latest_backtest_id",
    "latest_backtest_metrics",
    "latest_backtest_sequence",
    "latest_backtest_start_date",
    "latest_backtest_end_date",
    "latest_backtest_sub_window",
)

#: One version row on listed (`keel_strategy_get include_versions=true`,
#: `keel_strategy_history`): the same facts the history tool returns —
#: never keel-api's `meta` blob, the source hash or the raw client /
#: auth-surface provenance (the rendered `modified_via` sentence carries it).
LISTED_VERSION_FIELDS: tuple[str, ...] = (
    "sequence_number",
    "commit_id",
    "parent_id",
    "message",
    "created_at",
    "tags",
    "modified_via",
)

#: `keel_strategy_get include_source=true` on listed: the text and which
#: version it is — not its source hash or component lock.
LISTED_SOURCE_FIELDS: tuple[str, ...] = ("source", "sequence_number", "commit_id")

#: One note row on listed (`keel_strategy_notes_read`): keel-api's
#: `StrategyMemoryItem` minus the conversation id.
LISTED_NOTE_FIELDS: tuple[str, ...] = (
    "memory_id",
    "id",
    "strategy_id",
    "memory_type",
    "content",
    "note",
    "written_by_role",
    "role",
    "created_at",
)

#: One Library variant on listed (`keel_library_get`): keel-api's
#: `LibraryVariantSummary`.
LISTED_LIBRARY_VARIANT_FIELDS: tuple[str, ...] = (
    "variant_id",
    "label",
    "name",
    "params",
    "metrics",
    "is_default",
    "publishable",
    "forkable",
    "failure_reason",
    "equity_curve",
)

#: One deployment row on listed (`keel_live_monitor` overview, and each row
#: of the portfolio summary): keel-api's `DeploymentResponse` /
#: `DeploymentSummary` minus the org id, exchange-account id, config id,
#: storage key, source hash and the raw tranching block. Every field the
#: live card draws is here (`card-live.js`: name, status, version, schedule,
#: execution style, pause provenance, P&L, position count, warnings).
LISTED_DEPLOYMENT_FIELDS: tuple[str, ...] = (
    "deployment_id",
    "id",
    "strategy_id",
    "name",
    "strategy_name",
    "status",
    "schedule",
    "deployed_at",
    "stopped_at",
    "created_at",
    "updated_at",
    "deployed_commit_id",
    "deployed_version_string",
    "total_pnl",
    "position_count",
    "universe_warnings",
    "account_warnings",
    "execution_style",
    "paused_reason",
    "paused_at",
    "money_freshness",
    # Q-9186 (open list L1-21): a held, settled, winding-down or capped market's banner (hip3-markets S05 §5.8.1),
    # the server's own sentence in `detail`; absent when there is nothing to say, so most rows are unchanged.
    "market_conditions",
)

#: What the paper build adds to a deployment row that the listed connector
#: shows only with ``KEEL_LISTED_PAPER`` on (paper-trading-v2 S06 §3.5.1,
#: §3.5.3-3.5.4; R-60, PT2-28): the venue block and the health and graduation
#: fields. While the flag is off the row is exactly
#: :data:`LISTED_DEPLOYMENT_FIELDS`, HEAD's allow-list.
LISTED_PAPER_DEPLOYMENT_FIELDS: tuple[str, ...] = (
    "venue",
    "health",
    "health_detail",
    "graduation",
)

#: Keys the paper build adds to keel-api's live payloads (S01 IC-01-9), removed
#: from every listed live result while ``KEEL_LISTED_PAPER`` is off so a HEAD
#: call returns HEAD's bytes (S06 §3.5.1, PT2-28): the venue block every
#: deployment read carries, the trades rows' fill disclosures, and the class a
#: money aggregate echoes (S01 §3.10). Removed from the payload and from each
#: row it lists, NEVER from a nested object: an execution receipt's
#: ``source_cutoff.venue`` (``libs/db/models/trading.py``) is HEAD data.
LISTED_PAPER_ADDED_KEYS: frozenset[str] = frozenset(
    {"venue", "disclosure_mid", "disclosure_inception", "capital_class"}
)


#: What level 1 adds to a deployment row, kept on listed only while level 1 is
#: on for the caller and its service lists ``books_return`` (quant-direction-
#: and-plans lane D8; lane K, Q-9651): the all-books row's return including
#: open positions (``include=book_return``), beside ``total_pnl``, which is
#: realised only. Every member is the service's copy of the single-book equity
#: read; it names no account, key or hash.
LISTED_LEVEL1_DEPLOYMENT_FIELDS: tuple[str, ...] = ("book_return",)

#: The capability the all-books return is asked under (``live_monitor``).
_BOOKS_RETURN_CAPABILITY = "books_return"


def listed_deployment_fields(*, paper: bool) -> tuple[str, ...]:
    """The listed deployment-row allow-list: HEAD's, plus the paper fields
    only when the listed flag is on, plus level 1's only while level 1 is on
    for the caller (off, HEAD's tuple exactly)."""
    from ._toolsets import level1_on

    fields = LISTED_DEPLOYMENT_FIELDS + (LISTED_PAPER_DEPLOYMENT_FIELDS if paper else ())
    if level1_on(_BOOKS_RETURN_CAPABILITY):
        fields += LISTED_LEVEL1_DEPLOYMENT_FIELDS
    return fields


def strip_paper_added(value: Any) -> Any:
    """``value`` without :data:`LISTED_PAPER_ADDED_KEYS` on the payload and on
    each row it lists; nested objects are left exactly as they are."""

    def row(r: Any) -> Any:
        if not isinstance(r, dict):
            return r
        return {k: v for k, v in r.items() if k not in LISTED_PAPER_ADDED_KEYS}

    if isinstance(value, list):
        return [row(r) for r in value]
    if not isinstance(value, dict):
        return value
    out = row(value)
    return {k: ([row(r) for r in v] if isinstance(v, list) else v) for k, v in out.items()}


#: Keys no listed live result carries at any depth: tenancy, exchange-account
#: and storage identifiers, content hashes, request telemetry, contact and
#: credential material. The live views' payloads differ per view (orders,
#: trades, funding, executions …), so these are removed recursively.
LISTED_INTERNAL_KEYS: frozenset[str] = frozenset(
    {
        "org_id",
        "owner_id",
        "created_by",
        "principal_id",
        "user_id",
        "account_id",
        "config_id",
        "source_hash",
        "head_source_hash",
        "lock_hash",
        "component_lock",
        "s3_key",
        "artifact_s3_key",
        "storage_key",
        "session_id",
        "request_id",
        "trace_id",
        "internal_url",
        "email",
        "posthog_distinct_id",
        "wallet_address",
        "agent_address",
        "api_key",
        "source_conversation_id",
        "conversation_id",
        "client_name",
        "auth_surface",
        "upgrade_url",
        "manage_url",
        "tranching",
    }
)


def pick(row: Any, fields: Iterable[str]) -> Any:
    """`row` reduced to `fields`, in their order; a non-dict passes through."""
    if not isinstance(row, dict):
        return row
    return {k: row[k] for k in fields if k in row}


def scrub(value: Any, keys: frozenset[str] = LISTED_INTERNAL_KEYS) -> Any:
    """`value` with every dict key in `keys` removed, at every depth."""
    if isinstance(value, dict):
        return {k: scrub(v, keys) for k, v in value.items() if k not in keys}
    if isinstance(value, list):
        return [scrub(v, keys) for v in value]
    return value


def listed_strategy_metadata(meta: Any) -> Any:
    """`keel_strategy_get.metadata` on listed — plus `is_live`, the one fact
    the dropped `deployment_id` carried for the card (its Live chip)."""
    if not isinstance(meta, dict):
        return meta
    out = pick(meta, LISTED_STRATEGY_METADATA_FIELDS)
    out["is_live"] = bool(meta.get("deployment_id"))
    return out


def listed_live_data(view: str, data: Any, *, paper: bool = False) -> Any:
    """One `keel_live_monitor` payload on listed: a deployment row is
    allow-listed (the overview, and each portfolio row); everything else is
    scrubbed of :data:`LISTED_INTERNAL_KEYS`. ``paper`` is the listed flag
    (S06 §3.4.2): off, the row is HEAD's allow-list and every payload loses
    :data:`LISTED_PAPER_ADDED_KEYS`; on, the row gains the paper fields and
    the added keys stay."""
    fields = listed_deployment_fields(paper=paper)
    if view == "overview" and isinstance(data, dict):
        return pick(data, fields)
    out = scrub(data)
    if not paper:
        out = strip_paper_added(out)
    if view == "portfolio" and isinstance(out, dict):
        rows = out.get("deployments")
        if isinstance(rows, list):
            out["deployments"] = [pick(r, fields) for r in rows]
    return out


def listed_fee_strings(value: Any) -> Any:
    """``value`` (one result envelope, as parsed JSON) with every string VALUE in the listed connector's fee words.

    Q-11066: D-12 keeps "builder fee" off the listed surface (the G4 commerce scan). The text path names the fee by
    the owner's neutral name where it renders a line (``_toolsets.served_fee_words``, Q-10985); keel-api's raw fields
    (a paper book's ``fees.test_is``, a Side by side read's ``facts.footing_words``, any field served later) ride the
    structured content as served, so the adapter passes every string of a listed result through the SAME swap,
    ``pipeline_engine.backtest_config.listed_fee_words``, once (``_mcp_adapter.listed_fee_envelope``).

    Exact and narrow: only string values change, and only by that one phrase map (``BUILDER_FEE`` named ``KEEL_FEE``,
    a phrase with a space and an apostrophe that no id carries). Keys, numbers, booleans and nulls are returned as
    they came, and a dict keeps its key order.
    """
    from pipeline_engine.backtest_config import listed_fee_words

    if isinstance(value, str):
        return listed_fee_words(value)
    if isinstance(value, dict):
        return {key: listed_fee_strings(item) for key, item in value.items()}
    if isinstance(value, list):
        return [listed_fee_strings(item) for item in value]
    return value


__all__ = [
    "LISTED_DEPLOYMENT_FIELDS",
    "LISTED_INTERNAL_KEYS",
    "LISTED_LEVEL1_DEPLOYMENT_FIELDS",
    "LISTED_LIBRARY_VARIANT_FIELDS",
    "LISTED_NOTE_FIELDS",
    "LISTED_PAPER_ADDED_KEYS",
    "LISTED_PAPER_DEPLOYMENT_FIELDS",
    "LISTED_SOURCE_FIELDS",
    "LISTED_STRATEGY_METADATA_FIELDS",
    "LISTED_VERSION_FIELDS",
    "listed_deployment_fields",
    "listed_fee_strings",
    "listed_live_data",
    "listed_strategy_metadata",
    "pick",
    "scrub",
    "strip_paper_added",
]
