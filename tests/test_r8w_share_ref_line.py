"""A share answer says what the link's ``ref`` is (R8W item 1; host walk 2026-12-16b, claude.ai P7).

Asked about ``?ref=F1SRRU`` on a link it had just made, the agent guessed: "looks like a referral code … probably
works without it, but I haven't tested that". Keel served the link and nothing about its query. The answer now
carries ``ref_line`` whenever the link carries a ``ref``: the account's referral code, what a sign-up through it
does, and that the page opens the same without it. A link with no ``ref`` (an older keel-api) carries no line.
Every account (a true fact, as the snapshot line), every surface: the hosted text block is the envelope JSON.

SEED (reversed by reversing the edit): ``share_create._handler`` without its ``extra["ref_line"]`` assignment ->
``test_a_strategy_link_says_what_ref_is`` and ``test_the_hosted_text_block_carries_it`` red; the no-ref control
stays green.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from keel.tools.outcomes import OUTCOMES
from keel.tools.outcomes import share_create as share_mod
from keel.tools.outcomes._base import ToolContext


@pytest.fixture
def ctx():
    return ToolContext(
        is_tty=False, app_url="https://app.usekeel.io", share_url_root="https://usekeel.io/share"
    )


def _create(ctx, payload: dict, target_id: str = "str_xyz") -> dict:
    with (
        patch("keel.client.KeelClient.post", return_value=payload),
        patch("keel.client.KeelClient.get", side_effect=AssertionError("no read")),
    ):
        return OUTCOMES["keel_share_create"].handler({"target_id": target_id}, ctx).to_envelope()


_WITH_CODE = {"share_id": "shr_abc123", "share_type": "strategy", "referral_code": "F1SRRU"}


def test_a_strategy_link_says_what_ref_is(ctx):
    env = _create(ctx, _WITH_CODE)
    assert env["share_url"] == "https://usekeel.io/share/shr_abc123?ref=F1SRRU"
    line = env["ref_line"]
    assert line.startswith("ref=F1SRRU in the link is this account's referral code")
    assert "signs up" in line and "credited to this account" in line
    assert line.endswith("The page opens the same without it.")


def test_the_hosted_text_block_carries_it(ctx):
    """The hosted connector serves this tool's envelope as its text block (legacy mode): the line is in it."""
    from keel.tools.outcomes._mcp_adapter import registration_mode, result_for_mode

    env = _create(ctx, _WITH_CODE)
    mode = registration_mode("keel_share_create")
    text = result_for_mode(mode, json.dumps(env), "keel_share_create")
    text = text if isinstance(text, str) else text.content[0].text
    assert "this account's referral code" in text


def test_control_no_ref_no_line(ctx):
    env = _create(ctx, {"share_id": "shr_btr456", "share_type": "backtest"}, "btr_run789")
    assert env["share_url"] == "https://usekeel.io/share/shr_btr456"
    assert "ref_line" not in env


def test_the_reader_takes_the_code_from_the_link_alone():
    assert share_mod.ref_line("https://usekeel.io/share/shr_1?ref=AB12CD&ch=study-0a1b").startswith(
        "ref=AB12CD "
    )
    assert share_mod.ref_line("https://usekeel.io/share/shr_1?ch=x") is None
    assert share_mod.ref_line(None) is None
