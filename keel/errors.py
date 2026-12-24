"""Structured errors with exit codes for agent-friendly error handling.

Exit codes:
    0 = success
    1 = general failure
    2 = usage error (bad args)
    3 = not found
    4 = authentication failed
    5 = conflict (already exists)
    6 = insufficient entitlements
    7 = validation failed
"""

from __future__ import annotations

import functools
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from keel import limit_copy as _lc


#: ``what_was_expected`` when an error says nothing more: no reader is told to act on it.
NOTHING_SAID = "Valid input matching the tool's schema."


class KeelError(Exception):
    """Base error with structured fields for agent consumption."""

    error_code: str = "error"
    exit_code: int = 1

    retryable: bool = False

    # Subclasses can declare a recovery tool the agent should call next
    # (e.g. AuthError → "keel_auth_login"). Surfaces in
    # `to_envelope()["suggested_next_action"]["tool"]` so MCP agents
    # don't have to parse human-readable hints.
    recovery_tool: str | None = None
    recovery_tool_args: dict | None = None

    def __init__(
        self,
        message: str,
        *,
        error_code: str | None = None,
        exit_code: int | None = None,
        suggestion: str | None = None,
        docs_url: str | None = None,
        retryable: bool | None = None,
        input: dict | None = None,
    ) -> None:
        super().__init__(message)
        if error_code is not None:
            self.error_code = error_code
        if exit_code is not None:
            self.exit_code = exit_code
        if retryable is not None:
            self.retryable = retryable
        self.suggestion = suggestion
        self.docs_url = docs_url
        self.input = input
        #: The server's STRUCTURED refusal (Q-1742): its machine ``code`` and
        #: any sibling fields (``requested_start``, ``issues`` …), exactly as
        #: sent. Rides the envelope as ``detail`` so an agent branches on
        #: ``detail.code`` — the code never belongs in the human ``message``.
        self.detail: dict | None = None
        #: The refusal's cause (:data:`REFUSAL_CAUSES`) where the code that
        #: builds it knows it; ``None`` derives it (:func:`refusal_cause`).
        #: Served only with level 1 on (:func:`refusal_shape`).
        self.cause: str | None = None
        #: The call that would work, ``{"tool", "args"[, "reason", "after"]}``,
        #: where the builder knows one that ``suggested_next_action`` does not
        #: carry. Served as ``next_call``, level 1 on, and only for a tool the
        #: surface lists.
        self.next_call: dict | None = None

    def to_dict(self) -> dict:
        """Legacy CLI error shape — kept for any caller that still reads it.
        New tools should use `to_envelope()` for the spec §13.5 shape.
        """
        d: dict = {
            "error": self.error_code,
            "message": str(self),
            "exit_code": self.exit_code,
            "retryable": self.retryable,
        }
        if self.suggestion:
            d["suggestion"] = self.suggestion
        if self.docs_url:
            d["docs_url"] = self.docs_url
        if self.input:
            d["input"] = self.input
        return d

    def to_envelope(self) -> dict:
        """The envelope every surface serves: :meth:`envelope_fields`, plus,
        with level 1 on, the one refusal shape (:func:`refusal_shape`).
        Level 1 off, it is exactly :meth:`envelope_fields`."""
        return refusal_shape(self.envelope_fields(), cause=self.cause, next_call=self.next_call)

    def envelope_fields(self) -> dict:
        """Spec §13.5 5-field error envelope. Used by both CLI and MCP
        adapters so agents get the same structured shape regardless of
        access channel. A subclass adds its own fields here, not in
        :meth:`to_envelope`, so the refusal shape reads them.

        Fields:
          code                  — stable identifier
          message               — human-readable summary
          what_was_expected     — expected input or precondition
          example               — request body that WOULD work (best-effort)
          suggested_next_action — ``{tool, args[, reason, docs_url]}``

        ``suggested_next_action`` carries `reason` only when a recovery
        tool is set — otherwise the reason just echoed ``what_was_expected``
        verbatim, which doubled the noise the agent had to parse without
        adding any information. With no recovery tool, the block collapses
        to ``{"tool": null, "args": {}}`` — an unambiguous signal of "no
        automated next action; read what_was_expected".
        """
        next_action: dict = {
            "tool": self.recovery_tool,
            "args": dict(self.recovery_tool_args or {}),
        }
        if self.recovery_tool and self.suggestion:
            # Reason describes WHY this specific tool fixes the error —
            # genuinely distinct from what_was_expected when a tool is named.
            next_action["reason"] = self.suggestion
        if self.docs_url:
            next_action["docs_url"] = self.docs_url

        envelope = {
            "code": self.error_code,
            "message": str(self),
            "what_was_expected": self.suggestion or NOTHING_SAID,
            "example": self.input or {},
            "suggested_next_action": next_action,
            **({"detail": dict(self.detail)} if self.detail else {}),
            # Retain legacy fields below the envelope so CI scripts that
            # check `exit_code` / `retryable` keep working.
            "exit_code": self.exit_code,
            "retryable": self.retryable,
        }
        return envelope


class NotFoundError(KeelError):
    error_code = "not_found"
    exit_code = 3


class AuthError(KeelError):
    error_code = "auth_failed"
    exit_code = 4
    # Agents calling a LOCAL MCP server recover by invoking the OAuth-
    # loopback login tool; CLI users see "keel auth login" in the suggestion
    # text. `translate_http_error(401)` clears it on a hosted or listed
    # server, where `keel_auth_login` is not registered (spec 05 R-L4).
    recovery_tool = "keel_auth_login"
    recovery_tool_args: dict | None = None


class ConflictError(KeelError):
    error_code = "conflict"
    exit_code = 5


class EntitlementError(KeelError):
    """403 from the API — caller lacks permission OR ran out of quota.

    Two distinct shapes share this exception class because the API
    returns 403 for both:

      * **Scope missing** — caller is authed but the OAuth token doesn't
        carry the required scope tier (e.g. live-trading without
        `runner.*`). Recovery: re-login with `keel_auth_login(scope=
        'live')`. The default `recovery_tool` is set to this case
        because it's actionable from an MCP agent.

      * **Quota exhausted / cap exceeded** — caller has permission
        but has hit a plan limit (e.g. the weekly backtest_runs grant).
        Recovery is NOT a tool call and NOT re-authentication: the limit
        lifts at its reset. Set ``recovery_tool=None`` and surface the
        served quota numbers via ``input`` — no plan destination (D-12).

    ``translate_http_error(403)`` branches on the response body's
    machine ``code`` (``quota_exhausted`` / ``quota_cap_reached`` /
    ``plan_feature_unavailable`` — mcp-conversion D-8) and instantiates
    the right shape — agents reading the envelope's
    ``suggested_next_action.tool`` see ``keel_auth_login`` only when
    re-auth would actually fix the failure.
    """

    error_code = "insufficient_entitlements"
    exit_code = 6
    # Default = scope-missing case (most common before billing-limit
    # cases are wired). translate_http_error(403) overrides to None
    # when it detects billing-quota reasons in the response body.
    recovery_tool = "keel_auth_login"
    recovery_tool_args: dict | None = {"scope": "live"}
    #: The server's ``reasons`` for a permission-shaped 403 (e.g.
    #: ``credential:scope_denied:backtest.create``), kept so a tool can tell
    #: which action was refused (paper-trading-v2 S06 §3.2.4a). Not part of
    #: the envelope: the refusal's wire shape is unchanged.
    server_reasons: tuple[str, ...] = ()


class ValidationError(KeelError):
    error_code = "validation_failed"
    exit_code = 7


class UsageError(KeelError):
    error_code = "usage_error"
    exit_code = 2


#: keel-api's paper routes answer ``404 {"code": "paper_not_enabled"}`` while
#: paper is off on that environment (S06 §3.2.4 (c), IC-01-11).
PAPER_NOT_ENABLED_CODE = "paper_not_enabled"
PAPER_NOT_ENABLED_MESSAGE = "Paper trading is not available on this Keel environment yet."

#: keel-api's research routes answer ``404 {"detail": "Research isn't available yet.",
#: "code": "RESEARCH_PAUSED"}`` while ``research.enabled`` is off (Research 07
#: §3.4, RL-91 §4). The SDK serves keel-api's sentence, typed on the code,
#: with no next action and no link.
RESEARCH_PAUSED_CODE = "RESEARCH_PAUSED"
#: The paused refusal's ``what_was_expected`` (AUDIT S3 #2): the envelope's generic default ("Valid input matching
#: the tool's schema.") told an agent to fix an input when nothing in any call can change the answer. The text never
#: repeats it (``_research_commands._GENERIC_EXPECTED``): the one plain message stays "Research isn't available yet." (D-387).
#: keel-api's one paused sentence (D-387, ``research.words``), for an SDK answer that refuses before any call (a study
#: link while Research is off); a served refusal keeps keel-api's own words.
RESEARCH_PAUSED_WORDS = "Research isn't available yet."
RESEARCH_PAUSED_EXPECTED = (
    "Nothing in this call can change it: Research isn't available on Keel yet."
)


def _problem_code(body: str | None) -> dict | None:
    """The machine half of an RFC 7807 body with a top-level ``code``.

    keel-api's `problem_response` puts ``code`` beside ``type``/``title``/
    ``status``/``detail``; this returns ``{"code": …, <sibling fields>}``
    without the 7807 framing or the human ``detail`` sentence, or ``None``
    for an uncoded body.
    """
    if not isinstance(body, str) or not body.lstrip().startswith("{"):
        return None
    try:
        import json as _json

        parsed = _json.loads(body)
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    code = parsed.get("code")
    if not isinstance(code, str) or not code:
        return None
    framing = {"type", "title", "status", "detail", "instance", "message"}
    return {k: v for k, v in parsed.items() if k not in framing}


def _server_detail(body: str | None) -> dict | None:
    """The structured ``detail`` object of a FastAPI error body, or ``None``.

    keel-api's coded refusals raise ``HTTPException(detail={"code": ...,
    "message": ..., <fields>})``; this returns every key except the human
    text, so the machine half reaches the envelope intact (Q-1742).
    """
    if not isinstance(body, str) or not body.lstrip().startswith("{"):
        return None
    try:
        import json as _json

        parsed = _json.loads(body)
    except (ValueError, TypeError):
        return None
    detail = parsed.get("detail") if isinstance(parsed, dict) else None
    if not isinstance(detail, dict):
        return None
    out = {k: v for k, v in detail.items() if k not in {"detail", "title", "message"}}
    return out or None


def _refusal_detail(body: str | None) -> tuple[str | None, dict | None]:
    """keel-api's structured refusal, read the ONE way keel-api reads it.

    Mirrors ``services/keel-api/src/errors.py`` ``refusal_code`` (Q-2368), the
    reader behind the ``api_request refused`` line, so the envelope ``code``
    the agent and the audit row see is the code keel-api logged for the same
    response (Q-2564). Three body shapes carry a code: an RFC 7807 /
    ``CodedHTTPException`` body with a top-level ``code`` (``_problem_code``);
    an ``HTTPException(detail={"code": …})`` (``_server_detail``); and the
    validator-refusal shape ``{"detail": …, "issues": [issue, …]}`` — the
    parse and unknown-Universe-mode 400s (Q-1695/Q-2207) and the lock-gate
    422 — whose code is the FIRST issue's catalog ``code``. A top-level code
    wins. Returns ``(code, machine_half)``; a body naming no code gives
    ``(None, …)`` rather than a fabricated pseudo-code (Q-0425).
    """
    coded = _problem_code(body)
    if coded is not None:
        return coded["code"], coded
    served = _server_detail(body)
    if served is None:
        return None, None
    code = served.get("code")
    if isinstance(code, str) and code:
        return code, served
    issues = served.get("issues")
    if isinstance(issues, list) and issues and isinstance(issues[0], dict):
        first = issues[0].get("code")
        if isinstance(first, str) and first:
            return first, served
    return None, served


#: Location prefixes FastAPI / pydantic put before the field name — where
#: the value came from, not which field it is.
_LOC_SOURCES = frozenset({"body", "query", "path", "header", "cookie"})


def readable_validation_errors(errors: list) -> str | None:
    """``[{"loc": [...], "msg": ...}, …]`` (FastAPI's 422 list, pydantic's
    ``ValidationError.errors()``) as ``"`limit`: Input should be less than or
    equal to 100; …"`` — field and problem only: never the echoed input, the
    error type or a docs URL. ``None`` when no entry is readable."""
    clauses: list[str] = []
    for err in errors:
        if not isinstance(err, dict):
            continue
        loc = [str(p) for p in (err.get("loc") or ()) if p is not None]
        while loc and loc[0] in _LOC_SOURCES:
            loc = loc[1:]
        msg = str(err.get("msg") or "").strip()
        if err.get("type") == "extra_forbidden":
            msg = "not a recognised field"
        if not msg:
            continue
        clauses.append(f"`{'.'.join(loc)}`: {msg}" if loc else msg)
    return "; ".join(clauses) + "." if clauses else None


def _extract_detail(body: str | None) -> str | None:
    """Pull the human message out of an RFC7807 / FastAPI JSON body.

    Two shapes seen in practice:

    - keel-api custom errors: ``{"type":..., "title":..., "status":...,
      "detail":"<human msg>", ...}`` (RFC7807).
    - FastAPI HTTPException: ``{"detail": <anything>}`` — often nested
      with another dict like ``{"detail": "Source hash mismatch",
      "current_source_hash": "..."}``.

    Prefer the human text. If `detail` is itself a dict, recurse one
    level to find a text field (`detail` / `title` / `message`),
    otherwise summarise the dict keys so the user at least sees what
    the API was complaining about — never `str(dict)`'s Python repr.
    """
    if not body:
        return body
    if not isinstance(body, str) or not body.lstrip().startswith("{"):
        return body
    try:
        import json as _json

        parsed = _json.loads(body)
    except (ValueError, TypeError):
        return body
    if not isinstance(parsed, dict):
        return body
    detail = parsed.get("detail")
    if isinstance(detail, str) and detail:
        return detail
    if isinstance(detail, list):
        # FastAPI's RequestValidationError: a list of {loc, msg, type, input,
        # ctx}. Echoing the JSON put `{"detail":[{"type":"less_than_equal",…`
        # in front of the user (Q-2273 L3); each entry becomes one
        # "`field`: problem" clause.
        readable = readable_validation_errors(detail)
        if readable:
            return readable
    if isinstance(detail, dict):
        nested = detail.get("detail") or detail.get("title") or detail.get("message")
        if isinstance(nested, str) and nested:
            # A CODED detail is keel-api's complete refusal: its message was
            # written for a human and its fields travel structurally
            # (`KeelError.detail`). Appending them here printed
            # "(code=WINDOW_EMPTY)" into the sentence a user reads on the
            # card (Q-1742) — the code is for the agent, never the prose.
            if isinstance(detail.get("code"), str):
                return nested
            # An UNCODED detail (older shapes, e.g. `current_source_hash` on
            # 409) keeps its sibling hints in the text so the recovery
            # context the API meant to share isn't dropped on the floor.
            sibling_keys = [k for k in detail.keys() if k not in {"detail", "title", "message"}]
            if sibling_keys:
                hints = ", ".join(f"{k}={detail[k]}" for k in sibling_keys)
                return f"{nested} ({hints})"
            return nested
        # Detail is a dict with no obvious text field — at least summarize
        # the keys so the user can see what fields the API returned.
        return f"{parsed.get('title') or 'API error'} (fields: {', '.join(sorted(detail.keys()))})"
    return parsed.get("title") or parsed.get("message") or body


#: keel-api's backtest-WINDOW refusals (``utils/backtest_window.py``). One
#: family, one expectation: none of them is about the strategy source, so the
#: generic "re-validate the DSL" advice sent agents to fix a strategy that was
#: fine (Q-1742).
WINDOW_CODES: frozenset[str] = frozenset(
    {
        "WINDOW_INVERTED",
        "WINDOW_EMPTY",
        "WINDOW_IN_FUTURE",
        "WINDOW_BEFORE_COVERAGE",
        "WINDOW_BEFORE_SERIES_ERA",
        "COVERAGE_UNAVAILABLE",
        "STREAM_ERA_UNMEASURED",
    }
)


#: keel-api's backtest SIZE refusal (``utils/backtest_memory.py``, Q-3316):
#: the run is too large to run. Like the window family it is
#: never about the strategy source, and unlike it the dates are only one of
#: three ways to fit — fewer symbols and a coarser clock are the others.
RUN_SIZE_CODES: frozenset[str] = frozenset({"BACKTEST_TOO_LARGE"})


#: keel-api's paper/live TIMEFRAME-FLOOR refusal (plan change spec 01 §C10,
#: contract §L7): the plan runs paper and live strategies at or above a clock
#: floor, and this strategy's ``target_timeframe`` is below it. A plan limit
#: (doc 07 §5, D-14): ``floor``, ``requested``, the caller's plan and the
#: served ``higher_plans`` travel on ``detail``, the message is the floor
#: wall (:func:`floor_wall_lines`), and ``keel_paper_deploy`` turns it into
#: the plan-limit handoff with a card.
PLAN_FLOOR_CODES: frozenset[str] = frozenset({"SERVING_CLOCK_BELOW_PLAN_FLOOR"})

#: The suggestion on a timeframe-floor refusal (D-14 rule 5; spec 02 §C4.7): an
#: instruction, never a pitch, and never live trading around a paper limit. The
#: floor row's own words (``keel.limit_copy``, the server's); a refusal that
#: carries its own ``suggestion`` is read as sent.
PLAN_FLOOR_SUGGESTION = _lc.render_suggestion(_lc.CLOCK_FLOOR_UNIT)


def _expectation_for_422(detail: dict | None) -> str:
    """``what_was_expected`` for a 422, specific to the class of refusal.

    Five classes, told apart by the server's machine ``code``: a paper/live
    TIMEFRAME-FLOOR refusal (a plan limit, held to the neutral-wall scan), a
    backtest SIZE refusal (the run's cells, never the source), a backtest
    WINDOW refusal (the dates, never the source), any other CODED refusal
    (the server named what it rejected), and an UNCODED one — the
    strategy-validation gate (an ``issues`` list, no code), where the DSL dry
    run is the right advice.
    """
    code = detail.get("code") if isinstance(detail, dict) else None
    if code in PLAN_FLOOR_CODES or code in SCREEN_COINS_CODES:
        # Review C M2: each of the three says "which plans include more" (or "run faster") of a message that, on
        # ChatGPT, carries none; `suggestion_for_host` takes that half out there and for the top plan.
        served = detail.get("suggestion")
        if isinstance(served, str) and served.strip():
            return assert_plan_copy(suggestion_for_host(served.strip(), detail))
        if code in SCREEN_COINS_CODES:
            limit = detail.get("limit")
            return assert_plan_copy(
                suggestion_for_host(
                    _lc.render_suggestion(
                        "screen_assets_max", limit=limit if _is_count(limit) else None
                    ),
                    detail,
                )
            )
        return assert_plan_copy(suggestion_for_host(PLAN_FLOOR_SUGGESTION, detail))
    if code in RUN_SIZE_CODES:
        return (
            "A smaller backtest: fewer symbols, a coarser timeframe, or a shorter "
            "window. The message names the largest of each that fits. The strategy "
            "source is valid; resubmitting the same run returns the same refusal."
        )
    if code in WINDOW_CODES:
        return (
            "A backtest window the platform can serve: start_date before end_date "
            "(YYYY-MM-DD), inside the data coverage the message names. The strategy "
            "source is not the problem — change the dates, not the DSL."
        )
    if isinstance(code, str):
        return (
            f"The server refused this input ({code}); the message names what it "
            "rejected. Change that input and retry — resubmitting it unchanged "
            "returns the same refusal."
        )
    return (
        "Inspect the message for the failing field. Re-validate locally "
        "via `keel_strategy_compose dry_run=True` if the failure is in "
        "DSL source; check arg types against the tool's input_schema "
        "otherwise."
    )


def translate_http_error(status: int, body: str) -> KeelError:
    """Map HTTP status codes to KeelError subclasses."""
    if status == 400:
        # keel-api 400s carry instructive remediation in `detail` (e.g. the
        # deploy-intent token verdicts, spec 03 R7). Surface that text as the
        # message instead of a raw `HTTP 400: {json}` dump.
        # A CODED 400 — the parse / unknown-Universe-mode save refusals, whose
        # code is their first issue's (Q-2564) — carries keel-api's code as the
        # envelope `code` and its machine half under `detail`, exactly as the
        # 409 and 422 arms do (Q-1742/Q-1751): the audit row and the agent
        # then read PARAM_EXPRESSION_NOT_ALLOWED, not `usage_error`, which is
        # what a wrong-ARGUMENT call reads. The class and its exit code stay:
        # an uncoded 400 IS a wrong-argument call, and live_deploy /
        # live_update catch the token verdicts by class.
        code, served = _refusal_detail(body)
        err = UsageError(
            _extract_detail(body) or "Bad request — the server rejected the input.",
            error_code=code,
            suggestion=(
                "The message names what the server rejected — fix that input "
                "and retry (a 400 is never fixed by retrying unchanged)."
            ),
        )
        if code is not None:
            err.detail = served
        return err
    if status == 401:
        if not _local_tools_registered():
            # Hosted / listed (spec 05 R-L4): `keel_auth_login` is not on
            # this server's tools/list, so the error must not name it —
            # re-authentication is the MCP client's own OAuth flow (the
            # `HostedAuthError` precedent).
            err = AuthError(
                "Not authenticated, or the session expired. Reconnecting this "
                "connector in the client starts a new session.",
                suggestion="Reconnect the Keel connector in the client, then retry.",
            )
            err.recovery_tool = None
            err.recovery_tool_args = None
            return err
        # Host from the environment, never a literal: a staging agent that
        # hands the user a prod URL sends them to the wrong account
        # (the same defect M3.2 fixed on the billing link).
        api_keys_url = f"{_app_url()}/settings?tab=api-keys"
        return AuthError(
            "Not authenticated, or session expired. "
            "From an MCP agent: call the `keel_auth_login` tool — it opens a "
            "browser and persists tokens automatically. "
            "From a terminal: run `keel auth login` (browser) or "
            f"`keel auth login --key <token>` for CI/SSH/Codespaces (token from {api_keys_url}).",
            suggestion=(
                "Call MCP tool `keel_auth_login` (or run `keel auth login` in a terminal)."
            ),
            docs_url=api_keys_url,
        )
    if status == 403:
        return _translate_403(body)
    if status == 404:
        coded = _problem_code(body)
        if coded is not None and coded.get("code") == PAPER_NOT_ENABLED_CODE:
            # Paper-trading-v2 S06 §3.2.4 (c) (PT2-12, IC-01-11): every paper
            # route answers 404 with this code while keel-api's flag is off.
            # Typed on the CODE, never the sentence; no suggestion — neither a
            # retry, a sign-in nor a plan change fixes it (the
            # `not_provisioned` arm's model).
            err = NotFoundError(PAPER_NOT_ENABLED_MESSAGE, error_code=PAPER_NOT_ENABLED_CODE)
            err.detail = coded
            return err
        if coded is not None and coded.get("code") == RESEARCH_PAUSED_CODE:
            # Research 07 §3.4: one code, keel-api's one sentence, nothing to
            # retry, no sign-in, no plan change and no link.
            err = NotFoundError(
                _extract_detail(body) or RESEARCH_PAUSED_WORDS,
                error_code=RESEARCH_PAUSED_CODE,
            )
            err.detail = coded
            err.recovery_tool, err.recovery_tool_args = None, None
            err.suggestion = RESEARCH_PAUSED_EXPECTED
            err.retryable = False
            return err
        researched = _research_not_found(body)
        if researched is not None:
            return researched
        # `keel_audit_list_last` is not on the listed or hosted surface
        # (spec 05 §4 item 7): named only where this server registers it.
        backtests_where = (
            "`keel_audit_list_last` or the strategy page in the web app"
            if _local_tools_registered()
            else "the strategy page in the web app"
        )
        err = NotFoundError(
            _extract_detail(body) or "Resource not found",
            suggestion=(
                "Verify the id is correct and that you have access. For "
                "strategies, list yours via `keel_strategy_search`. For "
                "commits/versions, list via `keel_strategy_history`. For "
                f"backtests, find via {backtests_where}."
            ),
        )
        # A coded HTTPException(detail={code, …}) 404 keeps its machine half
        # (Q-1742's rule): `unknown_variant`'s `known_variant_ids`, or
        # `unknown_library_entry`'s `known_slugs` (R-011), ride `detail` so a
        # tool can name the valid ids. The class code is unchanged.
        served = _server_detail(body)
        if isinstance(served, dict) and isinstance(served.get("code"), str):
            err.detail = served
        elif coded is not None:
            # A CodedHTTPException 404 (top-level `code` beside a string
            # `detail`) keeps its code too, so a tool can name the next step
            # for it — a screen with no run yet (Q-3634) — whichever of the
            # two coded shapes keel-api raised it in.
            err.detail = coded
        return err
    if status == 409:
        coded = _problem_code(body)
        if coded is None:
            # The HTTPException(detail={code, …}) shape keel-api also uses.
            served = _server_detail(body)
            if isinstance(served, dict) and isinstance(served.get("code"), str):
                coded = served
        if coded is not None:
            # A CODED conflict (RFC 7807 body with a top-level `code`, the
            # Q-1711 arm — `VERSION_NOT_FOUND`, `VERSION_AND_COMMIT_ID`,
            # `PARENT_VERSION_NOT_HEAD`): the code is the envelope's `code`
            # and rides `detail` with its sibling fields, and the generic
            # "pull, then retry" advice — true only of a stale workspace —
            # is not attached to a refusal it does not fix.
            err = ConflictError(
                _extract_detail(body) or "Conflict",
                error_code=coded["code"],
            )
            err.detail = coded
            return err
        # `keel strategy pull` is a CLI step against a local checkout: a
        # hosted or listed server has neither (spec 05 R-L4), so there the
        # suggestion states the conflict and names no step it cannot run.
        return ConflictError(
            _extract_detail(body) or "Conflict — resource changed",
            suggestion=(
                "Run 'keel strategy pull' to fetch latest, then retry"
                if _local_tools_registered()
                else (
                    "The server copy changed after this call's copy was read; "
                    "resubmitting it unchanged returns the same conflict."
                )
            ),
        )
    if status == 422:
        code, detail = _refusal_detail(body)
        err = ValidationError(
            _extract_detail(body) or "Validation failed",
            # keel-api's own machine code IS the envelope `code` (Q-1751):
            # every coded 422 used to flatten to `validation_failed`, so the
            # envelope and the mcp-server audit row (which records `code`)
            # could not tell WINDOW_INVERTED from a DSL error. Read through
            # the one refusal reader (Q-2564), so an issues-only body (the
            # lock-gate 422's LOCK_ERROR) names its gate issue too. The class
            # code stays the fallback for an uncoded body.
            error_code=code,
            suggestion=_expectation_for_422(detail),
        )
        err.detail = detail
        if (
            code in PLAN_FLOOR_CODES
            and isinstance(detail, dict)
            and isinstance(detail.get("floor"), str)
        ):
            # The floor wall in the one grammar (spec 02 §D): the side that
            # applies, the served floor, the strategy's clock, the plans that
            # run faster. `detail` keeps the machine half and the remedy (the
            # admitted clocks) with the other plans as NAMES only (founder
            # Q1): keel-api's `higher_plans` may carry their floors.
            info = floor_info(detail)
            err.args = (" ".join(floor_wall_lines(info)),)
            err.detail = plan_limit_detail(detail)
            err.retryable = False
        elif code in SCREEN_COINS_CODES and isinstance(detail, dict):
            # The coin cap (spec 02 §C4.3): nothing was spent. The message is
            # the server's wall; the remedy's `apply` is the argument the same
            # call takes to keep the top coins and run (a tool sets it as the
            # recovery arguments, the way BACKTEST_TOO_LARGE's window is).
            err.args = (coins_wall(detail),)
            err.detail = plan_limit_detail(detail)
            err.retryable = False
        return err
    if status == 429:
        return rate_limited_error(None, server_words(body))
    if status >= 500:
        # AUDIT-WORDS E11: plain words, no status code (the code is ``server_error`` in the envelope)
        err = KeelError(
            SERVER_ERROR_WORDS,
            error_code="server_error",
            exit_code=1,
            retryable=True,
            suggestion=_server_error_suggestion(),
        )
        # The server's own sentence, when it sent a short plain one (keel-api's
        # paper routes answer a 503 with fixed prose such as "The run is
        # paused safely; retry the same update."). Kept off the envelope: only
        # a tool that knows its route's prose renders it (S10, PT2-90).
        # Only a 503 (the paper routes' fixed prose); an unhandled 500's body
        # ("An unexpected error occurred.") must not replace the SDK's
        # write-unconfirmed message (S10 re-review R1).
        detail = _extract_detail(body)
        err.server_message = (
            detail.strip()
            if status == 503
            and isinstance(detail, str)
            and detail.strip()
            and detail is not body
            and len(detail) <= 300
            and not detail.lstrip().startswith(("{", "[", "<"))
            else None
        )
        # A CODED 5xx is a deliberate refusal (keel-api's screen refresh
        # capacity, its storage-unavailable read): keep its code, its machine
        # half and its words, and its own ``retryable`` verdict when it states
        # one (an exhausted capacity does not free itself). ``refused`` tells
        # the client nothing was applied, so it is not a write-unconfirmed.
        code, served = _refusal_detail(body)
        if code is not None:
            err.error_code = code
            err.detail = served
            err.refused = True
            words = _extract_detail(body)
            if isinstance(words, str) and words.strip() and len(words) <= 300:
                err.args = (words.strip(),)
            if isinstance(served.get("retryable"), bool):
                err.retryable = served["retryable"]
            if isinstance(served.get("next"), str) and served["next"]:
                err.suggestion = served["next"]
        return err
    if status == 410:
        # STG-SURFACES #20: a removed thing (a revoked or deleted share: keel-api's RESEARCH_SHARE_REMOVED and its
        # served removal sentence, research.shares.removed) says so in its served words, with its code;
        # "Keel refused the request (HTTP 410)" and "Check the inputs against the tool's schema" told the reader
        # their input was wrong.
        code, served = _refusal_detail(body)
        said = _extract_detail(body)
        readable = (
            isinstance(said, str)
            and said.strip()
            and said is not body
            and len(said) <= 300
            and not said.lstrip().startswith(("{", "[", "<"))
        )
        err = KeelError(
            said.strip() if readable else "This is no longer there (HTTP 410).",
            error_code=code or "gone",
            exit_code=1,
            suggestion=GONE_EXPECTED,
        )
        if served:
            err.detail = served
        return err
    if status == 413:
        # AUDIT-WORDS E19: a coded 413 (keel-api's RESEARCH_SHARE_TOO_LARGE: "This snapshot would be larger than
        # 32 MB; … Share fewer views.") reads as its served sentence with its code, so the research refusal row and
        # its next call apply; "Keel refused the request (HTTP 413)" and "Check the inputs against the tool's schema"
        # said neither. An uncoded 413 falls through to the plain sentence below.
        code, served = _refusal_detail(body)
        said = _extract_detail(body)
        if code is not None and isinstance(said, str) and said.strip() and len(said) <= 300:
            err = KeelError(said.strip(), error_code=code, exit_code=1)
            err.detail = served
            err.refused = True
            if isinstance((served or {}).get("next"), str) and served["next"]:
                err.suggestion = served["next"]
            return err
    # Any other status (405, 413, 418 …): a plain sentence. The raw body —
    # JSON framing, a request id, an HTML error page — is never the message
    # (Q-2273 L3); a short plain-text detail the server meant for a reader is.
    detail = _extract_detail(body)
    readable = (
        isinstance(detail, str)
        and detail.strip()
        and detail is not body
        and len(detail) <= 300
        and not detail.lstrip().startswith(("{", "[", "<"))
    )
    return KeelError(
        f"Keel refused the request (HTTP {status})" + (f": {detail.strip()}" if readable else "."),
        exit_code=1,
        suggestion="Check the inputs against the tool's schema; resending it unchanged returns the same refusal.",
    )


def transport_error(exc: Exception, *, sent: bool) -> KeelError:
    """A transport failure (no HTTP response) as a plain-language KeelError.

    The exception's own text (``[Errno 61] Connection refused``, ``read timed
    out``) is an operator detail, not a message (Q-2273 L3); the class names
    what happened. Code ``error`` (unchanged), retryable: reaching the server
    again is the remedy — `write_unconfirmed` overrides that for a write.
    """
    import httpx

    if not sent:
        what = "Could not connect to Keel"
    elif isinstance(exc, httpx.TimeoutException):
        what = "Keel did not respond in time"
    else:
        what = "The connection to Keel failed before a response arrived"
    return KeelError(
        f"{what}.",
        retryable=True,
        suggestion="Retry in a few seconds. If it keeps failing, Keel may be unavailable.",
    )


def retry_after_seconds(value: str | None) -> float | None:
    """A ``Retry-After`` header in seconds — either form RFC 9110 §10.2.3
    allows (delay-seconds or an HTTP-date) — or ``None`` when absent or
    unreadable. A date in the past reads as 0."""
    if not value or not str(value).strip():
        return None
    raw = str(value).strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    from datetime import datetime, timezone
    from email.utils import parsedate_to_datetime

    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def server_words(body: str | None) -> str | None:
    """The server's own short plain sentence from a refusal body, or ``None``
    (JSON framing, an HTML page or a long dump is never a message)."""
    detail = _extract_detail(body)
    if (
        isinstance(detail, str)
        and detail.strip()
        and detail is not body
        and len(detail) <= 300
        and not detail.lstrip().startswith(("{", "[", "<"))
    ):
        return detail.strip()
    return None


#: Server words that already state when to retry ("Retry after 15 seconds.",
#: "try again in 2 minutes"): the message then adds only the plan-limit half,
#: never a second retry time (Q-7601 fix round).
_STATES_RETRY_RE = re.compile(
    r"\b(?:retry|try\s+again)\b[^.]*?\b\d+\s*(?:s|secs?|seconds?|mins?|minutes?|h|hours?)\b",
    re.IGNORECASE,
)

#: Server words that state the retry as a clock time (AUDIT S3 #1): research's plans-a-day bucket, "Too many plans
#: today; try again at 00:00 UTC." The message then adds only the plan-limit half, and the instruction names that
#: time rather than a 43,200 s wait (``detail.retry_after_s`` keeps the seconds).
_STATES_RETRY_AT_RE = re.compile(
    r"\b(?:retry|try\s+again)\s+(at\s+\d{1,2}:\d{2}(?:\s*UTC)?)", re.IGNORECASE
)


def rate_limited_error(retry_after_s: float | None, words: str | None = None) -> KeelError:
    """The ``rate_limited`` refusal: the server's own words when it sent a
    sentence, then the one instruction (doc 07 §5) — a rate limit is not a
    plan limit, and the wait is the server's (``detail.retry_after_s``).

    When the server's words already say when to retry, the message adds
    only ``Rate limit, not a plan limit.`` (``Rate limit exceeded. Retry
    after 15 seconds. Rate limit, not a plan limit.``); the suggestion keeps
    the full instruction with the wait."""
    import math

    wait = None if retry_after_s is None else max(1, math.ceil(retry_after_s))
    retry = f"retry in {wait} s" if wait is not None else "retry in a few seconds"
    at = _STATES_RETRY_AT_RE.search(words) if isinstance(words, str) else None
    if at is not None:
        retry = f"retry {at.group(1)}"
    instruction = f"Rate limit, not a plan limit; {retry}."
    if isinstance(words, str) and words.strip():
        said = words.strip().rstrip(".")
        states = at is not None or _STATES_RETRY_RE.search(said)
        tail = "Rate limit, not a plan limit." if states else instruction
        message = f"{said}. {tail}"
    else:
        message = f"Too many requests in a short time. {instruction}"
    err = KeelError(
        message,
        error_code="rate_limited",
        exit_code=1,
        retryable=True,
        suggestion=instruction,
    )
    if wait is not None:
        err.detail = {"retry_after_s": wait}
    return err


def write_unconfirmed(method: str, err: KeelError) -> KeelError:
    """A failed WRITE whose outcome is unknown (Q-2273 L1).

    The request reached the server — a 5xx, or a timeout or broken connection
    after sending — so it may have been applied, and keel-api takes no client
    idempotency key: resending it unchanged can create a duplicate. The
    error's code is kept; ``retryable`` becomes False and the message says
    the change may exist and how to find out.
    """
    err.retryable = False
    base = str(err).rstrip(".")
    err.args = (
        f"{base}. This {method.upper()} may still have been applied — check before "
        "sending it again, or it may be made twice.",
    )
    err.suggestion = (
        "Read the result back first (the strategy, its versions or its recent "
        "runs, the share links or notes it would have created) and send the "
        "request again only if the change is not there."
    )
    return err


# ─── The quota vocabulary, and the 403 sub-translation ───────────────────
#
# The SDK keeps NO unit-label table. The label, the numbers, the period and
# the reset instant all ride ON THE WIRE (`platform_auth.quota` serves them
# in the 403 body's `quota` block and in the `quota` list on a success
# response). Two hand-synced label tables used to exist — keel-api's and
# this one — and they had already diverged on `backtest_runs`
# ("backtests" vs "backtest runs"), which is the class of drift that
# produced Q-1590. One producer, one wire field, no copies
# (mcp-conversion M0.6).


#: The machine ``code`` values that mean "a plan limit stopped this"
#: (mcp-conversion D-8 / `platform_auth.quota.DENIAL_CODES`). The client
#: branches on these instead of sniffing ``reasons[]`` prose — the sniffing
#: is what let the producer's vocabulary change underneath the consumer.
QUOTA_CODES: frozenset[str] = frozenset(
    {"quota_exhausted", "quota_cap_reached", "plan_feature_unavailable"}
)

#: The ONLY denial kinds that may be rendered as "the plan does not include
#: X". Every other kind HAD a grant and spent it — saying otherwise to
#: someone who just used thirty of theirs is the user-visible half of
#: Q-1590.
NO_GRANT_KINDS: frozenset[str] = frozenset({"no_grants", "no_cap_grants", "feature_not_available"})

#: period → the phrase that names the window in a sentence. ``30d`` is the
#: per-account 30-day cycle (plan change spec 01 §C5/§C11): "this 30-day
#: period", never "monthly" — that word is a billing cadence the plan-copy
#: scan refuses, and the cycle is not a calendar month. Read by
#: keel_account_status only; plan-limit copy names no window (D-14 rule 8).
_PERIOD_PHRASES: dict[str, str] = {
    "daily": "today",
    "weekly": "this week",
    "monthly": "this month",
    "30d": "this 30-day period",
}


def _app_url() -> str:
    """Keel app origin: ``KEEL_APP_URL``, else the configured API's app twin (``keel.config.configured_app_origin``),
    so an error a staging CLI prints links staging, never prod (DATA S3, STG-SURFACES #18)."""
    from keel.config import configured_app_origin

    return configured_app_origin()


#: A 410's what-was-expected: removed is final, and nothing in the request changes it (STG-SURFACES #20).
GONE_EXPECTED = "It was removed; sending the same request again returns the same answer."


#: The 5xx suggestion (DATA S3): the status page reports on production only, so a CLI pointed elsewhere (staging)
#: is never sent to it.
#: AUDIT-WORDS E11: what an unexplained 5xx says, in the reader's words.
SERVER_ERROR_WORDS = "Something went wrong on Keel's side."
#: The waits are unchanged ("a few seconds"): a plain-words rewrite, not a new retry instruction.
SERVER_ERROR_PROD = (
    "Try again in a few seconds. If it keeps happening, check https://status.usekeel.io"
)
SERVER_ERROR_ELSEWHERE = (
    "Try again in a few seconds. If it keeps happening, Keel may be having trouble."
)


def _server_error_suggestion() -> str:
    from keel.config import configured_api_is_default

    return SERVER_ERROR_PROD if configured_api_is_default() else SERVER_ERROR_ELSEWHERE


def _local_tools_registered() -> bool:
    """``keel.tools.outcomes._toolsets.local_tools_registered`` — whether an
    error may name `keel_auth_login`, `keel_audit_list_last` or a live-write
    tool (spec 05 R-L4 / §4 item 7). Imported lazily: the toolset module's
    package imports this one."""
    from keel.tools.outcomes._toolsets import local_tools_registered

    return local_tools_registered()


# ─── The plan-copy guard (mcp-conversion D-14, 2026-11-16; was D-12) ─────
#
# Every plan-limit text an agent surface emits — the 403 message and
# suggestion, the handoff's talking points, reason, suggestion and
# `limit_view`, the run's `quota_notice`, `keel_plan_usage`'s talking
# points — states the caller's own numbers and reset, and names the plans
# that include more of THAT limit (D-14, doc 07 §3). What it may never carry
# is what OpenAI's rule bars and what Keel v1.0.0 was rejected for (Q-2080):
# a price or billing cadence, a link to pricing, billing or checkout, and a
# pitch. The plan NAMES are not banned here: they reach copy only through
# the renderer below (`own_plan_name`, `more_clause`), from served data, and
# tests/test_policy_scan.py holds every payload to "a plan name appears only
# in the own-plan or more clause, and only for a served higher plan".
#
# Expiry urgency joined with the first-week allowance (connect-onboarding
# spec 01 §1.9): the one first-week clause states its end date and nothing
# else. It is a separate constant so the agent-surface guards in
# tests/ read the SAME pattern rather than a copy.
EXPIRY_URGENCY_PATTERN = (
    r"\bbefore\s+(?:they|it)\s+expires?\b"
    r"|\bdon[’']?t\s+lose\b"
    r"|\buse\s+them\s+before\b"
    r"|\brunning\s+out\b"
    r"|\bexpires?\s+soon\b"
)
FORBIDDEN_UPSELL_RE = re.compile(
    r"\$\s?\d"  # a price
    r"|\b\d+\s?(?:usd|dollars)\b|\busd\s?\d"
    r"|\bper month\b|\bper year\b|\b/mo\b|\bmonthly\b|\bannually\b"
    r"|\badds?\s+capacity\b|\bmore\s+capacity\b|\bextra\s+capacity\b"
    r"|\bunlocks?\b"
    r"|\bupgrad(?:e|es|ed|ing)\b|\bupgrade_\w+"
    r"|\bcheckout\b|\bstripe\b"
    r"|\bact\s+now\b|\bhurry\b|\blimited[\s-]time\b|\bdon'?t\s+miss\b"
    # Plan destinations, and the retired ladder's phrasing (Q-2080).
    r"|\bhigher\s+plans?\b|\bplan\s+tiers?\b|\bbuilder\s+fees?\b|\bsee\s+plans\b"
    r"|tab=billing|/pricing\b|/billing\b|/checkout\b"
    # Expiry urgency (connect-onboarding spec 01 §1.9): a time-limited
    # allowance is stated as a fact ("…; they end Tue 13 Oct 15:02 UTC."),
    # never as a push to spend it before it goes.
    r"|" + EXPIRY_URGENCY_PATTERN,
    re.IGNORECASE,
)

#: Pitch words (D-14 §7): refused on PLAN-LIMIT copy. Kept apart from
#: :data:`FORBIDDEN_UPSELL_RE`, which the shared talking-point validator also
#: reads for sign-in and consent walls, where "now" or "only" is a plain word.
PITCH_WORDS_RE = re.compile(
    # "savings", never "saving": spec 02 §D's own saved-screens wall says "run it without saving".
    r"\bnow\b|\bonly\b|\blimited\b|\bdeals?\b|\bsave\b|\bsavings\b",
    re.IGNORECASE,
)

#: Where plans are changed: plain words, never a URL (D-14 rule 4).
WEB_APP_SENTENCE = "Plans are changed in the Keel web app."

#: The one description clause of every tool whose call spends a backtest
#: (doc 07 §5 "Descriptions", rule 8: one clause, no number, no plan name):
#: `keel_backtest_run` and `keel_screener_run` (a screen run is counted as a
#: backtest run).
BACKTEST_ALLOWANCE_CLAUSE = "Uses one backtest from the plan's allowance (`keel_plan_usage`)."

#: The same clause for `keel_research_run`, which spends a study (D-344 (4), CONFORM-MCP F6; doc 07 §5
#: "Consumable (backtests, compute, studies)": one clause, no number, no plan name).
RESEARCH_ALLOWANCE_CLAUSE = "New work uses one study from the plan's allowance (`keel_plan_usage`)."


def assert_plan_copy(text: str) -> str:
    """Raise ``ValueError`` if ``text`` is not legal plan-limit copy (D-14 §7).

    No price, currency or billing cadence; no pricing, billing or checkout
    destination; no pitch word. Returns ``text`` unchanged — validators
    behave one exact way (repo lesson), so a violation is a programming error
    that fails the call rather than a string quietly edited on the way out.
    """
    if not isinstance(text, str):
        raise ValueError(f"plan copy must be a string, got {type(text).__name__}")
    hit = FORBIDDEN_UPSELL_RE.search(text) or PITCH_WORDS_RE.search(text)
    if hit:
        raise ValueError(
            f"plan copy uses forbidden price/link/pitch language {hit.group(0)!r} "
            f"(mcp-conversion D-14 §7): {text!r}"
        )
    return text


def _label_for_unit(unit: str) -> str:
    """Label for a unit the SERVER did not label (a keel-api older than the
    quota contract). Mechanical: the authority is
    ``platform_auth.quota.UNIT_LABELS``, served on the wire; plan-limit copy
    reads :data:`LIMIT_UNITS` first (``_unit_label``).

    One exception, level 1 only (fix round 2, item 43, W15): ``live_strategies_max`` read "live strategies max", a
    slot of anything, and Sonnet hedged on it twice; with level 1 on it reads :func:`_live_slot_label`. Off, today's.
    """
    if unit.startswith("feature:"):
        return unit[len("feature:") :].replace("_", " ")
    if unit == "live_strategies_max":
        from keel.tools.outcomes._toolsets import level1_on

        if level1_on():
            return _live_slot_label()
    return unit.replace("_", " ")


def _live_slot_label() -> str:
    """What a live slot holds: a strategy on real capital, and where one is started when this surface cannot start
    one (``keel_live_deploy`` not listed here, the case on every surface but a local server with ``live-write``)."""
    where = "" if tool_on_surface("keel_live_deploy") else ", started in the Keel web app"
    return f"live strategies (real capital{where})"


def quota_reset_instant(served):
    """The reset instant a server sent, or ``None``.

    Accepts a served quota block (both shapes: ``resets_at`` ISO 8601 from
    ``QuotaView.to_dict()``, or ``reset_epoch`` integer seconds from the
    403 reason vocabulary, which is colon-delimited and so cannot carry an
    ISO timestamp) or a raw value of either kind. Anything unparseable
    reads as "no reset known" — never as a fabricated one, which is the
    whole point: every hardcoded reset claim in this tree was wrong
    because nobody had an instant to read (Q-1597).
    """
    from datetime import datetime, timezone

    if isinstance(served, dict):
        epoch = served.get("reset_epoch")
        raw = served.get("resets_at")
    elif isinstance(served, bool):  # bool is an int — never an instant
        return None
    elif isinstance(served, int):
        epoch, raw = served, None
    else:
        epoch, raw = None, served
    if isinstance(epoch, int) and not isinstance(epoch, bool):
        return datetime.fromtimestamp(epoch, tz=timezone.utc)
    if isinstance(raw, str) and raw:
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def format_reset_instant(when) -> str:
    """``"Mon 22 Sep 00:00 UTC"`` — the one reset rendering.

    Built without ``%-d`` (a glibc/BSD extension that raises on Windows,
    where this wheel also runs).
    """
    return f"{when:%a} {when.day} {when:%b %H:%M} UTC"


def quota_period_phrase(block: dict) -> str:
    """`` this week`` / `` today`` / `` this month`` / `` this 30-day period``
    — or empty.

    Empty for a cap (live strategy slots): a slot frees when a deployment
    stops, not when a clock rolls over, so naming a window would be a lie.
    """
    phrase = _PERIOD_PHRASES.get(str(block.get("period") or ""))
    return f" {phrase}" if phrase else ""


def quota_reset_sentence(block: dict) -> str:
    """`` They reset Mon 22 Sep 00:00 UTC.`` — or empty when the unit does
    not refill (a cap) or the server did not send the instant."""
    when = quota_reset_instant(block)
    return f" They reset {format_reset_instant(when)}." if when else ""


#: The keys of a served ``first_week`` block (connect-onboarding spec 01
#: §1.8) an agent surface passes through — an allow-list, like the quota
#: block's own, so a future server field never reaches a surface whose
#: policy was not reviewed for it. ``then_remaining`` / ``then_limit`` (plan
#: change spec 01 §C6, both pots) are the plan's own pot once the first-week
#: part is gone, served only where that part is spent first (v2 Free).
FIRST_WEEK_KEYS: tuple[str, ...] = (
    "granted",
    "remaining",
    "ends_at",
    "then_remaining",
    "then_limit",
)


def project_first_week(block: object) -> dict | None:
    """A served ``first_week`` block projected to :data:`FIRST_WEEK_KEYS`,
    or ``None`` when the server sent none (the key is absent unless a
    first-week allowance is active — spec 01 §1.8)."""
    if not isinstance(block, dict):
        return None
    projected = {k: block[k] for k in FIRST_WEEK_KEYS if k in block}
    return projected or None


def _is_count(n: object) -> bool:
    return isinstance(n, int) and not isinstance(n, bool)


def render_first_week_clause(block: object) -> str | None:
    """THE first-week clause (Q-7601 fix round, D-14 rule 8), folded into a
    backtests line in parentheses, from the block's own served ``first_week``::

        >>> render_first_week_clause({"unit": "backtest_runs", "first_week":
        ...     {"granted": 50, "remaining": 12, "ends_at": "2026-11-23T18:37:25Z"}})
        '(12 first-week extras until Mon 23 Nov)'

    The served ``limit`` / ``remaining`` already include the first-week part
    (``platform_auth.entitlements.get_consumable_balance``: ``granted`` adds
    the grant while it is active), so the clause says how many of those are
    first-week extras and the date they go, nothing more: no window phrase,
    no "then" pot, no time of day (the exact instant stays in the structured
    ``first_week.ends_at``).

    ``None`` — no clause at all — unless the block counts backtests (the
    clause is a backtest count, connect-onboarding spec 01 §1.9), the
    first-week part still has some left, and its facts arrived whole. A
    spent or expired first week says nothing: "0 of 50 first-week backtests
    left until …" read as if nothing could run until that date (staging
    probe, 2026-11-16).
    """
    if not isinstance(block, dict) or str(block.get("unit") or "") != "backtest_runs":
        return None
    first_week = block.get("first_week")
    if not isinstance(first_week, dict):
        return None
    granted, remaining = first_week.get("granted"), first_week.get("remaining")
    if not (_is_count(granted) and _is_count(remaining)) or remaining <= 0:
        return None
    when = quota_reset_instant(first_week.get("ends_at"))
    if when is None:
        return None
    return f"({remaining:,} first-week extras until {format_reset_date(when)})"


def first_week_from_reason(info: dict) -> dict | None:
    """The both-pots first week a 403 carries (``platform_auth.quota``'s
    ``first_week_*`` reason keys), as a ``first_week`` block — or ``None``.
    Structured data only: the wall's line folds
    :func:`render_first_week_clause` from it.

    Only the full bonus-first set is read (granted, remaining, end, and the
    plan's own pot): a v1 wall carries the first pair alone and keeps
    today's lines exactly.
    """
    keys = (
        "first_week_granted",
        "first_week_remaining",
        "first_week_ends_epoch",
        "first_week_then_remaining",
        "first_week_then_limit",
    )
    if not all(_is_count(info.get(k)) for k in keys):
        return None
    when = quota_reset_instant(info["first_week_ends_epoch"])
    if when is None:
        return None
    return {
        "granted": info["first_week_granted"],
        "remaining": info["first_week_remaining"],
        "ends_at": when.isoformat().replace("+00:00", "Z"),
        "then_remaining": info["first_week_then_remaining"],
        "then_limit": info["first_week_then_limit"],
    }


def _quota_context(payload: dict, reasons: list | None) -> dict | None:
    """Normalize what the 403 body says about a plan limit, or ``None`` when
    this 403 is NOT one (a scope/role/policy refusal).

    Two producers feed this, and the FIRST is the contract:

    1. **The served block.** keel-api attaches ``code`` + ``quota`` (parsed
       by ``platform_auth.quota.parse_denial_reason`` — the same module that
       FORMATS the reason, proved inverses by a round-trip test). Branching
       on ``code`` is mcp-conversion D-8: one field, and the whole
       string-drift class is gone.
    2. **The reason strings.** Kept ONLY as an explicitly-labelled fallback
       for a keel-api older than that contract, which emitted
       ``limit=``/``current=``/``need=`` and no ``code``. It is a fallback,
       not a second path: it produces the same normalized dict, and a server
       that sends ``code`` never reaches it.
    """
    code = payload.get("code")
    served = payload.get("quota")
    if code is not None and code not in QUOTA_CODES and not isinstance(served, dict):
        # A machine code that is NOT a quota refusal (scope/role/policy/
        # budget, or a provisioning outcome handled above) — never guess.
        return None
    if isinstance(served, dict) and served.get("unit"):
        info = dict(served)
    elif code in QUOTA_CODES:
        # Code without a block: keep the refusal quota-shaped (re-auth still
        # cannot fix it) and fall back to whatever the reasons carry.
        info = _parse_entitlement_reasons(reasons) or {}
        info.setdefault("code", code)
    else:
        info = _parse_entitlement_reasons(reasons) or {}
    if not info.get("unit"):
        return None

    unit = str(info["unit"])
    label = _unit_label(info)
    out: dict = {"unit": unit, "label": label, "unit_label": label}
    for key in ("kind", "code", "limit", "used", "remaining", "period", "reset_epoch", "need"):
        if info.get(key) is not None:
            out[key] = info[key]
    if info.get("resets_at") is not None:
        out["resets_at"] = info["resets_at"]
    # The caller's OWN plan, and the NAMES of the plans that include more of
    # this unit (D-14). keel-api's `higher_plans` also carries those plans'
    # limits (D-10: the API carries numbers); only the names are projected,
    # as `more_plans`, so no other plan's number reaches `example`,
    # `limit_details` or any sentence (founder Q1, Q-2080). An absent
    # `higher_plans` projects nothing: no more clause is ever guessed.
    if isinstance(info.get("plan"), str) and info["plan"]:
        out["plan"] = info["plan"]
    if isinstance(info.get("plan_name"), str) and info["plan_name"].strip():
        out["plan_name"] = info["plan_name"].strip()
    if isinstance(info.get("higher_plans"), list):
        out.update(projected_more_plans(info))
    # The structured free way forward (spec 02 §L2): `free_one`, `stop_one`
    # with the running ids, `save_for_reset`. It names no other plan.
    if isinstance(payload.get("remedy"), dict):
        out["remedy"] = dict(payload["remedy"])
    # Both pots (plan change spec 01 §C6): the first-week part and the plan's
    # own pot, served on the 403 only where the first-week part is spent
    # first. Absent on every other wall, which therefore keeps its lines.
    first_week = first_week_from_reason(info)
    if first_week is not None:
        out["first_week"] = first_week
    # `current` is the legacy name for `used` (the pre-contract vocabulary).
    # Kept as an alias so SDK consumers reading `example.current` keep
    # working; nothing new should read it.
    if info.get("used") is not None:
        out["current"] = info["used"]
    elif info.get("current") is not None:
        out["current"] = info["current"]
        out.setdefault("used", info["current"])
    if out.get("code") is None and out.get("kind") is not None:
        # Old server: derive the code the new one would have sent, so every
        # consumer downstream sees one vocabulary.
        out["code"] = (
            "plan_feature_unavailable"
            if out["kind"] in NO_GRANT_KINDS
            else ("quota_cap_reached" if out["kind"] == "cap_exceeded" else "quota_exhausted")
        )
    return out


def _parse_entitlement_reasons(reasons: list | None) -> dict | None:
    """FALLBACK ONLY — parse plan-limit context out of ``reasons[]``.

    Used when the server sent no machine ``code`` and no ``quota`` block,
    i.e. a keel-api older than the quota contract. That server emitted::

        entitlement:insufficient:backtest_runs:limit=30:current=30
        entitlement:cap_exceeded:live_strategies_max:limit=1:current=1
        entitlement:no_grants:ai_messages:need=1
        entitlement:feature_not_available:feature:priority_queue

    Current servers emit the same five kinds with one symmetric key set
    (``limit=``/``used=``/``remaining=``/``period=``/``reset_epoch=``) AND
    the parsed block on the body, so this function's output is never the
    source of truth for them. Returns ``None`` when no entitlement reason
    is present.
    """
    if not reasons or not isinstance(reasons, list):
        return None
    for raw in reasons:
        if not isinstance(raw, str) or not raw.startswith("entitlement:"):
            continue
        parts = raw.split(":")
        if len(parts) < 3:
            continue
        kind = parts[1]
        unit = parts[2]
        # Features may have a sub-name (e.g. `feature:priority_queue`).
        if unit == "feature" and len(parts) >= 4:
            unit = f"feature:{parts[3]}"
            extras_start = 4
        else:
            extras_start = 3
        info: dict = {"kind": kind, "unit": unit}
        for p in parts[extras_start:]:
            if "=" in p:
                k, v = p.split("=", 1)
                try:
                    info[k] = int(v)
                except ValueError:
                    info[k] = v
        return info
    return None


# ─── Plan limits the agent can explain (mcp-conversion D-14, doc 07) ─────
#
# ONE renderer for every plan-limit sentence on an agent surface: the wall
# (403 message, handoff talking points, card), the near-limit notice on a
# successful result, and `keel_plan_usage`. It is keyed by limit KIND, not by
# unit, and every plan name, number and floor in its output is SERVED data
# (doc 07 §6.1): a new plan, a rename, a re-priced tier or a new limit is a
# `plans.yaml` edit, never an SDK change. The one SDK table is
# :data:`LIMIT_UNITS` (unit → label and kind); a test reads plans.yaml and
# fails when a unit a listed tool can hit has no row, or a row's kind
# disagrees with the unit's ``type`` there.

#: The limit kinds (doc 07 §5, plus plans v3's ``setting``, spec 02 §C2). plans.yaml's ``type`` maps onto them:
#: consumable → consumable, cap → cap, boolean → feature; a floor is a lower-is-better ``setting`` or a plan
#: attr (``paper_live_clock_floor``, ``paper_clock_floor``); a SIZE setting (the coins per screen, the settings
#: map size) is a ``setting``: a bound per action, read like a consumable, never reset.
CONSUMABLE = "consumable"
CAP = "cap"
FLOOR = "floor"
FEATURE = "feature"
SETTING = "setting"
LIMIT_KINDS: tuple[str, ...] = (CONSUMABLE, CAP, FLOOR, FEATURE, SETTING)


@dataclass(frozen=True)
class LimitUnit:
    """One unit's row: what the renderer needs that the wire does not carry.

    ``label`` is ``platform_auth.quota.UNIT_LABELS``'s noun (a test pins the
    two equal; the served label still wins at runtime). ``held`` / ``frees`` / ``slot``
    are a cap's words: what a used slot is doing, how one frees, and the
    one-slot noun of the last-slot notice. ``absent`` is a feature wall's
    own head and remedy, for a unit whose generic sentence reads badly.
    """

    label: str
    kind: str
    held: str = "in use"
    frees: str | None = None
    slot: str | None = None
    absent: tuple[str, str] | None = None


#: The one unit table (doc 07 §6.1). A new unit is one row.
LIMIT_UNITS: dict[str, LimitUnit] = {
    "backtest_runs": LimitUnit("backtests", CONSUMABLE),
    "backtest_compute_seconds": LimitUnit("backtest compute time", CONSUMABLE),
    "indicator_cells": LimitUnit("indicator values", CONSUMABLE),
    "research_studies": LimitUnit("studies", CONSUMABLE),
    "research_compute_seconds": LimitUnit("research time", CONSUMABLE),
    "paper_strategies_max": LimitUnit(
        "paper strategies",
        CAP,
        held="running",
        frees="stop one to free it",
        slot="paper slot",
    ),
    "live_strategies_max": LimitUnit(
        "live strategies",
        CAP,
        held="running",
        frees="stop one to free it",
        slot="live slot",
    ),
    "screeners_live_max": LimitUnit(
        "auto-refreshing screens", CAP, frees="turn one off to free it"
    ),
    "screeners_published_max": LimitUnit("public screens", CAP, frees="unpublish one to free it"),
    "screeners_private_max": LimitUnit(
        "private auto-refreshing screens",
        CAP,
        frees="turn one off to free it",
        absent=("Private screen auto-refresh", "publish it to keep refreshing"),
    ),
    "screeners_max": LimitUnit("saved screens", CAP),
    "research_shares_max": LimitUnit("shared studies", CAP),
    "research_saved_studies_max": LimitUnit("saved studies", CAP),
    "research_evidence_bytes_max": LimitUnit("stored study results", CAP),
    "feature:research": LimitUnit("running studies", FEATURE),
    "feature:research_copy": LimitUnit("making a study yours", FEATURE),
    "feature:research_agent": LimitUnit("research with your agent", FEATURE),
    "feature:research_repick": LimitUnit("Re-picking settings", FEATURE),
    "feature:research_template_check": LimitUnit("Check a strategy", FEATURE),
    "feature:research_template_signal": LimitUnit("Study a signal", FEATURE),
    "feature:research_template_compare": LimitUnit("Compare", FEATURE),
    "feature:research_template_map": LimitUnit("Map a strategy's settings", FEATURE),
    "feature:research_template_entries": LimitUnit("Entries and exits", FEATURE),
    "screener_refresh_min_minutes": LimitUnit("screen refresh", FLOOR),
    "paper_live_clock_floor": LimitUnit("paper and live timeframe", FLOOR),
    # Plans v3 (spec 02 §D): the paper floor split from the live one, and the two size settings.
    "paper_clock_floor": LimitUnit("paper timeframe", FLOOR),
    "screen_assets_max": LimitUnit("coins per screen", SETTING),
    "research_backtests_max": LimitUnit("settings in a map", SETTING),
}

#: The more clause's verb by kind, singular then plural (doc 07 §4/§5):
#: "Pro includes more." / "Trader and Pro include more." · floors "run
#: faster" · features "include it"; by unit, paper and live caps "run more"
#: and the coins per screen "screen every coin" (``keel.limit_copy.clause_verbs``).
_MORE_VERBS: dict[str, tuple[str, str]] = dict(_lc.VERBS)

#: The notice tiers that carry the more clause (founder Q3, doc 07 §9): 75%,
#: 90% and exhausted. The 50% notice stays a bare count.
MORE_CLAUSE_TIERS: frozenset[str] = frozenset({"warn", "critical", "exhausted"})


def block_tier(block: dict) -> str | None:
    """A quota block's tier by THE near rule (``keel.limit_copy.tier_for``, PLANS-REVIEW R17): computed from the
    block's own unit and counts, so an older server's tier (a compute meter at 75%, one study of two) never makes a
    notice; the served ``tier`` only when the block carries no counts."""
    if not isinstance(block, dict):
        return None
    limit, used, remaining = block.get("limit"), block.get("used"), block.get("remaining")
    unit = str(block.get("unit") or "")
    if _is_count(limit) and (_is_count(used) or _is_count(remaining)):
        spent = used if _is_count(used) else max(0, limit - remaining)
        # the tier a surface may WORD (Q-8111): a silent meter's near tier is the server's telemetry, never a notice
        return _lc.worded_tier(unit, limit=limit, used=spent)
    tier = block.get("tier")
    return _lc.worded(unit, tier) if isinstance(tier, str) else None


def join_plan_names(names: list[str]) -> str:
    """``Pro`` · ``Trader and Pro`` · ``A, B and C``."""
    if len(names) <= 2:
        return " and ".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def more_clause(
    kind: str,
    names: list[str] | tuple[str, ...] | None,
    *,
    unit: str | None = None,
    own: str | None = None,
    every_coin: bool | None = None,
) -> str | None:
    """THE more clause (doc 07 §4), or ``None`` when no plan includes more:
    ``keel.limit_copy.more_clause``, the server's.

    ``names`` are the served display names of the plans that beat the
    caller on this limit, in catalog order. Empty (the top plan) → ``None``:
    Pro gets nothing. ``unit`` picks a cap's verb (paper and live run more)
    and the coins' (``every_coin``, served: they screen every coin); a name
    equal to ``own`` reads "the current {own} plan".

        >>> more_clause("consumable", ["Trader", "Pro"])
        'Trader and Pro include more.'
        >>> more_clause("cap", ["Pro"], unit="paper_strategies_max")
        'Pro runs more.'
    """
    if kind not in _MORE_VERBS:
        raise ValueError(f"unknown limit kind {kind!r} (one of {LIMIT_KINDS})")
    return _lc.more_clause(list(names or ()), kind, unit=unit, own=own, every_coin=every_coin)


def plan_display_name(plan: str | None) -> str | None:
    """``free`` → ``Free``. The served plan id, capitalised — the fallback
    for a server that sent no ``plan_name`` (the same identity, never a
    lookup table that could name a plan the server did not)."""
    return plan.capitalize() if isinstance(plan, str) and plan else None


def own_plan_name(info: dict) -> str | None:
    """The caller's own plan's display name: the served ``plan_name``, else
    the served plan id capitalised, else ``None``."""
    if not isinstance(info, dict) or info.get("plan") == "anon":
        return None  # an anonymous workspace is not a plan; it reads "this plan"
    name = info.get("plan_name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    return plan_display_name(info.get("plan"))


def more_plan_names(info: dict) -> list[str]:
    """The names of the plans that include more of this limit, from served
    data only: the projected ``more_plans`` (names), else keel-api's
    ``higher_plans`` entries' ``name`` (the served plan id capitalised for
    an entry with none). Absent → ``[]``: no clause is ever guessed.

    On ChatGPT (and Codex) → ``[]`` whatever was served (ASQ-9, O-2's default; ``keel.plans_link.plans_shown`` is the
    one guard): no limit answer there names another plan, so every more clause and every ``more_plans`` list is
    empty. What reads an empty list as "the top plan" reads the served keys instead (``_handoff.top_plan_line``)."""
    from keel.plans_link import plans_shown

    if not plans_shown():
        return []
    return served_more_plan_names(info)


#: The fact a projection keeps where it withholds the names (ChatGPT and Codex): the server served plans that include
#: more of this limit. No plan is named; ``true`` or absent.
OTHER_PLANS_KEY = "other_plans_include_more"


def other_plans_served(info: dict) -> bool:
    """Whether the server served plans that include more of this limit, whatever this host is shown: its served
    names (:func:`served_more_plan_names`), or the marker a projection left where it withheld them
    (:data:`OTHER_PLANS_KEY`). False on the top plan and for a server that named none: never guessed."""
    if not isinstance(info, dict):
        return False
    return bool(served_more_plan_names(info)) or info.get(OTHER_PLANS_KEY) is True


def projected_more_plans(info: dict) -> dict:
    """``more_plans`` as an agent surface carries it (:func:`more_plan_names`: names only, none where plans are not
    shown), with :data:`OTHER_PLANS_KEY` beside an emptied list the server had filled, so what reads the projection
    still knows other plans include more and says so with no plan named."""
    names = more_plan_names(info)
    out: dict = {"more_plans": names}
    if not names and other_plans_served(info):
        out[OTHER_PLANS_KEY] = True
    return out


def served_more_plan_names(info: dict) -> list[str]:
    """:func:`more_plan_names` as served, whatever the host: what :func:`without_other_plans` reads to find the
    server's own sentence naming them."""
    if not isinstance(info, dict):
        return []
    projected = info.get("more_plans")
    if isinstance(projected, list):
        return [n for n in projected if isinstance(n, str) and n.strip()]
    served = info.get("higher_plans")
    if not isinstance(served, list):
        return []
    names: list[str] = []
    for entry in served:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        name = name.strip() if isinstance(name, str) and name.strip() else None
        name = name or plan_display_name(entry.get("plan"))
        if name and name not in names:
            names.append(name)
    return names


_MORE_VERB_RE = r"(?:includes?|runs?) (?:more|faster|it)|screens? every coin"

#: What a row, a step or a study type the account's plan lacks reads where no other plan is named: the research
#: answers' own clause (``_research_view.NOT_INCLUDED``, ``research.words.NOT_INCLUDED_WORDS``).
NOT_IN_PLAN = "not included in this account's plan"


@functools.lru_cache(maxsize=1)
def _plan_copy_res() -> tuple[re.Pattern[str], ...]:
    """The clauses that name plans in a served sentence, recognised by the catalogue's names
    (``plans_link.CATALOGUE_PLAN_NAMES``; a legacy plan's own name reads "the current Trader plan"): the more clause,
    an inclusion that is a sentence ("… are included on Quant and Pro."), any other inclusion (a row's "…: included
    on …"), where plans are changed, and a cheap test for any of them."""
    from keel.plans_link import CATALOGUE_PLAN_NAMES

    name = "(?:" + "|".join(re.escape(n) for n in CATALOGUE_PLAN_NAMES) + ")"
    item = rf"(?:[Tt]he current {name} plan|{name})"
    names = rf"{item}(?:(?:, | and | or ){item})*"
    changed = re.escape(WEB_APP_SENTENCE)
    return (
        re.compile(rf"\b{names} (?P<verb>{_MORE_VERB_RE})\."),
        re.compile(rf"\b(?P<be>is|are) included on {names}\."),
        re.compile(rf"\b(?P<i>[Ii])ncluded on {names}"),
        re.compile(changed),
        re.compile(rf"ncluded on |{changed}|\b{name}\b"),
    )


def text_without_plans(text: str) -> str:
    """``text`` (a sentence the server rendered: a wall, a count line, a finding, a locked row, a step) with no plan
    named, whatever the host: the one text rule of the hosts where plans are not shown (ChatGPT and Codex, ASQ-9 and
    O-2; review C M1). The callers ask ``plans_link.plans_shown`` first. Each clause that names plans keeps its fact
    and loses its names, in the same place, in ``plans_link``'s owned words (founder 2026-12-21: the agent is told
    all the rule allows):

    * the more clause, ``"Trader, Quant and Pro include more."`` → ``"Other plans include more."`` (a feature's
      ``"… include it."`` → ``"Other plans include it."``);
    * an inclusion, ``"Signal studies are included on Quant and Pro."`` → ``"Signal studies are not included in this
      account's plan. Other plans include it."``; a row's ``"Nearby settings: included on …"`` →
      ``"Nearby settings: not included in this account's plan"`` (a row is one of several: the answer's sentence
      says the rest once);
    * ``"Plans are changed in the Keel web app."`` → ``"Plans are managed in the Keel web app."``.

    Each generic sentence is said at most once in a text. A clause is recognised by the plan catalogue's names, never
    by the names one answer happened to serve beside it (a ready plan's count line serves none). The account's own
    plan in a sentence about itself (``"Free runs the Check"``, ``"2 of 2 used on Free"``), the numbers and the
    reset are not clauses of these shapes and stay."""
    from keel.plans_link import (
        OTHER_PLANS_INCLUDE_IT,
        OTHER_PLANS_INCLUDE_MORE,
        PLANS_MANAGED,
    )

    if not isinstance(text, str):
        return text
    more, sentence, included, changed, any_of = _plan_copy_res()
    if not any_of.search(text):
        return text

    def generic(m: re.Match[str]) -> str:
        return (
            OTHER_PLANS_INCLUDE_IT if m.group("verb").endswith(" it") else OTHER_PLANS_INCLUDE_MORE
        )

    out = more.sub(generic, text)
    out = sentence.sub(lambda m: f"{m.group('be')} {NOT_IN_PLAN}. {OTHER_PLANS_INCLUDE_IT}", out)
    out = included.sub(lambda m: f"{'N' if m.group('i') == 'I' else 'n'}{NOT_IN_PLAN[1:]}", out)
    out = changed.sub(PLANS_MANAGED, out)
    for once in (OTHER_PLANS_INCLUDE_IT, OTHER_PLANS_INCLUDE_MORE, PLANS_MANAGED):
        first = out.find(once)
        if first >= 0 and out.count(once) > 1:
            rest = re.sub(rf"\s*{re.escape(once)}", "", out[first + len(once) :])
            out = out[: first + len(once)] + rest
    return out


def without_other_plans(text: str, info: dict | None = None) -> str:
    """``text`` (a server-rendered limit sentence the SDK passes through: a research wall's words, a plan finding, a
    narrowing notice) with the clauses that name plans taken out where plans are not shown (ChatGPT and Codex, ASQ-9
    and O-2; :func:`text_without_plans`); anywhere else ``text`` unchanged.

    ``info`` is the limit's served facts. It is no longer read (review C M1, 2026-12-21): until then a clause left
    only when ``info`` served the names it lists, so a sentence beside facts that served none (a ready plan's count
    line, a finding's own words) kept its plans on ChatGPT."""
    from keel.plans_link import plans_shown

    if plans_shown() or not isinstance(text, str):
        return text
    return text_without_plans(text)


def limit_unit(unit: object) -> LimitUnit | None:
    return LIMIT_UNITS.get(str(unit or ""))


def limit_kind(info: dict) -> str:
    """The kind a refusal or block renders as. A no-grant denial is a
    FEATURE wall whatever its unit's type (Free has no private screens: a
    cap unit, refused as "isn't on Free"); otherwise the unit's row, then
    the server's own code."""
    kind, code = info.get("kind"), info.get("code")
    if kind in NO_GRANT_KINDS or code == "plan_feature_unavailable":
        return FEATURE
    if kind in (FLOOR, "clock_below_floor"):
        return FLOOR
    row = limit_unit(info.get("unit"))
    if row is not None:
        return row.kind
    if kind == "cap_exceeded" or code == "quota_cap_reached":
        return CAP
    return CONSUMABLE


def served_every_coin(info: dict) -> bool | None:
    """The served fact that every plan named covers every coin (``higher_every_coin``, as
    ``plan_status.screens.coins_per_screen`` serves it). Absent → ``None``: the SDK has no catalog, so it is never
    inferred, and the clause reads "include more"."""
    flag = info.get("higher_every_coin") if isinstance(info, dict) else None
    return flag if isinstance(flag, bool) else None


def where_plans_change() -> str:
    """The sentence after a wall's more clause: ``"Plans are changed in the Keel web app."`` where plans are shown,
    ``plans_link.PLANS_MANAGED`` where they are not (a fact about where, with no link)."""
    from keel.plans_link import PLANS_MANAGED, plans_shown

    return WEB_APP_SENTENCE if plans_shown() else PLANS_MANAGED


def limit_more_clause(info: dict) -> str | None:
    """The more clause for this refusal or block, from its served names. Where plans are not shown (ChatGPT and
    Codex) and the server served plans that include more of this limit, the same fact with no plan named
    (``plans_link.other_plans_fact``); with none served (the top plan), nothing, on every host."""
    from keel.plans_link import other_plans_fact, plans_shown

    if not plans_shown():
        if not other_plans_served(info):
            return None
        return other_plans_fact(feature=limit_kind(info) == FEATURE)
    return more_clause(
        limit_kind(info),
        more_plan_names(info),
        unit=str(info.get("unit") or "") or None,
        own=own_plan_name(info),
        every_coin=served_every_coin(info),
    )


def _unit_label(info: dict) -> str:
    unit = str(info.get("unit") or "")
    served = info.get("label") or info.get("unit_label")
    if isinstance(served, str) and served:
        return served
    row = limit_unit(unit)
    return row.label if row is not None else _label_for_unit(unit)


def _capital(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}"


def format_reset_date(when) -> str:
    """``Dec 5`` — the date a sentence carries (value-and-pricing spec 02 §C3.5; doc 07 §4): the reset's UTC date,
    the same rendering as the server's (``keel.limit_copy.reset_words``). The exact instant stays in the
    structured ``resets_at``."""
    return _lc.reset_words(when)


def quota_amount(unit: str, n: int) -> str:
    """``500`` / ``1,500 s`` — a count, or seconds for a ``*_seconds`` unit,
    whose label ("backtest compute time") carries no unit of its own. Read only
    by the pre-v3 fallback (a server that sent no reset); the v3 rows render
    the count as the server does."""
    return f"{n:,} s" if str(unit).endswith("_seconds") else f"{n:,}"


def _is_short_of_need(info: dict) -> bool:
    """True when the refusal fired with allowance still on the meter — a
    submit reserves more than is left (the compute edge, Q-1806)."""
    limit, used, remaining = info.get("limit"), info.get("used"), info.get("remaining")
    return (
        _is_count(limit)
        and _is_count(used)
        and _is_count(remaining)
        and remaining > 0
        and used < limit
    )


# ─── The v3 rows (value-and-pricing spec 02 §C2, §D; keel.limit_copy) ─────
#
# A refusal or block renders through `keel.limit_copy` (pinned wall for wall to
# platform_auth's renderer, G1) whenever its unit has a row and the server sent
# the facts the row needs. A block that cannot (an old server with no reset
# instant, a cap the plan does not grant at all) keeps the pre-v3 sentence
# below, which claims only what it was given.


def _row_facts(info: dict, slot: str) -> dict | None:
    """The :func:`keel.limit_copy.render_pieces` facts for ``info`` at ``slot``,
    or ``None`` when the v3 row cannot render it from what was served."""
    unit = str(info.get("unit") or "")
    if unit not in _lc.LIMIT_ROWS or unit in _lc.FLOOR_UNITS:
        return None
    row_kind = _lc.kind_of_row(unit)
    kind = limit_kind(info)
    facts: dict = {
        "plan_name": own_plan_name(info) or "this plan",
        "higher_names": more_plan_names(info),
    }
    served_label = info.get("label") or info.get("unit_label")
    if isinstance(served_label, str) and served_label:
        facts["label"] = served_label
    if row_kind == FEATURE:
        return facts if kind == FEATURE else None
    if kind == FEATURE:
        # A cap the plan does not grant at all (R30): the inclusion-first feature wall, "Private auto-refreshing
        # screens are included on Trader, Quant and Pro."
        facts["kind"] = FEATURE
        return facts
    limit, used = info.get("limit"), info.get("used")
    if row_kind == SETTING:
        if not _is_count(limit):
            return None
        if unit == _lc.COINS_UNIT:
            if slot != "before" and _lc.is_every_coin(limit):
                return None  # no screen is over an every-coin cap; a refusal claiming one keeps the plain line
            every = served_every_coin(info)
            if every is not None:
                facts["every_coin"] = every
        facts["limit"] = limit
        if slot == "at":
            key = "resolved" if unit == "screen_assets_max" else "settings"
            served = info.get(key, info.get("resolved_coins" if key == "resolved" else "settings"))
            if not _is_count(served):
                return None
            facts[key] = served
        return facts
    if not (_is_count(limit) and _is_count(used)):
        return None
    silent = unit in _lc.TIER_NO_NEAR_UNITS
    if slot == "at" and row_kind == CONSUMABLE and _is_short_of_need(info) and not silent:
        # The compute edge (Q-1806): refused with allowance still on the meter, so "N of M used" would not say why;
        # the sentence below says it is not enough to start this. A silent unit (compute, R7) never says a count:
        # its one sentence is the refusal's ("Backtest time on Free is used up until Dec 5.").
        return None
    facts.update(limit=limit, used=used)
    if row_kind == CONSUMABLE:
        when = quota_reset_instant(info)
        if when is None:
            return None
        facts["resets_at"] = when
        bonus = first_week_bonus(info)
        if bonus is not None and _lc.LIMIT_ROWS[unit].first_week is not None:
            facts["first_week"] = bonus
    return facts


def first_week_bonus(info: dict) -> int | None:
    """The first-week bonus inside a meter's served ``limit`` (connect-onboarding §1.8: the served ``first_week``
    block's ``granted``, which ``limit`` already includes while it is active), for the v3 rows' first-week sentence:
    only the period's own allowance comes back at the reset (R16), "20 plus your first-week 20; 20 come back on
    Dec 5".

    ``None`` unless the facts arrived whole AND the bonus ends by the meter's reset: on a plan whose first reset
    comes first (a weekly v1 meter, its bonus running on past it) "resets to 50" would be false, so that meter keeps
    the pre-v3 clause, "(154 first-week extras until Oct 13)" (:func:`fold_first_week`)."""
    fw = info.get("first_week") if isinstance(info, dict) else None
    limit = info.get("limit") if isinstance(info, dict) else None
    granted = fw.get("granted") if isinstance(fw, dict) else None
    if not (_is_count(granted) and _is_count(limit) and 0 < granted < limit):
        return None
    ends, resets = quota_reset_instant(fw.get("ends_at")), quota_reset_instant(info)
    if ends is None or resets is None or ends > resets:
        return None
    return granted


def first_week_head(head: str, info: dict, facts: dict | None) -> str:
    """A v3 row's head with the first week said once: the row's own first-week sentence already carries it when
    ``facts`` had a bonus; otherwise the pre-v3 clause folds in (:func:`fold_first_week`, which says nothing when
    no first week has some left)."""
    if facts and facts.get("first_week") is not None:
        return head
    return fold_first_week(head, info)


def _row_pieces(info: dict, slot: str):
    facts = _row_facts(info, slot)
    if facts is None:
        return None
    return _lc.render_pieces(str(info["unit"]), slot, **facts)


def fold_first_week(head: str, info: dict) -> str:
    """The pre-v3 first-week clause (connect-onboarding §1.8) folded into a
    meter's sentence, before its reset, on the fallback for a block the v3
    rows cannot render (an older server with no reset instant): ``Backtests:
    3 of 40 used on Free (17 first-week extras until Nov 23); resets Dec 5.``
    The v3 rows carry their own first-week sentence (R16)."""
    clause = render_first_week_clause(info)
    if not clause:
        return head
    if "; resets " in head:
        return head.replace("; resets ", f" {clause}; resets ", 1)
    return f"{head[:-1]} {clause}." if head.endswith(".") else f"{head} {clause}"


def _strip_period(text: str) -> str:
    return text[:-1] if text.endswith(".") else text


def quota_headline(info: dict) -> str:
    """What happened, in one human line — no field names, no instructions.

    ``Backtests: 20 of 20 used on Free`` · ``Paper strategies: 1 of 1 running
    on Free`` · ``Free screens cover up to 30 coins; this one covers
    180`` · ``Study a signal isn't on Free`` · ``Private screen auto-refresh
    isn't on Free``. Readable by the person looking at the card AND the model
    reading the envelope (Q-1806).
    """
    facts = _row_facts(info, "at")
    pieces = _row_pieces(info, "at")
    if pieces is not None:
        unit = str(info.get("unit"))
        if facts.get("kind") == FEATURE or _lc.kind_of_row(unit) == FEATURE:
            # The wall leads with inclusion; the card's title says what happened.
            return _strip_period(
                _lc.feature_absent(unit, facts["plan_name"], label=facts.get("label"))
            )
        head = pieces.head
        if (
            _lc.kind_of_row(unit) == CONSUMABLE
            and "; " in head
            and unit not in _lc.TIER_NO_NEAR_UNITS
        ):
            head = head.split("; ", 1)[0]
        return _strip_period(head)
    return _legacy_headline(info)


def _legacy_headline(info: dict) -> str:
    unit = str(info.get("unit") or "")
    label = _unit_label(info)
    plan = own_plan_name(info)
    on = f"on {plan}" if plan else "on this plan"
    kind = limit_kind(info)
    row = limit_unit(unit)
    if kind == FEATURE:
        if row is not None and row.absent:
            return f"{row.absent[0]} isn't on {plan or 'this plan'}"
        return f"{plan or 'This plan'} doesn't include {label}"
    limit, used, remaining = info.get("limit"), info.get("used"), info.get("remaining")
    title = _capital(label)
    if kind == CAP:
        if _is_count(limit) and _is_count(used):
            held = row.held if row is not None else "in use"
            return f"{title}: {used:,} of {limit:,} {held} {on}"
        return f"{title}: plan limit reached {on}"
    if _is_short_of_need(info):
        return (
            f"{title}: {quota_amount(unit, remaining)} of {quota_amount(unit, limit)} "
            f"left {on}, not enough to start this"
        )
    if _is_count(limit) and _is_count(used):
        return f"{title}: {quota_amount(unit, used)} of {quota_amount(unit, limit)} used {on}"
    return f"{title}: plan limit reached {on}"


def quota_after_clause(info: dict) -> str | None:
    """What follows the headline on the pre-v3 fallback: ``resets Dec 5`` (a
    consumable with a served instant) · a cap's ``stop one to free it`` (or
    ``it doesn't reset``) · a no-grant cap's own remedy · ``None``."""
    kind = limit_kind(info)
    row = limit_unit(info.get("unit"))
    if kind == FEATURE:
        return row.absent[1] if row is not None and row.absent else None
    if kind == CAP:
        return (row.frees if row is not None and row.frees else None) or "it doesn't reset"
    when = quota_reset_instant(info)
    return f"resets {format_reset_date(when)}" if when else None


def quota_reset_text(info: dict) -> str | None:
    """The card's second line: ``Resets Dec 5.`` for a meter; ``None`` for a
    cap, a setting or a feature (its free way is the card's note)."""
    facts = _row_facts(info, "at")
    pieces = _row_pieces(info, "at")
    if pieces is not None:
        unit = str(info.get("unit"))
        when = quota_reset_instant(info)
        if unit in _lc.TIER_NO_NEAR_UNITS or facts.get("kind") == FEATURE:
            return None  # the headline already carries the date (compute), or there is no reset (a feature)
        if _lc.kind_of_row(unit) == CONSUMABLE and when is not None:
            bonus = facts.get("first_week")
            if bonus is not None:
                return f"{facts['limit'] - bonus:,} come back on {format_reset_date(when)}."
            return f"Resets {format_reset_date(when)}."
        return None
    after = quota_after_clause(info)
    return f"{_capital(after)}." if after else None


def quota_plans_line(info: dict) -> str | None:
    """The wall's plan line (doc 07 §4): the more clause, then where plans
    are changed — or ``None`` when no plan includes more (Pro, or a server
    that named none: never guessed)."""
    more = limit_more_clause(info)
    return f"{more} {where_plans_change()}" if more else None


#: The units whose wall carries the allowance note on the pre-v3 fallback:
#: what a backtest allowance does NOT pay for is true of the backtest units
#: only — on a compose wall it would be false.
_ALLOWANCE_NOTE_UNITS = frozenset({"backtest_runs", "backtest_compute_seconds"})

#: The note (D-12 §4.1, kept by D-14): what keeps working at the wall. The v3
#: rows carry their own (`keel.limit_copy.LIMIT_ROWS[unit].free_way`).
QUOTA_ALLOWANCE_NOTE = _lc.LIMIT_ROWS["backtest_runs"].free_way


def quota_allowance_note(info: dict) -> str | None:
    """The wall's free way forward (spec 02 §C2 part 2): the v3 row's fact
    when it renders (``Screen runs use the same backtests. Your results,
    paper runs and saved screens keep working, …``, ``Delete or archive one,
    or run it without saving.``), else the backtest note, else ``None``."""
    pieces = _row_pieces(info, "at")
    if pieces is not None:
        return pieces.free_way
    return QUOTA_ALLOWANCE_NOTE if str(info.get("unit") or "") in _ALLOWANCE_NOTE_UNITS else None


def quota_is_concurrent_cap(info: dict) -> bool:
    """True for a limit on how many run AT ONCE (a cap, no reset): it never
    refills on a clock, so "lifts at the reset" is false for it (QA-W1)."""
    return limit_kind(info) == CAP and quota_reset_instant(info) is None


def quota_wall_lines(info: dict, *, free_way: str | None = None) -> list[str]:
    """The plan-limit wall, one line per part (spec 02 §C2; doc 07 §4/§5)::

        Backtests: 20 of 20 used on Free; resets Dec 5.
        Screen runs use the same backtests. Your results, paper runs and saved screens keep working, and saved screens keep refreshing without using any.
        Trader, Quant and Pro include more. Plans are changed in the Keel web app.

        Paper strategies: 1 of 1 running on Free.
        Stopping one frees it, and a newer version of a running strategy is an update, not a new one.
        Trader, Quant and Pro run more. Plans are changed in the Keel web app.

    Joined with one space they are the server's wall
    (``platform_auth.limit_copy.render_limit(unit, "at")``, G1). The top plan
    gets no plan line. The ONE computation owner of the wall's copy: the 403
    ``message``, the handoff's ``talking_points`` and its card ``limit_view``
    all read these lines, so they cannot drift apart. Each line passes
    :func:`assert_plan_copy` before it leaves. ``free_way`` replaces the
    row's free way forward where the calling tool knows a truer one.
    """
    pieces = _row_pieces(info, "at")
    if pieces is not None:
        # The first week is said once: the row's own first-week sentence (R16), else the pre-v3 clause.
        lines = [first_week_head(pieces.head, info, _row_facts(info, "at"))]
        # Where plans are not shown the row is rendered with no names, so it has no plan line of its own: the wall
        # then carries the generic one (`quota_plans_line`), only when the server served plans that include more.
        more = pieces.more or quota_plans_line(info)
        lines += [p for p in (free_way or pieces.free_way, more) if p]
        return [assert_plan_copy(line) for line in lines]
    after = quota_after_clause(info)
    clause = render_first_week_clause(info)
    head = _legacy_headline(info) + (f" {clause}" if clause else "")
    lines = [head + (f"; {after}." if after else ".")]
    for extra in (free_way or quota_allowance_note(info), quota_plans_line(info)):
        if extra:
            lines.append(extra)
    return [assert_plan_copy(line) for line in lines]


#: The head of a wall's suggestion per kind (doc 07 §4, D-14 rule 5), before what the message carries for the person.
#: Round 7 W2 (QD-103 sweep 2): a fact the agent decides from, never a direction ("don't retry before the reset"
#: read as one): when the allowance comes back and what a call before then meets. A meter's head names the reset
#: date and what is left when the wall carries them (:func:`_wall_head`). Never a pitch.
_WALL_HEAD: dict[str, str] = {
    CONSUMABLE: "Plan limit; a call before the allowance resets is refused the same way.",
    CAP: "Plan limit; a call before a slot frees is refused the same way.",
    FEATURE: "Plan limit; on this plan the same call is refused the same way.",
    FLOOR: "Plan limit; resubmitting it unchanged returns the same refusal.",
    SETTING: "Plan limit; resubmitting it unchanged returns the same refusal.",
}


def _wall_head(info: dict, kind: str) -> str:
    """The suggestion's first sentence at a wall of ``kind`` (every one opens "Plan limit;", the shape the research
    text keys on: ``_research_commands.PLAN_LIMIT_EXPECTED``). A meter with a served reset instant says the date and,
    unless its unit's count is never worded (compute, R7), what is left of the period's allowance: "Plan limit; the
    allowance resets Dec 5 and 0 of 50 are left until then; a call before the reset is refused the same way." Without
    the instant it claims no date."""
    if kind != CONSUMABLE:
        return _WALL_HEAD[kind]
    when = quota_reset_instant(info)
    if when is None:
        return _WALL_HEAD[kind]
    head = f"Plan limit; the allowance resets {format_reset_date(when)}"
    limit, used = info.get("limit"), info.get("used")
    unit = str(info.get("unit") or "")
    if (
        _is_count(limit)
        and _is_count(used)
        and not _lc.is_silent(unit)
        and not unit.endswith("_seconds")
    ):
        head += f" and {max(limit - used, 0):,} of {limit:,} are left until then"
    return f"{head}; a call before the reset is refused the same way."


#: A row suggestion's opening ("Plan limit." or the meter's "Plan limit; a call before the reset is refused the same
#: way."), replaced by the kind's own head (:func:`_wall_head`).
_ROW_SUGGESTION_HEAD_RE = re.compile(
    r"^Plan limit(?:\.|; a call before the reset is refused the same way\.)\s*"
)

#: The plans half of a row's suggestion, dropped where the message names no plan (:func:`suggestion_without_plans`).
_NO_PLANS_HALF_RE = re.compile(r" and which plans (?:include more|run faster|include this)")
#: A study type's row says only the plans of its message; without them the sentence starts at what the plan runs.
_TEMPLATE_PLANS_CLAUSE = "The message carries which plans include this study type; a Check runs"


def suggestion_without_plans(said: str) -> str:
    """A row's suggestion (``keel.limit_copy.render_suggestion``, or the server's own) with what it says of other
    plans taken out: "… and which plans include more" (run faster, include this), and a study type's "The message
    carries which plans include this study type;". Everything else, the limit and what runs on this plan, stays."""
    said = _NO_PLANS_HALF_RE.sub("", said)
    return said.replace(_TEMPLATE_PLANS_CLAUSE, "A Check runs")


def suggestion_for_host(said: str, info: dict | None) -> str:
    """``said`` as this caller's refusal carries it: without its plans half (:func:`suggestion_without_plans`) where
    the message names no plan, which is on a host where plans are not shown (ChatGPT and Codex, ASQ-9 and O-2: the
    message there carries none, so a suggestion that said it did was false; review C M2) and where the server served
    the plans that include more and there are none (the top plan). A refusal that served no such list is read as
    sent wherever plans are shown."""
    from keel.plans_link import plans_shown

    served = isinstance(info, dict) and ("higher_plans" in info or "more_plans" in info)
    if not plans_shown() or (served and not more_plan_names(info)):
        return suggestion_without_plans(said)
    return said


def quota_suggestion(info: dict) -> str:
    """The suggestion at a wall: the v3 row's (``keel.limit_copy.render_suggestion``, the server's own words) for
    a unit with a row, so a cap says what stopping one of the person's ends and the coin cap that a split screen
    goes around the plan; the pre-v3 sentence otherwise. Facts, never a direction to tell or ask (QD-103)."""
    unit = str(info.get("unit") or "")
    limit = info.get("limit")
    every_coin_cap = unit == _lc.COINS_UNIT and _lc.is_every_coin(limit)
    if unit in _lc.LIMIT_ROWS and not every_coin_cap:
        if limit_kind(info) == FEATURE and _lc.kind_of_row(unit) != FEATURE:
            limit = 0  # a cap the plan does not grant at all reads as a feature's (R30)
        said = _lc.render_suggestion(unit, limit=limit if _is_count(limit) else None)
        # One shape on every kind (doc 07 §4; PT2 W1: a cap never "resets"): what a call meets for THIS kind first,
        # then the row's own words (what a cap's stop ends, the coin cap's split).
        body = _ROW_SUGGESTION_HEAD_RE.sub("", said, count=1)
        said = f"{_wall_head(info, limit_kind(info))} {body}"
        if not more_plan_names(info):
            # The top plan (or a server that named none, or a host where plans are not shown): no plan to name, so
            # the instruction asks for none (spec 02 S12: "names no plan").
            said = suggestion_without_plans(said)
        # Agent-surface-quality D5 (ASQ-14): a grid's wall says, to the model, that grids exist and are not on this
        # plan, and that one setting per backtest runs instead (`keel.limit_copy.grid_wall_words`; the head above
        # already says a retry is refused the same way).
        grid = _lc.grid_wall_words(unit, retry=False)
        if grid is not None:
            said = f"{said} {grid}"
        return assert_plan_copy(said)
    kind = limit_kind(info)
    tell = "the floor" if kind == FLOOR else "the person's numbers"
    if kind == FEATURE:
        tell = "what this plan includes"
    tail = f"The message carries {tell}"
    if more_plan_names(info):
        verb = {FLOOR: "run faster", FEATURE: "include it"}.get(kind, "include more")
        tail += f" and which plans {verb}"
    return assert_plan_copy(f"{_wall_head(info, kind)} {tail}.")


def render_quota_sentence(block: dict) -> str | None:
    """ONE factual count line from a served quota block (doc 07 §5)::

        >>> render_quota_sentence({"unit": "backtest_runs", "label": "backtests",
        ...     "limit": 20, "used": 18, "remaining": 2,
        ...     "resets_at": "2026-12-05T00:00:00Z"})
        '2 of 20 backtests left; resets Dec 5.'

    A cap counts what is held, and the last slot says so: ``Last paper slot
    in use (1 of 1).`` ``None`` when the block carries no finite allowance
    (an unlimited unit, or a server that sent no numbers) — rendering "left"
    without a number is exactly the null-number sentence Q-1590 shipped.
    """
    if not isinstance(block, dict) or block.get("unlimited"):
        return None
    limit, remaining = block.get("limit"), block.get("remaining")
    if not _is_count(limit) or not _is_count(remaining):
        return None
    unit = str(block.get("unit") or "")
    if unit in _lc.TIER_NO_NEAR_UNITS:
        return None  # a silent unit (compute, R7): never a count, only its refusal
    label = _unit_label(block)
    row = limit_unit(unit)
    if limit_kind(block) == CAP:
        used = block.get("used") if _is_count(block.get("used")) else max(0, limit - remaining)
        if remaining == 0 and row is not None and row.slot:
            return f"Last {row.slot} in use ({used:,} of {limit:,})."
        held = row.held if row is not None else "in use"
        return f"{_capital(label)}: {used:,} of {limit:,} {held}."
    used = block.get("used") if _is_count(block.get("used")) else max(0, limit - remaining)
    when = quota_reset_instant(block)
    if (
        unit in _lc.LIMIT_ROWS
        and _lc.LIMIT_ROWS[unit].near is not None
        and when is not None
        and unit != "ai_messages"
    ):
        # The v3 near row with no more clause (the notice adds it by tier); the first week rides the row's own
        # first-week sentence (R16).
        bonus = first_week_bonus(block)
        near = _lc.render_pieces(
            unit,
            "near",
            plan_name=own_plan_name(block) or "this plan",
            higher_names=(),
            label=label,
            used=used,
            limit=limit,
            resets_at=when,
            first_week=bonus if _lc.LIMIT_ROWS[unit].first_week is not None else None,
        )
        return near.head if bonus is not None else fold_first_week(near.head, block)
    reset_clause = f"; resets {format_reset_date(when)}" if when else ""
    clause = render_first_week_clause(block)
    extras = f" {clause}" if clause else ""
    return (
        f"{quota_amount(unit, remaining)} of {quota_amount(unit, limit)} {label} "
        f"left{extras}{reset_clause}."
    )


def notice_more_clause(block: dict) -> str | None:
    """A notice's more clause: only at the warn, critical and exhausted
    tiers (founder Q3), from the block's served names."""
    if not isinstance(block, dict) or block_tier(block) not in MORE_CLAUSE_TIERS:
        return None
    return limit_more_clause(block)


def render_quota_notice(block: dict) -> str | None:
    """The near-limit notice: :func:`render_quota_sentence` (the row's
    first-week sentence while a first-week bonus is in the count) and the
    more clause at the warn, critical and exhausted tiers of THE near rule
    (:func:`block_tier`)::

        2 of 20 backtests left; resets Dec 5. Trader, Quant and Pro include more.
        4 of 40 backtests left (20 plus your first-week 20); resets to 20 on Dec 5. Trader, Quant and Pro include more.
    """
    sentence = render_quota_sentence(block)
    if sentence is None:
        return None
    parts = [sentence, notice_more_clause(block)]
    return assert_plan_copy(" ".join(p for p in parts if p))


def _quota_message(info: dict) -> str:
    """The message for a plan-limit 403 — :func:`quota_wall_lines`, joined.

    Copy posture (mcp-conversion D-14; value-and-pricing spec 02 §C2): the
    caller's own numbers and reset, the free way forward, the plans that
    include more of this limit and where plans are changed. No price, URL,
    field name or pitch — every card renders ``message`` verbatim (Q-1806,
    Q-2080). ``retryable: false``, the suggestion and the structured numbers
    say the rest.
    """
    return " ".join(quota_wall_lines(info))


# ─── The paper/live timeframe floor (doc 07 §5, D-14; spec 02 §C4.7) ──────

#: The floor sides plans v3 split (brief §3 C): the refusal names its side in
#: ``applies``; the unit stays ``paper_live_clock_floor`` so installed SDKs
#: keep working.
FLOOR_SIDES: tuple[str, ...] = ("paper", "live")


def _floor_side_unit(side: str | None) -> str | None:
    if side == "paper":
        return _lc.PAPER_CLOCK_FLOOR_UNIT
    if side == "live":
        return _lc.CLOCK_FLOOR_UNIT
    return None


def floor_info(detail: dict) -> dict:
    """A served floor refusal or ``serving_floor`` block as the renderer's
    info dict (kind FLOOR), with its side (``applies``) and remedy."""
    out: dict = {"unit": "paper_live_clock_floor", "kind": FLOOR}
    for key in (
        "floor",
        "requested",
        "plan",
        "plan_name",
        "higher_plans",
        "more_plans",
        OTHER_PLANS_KEY,
        "applies",
        "remedy",
    ):
        if detail.get(key) is not None:
            out[key] = detail[key]
    return out


def _floor_who(info: dict) -> str:
    side = info.get("applies")
    if side == "paper":
        return "Paper"
    if side == "live":
        return "Live"
    return "Paper and live"


def floor_headline(info: dict) -> str:
    """``Paper on Free runs daily; this strategy is 4h`` — the served floor and
    requested clock; ``Paper and live on Trader run at 15 minutes or slower``
    where the plan's floors are one (no side named)."""
    plan = own_plan_name(info) or "this plan"
    verb = "run" if info.get("applies") not in FLOOR_SIDES else "runs"
    head = f"{_floor_who(info)} on {plan} {verb} {_lc.floor_words(info['floor'])}"
    requested = info.get("requested")
    return (
        f"{head}; this strategy is {requested}"
        if isinstance(requested, str) and requested
        else head
    )


#: Q-10631: where a version at the floor runs, by the side the floor applies to (``info["applies"]``).
_FLOOR_RUNS_WHERE = {"paper": "on paper", "live": "live"}


def floor_change_line(info: dict, *, card: bool = False) -> str:
    """What runs instead, as a fact: the DSL field for the agent (the handoff's ``message`` and talking points),
    plain words on the card's ``limit_view.note`` (which draws no code).

    Q-10631 (L4-02 Opus, BASELINE-SUMMARY product defect 1): the line was "Change `target_timeframe` to 1d to deploy
    it; the backtest stays as it is", which read as if the 4h backtest described the daily version. A slower clock
    is a different strategy, so the line says so; the server's row (``platform_auth.limit_copy``) is the same."""
    floor = info["floor"]
    if card:
        return (
            f"A {floor} version runs here. It trades a different clock, so it has its own backtest."
        )
    where = _FLOOR_RUNS_WHERE.get(str(info.get("applies")), "on paper and live")
    requested = info.get("requested")
    this = (
        f"this {requested} backtest"
        if isinstance(requested, str) and requested
        else "this backtest"
    )
    return (
        f"A version with `target_timeframe` {floor} runs {where} here. It trades a different clock, so "
        f"{this} does not describe it; its own backtest does."
    )


def floor_wall_lines(info: dict, *, card: bool = False) -> list[str]:
    """The floor refusal's wall (spec 02 §D; the server's
    ``render_limit(paper_clock_floor | paper_live_clock_floor, "at")``)::

        Paper on Free runs daily; this strategy is 4h.
        A version with `target_timeframe` 1d runs on paper here. It trades a different clock, so this 4h backtest
        does not describe it; its own backtest does.
        Trader, Quant and Pro run faster. Plans are changed in the Keel web app.

    ``card`` renders the change line in the card's plain words.
    """
    lines = [floor_headline(info) + ".", floor_change_line(info, card=card)]
    more = limit_more_clause(info)
    if more:
        lines.append(f"{more} {where_plans_change()}")
    return [assert_plan_copy(line) for line in lines]


def floor_suggestion(info: dict) -> str:
    """The floor row's instruction (``keel.limit_copy``, the server's words):
    offer the admitted timeframe, never live trading around a paper limit."""
    return assert_plan_copy(suggestion_for_host(_lc.render_suggestion(_lc.CLOCK_FLOOR_UNIT), info))


def floor_notice(block: object) -> str | None:
    """The backtest result's heads-up from a served ``serving_floor`` (spec 02
    §C4.7): the side that applies, the plans that run faster::

        Paper on Free runs daily; this backtest is 4h. Trader, Quant and Pro run faster.

    The lead side only: an agent never steers to live to get around a paper
    floor (§C4.7), and states the live floor when asked. ``None`` without a
    served floor."""
    if not isinstance(block, dict) or not isinstance(block.get("floor"), str):
        return None
    info = floor_info(block)
    plan = own_plan_name(info) or "this plan"
    verb = "run" if info.get("applies") not in FLOOR_SIDES else "runs"
    sentence = f"{_floor_who(info)} on {plan} {verb} {_lc.floor_words(info['floor'])}"
    requested = info.get("requested")
    if isinstance(requested, str) and requested:
        sentence += f"; this backtest is {requested}"
    more = limit_more_clause(info)
    return assert_plan_copy(f"{sentence}. {more}" if more else f"{sentence}.")


# ─── The coin cap and the other v3 refusals with their own code (spec 02 §C4.3) ──

#: keel-api's coins-per-screen refusal (V3-API shape 1): the run, save, update
#: and copy of a screen whose resolved universe is over the plan's coin cap.
#: Nothing was spent; the remedy's ``apply`` is the argument the agent adds to
#: the SAME call (``narrow_to_plan: true``) to keep the top coins and run.
SCREEN_COINS_CODES: frozenset[str] = frozenset({"SCREEN_COINS_OVER_PLAN"})

#: The keys a plan-limit 422 keeps on ``detail``: the machine half, the
#: caller's own numbers, the remedy, and the other plans as NAMES only.
_PLAN_LIMIT_DETAIL_KEYS: tuple[str, ...] = (
    "code",
    "unit",
    "kind",
    "applies",
    "limit",
    "resolved",
    "floor",
    "requested",
    "plan",
    "plan_name",
    "remedy",
)


def plan_limit_detail(detail: dict) -> dict:
    """A plan-limit refusal's ``detail`` as an agent surface carries it: the
    machine half and the remedy, with ``higher_plans`` projected to
    ``more_plans`` (names only; founder Q1)."""
    projected = {k: detail[k] for k in _PLAN_LIMIT_DETAIL_KEYS if detail.get(k) is not None}
    if "higher_plans" in detail or "more_plans" in detail:
        projected.update(projected_more_plans(detail))
    return projected


def coins_wall(detail: dict) -> str:
    """The coin-cap wall: the server's own ``message`` (V3-API renders it with
    platform_auth's renderer), else the same wall rendered here from the
    served facts (``keel.limit_copy``, G1)."""
    served = detail.get("message")
    if isinstance(served, str) and served.strip():
        # the server's own wall names the plans that screen more coins; where plans are not shown, the fact alone
        return assert_plan_copy(without_other_plans(served.strip(), detail))
    info = {**detail, "unit": "screen_assets_max"}
    lines = quota_wall_lines(info)
    return " ".join(lines)


#: What a research refusal with its own RESEARCH_* code expects.
RESEARCH_REFUSAL_EXPECTED = "The message says what this call needs."


#: MCP-FINAL batch 2 #3: the research units that bound one run's size, not a count that frees or resets
#: (``research_backtests_max``: the settings one map version may run). A wall on one is fixed by a smaller run.
RESEARCH_SIZE_UNITS = frozenset({"research_backtests_max"})


def research_size_suggestion(info: dict) -> str:
    """A size wall's what-was-expected: the map-size wall read "Plan limit; don't retry before a slot frees", but no
    slot frees; the run is larger than the plan allows, and a smaller one runs now. Round 7 W2 (QD-103): said as a
    fact ("narrow an axis, then plan again" was a direction)."""
    tail = "The message carries the person's numbers"
    if more_plan_names(info):
        tail += " and which plans include more"
    return assert_plan_copy(
        f"Plan limit; this run is larger than the plan allows, and a plan with a narrower axis fits it. {tail}."
    )


def _research_refusal(payload: dict) -> "EntitlementError | None":
    """A research route's 403 (RI-237; 07 §3.4), or ``None`` for any other body.

    keel-api's research routes raise ``HTTPException(403, detail={"code",
    "message", "unit"})``: the code is one of the existing quota codes
    (``quota_exhausted``, ``quota_cap_reached``, ``plan_feature_unavailable``)
    or a ``RESEARCH_*`` code, and the message is the served sentence
    (``libs/research/words.py``, RL-53). Until RI-237 the nested shape fell to
    the scope-missing arm: code ``None``, the raw body as the message, and on
    the full profile "Re-login with live scope". Now the message is the served
    words, ``detail`` keeps the machine half (``code``, ``unit``), nothing
    re-authenticates, and a ``RESEARCH_*`` code is the envelope's own code (as
    a screen refusal's is). The quota codes keep ``insufficient_entitlements``
    with the specific code in ``detail.code`` (07 §3.4's row). A nested dict
    without a string message, or with any other code, is not this shape.
    """
    detail = payload.get("detail")
    if not isinstance(detail, dict):
        return None
    code, words = detail.get("code"), detail.get("message")
    if not isinstance(code, str) or not isinstance(words, str) or not words.strip():
        return None
    own = code.startswith("RESEARCH_")
    if code not in QUOTA_CODES and not own:
        return None
    err = EntitlementError(
        # ASQ-9 / O-2: on ChatGPT and Codex the server's sentence naming other plans leaves the words.
        without_other_plans(words.strip(), detail),
        # D-14 rule 5 (ENGINE relay, D-350): a research wall carries the mature tools' suggestion ("Plan limit; the
        # allowance resets Dec 3 …"), from the same quota_suggestion over the unit.
        suggestion=RESEARCH_REFUSAL_EXPECTED
        if own
        else research_size_suggestion(detail)
        if detail.get("unit") in RESEARCH_SIZE_UNITS
        else quota_suggestion({**detail, "code": code}),
    )
    if own:
        err.error_code = code
    err.detail = {k: v for k, v in detail.items() if k not in ("message", "higher_plans")}
    if "higher_plans" in detail:
        # Round 7 W2 (e): the studies wall now serves the plans that include more; the other plans ride as NAMES
        # only, as every other wall's detail carries them (``plan_limit_detail``, founder Q1)
        err.detail.update(projected_more_plans(detail))
    err.recovery_tool = None
    err.recovery_tool_args = None
    return err


def _research_not_found(body: str | None) -> "NotFoundError | None":
    """A research route's coded 404 (AUDIT S2-3; 07 §3.4), or ``None`` for any other body.

    keel-api nests a research 404 as ``HTTPException(404, detail={"code": "RESEARCH_…", "message", …})``
    (``RESEARCH_SHARE_NOT_FOUND``, ``RESEARCH_PROJECT_NOT_FOUND``, ``RESEARCH_STEP_NOT_FOUND`` and the rest). Until
    this arm it fell to the generic 404: the envelope code ``not_found`` and the strategy advice ("list yours via
    ``keel_strategy_search`` … ``keel_strategy_history``"), which names no research step. Typed as
    :func:`_research_refusal` types a 403: the served sentence is the message, the ``RESEARCH_*`` code is the
    envelope's own, ``detail`` keeps the machine half (``valid``, ``ref``), nothing re-authenticates, and the
    research hook (``_research_commands.REFUSALS``) adds the next step. Any other 404 is untouched."""
    import json as _json

    try:
        parsed = _json.loads(body) if isinstance(body, str) else None
    except ValueError:
        return None
    served = parsed.get("detail") if isinstance(parsed, dict) else None
    if not isinstance(served, dict):
        return None
    code, words = served.get("code"), served.get("message")
    # MCP-FINAL batch 2 #4: a study's subject that is not there (``STUDY_SUBJECT_NOT_FOUND`` from an address read) is
    # a validator code, not a ``RESEARCH_*`` one; it fell to the generic 404 and read ``not_found``.
    if not (isinstance(code, str) and code.startswith(("RESEARCH_", "STUDY_"))):
        return None
    if not isinstance(words, str) or not words.strip():
        return None
    err = NotFoundError(words.strip(), error_code=code, suggestion=RESEARCH_REFUSAL_EXPECTED)
    err.detail = {k: v for k, v in served.items() if k != "message"}
    err.recovery_tool, err.recovery_tool_args = None, None
    err.retryable = False
    return err


def _translate_403(body: str) -> "EntitlementError":
    """Distinguish a plan-limit 403 from a scope-missing 403.

    **Plan-limit case** — the body carries a quota ``code`` (or, from an
    older server, an ``entitlement:`` reason). Recovery is neither a tool
    call nor a re-auth. ``recovery_tool`` is explicitly None so the agent
    cannot fall into a "re-auth and try again" loop that can never clear a
    quota, and the served numbers ride in ``input``. There is no
    ``docs_url``: agent surfaces carry no plan destination (D-12, which
    supersedes D-3/D-9 there — the billing tab starts Stripe Checkout).

    **Scope-missing case** — the caller has the permission concept but the
    OAuth token doesn't carry the right scope tier (typically live trading
    without ``runner.*``). Where ``keel_auth_login`` is registered (the CLI
    and local MCP), recovery IS a tool call: re-login with
    ``keel_auth_login(scope='live')``. A hosted or listed server registers
    neither that tool nor a live-write tool, so its refusal names neither.
    """
    import json as _json

    # Best-effort JSON parse. keel-api emits RFC 7807 Problem Details.
    payload = {}
    if body:
        try:
            payload = _json.loads(body)
        except (ValueError, TypeError):
            payload = {}
    if not isinstance(payload, dict):
        payload = {}

    detail = payload.get("detail")
    detail_text = detail if isinstance(detail, str) and detail else (body or "")
    code = payload.get("code")
    served_reasons = payload.get("reasons")
    reasons = tuple(
        r
        for r in (served_reasons if isinstance(served_reasons, list) else ())
        if isinstance(r, str)
    )

    # Provisioning outcomes (keel-api Q-1519): the token authenticated a real
    # principal, and NEITHER re-auth nor a plan change can fix it — so no
    # recovery tool, and the pointer goes where the fix lives.
    if code == "not_provisioned":
        onboarding_url = f"{_app_url()}/onboarding"
        err = EntitlementError(
            detail_text or "Your account is not set up yet. Complete onboarding to continue.",
            error_code="not_provisioned",
            suggestion=(
                f"The account is not set up yet: onboarding at {onboarding_url} sets it "
                "up, and re-authenticating will not help."
            ),
            docs_url=onboarding_url,
            input={"code": code, "onboarding_url": onboarding_url},
        )
        err.recovery_tool = None
        err.recovery_tool_args = None
        return err
    if code == "account_deactivated":
        err = EntitlementError(
            detail_text or "This account has been deactivated.",
            error_code="account_deactivated",
            suggestion=(
                "This account is deactivated. Re-authenticating cannot change it; "
                "Keel support (support@usekeel.io) handles a deactivated account."
            ),
            input={"code": code},
        )
        err.recovery_tool = None
        err.recovery_tool_args = None
        return err

    # RI-237 (research spec 07 §3.3-§3.4): a research route refuses with its own
    # served words nested under `detail` ({"code", "message", "unit"}); read that
    # shape before anything below, so the words are the message and the raw body
    # never is. Every other 403 takes the arms below exactly as before.
    research = _research_refusal(payload)
    if research is not None:
        return research

    info = _quota_context(payload, payload.get("reasons"))

    if info is not None:
        # D-14: the agent's instruction, never a pitch — and no destination
        # (no `docs_url`, no URL in `example`). A metered limit lifts at the
        # reset; a cap when a slot frees (QA-W1); a feature not at all.
        suggestion = quota_suggestion(info)
        err = EntitlementError(
            _quota_message(info),
            suggestion=suggestion,
            input=info,
        )
        # Override the class-level recovery_tool for the plan-limit case —
        # re-auth doesn't clear a quota.
        err.recovery_tool = None
        err.recovery_tool_args = None
        return err

    # A CODED non-quota 403 (a feature flag such as SCREENER_PUBLISH_DISABLED)
    # keeps its machine half on `detail`, as the 404/409/422 arms do (Q-1742),
    # so a command can name the refusal's own next step (spec 06 §D1.7).
    machine, served = _refusal_detail(body)
    coded = served if machine is not None and machine not in QUOTA_CODES else None
    # A screen refusal (SCREENER_REFRESH_BELOW_FLOOR, a feature flag) is the
    # API's own coded 403, never a missing scope: it keeps its code and words.
    screen_refusal = coded is not None and machine.startswith(("SCREENER_", "SCREEN_"))
    if screen_refusal and not (isinstance(detail, str) and detail):
        # keel-api's HTTPException(detail={"code", "detail": <words>, ...})
        # nests its sentence; the raw body is never the message.
        words = _extract_detail(body)
        if isinstance(words, str) and words.strip() and not words.lstrip().startswith("{"):
            detail_text = words.strip()

    if not _local_tools_registered():
        # Hosted / listed: no live-write tool and no `keel_auth_login` is
        # registered here, so the refusal names neither (spec 05 §4 item 7).
        suggestion = (
            "The server refused this call for this account; `keel_account_status` "
            "reports the session and its plan limits."
        )
        denied = next(
            (r.rsplit(":", 1)[-1] for r in reasons if r.startswith("credential:scope_denied:")),
            None,
        )
        if denied and not screen_refusal:
            # Q-8373: keel-api's sentence for a missing scope sends the caller
            # to `keel auth login`, which no host has. A connection that lacks
            # an action gets the current set by reconnecting; if the refusal
            # stands after that, a hosted tool calls a route the connector may
            # not (the Q-8373 class), which is Keel's to fix.
            detail_text = f"This connection's permissions do not include {denied}."
            suggestion = (
                "Reconnecting the Keel connector in the client gives it the current "
                "permissions. If the same refusal returns after that, the fault is "
                "Keel's: report it with `keel_feedback`."
            )
        err = EntitlementError(
            detail_text or "403 Forbidden — the server refused this call for this account.",
            suggestion=suggestion,
        )
        err.recovery_tool = None
        err.recovery_tool_args = None
        err.server_reasons = reasons
        err.detail = coded
        if screen_refusal:
            err.error_code = machine
        return err

    # I-2 (round 3c, 3C-39's other half; level 1 only): a CLI or local credential with no `account.read` (an API
    # key made without the account scope) was told to re-login with live scope, which an API key cannot do and which
    # is not what it needs. It hears what it lacks and where paper books are read; its next call is the monitor.
    if not screen_refusal and "credential:scope_denied:account.read" in reasons and _shape_served():
        err = EntitlementError(
            "This credential has no account scope (account.read), so it cannot read accounts. Paper books are read "
            "with `keel live monitor` (`keel_live_monitor`).",
            suggestion=(
                "Read paper books with `keel_live_monitor`; reading accounts needs a key made with the account scope."
            ),
        )
        err.recovery_tool = "keel_live_monitor"
        err.recovery_tool_args = {}
        err.server_reasons = reasons
        err.detail = coded
        return err

    # I-1 (round 3d, 3D-14's other half; level 1 only): a 403 that names no missing scope (an owner check, a
    # refusal across accounts, a switch that is off) was told to re-login with live scope, which fixes none of them.
    # It now says the server's own sentence and where the session's limits are read, with no login as its next call.
    # A refusal that names a scope (`credential:scope_denied:*`) and every caller level 1 is off for read as before.
    if (
        not screen_refusal
        and not any(r.startswith("credential:scope_denied:") for r in reasons)
        and _shape_served()
    ):
        err = EntitlementError(
            detail_text or "403 Forbidden: the server refused this call for this account.",
            suggestion=(
                "Nothing in this session's login would change this answer; `keel_account_status` reports the "
                "session and its plan limits."
            ),
        )
        err.recovery_tool = None
        err.recovery_tool_args = None
        err.server_reasons = reasons
        err.detail = coded
        return err

    # Not a plan limit → the scope-missing default shape.
    err = EntitlementError(
        detail_text
        or (
            "403 Forbidden. If this is a live-trading tool "
            "(deploy/pause/resume/stop), your session likely lacks the "
            "`runner.*` scope tier — re-login with the live consent: "
            "`keel_auth_login(scope='live')` or `keel auth login --scope live`. "
            "Otherwise check `keel_account_status` for plan limits."
        ),
        suggestion=(
            "Re-login with live scope (`keel_auth_login(scope='live')`) if "
            "this is a live-trading tool, or check `keel_account_status` for plan limits."
        ),
    )
    err.server_reasons = reasons
    err.detail = coded
    if screen_refusal:
        # A coded non-quota refusal (SCREENER_REFRESH_BELOW_FLOOR) is not a
        # missing scope: no re-login, and the envelope carries its own code.
        err.error_code = machine
        err.recovery_tool = None
        err.recovery_tool_args = None
        err.suggestion = None
    return err


# ─── One refusal shape (quant-direction-and-plans spec 01 §3.3, T15; lane D2) ─
#
# Every refusal an agent surface serves (the CLI, the local server, the hosted
# connector) carries, BESIDE everything it carries today, four fields:
#
#   cause      one value of REFUSAL_CAUSES: one cause per value, so an agent
#              branches on it instead of on today's codes, of which one
#              (`handoff_required`, `insufficient_entitlements`) means several
#              causes and many mean one;
#   refused    what was refused: the tool, and where known the inputs, the
#              plan unit or the blocked action;
#   allowed    what the account's plan does allow for the same question, only
#              where the service said it (its own plan's numbers, floor, reset
#              and remedy; never another plan's number, never a link: D-12);
#   next_call  the call that would work, ``{tool, args[, reason, after,
#              fill]}``, only for a tool THIS surface lists, else null.
#
# Additive: `code`, `message`, `what_was_expected`, `example`,
# `suggested_next_action`, `detail`, `exit_code`, `retryable`, the handoff's
# fields, the words and the error bit are what they were. The fields are served
# only while level 1 is on for the caller (build plan §2 rule 5: a new field is
# served only when asked for); off, an envelope is byte for byte today's.
#
# `next_call`, not `next`: a successful answer's `next` is a one-line string in
# the output schemas (`_output_schemas._BASE_PROPS`) and an error envelope rides
# in the same structuredContent, so an object there would break the schema.

#: Every cause, with what it means. One cause per value. A value without a
#: producer is refused by tests/test_refusal_shape.py.
REFUSAL_CAUSES: dict[str, str] = {
    "plan_limit": "A metered allowance of the plan is used up until it resets.",
    "slot_limit": "Every slot of a count the plan caps is in use; one frees when the person stops or removes one.",
    "clock_limit": "The clock asked for is faster than the plan's floor.",
    "size_limit": "The request is larger than the plan allows in one call; a smaller one runs now.",
    "locked_part": "The plan does not include this part.",
    "not_found": "What the call names does not exist, is no longer there, or is not this account's.",
    "not_supported_yet": "This Keel service, or this account, does not support this tool or input yet.",
    "not_on_surface": "This surface does not serve this tool or this thing; another surface does.",
    "invalid_input": "The call's inputs are wrong, or the platform's rules refuse what they ask for.",
    "conflict": "The thing changed after it was read, or its state refuses this action now.",
    "auth_required": "The session, or its permissions, do not cover this call.",
    "user_step": "A step only the person can take, outside this call.",
    "rate_limited": "Too many calls in a short time.",
    "service_error": "Keel failed, or could not confirm the call; it did not complete as asked.",
}

#: The four fields the shape adds, in the order they are served.
REFUSAL_FIELDS: tuple[str, ...] = ("cause", "refused", "allowed", "next_call")

#: A plan limit's kind (:func:`limit_kind`) to its cause.
_CAUSE_BY_LIMIT_KIND: dict[str, str] = {
    CONSUMABLE: "plan_limit",
    CAP: "slot_limit",
    FLOOR: "clock_limit",
    SETTING: "size_limit",
    FEATURE: "locked_part",
}

#: A refusal's ``detail.reason`` where one code serves several causes (lane D1's level 1 refusals).
_CAUSE_BY_REASON: dict[str, str] = {
    "level1_off": "not_supported_yet",
    "level1_input_unsupported": "not_supported_yet",
    "level1_not_applied": "service_error",
}

#: Codes whose cause the families below would get wrong, or that are worth saying by name. Every other code takes
#: a family rule, then its exit code. Plan limits are read from their served facts first (:func:`_plan_info`).
CAUSE_BY_CODE: dict[str, str] = {
    # Plan limits named by their own code, when no unit was served.
    "quota_exhausted": "plan_limit",
    "budget_exhausted": "plan_limit",
    "SERVING_EXCEEDS_PLAN_BURST_DEADLINE": "plan_limit",
    "SERVING_VENUE_BUDGET_RUNWAY_BELOW_FLOOR": "plan_limit",
    "quota_cap_reached": "slot_limit",
    "cap_exceeded": "slot_limit",
    "LIVE_SHARE_ACTIVE_LINK_LIMIT": "slot_limit",
    "PAPER_SHARE_ACTIVE_LINK_LIMIT": "slot_limit",
    "SHARE_LINK_LIMIT": "slot_limit",
    "plan_feature_unavailable": "locked_part",
    "SERVING_CLOCK_BELOW_PLAN_FLOOR": "clock_limit",
    "SCREENER_REFRESH_BELOW_FLOOR": "clock_limit",
    "SCREEN_COINS_OVER_PLAN": "size_limit",
    # Not there.
    "not_found": "not_found",
    "gone": "not_found",
    "unknown_cell": "not_found",
    "unknown_library_entry": "not_found",
    "unknown_variant": "not_found",
    "LIVE_SHARE_REVOKED": "not_found",
    # Not yet, on this service or for this account.
    "RESEARCH_PAUSED": "not_supported_yet",
    "paper_not_enabled": "not_supported_yet",
    "not_implemented": "not_supported_yet",
    "LIVE_SHARE_CAPABILITY_DISABLED": "not_supported_yet",
    "LIVE_SHARE_CREATION_DISABLED": "not_supported_yet",
    "LIVE_SHARE_PERFORMANCE_PUBLISHER_DISABLED": "not_supported_yet",
    "LIVE_SHARE_ROLLOUT_DENIED": "not_supported_yet",
    "org_create_disabled": "not_supported_yet",
    # Served by another surface.
    "tool_not_found": "not_on_surface",
    "local_file_not_supported": "not_on_surface",
    "open_not_available_hosted": "not_on_surface",
    "paper_run_not_listed": "not_on_surface",
    "share_id_not_openable_here": "not_on_surface",
    "anon_no_app_link": "not_on_surface",
    "operator_only": "not_on_surface",
    # Wrong input.
    "usage_error": "invalid_input",
    "validation_failed": "invalid_input",
    # Changed, or a state that refuses the action.
    "conflict": "conflict",
    "sync_conflict": "conflict",
    "local_ahead": "conflict",
    "HEAD_MOVED": "conflict",
    "PARENT_VERSION_NOT_HEAD": "conflict",
    "BACKTEST_ALREADY_TERMINAL": "conflict",
    "LIVE_SHARE_REVISION_CONFLICT": "conflict",
    "paper_run_state_conflict": "conflict",
    "paper_run_up_to_date": "conflict",
    "deployment_stopped": "conflict",
    "deployment_closing": "conflict",
    "close_in_flight": "conflict",
    # The session or its permissions.
    "auth_failed": "auth_required",
    "scope_required": "auth_required",
    "insufficient_scope": "auth_required",
    "scope_not_granted": "auth_required",
    "grant_revoked": "auth_required",
    "forbidden": "auth_required",
    # The person's own step.
    "handoff_required": "user_step",
    "not_provisioned": "user_step",
    "account_deactivated": "user_step",
    "cli_confirmation_required": "user_step",
    "live_trading_disarmed": "user_step",
    "direct_deploy_disabled": "user_step",
    "known_issue_upgrade_required": "user_step",
    "LIVE_SHARE_WIDENING_CONFIRMATION_REQUIRED": "user_step",
    "no_app_consent": "user_step",
    "opt_in_signature_required": "user_step",
    # Too many calls.
    "rate_limited": "rate_limited",
    "suggestion_rate_limited": "rate_limited",
    "velocity_throttled": "rate_limited",
    "app_concurrency_limited": "rate_limited",
    "BACKTESTS_IN_FLIGHT": "rate_limited",
    # Keel failed.
    "error": "service_error",
    "server_error": "service_error",
    "internal_error": "service_error",
    "unexpected_response": "service_error",
    "invalid_response": "service_error",
    "malformed_response": "service_error",
    "run_failed": "service_error",
    "tool_error": "service_error",
    "source_unavailable": "service_error",
    "share_expiry_not_set": "service_error",
    "resource_busy": "service_error",
    "account_busy": "service_error",
    "SHARD_EQUIVALENCE_CHECK_PENDING": "service_error",
    "SERVING_PLAN_UNKNOWN": "service_error",
    "backtested_package_inconsistent": "service_error",
    "backtested_source_hash_mismatch": "service_error",
    "backtested_source_invalid": "service_error",
    "reconciliation_job_provenance_invalid": "service_error",
    "upgrade_verification_failed": "service_error",
    "invalid_api_url": "service_error",
    "schedule_not_disabled": "service_error",
    "close_unavailable": "service_error",
    "app_velocity_unconfigured": "service_error",
    "app_risk_limits_unreadable": "service_error",
    # What the hosted dispatch records for an exception raised past the adapter (its class name): FastMCP's own two
    # refusals of the caller's request, and a handler that broke the adapter's envelope promise.
    "ValidationError": "invalid_input",
    "NotFoundError": "not_on_surface",
    "ToolError": "service_error",
    # The SDK's own literals whose exit code says otherwise (they keep it: the code and exit code are today's).
    "confirmation_token_expired": "invalid_input",
    "confirmation_token_invalid": "invalid_input",
    "confirmation_token_mismatch": "invalid_input",
    "deploy_intent_wrong_org": "invalid_input",
    "update_intent_wrong_org": "invalid_input",
    "checkout_failed": "service_error",
    "diagnostics_failed": "service_error",
    "discard_failed": "service_error",
    "pull_failed": "service_error",
    "status_failed": "service_error",
    "upgrade_unavailable": "service_error",
    "deploy_intent_status_unexpected": "service_error",
    "update_intent_mint_unexpected": "service_error",
    "update_intent_status_unexpected": "service_error",
    "performance_contract_unavailable": "service_error",
    "universe_refresh_not_applied": "service_error",
    # keel-api codes Keel owns as its own failure whose words a family would read otherwise.
    "ledger_row_not_found": "service_error",
    "missing_nonces": "service_error",
    "STUDY_EDIT_UNSOUND": "service_error",
    "RESEARCH_PLAN_ID_COLLISION": "service_error",
    # A coded 413 (exit 1): the snapshot is larger than a share holds; fewer views fit.
    "RESEARCH_SHARE_TOO_LARGE": "invalid_input",
}

#: Family rules by the code's own words, tried after :data:`CAUSE_BY_CODE`, in order.
_CAUSE_BY_SUFFIX: tuple[tuple[str, str], ...] = (
    ("_not_found", "not_found"),
    ("_NOT_FOUND", "not_found"),
    ("_REMOVED", "not_found"),
    ("_NOT_INCLUDED", "locked_part"),
    ("_changed", "conflict"),
    ("_stale", "conflict"),
    ("_conflict", "conflict"),
)
_CAUSE_BY_PREFIX: tuple[tuple[str, str], ...] = (
    ("missing_", "invalid_input"),
    ("invalid_", "invalid_input"),
)

#: The exit code of a refusal no rule above names (this module's classes): the class's own cause.
_CAUSE_BY_EXIT_CODE: dict[int, str] = {
    2: "invalid_input",
    3: "not_found",
    4: "auth_required",
    5: "conflict",
    6: "auth_required",  # an EntitlementError that is not a plan limit: the scope-missing 403
    7: "invalid_input",
}

#: A DSL or study rule code (keel-api's ``ISSUE_CODE_PATTERN``): the platform's rules refuse the input.
_RULE_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")

#: The plan facts a refusal may serve as ``allowed`` (the caller's OWN plan only; ``more_plans`` is never one).
_ALLOWED_KEYS: tuple[str, ...] = (
    "plan",
    "plan_name",
    "limit",
    "used",
    "remaining",
    "period",
    "resets_at",
    "floor",
    "applies",
    "remedy",
)

#: An argument value that is a placeholder, not a value (``"<strategy_id>"``, ``"str_…"``).
_PLACEHOLDER_RE = re.compile(r"^<[^>]*>$|…|\.\.\.$")


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _plan_info(envelope: dict) -> dict | None:
    """The served plan-limit facts of a refusal, or ``None`` when it is not a plan limit.

    In the order the builders put them: a handoff's ``limit_details``; a quota 403's ``example`` (``_translate_403``
    serves its normalized block there); a research or plan-limit ``detail`` carrying a quota code, a floor or the
    coin cap."""
    limits = _dict(envelope.get("limit_details"))
    if limits.get("unit") or limits.get("kind"):
        return limits
    example = _dict(envelope.get("example"))
    if envelope.get("code") == "insufficient_entitlements" and example.get("unit"):
        return example
    detail = _dict(envelope.get("detail"))
    inner = detail.get("code")
    if inner in QUOTA_CODES or envelope.get("code") in QUOTA_CODES:
        return {**detail, "code": inner if inner in QUOTA_CODES else envelope.get("code")}
    if inner in PLAN_FLOOR_CODES and detail.get("floor") is not None:
        return {**detail, "kind": FLOOR}
    if inner in SCREEN_COINS_CODES:
        return {**detail, "unit": detail.get("unit") or "screen_assets_max"}
    return None


def refusal_cause(envelope: dict, *, cause: str | None = None) -> str:
    """The one cause (:data:`REFUSAL_CAUSES`) of an error envelope.

    ``cause`` given (the builder knew it) wins. Otherwise, in order: a level 1 ``detail.reason``; served plan-limit
    facts, by their kind; the code (and a coded ``detail``'s code) in :data:`CAUSE_BY_CODE`; a handoff by what it
    asks of the person; the code's family; a rule code; the exit code; and Keel's own failure last. Never raises:
    every envelope has a cause."""
    if cause is not None:
        if cause not in REFUSAL_CAUSES:
            raise ValueError(
                f"{cause!r} is not a refusal cause. Known: {', '.join(REFUSAL_CAUSES)}."
            )
        return cause
    detail = _dict(envelope.get("detail"))
    reason = detail.get("reason")
    if isinstance(reason, str) and reason in _CAUSE_BY_REASON:
        return _CAUSE_BY_REASON[reason]
    info = _plan_info(envelope)
    if info is not None:
        return _CAUSE_BY_LIMIT_KIND[limit_kind(info)]
    code = envelope.get("code")
    inner = detail.get("code")
    if code == "handoff_required":
        verify = _dict(_dict(envelope.get("resume")).get("verify_call"))
        if (
            verify.get("tool") == "keel_auth_login"
            or "scope" in str(envelope.get("reason") or "").lower()
        ):
            return "auth_required"
        return "user_step"
    for candidate in (code, inner):
        if isinstance(candidate, str) and candidate in CAUSE_BY_CODE:
            return CAUSE_BY_CODE[candidate]
    for candidate in (code, inner):
        if not isinstance(candidate, str):
            continue
        for suffix, found in _CAUSE_BY_SUFFIX:
            if candidate.endswith(suffix):
                return found
        for prefix, found in _CAUSE_BY_PREFIX:
            if candidate.startswith(prefix):
                return found
    exit_code = envelope.get("exit_code")
    if exit_code == 1:
        # A 5xx, a transport failure or a response Keel could not use (this module's exit code 1), whatever its code.
        return "service_error"
    if isinstance(code, str) and _RULE_CODE_RE.match(code):
        return "invalid_input"
    if isinstance(exit_code, int) and exit_code in _CAUSE_BY_EXIT_CODE:
        return _CAUSE_BY_EXIT_CODE[exit_code]
    return "service_error"


#: What the hosting process's own listing for THIS caller keeps, beyond the SDK's listed set: the hosted server
#: (``services/mcp-server`` ``dispatch.on_list_tools``) lists only the tools the caller's credential scopes grant, so
#: a ``next_call`` is held to the same predicate. Bound per request by the hosting process
#: (:func:`caller_listing_context`, ``dispatch.on_message``); ``None`` (the CLI, a local server, a caller whose scopes
#: grant everything) narrows nothing.
_CALLER_LISTS: ContextVar[Callable[[str], bool] | None] = ContextVar(
    "keel_caller_lists", default=None
)


@contextmanager
def caller_listing_context(lists: Callable[[str], bool] | None) -> Iterator[None]:
    """Bind ``lists`` (a canonical tool name -> whether this caller's own ``tools/list`` carries it) for the
    duration: :func:`tool_on_surface` then serves a ``next_call`` only for a tool that predicate keeps. ``None``
    narrows nothing."""
    token = _CALLER_LISTS.set(lists)
    try:
        yield
    finally:
        _CALLER_LISTS.reset(token)


def _caller_lists(name: str) -> bool:
    lists = _CALLER_LISTS.get()
    return True if lists is None else bool(lists(name))


def tool_on_surface(name: object) -> bool:
    """Whether THIS surface lists ``name`` for this caller: the hosted connector and the listed profile its listed
    set (per caller), narrowed on the hosted server to the tools the caller's own scoped listing keeps
    (:func:`caller_listing_context`); the CLI every command it registers; a local server (and a direct SDK call) the
    tools its toolsets load. A name this SDK does not know is not listed."""
    if not isinstance(name, str) or not name:
        return False
    from keel.tools.outcomes import OUTCOMES, _bootstrap
    from keel.tools.outcomes import _toolsets as ts

    name = ts.canonical_tool_name(name)
    if ts.is_listed_profile():
        return name in ts.listed_profile_tools() and _caller_lists(name)
    _bootstrap()
    tool = OUTCOMES.get(name)
    if tool is None:
        return False
    from keel.surface import current_surface

    if current_surface() == "cli":
        return (
            not tool.mcp_only
            and (ts.research_served() or not ts.is_research_tool(name))
            and ts.level1_tool_served(name)
        )
    return ts.is_tool_loaded(
        tool.toolset,
        ts.load_toolsets(),
        local_only=tool.local_only,
        name=name,
        cli_only=tool.cli_only,
    ) and _caller_lists(name)


def _filled(call: dict) -> dict | None:
    """``call`` as a ``next_call``: its tool and args, the args it cannot fill named in ``fill`` (a ``None`` or a
    placeholder is not a value), its reason and when to make it. ``None`` when no tool is named."""
    tool = call.get("tool")
    if not isinstance(tool, str) or not tool:
        return None
    args = _dict(call.get("args"))
    unfilled = sorted(
        k
        for k, v in args.items()
        if v is None or (isinstance(v, str) and _PLACEHOLDER_RE.search(v))
    )
    out: dict = {"tool": tool, "args": {k: v for k, v in args.items() if k not in unfilled}}
    if unfilled:
        out["fill"] = unfilled
    for key in ("reason", "after", "after_s"):
        if call.get(key) is not None:
            out[key] = call[key]
    return out


def _default_next(cause: str, envelope: dict, tool: str | None, args: dict | None) -> dict | None:
    """The same call, where the cause says it works as it is later or without the inputs refused."""
    if tool is None:
        return None
    same = {k: v for k, v in _dict(args).items() if v is not None}
    info = _plan_info(envelope) or {}
    detail = _dict(envelope.get("detail"))
    if cause == "plan_limit" and info.get("resets_at") is not None:
        return {"tool": tool, "args": same, "after": info["resets_at"]}
    if cause == "rate_limited":
        wait = detail.get("retry_after_s", envelope.get("retry_after_s"))
        return {"tool": tool, "args": same, **({"after_s": wait} if wait is not None else {})}
    if cause == "service_error" and envelope.get("retryable") is True:
        return {"tool": tool, "args": same}
    if cause == "not_supported_yet" and detail.get("reason") == "level1_input_unsupported":
        refused = set(detail.get("inputs") or ())
        return {"tool": tool, "args": {k: v for k, v in same.items() if k not in refused}}
    return None


def _refused(envelope: dict, tool: str | None, info: dict | None) -> dict:
    refused: dict = {"tool": tool}
    detail = _dict(envelope.get("detail"))
    inputs = detail.get("inputs")
    if isinstance(inputs, list) and inputs:
        refused["inputs"] = list(inputs)
    if info is not None and info.get("unit"):
        refused["limit"] = info["unit"]
    if isinstance(envelope.get("blocked_action"), str):
        refused["action"] = envelope["blocked_action"]
    return refused


def _allowed(info: dict | None) -> dict | None:
    if info is None:
        return None
    allowed = {k: info[k] for k in _ALLOWED_KEYS if info.get(k) is not None}
    return allowed or None


def _kept_allowed(envelope: dict) -> dict | list | None:
    """Round L2 (I-2; L2-19, L2-50): an ``allowed`` the refusal already carries is kept, never replaced by the plan's
    facts: the envelope's own (a dict, or a list), else keel-api's list in ``detail.allowed`` (the values or fields a
    records refusal names, 3D-15 and L2-19's ``PREFERENCE_VALUE_SHAPES``). None when neither is there."""
    own = envelope.get("allowed")
    if isinstance(own, dict) or (isinstance(own, list) and own):
        return own
    served = _dict(envelope.get("detail")).get("allowed")
    return served if isinstance(served, list) and served else None


def _shape_served() -> bool:
    """Whether this caller is served the refusal shape: level 1 on (``_toolsets.level1_on``)."""
    from keel.tools.outcomes._toolsets import level1_on

    return level1_on()


def refusal_shape(
    envelope: dict,
    *,
    tool: str | None = None,
    args: dict | None = None,
    cause: str | None = None,
    next_call: dict | None = None,
) -> dict:
    """``envelope`` with the one refusal shape (``cause``, ``refused``, ``allowed``, ``next_call``) added beside
    everything it carries, while level 1 is on for this caller; ``envelope`` unchanged otherwise.

    The ONE place the shape is built: :meth:`KeelError.to_envelope` calls it for every raised refusal, and an
    adapter calls it again with the ``tool`` and ``args`` of the call (which name ``refused.tool`` and complete the
    same-call ``next_call``) and on an envelope it builds by hand. Idempotent: a second call keeps the first's
    cause, ``allowed`` and a ``next_call`` already found. No existing key is changed or removed.

    ``next_call`` is, in order: the builder's own (``next_call``); ``suggested_next_action``'s tool; a handoff's
    ``resume.verify_call``; the same call where the cause says it works later (a plan limit after its served reset,
    a rate limit after its wait, a retryable failure) or without the level 1 inputs refused. It is served only for a
    tool this surface lists (:func:`tool_on_surface`), else ``null``: never a tool the caller cannot call."""
    if not isinstance(envelope, dict) or not isinstance(envelope.get("code"), str):
        return envelope
    if not _shape_served():
        return envelope
    out = dict(envelope)
    info = _plan_info(out)
    found = (
        out.get("cause") if out.get("cause") in REFUSAL_CAUSES else refusal_cause(out, cause=cause)
    )
    refused = _refused(out, tool, info)
    earlier = _dict(out.get("refused"))
    if earlier:
        refused = {**refused, **{k: v for k, v in earlier.items() if v is not None}}
    candidates = [
        out.get("next_call"),
        next_call,
        _dict(out.get("suggested_next_action")),
        _dict(_dict(out.get("resume")).get("verify_call")),
        _default_next(found, out, tool, args),
    ]
    chosen = None
    for candidate in candidates:
        call = _filled(candidate) if isinstance(candidate, dict) else None
        if call is not None and tool_on_surface(call["tool"]):
            chosen = call
            break
    if chosen is not None and found == "plan_limit" and "after" not in chosen:
        # A spent allowance: whichever call works, works after the served reset.
        resets_at = (info or {}).get("resets_at")
        if resets_at is not None:
            chosen["after"] = resets_at
    allowed = _kept_allowed(out) or _allowed(info)
    out["cause"] = found
    out["refused"] = refused
    out["allowed"] = allowed
    out["next_call"] = chosen
    return out
