"""`keel_share_create` — publish a strategy or backtest at a public URL.

Replaces:
- The `sharing_create_link` MCP tool.
- The `keel sharing create-link` CLI command.

Per spec §4 row "share_create" + §8 sharing model:

- The single outcome tool where `share_url` IS non-null on success
  (every other tool returns `share_url = None`).
- Public AND irreversible (2026-10-01, Q-2080; reverses Q-1506): a share
  discloses the selected data publicly, and revoking the link later does
  not retract what a recipient already opened or copied — so it carries
  `destructiveHint=true`. It is a write (`readOnlyHint=false`), and the
  CLI asks before publishing (`confirm_in_cli=true`).
- `target_id` auto-detects from prefix:
    * `str_*` → POST /v1/strategies/{strategy_id}/share-links
    * `btr_*` → POST /v1/backtests/{backtest_run_id}/share-link
- `target_type` is an explicit override when the prefix is ambiguous.
- Both routes are STRICT since Q-2255 (keel-api forbids unknown fields and
  422s a contradictory pair): the recipient's permission is DERIVED from
  `include_source` — source shown ⇒ `fork`, hidden ⇒ `view` — so this tool
  never sends `permission`; a full-profile caller who passes one that
  contradicts `include_source` is refused here, before anything publishes.
  `expires_at` is sent on both routes and must be a future, timezone-aware
  ISO-8601 instant.

The link is returned ready to post (Q-2587, founder 2026-10-09: "for create
share, yes just wait till generation done so it's ready"). Both routes are
called with `wait_for_card=true`, and keel-api — the one owner of the wait,
so the CLI, the local MCP server and the hosted one inherit it identically —
returns once the link-preview card exists, bounded at ~10 s. A link whose
card is not there yet comes back with `preview_note` saying so, because a
crawler that unfurls it before the card lands caches a text-only preview.

Do NOT use to fetch an existing share URL — read the strategy or
backtest resource instead.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode, urlsplit

from keel.api_path import seg
from keel.errors import KeelError

from . import register
from ._base import OutcomeResult, OutcomeTool, ToolContext, listed_schema, with_edits
from .open_in_app import app_base, app_url_for


class ShareOutcome(OutcomeResult):
    """3D-25 (every account, the plan's "all"): a share's ``url_line`` names the share link it made, on the root
    ``share_url`` uses on this surface, where it named the app's page (``hero_url``: the shared thing's own page, or
    with level 1 and ``shares`` the account's ``/share-links``, :func:`share_hero_url`), which can be another host (on
    hosted staging the tailnet app beside the public share root). The line itself reads no switch."""

    def to_envelope(self) -> dict:
        envelope = super().to_envelope()
        if self.share_url:
            envelope["url_line"] = f"Share link: {self.share_url}"
        return envelope


#: L2-49 (T30, W32 Sonnet), every account (the coordinator's ruling, QD-86; a true fact): what a strategy or backtest
#: link's page shows and that it does not change. keel-api pins a strategy share to the head's commit and its latest
#: completed run when the link is made (``routers/sharing.py``), and a backtest share to its run. Reads no switch, so
#: a strategy share still reads none (``test_s2_shares_screens_level1``). A paper run's page follows the run; a study's
#: snapshot says so in its own receipt.
SNAPSHOT_FIXED = "it does not change, and a link cannot be edited."


def snapshot_line(target_type: str, result: dict, target_id: str) -> str | None:
    """L2-49: the answer's one line on what the shared page is, for a strategy or backtest share; None otherwise."""
    if target_type == "backtest":
        run = result.get("backtest_run_id") or target_id
        return f"The page is a snapshot of {run} as it ran; {SNAPSHOT_FIXED}"
    if target_type != "strategy":
        return None
    commit = result.get("commit_id")
    run = result.get("backtest_run_id")
    version = f"the version saved now (commit {commit})" if commit else "the version saved now"
    with_run = f" and its latest backtest {run}" if run else ""
    return f"The page is a snapshot of {version}{with_run}; {SNAPSHOT_FIXED}"


#: R8W item 1 (host walk 2026-12-16b, claude.ai P7: "?ref=F1SRRU … looks like a referral code … I haven't tested
#: that"), every account (a true fact, as :data:`SNAPSHOT_FIXED`): what a share link's ``ref`` is. keel-api answers a
#: create with the owner's referral code (Q-2076) and the link carries it; keel-app's middleware writes a real code to
#: the referral cookie, first touch for 30 days (``services/keel-app/src/lib/referral-cookie.ts``), and a sign-up
#: reads that cookie. The share page itself reads ``ref`` for its view event only, so it opens the same without one.
REF_LINE = (
    "ref={code} in the link is this account's referral code: someone who opens the link and signs up within 30 days "
    "is credited to this account as a referral (the first referral link a browser opens counts). The page opens the "
    "same without it."
)


def ref_line(share_url: Any) -> str | None:
    """:data:`REF_LINE` for the ``ref`` a share link carries; None for a link without one."""
    from urllib.parse import parse_qs, urlsplit

    if not isinstance(share_url, str) or not share_url:
        return None
    codes = parse_qs(urlsplit(share_url).query).get("ref") or []
    code = codes[0].strip() if codes else ""
    return REF_LINE.format(code=code) if code else None


def permission_for(include_source: bool) -> str:
    """keel-api's rule (Q-2255): the source shown ⇒ recipients may fork it;
    hidden ⇒ view only. One owner of the derivation on this side."""
    return "fork" if include_source else "view"


def parsed_expiry(value: Any) -> str | None:
    """``expires_at`` as keel-api accepts it: a future, timezone-aware
    ISO-8601 instant, or ``None`` when omitted. Anything else is a usage
    error here — the API would 422 the same call after the fact."""
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise KeelError(
            f"`expires_at` must be an ISO-8601 datetime string (got {value!r}).",
            error_code="invalid_expires_at",
            exit_code=2,
            suggestion="Pass e.g. `expires_at='2026-12-31T00:00:00Z'`, or omit it for no expiry.",
        )
    text = value.strip().replace("Z", "+00:00")
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        raise KeelError(
            f"`expires_at` is not an ISO-8601 datetime: {value!r}.",
            error_code="invalid_expires_at",
            exit_code=2,
            suggestion="Pass e.g. `expires_at='2026-12-31T00:00:00Z'`, or omit it for no expiry.",
        ) from None
    if when.tzinfo is None:
        raise KeelError(
            f"`expires_at` needs a timezone (got {value!r}).",
            error_code="invalid_expires_at",
            exit_code=2,
            suggestion="Add an offset or `Z`, e.g. `expires_at='2026-12-31T00:00:00Z'`.",
        )
    if when <= datetime.now(UTC):
        raise KeelError(
            f"`expires_at` is in the past ({value!r}); a share cannot expire before it exists.",
            error_code="invalid_expires_at",
            exit_code=2,
            suggestion="Pass a future instant, or omit `expires_at` for no expiry.",
        )
    return when.isoformat()


#: Asks keel-api to hold the create until the share card exists (Q-2587).
#: A query parameter, not a body field: the strict body models refuse
#: unknown fields, and an older keel-api ignores an unknown query parameter.
_WAIT_FOR_CARD = {"wait_for_card": "true"}

PREVIEW_PENDING_NOTE = (
    "The preview image is still generating; wait a few seconds before posting the link."
)
PREVIEW_FAILED_NOTE = (
    "The preview image could not be generated; the link works but will unfurl without an image."
)


def preview_note(result: dict) -> str | None:
    """One honest line when the link's preview card is not ready, else None.

    Silent when keel-api did not report a status, or renders no cards at all
    (`artifacts_enabled=false`): there is no image to wait for."""
    status = result.get("artifacts_status")
    if not status or status == "ready" or result.get("artifacts_enabled") is False:
        return None
    return PREVIEW_FAILED_NOTE if status == "failed" else PREVIEW_PENDING_NOTE


# ── Level 1 (tool spec T14; lane S2; 3C-9): an expiry on a study link and a paper link ─────────────────────────
#
# A strategy or backtest link takes `expires_at` in its create call, and so, with the capability `shares`, does a
# study or paper link: keel-api writes the expiry beside the link in the create's own transaction and echoes the
# instant applied. One call, on every surface (3C-9: the hosted connector holds no `sharing.update` or
# `sharing.revoke` scope, so a second call to set the expiry, or to end the link when that failed, could never be
# made there and the link never expired). Off, `expires_at` on a study or a paper run is refused exactly as before,
# in the same words, and nothing is sent.

SHARES_CAPABILITY = "shares"


def shares_on() -> bool:
    """Whether a study or paper link takes an expiry for this caller: level 1 is on and the caller's service lists
    `shares` (lane D1's switch). Asked when a caller gives `expires_at` on a study or a paper run, and once a
    strategy, backtest or paper link exists, for the answer's page (:func:`share_hero_url`); a refusal reads none."""
    from ._toolsets import level1_on

    return level1_on(SHARES_CAPABILITY)


def share_hero_url(target_type: str, target_id: str, ctx: ToolContext) -> str:
    """The app page a share's answer links (``hero_url``), read once the link exists.

    F-A1 (level 3 walk, 2026-12-15): ``/share-links`` was a 404, so the hero became the shared thing's own page (a
    paper run's ``/paper/{id}``). Level 3 item 6 (L3D, Q-9785) built ``/share-links``, the page listing every link
    the account has made with an End on each, so with level 1 on and ``shares`` listed the hero is that page again.
    The page is keel-app's 404 for an account whose level 1 is off (keel-api answers its list read 404), so off, and
    on the listed profile (whose level 1 is always off), the hero stays the shared thing's page, as today."""
    if shares_on():
        return f"{app_base(ctx)}/share-links"
    return app_url_for(target_type, target_id, ctx)


def applied_expiry(result: Any, share_id: str) -> str:
    """The instant keel-api says it applied to a create that was sent `expires_at`. A create that answers without
    one made a link that does not expire: say so, with the link's id, rather than serve it as expiring."""
    applied = result.get("expires_at") if isinstance(result, dict) else None
    if not applied:
        raise KeelError(
            f"The share link {share_id} was made, but Keel did not confirm an expiry: it is public and does not "
            "expire.",
            error_code="share_expiry_not_set",
            suggestion="End it from its page in the Keel web app, or share again once the service applies expiries.",
            input={"share_id": share_id},
        )
    return str(applied)


def _infer_target_type(target_id: str) -> str:
    if target_id.startswith("stu_"):
        return "study"
    if target_id.startswith("str_"):
        return "strategy"
    if target_id.startswith("btr_"):
        return "backtest"
    # Unknown prefix — let the caller force it via `target_type`.
    return ""


def _paper_targets_enabled() -> bool:
    """Whether this process serves the `paper` target (S06 §3.7, §3.11 item 1):
    on the full profile once the paper SDK is released, and on listed only
    with the listed flag on too (§3.4.2). Otherwise the tool is HEAD's."""
    from . import _toolsets

    if not _toolsets.PAPER_SDK_RELEASED:
        return False
    return not _toolsets.is_listed_profile() or _toolsets.listed_paper_enabled()


def _share_run(
    target_id: str,
    target_type: str,
    include_source: bool,
    ctx: ToolContext,
    expires_at: str | None = None,
) -> dict:
    """A `dep_` id's share (S06 §3.7, R-10): the venue block decides, read once
    before any share call. A `practice` row creates through the paper share
    route (S05 IC-05-5); a `real` row is refused, also when the caller passed
    `target_type="paper"`: sharing a live run is not this tool's job. The
    tool never calls a live share route."""
    from ._paper_guard import AGENT_TELEMETRY_HEADERS

    client = ctx.get_client()
    # The share inference read is never an owner visit (S06 §3.5.1, R-61).
    row = client.get(f"/v1/deployments/{seg(target_id)}", headers=AGENT_TELEMETRY_HEADERS)
    venue = row.get("venue") if isinstance(row, dict) else None
    capital_class = venue.get("capital_class") if isinstance(venue, dict) else None
    if capital_class != "practice":
        page = app_url_for("live", target_id, ctx)
        raise KeelError(
            f"{target_id} is a live deployment, not a paper run; this tool shares strategies, "
            "backtests and paper runs only. Nothing was published.",
            error_code="unsupported_target",
            exit_code=2,
            suggestion=f"Share a live run from its page in the Keel web app: {page}",
            input={"target_id": target_id, "target_type": target_type or None},
        )
    # The paper family mirrors the live family's strict configuration body
    # (S05 §3.12.1): every disclosure defaults off; the source switch is the
    # one control this tool carries. Level 1 (3C-9): the expiry rides the create.
    body: dict[str, Any] = {"include_strategy_source": include_source}
    if expires_at:
        body["expires_at"] = expires_at
    return client.post(f"/v1/paper/{seg(target_id)}/share-links", json=body)


#: What each kind-specific argument reads as when the caller leaves it off. The
#: CLI sends a boolean flag the caller did not pass as its default
#: (`_cli_adapter`: `--flag/--no-flag` defaults to False), so a value equal to
#: the argument's default asks for nothing and is never a reason to refuse
#: (RI-281; research_plan's J14.6 rule for `resume`/`retry`). A value that asks
#: for something this kind of share cannot do is still refused.
_UNSET: dict[str, tuple[Any, ...]] = {
    "include_source": (None, False),
    "permission": (None, "", "view"),
    "expires_at": (None, ""),
    "show_author": (None, False),
    "views": (None,),
}


def _given(args: dict, keys: tuple[str, ...]) -> list[str]:
    """The `keys` the caller set to something other than their default."""
    return [k for k in keys if args.get(k) not in _UNSET[k]]


def _share_study(target_id: str, args: dict, ctx: ToolContext) -> OutcomeResult:
    """A study's snapshot share (Research 07 §2.2, 08 §3.6): the views it shows
    and whether the author's name is on it. A study share never serves the
    source, so `include_source`, `permission` and `expires_at` are refused when
    they ask for anything but the default (source hidden, view only, no expiry).

    The listed profile does not share a study here (07 §2.2): its schema omits
    `views` and `show_author`, so the adapter drops them and a share made here
    would publish every view whatever the agent asked. It is refused, and the
    agent opens the study with `keel_app_link`, where the owner picks the views."""
    from . import _toolsets

    if _toolsets.is_listed_profile():
        # SHARE-FLOW (Q-8361): the refusal carries the study's page, so the agent hands the person one link (Share
        # sits beside the study's Done line there) instead of a second tool call; `keel_app_link` returns the same.
        study_link = app_url_for("study", target_id, ctx)
        raise KeelError(
            "On this connector a study is shared from its page in the Keel web app, where you "
            "pick the charts it shows. Nothing was published.",
            error_code="unsupported_target",
            exit_code=2,
            suggestion=(
                f"Give the person the study's page, where Share sits beside its Done line: {study_link} "
                f"(the same link `keel_app_link` returns for target_id='{target_id}')."
            ),
            input={"target_id": target_id, "study_link": study_link},
        )
    given = _given(args, ("include_source", "permission", "expires_at"))
    # Level 1 (T14): with `shares`, a study link takes an expiry. Checked before anything is published.
    expires_at = None
    if "expires_at" in given and shares_on():
        expires_at = parsed_expiry(args.get("expires_at"))
        given = [name for name in given if name != "expires_at"]
    if given:
        raise KeelError(
            f"A study share never shows the study's source: {', '.join(given)} "
            "cannot be set. Nothing was published.",
            error_code="invalid_arguments",
            exit_code=2,
            suggestion="Send `views` and `show_author` only.",
        )
    body: dict[str, Any] = {"show_author": bool(args.get("show_author", False))}
    if args.get("views") is not None:
        # The CLI hands `--views 0 --views 3` over as text; the route takes the
        # indexes as integers, the shape the MCP schema already sends.
        try:
            body["views"] = [int(v) for v in args["views"]]
        except (TypeError, ValueError):
            raise KeelError(
                f"`views` takes view indexes (0, 1, ...); got {list(args['views'])!r}. "
                "Nothing was published.",
                error_code="invalid_arguments",
                exit_code=2,
                suggestion="Pass the indexes of the views to show, e.g. `--views 0 --views 3`.",
            ) from None
    if expires_at:
        body["expires_at"] = expires_at  # level 1 (3C-9): written in the create's own transaction
    result = ctx.get_client().post(f"/v1/research/studies/{seg(target_id)}/shares", json=body)
    share_id = result.get("share_id") or ""
    if not share_id:
        raise KeelError(
            "Share creation succeeded but no share_id was returned.",
            error_code="malformed_response",
            suggestion="Run `keel_connection_check`; check API version compatibility.",
        )
    share_url = result.get("url") or app_url_for("share", share_id, ctx)
    study_id = result.get("study_id", target_id)
    expiry = applied_expiry(result, share_id) if expires_at else None
    receipt = study_share_receipt(result, study_id, share_url)
    if expiry:
        # Above the link, which stays the receipt's last line.
        head, _, last = receipt.rpartition("\n")
        receipt = f"{head}\nThe link stops working at {expiry}.\n{last}"
    return OutcomeResult(
        share_url=share_url,
        extra={
            "share_id": share_id,
            "share_type": "study",
            "study_id": study_id,
            # Present only when an expiry was asked for and applied (level 1); absent, the answer is today's.
            **({"expires_at": expiry} if expiry else {}),
            "version": result.get("version"),
            "views": result.get("views"),
            "show_author": result.get("show_author"),
            # SHARE-FLOW (Q-8361), additive: the card the link unfurls into when it is posted, and one sentence the
            # agent can relay as is (who can open it, that it is frozen, the link).
            "card_url": study_share_card_url(share_url),
            "relay": study_share_relay(share_url),
            # R8W item 1: what the link's `ref` is, when keel-api's link carries one (absent otherwise)
            **({"ref_line": ref_line(share_url)} if ref_line(share_url) else {}),
            # STG-SURFACES #16: the receipt as a person reads it; `keel share create` printed the envelope field by
            # field (`views: [ 0, 1, 2 ]`). The fields stay as they were (`--format json`, structuredContent).
            "view": {"kind": "study", "markdown": receipt},
        },
    )


def served_share_url(result: dict, share_id: str) -> str | None:
    """The share page keel-api served for this link (``url``), when it is one: an http(s) URL whose path is
    ``/share/<share_id>``. F187 (Q-9786): keel-api owns the environment's one share host (Q-9784's
    ``share_page_url``); the SDK can derive only the app's host, which on staging is a tailnet host a recipient
    cannot open, so a local CLI on staging linked a second host. ``None`` when the answer names no such page (an
    older keel-api, or a create route that serves none): the link is built as before."""
    served = result.get("url") if isinstance(result, dict) else None
    if not isinstance(served, str):
        return None
    parts = urlsplit(served)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    if parts.path.rstrip("/") != f"/share/{share_id}" or parts.query or parts.fragment:
        return None
    return served


def study_share_card_url(share_url: str) -> str:
    """The card a study share's link unfurls into: ``<share link>/card/1`` (keel-app's ``share/[id]/card/[revision]``
    route; a study share's revision segment is always 1, 08 §3.6), the link's query (``ref``, ``ch``) dropped."""
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(share_url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") + "/card/1", "", ""))


#: SHARE-FLOW: the public line, the app dialog's words ("Anyone with the link can open it, no login needed.").
STUDY_SHARE_PUBLIC = "Anyone with the link can open it, no login needed."


def study_share_relay(share_url: str) -> str:
    """One sentence an agent can pass on as is: who can open it, that it is the study as run, and the link."""
    return (
        "Anyone with this link can open the snapshot, no login needed; it shows the study as run and doesn't "
        f"change when the study runs again: {share_url}"
    )


def study_share_receipt(result: dict, study_id: str, share_url: str) -> str:
    """A study share's receipt: what the snapshot is of, how many charts it shows, whether it names you, and the
    link (last, as every research answer ends)."""
    views = result.get("views")
    n = len(views) if isinstance(views, list) else None
    version = result.get("version")
    # AUDIT-WORDS M35: the study by its title, never its id
    title = next(
        (
            str(result[k])
            for k in ("study_title", "title")
            if isinstance(result.get(k), str) and result[k]
        ),
        "the study",
    )
    of = f"{title}, version {version}" if isinstance(version, int) else title
    shows = f", showing {n} chart{'' if n == 1 else 's'}" if n is not None else ""
    name = "with your name" if result.get("show_author") else "without your name"
    return (
        f"Shared a snapshot of {of}{shows}, {name}.\n{STUDY_SHARE_PUBLIC}\nShare link: {share_url}"
    )


def _handler(args: dict, ctx: ToolContext) -> OutcomeResult:
    target_id: str = (args.get("target_id") or "").strip()
    if not target_id:
        raise KeelError(
            "Missing required `target_id` (str_xxx or btr_xxx).",
            error_code="missing_target_id",
            exit_code=2,
            suggestion=(
                "Pass a strategy id (str_*) or a backtest id (btr_*) as the first argument."
            ),
        )

    # Resolve target_type — explicit override beats prefix inference.
    target_type: str = (args.get("target_type") or "").strip()
    paper_targets = _paper_targets_enabled()
    if not target_type:
        target_type = _infer_target_type(target_id)
        if not target_type and paper_targets and target_id.startswith("dep_"):
            # A `dep_` id is a live deployment or a paper run; the prefix
            # cannot say which, so the venue block decides (§3.7).
            target_type = "paper"
    if target_type == "study":
        return _share_study(target_id, args, ctx)
    if _given(args, ("views", "show_author")):
        raise KeelError(
            "`views` and `show_author` are for a study share (stu_*); nothing was published.",
            error_code="invalid_arguments",
            exit_code=2,
            suggestion="Omit them for a strategy, backtest or paper run share.",
        )
    allowed = {"strategy", "backtest"} | ({"paper"} if paper_targets else set())
    if target_type not in allowed:
        raise KeelError(
            f"Cannot infer share target from id {target_id!r}.",
            error_code="ambiguous_target",
            exit_code=2,
            suggestion=(
                "Pass `target_type='strategy'` or `target_type='backtest'` "
                "explicitly when the id prefix is non-standard."
            ),
        )

    # The capability is applied EXACTLY as requested (Anthropic directory
    # review, 2026-10-01; Q-2255): `include_source` and `permission` are one
    # control (source shown ⇔ `fork`, hidden ⇔ `view`). Either may be given
    # alone and decides; both may be given if they agree; a disagreeing pair
    # is refused HERE, before anything is published. Neither ⇒ view-only with
    # the source hidden. `include_source` carries no schema default so an
    # omitted value is distinguishable from an explicit `false` over the wire.
    requested = args.get("permission")
    if requested in ("", None):
        requested = None
    elif requested not in {"view", "fork"}:
        raise KeelError(
            f"Invalid permission {requested!r}; expected 'view' or 'fork'.",
            error_code="invalid_permission",
            exit_code=2,
            suggestion="`view` keeps the source hidden; `fork` shows it and lets viewers copy it.",
        )
    raw_include = args.get("include_source")
    if raw_include is not None:
        include_source = bool(raw_include)
    else:
        include_source = requested == "fork"
    permission = permission_for(include_source)
    if requested is not None and requested != permission:
        raise KeelError(
            f"`permission={requested!r}` contradicts `include_source={include_source}`.",
            error_code="invalid_permission",
            exit_code=2,
            suggestion=(
                "`include_source=true` lets viewers see and fork the source (`fork`); "
                "`false` keeps it hidden (`view`). Give one of them, or both matching."
            ),
        )

    expires_at = parsed_expiry(args.get("expires_at"))

    client = ctx.get_client()

    if target_type == "paper":
        if expires_at and not shares_on():
            raise KeelError(
                "`expires_at` is not available for a paper run share; nothing was published.",
                error_code="invalid_expires_at",
                exit_code=2,
                suggestion="Omit `expires_at`; the link can be revoked from the run's page.",
            )
        try:
            result = _share_run(
                target_id, args.get("target_type") or "", include_source, ctx, expires_at
            )
        except KeelError:
            raise
        except Exception as e:  # noqa: BLE001
            raise KeelError(
                f"Failed to create paper run share link for {target_id}: {e}",
                suggestion="Run `keel_connection_check` to diagnose auth issues.",
            )
    elif target_type == "strategy":
        # Exactly the fields the strict route declares (Q-2255): the source
        # switch, the expiry, and the pinned latest backtest so the share
        # card always has metrics. Never `permission` — derived server-side.
        body: dict[str, Any] = {"include_source": include_source}
        if expires_at:
            body["expires_at"] = expires_at
        body["pin_latest_backtest"] = True
        try:
            result = client.post(
                f"/v1/strategies/{seg(target_id)}/share-links", json=body, **_WAIT_FOR_CARD
            )
        except KeelError:
            raise
        except Exception as e:  # noqa: BLE001
            raise KeelError(
                f"Failed to create strategy share link for {target_id}: {e}",
                suggestion=(
                    "Verify the strategy_id and that you own it. "
                    "Run `keel_connection_check` to diagnose auth issues."
                ),
            )
    else:  # backtest
        body = {"include_source": include_source}
        if expires_at:
            body["expires_at"] = expires_at
        try:
            result = client.post(
                f"/v1/backtests/{seg(target_id)}/share-link", json=body, **_WAIT_FOR_CARD
            )
        except KeelError:
            raise
        except Exception as e:  # noqa: BLE001
            raise KeelError(
                f"Failed to create backtest share link for {target_id}: {e}",
                suggestion=(
                    "Verify the backtest_run_id is COMPLETED and in your org. "
                    "Run `keel_connection_check` to diagnose auth issues."
                ),
            )

    share_id = result.get("share_id") or result.get("id") or ""
    if not share_id:
        raise KeelError(
            "Share creation succeeded but no share_id was returned.",
            error_code="malformed_response",
            suggestion="Run `keel_connection_check`; check API version compatibility.",
        )

    if target_type == "paper" and expires_at:
        # Level 1 (3C-9): the paper create took the expiry; the answer below carries the instant keel-api applied.
        result = {**result, "expires_at": applied_expiry(result, share_id)}

    # The creator's referral code comes back on the create response (Q-2076),
    # so the share URL drives credit back to the creator. It used to be read
    # from GET /v1/me, which never carried one, and GET /v1/referrals/code
    # needs referral.read, which a hosted-connector token does not hold. An
    # older keel-api omits the field: the URL then carries no ref, as before.
    ref_code = result.get("referral_code") or ""

    share_url = served_share_url(result, share_id) or app_url_for("share", share_id, ctx)
    if ref_code:
        share_url = f"{share_url}?{urlencode({'ref': ref_code})}"

    extra: dict[str, Any] = {
        "share_id": share_id,
        "share_type": result.get("share_type") or target_type,
        "include_source": bool(result.get("include_source", include_source)),
        "permission": result.get("permission") or permission,
        "expires_at": result.get("expires_at"),
    }
    note = preview_note(result)
    if note:
        extra["preview_note"] = note
    line = snapshot_line(target_type, result, target_id)
    if line:
        extra["snapshot_line"] = line
    referral = ref_line(share_url)
    if referral:
        extra["ref_line"] = referral

    return ShareOutcome(
        run_id=share_id,
        hero_url=share_hero_url(target_type, target_id, ctx),
        share_url=share_url,
        extra=extra,
    )


SHARE_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["target_id"],
    "properties": {
        "target_id": {
            "type": "string",
            "x-cli-positional": True,
            "description": (
                "str_xxx (strategy share) or btr_xxx (backtest share). Type "
                "inferred from prefix unless target_type is set."
            ),
        },
        "target_type": {
            "type": "string",
            "enum": ["strategy", "backtest"],
            "description": ("Explicit override when the id prefix is ambiguous."),
        },
        "include_source": {
            "type": "boolean",
            "description": (
                "Decides whether anyone with the link can see and copy the strategy's "
                "DSL source — on a strategy share and on a backtest share alike. `false` "
                "(the default) still publishes the name, description, backtest metrics, "
                "fork count, live status, market count and risk settings; `true` adds "
                "the source."
            ),
        },
        "permission": {
            "type": "string",
            "enum": ["view", "fork"],
            "description": (
                "`view` (source hidden) or `fork` (source shown and copyable): the same "
                "choice as `include_source`. Either one, or both if the two match; a "
                "disagreeing pair is refused before anything is published. Default: `view`."
            ),
        },
        "expires_at": {
            "type": "string",
            "description": (
                "Optional future ISO-8601 instant, with a timezone, after which the "
                "link stops working. Default: no expiry."
            ),
        },
        # A study (`stu_*`): its snapshot, never its source (Research 08 §3.1).
        "views": {
            "type": "array",
            "items": {"type": "integer", "minimum": 0},
            "description": "For a study (stu_*): the indexes of the charts the snapshot shows. Default: every chart.",
        },
        "show_author": {
            "type": "boolean",
            "description": "For a study (stu_*): show your name on the snapshot. Default: false.",
        },
    },
}


#: The held paper form of the schema (S06 §3.7; §3.11 item 1): `paper` joins
#: the target enum and `dep_` ids are named. Listed gets its twin only with
#: the listed flag on (§3.4.2).
PAPER_SHARE_INPUT_SCHEMA: dict[str, Any] = {
    **SHARE_INPUT_SCHEMA,
    "properties": {
        **SHARE_INPUT_SCHEMA["properties"],
        "target_id": {
            "type": "string",
            "x-cli-positional": True,
            "description": (
                "str_xxx (strategy share), btr_xxx (backtest share) or dep_xxx (a paper "
                "run, simulated). Type inferred from prefix unless target_type is set; "
                "a dep_ id is read first and shared only if it is a paper run."
            ),
        },
        "target_type": {
            "type": "string",
            "enum": ["strategy", "backtest", "paper"],
            "description": "Explicit override when the id prefix is ambiguous.",
        },
    },
}

_DESCRIPTION = (
    "Publishes a strategy or a backtest at a public usekeel.io/share/<id> page "
    "(ids `str_*`, `btr_*`). The page shows the strategy's name, "
    "description, backtest metrics, fork count, live status, market count and "
    "risk settings; `include_source` (or `permission`) decides whether viewers "
    "also see and can copy the DSL source. `expires_at` ends it later. What "
    "recipients copied cannot be taken back. Returns `share_url`, `share_id` "
    "and the applied `include_source`, `permission` and `expires_at`."
)

#: L2-49 (T30): "`expires_at` ends it later" read as if the link could change, and nothing said the page is fixed
#: (W32 Sonnet). With level 1 on, reworded in place at the same length (QD-85): the CLI's and local server's copy,
#: and an edit of the hosted copy for the new definitions.
SNAPSHOT_EDIT = (
    "`expires_at` ends it later. What recipients copied cannot be taken back.",
    "The page is fixed and not editable; `expires_at` ends it; copies remain.",
)
if len(SNAPSHOT_EDIT[0]) != len(SNAPSHOT_EDIT[1]) or _DESCRIPTION.count(SNAPSHOT_EDIT[0]) != 1:
    raise ValueError("L2-49: the share edit must apply once to the description, at the same length")


#: §3.7's touch-up, in a form clean for the listed scan too (§3.4.4): it
#: names no verb the listed rules ban, and `paper run` is not a compound.
_PAPER_SENTENCE = (
    " A paper run (`dep_*`, simulated) is shared the same way: its page is "
    "stamped as simulated. A `dep_*` id that is not a paper run is refused "
    "(`unsupported_target`); share those from their page in the Keel web app."
)

#: The level 1 copy as edits of :data:`_DESCRIPTION`, hosted and local alike. agent-surface-quality (spec 01 §3, lane
#: K1): when a share applies, and the private link it is not.
LEVEL1_EDITS = (
    SNAPSHOT_EDIT,
    (
        "(ids `str_*`, `btr_*`). The page shows",
        "(ids `str_*`, `btr_*`). Use this when the person asks to share or publish one. Not for a private "
        "link into the Keel web app (`keel_app_link`). The page shows",
    ),
)


SHARE_CREATE = register(
    OutcomeTool(
        name="keel_share_create",
        required_action="sharing.create",
        rate_tier="mutation",
        cli_path=("share", "create"),
        toolset="share",
        # grounded-in: share_create.py module docstring (spec §4 + §8 sharing
        # model — the one tool that returns a non-null share_url; it makes
        # content public, a write rather than a destructive update);
        # context-architecture-design
        # (default app URLs are authenticated + private).
        description=_DESCRIPTION,
        # L2-49: level 1 on, the same text with the snapshot sentence (the paper form, as the SDK serves today).
        # The CLI and the local server, level 1 on: the hosted text (ASQ-18; the paper form, as the SDK serves today).
        level1_description=with_edits(_DESCRIPTION, LEVEL1_EDITS) + _PAPER_SENTENCE,
        listed_level1_description=LEVEL1_EDITS,
        input_schema=SHARE_INPUT_SCHEMA,
        # The listed twin keeps `permission` (Anthropic review, 2026-10-01):
        # it is the same control as `include_source`, applied as requested.
        listed_input_schema=listed_schema("keel_share_create", SHARE_INPUT_SCHEMA),
        # The `paper` target (S06 §3.7): held with the paper SDK on the full
        # profile (§3.11 item 1), and on listed also behind the listed flag.
        paper_description=_DESCRIPTION + _PAPER_SENTENCE,
        paper_input_schema=PAPER_SHARE_INPUT_SCHEMA,
        listed_paper_description=_DESCRIPTION + _PAPER_SENTENCE,
        listed_paper_input_schema=listed_schema("keel_share_create", PAPER_SHARE_INPUT_SCHEMA),
        annotations={
            "title": "Create Public Share Link",
            "readOnlyHint": False,
            # Irreversible (2026-10-01, Q-2080; reverses Q-1506): the link
            # discloses the shared data publicly, and revoking it later does
            # not retract what a recipient already opened or copied. OpenAI's
            # rule holds destructiveHint to irreversible OUTCOMES, not only
            # to deletes — a host prompting on every share is the price.
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": True,
        },
        handler=_handler,
        confirm_in_cli=True,
    )
)
