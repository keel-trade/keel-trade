"""Keel's help answers how a share link ends (R8W item 2; host walk 2026-12-16b, claude.ai P7).

Asked "How do I turn that link off later?", the agent searched ``keel_help(topic="how do I revoke or turn off a public
share link")``, found nothing about share links, and sent the person to support. Every surface's help (the CLI's
``keel help``, the local server and the hosted connector's ``keel_help``) reads the bundled docs and the one search
index built from them (``keel/data``: ``libs/pipeline_engine/reference``'s served layer and ``libs/research/reference``),
and no doc said a word about ending a link. (The in-app chat has no ``keel_help``: its knowledge is ``system/``, a
chat bundle member, and its ``dsl_reference`` tool reads the DSL reference; neither is touched.) The shares page (``/share-links``, L3D) and the shares tools (``keel_shares_list`` /
``keel_shares_end``, CLI and local server only) exist where level 1 lists ``shares``.

Now ``libs/research/reference/shares.md`` (bundled by ``build_data.py`` beside ``preferences.md``) is the ``shares``
topic: the shares page, the two tools and where they are served, the per-thing pages, an expiry, the link's ``ref``.
It teaches level 1 things, so it is a level 1 topic (``help.LEVEL1_TOPICS``): served, and searched, only where
``shares`` is listed; with level 1 off the help is today's.

The bundled copy and the vendored search index are generated (``build_data.py``); the pre-integrator (INT8) ran it,
removed the served arm's strict xfail and added ``reference/shares.md`` to ``test_surface_layers``' research set and
to ``test_research_data``'s ``PAIRS`` (both pin the bundle, so both moved with it). The source arms read the source.

SEEDS (each reversed by reversing the exact edit):
  * ``LEVEL1_TOPICS`` without ``"shares"`` -> the served-only-with-shares arm red (the topic is served off).
  * The index built without the topic (the tree before) -> ``test_the_walks_question_finds_how_a_link_ends`` is the
    control arm below: the same question's first section is not about share links.
"""

from __future__ import annotations

from pathlib import Path

from keel.search import build
from keel.search.score import Index, rank
from keel.tools.outcomes import OUTCOMES, ToolContext, _bootstrap, _toolsets, shares_end, shares_list
from keel.tools.outcomes import help as help_tool
from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES, Level1State, level1_context


_bootstrap()

SOURCE = Path(__file__).resolve().parents[4] / "libs" / "research" / "reference" / "shares.md"
WALK_QUESTION = "how do I revoke or turn off a public share link"
ON = Level1State(on=True, capabilities=frozenset(LEVEL1_CAPABILITIES))
NO_SHARES = Level1State(on=True, capabilities=frozenset(LEVEL1_CAPABILITIES) - {"shares"})
OFF = Level1State(on=False)


def _index(with_topic: bool) -> tuple[Index, set[str]]:
    docs = build.bundled_docs()
    if with_topic:
        docs["shares"] = SOURCE.read_text(encoding="utf-8")
    else:
        assert docs.pop("shares", None) is not None  # bundled since build_data.py ran: the control takes it out
    data = build.build_index(build.bundled_components(), docs, build.bundled_questions())
    return Index(data), set(docs)


def test_the_topic_is_served_only_where_shares_is_listed() -> None:
    assert help_tool.LEVEL1_TOPICS["shares"] == "shares" and "shares" in LEVEL1_CAPABILITIES
    with level1_context(ON):
        assert not help_tool.level1_topic_withheld("shares")
    for state in (OFF, NO_SHARES):
        with level1_context(state):
            assert help_tool.level1_topic_withheld("shares")
            assert not help_tool.level1_topic_withheld("research")  # control: not a level 1 topic


def test_the_walks_question_finds_how_a_link_ends() -> None:
    index, topics = _index(with_topic=True)
    hits = rank(WALK_QUESTION, index=index, sections_only=True, topics=topics)
    assert hits and hits[0].id == "shares#ending-a-share-link", [h.id for h in hits[:5]]


def test_control_without_the_topic_the_question_finds_no_share_section() -> None:
    index, topics = _index(with_topic=False)
    hits = rank(WALK_QUESTION, index=index, sections_only=True, topics=topics)
    assert not [h.id for h in hits[:3] if h.id.startswith("shares#")]


def test_the_topic_says_what_the_code_serves() -> None:
    """Every fact the topic states is tied to what is built: the page, the tools, where they are served, the expiry."""
    text = SOURCE.read_text(encoding="utf-8")
    assert "`/share-links`" in text
    for tool, module in (("keel_shares_list", shares_list), ("keel_shares_end", shares_end)):
        assert f"`{tool}`" in text
        registered = OUTCOMES[tool]
        assert registered.level1 is not None, tool
        assert module.TOOL is registered
    # Q-11050: the hosted connector lists links (keel_shares_list) and does not end them (keel_shares_end is local only).
    assert "keel_shares_list" in _toolsets.LISTED_LEVEL1_TOOLS
    assert "keel_shares_end" not in _toolsets.LISTED_LEVEL1_TOOLS and OUTCOMES["keel_shares_end"].level1.local_only
    assert OUTCOMES["keel_shares_end"].cli_path == ("share", "end") and "`keel share end <share id>`" in text
    assert OUTCOMES["keel_shares_list"].cli_path == ("share", "list") and "`keel share list`" in text
    assert "The hosted connector lists them with `keel_shares_list` but does not end them" in " ".join(text.split())
    assert "`expires_at`" in text and "expires_at" in OUTCOMES["keel_share_create"].input_schema["properties"]
    assert "ref=<code>" in text and "credited to that account as a referral" in text
    # the section headings are the addresses the questions were written for
    assert [s for s, _t, _x in build.doc_sections(text)] == [
        "ending-a-share-link",
        "ending-a-link-at-a-set-time",
        "what-the-ref-in-a-link-is",
    ]
    written = build._question_files()[0]["written_from"]
    for slug, _title, section in build.doc_sections(text):
        assert written[f"shares#{slug}"] == build.section_digest(section), slug


def test_served_keel_help_answers_the_walks_question_with_level1_on() -> None:
    with level1_context(ON):
        env = help_tool._handler({"topic": WALK_QUESTION}, ToolContext()).to_envelope()
    assert env["matches"][0]["address"] == "shares#ending-a-share-link", env


def test_with_level1_off_the_help_names_no_share_section() -> None:
    with level1_context(OFF):
        try:
            env = help_tool._handler({"topic": WALK_QUESTION}, ToolContext()).to_envelope()
        except Exception as err:  # noqa: BLE001 - a miss raises not_found off level 1, as today
            said = str(getattr(err, "suggestion", "")) + str(err)
        else:
            said = str(env)
    assert "shares#" not in said
