"""S06-AC19: the start refusal is relayed with the app handoff (hip3-markets S06 §5.5.1, §5.5.5; HM-28, HM-30, CS-75).

keel-api answers every agent or token start of a builder dex on a live
deployment with ``409 BUILDER_DEX_START_NEEDS_APP`` (S04b §5.3), its sentence
and ``app_url``. The operator ``direct`` deploy and a ``keel_strategy_compose``
save a live deployment follows both raise a handoff whose ``reason`` is the
message verbatim and whose ``action_url`` is ``app_url``, with S04b §7.5's
acknowledgment as a talking point (HM-28). Any other 409 is relayed as today.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from keel.errors import ConflictError
from keel.tools.outcomes import _bootstrap, get
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes._handoff import HandoffRequired, builder_dex_start_handoff


MESSAGE = (
    "Cannot deploy — this would start trading xyz:NVDA on Hyperliquid's xyz dex, which you "
    "turn on in Keel's web app. Open the deployment there and update it."
)
APP_URL = "https://app.usekeel.io/strategies/strat_abc/live/dep_1?update=markets"
DETAIL = {
    "code": "BUILDER_DEX_START_NEEDS_APP",
    "message": MESSAGE,
    "markets": ["xyz:NVDA"],
    "dexes": ["xyz"],
    "next": "app",
    "app_url": APP_URL,
}


@pytest.fixture(autouse=True)
def _bootstrap_outcomes():
    _bootstrap()


def _conflict(detail: dict) -> ConflictError:
    """keel-api's 409 body as the client raises it (``translate_http_error``)."""
    import json

    from keel.errors import translate_http_error

    err = translate_http_error(409, json.dumps({"detail": detail}))
    assert isinstance(err, ConflictError)
    return err


def _ctx(client: MagicMock) -> ToolContext:
    return ToolContext(api_client=client, app_url="https://app.usekeel.io")


def test_the_helper_relays_the_sentence_and_the_link():
    handoff = builder_dex_start_handoff(
        DETAIL, blocked_action="live_deploy", retry_call={"tool": "keel_live_monitor", "args": {}}
    )
    assert isinstance(handoff, HandoffRequired)
    assert handoff.reason == MESSAGE
    assert handoff.action_url == APP_URL
    assert any("including any you opened yourself" in tp for tp in handoff.talking_points)
    assert any("xyz dex" in tp for tp in handoff.talking_points)
    # Any other 409 is not this relay (control).
    assert (
        builder_dex_start_handoff(
            {"code": "HEAD_MOVED", "message": "moved"}, blocked_action="x", retry_call={"tool": "t"}
        )
        is None
    )
    assert builder_dex_start_handoff("not a dict", blocked_action="x", retry_call={}) is None
    # The direct deploy's web-only next steps are relayed there only.
    consent = {**DETAIL, "code": "BUILDER_DEX_NOT_UNIFIED", "next": "unified_consent"}
    assert builder_dex_start_handoff(consent, blocked_action="x", retry_call={"tool": "t"}) is None
    direct = builder_dex_start_handoff(
        consent, blocked_action="x", retry_call={"tool": "t"}, direct_next=True
    )
    assert direct is not None and direct.reason == MESSAGE


def test_direct_deploy_relays_the_start_refusal(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KEEL_ALLOW_DIRECT_DEPLOY", "1")
    from keel.permissions import write_arm

    write_arm(account_id="acct_1")
    client = MagicMock()
    client.post.side_effect = [
        {"strategy_name": "Mixed", "derived_schedule": "0 0 * * *", "weights": []},
        {"handoff_url": "https://app.usekeel.io/deploy?intent=tok", "intent_token": "tok"},
        _conflict(DETAIL),
    ]
    tool = get("keel_live_deploy")
    preview = tool.handler(
        {"strategy_id": "strat_abc", "account_id": "acct_1", "preview": True, "direct": True},
        _ctx(client),
    ).to_envelope()
    with pytest.raises(HandoffRequired) as caught:
        tool.handler(
            {
                "strategy_id": "strat_abc",
                "account_id": "acct_1",
                "preview": False,
                "direct": True,
                "confirmation_token": preview["confirmation_token"],
            },
            _ctx(client),
        )
    assert caught.value.reason == MESSAGE
    assert caught.value.action_url == APP_URL
    assert caught.value.blocked_action == "live_deploy"
    assert client.post.call_count == 3  # the deploy was reached (non-vacuity)


def test_direct_deploy_relays_any_other_conflict_as_today(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KEEL_ALLOW_DIRECT_DEPLOY", "1")
    from keel.permissions import write_arm

    write_arm(account_id="acct_1")
    client = MagicMock()
    client.post.side_effect = [
        {"strategy_name": "Mixed", "derived_schedule": "0 0 * * *", "weights": []},
        {"handoff_url": "https://app.usekeel.io/deploy?intent=tok", "intent_token": "tok"},
        _conflict({"code": "DEPLOYMENT_EXISTS", "message": "Already deployed."}),
    ]
    tool = get("keel_live_deploy")
    preview = tool.handler(
        {"strategy_id": "strat_abc", "account_id": "acct_1", "preview": True, "direct": True},
        _ctx(client),
    ).to_envelope()
    with pytest.raises(ConflictError):
        tool.handler(
            {
                "strategy_id": "strat_abc",
                "account_id": "acct_1",
                "preview": False,
                "direct": True,
                "confirmation_token": preview["confirmation_token"],
            },
            _ctx(client),
        )


def test_compose_save_relays_the_start_refusal():
    """The compose save path names the relay right after recording the refusal."""
    import ast

    import keel.tools.outcomes.strategy_compose as compose

    tree = ast.parse(Path(compose.__file__).read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", None) == "builder_dex_start_handoff"
    ]
    assert len(calls) == 1
    kwargs = {k.arg: k.value for k in calls[0].keywords}
    assert isinstance(kwargs["blocked_action"], ast.Constant)
    assert kwargs["blocked_action"].value == "strategy_compose"


def test_keel_apis_409_body_reaches_the_relay_as_the_error_detail():
    """The wire half: the client turns keel-api's 409 into a ConflictError whose
    ``detail`` is the body the relay reads (code, message, app_url)."""
    import json

    from keel.errors import translate_http_error

    err = translate_http_error(409, json.dumps({"detail": DETAIL}))
    assert isinstance(err, ConflictError)
    assert "message" not in err.detail  # the client keeps the sentence on the error
    handoff = builder_dex_start_handoff(
        err.detail,
        blocked_action="strategy_compose",
        retry_call={"tool": "keel_strategy_get"},
        message=str(err),
    )
    assert handoff is not None
    assert handoff.reason == MESSAGE and handoff.action_url == APP_URL
