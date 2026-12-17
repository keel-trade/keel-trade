"""keel_app_link's answer carries one sentence a person reads, with the link in it (open list L1-07).

Host walk 2026-12-16b C3: claude.ai called `keel_app_link` and never gave the person the URL; the answer was `url`,
`target_kind` and `id`, three fields and no sentence. Now it also carries `link_line` ("This backtest's results in
the Keel web app: <url>"): a fact about the link, nothing asked of the agent (QD-103).

SEED (reversed by reversing the edit): drop `"link_line": link_line(route, url)` from the extra → every arm red but
the words-table control.
"""

from __future__ import annotations

import pytest
from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes.open_in_app import LINK_WORDS, TARGET_KINDS


def _link(target_id: str):
    ctx = ToolContext(is_tty=False, app_url="https://app.usekeel.io")
    return OUTCOMES["keel_app_link"].handler({"id": target_id}, ctx)


@pytest.mark.parametrize(
    ("target_id", "words"),
    [
        ("str_01ABC", "This strategy's page in the Keel web app"),
        ("btr_01XYZ", "This backtest's results in the Keel web app"),
        ("gDXjURKqWPs8CZ4eXdqAI", "The public share page"),
    ],
)
def test_the_answer_says_the_link_in_a_sentence(target_id, words):
    result = _link(target_id)
    assert result.extra["link_line"] == f"{words}: {result.hero_url}"
    assert result.hero_url in result.extra["link_line"]


def test_CONTROL_every_route_has_words():
    """Every kind the tool links (and the paper route a `dep_` id can take) has its own words."""
    assert set(TARGET_KINDS) | {"paper"} <= set(LINK_WORDS)
    assert all("Keel" in words or "share" in words for words in LINK_WORDS.values())
