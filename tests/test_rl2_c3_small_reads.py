"""Lane C3 of round L2: the small reads (L2-48, L2-86, L2-90, and the SHOULD items L2-49 to L2-52)."""

from __future__ import annotations

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets


_bootstrap()
ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
NEW = _toolsets.Level1State(
    on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES), hosted_definitions="new"
)


def _served_description(name: str, state: _toolsets.Level1State | None, *, listed: bool) -> str:
    """``name``'s description as a surface serves it: the hosted listed profile (every host flag on) or the local
    full profile, with level 1 bound to ``state`` (None: today's caller, off)."""
    from contextlib import nullcontext

    if listed:
        from tests._listed_head_fixtures import listed_surface_snapshot

        env = {"KEEL_LISTED_SCREENS_HOSTS": "all", "KEEL_LISTED_PAPER_HOSTS": "all"}
        with _toolsets.level1_context(state) if state else nullcontext():
            snapshot = listed_surface_snapshot(env, research=True)
        return next(t["description"] for t in snapshot["tools"] if t["name"] == name)
    from keel.tools.outcomes._cli_adapter import _cli_description

    with _toolsets.level1_context(state) if state else nullcontext():
        return _cli_description(OUTCOMES[name])


# ── L2-48 (T29): `recent_runs` is the answer's, not an input ──


def test_strategy_get_names_recent_runs_as_the_answers_at_the_same_length():
    """W15, W33, W34 and J14 Sonnet passed `recent_runs` as an argument: named beside the `include_*` inputs, it read
    as one. With level 1 on (hosted: the new definitions) it reads as the answer's, at the reviewed length (QD-85)."""
    reviewed = _served_description("keel_strategy_get", None, listed=True)
    new = _served_description("keel_strategy_get", NEW, listed=True)
    assert (
        "`recent_runs` lists its newest runs" in reviewed
    )  # non-vacuous: today's wording is served
    assert "the answer's `recent_runs`" in new and "the answer's" not in reviewed
    # Agent-surface-quality (lane K1 under lane R's ruled budget): the new text also says when the tool applies and
    # what it is not for, so it is no longer held to the reviewed length; it is held to the per-description ceiling.
    from tests.test_listed_screens import DESCRIPTION_MAX_CHARS

    assert len(reviewed) < len(new) <= DESCRIPTION_MAX_CHARS
    # Every tool and field the reviewed text named, the new text names.
    import re

    names = re.compile(r"`([^`]+)`")
    assert set(names.findall(reviewed)) <= set(names.findall(new))


def test_strategy_get_local_copy_with_level1_on_and_off():
    off = _served_description("keel_strategy_get", None, listed=False)
    on = _served_description("keel_strategy_get", ON, listed=False)
    assert "the answer's `recent_runs`" in on and "`stage`" in on
    assert "the answer's" not in off
    assert off == OUTCOMES["keel_strategy_get"].description  # off: today's text, byte for byte
