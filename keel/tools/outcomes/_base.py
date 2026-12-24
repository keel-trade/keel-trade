"""Shared infrastructure for outcome tools — CLI and MCP both bind here.

Per `projects/agent-v2/03-ideal-experience-spec.md` §4 + §12 + §13:

- One outcome-tool surface across CLI and MCP (the table in §4 is the
  canonical inventory).
- Standard return shape with authenticated `hero_url` by default and
  `share_url=None` until explicit `keel_share_create`.
- Standard error envelope (§13.5 mandatory 5-field shape).
- `KEEL_TOOLSETS` env scopes which tools load at MCP startup.
"""

from __future__ import annotations

import functools
import itertools
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Callable, Literal

from ._toolsets import (
    LEVEL1_INPUT_KEY,
    Level1,
    declare_level1,
    known_level1_capability,
    with_paper_toolset,
)


Toolset = Literal[
    "always",
    "read-only",
    "backtest",
    "share",
    "live-read",
    "live-write",
    "live",  # deprecated KEEL_TOOLSETS alias, retained for config compatibility
    "paper",  # loads only while the paper SDK is released (S06 §3.3, PT2-28)
]


#: The hosted server's per-tool rate tier (Q-6789, research-lab spec 07 §5.2).
#: mcp-server maps each to a ``rate_limiter`` tier: ``read`` → MCP_AGENT,
#: ``mutation`` → MUTATION, ``backtest`` → BACKTEST, ``live`` → MUTATION.
RateTierName = Literal["read", "mutation", "backtest", "live"]
RATE_TIERS: frozenset[str] = frozenset({"read", "mutation", "backtest", "live"})


def _default_app_url() -> str:
    """The context's app origin when none is named (3C-34). Local surfaces (the CLI, ``keel mcp serve``): the
    configured API's app twin, ``KEEL_APP_URL`` first (``keel.config.configured_app_origin``), so a CLI or local
    server pointed at staging links staging, where this default linked production; the production API, or no
    configuration, reads today's host. A hosted server keeps today's default: its adapter names ``KEEL_APP_URL``,
    which its settings require, on every context it makes."""
    from keel.config import DEFAULT_APP_URL, configured_app_origin
    from keel.hosting import is_hosted

    return DEFAULT_APP_URL if is_hosted() else configured_app_origin()


@dataclass
class ToolContext:
    """Per-call context passed to every outcome handler.

    Handlers stay decoupled from "am I being called from CLI or MCP" —
    they read `is_tty` to know whether to lean human (CLI in a terminal)
    or structured (everywhere else), but otherwise behave identically.
    """

    api_client: Any | None = None
    workspace: Any | None = None
    is_tty: bool = False
    toolsets: frozenset[str] = field(default_factory=frozenset)
    dry_run: bool = False
    #: The arguments are a model's (an MCP tool call), not a person's command: they may not widen a setting.
    model_call: bool = False
    app_url: str = field(default_factory=_default_app_url)
    share_url_root: str = "https://usekeel.io/share"

    def get_client(self):
        """Lazily construct a KeelClient if one wasn't supplied."""
        if self.api_client is None:
            from keel.client import KeelClient

            self.api_client = KeelClient()
        return self.api_client


@dataclass
class OutcomeResult:
    """Standard return shape across every outcome tool.

    Per spec §5: `hero_url` is the authenticated app link by default;
    `share_url` is `None` until the user explicitly calls
    `keel_share_create`. `resource_uri` points at a `keel://...` resource
    when one is available (lazy fetch, no startup token cost).
    """

    run_id: str | None = None
    hero_url: str | None = None
    share_url: str | None = None
    summary_metrics: dict | None = None
    resource_uri: str | None = None
    extra: dict = field(default_factory=dict)

    def to_envelope(self) -> dict:
        """Serialize to the wire envelope. Drops None fields except
        `share_url`, which stays explicit (`null`) so callers see the
        deliberate "this is private until you publish" signal.

        `url_line` (spec 06 R2/R4): every result that carries a
        canonical URL also carries it as one plain text line, so every
        surface — widget or not — can show a clickable link without
        parsing the envelope. Handlers with no hero/share URL may set
        their own `url_line` via `extra` (e.g. a preview whose only
        link is a handoff URL)."""
        envelope: dict = {"share_url": self.share_url}
        if self.run_id is not None:
            envelope["run_id"] = self.run_id
        if self.hero_url is not None:
            envelope["hero_url"] = self.hero_url
        _canonical_url = self.hero_url or self.share_url
        if _canonical_url is not None:
            envelope["url_line"] = f"View in Keel: {_canonical_url}"
        if self.summary_metrics is not None:
            envelope["summary_metrics"] = self.summary_metrics
        if self.resource_uri is not None:
            envelope["resource_uri"] = self.resource_uri
        for k, v in self.extra.items():
            if k in envelope:
                continue  # never let extra clobber a contractual field
            envelope[k] = v
        return envelope


def envelope_error(
    code: str,
    message: str,
    what_was_expected: str,
    example: dict,
    suggested_next_action: dict,
) -> dict:
    """Spec §13.5 mandatory 5-field error envelope.

    Every outcome handler emits errors through this helper so the agent
    surface stays predictable. The legacy `KeelError.to_dict()` shape
    is kept on the existing exception classes for backward compat; new
    handlers go through this envelope.
    """
    return {
        "code": code,
        "message": message,
        "what_was_expected": what_was_expected,
        "example": example,
        "suggested_next_action": suggested_next_action,
    }


def normalize_input_schema(schema: dict) -> dict:
    """Return a top-level strict copy of an outcome input schema.

    Outcome schemas are the contract shared by CLI docs, MCP tools/list,
    and tests. Keep the top-level object closed so agents get a clear
    list of accepted argument names. Nested pass-through objects remain
    intentionally untouched until the individual tool models them.
    """
    normalized = deepcopy(schema)
    if normalized.get("type") == "object":
        normalized.setdefault("properties", {})
        normalized.setdefault("required", [])
        normalized["additionalProperties"] = False
    return normalized


#: The parameters a listed registration OMITS from its input schema (R-8,
#: agent-surface-cleanup specs 01 §2.5 and 03 §2.8) — dotted paths, a
#: nested one reached through `properties`. The hosted listed server is
#: file-free and carries no live-write tools, so these are parameters a
#: listed caller can never use (`source_file`, write-through) or that
#: read as a scare number with no effect on sizing (`config.leverage`, the
#: account margin cap; `config.initial_capital`, the deprecated alias of
#: `init_cash`). Everything else is copy-only: names, types, enums,
#: defaults and `required` match the shared schema, save the one declared
#: exception below (`LISTED_REQUIRED_ADDITIONS`)
#: (tests/test_server_profiles.py reads THIS table).
#: What a strategy name is (Q-1897, R4): an agent titled a strategy
#: "Alex $5k — Momentum + Funding", putting the user's first name into a
#: name shown on every list and share. One sentence, appended to the `name`
#: parameter of every tool that names a strategy (compose, fork, library
#: fork), so the three never drift.
STRATEGY_NAME_FACT = (
    "It names the strategy — its market, thesis or method (e.g. `HYPE MACD "
    "trend`) — and is shown wherever the strategy is listed; the user's own "
    "name or account belongs to the account, not to a strategy name."
)


#: 2026-10-01 (Q-2080): `commit_id` leaves keel_backtest_run's listed schema
#: (`version` is the one selector there and takes a commit id too);
#: `target_workspace_id` leaves keel_strategy_fork's (the share-link route
#: never reads it, and the hosted server has no workspace); `role` leaves
#: keel_strategy_notes_add's (a connector's note is the agent's);
#: `permission` leaves keel_share_create's (derived from `include_source`).
LISTED_SCHEMA_OMISSIONS: dict[str, frozenset[str]] = {
    "keel_screener_run": frozenset({"source_file"}),
    # The two booleans are the CLI's spelling of `scope`; the listed schema
    # keeps the one `scope` enum (a frozen catalog that sends them is dropped).
    "keel_screener_list": frozenset({"following", "keel"}),
    "keel_strategy_compose": frozenset({"source_file"}),
    "keel_backtest_run": frozenset(
        {"auto_push", "push_message", "commit_id", "config.leverage", "config.initial_capital"}
    ),
    "keel_strategy_fork": frozenset({"target_workspace_id"}),
    "keel_strategy_notes_add": frozenset({"role"}),
    # Research 07 §2.2: the listed schema of keel_share_create does not change;
    # a hosted agent shares a study through keel_app_link.
    "keel_share_create": frozenset({"views", "show_author"}),
}


#: Inputs of the CLI and the local server that a listed host never publishes and REFUSES (agentic-finance):
#: ``funding`` says what pays for a call, which no listed host may talk about (ASQ-7 to ASQ-15). Not a
#: :data:`LISTED_SCHEMA_OMISSIONS` row: those are dropped, and a dropped ``funding`` would run the call on a source
#: the caller did not choose. It is refused as any unknown argument is.
LISTED_REFUSED_ARGUMENTS: dict[str, frozenset[str]] = {
    "keel_indicator_screen": frozenset({"funding"}),
    "keel_backtest_run": frozenset({"funding"}),
    "keel_paper_deploy": frozenset({"funding"}),
    "keel_research_run": frozenset({"funding"}),
}


#: Research 00 §H14 (07 §8.5, D-20): the four listed Screens descriptions in
#: the first-sentence form, served ONLY while the request serves Research
#: (`_toolsets.research_served()`); otherwise the listed surface publishes each
#: tool's listed copy byte for byte. Screens' share of F4 shrinks so the three
#: research tools fit inside 15,000 / 17,000 characters.
LISTED_RESEARCH_COPY: dict[str, str] = {
    "keel_screener_run": (
        "Ranks coins now: runs a screen by id or unsaved source and returns its ranked outputs "
        "at the last closed bar. Use when the user asks which coins rank highest or lowest "
        "now; not for a strategy backtest (keel_backtest_run)."
    ),
    "keel_screener_view": (
        "Reads a screen's latest results, from its newest completed run or one in flight; "
        "include_view_source returns the view for keel_screener_view_set. Use when the user "
        "asks to see them; not for running it (keel_screener_run)."
    ),
    "keel_screener_view_set": (
        "Changes how a screen shows its outputs (a filter, sort, title or top-N) and saves the "
        "whole view as a new revision; needs expected_revision. Use when the user asks for "
        "that; not for what it computes (keel_strategy_compose)."
    ),
    "keel_screener_list": (
        "Lists the user's screens, those they follow and Keel's, with the strategy_id the other "
        "screen tools take and the total count. Use when the user asks which screens there are; "
        "not for running one (keel_screener_run)."
    ),
    # WL-AG-06: every research answer's fallback call is keel_app_link, so with Research served it names studies.
    "keel_app_link": (
        "Returns a link to view and manage this strategy in the Keel web app. A strategy id "
        "(`str_...`) links to the strategy editor, a backtest run id (`btr_...`) to the tearsheet, "
        "a running strategy's id (`dep_...`) to its page, a study id (`stu_...`) to the study, a project "
        "id (`prj_...`) to the project, and a "
        "share id to its public page (a shared study's 23-character id to its snapshot). It returns "
        "the link as `url`; nothing is opened."
    ),
}


#: Parameters the listed schema REQUIRES although the shared schema does not
#: (Q-2268, round 3) — the one narrow exception to "`required` matches the
#: shared schema". It exists for exactly one shape: the shared schema leaves
#: a parameter optional because an ALTERNATIVE can stand in for it, and the
#: listed schema omits that alternative (`LISTED_SCHEMA_OMISSIONS`), so on
#: the listed surface the parameter is required in fact — the handler
#: refuses a call without it (`strategy_compose._read_source`,
#: `missing_input`). `parameter → the omitted alternative`; the profile
#: test holds every row to that shape (the alternative is a declared
#: omission of the same tool, the parameter is a property of both schemas).
LISTED_REQUIRED_ADDITIONS: dict[str, dict[str, str]] = {
    "keel_strategy_compose": {"source": "source_file"},
}

#: Level 1 (round 3b item 9, RW-20): a :data:`LISTED_REQUIRED_ADDITIONS`
#: parameter that level 1 inputs stand in for, for a caller served the hosted
#: connector's NEW definitions. A save of settings (`settings`, `settings_from`,
#: `base`, `addresses_from`, `built_from`: `strategy_compose.VARIATION_INPUTS`)
#: resends no source, and the handler refuses `source` beside them, so a
#: required `source` refused every such save on hosted. For that caller the
#: listed schema does not require `source` while it publishes the stand-ins
#: (:func:`level1_schema_view`), and a call is held to `source` only when it
#: gave none of them (:func:`listed_required_now`); a call with neither is
#: refused by the handler as today (`strategy_compose._read_source`). Every
#: other caller is served the reviewed schema, `source` required, byte for
#: byte. Not yet confirmed by the founder (triage D1): drop this row to undo.
#:
#: Round 3d item 3D-13 (walks a1, a2, b1): compare's `members` stands in for
#: `backtest_ids` (`backtest_compare.level1_compare_schema` already publishes
#: that to a NEW caller); the hosted server's per-call check, built once with
#: the reviewed schema, refused `members` alone. Same rule: a NEW caller on
#: the listed profile only.
LISTED_REQUIRED_UNLESS_LEVEL1: dict[str, dict[str, tuple[str, ...]]] = {
    "keel_strategy_compose": {
        "source": ("settings", "settings_from", "base", "addresses_from", "built_from")
    },
    "keel_backtest_compare": {"backtest_ids": ("members",)},
}


def listed_required_now(tool_name: str, required: Any, args: dict) -> set[str]:
    """The parameters one call must carry: ``required`` (the schema the server
    built), less each :data:`LISTED_REQUIRED_UNLESS_LEVEL1` parameter whose
    stand-in this call gave, on the listed profile, for a caller served the new
    definitions. Everyone else: ``required`` as it is. A stand-in the service
    does not support is then refused by :func:`level1_guard`, in its own words."""
    out = set(required or ())
    rows = LISTED_REQUIRED_UNLESS_LEVEL1.get(tool_name)
    if not rows or not out:
        return out
    from ._toolsets import is_listed_profile, level1_state

    if not is_listed_profile() or not level1_state().hosted_new:
        return out
    given = {
        name for name, value in (args or {}).items() if value is not None and value is not False
    }
    return {name for name in out if not (name in rows and given & set(rows[name]))}


#: Enum VALUES the listed schema spells differently (Q-2080, 2026-10-01):
#: `(tool, parameter) → {shared value: listed value}`. OpenAI's scan reads an
#: enum value as copy, and `orders` / `trades` / `funding` read as actions on
#: a tool that only reads them. The handler accepts both spellings
#: (`live_monitor.canonical_view`); the shared schema (CLI `--view`) keeps the
#: short names. `listed_schema` applies the map; tests/test_server_profiles.py
#: holds the two enums equal under it.
LISTED_ENUM_RENAMES: dict[tuple[str, str], dict[str, str]] = {
    ("keel_live_monitor", "view"): {
        "orders": "order_history",
        "trades": "trade_history",
        "funding": "funding_payments",
    },
}


def listed_enum(tool_name: str, param: str, values: list) -> list:
    """``values`` spelled as the listed schema spells them."""
    renames = LISTED_ENUM_RENAMES.get((tool_name, param), {})
    return [renames.get(v, v) for v in values]


def listed_ignored_arguments(tool_name: str) -> frozenset[str]:
    """Top-level arguments the listed schema OMITS but a listed call ACCEPTS
    and silently drops (review 2, lane A).

    ChatGPT freezes a connector's catalog at connect time, so a connector
    made before the omissions shipped still sends `auto_push` /
    `push_message` / `source_file`. Refusing them as unexpected would break
    every such connector; honouring them is impossible on a file-free
    server. Dropping them keeps the call working and the published schema
    clean. Nested omissions (`config.leverage`, `config.initial_capital`)
    are not here: `config` is one argument and the backtest handler reads
    those keys as it always has.
    """
    return frozenset(p for p in LISTED_SCHEMA_OMISSIONS.get(tool_name, ()) if "." not in p)


def listed_schema(
    tool_name: str,
    schema: dict,
    *,
    descriptions: dict[str, str] | None = None,
) -> dict:
    """The listed profile's input schema for one tool — ONE helper (R-8).

    ``schema`` minus the tool's :data:`LISTED_SCHEMA_OMISSIONS`, with any
    parameter description in ``descriptions`` (dotted path → text) replaced
    by its listed copy. Built at import time beside the shared schema; there
    is no profile-aware schema builder anywhere else.
    """
    out = deepcopy(schema)
    for name in LISTED_REFUSED_ARGUMENTS.get(tool_name, ()):
        out["properties"].pop(name, None)
    for path in sorted(LISTED_SCHEMA_OMISSIONS.get(tool_name, ())):
        node = out
        parts = path.split(".")
        for part in parts[:-1]:
            node = node["properties"][part]
        node["properties"].pop(parts[-1], None)
        if isinstance(node.get("required"), list) and parts[-1] in node["required"]:
            node["required"] = [r for r in node["required"] if r != parts[-1]]
    for param in LISTED_REQUIRED_ADDITIONS.get(tool_name, {}):
        required = list(out.get("required") or [])
        if param not in required:
            out["required"] = [*required, param]
    for path, text in (descriptions or {}).items():
        node = out
        for part in path.split("."):
            node = node["properties"][part]
        node["description"] = text
    for (name, param), _renames in LISTED_ENUM_RENAMES.items():
        if name != tool_name or param not in out.get("properties", {}):
            continue
        prop = out["properties"][param]
        if isinstance(prop.get("enum"), list):
            prop["enum"] = listed_enum(tool_name, param, prop["enum"])
    return out


# ── Level 1 inputs (quant-direction-and-plans build plan §3; lane D1) ─────
#
# A new input on any tool is declared ON its property, in the tool's own
# schema: ``"x-level1": "<capability>"``. It is then published (a CLI flag in
# ``--help``, a property of the MCP ``inputSchema``) only while the caller's
# ``/v1/me`` block lists that capability, and on the hosted connector only for
# a caller whose block also says ``hosted_definitions: "new"``. Off, the
# property is gone and the schema is today's, byte for byte. The marker is
# never published. A call that carries the input while the service does not
# support it is refused before the handler runs (:func:`level1_guard`):
# four keel-api route families drop an input they do not know without a word,
# so "send it and hope" would run the plain thing under the new label.


def level1_inputs(schema: dict) -> dict[str, str]:
    """``{input name: capability}`` for every level 1 input ``schema`` declares
    (top-level properties carrying :data:`LEVEL1_INPUT_KEY`)."""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(properties, dict):
        return {}
    return {
        name: spec[LEVEL1_INPUT_KEY]
        for name, spec in properties.items()
        if isinstance(spec, dict) and LEVEL1_INPUT_KEY in spec
    }


def _nested_level1_marker(node: Any, path: str = "") -> str | None:
    """The path of the first :data:`LEVEL1_INPUT_KEY` below the top-level properties, or None."""
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}" if path else str(key)
            if key == LEVEL1_INPUT_KEY:
                return path or key
            found = _nested_level1_marker(value, here)
            if found is not None:
                return found
    elif isinstance(node, list):
        for i, value in enumerate(node):
            found = _nested_level1_marker(value, f"{path}[{i}]")
            if found is not None:
                return found
    return None


def check_level1_inputs(tool_name: str, schema: dict) -> None:
    """Refuse a level 1 input declared in a way the adapters cannot hold dark:
    an unknown capability, a required input, one with a ``default`` (omitted
    must mean exactly today's call), or a marker below the top level."""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(properties, dict):
        return
    required = set(schema.get("required") or [])
    for name, spec in properties.items():
        if not isinstance(spec, dict):
            continue
        where = f"OutcomeTool {tool_name!r} input {name!r}"
        if LEVEL1_INPUT_KEY in spec:
            known_level1_capability(spec[LEVEL1_INPUT_KEY], where=where)
            if name in required:
                raise ValueError(f"{where}: a level 1 input is never required.")
            if "default" in spec:
                raise ValueError(f"{where}: a level 1 input declares no default.")
        nested = _nested_level1_marker({k: v for k, v in spec.items() if k != LEVEL1_INPUT_KEY})
        if nested is not None:
            raise ValueError(
                f"{where}: {LEVEL1_INPUT_KEY!r} at {nested!r} is below the top level. Only a "
                "top-level input can be a level 1 input (hand lane D1 the case)."
            )


def without_level1_inputs(schema: dict) -> dict:
    """``schema`` with every level 1 input removed: today's schema. The same
    object when it declares none."""
    return level1_schema_view(schema, supported=lambda _capability: False)


def level1_schema_view(
    schema: dict,
    *,
    listed: bool = False,
    supported: Callable[[str], bool] | None = None,
    tool_name: str | None = None,
) -> dict:
    """``schema`` as this caller is served it: each level 1 input kept (its
    marker stripped) only while its capability is supported, and under
    ``listed`` only while the caller is also served the hosted connector's new
    definitions. A schema that declares none is returned as the same object,
    so no existing tool's published schema can move.

    With ``tool_name`` under ``listed``, a :data:`LISTED_REQUIRED_UNLESS_LEVEL1`
    parameter leaves ``required`` while any of its stand-ins is kept (round 3b
    item 9); ``required`` is dropped when that empties it.

    ``supported`` overrides the caller's state (a generator that wants
    today's schema, a test)."""
    marked = level1_inputs(schema)
    if not marked:
        return schema
    if supported is None:
        from ._toolsets import level1_state

        state = level1_state()
        published = not listed or state.hosted_new
        kept = {
            name for name, capability in marked.items() if published and state.supports(capability)
        }
    else:
        kept = {name for name, capability in marked.items() if supported(capability)}
    properties = {
        name: ({k: v for k, v in spec.items() if k != LEVEL1_INPUT_KEY} if name in marked else spec)
        for name, spec in schema["properties"].items()
        if name not in marked or name in kept
    }
    out = {**schema, "properties": properties}
    rows = LISTED_REQUIRED_UNLESS_LEVEL1.get(tool_name or "") if listed else None
    if rows and isinstance(schema.get("required"), list):
        relieved = {name for name, stand_ins in rows.items() if kept & set(stand_ins)}
        required = [name for name in schema["required"] if name not in relieved]
        if required != schema["required"]:
            out = {
                k: (required if k == "required" else v)
                for k, v in out.items()
                if k != "required" or required
            }
    return out


def level1_given(schema: dict, args: dict) -> dict:
    """The level 1 inputs of ``schema`` the caller gave, ``{name: value}``.

    For a handler: by the time it runs, :func:`level1_guard` has refused any
    level 1 input the service does not support, so everything this returns may
    be sent, and is what :func:`require_applied` then checks the echo for.
    ``None`` and ``false`` are "not given" (the CLI hands an absent boolean
    flag as ``false``), so an omitted input is never sent."""
    return {
        name: args[name]
        for name in level1_inputs(schema)
        if args.get(name) is not None and args[name] is not False
    }


def level1_tool_refusal(tool_name: str) -> Exception:
    """A level 1 tool called for an account level 1 is not on for (a host
    holding an older catalogue): refused here, so the caller never reads
    keel-api's bare 404 for a route that account does not have."""
    from keel.errors import KeelError

    err = KeelError(
        f"{tool_name} is not available for this account yet; nothing was run.",
        error_code="tool_not_found",
        exit_code=3,
        suggestion="A tool this account's tool list carries. Refresh the tool list.",
    )
    err.detail = {"reason": "level1_off", "tool": tool_name}
    return err


def level1_input_refusal(
    tool_name: str, names: list[str], capabilities: dict[str, str]
) -> Exception:
    """A level 1 input the service does not support for this account, refused
    before any request (never sent in the hope that the service honours it)."""
    from keel.errors import UsageError

    said = ", ".join(f"`{n}`" for n in names)
    verb = "is" if len(names) == 1 else "are"
    err = UsageError(
        f"{said} {verb} not supported by this Keel service for this account yet; "
        "nothing was sent and nothing was run.",
        suggestion=f"Re-call {tool_name} without {said}.",
        input={n: None for n in names},
    )
    err.detail = {
        "reason": "level1_input_unsupported",
        "inputs": list(names),
        "capabilities": sorted({capabilities[n] for n in names}),
    }
    return err


def level1_guard(tool: OutcomeTool, handler: Callable) -> Callable:
    """``handler`` behind the level 1 switch, wherever it is invoked (CLI, MCP
    or a direct call). A tool with no level 1 declaration and no level 1 input
    gets ``handler`` back untouched. Idempotent.

    * A level 1 tool refuses while level 1 is off for this caller.
    * A level 1 input given while its capability is not supported refuses.
      ``false`` is "not given": it is dropped instead.

    So a handler never sees a level 1 input its service does not support."""
    declared = tool.level1
    inputs = level1_inputs(tool.input_schema)
    if (declared is None and not inputs) or getattr(handler, "__keel_level1_guarded__", False):
        return handler

    @functools.wraps(handler)
    def guarded(args: dict, ctx: Any) -> Any:
        from ._toolsets import level1_state

        state = level1_state()
        if declared is not None and not state.supports(declared.capability):
            raise level1_tool_refusal(tool.name)
        if inputs and isinstance(args, dict):
            unsupported = [
                name
                for name, capability in inputs.items()
                if args.get(name) is not None and not state.supports(capability)
            ]
            refused = sorted(name for name in unsupported if args[name] is not False)
            if refused:
                raise level1_input_refusal(tool.name, refused, inputs)
            if unsupported:
                args = {k: v for k, v in args.items() if k not in unsupported}
        return handler(args, ctx)

    guarded.__keel_level1_guarded__ = True  # type: ignore[attr-defined]
    return guarded


def require_applied(tool_name: str, sent: dict, applied: object, *, exact: bool = False) -> None:
    """Check the service's echo of the level 1 inputs it applied.

    ``sent`` is what the handler sent (:func:`level1_given`); ``applied`` is
    the service's own statement of what it applied, ``{input name: value as
    applied}``. Every name sent must be a key of it; with ``exact`` the values
    must be equal too. A miss raises: the service accepted the call and did
    not confirm the input, so the result must not be read as if it had.
    Nothing sent checks nothing, so an existing call is untouched."""
    if not sent:
        return
    echoed = applied if isinstance(applied, dict) else {}
    missing = sorted(
        name
        for name, value in sent.items()
        if name not in echoed or (exact and echoed[name] != value)
    )
    if not missing:
        return
    from keel.errors import KeelError

    said = ", ".join(f"`{n}`" for n in missing)
    err = KeelError(
        f"Keel accepted the {tool_name} call but did not confirm it applied {said}, so this "
        "result does not show that it did.",
        error_code="unexpected_response",
        suggestion=f"Re-call {tool_name} without {said}, or try again later.",
    )
    err.detail = {"reason": "level1_not_applied", "inputs": missing}
    raise err


def check_listed_level1_edits(tool_name: str, value: object) -> None:
    """Refuse, at import, a ``listed_level1_description`` that is neither a
    text nor a non-empty tuple of ``(old, new)`` text pairs with ``old``
    non-empty and different from ``new``."""
    if value is None or isinstance(value, str):
        return
    pairs = value if isinstance(value, tuple) else ()
    if not pairs or not all(
        isinstance(p, tuple)
        and len(p) == 2
        and all(isinstance(s, str) for s in p)
        and p[0]
        and p[0] != p[1]
        for p in pairs
    ):
        raise ValueError(
            f"OutcomeTool {tool_name!r}: listed_level1_description is a text or a tuple of "
            f"(old, new) text pairs, got {value!r}"
        )


def with_edits(text: str, edits: tuple[tuple[str, str], ...]) -> str:
    """``text`` with each ``(old, new)`` applied in order: the form a tool's local level 1 copy takes when its hosted
    copy is edits (one text per consumer, ASQ-18). Each ``old`` must occur exactly once; anything else raises at
    import, so an edit can never silently not apply."""
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f"with_edits: {old[:60]!r} occurs {text.count(old)} times, not once")
        text = text.replace(old, new)
    return text


def listed_level1_text(tool: OutcomeTool, reviewed: str) -> str:
    """``tool``'s hosted description for a caller served the new definitions
    (QD-85). ``reviewed`` is the copy this caller's host would be served
    today. A whole text replaces it; edits apply each ``(old, new)`` whose
    ``old`` occurs in ``reviewed`` (an edit written for another host's copy
    does not occur in this one). An ``old`` that occurs more than once
    raises rather than guessing which to change."""
    value = tool.listed_level1_description
    if value is None:
        return reviewed
    if isinstance(value, str):
        return value
    text = reviewed
    for old, new in value:
        count = text.count(old)
        if count > 1:
            raise ValueError(f"{tool.name}: a level 1 edit's text occurs {count} times: {old!r}")
        text = text.replace(old, new)
    return text


@dataclass(frozen=True)
class OutcomeTool:
    """Declarative definition of one outcome tool.

    The CLI adapter renders this as a Click command; the MCP adapter
    registers it as a FastMCP tool. Same args, same returns, same
    destructive-action gating.

    The ``required_action`` field is the ``platform_auth.actions``
    string the hosted MCP server gates against (e.g. ``"backtest.create"``).
    Declaring it on the outcome means a new tool in a future SDK
    release picks up the gate automatically — the mcp-server doesn't
    need a parallel edit. Spec §7 line 945.
    """

    name: str  # MCP name, e.g. "keel_backtest_run"
    cli_path: tuple[str, ...]  # CLI command path, e.g. ("backtest", "run")
    toolset: Toolset
    # MCP description — names the neighbour to use instead. Listed tools state
    # it as a fact ("Forking is `keel_strategy_fork`."), never an imperative
    # "Do NOT use… — call" (Q-1804; tests/test_policy_scan.py IMPERATIVE_RE).
    description: str
    input_schema: dict  # JSON Schema; drives both MCP inputSchema and Click options
    annotations: dict  # MCP annotations: readOnlyHint, destructiveHint, ...
    handler: Callable[[dict, ToolContext], OutcomeResult]
    required_action: str = ""  # platform_auth action string — empty → "read" by default
    # The hosted server's rate tier (Q-6789, spec 07 §5.2), read by mcp-server
    # from this registry exactly as it reads ``required_action``. A
    # ``readOnlyHint: true`` tool resolves to ``"read"`` when unset. A hostable
    # tool that is not read-only MUST declare a write tier: leaving it unset (or
    # declaring ``"read"``) raises at construction, so a new write tool cannot
    # fall to the read ceiling unnoticed. ``local_only`` and ``cli_only`` tools
    # are never hosted and are exempt.
    rate_tier: RateTierName | None = None
    cli_options_override: list = field(default_factory=list)
    confirm_in_cli: bool = False  # destructive tools: prompt unless --yes
    mcp_only: bool = False  # skip CLI registration (use when CLI surface is hand-rolled elsewhere)
    # Tool only makes sense on the user's own machine (local workspace
    # checkouts under ~/.keel, browser-based login, config-file writes).
    # Hosted servers (KEEL_EXECUTION_MODE=hosted) never register these —
    # enforced by `_toolsets.is_tool_loaded`. Spec 01 R2.
    local_only: bool = False
    # ── Listed-profile copy overrides (spec 01 R3, research/08) ──────
    # The directory-listed registration carries policy-vetted copy: no
    # deploy/fund/trade verbs anywhere in titles, descriptions, or
    # parameter descriptions, and no routing to tools absent from the
    # listed surface. When set, these replace the shared fields ONLY
    # under KEEL_SERVER_PROFILE=listed (tests/test_policy_scan.py is
    # the gate). Tool behavior, arg names, and required fields must
    # stay identical across profiles — overrides are copy, not contract.
    listed_description: str | None = None
    listed_input_schema: dict | None = None
    listed_title: str | None = None
    # ── Held paper touch-ups (paper-trading-v2 S06 §3.11 item 1, PT2-28) ──
    # An EXISTING tool's description in its paper form (e.g. keel_live_control
    # gains the line that it refuses paper runs, §3.6). Published on the full
    # profile only while `_toolsets.PAPER_SDK_RELEASED` is true, read when the
    # description is published (`_mcp_adapter.effective_description`), never
    # at import; while the paper SDK is held the tool publishes `description`,
    # HEAD's text.
    paper_description: str | None = None
    # The same for the input schema (e.g. keel_deployments_list's
    # `capital_class` parameter, §3.5.1): published on the full profile only
    # while the paper SDK is released (`effective_input_schema`).
    paper_input_schema: dict | None = None
    # ── The listed flag's copy (paper-trading-v2 S06 §3.4.2, R-60) ──
    # Flag-on listed copy, selected in one place: published on the listed
    # profile only while `_toolsets.listed_paper_enabled()` is true
    # (`_mcp_adapter.effective_description` / `effective_input_schema`); with
    # the flag off the listed profile publishes `listed_*`, HEAD's copy.
    listed_paper_description: str | None = None
    listed_paper_input_schema: dict | None = None
    # ── The listed screens flag's copy (screeners L13) ──
    # Flag-on listed copy for an EXISTING listed tool (keel_strategy_compose
    # learns screens): published on the listed profile only while
    # `_toolsets.listed_screens_enabled()` is true; off, the listed profile
    # publishes `listed_*`, the base's copy, byte for byte.
    listed_screens_description: str | None = None
    listed_screens_title: str | None = None
    listed_screens_input_schema: dict | None = None
    # A CLI command with no MCP registration on any profile (screeners L13
    # §2b): the agent reaches the same outcome through another tool, so the
    # tool list stays short. The inverse of `mcp_only`.
    cli_only: bool = False
    # ── Level 1 (quant-direction-and-plans build plan §3; lane D1) ──
    # A tool that exists only while level 1 is on for the caller (its
    # `/v1/me` block, `_toolsets.level1_state()`), and lists the declared
    # capability. `Level1(local_only=True)` is the marker for a tool that is
    # never on the hosted connector. A level 1 INPUT is declared on its
    # property instead (`"x-level1": "<capability>"`, `level1_inputs`).
    level1: Level1 | None = None
    # An EXISTING tool's description while level 1 is on: published by the
    # CLI and the local server (`level1_description`) and, on the listed
    # profile, only to a caller whose block says `hosted_definitions: "new"`
    # (`listed_level1_description`). Unset or off, the tool publishes exactly
    # what it publishes today. The hosted copy is a whole text, or, for a tool
    # whose reviewed listed copy differs by host (paper, screens, Research),
    # `(old, new)` edits applied to the copy that host is served
    # (`listed_level1_text`; QD-85).
    level1_description: str | None = None
    listed_level1_description: str | tuple[tuple[str, str], ...] | None = None

    def __post_init__(self) -> None:
        self._resolve_rate_tier()
        object.__setattr__(self, "input_schema", normalize_input_schema(self.input_schema))
        for variant in (
            self.input_schema,
            self.listed_input_schema,
            self.paper_input_schema,
            self.listed_paper_input_schema,
            self.listed_screens_input_schema,
        ):
            if variant is not None:
                check_level1_inputs(self.name, variant)
        if self.level1 is not None:
            declare_level1(self.name, self.level1)
        check_listed_level1_edits(self.name, self.listed_level1_description)
        if self.listed_input_schema is not None:
            object.__setattr__(
                self,
                "listed_input_schema",
                normalize_input_schema(self.listed_input_schema),
            )
        if self.paper_input_schema is not None:
            object.__setattr__(
                self,
                "paper_input_schema",
                normalize_input_schema(self.paper_input_schema),
            )
        if self.listed_paper_input_schema is not None:
            object.__setattr__(
                self,
                "listed_paper_input_schema",
                normalize_input_schema(self.listed_paper_input_schema),
            )
        if self.listed_screens_input_schema is not None:
            object.__setattr__(
                self,
                "listed_screens_input_schema",
                normalize_input_schema(self.listed_screens_input_schema),
            )
        # The declared bounds are enforced wherever the handler is invoked
        # (Q-2270): CLI, MCP and a direct call all refuse an argument outside
        # a `minimum` / `maximum` / `maxLength` / `maxItems` the schema
        # declares, instead of a handler clamping it or keel-api 422ing it.
        from ._declared_bounds import wrap_handler

        object.__setattr__(self, "handler", wrap_handler(self, self.handler))
        # Level 1 (lane D1): a level 1 tool, or a tool with a level 1 input,
        # refuses before its handler runs while the caller's service does not
        # support it. Every other tool's handler is untouched.
        object.__setattr__(self, "handler", level1_guard(self, self.handler))

    @property
    def hostable(self) -> bool:
        """Whether a hosted MCP server can ever serve this tool."""
        level1_local = self.level1 is not None and self.level1.local_only
        return not (self.local_only or self.cli_only or level1_local)

    def _resolve_rate_tier(self) -> None:
        """One owner for the rate tier (Q-6789): no default for a write."""
        tier = self.rate_tier
        if tier is not None and tier not in RATE_TIERS:
            raise ValueError(
                f"OutcomeTool {self.name!r}: rate_tier={tier!r} is not one of {sorted(RATE_TIERS)}."
            )
        read_only = self.annotations.get("readOnlyHint") is True
        if read_only:
            if tier is None:
                object.__setattr__(self, "rate_tier", "read")
            return
        if not self.hostable:
            return
        if tier is None or tier == "read":
            raise ValueError(
                f"OutcomeTool {self.name!r} is hostable and not read-only, so it must declare "
                f"rate_tier as one of 'mutation', 'backtest' or 'live' (got {tier!r}). "
                "The hosted server rate-limits by this tier; a write left at 'read' "
                "runs at the read ceiling (Q-6789, research-lab spec 07 §5.2)."
            )


# Sentinel set of all toolset names (parsing helper). `paper` joins only once
# the paper SDK is released (`_toolsets.PAPER_SDK_RELEASED`, S06 §3.3).
ALL_TOOLSETS: frozenset[str] = with_paper_toolset(
    frozenset({"always", "read-only", "backtest", "share", "live-read", "live-write", "live"})
)


# ── `present` — how much of the result to show now (BUILD §2.4) ────────
#
# One shared declaration for the four tools that take it
# (`keel_strategy_compose`, `keel_strategy_fork`, `keel_backtest_run`,
# `keel_backtest_watch`), so the enum and the copy cannot drift apart.
# The argument is `present`, not `size`: `size` is a forbidden listed
# parameter token (tests/test_policy_scan.py FORBIDDEN_PARAM_TOKENS),
# which is also why the VALUES are words rather than dimensions.

PRESENT_VALUES: tuple[str, ...] = ("receipt", "view")

#: Q-1745: the user's own words map onto the two values ("show me it",
#: "at full size" → `view`; "one line", "just the short version" →
#: `receipt`). Without that mapping the value was only ever the default on
#: claude.ai — the one host that drops server instructions, so this
#: parameter description is the only place the mapping can live. It says
#: "in full or enlarged", not "full size": `size` is a forbidden listed
#: parameter token (the policy scan), in descriptions as in names.
#:
#: Q-1748: it describes what each VALUE renders and states THIS tool's own
#: default — nothing else. The earlier shared copy ended "dry runs and single
#: runs are receipts; a create, a fork or a save is a view": a sentence that
#: sorts calls of OTHER tools into categories, which ChatGPT's approval gate
#: read as "tool documentation prescribes how the classifier should treat
#: strategy forking and related tool usage" and flagged keel_strategy_fork
#: as a Suspicious Instruction. A parameter description says what the
#: parameter does on the tool that carries it.
PRESENT_DESCRIPTION = (
    "How this result displays in the chat — presentation only, no effect on "
    "what the tool does. `view`: the full card, for showing the result in full or "
    "enlarged. `receipt`: a compact one-line summary row, for the one-line or short "
    "version."
)


def present_param_schema(default: str) -> dict[str, Any]:
    """The `present` JSON-Schema property for one tool, naming ITS default.

    ``default`` is the plain-language default of the tool that carries it
    (e.g. "`receipt`", or "`receipt` for a dry run, `view` for a save").
    """
    return {
        "type": "string",
        "enum": list(PRESENT_VALUES),
        "description": f"{PRESENT_DESCRIPTION} Omitted: {default}.",
    }


def present_choice(args: dict) -> str | None:
    """The caller's `present`, or None for "take the default".

    Anything that is not one of the two enum values is None: the adapter
    validates the enum, and a handler called directly (CLI, a test, the
    SDK) must not be able to smuggle a third size in.
    """
    value = args.get("present")
    return value if isinstance(value, str) and value in PRESENT_VALUES else None


# ── The supersession election key (BUILD §2.9, Q-1689) ────────────────
#
# Every `view` carries `object` / `at` / `seq`. The widgets announce the
# triple on the `keel-cards` BroadcastChannel and a card that hears a
# YOUNGER sibling for the same `object` re-renders as its receipt — the
# documented Claude mechanism (`connectors/building/mcp-apps/
# instance-supersession`), which is the only thing that can collapse the
# five cards an agent that saves five times in one turn leaves behind.
#
# Server-minted, always: the doc is explicit that a client `Date.now()`
# mis-orders lazily mounted cells on reopen, so a widget MUST NOT stamp
# its own instant. `seq` breaks ties inside one process at one
# millisecond; `at` orders across processes.

_ELECTION_SEQ = itertools.count(1)


def election_key(object_id: str | None) -> dict[str, Any]:
    """`{object?, at, seq}` for one freshly built view.

    `object` is the thing the card is ABOUT — the strategy id, the
    backtest id, or `compare:<strategy_id>` — and is omitted when there
    is none (an anonymous dry run has nothing to supersede and nothing
    can supersede it).
    """
    key: dict[str, Any] = {}
    if isinstance(object_id, str) and object_id:
        key["object"] = object_id
    key["at"] = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    key["seq"] = next(_ELECTION_SEQ)
    return key
