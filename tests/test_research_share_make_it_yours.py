"""An agent on Claude or ChatGPT makes Keel's example study the user's own in one call (founder, 2026-11-24:
"they should be able to copy … copy would be equivalent for study or screen").

The share read offered "Make it yours" as ``keel_app_link`` to the snapshot: the copy route is not a listed tool, so
on a host the copy left the chat. Keel's study keeps Keel's own subjects, so the plan's from-share form with the id
alone is the copy, and keel-api fits it to the plan (a study type the plan lacks is planned as the Check of the same
strategy, said in one line: ``services/keel-api/tests/test_research_share_copy_fitted_postgres.py``).

Through the real MCP server on the listed profile, over the served share read:

- Keel's share: "Make it yours: keel_research_plan(share_id="…") plans Keel's study as your own, fitted to your plan;
  keel_research_run runs that plan", first, and no app-link copy line;
- control: another user's share keeps the app link (its subjects are the sharer's; the copy route clears them).

SEED (reversed by reversing the edit): ``_share_next_lines`` without its ``by_keel`` arm: the Keel arms red; the
control stays green.
"""

from __future__ import annotations

import copy

import pytest

from tests.test_research_listed_strip import SHAPES, _call


def _text(result) -> str:
    return "\n".join(getattr(block, "text", "") or "" for block in result.content or [])


def _share(by_keel: bool) -> dict:
    body = copy.deepcopy(SHAPES["share"])
    body["by_keel"] = by_keel
    return body


@pytest.mark.parametrize("profile", ("listed", "full"))
def test_keels_share_is_made_yours_with_the_plans_from_share_form(profile: str) -> None:
    body = _share(True)
    sid = body["study"]["share_id"]
    text = _text(_call(profile, "keel_research_get", {"share_id": sid}, body))
    line = (
        f'Make it yours: keel_research_plan(share_id="{sid}") plans Keel\'s study as your own, fitted to your '
        "plan; keel_research_run runs that plan"
    )
    assert line in text.splitlines(), text
    assert "keel_app_link(" not in text and "a copy with nothing run" not in text
    assert f'Run on yours: keel_research_plan(share_id="{sid}", subjects=' in text  # still offered


def test_control_another_users_share_keeps_the_app_link_copy() -> None:
    body = _share(False)
    sid = body["study"]["share_id"]
    text = _text(_call("listed", "keel_research_get", {"share_id": sid}, body))
    assert f'Make it yours, a copy with nothing run: keel_app_link(id="{sid}")' in text
    assert f'keel_research_plan(share_id="{sid}") plans' not in text
