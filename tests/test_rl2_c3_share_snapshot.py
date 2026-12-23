"""Lane C3 of round L2: L2-49 (T30), the share description says its page is fixed and its link cannot be edited.

W32 Sonnet could not tell whether a shared page is frozen or live, and "`expires_at` ends it later" read as if the
link could change. A strategy share pins the head's commit and its latest run when made (keel-api
``routers/sharing.py``). With level 1 on the description is reworded in place at the same length (hosted: the new
definitions only; QD-85). Off: today's text. The answer's own line is left out: a strategy share reads no level 1
switch today, and ``tests/test_s2_shares_screens_level1.py`` holds that (handoff RL2-C3, Left out).
"""

from __future__ import annotations

import re
from contextlib import nullcontext

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets


_bootstrap()
ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
NEW = _toolsets.Level1State(
    on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES), hosted_definitions="new"
)


def _listed_description(state) -> str:
    from tests._listed_head_fixtures import listed_surface_snapshot

    env = {"KEEL_LISTED_SCREENS_HOSTS": "all", "KEEL_LISTED_PAPER_HOSTS": "all"}
    with _toolsets.level1_context(state) if state else nullcontext():
        snapshot = listed_surface_snapshot(env, research=True)
    return next(t["description"] for t in snapshot["tools"] if t["name"] == "keel_share_create")


def test_the_listed_description_is_reworded_at_the_same_length():
    reviewed, new = _listed_description(None), _listed_description(NEW)
    assert "`expires_at` ends it later" in reviewed  # non-vacuous: today's wording is served
    assert "fixed and not editable" in new and "fixed and not editable" not in reviewed
    # Agent-surface-quality (lane K1 under lane R's ruled budget): the new text also says when the tool applies, so
    # it is held to the per-description ceiling, not the reviewed length.
    from tests.test_listed_screens import DESCRIPTION_MAX_CHARS

    assert len(reviewed) < len(new) <= DESCRIPTION_MAX_CHARS
    names = re.compile(r"`([^`]+)`")
    assert set(names.findall(reviewed)) <= set(names.findall(new))


def test_the_local_copy_with_level1_on_and_off():
    from keel.tools.outcomes._cli_adapter import _cli_description

    tool = OUTCOMES["keel_share_create"]
    with _toolsets.level1_context(ON):
        on = _cli_description(tool)
    off = _cli_description(tool)
    assert "fixed and not editable" in on and "fixed and not editable" not in off
    # The local copy reads the hosted text since lane K1 (ASQ-18), longer than today's off text by its "Use this
    # when" sentence; both stay inside the per-description ceiling.
    from tests.test_listed_screens import DESCRIPTION_MAX_CHARS

    assert len(off) < len(on) <= DESCRIPTION_MAX_CHARS
