"""Read owned, followed or curated screens without scheduling work."""

# grounded-in: reference/screener.md; reference/view_language.md;
# system/tool_usage.md — stored evidence, exact preview pins, separate views.

from keel.api_path import seg

from . import _toolsets
from ._base import listed_schema
from ._screener_commands import B, lines_result, register_command
from .screener_refresh import cadence_words


REQUIRED_ACTION = "strategy.read"


def _handler(args, ctx):
    client = ctx.get_client()
    scope = args.get("scope") or (
        "following" if args.get("following") else "keel" if args.get("keel") else None
    )
    result = {}
    lines = []
    if scope in (None, "mine"):
        result["mine"] = client.get("/v1/strategies", kind="screener")
        rows = _rows(result["mine"])
        lines += ["Your screens:"] + [mine_line(client, row) for row in rows] if rows else []
    copyable = False
    if scope in (None, "following"):
        result["following"] = client.get("/v1/screen-follows")
        rows = _rows(result["following"])
        lines += ["Following:"] + [following_line(row) for row in rows] if rows else []
        copyable = copyable or bool(rows)
    if scope == "keel":
        result["keel"] = _without_thumbs(client.get_public("/public/screeners"))
        rows = _rows(result["keel"])
        lines += ["Keel's screens:"] + [keel_line(row) for row in rows] if rows else []
        copyable = copyable or bool(rows)
    if copyable:
        lines.append(COPY_LINE)
    if _toolsets.level1_on() and not _toolsets.is_listed_profile():
        result = without_internals(result)
    if not lines:
        lines, nxt = empty_list_next(scope)
        if nxt is not None:
            result["next_call"] = nxt
    return lines_result(result, lines)


#: Q-10966: what a list that finds no screen held, by scope.
_HELD = {
    None: "holds no screen and follows none",
    "mine": "holds no screen yet",
    "following": "follows no screen",
}


def empty_list_next(scope):
    """Q-10966: what a list that finds no screen says, and the call it names (level 1 on; off, today's "No screens.").

    "No screens." alone left the agent no next step. A screen runs from its file (`keel_screener_run` with `source`),
    and Keel's curated screens are their own scope, each copied into the account with `keel_strategy_fork` by its
    `share_id`. Said as facts (QD-103); the next call is Keel's screens, through ``answer_next_call`` (a tool this
    surface lists, level 1 on)."""
    from ._handoff import answer_next_call
    from ._surface_hints import tool_ref, usage_hint

    if not _toolsets.level1_on():
        return ["No screens."], None
    # The hints are bound first: a quote of the f-string's own kind inside it parses on 3.12+ only (CI runs 3.11).
    source_arg = usage_hint("`--source-file`", "`source`")
    scope_arg = usage_hint("`--scope keel`", '`scope="keel"`')
    run = (
        f"{tool_ref('keel_screener_run')} runs one from its source, a Keel file with `Outputs(...)` in place of "
        f"`Execution(...)` ({source_arg})"
    )
    if scope == "keel":
        return [f"Keel lists no curated screens now. {run}."], None
    keel = (
        f"{tool_ref('keel_screener_list')} with {scope_arg} lists Keel's screens, which "
        f"{tool_ref('keel_strategy_fork')} copies into the account by `share_id`"
    )
    nxt = answer_next_call(
        "keel_screener_list",
        {"scope": "keel"},
        "Keel's curated screens, each with the share_id a copy takes.",
    )
    return [f"This account {_HELD.get(scope, _HELD[None])}. {run}; {keel}."], nxt


#: 3D-23: what a screen row carries beyond the listed deny-list that is no fact about the screen.
SCREEN_INTERNAL_KEYS = frozenset({"library_source_hash"})


def _is_cron(value):
    return isinstance(value, str) and value.strip().lower().startswith("cron(")


def without_internals(value):
    """3D-23 (level 1, CLI and local server; the listed profile is projected on its own): the rows without the
    storage key, org, content hashes and the rest of ``LISTED_INTERNAL_KEYS``, at every depth, and without a cron
    string. The lines are built from the rows first; the ids a row is named by stay."""
    from ._listed_projection import LISTED_INTERNAL_KEYS

    keys = LISTED_INTERNAL_KEYS | SCREEN_INTERNAL_KEYS
    if isinstance(value, dict):
        return {
            k: without_internals(v) for k, v in value.items() if k not in keys and not _is_cron(v)
        }
    if isinstance(value, list):
        return [without_internals(v) for v in value]
    return value


#: How a followed or Keel screen becomes the caller's own (Q-8395): the one call every surface has (a host lists
#: it; the CLI's is `keel strategy fork`). Said once, under the rows it applies to (each ends in its `share_id`).
COPY_LINE = 'To make one your own: keel_strategy_fork(source="<its share_id>").'


#: Card-only fields of a curated row: the thumbnail series (12 coins x 60
#: values per screen) and its image. The list draws no card, so they reach
#: no one; on a text host they were most of the result (Q-3634).
CARD_ONLY = frozenset({"thumb", "card_url"})


def _without_thumbs(page):
    if isinstance(page, dict):
        return {k: _without_thumbs(v) if k == "items" else v for k, v in page.items()}
    if isinstance(page, list):
        return [
            {k: v for k, v in row.items() if k not in CARD_ONLY} if isinstance(row, dict) else row
            for row in page
        ]
    return page


def _rows(page):
    if isinstance(page, list):
        return page
    if isinstance(page, dict):
        for key in ("items", "data", "screens"):
            if isinstance(page.get(key), list):
                return page[key]
    return []


def mine_line(client, row):
    """§D1.7: ``{name} v{n} · {visibility} · {auto-refresh state} · {share url | —}``."""
    sid = row.get("strategy_id") or row.get("id")
    shares = (client.get("/v1/screener-shares", strategy_id=sid) or {}).get("items", [])
    share = shares[0] if shares else None
    refresh = client.get(f"/v1/screeners/{seg(sid)}/refresh") or {}
    schedule = refresh.get("schedule") or {}
    # 3C-10: how often it refreshes is the plan-fitted pace when the plan holds it slower than the screen's clock
    # (the refresh answer's own rule, `screener_refresh.refresh_lines`); `cadence_minutes` is the screen's clock.
    fitted = refresh.get("plan_fitted") if isinstance(refresh.get("plan_fitted"), dict) else {}
    state = (
        "auto-refresh "
        + cadence_words(fitted.get("refresh_minutes") or schedule.get("cadence_minutes"))
        if refresh.get("enabled")
        else "auto-refresh off"
    )
    visibility = ((share or {}).get("disclosure") or {}).get("visibility") or "private"
    version = row.get("current_sequence")
    name = row.get("name") + (f" v{version}" if version else "")
    about = f" · {row['description']}" if row.get("description") else ""
    return (
        f"{name}{about} · {visibility.capitalize()} · {state} · "
        f"{(share or {}).get('url') or '—'} · {sid}"
    )


def following_line(row):
    """§D1.7 Following rows: status, its date, the notice and a community copy."""
    parts = [row.get("title") or row.get("share_id"), row.get("status")]
    if row.get("status_at"):
        parts.append(str(row["status_at"])[:10])
    line = " · ".join(str(p) for p in parts if p)
    if row.get("notice"):
        line += f" · {row['notice']}"
    if row.get("community_share_id"):
        line += f" · community copy: {row['community_share_id']}"
    published = row.get("version")
    if isinstance(published, int) and not isinstance(published, bool):
        # 3C-21: the row's `version` counts the share's publications (screeners.shares.publication) and
        # `compute_revision` its computes; neither is the screen's own version that keel_screener_view shows.
        computes = row.get("compute_revision")
        line += f" · published {published} time{'' if published == 1 else 's'}"
        if isinstance(computes, int) and not isinstance(computes, bool):
            line += f", computed {computes} time{'' if computes == 1 else 's'}"
        line += " (not the screen's version: keel_screener_view shows that)"
    line += f" · {row.get('url') or '—'}"
    return line + (f" · {row['share_id']}" if row.get("title") and row.get("share_id") else "")


def keel_line(row):
    """§D1.7 keel rows: ``{title} · {sentence} · {clock_words} · {headline} · {url}``."""
    headline = row.get("headline")
    if isinstance(headline, dict):
        headline = (
            f"{headline.get('passing')} of {headline.get('of')} pass"
            if headline.get("passing") is not None
            else None
        )
    parts = [
        row.get("title"),
        row.get("sentence"),
        row.get("clock_words"),
        headline,
        row.get("url"),
        row.get("share_id"),
    ]
    return " · ".join(str(p) for p in parts if p)


DESCRIPTION = (
    "List screens: your own and the ones you follow (the default), or one `scope`: `mine`, "
    "`following` or Keel's curated `keel`. Each row gives the name, version or status, "
    "auto-refresh, link, and the id `keel_screener_view` takes. It starts no run."
)
#: Level 1, the hosted connector (the copy every account is served, QD-115): one text for every host
#: (agent-surface-quality spec 01 §3, lane K3; ASQ-18). It says the person's question, when the tool applies and
#: what it is not for, and keeps every name the reviewed copies carry. Each line's source: handoffs/K3.md.
_LISTED_LEVEL1_SCREENER_LIST = (
    "Lists the screens on this account, the ones it follows and Keel's own, each with the `strategy_id` "
    "the other screen tools take, and the total count. Use this when the person asks which screens there "
    "are or names a screen they already have. With no `scope` it lists the account's own and followed "
    "screens; `scope` picks one group: `mine`, `following` or Keel's curated `keel`. Not for running one "
    "(`keel_screener_run`) or reading its results (`keel_screener_view`). It starts no run."
)
SCOPE = {
    "type": "string",
    "enum": ["mine", "following", "keel"],
    "description": "One group only; omitted, your own and followed screens.",
}
TOOL = register_command(
    "screener_list",
    ("screener", "list"),
    DESCRIPTION,
    {"scope": SCOPE, "following": B, "keel": B},
    [],
    REQUIRED_ACTION,
    _handler,
    read=True,
    idempotent=True,
    title="List Screens",
    listed_level1_description=_LISTED_LEVEL1_SCREENER_LIST,
    level1_description=_LISTED_LEVEL1_SCREENER_LIST,
    listed_input_schema=listed_schema(
        "keel_screener_list",
        {"type": "object", "properties": {"scope": SCOPE, "following": B, "keel": B}},
    ),
)
