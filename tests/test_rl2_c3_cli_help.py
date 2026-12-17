"""Lane C3 of round L2: the CLI's help (L2-46, L2-47, L2-77, L2-80). CLI help has no account, so these reach every
account (plan section 8), except L2-77's compose epilog, which is level 1 on only."""

from __future__ import annotations

import click
from click.testing import CliRunner
from keel.tools.outcomes import OUTCOMES, _bootstrap


_bootstrap()


def _root() -> click.Group:
    from keel.tools.outcomes._cli_adapter import register_all

    root = click.Group("keel", help="Keel.")
    register_all(root, OUTCOMES)
    return root


def _help(*argv: str, root: click.Group | None = None) -> str:
    out = CliRunner().invoke(root or _root(), [*argv, "--help"])
    assert out.exit_code == 0, out.output
    return out.output


# ── L2-46 (T18, A-2): the live group's usual call names every holdings view ──


def test_the_live_and_paper_help_name_the_weights_and_trades_views():
    """W36 Opus read `keel live --help`, took `--view positions` as the read and rebuilt holdings from a backtest."""
    for group in ("live", "paper"):
        text = _help(group)
        assert "keel live monitor dep_… --view positions|weights|trades" in text, group
    # Every view the line names is one the command takes.
    views = set(OUTCOMES["keel_live_monitor"].input_schema["properties"]["view"]["enum"])
    assert {"positions", "weights", "trades"} <= views


# ── L2-47 (T28): the CLI's root help says a ranking now is a screen and a question about what you have a study ──


def _flat(text: str) -> str:
    return " ".join(text.split())


def _source_line(section_id: str) -> str:
    from keel.tools.outcomes._research_commands import cli_text

    from pipeline_engine.reference.system import assemble

    return _flat(cli_text(assemble.section(section_id).terse))


def test_the_root_help_carries_the_screens_and_research_lines_from_their_one_source():
    top = _flat(_help())
    screens, research = _source_line("screens"), _source_line("research")
    assert (
        "keel screener run in place of keel backtest run" in screens
    )  # non-vacuous: the CLI's words
    assert "is a study: keel research plan" in research
    assert screens in top and research in top
    assert "keel_screener_run" not in top and "keel_research_plan" not in top


def test_research_not_served_leaves_its_line_out(monkeypatch):
    from keel.tools.outcomes import _research_local

    monkeypatch.setattr(_research_local, "local_research_served", lambda: False)
    top = _flat(_help())
    assert _source_line("screens") in top
    assert _source_line("research") not in top and "RESEARCH —" not in top


def test_screens_not_served_leaves_its_line_out(monkeypatch):
    from keel.tools.outcomes import _toolsets

    monkeypatch.setattr(_toolsets, "screens_served", lambda: False)
    top = _flat(_help())
    assert "SCREENS —" not in top
    assert _source_line("research") in top


# ── L2-77 (K7): `keel strategy compose --help` carries the skeleton and the topics that teach the language ──


def _level1(on: bool):
    from keel.tools.outcomes import _toolsets

    state = (
        _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))
        if on
        else _toolsets.LEVEL1_OFF
    )
    return _toolsets.level1_context(state)


def _topic_served(stem: str) -> bool:
    from importlib import resources

    return any(
        resources.files("keel.data").joinpath(d).joinpath(f"{stem}.md").is_file()
        for d in ("knowledge", "reference", "patterns")
    )


def test_compose_help_carries_the_skeleton_and_the_topics_with_level1_on():
    """W12 Opus read compose's help 7 and 10 times: Click cut the description at its first sentence, and the help
    said "as in the example above" with no example. The skeleton is the description's own text, not a copy."""
    from keel.tools.outcomes.strategy_compose import _DESCRIPTION_BASE

    with _level1(True):
        text = _help("strategy", "compose")
    skeleton = _DESCRIPTION_BASE[_DESCRIPTION_BASE.index("Declarations, then one Pipeline:") :]
    skeleton = skeleton[: skeleton.index("], name='my_strategy')") + len("], name='my_strategy')")]
    assert skeleton.count("\n") >= 7  # non-vacuous: the whole block, eight lines
    # Click indents an epilog by two spaces; the block's own indentation is kept beneath that.
    shown = "\n".join(line[2:] if line.startswith("  ") else line for line in text.splitlines())
    assert skeleton in shown and "Globals(" in text
    named = [
        t for t in ("dsl_syntax", "strategy_patterns", "composition_patterns", "screen_recipes")
    ]
    for topic in named:
        assert (f"keel help {topic}" in text) == _topic_served(topic), topic
    assert all(_topic_served(t) for t in ("dsl_syntax", "strategy_patterns", "screen_recipes"))


def test_compose_help_with_level1_off_is_todays():
    with _level1(False):
        text = _help("strategy", "compose")
    assert "Globals(" not in text and "keel help dsl_syntax" not in text
