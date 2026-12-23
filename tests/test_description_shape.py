"""The description shape rule (agent-surface-cleanup spec 01 §2.5, §4 #1).

A description — `description` and, where one exists, `listed_description`
— states what the tool does and which neighbour it is picked over, what it
returns, the parameter facts the schema cannot carry, and at most one
paragraph of domain facts with no structural carrier. R-4: the base is the
base on EVERY profile, so the rule reads both fields of every listed tool;
a `listed_description` differs only by a surface fact (the hosted server
is file-free), never by register.

Forbidden classes (the table and its verdict function are
`assemble.DESCRIPTION_CLASSES` / `assemble.description_shape_violations`,
each class proved against its own positive and negative control in
`libs/pipeline_engine/reference/system/assemble_test.py`): rendering
cadence, method beyond one `skill:` pointer, reply style, off-surface
mechanisms on the listed profile, duplicate routing, and the imperative /
directive register.

Sizes: 2,048 BYTES per description is the host cut (HARD); the listed
TOTAL ≤ 13,000 characters (19,000 since 2026-12-21, ASQ-10: test_listed_screens.LISTED_BASE_CEILING) is the project
ceiling the founder ratified on
2026-09-23 (GOAL "Done when") and is asserted with that citation; the
1,200-character per-description aim stays reported only (decision #38).

Out of scope, stated rather than silently skipped: the listed INPUT
SCHEMAS' off-surface parameters (`source_file`, `auto_push`,
`push_message`) leave through `listed_input_schema` (R-8), which is the SDK
results lane's change, not this guard's subject; and full-profile-only
tools (live write, workspace, auth) are not in the listed catalog.
"""

from __future__ import annotations

import asyncio
import os

import pytest
from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._toolsets import LISTED_PROFILE_TOOLS

from pipeline_engine.reference.system import assemble
from tests.test_listed_screens import LISTED_BASE_CEILING


_bootstrap()


@pytest.fixture(scope="module")
def listed_descriptions() -> dict[str, str]:
    """Every listed tool's EFFECTIVE listed description, off a real server."""
    from keel.mcp.server import create_server

    saved = {
        k: os.environ.get(k)
        for k in ("KEEL_SERVER_PROFILE", "KEEL_EXECUTION_MODE", "KEEL_TOOLSETS")
    }
    os.environ["KEEL_SERVER_PROFILE"] = "listed"
    os.environ["KEEL_EXECUTION_MODE"] = "hosted"
    os.environ.pop("KEEL_TOOLSETS", None)
    try:
        tools = asyncio.run(create_server().list_tools())
        return {t.name: t.description or "" for t in tools}
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _full_descriptions() -> dict[str, str]:
    """The shared `description` of every listed tool — the text the full
    profiles (Claude Code, Codex, the CLI's --help) read."""
    return {f"{name} (full)": OUTCOMES[name].description for name in LISTED_PROFILE_TOOLS}


def shape_violations(listed_descriptions: dict[str, str]) -> tuple[list[str], int]:
    """The shape rule over the HOSTED descriptions: what this module asserts."""
    return assemble.description_shape_violations(listed_descriptions, listed=True)


def test_no_description_matches_a_forbidden_class(listed_descriptions, capsys):
    """# SEED (run 2026-09-23, lane L6a): append "The result renders as a
    one-line receipt." to `keel_backtest_watch`'s description in
    `keel/tools/outcomes/backtest_watch.py` — this reds naming
    keel_backtest_watch (on the listed profile, where the shared text is the
    hosted one). Revert by reversing that edit.

    The rule reads the HOSTED descriptions only. Until 2026-12-21 it also read
    every listed tool's shared `description` as the full profiles publish it
    (the CLI's --help, a local server); agent-surface-quality spec 01 §4 R
    item 3 lifted the hosted-copy bans from CLI text, so that arm left
    (``test_cli_and_local_text_carry_no_hosted_copy_ban`` below is its
    replacement). A tool with no listed override publishes its shared text on
    the hosted list too, so that text is still read here."""
    listed, listed_sentences = shape_violations(listed_descriptions)
    assert not listed, "descriptions outside the shape rule:\n" + "\n".join(listed)
    # Non-vacuity, on quantities the seed cannot move: every listed tool was
    # read, and the scan split them into real sentences.
    assert set(listed_descriptions) == set(LISTED_PROFILE_TOOLS)
    assert len(listed_descriptions) >= 29
    assert listed_sentences >= 100


def test_cli_and_local_text_carry_no_hosted_copy_ban(listed_descriptions, monkeypatch):
    """agent-surface-quality spec 01 §4 R item 3 (2026-12-21): the CLI's --help and a local server's descriptions are
    read by an agent the person installed, not by a directory, so the hosted shape rule does not read them.

    Proof: a tool whose hosted copy is its own (`listed_description`) gets a CLI-only description in the imperative
    register, which the retired full arm would have refused; the rule this module asserts still passes, and the same
    sentence on the hosted list still reds (the kept rule)."""
    import dataclasses

    routed = "Do NOT use to fork — call `keel_strategy_fork`."
    overridden = sorted(
        n
        for n in LISTED_PROFILE_TOOLS
        if OUTCOMES[n].listed_description is not None and OUTCOMES[n].level1 is None
    )
    assert overridden, "non-vacuity: some listed tools publish a hosted text of their own"
    name = overridden[0]
    tool = OUTCOMES[name]
    monkeypatch.setitem(
        OUTCOMES, name, dataclasses.replace(tool, description=tool.description + " " + routed)
    )
    # The retired arm's verdict on the CLI text (red), and the verdict this module asserts (green).
    assert assemble.description_shape_violations(
        {f"{name} (full)": OUTCOMES[name].description}, listed=False
    )[0]
    assert shape_violations(listed_descriptions)[0] == []
    # The kept rule: the same sentence on the hosted list reds.
    seeded = {**listed_descriptions, name: listed_descriptions[name] + " " + routed}
    assert shape_violations(seeded)[0]


def test_the_listed_total_fits_the_project_ceiling(listed_descriptions, capsys):
    """# SEED: pad `keel_help`'s description with 600 characters — the
    listed total passes LISTED_BASE_CEILING and this reds. Revert by reversing it."""
    report = assemble.description_size_report(listed_descriptions)
    total = report["total_chars"]
    for name, size in sorted(report["sizes"].items()):
        print(f"AIM  listed[{name}]: {size['chars']} chars")
    print(f"AIM  listed total: {total} chars across {report['count']} tools")
    assert total <= LISTED_BASE_CEILING, (
        f"the listed descriptions total {total} chars (> "
        f"{LISTED_BASE_CEILING}, the ceiling ratified 2026-09-23 and raised 2026-12-21, ASQ-10)"
    )
    # Q-10195 (05fd57f90c): the one failure list is the host's cut, `over_host_cut`.
    assert not report["over_host_cut"], report["over_host_cut"]
    short = {
        n: v["chars"]
        for n, v in report["sizes"].items()
        if v["chars"] < assemble.MIN_DESCRIPTION_CHARS
    }
    assert not short, f"descriptions too short to describe the tool: {short}"
    # Non-vacuity: every listed tool was measured.
    assert report["count"] == len(LISTED_PROFILE_TOOLS)
    assert "AIM  listed total" in capsys.readouterr().out


def test_a_listed_override_differs_only_by_a_surface_fact():
    """R-4: register is never a reason for an override. Where a listed
    override exists, the shared text is the SAME text plus the full-profile
    facts — so every sentence of the override is also in the shared text,
    except ones that name the listed connector's own surface."""
    checked = 0
    for name in sorted(LISTED_PROFILE_TOOLS):
        tool = OUTCOMES[name]
        if not tool.listed_description:
            continue
        checked += 1
        first_listed = assemble._sentences(tool.listed_description)[0]
        first_full = assemble._sentences(tool.description)[0]
        # The first line is where the host picks the tool: one per tool.
        if name not in {"keel_connection_check", "keel_live_monitor"}:
            assert first_listed == first_full, name
    # Non-vacuity: overrides exist to compare.
    assert checked >= 5
