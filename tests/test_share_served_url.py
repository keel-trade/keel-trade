"""F187 (Q-9786): a share link created from a local CLI uses the share page keel-api served, not one built on the app.

keel-api serves every share page on the environment's one share host (Q-9784); a local CLI pointed at staging built
its links on the staging app's tailnet host, which a recipient outside the tailnet cannot open. The SDK now prefers the
page the create answer names (`url`), and builds one as before when the answer names none.
"""

from __future__ import annotations

from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext
from keel.tools.outcomes.share_create import served_share_url

SHARE_ID = "gDXjURKqWPs8CZ4eXdqAI"
APP = "https://staging-app.tailf4d598.ts.net"
SHARE_HOST = "https://staging-s98fg9i.usekeel.io"


class _Api:
    def __init__(self, answer: dict):
        self.answer = answer

    def post(self, path, json=None, **_kw):
        return {
            "share_id": SHARE_ID,
            "share_type": "strategy",
            "include_source": True,
            "permission": "fork",
            **self.answer,
        }

    def get(self, path, **_kw):
        return {}


def _create(answer: dict) -> dict:
    _bootstrap()
    ctx = ToolContext(api_client=_Api(answer), app_url=APP)
    result = OUTCOMES["keel_share_create"].handler({"target_id": "str_x", "permission": "fork"}, ctx)
    return result.to_envelope()


def test_the_served_share_page_is_the_link():
    env = _create({"url": f"{SHARE_HOST}/share/{SHARE_ID}", "referral_code": "ABC123"})
    assert env["share_url"] == f"{SHARE_HOST}/share/{SHARE_ID}?ref=ABC123"
    assert "tailf4d598" not in env["share_url"]


def test_with_no_served_page_the_link_is_built_as_before():
    # Control: an older keel-api (or a route serving no url) keeps today's link, so the arm above greens on `url`.
    env = _create({})
    assert env["share_url"] == f"{APP}/share/{SHARE_ID}"


def test_only_this_shares_page_is_taken():
    assert served_share_url({"url": f"{SHARE_HOST}/share/{SHARE_ID}"}, SHARE_ID) == f"{SHARE_HOST}/share/{SHARE_ID}"
    for wrong in (
        f"{SHARE_HOST}/share/other",
        f"{SHARE_HOST}/strategies/{SHARE_ID}",
        f"javascript:alert(1)//share/{SHARE_ID}",
        f"{SHARE_HOST}/share/{SHARE_ID}?ref=x",
        None,
        42,
    ):
        assert served_share_url({"url": wrong}, SHARE_ID) is None, wrong
