"""Register OutcomeTools as FastMCP tools.

Each outcome's `input_schema` becomes the MCP `inputSchema`; the
handler is wrapped in a FastMCP `@mcp.tool(...)` registration. Errors
are caught and serialised through the spec §13 envelope — the wire
never sees a Python traceback.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from keel.errors import KeelError, refusal_shape

from ._base import (
    LISTED_REFUSED_ARGUMENTS,
    OutcomeResult,
    OutcomeTool,
    ToolContext,
    envelope_error,
    level1_inputs,
    level1_schema_view,
    listed_ignored_arguments,
    listed_required_now,
)
from ._channels import (
    CARD_META_KEY,
    CHANNEL_MAP,
    ERROR_FIELDS,
    card_line_retired,
    card_meta_move,
    card_meta_unread,
    is_error_envelope,
    is_plan_issues_envelope,
    is_plan_limit_envelope,
    kind_for_tool,
    level1_lines,
    nonview_text_only,
    partition,
    study_issue_codes,
)
from ._strategy_view import VIEW_TOOLS
from ._toolsets import (
    ARGUMENT_SYNONYMS,
    LEVEL1_INPUT_KEY,
    LISTED_PARAM_ALIASES,
    ONE_ITEM_LISTS,
    PARAM_ALIASES,
    RETIRED_ARGUMENTS,
    VALUE_SYNONYMS,
    client_cards_context,
    declared_card_capability,
    is_listed_profile,
    is_tool_loaded,
    load_toolsets,
)


__all__ = [
    "CARD_SHOWN_LINE",
    "DRAFT_CHECK_LINE",
    "CHANNEL_MAP",
    "ERROR_FIELDS",
    "error_outcome",
    "operational_lines",
    "register_all",
    "view_tool_result",
]


#: hip3-markets S00 §3.8, S06 §5.5.1: tools whose published copy follows the
#: caller's claims text. In the ``live`` text each one's description and input
#: schema pass through its module's ``live_description`` / ``live_input_schema``;
#: a caller in ``crypto_only`` (every unbound surface: the CLI, a local server,
#: the hosted server's own build) publishes HEAD's copy byte for byte. The hosted
#: server swaps a live caller's copy in per request (``services/mcp-server``
#: ``dispatch._with_xyz_copy``), as it does Research's.
LIVE_COPY_TOOLS: frozenset[str] = frozenset({"keel_strategy_compose"})


def _caller_live_claims(tool: OutcomeTool) -> dict[str, str] | None:
    """The caller's live claims when ``tool`` has live copy, else ``None``."""
    if tool.name not in LIVE_COPY_TOOLS:
        return None
    from ._toolsets import served_live_claims

    return served_live_claims()


def effective_description(tool: OutcomeTool) -> str:
    """The description published for the active server profile, in the
    caller's claims text (:data:`LIVE_COPY_TOOLS`)."""
    text = _profile_description(tool)
    live = _caller_live_claims(tool)
    if live is None:
        return text
    from .strategy_compose import live_description

    return live_description(text, live)


def _reviewed_listed_description(tool: OutcomeTool) -> str:
    """The listed profile's reviewed copy of ``tool`` for this host: the
    Research, screens and paper forms while each is served, else the base."""
    from . import _toolsets
    from ._base import LISTED_RESEARCH_COPY

    if tool.name in LISTED_RESEARCH_COPY and _toolsets.research_served():
        # 00 §H14 (D-20): the trimmed Screens copy rides Research only.
        return LISTED_RESEARCH_COPY[tool.name]
    if tool.listed_screens_description is not None and _toolsets.listed_screens_enabled():
        return tool.listed_screens_description
    if tool.listed_paper_description is not None and _toolsets.listed_paper_enabled():
        return tool.listed_paper_description
    return tool.listed_description if tool.listed_description is not None else tool.description


def _profile_description(tool: OutcomeTool) -> str:
    """The description published for the active server profile.

    Listed-profile registrations carry policy-vetted copy (spec 01 R3,
    research/08 string rules); everything else uses the shared text, or its
    held paper form once the paper SDK is released (S06 §3.11 item 1; the
    constant is read here, at publication, so a held process publishes
    HEAD's text).
    """
    if is_listed_profile():
        # The listed surface moves only with the listed flag (S06 §3.4.2),
        # never with the SDK release.
        from . import _toolsets
        from ._base import listed_level1_text

        reviewed = _reviewed_listed_description(tool)
        if tool.listed_level1_description is not None and _toolsets.level1_hosted_new():
            # Level 1 (lane D1; QD-85): the new hosted copy, only for a caller
            # whose /v1/me block says `hosted_definitions: "new"`, written as a
            # whole text or as edits to this host's reviewed copy; every other
            # caller reads the reviewed copy, byte for byte.
            return listed_level1_text(tool, reviewed)
        return reviewed
    from . import _toolsets

    if tool.name == "keel_app_link" and _toolsets.research_served_bound() is True:
        # D-358: the full profile's Research wording rides a request that bound Research as served; unbound (the
        # CLI, a local server, the core-flow arm) the description is the pre-Research text byte for byte.
        from .open_in_app import RESEARCH_DESCRIPTION

        return RESEARCH_DESCRIPTION
    if tool.level1_description is not None and _toolsets.level1_on():
        # Level 1 (lane D1): the full profile's level 1 copy while the caller's
        # /v1/me block is on. Asked only of a tool that declares the copy.
        return tool.level1_description
    if _toolsets.PAPER_SDK_RELEASED and tool.paper_description is not None:
        return tool.paper_description
    return tool.description


def listed_description_for(
    tool: OutcomeTool, *, research_served: bool, xyz_active: bool = False
) -> str:
    """The description ``tool`` publishes with Research served or not (H14).

    The hosted server builds its tools once, so its per-caller listing
    (``services/mcp-server`` ``on_list_tools``) swaps each H14 tool's text
    for the caller's state through this one function. ``xyz_active`` is the
    caller's claims text (hip3-markets S00 §3.8; false: HEAD's)."""
    from ._toolsets import research_served_context, xyz_active_context

    with research_served_context(research_served), xyz_active_context(xyz_active):
        return effective_description(tool)


def effective_input_schema(tool: OutcomeTool) -> dict:
    """The input schema published for the active server profile, in the
    caller's claims text (:data:`LIVE_COPY_TOOLS`), with each level 1 input
    only while this caller is served it (``_base.level1_schema_view``: a
    schema that declares none is returned as it is)."""
    from ._level1_enums import level1_enum_view

    # R3-E (D6 §1): a level 1 choice (paper control's ``replace``) is published while the caller is served it.
    schema = level1_enum_view(
        tool.name,
        level1_schema_view(
            _profile_input_schema(tool), listed=is_listed_profile(), tool_name=tool.name
        ),
    )
    live = _caller_live_claims(tool)
    if live is None:
        return schema
    from .strategy_compose import live_input_schema

    return live_input_schema(schema, live)


def _profile_input_schema(tool: OutcomeTool) -> dict:
    """The input schema published for the active server profile.

    Overrides are copy-only (parameter descriptions) EXCEPT for the
    declared omissions in `_base.LISTED_SCHEMA_OMISSIONS` (R-8): every
    property the listed schema keeps has the shared name, type, enum,
    default and required status, so tool behavior never diverges between
    profiles (asserted in tests/test_server_profiles.py).
    """
    if is_listed_profile():
        # The listed surface moves only with the listed flag (S06 §3.4.2).
        from . import _toolsets

        if tool.listed_screens_input_schema is not None and _toolsets.listed_screens_enabled():
            return tool.listed_screens_input_schema
        if tool.listed_paper_input_schema is not None and _toolsets.listed_paper_enabled():
            return tool.listed_paper_input_schema
        return (
            tool.listed_input_schema if tool.listed_input_schema is not None else tool.input_schema
        )
    from . import _toolsets

    if _toolsets.PAPER_SDK_RELEASED and tool.paper_input_schema is not None:
        # The held paper form of an existing tool's schema (§3.11 item 1),
        # read at publication: a held process publishes HEAD's schema.
        return without_research_properties(tool.name, tool.paper_input_schema)
    return without_research_properties(tool.name, tool.input_schema)


#: MCP-FINAL batch 3 #6 (FINAL-LIST §D, one runtime switch): an existing tool's parameters that exist only for
#: Research. While this caller is not served Research the tool publishes its pre-Research schema byte for byte (gate
#: E's mcp leg); served, the parameters join it.
RESEARCH_ONLY_PROPERTIES: dict[str, tuple[str, ...]] = {
    "keel_share_create": ("views", "show_author"),
}


def without_research_properties(name: str, schema: dict) -> dict:
    """``schema`` as this caller sees it: :data:`RESEARCH_ONLY_PROPERTIES` dropped while Research is not served."""
    gone = RESEARCH_ONLY_PROPERTIES.get(name)
    if not gone:
        return schema
    from ._toolsets import research_served

    if research_served():
        return schema
    props = {k: v for k, v in (schema.get("properties") or {}).items() if k not in gone}
    out = {**schema, "properties": props}
    if isinstance(schema.get("required"), list):
        out["required"] = [r for r in schema["required"] if r not in gone]
    return out


def input_schema_for(tool: OutcomeTool, *, research_served: bool, xyz_active: bool = False) -> dict:
    """The schema ``tool`` publishes in tools/list (its FastMCP ``parameters``) with Research served or not. The hosted
    server builds its tools once (on the full profile, served), so its per-caller listing swaps a
    :data:`RESEARCH_ONLY_PROPERTIES` tool's schema for the caller's state through this one function, as
    ``listed_description_for`` does a description. ``xyz_active`` is the caller's claims text (false: HEAD's)."""
    from ._toolsets import research_served_context, xyz_active_context

    with research_served_context(research_served), xyz_active_context(xyz_active):
        return _mcp_parameters_schema(tool)


def param_aliases(tool: OutcomeTool) -> dict[str, str]:
    """Old argument name → the name it is rewritten to before validation:
    `_toolsets.PARAM_ALIASES` on every profile, plus the listed-only
    `_toolsets.LISTED_PARAM_ALIASES` while the listed schema is served."""
    aliases = dict(PARAM_ALIASES.get(tool.name, {}))
    if is_listed_profile() and tool.listed_input_schema is not None:
        aliases.update(LISTED_PARAM_ALIASES.get(tool.name, {}))
    return aliases


def _accepted_level1_inputs(tool: OutcomeTool) -> frozenset[str]:
    """The level 1 inputs a call may carry here (``_base.level1_guard`` then says whether the service supports each):
    all of them, less, on the listed profile, the tool's ``_base.LISTED_REFUSED_ARGUMENTS``, which that profile
    refuses as an argument it does not know."""
    inputs = frozenset(level1_inputs(tool.input_schema))
    return (
        inputs - LISTED_REFUSED_ARGUMENTS.get(tool.name, frozenset())
        if is_listed_profile()
        else inputs
    )


def ignored_arguments(tool: OutcomeTool) -> frozenset[str]:
    """Arguments this profile accepts and drops without a word: the listed
    schema's top-level omissions, only while the listed schema is the one
    served (`_base.listed_ignored_arguments`), plus the tool's RETIRED
    arguments on every profile (`_toolsets.RETIRED_ARGUMENTS`, Q-2267)."""
    retired = RETIRED_ARGUMENTS.get(tool.name, frozenset())
    if is_listed_profile() and tool.listed_input_schema is not None:
        # A listed omission that is ALIASED is rewritten, never dropped.
        rewritten = frozenset(LISTED_PARAM_ALIASES.get(tool.name, {}))
        return (listed_ignored_arguments(tool.name) - rewritten) | retired
    return retired


def effective_annotations(tool: OutcomeTool) -> dict:
    """Annotations for the active server profile (title may be vetted)."""
    if is_listed_profile():
        from . import _toolsets

        if tool.listed_screens_title is not None and _toolsets.listed_screens_enabled():
            return {**tool.annotations, "title": tool.listed_screens_title}
        if tool.listed_title is not None:
            return {**tool.annotations, "title": tool.listed_title}
    return tool.annotations


#: Platform id prefix → the outcome field it belongs to. `run_id` is the
#: strategy id on the strategy tools and the backtest id on the backtest
#: tools (`_base.OutcomeResult`); the prefix says which without any tool
#: having to be named here.
_RUN_ID_PREFIX_FIELD = {"str_": "strategy_id", "btr_": "backtest_run_id"}


def outcome_ref_from_result(result: OutcomeResult) -> dict[str, Any]:
    """What the result already says about the objects this call touched
    (Q-1617) — the ids and booleans a tool's envelope carries anyway,
    projected onto the closed key set of ``keel.hosting.record_outcome``.

    This is the adapter's half of the split: fields the result already
    holds are recorded HERE, once, for every tool; a tool records only what
    its result does not carry (``keel_strategy_compose`` records the
    ``commit_id`` the API returned, which never enters the envelope).
    Values are handed to ``record_outcome`` unfiltered — its id-shape and
    bool checks are the one gate, so a non-id here is dropped there.
    """
    ref: dict[str, Any] = {}
    run_id = result.run_id
    if isinstance(run_id, str):
        field = _RUN_ID_PREFIX_FIELD.get(run_id[:4])
        if field is not None:
            ref[field] = run_id
    extra = result.extra if isinstance(result.extra, dict) else {}
    strategy_id = extra.get("strategy_id")
    if isinstance(strategy_id, str):
        ref["strategy_id"] = strategy_id
    dry_run = extra.get("dry_run")
    if isinstance(dry_run, bool):
        ref["dry_run"] = dry_run
    return ref


def error_outcome(envelope: dict[str, Any]) -> dict[str, Any]:
    """What a returned error envelope records on the request outcome slot
    (``keel.hosting.record_outcome``): ``plan_limit`` for a plan-limit
    refusal, a failed validation verdict for a study plan with issues,
    ``is_error`` for every other error.

    The ONE verdict both MCP paths read (Q-8224). Locally there is no slot and
    ``_flag_error`` alone decides the wire bit; on the hosted server the
    dispatcher (services/mcp-server ``dispatch.on_call_tool``) re-applies
    ``isError`` to any result whose slot says ``is_error`` (Q-2273 B1's belt).
    Stamping ``is_error`` on every ``KeelError`` therefore put the bit back on
    exactly the refusals ``_flag_error`` leaves it off (Q-8210 / spec 02 §F G9:
    a plan limit is never a failed call), on the hosted server only. Both
    decisions now come from :func:`is_plan_limit_envelope` on the same
    envelope, so the two servers cannot disagree.
    """
    if is_plan_limit_envelope(envelope):
        return {"plan_limit": True, "is_error": False}
    if is_plan_issues_envelope(envelope):
        # Research spec 14 SC-2 (Q-8790): a study plan the checker did not accept is a compile that found issues,
        # recorded the way a strategy dry run that finds issues is (Q-1840, Q-2368): the verdict and the rule
        # codes, never the failed-call bit. No new outcome key.
        return {
            "validation_ok": False,
            "issue_codes": study_issue_codes(envelope.get("detail")),
            "is_error": False,
        }
    return {"is_error": True}


def refusal_envelope(err: KeelError, tool_name: str, args: Any) -> dict[str, Any]:
    """A raised ``KeelError`` as this MCP call returns it: its wire envelope (:func:`_wire_error`), and for a study
    plan the checker did not accept the plan answer's ``ready: false`` (``_research_commands.plan_not_ready``,
    research spec 14 SC-2). One owner for the handler and for every test that needs the envelope a call returns."""
    envelope = _wire_error(err.to_envelope())
    if tool_name.startswith("keel_research_"):
        from ._research_commands import plan_not_ready

        envelope = plan_not_ready(envelope, tool_name, args)
    # The one refusal shape (lane D2): the call's tool and args name what was refused and complete the call that
    # would work. Level 1 off: the envelope unchanged.
    return refusal_shape(envelope, tool=tool_name, args=args if isinstance(args, dict) else None)


def _known_now(base_known: frozenset, level1_props: dict) -> set:
    """The argument names a refusal may call "known" for THIS caller: the
    tool's own, plus each level 1 input whose capability the caller's service
    supports now. With no level 1 input it is ``base_known``, today's set."""
    if not level1_props:
        return set(base_known)
    from ._toolsets import level1_state

    state = level1_state()
    return set(base_known) | {
        name for name, spec in level1_props.items() if state.supports(spec[LEVEL1_INPUT_KEY])
    }


def _wire_error(envelope: dict[str, Any]) -> dict[str, Any]:
    """An error envelope as an MCP call returns it.

    `exit_code` is the CLI's process exit status, kept on the envelope so CI
    scripts that parse the CLI's JSON keep working (`KeelError.to_envelope`).
    Nothing reads it over MCP, and on the LISTED profile it is a CLI fact on
    a surface with no CLI (Q-2268), so the directory connector's errors carry
    `code` and `retryable` without it.
    """
    from ._toolsets import is_listed_profile

    if is_listed_profile():
        envelope = {k: v for k, v in envelope.items() if k != "exit_code"}
    return envelope


def _make_handler(tool: OutcomeTool, toolsets: frozenset[str]):
    """Construct a closure FastMCP can register.

    FastMCP introspects the function signature for runtime argument
    validation; `register_all()` separately publishes the declared
    `input_schema` so tools/list keeps descriptions, enums, formats, and
    required fields. The wrapper:
      1. validates schema args (required + unexpected) and emits the
         spec §13.5 envelope on failure;
      2. assembles a `ToolContext` (MCP is never a TTY),
      3. invokes the handler,
      4. converts return → JSON envelope,
      5. converts errors → spec §13 envelope.

    Unknown args normally fail in FastMCP/Pydantic before this wrapper
    runs because FastMCP does not accept `**kwargs` tool signatures.
    `register_all()` wraps those framework validation errors and
    converts them into the same envelope shape.
    """
    schema = effective_input_schema(tool)
    schema_props: dict = schema.get("properties", {})
    schema_required: set = set(schema.get("required", []))
    known_props: set = set(schema_props.keys())
    # Level 1 inputs (lane D1) are judged per call, by the caller's own
    # /v1/me block: the published schema above may omit one (the block was off
    # when this server was built; the hosted server builds once for every
    # caller), and a caller that sends it must reach `_base.level1_guard`,
    # which honours it or says the service does not support it yet. So a
    # level 1 input is never "unexpected" here; it is "known" in a refusal's
    # wording only for a caller whose service supports it.
    level1_props: dict = {
        name: {k: v for k, v in tool.input_schema["properties"][name].items()}
        for name in _accepted_level1_inputs(tool)
    }
    base_known: frozenset = frozenset(known_props - set(level1_props))
    all_props: dict = {**level1_props, **schema_props}
    # Accepted and dropped (never an `unexpected argument`): a frozen
    # connector catalog still sends the listed schema's omissions and the
    # retired inputs.
    ignored = ignored_arguments(tool)
    # Renamed parameters (`_toolsets.PARAM_ALIASES`): a frozen catalog still
    # sends the old name; it is rewritten to the new one before validation,
    # and the OLD name wins when both arrive (Q-2267). Both always arrive
    # here: `_make_param_synthesized_handler` gives every parameter the
    # schema default, so `skip_readiness=False` is in `kwargs` whether the
    # caller sent it or not, and a `setdefault` on the new name silently
    # discarded every old-name call that reached this handler through
    # FastMCP. A caller that sends the old name sent it on purpose; a
    # caller on the new catalog never sends the old one.
    aliases = param_aliases(tool)

    def handler(**kwargs: Any) -> str:
        # Strip Nones — JSON Schema defaults are handled by the handler
        # itself, not by the adapter.
        args = {k: v for k, v in kwargs.items() if v is not None and k not in ignored}
        for old_name, new_name in aliases.items():
            if old_name in args:
                args[new_name] = args.pop(old_name)
        # Agent-surface-quality D1/D2: the FastMCP path reads the enumerated synonyms before validating
        # (`run_with_keel_validation`); a direct call of this handler reads them the same way.
        args, conflict = with_argument_synonyms(tool.name, args)
        if conflict is not None:
            return json.dumps(conflict, default=str)
        # Q-8739: the FastMCP path coerced before validating; a direct call
        # of this handler gets the same one-item list.
        args = as_one_item_lists(tool.name, args)

        # ── Pre-flight: validate args via spec §13 envelope ─────────
        # FastMCP's auto-pydantic layer would otherwise raise on
        # missing-required / unexpected-keyword and surface the raw
        # stack trace as opaque text — useless to agents. Validate
        # against the declared input_schema ourselves so the response
        # is always a structured envelope.
        # Every error branch below stamps `is_error` on the request outcome
        # slot (Q-1617) so the audit row can say the call failed without
        # anyone parsing the result envelope. Tools stamp the ids they
        # produce; the adapter owns the error bit because it is the one
        # place every error is serialised.
        from keel.hosting import record_outcome

        provided = set(args.keys())
        # Round 3b item 9 (RW-20): a new hosted caller's save of settings is not held to ``source``.
        missing_required = sorted(listed_required_now(tool.name, schema_required, args) - provided)
        known_props = _known_now(base_known, level1_props)
        unexpected = sorted(provided - known_props - set(level1_props))
        # Q-8739: an object sent to a union parameter (`costs`) passes the
        # signature's `dict`; the keys its one object branch requires are
        # checked here, so the refusal names them and not keel-api's model.
        shape = [
            (k, words)
            for k in sorted(provided & known_props)
            if (words := union_missing_words(k, all_props[k], args[k])) is not None
        ]
        if missing_required or unexpected or shape:
            record_outcome(is_error=True)
            problems: list[str] = []
            if missing_required:
                problems.append(f"missing required argument(s): {', '.join(missing_required)}")
            if unexpected:
                problems.append(
                    f"unexpected argument(s) {', '.join(unexpected)} "
                    f"(known: {', '.join(sorted(known_props)) or '(none)'})"
                )
            problems.extend(words for _, words in shape)
            if missing_required or unexpected:
                reason = (
                    f"Re-call `{tool.name}` with the named arguments above. "
                    f"Drop any unknown arg names; pass the required ones."
                )
            else:
                reason = SHAPE_REASON.format(tool=tool.name)
            example, action = _usage_example_and_action(
                tool.name,
                schema_props,
                missing_required,
                [*missing_required, *(k for k, _ in shape)],
                reason,
            )
            return json.dumps(
                refusal_shape(
                    _research_usage_link(
                        envelope_error(
                            code="usage_error",
                            message=f"Invalid arguments to {tool.name}: "
                            + "; ".join(problems)
                            + ".",
                            what_was_expected=(
                                f"An arguments object matching the tool's inputSchema "
                                f"(required={sorted(schema_required)}, "
                                f"known={sorted(known_props)})."
                            ),
                            example=example,
                            suggested_next_action=action,
                        ),
                        tool.name,
                        args,
                    ),
                    tool=tool.name,
                    args=args,
                ),
                default=str,
            )

        import os as _os

        from keel.hosting import current_request_credentials, hosted_auth_error, is_hosted

        # ── Per-request identity (spec 01 R1) ───────────────────────
        # Hosted servers bind the caller's validated Bearer to the
        # request context; the ToolContext gets a KeelClient carrying
        # that token, so every tool call acts as the calling principal.
        # Hosted mode with NO binding fails instructively — a tool must
        # never fall back to pod-ambient credentials.
        request_client = None
        creds = current_request_credentials()
        if creds is not None:
            from keel.client import KeelClient
            from keel.config import KeelConfig

            request_client = KeelClient(
                config=KeelConfig(api_key=creds.token, api_url=creds.api_url)
            )
        elif is_hosted():
            record_outcome(is_error=True)
            return json.dumps(
                refusal_shape(
                    _wire_error(hosted_auth_error().to_envelope()), tool=tool.name, args=args
                ),
                default=str,
            )

        _app_url = _os.environ.get("KEEL_APP_URL")
        _share_url_root = _os.environ.get("KEEL_SHARE_URL_ROOT")
        ctx = ToolContext(
            api_client=request_client,
            is_tty=False,
            model_call=True,
            toolsets=toolsets,
            **({"app_url": _app_url} if _app_url else {}),
            **({"share_url_root": _share_url_root} if _share_url_root else {}),
        )
        try:
            result: OutcomeResult = tool.handler(args, ctx)
            record_outcome(**outcome_ref_from_result(result))
            return json.dumps(result.to_envelope(), default=str)
        except KeelError as e:
            # Spec §13.5 envelope comes straight off KeelError. Same
            # shape on the CLI side via output.emit_error so agents
            # parse one structure across both channels. The slot's verdict
            # is read off the SAME envelope the wire bit is (Q-8224): a plan
            # limit records `plan_limit`, never `is_error`.
            envelope = refusal_envelope(e, tool.name, args)
            record_outcome(**error_outcome(envelope))
            return json.dumps(envelope, default=str)
        except Exception:  # noqa: BLE001
            record_outcome(is_error=True)
            # The exception's own text (a KeyError's repr, a parser's
            # position) is logged for the operator, never the message the
            # model and the user read (Q-2273 L3).
            logging.getLogger(__name__).exception("Unexpected error in %s", tool.name)
            return json.dumps(
                refusal_shape(
                    envelope_error(
                        code="internal_error",
                        message=f"Unexpected error in {tool.name}; the call did not complete.",
                        what_was_expected="A successful tool call.",
                        example={},
                        suggested_next_action={
                            "tool": "keel_connection_check",
                            "args": {},
                            # Host-neutral (Q-2268): the tool, never the CLI verb.
                            "reason": "keel_connection_check checks the connection to Keel.",
                        },
                    ),
                    tool=tool.name,
                    args=args,
                ),
                default=str,
            )
        finally:
            if request_client is not None:
                try:
                    request_client.close()
                except Exception:  # noqa: BLE001, S110 — close is best-effort; response already built
                    pass

    handler.__name__ = tool.name
    handler.__doc__ = effective_description(tool)
    return handler


#: The lines catalogue (agent-surface-cleanup spec 02 §2.4) — ONE owner.
#: `(field, label, class)` in the order the text block lists them; a line's
#: presence is its field's presence (every line is also a `structuredContent`
#: field — R3 — so a host that drops `content` loses no fact). DATA lines
#: appear whenever the datum exists, at every `view.size` (R-6: on claude.ai
#: the text block is the model's ONLY channel); the one ADVICE line (`next`)
#: is conditional and at most one per result, chosen by its producer in
#: R-29's precedence. Voice: a fact, never an adjective, never advice about
#: the reply.
ADVICE = "advice"
DATA = "data"

_OPERATIONAL_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("next", "next", ADVICE),
    # A save that matched HEAD wrote no version (Q-2102): keel-api's fact.
    ("unchanged", "unchanged", DATA),
    # The window that ran (spec 03 §2.5) — before the config, because it
    # changes what every number in the result covers. From the served
    # `window` object on a completed run; else the submit's window-moved
    # sentence (Q-1842) on a keel-api that serves no object.
    ("window", "window", DATA),
    # The basket's coverage (founder ruling 2026-12-07): how many markets were
    # tradable at the start, when every one was, and the rerun window where
    # all trade — the one line under the headline when the worker's
    # BASKET_PARTIAL note is present.
    ("basket", "basket", DATA),
    # How much of that window held positions (spec 07 §5, Q-1993's stamp):
    # the app's one line, so a mostly-warm-up window reads as one.
    ("exposure", "exposure", DATA),
    # Which way the positions went (R-003): long / short, flips, P&L by side.
    ("sides", "sides", DATA),
    # Part of the run the caller asked for (`keel_backtest_summarize`
    # start/end/capital, spec 07 §6): keel-api's sentence + what a slice is.
    ("slice", "slice", DATA),
    # The period table `periods` asked for (Q-2565): keel-api's slice owner
    # per calendar month or quarter, as one GFM table — on a summarize and,
    # aligned across the runs, on a compare.
    ("periods", "periods", DATA),
    # What the run ran — its commit's universe, clock, rebalance, blocks
    # (Q-1789) and sizing (spec 03 §2.7).
    ("strategy_config", "config", DATA),
    # The capital, fee rate and slippage the numbers were computed at
    # (Q-2270): `config.init_cash/fees/slippage` were applied and never said.
    ("cost_model", "costs", DATA),
    # A strategy view's Execution as DSL a model can copy (Q-1846).
    ("view.header.execution", "execution", DATA),
    # The evidence on a strategy view is another version's run (ChatGPT R4
    # #5): said as a field the model can key on, only when it is so.
    ("view.evidence.matches_version", "evidence_matches_version", DATA),
    ("reference", "reference", DATA),
    ("realism", "realism", DATA),
    # Replaces the retired nudge (§2.4 #7).
    ("good_result", "good_result", DATA),
    # A library entry's verified facts (Q-1843).
    ("library_facts", "facts", DATA),
    ("quota_notice", "quota", DATA),
    # The paper/live timeframe heads-up on a run (doc 07 §5, D-14).
    ("floor_notice", "plan", DATA),
    # What one study runs, on the fifth run of one strategy in 30 minutes (Q-8761 part 1, research spec 14 §3.7).
    ("sweep_note", "study", DATA),
    # Plans v3 (spec 02 §C4.2, §C4.3a): the limits a composed source would meet, and what the coin cap kept.
    ("plan_findings_notice", "plan limit", DATA),
    ("plan_narrowed_notice", "plan kept", DATA),
    ("error_message", "error", DATA),
    ("info", "info", DATA),
    ("validation", "validation", DATA),
    # The pinned deprecated components of a strategy view (position-layer
    # spec 04-R24): which, the known issue, and the tool that upgrades them
    # on THIS profile. Agent context only (D-29); a backtest view has none.
    ("view.validation.deprecations", "upgrade", DATA),
    # The sample-size fact, formerly filed under `next` (Q-1844).
    ("few_fills_note", "sample", DATA),
    # The DSL `include_source=true` fetched (R4 probe, Q-1874):
    # `view.markdown` draws only the structure and claude.ai hands its
    # model nothing but this text block, so a requested source reached the
    # model on no such host. Last, because it is the long one.
    ("source", "source", DATA),
    # A screen's saved view source and revision (`keel_screener_view(
    # include_view_source=true)`, Q-3634): the same reason as `source` — it
    # rode only in structuredContent, so claude.ai's agent edited the view
    # blind and guessed `expected_revision=0`. A never-run screen's refusal
    # carries it too (`detail.view_source`).
    ("view_source", "view source", DATA),
)

#: Full-profile only (never emitted on listed; counted separately by G4):
#: the deploy-intent link a good result carries on the CLI/local surface,
#: and the capital guide's amounts.
_FULL_PROFILE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("deploy", "deploy", DATA),
    # What it needs to trade as backtested (design doc 14 §11): the capital
    # guide's three amounts, said plainly. Never on listed (research only).
    ("capital_guide", "capital", DATA),
)

#: Issues named on the validation line before it says "+N more". The
#: line is for the model's next move, not a full report — `validation`
#: in `structuredContent` carries every field of every issue.
_MAX_VALIDATION_ISSUES = 5


def _issue_line(issue: Any) -> str | None:
    """One validation issue as the model reads it, with its explain topic.

    `explain_topic` is the `rule:<CODE>` channel (guidance spec L5): the
    one string that turns "MASK_DROPS_DIRECTION" from a label into
    something the agent can look up without guessing a search term.
    A code-less issue (the parse-error and validator-unavailable arms
    return bare strings) still reads — it just has nothing to explain.
    """
    if isinstance(issue, str):
        return issue.strip() or None
    if not isinstance(issue, dict):
        return None
    message = str(issue.get("message") or "").strip()
    code = issue.get("code")
    if not message and not code:
        return None
    # The FIX rides the line too (LANES.md bar #1): once prose leaves the
    # corpus for a `rule:` owner, the validator's suggestion is the only
    # teacher on a host that reads nothing but this text block.
    suggestion = str(issue.get("suggestion") or "").strip()
    fix = f" — fix: {suggestion}" if suggestion else ""
    if isinstance(code, str) and code:
        head = f"{code}: {message}" if message else code
        return f'{head}{fix} (keel_help topic="rule:{code}"){_upgrade_route_suffix(code)}'
    return f"{message}{fix}"


def _upgrade_route_suffix(code: str) -> str:
    """` — keel_strategy_upgrade` on a `POSITION_UPGRADE_AVAILABLE` line (04-R23).

    On a profile that does not serve the upgrade tool (D-48's listed
    fallback) the line names where the upgraded source already is: the
    issue's `suggested_edit.payload.result_source`, in `structuredContent`.
    """
    from ._known_issue import UPGRADE_ISSUE_CODE, UPGRADE_TOOL, upgrade_tool_served

    if code != UPGRADE_ISSUE_CODE:
        return ""
    if upgrade_tool_served():
        return f" — {UPGRADE_TOOL}"
    return " — the issue's suggested_edit carries the upgraded source"


def _issue_rank(issue: Any) -> int:
    """0 for the upgrade issue, 1 for every other warning (04-R23 order)."""
    from ._known_issue import UPGRADE_ISSUE_CODE

    code = issue.get("code") if isinstance(issue, dict) else None
    return 0 if code == UPGRADE_ISSUE_CODE else 1


def _validation_line(validation: Any) -> str | None:
    """`validation: 2 errors, 1 warning — …` or None.

    Warnings ride the line too: a save is never blocked by them, so the
    ONLY place a warning can reach the model on a host that drops
    `structuredContent` is here.
    """
    if not isinstance(validation, dict):
        return None
    errors = [i for i in (validation.get("errors") or []) if i]
    warnings = [i for i in (validation.get("warnings") or []) if i]
    info = [i for i in (validation.get("info") or []) if i]
    if not errors and not warnings and not info:
        return None
    counts = []
    if errors:
        counts.append(f"{len(errors)} error" + ("" if len(errors) == 1 else "s"))
    if warnings:
        counts.append(f"{len(warnings)} warning" + ("" if len(warnings) == 1 else "s"))
    if info:
        counts.append(f"{len(info)} notice" + ("" if len(info) == 1 else "s"))
    # Errors, then the position-layer upgrade, then every other warning
    # (04-R23): the upgrade stays inside the first five named issues. A
    # stable sort, so the server's order holds within each group.
    warnings = sorted(warnings, key=_issue_rank)
    rendered = [line for line in (_issue_line(i) for i in errors + warnings + info) if line]
    shown = rendered[:_MAX_VALIDATION_ISSUES]
    remainder = len(rendered) - len(shown)
    if remainder > 0:
        shown.append(f"+{remainder} more")
    head = f"validation: {', '.join(counts)}"
    return f"{head} — {'; '.join(shown)}" if shown else head


def _execution_line(view: Any) -> str | None:
    """`execution: Execution(rebalance='buffered', buffer_threshold=0.2, …)`.

    For a strategy view only, and for the MODEL (Q-1846): the markdown the
    user reads keeps the card's label ("execution Buffered 0.2"), and this
    line names the same declaration in DSL an agent can copy — the R3 agent
    read "Buffered 0.2" and wrote `Execution(buffer=0.2)`. Derived from the
    view's own header, so no tool has to remember to set it.
    """
    if not isinstance(view, dict) or view.get("kind", "strategy") != "strategy":
        return None
    header = view.get("header")
    execution = header.get("execution") if isinstance(header, dict) else None
    params = execution.get("params") if isinstance(execution, dict) else None
    if not isinstance(params, dict):
        return None
    from ._strategy_view import execution_dsl

    dsl = execution_dsl(params)
    return f"execution: {dsl}" if dsl else None


def _args_text(args: Any) -> str:
    if not isinstance(args, dict):
        return ""
    return ", ".join(f"{k}={json.dumps(v, default=str)}" for k, v in args.items())


def resume_next(envelope: dict) -> str | None:
    """Spec 02 §2.4 #1(e) — a plan-wall refusal's resume as the `next` line.

    The executable call is `resume.verify_call.{tool, args}` (`_handoff`,
    review 06 M-5 #5): `{reason}: {tool}({args})`.
    """
    resume = envelope.get("resume")
    call = resume.get("verify_call") if isinstance(resume, dict) else None
    if not isinstance(call, dict) or not call.get("tool"):
        return None
    reason = str(call.get("reason") or "The same call").strip().rstrip(".")
    return f"{reason}: {call['tool']}({_args_text(call.get('args'))})"


def _view_kind(envelope: dict) -> str | None:
    view = envelope.get("view")
    if not isinstance(view, dict):
        return None
    return str(view.get("kind") or "strategy")


def _render_field(field: str, envelope: dict) -> str | None:
    """One catalogue field as its line's TEXT (the label is added by the caller)."""
    from ._backtest_view import (
        good_result_line,
        realism_line,
        reference_line,
        slice_line,
        window_line_for,
    )

    if field == "next":
        value = envelope.get("next")
        if isinstance(value, str) and value.strip():
            return value.strip()
        return resume_next(envelope)
    if field == "unchanged":
        if envelope.get("unchanged") is not True:
            return None
        from .strategy_compose import unchanged_line

        return unchanged_line(envelope.get("version"))
    if field == "window":
        view = envelope.get("view") if isinstance(envelope.get("view"), dict) else {}
        status = envelope.get("status") or view.get("status")
        window = envelope.get("window")
        if isinstance(window, dict) and isinstance(window.get("ran"), dict):
            # The clock the `config:` line names — the run's own commit's
            # declaration (`attach_run_config`), never re-derived here.
            config = view.get("config") if isinstance(view.get("config"), dict) else {}
            return window_line_for(window, status=status, clock=config.get("clock"))
        note = envelope.get("window_note")
        return note.strip() if isinstance(note, str) and note.strip() else None
    if field == "view.header.execution":
        line = _execution_line(envelope.get("view"))
        return line.removeprefix("execution: ") if line else None
    if field == "view.evidence.matches_version":
        view = envelope.get("view") if isinstance(envelope.get("view"), dict) else {}
        evidence = view.get("evidence") if view.get("kind", "strategy") == "strategy" else None
        if not isinstance(evidence, dict) or evidence.get("matches_version") is not False:
            return None
        return (
            f"false — the backtest numbers are v{evidence.get('version')}'s run; "
            f"v{view.get('version')} has no completed run"
        )
    if field == "reference":
        kind = _view_kind(envelope)
        if kind not in ("backtest", "comparison"):
            return None
        many = envelope.get("references")
        if isinstance(many, list) and many:
            # Every hold line a compare was asked for (`holds`, Q-1886).
            lines = [reference_line(r, comparison=kind == "comparison") for r in many]
            return "; ".join(line for line in lines if line) or None
        return reference_line(envelope.get("reference"), comparison=kind == "comparison")
    if field == "realism":
        return realism_line(envelope.get("realism"), envelope.get("capital_guide"))
    if field in ("basket", "exposure", "sides", "cost_model", "capital_guide"):
        block = envelope.get(field)
        line = block.get("line") if isinstance(block, dict) else None
        return line if isinstance(line, str) and line else None
    if field == "slice":
        return slice_line(envelope.get("slice"))
    if field == "periods":
        from ._backtest_view import periods_markdown

        return periods_markdown(envelope.get("periods"))
    if field == "good_result":
        return good_result_line(envelope.get("good_result"))
    if field == "validation":
        line = _validation_line(envelope.get("validation"))
        return line.removeprefix("validation: ") if line else None
    if field == "view.validation.deprecations":
        view = envelope.get("view") if isinstance(envelope.get("view"), dict) else {}
        if view.get("kind", "strategy") != "strategy":
            return None
        validation = view.get("validation") if isinstance(view.get("validation"), dict) else {}
        from ._known_issue import deprecations_line

        return deprecations_line(validation.get("deprecations"))
    if field == "source":
        if _view_kind(envelope) == "study":
            # RI-241 (07 §3.2 rules 9-10): a research envelope's `source` is the stored study form (up to 131,072
            # bytes; the owner's read, a plan's own) or a note's surface name, never the strategy DSL this line
            # draws, so a research tool's text never appends it (it is the editor's, not the model's).
            return None
        from ._strategy_view import requested_source_text

        return requested_source_text(envelope.get("source"), version=envelope.get("version"))
    if field == "view_source":
        from ._screener_view import view_source_text

        detail = envelope.get("detail") if isinstance(envelope.get("detail"), dict) else {}
        return view_source_text(envelope.get("view_source") or detail.get("view_source"))
    value = envelope.get(field)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def operational_lines(envelope: dict) -> list[str]:
    """The lines appended after `view.markdown` (spec 02 §2.4).

    One owner, so a tool that grows a new result line declares it HERE and
    every host gets it — rather than each tool re-deciding what the model is
    guaranteed to see. `deploy` rides the full profile only.
    """
    fields = _OPERATIONAL_FIELDS
    if not is_listed_profile():
        fields = fields + _FULL_PROFILE_FIELDS
    lines: list[str] = []
    for field, label, _cls in fields:
        text = _render_field(field, envelope)
        if text:
            lines.append(f"{label}: {text}")
    return lines


#: The first line of a card-backed result's text block (Q-1749). claude.ai
#: injects its own "the user can already see the result" note after a widget
#: renders; ChatGPT does not, and a model there restated the pipeline as a
#: code block and pasted the tearsheet URLs the card already carried. It is
#: a DESCRIPTION of what the user sees — never an instruction to a host or
#: its approval classifier (the Q-1748 class) — and it is conditional on the
#: host drawing cards, because a text host shows the markdown instead.
#:
#: Q-1804: the Q-1749 wording ended "restating them in the reply duplicates
#: the card" — advice about the reply, which the claude.ai agent read as a
#: conflict with a text block that carries every metric, and which is the
#: output-handling register ChatGPT's per-call review flags. The line states
#: only what the user is shown. Part C (decisions.md, 2026-09-23) measured
#: no host that renders the card from result-level data, so whether a card
#: is drawn is the descriptor's fact; this line cannot know it and says
#: "where", not "the user sees".
#:
#: R4 (2026-09-23, both hosts, Q-1896): agents still pasted "Backtest ID:
#: btr_…", "Strategy ID: str_…" and full app URLs under a card that already
#: carried them. The line now names what the card carries — the name, the
#: ids and the links — and what the ids and links in this text are for, as
#: facts. Still no instruction to the host and no imperative (the Q-1804
#: register; test_policy_scan scans it).
#:
#: Agent-surface-quality (2026-12-21, spec 01 §4 K): restored after R10A item 3 retired it (claude.ai drops the
#: server instructions that carried the fact), and reworded to the fact alone: what the card already shows, and
#: what the ids and links in this text are for. The R4 wording's "so a reply can call it by name" spoke about the
#: reply, which spec 01 §3 leaves out of every text (no reply-handling).
CARD_SHOWN_LINE = (
    "card: where the host draws Keel cards, the person already sees this result as a card with its name, ids and "
    "links; the ids and links in this text are for tool calls and for hosts without cards."
)

#: The same preface for a DRY RUN (Q-1896, the Q-1848 follow-up). A dry run's
#: card is one quiet row — `<name> · Draft check · revising|ready` — while its
#: markdown carries the parser and validator detail, so CARD_SHOWN_LINE's
#: "what follows is shown to the user" was false for it, and an agent that
#: relayed the text relayed parser internals the user never saw. A saved
#: version's card is the user-facing structure.
DRAFT_CHECK_LINE = (
    "card: where the host draws Keel cards, this dry run shows the user one "
    "row (name · Draft check · revising or ready); what follows is detail for "
    "the next edit."
)


def _research_usage_link(envelope: dict, tool_name: str, args: Any) -> dict:
    """``_research_commands.usage_refusal``: a research tool's argument refusal with its app link (RI-286); any
    other tool's envelope unchanged."""
    if not tool_name.startswith("keel_research_"):
        return envelope
    from ._research_commands import usage_refusal

    return usage_refusal(envelope, tool_name, args)


def _research_refusal_text(envelope: dict, lines: list[str]) -> str | None:
    """``_research_commands.refusal_text``: a research refusal's text, or
    ``None`` for an envelope that carries no research link (RI-237)."""
    from ._research_commands import refusal_text

    return refusal_text(envelope, lines)


def _error_json_after_lines(envelope: dict, envelope_json: str, lines: list[str]) -> str:
    """The error envelope as the text block's last part, without a view source
    its `view source:` line already printed (Q-3634) — the same source twice,
    once fenced and once JSON-escaped, is the bulk the text must not carry.
    Every other field stays byte for byte."""
    detail = envelope.get("detail")
    if not any(line.startswith("view source: ") for line in lines):
        return envelope_json
    if not isinstance(detail, dict) or "view_source" not in detail:
        return envelope_json
    trimmed = {**envelope, "detail": {k: v for k, v in detail.items() if k != "view_source"}}
    return json.dumps(trimmed, default=str)


def _is_dry_run(envelope: dict) -> bool:
    """The two named dry-run signals the strategy card reads (Q-1848)."""
    if envelope.get("dry_run") is True:
        return True
    view = envelope.get("view")
    return isinstance(view, dict) and str(view.get("status") or "").upper() == "PREVIEW"


def view_tool_result(envelope_json: str, tool_name: str | None = None) -> Any:
    """Split a view-carrying envelope into text + structured content.

    A text host (Claude Code, Codex CLI, Windsurf) gets ONE text block,
    and until now that block was the whole JSON envelope: the model read
    a nested graph and narrated it (00 §2.2). For a tool that carries a
    `view`, the text block becomes `view.markdown` — the same rendering
    the card draws, in the form a terminal can show — and the FULL
    envelope stays machine-reachable as `structuredContent`, which is
    also where the card's host adapter reads it from.

    **The markdown is not the whole text block** (BUILD §2.8). The MCP
    Apps draft says `structuredContent` is "not added to model context"
    while `content` is the "text representation for model context", and
    hosts vary. A backtest receipt is ONE line, so promoting it alone
    would shrink what the model is GUARANTEED to read to that line — and
    `next`, `nudge`, `quota_notice`, `error_message` / `info` and the
    validation issues are exactly the fields it must act on. They follow
    the markdown after a blank line, one per line, in that order.

    `tool_name` adds the result-level `_meta.ui.resourceUri` (BUILD
    §2.6) for a card-backed tool — the same resource the descriptor
    advertises, restated on the result where some hosts look for it.
    A result-level `openai/outputTemplate` is documented nowhere and is
    deliberately NOT emitted (decision D-o; it belongs to the probe).

    **An envelope with no markdown to promote** (an error envelope, a
    tool whose result carried no view) keeps its text block byte for
    byte — the JSON string, which on claude.ai is the ONLY thing the
    model reads (Part C probe (e): claude.ai hides `structuredContent`
    from the model) — and ALSO carries the envelope as
    `structuredContent` (Q-1785). ChatGPT hands a widget its result's
    `structuredContent` as `toolOutput` and nothing else, so an error
    that shipped only as text reached the card as `{}` and drew
    "No result to show here" instead of the error's own words.

    A string that is not a JSON object (unparseable output, a
    framework-level failure) becomes a text-only result: nothing that is
    not an envelope is ever dressed up as one, and a view tool's declared
    output schema (Q-1788) means FastMCP could not wrap a bare string.
    """
    # fastmcp is a hard dependency: an import failure here is a build error
    # to surface, never a reason to return a bare string (Q-2095 — fastmcp 4
    # removed `fastmcp.tools.tool`, and the old fallback turned every result
    # through here into a string FastMCP could not serve).
    from fastmcp.tools import ToolResult
    from mcp.types import TextContent

    try:
        envelope = json.loads(envelope_json)
    except (TypeError, ValueError):
        envelope = None
    if not isinstance(envelope, dict):
        return ToolResult(content=[TextContent(type="text", text=str(envelope_json))])

    card_kind = None
    if tool_name is not None:
        from keel.widgets import card_kind_for_tool

        card_kind = card_kind_for_tool(tool_name)
    channel_kind = kind_for_tool(tool_name) or _view_kind(envelope)

    meta: dict[str, Any] = {}
    if card_kind is not None:
        from keel.widgets import card_resource_uri

        meta["ui"] = {"resourceUri": card_resource_uri(card_kind)}

    if is_error_envelope(envelope):
        # The error envelope, every kind (spec 02 §2.2, R-27): the WHOLE
        # envelope in `structuredContent` (a refusal draws its calm card from
        # it alone — Q-1806), an empty card, and a text block that leads with
        # the human `message`, then the catalogue lines (the resume as `next`,
        # the `error:` and `quota:` data), then the envelope itself — so
        # claude.ai, which reads only this block, loses no field (R4).
        lines = operational_lines(envelope)
        # A research tool's refusal (RI-237; research spec 07 §3.2 rules 9 and
        # 11): its words, these lines and its next call, then "View in Keel:
        # {url}" last, with no envelope appended (it stays whole in
        # structuredContent). Any other error, or a research error with no
        # link, keeps the text below byte for byte.
        research = (
            _research_refusal_text(envelope, lines)
            if (tool_name or "").startswith("keel_research_")
            else None
        )
        if research is not None:
            # D-344 (2), CONFORM-MCP F3: the envelope follows, as on every other tool, so claude.ai (which reads
            # only this block) keeps the code, the fix and the near misses; the words lead and the link stays
            # with them.
            text = research + "\n\n" + _error_json_after_lines(envelope, envelope_json, lines)
        else:
            text = str(envelope.get("message") or "").strip()
            if lines:
                text += "\n\n" + "\n".join(lines)
            text += "\n\n" + _error_json_after_lines(envelope, envelope_json, lines)
        if card_meta_move():
            meta[CARD_META_KEY] = {}
        if card_kind is not None:
            # Card audit F4 (Q-9793): a card draws a person's line for a level 1 refusal (``detail.card_words``), never
            # the agent's message; the text above keeps the message whole.
            from ._card_words import refusal_card_words, with_card_limit_view

            envelope = with_card_limit_view(refusal_card_words(envelope))
        return ToolResult(
            content=[TextContent(type="text", text=text)],
            structured_content=envelope,
            **({"meta": meta} if meta else {}),
        )

    structured, card = (
        partition(envelope, channel_kind) if channel_kind in CHANNEL_MAP else (envelope, {})
    )
    # FR3 item 35: a local no-card session (level 1 on) is sent no card data; every other caller's meta is today's
    if card and not card_meta_unread():
        meta[CARD_META_KEY] = card

    view = envelope.get("view")
    markdown = view.get("markdown") if isinstance(view, dict) else None
    if not isinstance(markdown, str) or not markdown.strip():
        # No view to promote: the text block is the envelope JSON as today
        # (claude.ai's only channel) — byte for byte when nothing was
        # dropped, else without the dropped duplicates.
        text = envelope_json if structured == envelope else json.dumps(structured, default=str)
        return ToolResult(
            content=[TextContent(type="text", text=text)],
            structured_content=structured,
            **({"meta": meta} if meta else {}),
        )

    # No catalogue line ⇒ the text block is the markdown. A card-backed result
    # opens with CARD_SHOWN_LINE (spec 02 §2.6, R-9; retired by default from
    # R10A item 3 until agent-surface-quality restored it: claude.ai drops the
    # instructions head that says its fact); a dry run opens with
    # DRAFT_CHECK_LINE, which says what its own card leaves out.
    text = markdown
    # Level 1 (R3-G, T16): each level 1 key the answer carries, as a line of the text block (claude.ai's only
    # channel). Off, no envelope carries one, so the text is today's.
    extra_lines = operational_lines(envelope) + level1_lines(envelope, channel_kind)
    # Q-8430: a `next` the markdown already says is not said twice. The field still rides structuredContent, the
    # one channel ChatGPT keeps when a card renders (a plan's run call, an empty study list's way to start one);
    # the text block, the only channel claude.ai reads, already carries the same words.
    nxt = envelope.get("next")
    if isinstance(nxt, str) and nxt.strip() and nxt.strip() in markdown:
        extra_lines = [line for line in extra_lines if line != f"next: {nxt.strip()}"]
    if extra_lines:
        text = markdown.rstrip() + "\n\n" + "\n".join(extra_lines)
    if card_kind is not None:
        # A preface, not a trailer: the link line stays where the reader
        # looks for it (test_widgets pins it last).
        preface = (
            DRAFT_CHECK_LINE
            if _is_dry_run(envelope)
            else (None if card_line_retired() else CARD_SHOWN_LINE)
        )
        if preface is not None:
            text = preface + "\n\n" + text

    return ToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=structured,
        **({"meta": meta} if meta else {}),
    )


def status_wrapped_result(envelope_json: str) -> Any:
    """`keel_account_status` while the non-view probe arm is OFF (spec 02 §2.7 arm 3).

    An old ChatGPT connector holds the frozen `{"result": string}` output
    schema for this tool (R-25), so `structuredContent` keeps exactly that
    shape — the JSON envelope as one string — while the text block becomes
    the status view's markdown + its lines (§2.5). Every fact is in both
    carriers: the markdown and the JSON string each hold the whole result.
    """
    from fastmcp.tools import ToolResult

    result = view_tool_result(envelope_json, "keel_account_status")
    if not isinstance(result, ToolResult):
        return result
    structured = result.structured_content
    text = json.dumps(structured, default=str) if structured is not None else envelope_json
    return ToolResult(
        content=result.content,
        structured_content={"result": text},
        meta={"fastmcp": {"wrap_result": True}},
    )


#: Non-view tools whose text is reading material (spec 02 §2.2): rendered as
#: markdown under the non-view probe arm. Every other non-view tool keeps its
#: JSON envelope as text ("state and ids stay JSON text").
def _reading_renderers() -> dict[str, Any]:
    from ._reading_markdown import READING_RENDERERS

    return READING_RENDERERS


def _screen_markdown(envelope: dict) -> str | None:
    """A screen tool's compact lines (`_screener_commands.lines_result`): every
    screen tool that has markdown sends it as its one text block, never the
    JSON route response (Q-3634 — the curated list's JSON carried every
    screen's thumbnail series). The lines carry the ids the next call takes."""
    view = envelope.get("view")
    if not isinstance(view, dict) or view.get("kind") != "screener":
        return None
    markdown = view.get("markdown")
    return markdown if isinstance(markdown, str) and markdown.strip() else None


def text_only_result(envelope_json: str, tool_name: str) -> Any:
    """A non-view tool's result under the probe arm (R5): ONE text block and
    no `structuredContent` — reading material as markdown, state as JSON."""
    from fastmcp.tools import ToolResult
    from mcp.types import TextContent

    text = envelope_json
    renderer = (
        _screen_markdown
        if tool_name.startswith("keel_screener_")
        else _reading_renderers().get(tool_name)
    )
    if renderer is not None:
        try:
            envelope = json.loads(envelope_json)
        except (TypeError, ValueError):
            envelope = None
        if isinstance(envelope, dict) and not is_error_envelope(envelope):
            rendered = renderer(envelope)
            if isinstance(rendered, str) and rendered.strip():
                text = rendered
    return ToolResult(content=[TextContent(type="text", text=text)])


def receipt_result(envelope_json: str, tool_name: str | None = None) -> Any:
    """A research receipt tool's result (07 §2.2 "text (receipt line)": note,
    cancel and make_signal; RI-220).

    The text block is the receipt the handler wrote (`view.markdown`: 07 §4.8's
    and §4.11's words and their next call), then the operational lines; the
    served object rides as `structuredContent`, less the markdown the text
    carries, so `ref`, `next` and `progress` are fields a caller reads. Before
    this, FastMCP wrapped the envelope as `{"result": "<JSON string>"}` and
    the text block was that JSON. One shape in every flag state.

    Two catalogue lines are left out: `next`, because the receipt already
    names its next call (keel-api's `next` for a new signal is that same add
    call), and `source`, because a research envelope's `source` is the surface
    that wrote it (07 §4.8: `mcp_full`, `cli`, …), never the DSL that line
    draws. An error envelope, or a result that is not one, is
    `view_tool_result`'s (the whole envelope structured, Q-1785), told the
    tool so a research refusal's text ends with its app link (RI-237).
    """
    from fastmcp.tools import ToolResult
    from mcp.types import TextContent

    try:
        envelope = json.loads(envelope_json)
    except (TypeError, ValueError):
        envelope = None
    if not isinstance(envelope, dict):
        return view_tool_result(envelope_json)
    if is_error_envelope(envelope):
        return view_tool_result(envelope_json, tool_name)
    view = envelope.get("view") if isinstance(envelope.get("view"), dict) else {}
    markdown = view.get("markdown")
    structured = {k: v for k, v in envelope.items() if k != "view"}
    if view:
        structured["view"] = {k: v for k, v in view.items() if k != "markdown"}
    if not isinstance(markdown, str) or not markdown.strip():
        return ToolResult(
            content=[TextContent(type="text", text=envelope_json)],
            structured_content=structured,
        )
    lines = operational_lines({k: v for k, v in envelope.items() if k not in ("next", "source")})
    text = markdown.rstrip() + ("\n\n" + "\n".join(lines) if lines else "")
    return ToolResult(content=[TextContent(type="text", text=text)], structured_content=structured)


def live_result(envelope_json: str, tool_name: str) -> Any:
    """`keel_live_monitor` under the card-meta arm (R-21): the text block
    is the PARTITIONED envelope as JSON; the series and render hints move to
    the card. claude.ai's model reads nothing but this text block, so the
    full envelope here put every equity/history point in front of it — the
    render-only data "trim for model, keep for cards" takes out (Q-1894).

    The flag must not change the tool's SHAPE (R-25, review 2): an old
    connector holds the frozen `{"result": string}` output schema this tool
    publishes as a `-> str` tool, so `structuredContent` keeps exactly that
    shape — the partitioned envelope as one JSON string — the way
    `status_wrapped_result` keeps it for `keel_account_status`.
    """
    from fastmcp.tools import ToolResult
    from mcp.types import TextContent

    try:
        envelope = json.loads(envelope_json)
    except (TypeError, ValueError):
        return ToolResult(content=[TextContent(type="text", text=str(envelope_json))])
    if not isinstance(envelope, dict):
        return ToolResult(content=[TextContent(type="text", text=str(envelope_json))])
    structured, card = partition(envelope, "live", move_card=True)
    from keel.widgets import card_kind_for_tool, card_resource_uri

    meta: dict[str, Any] = {}
    card_kind = card_kind_for_tool(tool_name)
    if card_kind is not None:
        meta["ui"] = {"resourceUri": card_resource_uri(card_kind)}
    if card and not card_meta_unread():
        meta[CARD_META_KEY] = card
    meta["fastmcp"] = {"wrap_result": True}
    text = json.dumps(structured, default=str)
    return ToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content={"result": text},
        meta=meta,
    )


def registration_mode(tool_name: str) -> str:
    """How one tool's result crosses MCP — decided ONCE, from the flags.

    * ``view`` — markdown text + partitioned `structuredContent` + declared
      schema (the 12 view tools; `keel_account_status` only under the non-view arm);
    * ``status_wrapped`` — `keel_account_status` while the non-view arm is off;
    * ``live`` — `keel_live_monitor` under the card-meta arm;
    * ``receipt`` — 07 §2.2's three research text tools in every flag state:
      the receipt as text, the served object as `structuredContent`, no
      declared schema (RI-220);
    * ``text`` — every other tool under the non-view arm (R5);
    * ``legacy`` — today's `-> str` (FastMCP's `{"result": string}` wrapper).
    """
    from ._output_schemas import RESEARCH_RECEIPT_TOOLS

    if tool_name == "keel_screener_passing":
        return "text"
    if tool_name in RESEARCH_RECEIPT_TOOLS:
        return "receipt"
    if tool_name == "keel_account_status" and not nonview_text_only():
        return "status_wrapped"
    if tool_name in VIEW_TOOLS:
        return "view"
    if kind_for_tool(tool_name) == "live":
        return "live" if card_meta_move() else "legacy"
    if nonview_text_only():
        return "text"
    return "legacy"


def listed_fee_envelope(envelope_json: str) -> str:
    """``envelope_json`` with every string value named in the listed connector's fee words (Q-11066), on the listed
    profile; every other profile's envelope, and a listed one that does not carry the name, byte for byte.

    The one listed pass over a whole result: :func:`result_for_mode` runs it before the envelope is split into its
    channels, so the text block, ``structuredContent`` and the card's ``_meta`` all come from the swapped envelope, in
    every registration mode, and no tool's raw keel-api field can carry "Keel's builder fee" past it
    (``_listed_projection.listed_fee_strings``; the phrase map is ``listed_fee_words``, the text path's own). Keys are
    never touched. A body that is not JSON is a plain string value, swapped whole.
    """
    if not is_listed_profile():
        return envelope_json
    from pipeline_engine.backtest_config import BUILDER_FEE, listed_fee_words

    # JSON writes the name's characters as they are (an apostrophe and spaces are never escaped), so a body without
    # the name needs no parse and is returned as it came.
    if BUILDER_FEE not in envelope_json:
        return envelope_json
    from ._listed_projection import listed_fee_strings

    try:
        envelope = json.loads(envelope_json)
    except ValueError:
        return listed_fee_words(envelope_json)
    return json.dumps(listed_fee_strings(envelope), default=str)


def result_for_mode(mode: str, envelope_json: str, tool_name: str) -> Any:
    """The FastMCP result for one envelope, in this tool's registration mode.

    On Claude only, a plan-limit refusal or a near notice carries Keel's plans
    link in both channels: its last talking point (``with_talking_point``,
    Q-10610) and, where the text lacks it, one more text block
    (``keel.plans_link.at_boundary``, QD-102); every other client's result is
    unchanged.

    Every mode stamps MCP ``isError`` on an error envelope (Q-2273 B1): a
    Keel tool RETURNS its failures (Q-1731 — raising would render only
    ``str(exc)`` and drop the ``structuredContent`` a refusal card draws
    from), so the wire bit is the only machine signal a host gets that the
    call failed. The envelope itself is unchanged.
    """
    from keel.plans_link import at_boundary, with_talking_point

    # Q-11066: on the listed connector the whole result names Keel's fee as its text does (D-12), data included.
    envelope_json = listed_fee_envelope(envelope_json)
    # QD-102, Q-10610: on Claude only, the plans-link line rides the structured result too (its last talking point),
    # for a host whose model reads `structuredContent` alone. Every other client: the same string.
    envelope_json = with_talking_point(envelope_json)
    if mode == "view":
        from ._output_schemas import published_refusal

        # Round 3b item 1 (RW-1): a refusal-shape key the published schema cannot hold is left out.
        result = view_tool_result(published_refusal(envelope_json, tool_name), tool_name)
    elif mode == "status_wrapped":
        result = status_wrapped_result(envelope_json)
    elif mode == "live":
        result = live_result(envelope_json, tool_name)
    elif mode == "text":
        result = text_only_result(envelope_json, tool_name)
    elif mode == "receipt":
        result = receipt_result(envelope_json, tool_name)
    else:
        result = envelope_json
    result = with_level1_card(result, tool_name)
    # QD-102: on Claude only, a plan limit's and a near notice's instruction to give the person Keel's plans page,
    # as one more text block (unless the text already carries it), and the hand-over of any plans link recorded.
    # Every other client: `result` as it came.
    return at_boundary(_flag_error(result, envelope_json), envelope_json)


#: The card-only key that tells a card its caller has level 1 on (R8C item 7, Q-9797).
CARD_LEVEL1_KEY = "level1"


def with_level1_card(result: Any, tool_name: str) -> Any:
    """``result`` with ``_meta["keel/card"]["level1"] = True`` for a card tool's answer to a caller with level 1 on.

    The card's level 1 styles key on it (``body[data-level1]``, set by the host adapter from the merged card data),
    so a change that reaches level 1 accounts only (the F10 to F12 type, contrast and tap-target fixes) needs no
    envelope field the model would read: ``_meta`` is the card-only channel no host gives the model. Level 1 off, a
    tool with no card, a local session that draws no card (``card_meta_unread``) and a bare string result (the legacy
    ``-> str`` mode, which carries no ``_meta``) are returned as they came, byte for byte.
    """
    from keel.widgets import card_kind_for_tool

    from ._toolsets import level1_on

    if card_kind_for_tool(tool_name) is None or not hasattr(result, "content") or not level1_on():
        return result
    if card_meta_unread():
        return result
    meta = dict(getattr(result, "meta", None) or {})
    card = dict(meta.get(CARD_META_KEY) or {})
    card[CARD_LEVEL1_KEY] = True
    meta[CARD_META_KEY] = card
    result.meta = meta
    return result


def _flag_error(result: Any, envelope_json: str) -> Any:
    """``result`` with ``is_error`` set when ``envelope_json`` is an error
    envelope; any other result is returned untouched (byte for byte).

    MCP clients skip output-schema validation on an error result
    (`mcp.client.session.ClientSession.call_tool`), so a view tool's error
    keeps its envelope as `structuredContent` for the card (Q-1785). A
    legacy `-> str` tool's error is built the way FastMCP wraps that
    tool's string (`{"result": <text>}` + the wrap marker), plus the bit.
    """
    try:
        envelope = json.loads(envelope_json)
    except (TypeError, ValueError):
        return result
    if not is_error_envelope(envelope):
        return result
    # Q-7927: a plan limit is an expected outcome, not a tool failure; it keeps
    # its envelope (code, words, retryable false) and goes without the bit.
    if is_plan_limit_envelope(envelope):
        return result
    # Research spec 14 SC-2 (Q-8790): so is a study plan the checker did not
    # accept, a compile that found issues in what the caller wrote.
    if is_plan_issues_envelope(envelope):
        return result
    from fastmcp.tools import ToolResult
    from mcp.types import TextContent

    if isinstance(result, ToolResult):
        return result.model_copy(update={"is_error": True})
    text = str(result)
    return ToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content={"result": text},
        meta={"fastmcp": {"wrap_result": True}},
        is_error=True,
    )


def declared_cards_now() -> bool | None:
    """Round L2, I-13 (A-15, A-16): whether the MCP client of the call in progress declared the MCP Apps extension
    (it draws cards). Read from the session's declared capabilities, which the local server has from ``initialize``
    and the hosted server from each request on the 2026-07-28 wire. None outside an MCP call (the CLI, a direct
    handler call), or when the client declared no capabilities: today's answer."""
    from fastmcp.server.dependencies import get_context

    try:
        session = get_context().session
    except RuntimeError:  # no active MCP context or session: not an MCP call
        return None
    capabilities = getattr(session, "client_capabilities", None)
    if capabilities is None:
        capabilities = getattr(getattr(session, "client_params", None), "capabilities", None)
    return declared_card_capability(capabilities)


def _make_param_synthesized_handler(tool: OutcomeTool, toolsets: frozenset[str]):
    """Wrap the dispatch handler with parameters generated from JSON schema.

    FastMCP needs a real function signature with type annotations to
    derive the MCP tool's inputSchema. We synthesise one here.

    All synthesized params are OPTIONAL (default None) regardless of
    whether the schema marks them required — we want required-arg
    validation to happen in our spec §13.5 envelope (`_make_handler`)
    rather than as a raw pydantic stacktrace upstream. The schema
    keeps its `required: [...]` list so `tools/list` still tells the
    agent which args are mandatory; `_make_handler` enforces it.

    FastMCP does NOT support `**kwargs` in tool signatures
    (function_parsing.py rejects with `ValueError`), so we synthesize an
    exact signature and handle unknown-argument ValidationError at the
    registered tool object layer.
    """
    schema = effective_input_schema(tool)
    properties: dict = schema.get("properties", {})

    inner = _make_handler(tool, toolsets)
    mode = registration_mode(tool.name)

    # `_make_handler` stays the one envelope serialiser (every direct caller
    # and every test keeps its JSON string); the split into a text block +
    # channels, and the `isError` bit on a failure (Q-2273 B1), happen HERE,
    # at the FastMCP boundary, which is the only layer that can carry them.
    # A legacy tool's SUCCESS is still the bare string FastMCP wraps itself.
    def impl(**kwargs: Any) -> Any:
        # I-13: the handler (a data page's size, L2-31) and the partition (L2-31, L2-93) read whether this client
        # draws cards; bound for the one call.
        with client_cards_context(declared_cards_now()):
            return result_for_mode(mode, inner(**kwargs), tool.name)

    # The frozen-catalog arguments this profile drops ride the signature
    # too, so FastMCP's own validation accepts them; the published schema
    # (`_mcp_parameters_schema`) still omits them. A renamed parameter's
    # old name rides the same way, typed as its new name but WITHOUT its
    # default: the old name must reach `_make_handler` only when the caller
    # sent it (Q-2267), where it wins over the new name's synthesized default.
    properties = {
        **properties,
        # Level 1 inputs (lane D1) ride the signature whatever the caller's
        # /v1/me block said when this server was built, so a call that carries
        # one reaches `_base.level1_guard` (honoured, or refused in words that
        # say the service does not support it yet) and is never FastMCP's
        # "unexpected keyword". The published schema still follows the block.
        **{
            name: {k: v for k, v in spec.items() if k != LEVEL1_INPUT_KEY}
            for name, spec in tool.input_schema.get("properties", {}).items()
            if name in _accepted_level1_inputs(tool) and name not in properties
        },
        **{
            name: tool.input_schema.get("properties", {}).get(name, {})
            for name in sorted(ignored_arguments(tool))
            if name not in properties
        },
        **{
            old_name: {k: v for k, v in properties.get(new_name, {}).items() if k != "default"}
            for old_name, new_name in sorted(param_aliases(tool).items())
            if old_name not in properties
        },
    }
    params: list[str] = []
    for prop, prop_schema in properties.items():
        py_type = _json_type_to_py(prop_schema)
        # Always include a default so pydantic never raises
        # `missing_argument` upstream — required-arg enforcement lives
        # in `_make_handler`'s envelope-emitting check.
        default = prop_schema.get("default")
        default_repr = repr(default) if default is not None else "None"
        params.append(f"{prop}: {py_type} = {default_repr}")

    params_str = ", ".join(params)
    args_dict_str = ", ".join(f"'{p}': {p}" for p in properties) if properties else ""

    # A view-carrying tool returns either the JSON string or a
    # ToolResult, so it declares no return type: an inferred `-> str`
    # output schema would tell a strict client to expect
    # `{"result": "<string>"}` and then be handed the envelope object.
    # `status_wrapped` KEEPS `-> str` on purpose: that inferred wrapper is
    # the frozen schema old connectors hold (R-25).
    returns = " -> str" if mode in ("legacy", "status_wrapped", "live") else ""
    func_src = f"def {tool.name}({params_str}){returns}:\n    return _impl(**{{{args_dict_str}}})\n"
    local_ns: dict[str, Any] = {"_impl": impl}
    exec(func_src, local_ns)  # noqa: S102 — controlled code-generation, no user input
    fn = local_ns[tool.name]
    fn.__doc__ = effective_description(tool)
    fn.__module__ = "keel.tools.outcomes._mcp_adapter"
    return fn


def _strip_cli_schema_extensions(value: Any) -> Any:
    """Remove CLI-only schema hints before publishing the MCP schema."""
    if isinstance(value, dict):
        return {
            k: _strip_cli_schema_extensions(v)
            for k, v in value.items()
            if not k.startswith("x-cli-")
        }
    if isinstance(value, list):
        return [_strip_cli_schema_extensions(v) for v in value]
    return value


def _mcp_parameters_schema(tool: OutcomeTool) -> dict:
    """Schema shown in MCP tools/list.

    FastMCP's inferred schema loses important contract details because
    all synthesized parameters are optional by design. Publish Keel's
    declared schema instead so agents can see required fields, enum
    values, formats, descriptions, and top-level strictness before they
    call the tool.
    """
    return _strip_cli_schema_extensions(effective_input_schema(tool))


def as_one_item_lists(tool_name: str, args: Any) -> Any:
    """``args`` with each of the tool's ``_toolsets.ONE_ITEM_LISTS`` parameters
    sent as one bare string made a one-item list (Q-8739); anything else, an
    empty string or text starting with ``[`` included, is returned as sent."""
    names = ONE_ITEM_LISTS.get(tool_name)
    if not names or not isinstance(args, dict):
        return args
    out = dict(args)
    for name in names:
        value = out.get(name)
        if isinstance(value, str) and value.strip() and not value.lstrip().startswith("["):
            out[name] = [value]
    return out


def with_argument_synonyms(tool_name: str, args: Any) -> tuple[Any, dict[str, Any] | None]:
    """``args`` with each ``_toolsets.ARGUMENT_SYNONYMS`` name read as the input it means and each
    ``_toolsets.VALUE_SYNONYMS`` value as the listed value: ``(args, None)``. When a synonym and its input both arrive
    with different values, ``(args as sent, refusal)``: the usage refusal naming both, whose next call is the same
    call with the input left to fill. Nothing else is renamed or guessed; an unlisted name reaches validation as
    sent and is refused there as unexpected (agent-surface-quality D1, D2)."""
    names = ARGUMENT_SYNONYMS.get(tool_name) or {}
    values = VALUE_SYNONYMS.get(tool_name) or {}
    if not isinstance(args, dict) or not (names or values):
        return args, None
    out = dict(args)
    for sent, published in names.items():
        if sent not in out:
            continue
        value = out.pop(sent)
        if value is None:
            continue
        held = out.get(published)
        if held is not None and held != value:
            out.pop(published, None)
            return args, _synonym_conflict(tool_name, sent, published, value, held, out)
        out[published] = value
    for name, listed in values.items():
        value = out.get(name)
        if isinstance(value, str) and value.strip().lower() in listed:
            out[name] = listed[value.strip().lower()]
    return out, None


def _synonym_conflict(
    tool_name: str, sent: str, published: str, value: Any, held: Any, rest: dict[str, Any]
) -> dict[str, Any]:
    """The usage refusal of a call that sent ``sent`` and ``published`` (one input) with two different values."""
    from keel.hosting import record_outcome

    record_outcome(is_error=True)
    reason = f"`{tool_name}` takes one `{published}`."
    return refusal_shape(
        envelope_error(
            code="usage_error",
            message=(
                f"Invalid arguments to {tool_name}: `{sent}` and `{published}` are one input and arrived with "
                f"different values ({json.dumps(value, default=str)} and {json.dumps(held, default=str)})."
            ),
            what_was_expected=f"One value for `{published}` (`{sent}` is read as `{published}`).",
            example={published: held},
            suggested_next_action={
                "tool": tool_name,
                "args": {**rest, published: None},
                "reason": reason,
            },
        ),
        tool=tool_name,
        args={**rest, published: None},
    )


def _union_branches(schema: Any) -> list[dict]:
    """The branches of a parameter written as ``oneOf``/``anyOf`` with no
    top-level ``type`` or ``enum`` (``costs``, the screener ``view``), else []."""
    if not isinstance(schema, dict) or "type" in schema or "enum" in schema:
        return []
    branches = schema.get("oneOf") or schema.get("anyOf")
    if not isinstance(branches, list):
        return []
    return [b for b in branches if isinstance(b, dict)]


def _and_join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _branch_words(branch: dict) -> str:
    """One union branch as the refusal says it: ``an object with fee and
    slippage``, ``"none"``, ``a string``. Declared names and values only."""
    if "enum" in branch:
        return " or ".join(json.dumps(v) for v in branch["enum"])
    kind = branch.get("type")
    if kind == "object":
        required = [str(k) for k in branch.get("required") or []]
        return f"an object with {_and_join(required)}" if required else "an object"
    return {
        "string": "a string",
        "integer": "a whole number",
        "number": "a number",
        "boolean": "true or false",
        "array": "a list",
    }.get(str(kind), "a value")


def union_type_words(name: str, schema: Any) -> str | None:
    """What a union parameter takes, for a value of a type none of its
    branches takes (Q-8739): ``costs takes an object with fee and slippage,
    or "none"``. ``None`` for a parameter that is not a ``oneOf``/``anyOf``.

    Replaces pydantic's per-branch messages, which named whichever member
    type the synthesized signature listed (until Q-8739, only ``str``)."""
    branches = _union_branches(schema)
    if not branches:
        return None
    words = [_branch_words(b) for b in branches]
    sep = ", or " if any(" with " in w for w in words) else " or "
    return f"{name} takes {sep.join(words)}"


def union_missing_words(name: str, schema: Any, value: Any) -> str | None:
    """For an object sent to a union parameter whose ONE object branch
    requires keys the object lacks: ``costs needs slippage as well as fee``
    (Q-8739). ``None`` otherwise. Names only the schema's declared keys, never
    a key or value the caller sent."""
    if not isinstance(value, dict):
        return None
    objects = [b for b in _union_branches(schema) if b.get("type") == "object"]
    if len(objects) != 1:
        return None
    required = [str(k) for k in objects[0].get("required") or []]
    missing = [k for k in required if k not in value]
    if not missing:
        return None
    present = [k for k in required if k in value]
    return f"{name} needs {_and_join(missing)}" + (
        f" as well as {_and_join(present)}" if present else ""
    )


#: The reason an argument refusal gives when every problem is a value's shape
#: (Q-8739). The unknown-or-missing sentences are kept as they were for any
#: refusal that names an unknown or missing argument.
SHAPE_REASON = (
    "Re-call `{tool}` with each argument named above in a shape its inputSchema declares."
)


def _usage_example_and_action(
    tool_name: str,
    props: dict,
    required: list[str],
    failing: list[str],
    reason: str,
    *,
    only_failing: bool = False,
) -> tuple[dict, dict]:
    """``example`` and ``suggested_next_action`` of an argument refusal.

    A tool with no required argument whose bare call is refused names a worked
    call instead (``_research_commands.usage_call``, Q-8739): the next action
    is that call, and ``example`` keeps only the descriptions of the arguments
    that failed. Every other tool keeps the shape this envelope has had since
    2026-05-23: every argument's description, and the required names to fill.

    I-2 (round 3d; level 1 only, ``only_failing``): a refusal of wrong values alone (no unknown argument) carries
    the descriptions of the inputs that failed, not every input's (``compose(base=2)`` answered 4.7 to 9.8 KB of
    descriptions, b1 ``mcp-14-01``, a2 ``h-67``). The next action is unchanged."""
    worked = None
    if not required and tool_name.startswith("keel_research_"):
        from ._research_commands import usage_call

        worked = usage_call(tool_name)
    if worked is not None:
        args, worked_reason = worked
        example = {k: props[k].get("description", "") for k in failing if k in props}
        return example, {"tool": tool_name, "args": args, "reason": worked_reason}
    named = [k for k in failing if k in props] if only_failing else []
    example = {k: props[k].get("description", "") for k in (named or sorted(props))}
    return example, {"tool": tool_name, "args": {k: None for k in required}, "reason": reason}


def _validation_error_envelope(tool: OutcomeTool, raw_error: Exception) -> dict:
    """Convert FastMCP/Pydantic argument validation into the Keel error shape."""
    schema = effective_input_schema(tool)
    props: dict = schema.get("properties", {})
    known = sorted(props)
    details = []
    try:
        # Pydantic ValidationError exposes machine-readable details.
        # fastmcp's re-raised ValidationError has no .errors() but chains
        # the pydantic original via __cause__ — read through the chain.
        source = raw_error if hasattr(raw_error, "errors") else raw_error.__cause__
        errors = source.errors()  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001 — pydantic detail extraction best-effort → empty details on failure
        errors = []

    unexpected: list[str] = []
    invalid: list[str] = []
    # Declared arguments whose value was refused, in the order first refused.
    failing: list[str] = []
    for err in errors:
        loc = err.get("loc") or ()
        field = str(loc[0]) if loc else "argument"
        err_type = str(err.get("type") or "")
        if err_type == "unexpected_keyword_argument":
            unexpected.append(field)
            continue
        # A union parameter gets one clause naming what it takes (Q-8739),
        # however many member types pydantic tried.
        union = union_type_words(field, props.get(field))
        if union is None:
            invalid.append(f"{field}: {err.get('msg', err_type)}")
        elif field not in failing:
            invalid.append(union)
        if field in props and field not in failing:
            failing.append(field)

    if unexpected:
        details.append(
            "unexpected argument(s) "
            + ", ".join(sorted(unexpected))
            + f" (known: {', '.join(known) or '(none)'})"
        )
    if invalid:
        details.append("invalid argument value(s): " + "; ".join(invalid))
    if not details:
        details.append(str(raw_error))

    if invalid and not unexpected:
        reason = SHAPE_REASON.format(tool=tool.name)
    else:
        reason = (
            f"Re-call `{tool.name}` using only the named arguments from "
            "`tools/list`; drop unknown arg names and fill required fields."
        )
    from ._toolsets import level1_on

    example, action = _usage_example_and_action(
        tool.name,
        props,
        list(schema.get("required", [])),
        failing,
        reason,
        only_failing=bool(invalid) and not unexpected and level1_on(),
    )
    return refusal_shape(
        envelope_error(
            code="usage_error",
            message=f"Invalid arguments to {tool.name}: " + "; ".join(details) + ".",
            what_was_expected=(
                f"An arguments object matching the tool's inputSchema "
                f"(required={schema.get('required', [])}, known={known})."
            ),
            example=example,
            suggested_next_action=action,
        ),
        tool=tool.name,
    )


def _wrap_fastmcp_validation_errors(tool_obj: Any, outcome: OutcomeTool) -> None:
    """Patch one FastMCP tool object to return structured validation errors.

    FastMCP validates call arguments against the generated Python
    function signature before invoking our handler. That is correct for
    rejecting unknown fields, but the raw Pydantic error is not useful
    to agents. Wrapping `run` here keeps the exact-signature behavior
    while preserving Keel's structured error contract.
    """
    # fastmcp >= 3.4.1 catches the pydantic ValidationError inside
    # FunctionTool.run and re-raises its OWN fastmcp.exceptions.ValidationError
    # (chained via __cause__), so catching only pydantic's class lets the
    # framework error leak raw to the agent. Catch both, explicitly.
    from fastmcp.exceptions import ValidationError as _FastMCPValidationError
    from pydantic import ValidationError

    _validation_errors: tuple[type[Exception], ...] = (ValidationError, _FastMCPValidationError)

    from keel.hosting import record_outcome

    original_run = tool_obj.run

    async def run_with_keel_validation(arguments: dict[str, Any]):
        # Agent-surface-quality D1/D2: an enumerated synonym (`run_id` for `backtest_id`, `month` for `monthly`) is
        # read as the input it means before FastMCP's signature, which publishes one name, refuses it as unknown.
        arguments, conflict = with_argument_synonyms(outcome.name, arguments)
        if conflict is not None:
            return result_for_mode(
                registration_mode(outcome.name), json.dumps(conflict, default=str), outcome.name
            )
        try:
            # Before FastMCP validates (Q-8739): its signature types these
            # parameters `list`, so a bare item never reached the handler.
            return await original_run(as_one_item_lists(outcome.name, arguments))
        except _validation_errors as e:
            # This is the second place a tool error is serialised, beside
            # `_make_handler`, and it stamps the request outcome slot the
            # same way (Q-2557): on the hosted path FastMCP refuses every
            # unknown argument and every wrong-typed value HERE, before the
            # handler's own pre-flight runs, and an unstamped refusal was
            # audited ALLOW with no outcome and counted as a success.
            # Outside a hosted request `record_outcome` is a no-op.
            record_outcome(is_error=True)
            envelope_json = json.dumps(
                _research_usage_link(
                    _validation_error_envelope(outcome, e), outcome.name, arguments
                ),
                default=str,
            )
            # The same channel rule as every other result this tool returns:
            # a view tool's error rides as structuredContent (Q-1785) and its
            # declared schema (Q-1788) cannot take a bare string; a text-only
            # tool stays one text block; every mode sets `isError` (Q-2273).
            return result_for_mode(registration_mode(outcome.name), envelope_json, outcome.name)

    # FunctionTool is a Pydantic model and disallows assigning undeclared
    # attributes through normal setattr. `run` is a class method, so use
    # object.__setattr__ for this per-instance adapter.
    object.__setattr__(tool_obj, "run", run_with_keel_validation)


def _json_type_to_py(schema: dict) -> str:
    """Map a JSON Schema primitive type to a Python annotation string."""
    t = schema.get("type")
    if "enum" in schema:
        # An integer enum (keel_paper_deploy's simulated_capital presets, S06
        # §3.2.2) takes an int, so an agent's 10000 is not refused as a
        # non-string; the declared-choices wrapper still holds the value to
        # the enum. Every other enum is a string enum (no tool declared a
        # non-string enum before this arm).
        values = schema["enum"]
        if t == "integer" and all(type(v) is int for v in values):
            return "int"
        return "str"
    if isinstance(t, list):
        # A union such as `version` (`integer | string`): pydantic's strict
        # str would refuse the integer an agent naturally sends, so the
        # synthesized signature takes either and the handler normalises.
        members = [_json_type_to_py({"type": m}) for m in t if m != "null"]
        return " | ".join(dict.fromkeys(members)) or "str"
    branches = _union_branches(schema)
    if branches:
        # A union written as `oneOf`/`anyOf` with no top-level type (Q-8739):
        # research's `costs` (an object or "none") and the screener `view` (a
        # string or an object). FastMCP validates against this signature, not
        # the published schema, so the "str" fallback below refused every
        # object these parameters declare, the documented costs object too.
        members = [m for b in branches for m in _json_type_to_py(b).split(" | ")]
        return " | ".join(dict.fromkeys(members)) or "str"
    if t == "boolean":
        return "bool"
    if t == "integer":
        return "int"
    if t == "number":
        return "float"
    if t == "array":
        return "list"
    if t == "object":
        return "dict"
    return "str"


def registration_order(outcomes: dict[str, OutcomeTool]) -> list[OutcomeTool]:
    """The order tools are registered (and so listed) in: every tool as before,
    then Research's last (07 §5.3, AT-26: power-user tools come last). The
    relative order of every other tool is untouched, so a listing with Research
    not served is the frozen head byte for byte."""
    tools = list(outcomes.values())
    return [t for t in tools if not t.name.startswith("keel_research_")] + [
        t for t in tools if t.name.startswith("keel_research_")
    ]


def register_all(mcp_server: Any, outcomes: dict[str, OutcomeTool]) -> None:
    """Attach every outcome tool to the MCP server, filtered by KEEL_TOOLSETS.

    Tools whose toolset is not in the active set are NOT registered;
    they don't appear in `tools/list` and `tools/call` returns
    "tool not found" if invoked anyway.
    """
    from fastmcp.tools.function_tool import FunctionTool
    from mcp.types import ToolAnnotations

    from keel.widgets import tool_ui_meta

    from ._output_schemas import output_schema_for

    toolsets = load_toolsets()
    for tool in registration_order(outcomes):
        if not is_tool_loaded(
            tool.toolset,
            toolsets,
            local_only=tool.local_only,
            name=tool.name,
            cli_only=tool.cli_only,
        ):
            continue
        fn = _make_param_synthesized_handler(tool, toolsets)
        raw_annotations = effective_annotations(tool)
        annotations = (
            ToolAnnotations(**raw_annotations)
            if isinstance(raw_annotations, dict)
            else raw_annotations
        )
        # A view tool declares its envelope schema (Q-1788, narrowed to its
        # `structuredContent` home by spec 02 §2.8); a text-only result
        # publishes NO schema (R5); a legacy tool — and the live monitor in
        # either flag state (R-25: the card-meta arm must not change its
        # shape) — keeps FastMCP's inferred `{"result": <string>}` wrapper.
        # A research receipt tool publishes none either: its object is the
        # served one (07 §3.3, RI-220).
        mode = registration_mode(tool.name)
        declared = output_schema_for(tool.name) if mode == "view" else None
        schema_kw: dict[str, Any] = {}
        if declared is not None:
            schema_kw["output_schema"] = declared
        elif mode in ("text", "receipt"):
            schema_kw["output_schema"] = None
        tool_obj = FunctionTool.from_function(
            fn,
            name=tool.name,
            description=effective_description(tool),
            annotations=annotations,
            # Card-backed tools advertise their MCP Apps widget +
            # ChatGPT Apps SDK template (spec 06 R2); None for the rest.
            meta=tool_ui_meta(tool.name),
            **schema_kw,
        )
        tool_obj.parameters = _mcp_parameters_schema(tool)
        _wrap_fastmcp_validation_errors(tool_obj, tool)
        mcp_server.add_tool(tool_obj)


def loaded_tool_names(outcomes: dict[str, OutcomeTool]) -> list[str]:
    """Return the names of tools that would be registered under the
    current `KEEL_TOOLSETS`. Used by `keel_account_status`."""
    toolsets = load_toolsets()
    return sorted(
        t.name
        for t in outcomes.values()
        if is_tool_loaded(
            t.toolset, toolsets, local_only=t.local_only, name=t.name, cli_only=t.cli_only
        )
    )
