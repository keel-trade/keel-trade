"""Ownership projection helpers for the CLI and MCP surfaces.

Spec 02 §4.1.1 promises agents the first-session ownership projection —
"what does this strategy still need before it can go live". Spec 20 put the
READ routes on keel-api (they had only ever existed on chat-api, which no SDK
surface can reach), so this module now fetches a real projection instead of
reporting the feature unserved.

Two rules govern everything here:

* **One request, and it answers the never-touched-strategy case.**
  ``GET /v1/strategy-work?strategy_id=…`` is strategy-scoped and returns a
  full computed projection with ``session_id: null`` for a strategy nobody
  has opened in chat. The old two-hop (list sessions → read the newest
  session's ownership) returned nothing at all for that strategy, which is
  the most common state an external agent meets.
* **Never fabricate.** When the projection cannot be read, the surfaces say
  so and say WHY. There is no hardcoded "not_started" evidence list — an
  evidence claim this process did not read is a lie to the calling agent
  (Q-0500).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from keel.errors import KeelError, NotFoundError

from ._base import ToolContext
from .open_in_app import app_url_for


logger = logging.getLogger(__name__)

# Q-0533 / spec 20 §7: keel-api serves the projection reads, so the fetch is
# armed. This flag is the ORDERING INTERLOCK between two independent release
# trains — keel-api's and the SDK's. It may only be True in an SDK release cut
# AFTER a keel-api release carrying
# services/keel-api/src/routers/ownership.py is verified in prod; flipping it
# first re-creates Q-0500 (a guaranteed 404 on every strategy read). It is
# also the kill switch if the routes ever have to be withdrawn.
PROJECTION_ROUTES_SERVED = True

# The strategy-scoped projection route (spec 20 §2.1). Session-scoped reads
# exist too (`/v1/strategy-work-sessions/{id}/ownership`) but require knowing
# a session id, and answer nothing when there is no session.
PROJECTION_PATH = "/v1/strategy-work"

UNAVAILABLE_STRATEGY_NOT_VISIBLE = "strategy_not_visible"
UNAVAILABLE_READ_FAILED = "projection_read_failed"
UNAVAILABLE_NOT_SERVED = "projection_not_served"

#: Level 1 (Q-9640, lane R3-C): ``include=evidence`` on the projection read adds ``evidence`` (the backtests,
#: studies and running books of the strategy made on any surface) and the echo ``included``. Asked only while the
#: caller's service lists this capability.
EVIDENCE_CAPABILITY = "readiness_evidence"
EVIDENCE_INCLUDE = "evidence"


@dataclass(frozen=True)
class ProjectionFetch:
    """A projection, or the reason there isn't one.

    Surfaces that must ANSWER about ownership (``keel_strategy_readiness``, the
    ``keel://ownership`` resource) need the reason. Surfaces that merely
    decorate an envelope do not, and use :func:`fetch_ownership_projection`.
    """

    projection: dict[str, Any] | None = None
    unavailable_code: str | None = None
    unavailable_reason: str | None = None

    def __post_init__(self) -> None:
        """Exactly one of "here is the projection" / "here is why not".

        Every failure arm of :func:`fetch_projection` sets BOTH a code and a
        reason; the success arm sets neither. This invariant is what stops a
        future arm from returning a bare ``ProjectionFetch()`` — which would
        render as ``projection_available: false`` with a null reason, the
        least useful answer a surface can give.
        """
        has_projection = self.projection is not None
        has_reason = self.unavailable_code is not None
        if has_projection == has_reason:
            raise ValueError(
                "ProjectionFetch carries either a projection or an "
                f"unavailable_code, never both and never neither (got "
                f"projection={has_projection}, code={self.unavailable_code!r})"
            )
        if has_reason and not self.unavailable_reason:
            raise ValueError(
                f"unavailable_code {self.unavailable_code!r} needs a "
                "human-readable unavailable_reason — a code alone tells the "
                "calling agent nothing it can act on"
            )


def fetch_projection(
    ctx: ToolContext, strategy_id: str, *, include_evidence: bool = False
) -> ProjectionFetch:
    """Read one strategy's ownership projection, or say why it could not be.

    Best-effort by spec (an ownership hint must never break a strategy read),
    but never silent: every failure is logged with its error.
    ``include_evidence`` (level 1, :data:`EVIDENCE_CAPABILITY`) adds
    ``include=evidence`` to the one request; unset, the request is today's.
    """
    if not PROJECTION_ROUTES_SERVED:
        return ProjectionFetch(
            unavailable_code=UNAVAILABLE_NOT_SERVED,
            unavailable_reason=(
                "The first-session ownership projection is not served on this "
                "API surface yet — view ownership status on the strategy page: "
                + app_url_for("strategy", strategy_id, ctx)
            ),
        )
    try:
        params = {"include": EVIDENCE_INCLUDE} if include_evidence else {}
        projection = ctx.get_client().get(PROJECTION_PATH, strategy_id=strategy_id, **params)
    except NotFoundError as exc:
        # keel-api answers 404 only for a strategy this credential cannot
        # name — a strategy with no ownership work at all is a 200 carrying a
        # not-started projection (spec 20 §2.4 N1 vs N7).
        logger.debug("no ownership projection for %s: %s", strategy_id, exc)
        return ProjectionFetch(
            unavailable_code=UNAVAILABLE_STRATEGY_NOT_VISIBLE,
            unavailable_reason=(
                f"No strategy {strategy_id} is visible to this credential — "
                "check the id, or that the token is scoped to the right org. "
                f"Your strategies: {ctx.app_url}/strategies"
            ),
        )
    except KeelError as exc:
        logger.warning("ownership projection fetch failed for %s: %s", strategy_id, exc)
        return ProjectionFetch(
            unavailable_code=UNAVAILABLE_READ_FAILED,
            unavailable_reason=(
                f"The ownership projection could not be read for {strategy_id}: "
                f"{exc}. View it on the strategy page: " + app_url_for("strategy", strategy_id, ctx)
            ),
        )
    except Exception as exc:  # noqa: BLE001 — a hint must never break a read
        logger.warning("ownership projection fetch failed for %s", strategy_id, exc_info=True)
        return ProjectionFetch(
            unavailable_code=UNAVAILABLE_READ_FAILED,
            unavailable_reason=(
                f"The ownership projection could not be read for {strategy_id}: "
                f"{exc}. View it on the strategy page: " + app_url_for("strategy", strategy_id, ctx)
            ),
        )

    if not isinstance(projection, dict):
        logger.warning(
            "ownership projection for %s was %s, not an object",
            strategy_id,
            type(projection).__name__,
        )
        return ProjectionFetch(
            unavailable_code=UNAVAILABLE_READ_FAILED,
            unavailable_reason=(
                f"The ownership projection for {strategy_id} came back in an "
                "unexpected shape. View it on the strategy page: "
                + app_url_for("strategy", strategy_id, ctx)
            ),
        )
    projection.setdefault("resource_uri", f"keel://ownership/strategy/{strategy_id}")
    return ProjectionFetch(projection=projection)


def fetch_ownership_projection(ctx: ToolContext, strategy_id: str) -> dict[str, Any] | None:
    """The projection for envelope hints, or ``None``.

    A thin read of :func:`fetch_projection` — an envelope must not grow a
    "why not" key on the happy path of a strategy read, so hint surfaces
    simply add no fields when there is nothing to add.
    """
    return fetch_projection(ctx, strategy_id).projection


def ownership_envelope_fields(
    projection: dict[str, Any] | None, *, before_live: Any = None
) -> dict[str, Any]:
    """Return Spec 02 readiness hint fields for an outcome envelope.

    ``before_live``: keel-api's ``evidence.before_live`` (each before-live item in words, L2-05), when the caller
    read it; ``readiness_line`` then names each item by its words (F46, open list L1-54).

    The LISTED profile carries no `live_readiness_blockers` (Q-2080,
    2026-10-01): that column is the live-trading half of the projection, and
    the listed surface is research and backtests only — a field named for
    going live on a connector that cannot read as a promise the tool makes.
    """
    if not projection:
        return {}
    from ._toolsets import is_listed_profile

    fields = {
        "ownership_resource_uri": projection.get("resource_uri"),
        "ownership_status": projection.get("overall_status"),
        "next_recommended_action": projection.get("next_recommended_action"),
        "missing_evidence": projection.get("missing_evidence") or [],
    }
    if not is_listed_profile():
        fields["live_readiness_blockers"] = projection.get("live_readiness_blockers") or []
        line = readiness_line(projection, before_live)
        if line is not None:
            fields["readiness_line"] = line
    return fields


def run_readiness_fields(ctx: ToolContext, strategy_id: str) -> dict[str, Any]:
    """3C-27: a run's readiness hint fields, and, when the readiness read fails, why they are absent.

    Read once, as :func:`fetch_ownership_projection` does. A served projection gives
    :func:`ownership_envelope_fields`, unchanged. When there is none, the run answered without the readiness fields
    and said nothing (W12: a read that failed after a variation run read as no next step); the answer now carries
    :func:`projection_unavailable_fields` with a reason that says the run is not affected and names the read to try
    again. For every account (QD-86): the keys are the ownership set's own, never an empty readiness field. The run,
    the watch (F44, open list L1-30) and any answer about a run still going read it: the reason says the run is not
    affected, never that it is complete (a run answered before it finishes is not)."""
    fetch = fetch_projection(ctx, strategy_id)
    if fetch.projection is not None:
        return ownership_envelope_fields(fetch.projection)
    from ._surface_hints import tool_ref
    from ._toolsets import is_listed_profile

    named = "next_recommended_action and missing_evidence"
    if not is_listed_profile():
        named = "next_recommended_action, missing_evidence and live_readiness_blockers"
    fields = projection_unavailable_fields(fetch)
    fields["unavailable_reason"] = (
        f"The readiness read failed, so {named} are not filled. The run itself is not affected. Read them again with "
        f"{tool_ref('keel_strategy_readiness')} for {strategy_id}. ({fetch.unavailable_reason})"
    )
    return fields


def readiness_line(projection: Any, before_live: Any = None) -> str | None:
    """3C-28 (level 1): what the two readiness counts count, in one sentence, so 3 blockers and "0 of 5" are not
    read as two counts of one thing (W16).

    F46 (open list L1-54; Q-10233): with keel-api's ``evidence.before_live`` (L2-05) the line names each item by its
    name, never its key (``controls_set``), and says each item not done in the service's words: its state (not done,
    or done on an earlier version) and what ticks it. Without it, the keys as before.

    ``live_readiness_blockers`` (``ownership_projection``) holds the evidence items of the before-live list that are
    not done; ``journey_projection.before_live.progress`` counts every before-live item done. ``None`` when level 1
    is off or the projection carries no before-live list, so off the answer is today's."""
    from ._toolsets import level1_on

    if not isinstance(projection, dict) or not level1_on():
        return None
    journey = projection.get("journey_projection")
    before = journey.get("before_live") if isinstance(journey, dict) else None
    items = before.get("items") if isinstance(before, dict) else None
    if not isinstance(items, list) or not items:
        return None
    keys = [i.get("key") for i in items if isinstance(i, dict) and isinstance(i.get("key"), str)]
    done = [i.get("key") for i in items if isinstance(i, dict) and i.get("done") is True]
    blockers = [
        b.split(":", 1)[-1]
        for b in projection.get("live_readiness_blockers") or []
        if isinstance(b, str)
    ]
    others = [k for k in keys if k not in done and k not in blockers]
    worded = before_live.get("items") if isinstance(before_live, dict) else None
    worded = (
        [i for i in worded if isinstance(i, dict) and isinstance(i.get("key"), str)]
        if worded
        else []
    )
    names = {
        i["key"]: str(i["name"]) for i in worded if isinstance(i.get("name"), str) and i["name"]
    }
    line = (
        f"{len(done)} of {len(keys)} before-live items are done. live_readiness_blockers names "
        f"{len(blockers)} of the {len(keys)}: the evidence items not yet done"
    )
    if others:
        line += (
            f"; the other {len(others)} not done are {', '.join(names.get(k, k) for k in others)}"
        )
    line += "."
    said = [
        str(i["words"]).strip()
        for i in worded
        if i.get("state") != "done" and isinstance(i.get("words"), str) and i["words"].strip()
    ]
    if said:
        line += " " + " ".join(said)
    return line


#: What the model reads beside ``evidence``: the two lists answer different questions.
EVIDENCE_NOTE = (
    "missing_evidence reads the Keel app's chat only; evidence reads the backtests, studies and books of this "
    "strategy made on any surface."
)


def readiness_evidence_fields(projection: dict[str, Any]) -> dict[str, Any]:
    """``evidence``, ``included`` and :data:`EVIDENCE_NOTE` for a projection read with ``include=evidence``,
    taken out of ``projection`` (so the full profile's ``projection`` stays today's shape). Empty, with a warning
    logged, when the service did not echo ``included == ["evidence"]``: an answer that did not apply the include is
    never read as if it had."""
    included = projection.pop("included", None)
    evidence = projection.pop("evidence", None)
    if included != [EVIDENCE_INCLUDE] or not isinstance(evidence, dict):
        logger.warning(
            "strategy-work read asked include=evidence and got included=%r (evidence %s)",
            included,
            type(evidence).__name__,
        )
        return {}
    return {"evidence": evidence, "included": included, "evidence_note": EVIDENCE_NOTE}


def projection_unavailable_fields(fetch: ProjectionFetch) -> dict[str, Any]:
    """Honest body for a surface that must answer without a projection.

    Says it is unavailable and why — and carries NO evidence fields. A
    ``missing_evidence`` list this process did not read is a fabrication
    (Q-0500), and the fact that one shape of absence ("not started") would
    often be right does not make asserting it honest.
    """
    return {
        "projection_available": False,
        "unavailable_code": fetch.unavailable_code,
        "unavailable_reason": fetch.unavailable_reason,
    }


__all__ = [
    "EVIDENCE_CAPABILITY",
    "EVIDENCE_INCLUDE",
    "EVIDENCE_NOTE",
    "PROJECTION_PATH",
    "PROJECTION_ROUTES_SERVED",
    "UNAVAILABLE_NOT_SERVED",
    "UNAVAILABLE_READ_FAILED",
    "UNAVAILABLE_STRATEGY_NOT_VISIBLE",
    "ProjectionFetch",
    "fetch_ownership_projection",
    "fetch_projection",
    "ownership_envelope_fields",
    "projection_unavailable_fields",
    "readiness_evidence_fields",
    "readiness_line",
    "run_readiness_fields",
]
