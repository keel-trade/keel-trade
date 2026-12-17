"""Q-9737 (item 37): a new research project's answer says how an item joins it (J09, both Sonnet waves: the folder
stayed empty). A project that holds items, and every other project action, answers as before."""

from __future__ import annotations

import json
from typing import Any

from keel.tools.outcomes import OUTCOMES, _bootstrap
from keel.tools.outcomes._base import ToolContext


_bootstrap()


def _client(items: list) -> Any:
    project = {
        "project_id": "prj_new",
        "name": "Funding ideas",
        "archived": False,
        "items": items,
        "items_total": 0,
    }

    class _C:
        def post(self, path, json=None, *, headers=None):
            return project

        def _request(self, method, path, **kwargs):
            return project

    return _C()


def _text(args: dict, items: list) -> str:
    got = OUTCOMES["keel_research_project"].handler(args, ToolContext(api_client=_client(items)))
    return json.dumps(got.to_envelope(), default=str)


def test_a_new_empty_project_says_how_items_join_it():
    """SEED (reversed by reversing the edit): the line off -> red."""
    text = _text({"action": "create", "name": "Funding ideas"}, [])
    assert "It holds nothing yet." in text and "prj_new" in text


def test_control_a_project_with_items_and_an_add_say_nothing_new():
    item = {"ref_kind": "study", "ref": "stu_a", "name": "x", "available": True, "words": None}
    assert "It holds nothing yet." not in _text({"action": "create", "name": "x"}, [item])
    assert "It holds nothing yet." not in _text(
        {"action": "add", "project_id": "prj_new", "ref": "stu_a"}, []
    )
