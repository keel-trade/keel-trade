"""keel-api's live deploy routes for the SDK's tests: one answer per path, so a test never depends on call order."""

from __future__ import annotations

from unittest.mock import MagicMock


DIRECT_PREVIEW = "/v1/deployments/preview/direct"
PREVIEW = "/v1/deployments/preview"
INTENTS = "/v1/deployments/deploy-intents"
DEPLOY = "/v1/deployments"

SIZED = {
    "strategy_id": "strat_abc",
    "commit_id": "cmt_1",
    "account_id": "acct_1",
    "account_value_usd": "1000.00",
    "max_leverage": "2",
    "max_leverage_source": "strategy_leverage_cap",
    "max_notional_usd": "2000.00",
    "limits": [{"scope": "org", "max_notional_usd": "5000.00", "other_notional_usd": "0.00"}],
    "running_deployment_id": None,
    "running_strategy_id": None,
    "blocked_by": None,
    "confirmation_token": "ct_1",
    "confirmation_expires_at": "2026-12-22T00:10:00Z",
}


def live_server(answers: dict | None = None) -> MagicMock:
    """A client whose POSTs answer by path; ``answers`` overrides one (an exception is raised)."""
    served = {
        DIRECT_PREVIEW: SIZED,
        PREVIEW: {"strategy_name": "S", "derived_schedule": "0 0 * * *", "weights": []},
        INTENTS: {},
        DEPLOY: {"deployment_id": "dep_1", "status": "LIVE"},
        **(answers or {}),
    }
    client = MagicMock()

    def post(path, *args, **kwargs):
        answer = served[path]
        if isinstance(answer, Exception):
            raise answer
        return answer

    client.post.side_effect = post
    return client


def posted(client: MagicMock) -> list[str]:
    return [call.args[0] for call in client.post.call_args_list]


def refusal(code: str, detail: str, *, status: int = 403, reason: str | None = None) -> Exception:
    """keel-api's coded refusal of a direct live start, through the SDK's own translation."""
    import json

    from keel.errors import translate_http_error

    return translate_http_error(
        status, json.dumps({"detail": detail, "code": code, "reason": reason})
    )
