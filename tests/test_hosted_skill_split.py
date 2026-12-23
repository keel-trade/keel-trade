"""The skills the hosted connector serves every caller, as the public skills index and its count state them
(agent-surface-quality D6; usage review report E §1.4).

``usekeel.io/.well-known/skills/index.json`` said the hosted endpoint serves seven skills and excludes
``screen-creation`` and ``deploy-and-monitor``; prod serves all nine. The block subtracted both withheld sets
whatever prod served. ``build_skills_manifest.hosted_skill_split`` now reads what prod serves: level 1 for every org
(keel-api's registry defaults, QD-117) admits ``deploy-and-monitor``'s level 1 text, and prod's values serve screens
to every host. The index's ``hosted`` block and ``compute_numbers()['skills_hosted']`` both read it.

SEED (run 2026-12-21, reversed by reversing the exact edit): drop the ``LISTED_LEVEL1_ADMITTED_SKILLS`` subtraction
-> the prod arm and the count arm red (eight served, deploy-and-monitor excluded); both controls stay green.
"""

from __future__ import annotations

import importlib.util

import pytest
from keel.mcp.server import LISTED_LEVEL1_ADMITTED_SKILLS, LISTED_SCREEN_SKILLS
from keel.skills import BUNDLED_SKILLS

from tests.test_skills_manifest import SDK_ROOT, monorepo_only


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_skills_manifest", SDK_ROOT / "scripts" / "build_skills_manifest.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@monorepo_only
def test_prod_serves_every_bundled_skill_to_every_caller() -> None:
    builder = _builder()
    assert (
        builder.level1_every_org() and builder.prod_screens_every_host()
    )  # the facts the split reads
    served, excluded = builder.hosted_skill_split()
    assert served == list(BUNDLED_SKILLS) and excluded == []
    assert len(served) == 9  # non-vacuity: the count the index and the pages print


@monorepo_only
def test_control_level1_off_withholds_the_level1_admitted_skill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    builder = _builder()
    monkeypatch.setattr(builder, "level1_every_org", lambda: False)
    served, excluded = builder.hosted_skill_split()
    assert set(excluded) == set(LISTED_LEVEL1_ADMITTED_SKILLS) and excluded
    assert sorted(served + excluded) == sorted(BUNDLED_SKILLS)


@monorepo_only
def test_control_screens_off_withholds_the_screen_skills(monkeypatch: pytest.MonkeyPatch) -> None:
    builder = _builder()
    monkeypatch.setattr(builder, "prod_screens_every_host", lambda: False)
    served, excluded = builder.hosted_skill_split()
    assert set(LISTED_SCREEN_SKILLS) <= set(excluded) and LISTED_SCREEN_SKILLS
    assert not set(served) & set(LISTED_SCREEN_SKILLS)


@monorepo_only
def test_the_published_skill_count_reads_the_split() -> None:
    import sys

    sys.path.insert(0, str(SDK_ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location(
        "check_surface_routing", SDK_ROOT / "scripts" / "check_surface_routing.py"
    )
    routing = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(routing)
    served, _excluded = _builder().hosted_skill_split()
    assert routing.compute_numbers()["skills_hosted"] == len(served) == 9
