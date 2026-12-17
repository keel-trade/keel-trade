"""Q-9736 (FR2 item 18; J04 in the DSL after-set, both tiers): a signal or compare plan of Keel's library signals says
how the person's own strategy's signal becomes a subject.

Round L2b item 1 made ``Output("str_…@n", output=<slot>)`` of a strategy answer with the slot's signal file; that
route lives only in the refusal, and a plan of library signals never meets it. Both J04 tiers studied Keel's momentum
in place of the person's own. At level 1 the plan's text now carries the route as a fact.

SEED (reversed by reversing the edit): ``own_signal_line`` returning None -> the level 1 arm red. Controls: level 1 off
prints no such line; a plan of the person's own signal (no library subject) and a Check print none.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes._research_view import OWN_SIGNAL_LINE, plan_text


ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))


def _env(kind: str, ref: str) -> dict:
    return {
        "study": {"title": "Signal study", "kind_label": {"key": kind, "name": "Study a signal"}},
        "writes": "a new study, version 1",
        "words": {"work": "23 runs · 1 to 6 min", "allowance": "98 of 100 studies left."},
        "subjects": [{"ref": ref, "key": "s1", "kind": "output"}],
        "steps": [{"id": "ic", "label": "How well it ranks", "to_run": 1, "runnable": True}],
        "run_allowed": True,
        "plan_id": "pln_x",
        "links": {"app": "https://app.example.test/research/new?plan=pln_x"},
    }


LIBRARY = 'Output("keel/momentum_28d@1", output="momentum_28d")'
OWN = 'Output("str_01abc@1", output="momentum_20d")'


def test_level1_a_plan_of_a_library_signal_carries_the_own_signal_route() -> None:
    with _toolsets.level1_context(ON):
        assert OWN_SIGNAL_LINE in plan_text(_env("signal", LIBRARY))
        assert OWN_SIGNAL_LINE in plan_text(_env("compare", LIBRARY))


def test_control_level1_off_prints_no_route() -> None:
    assert OWN_SIGNAL_LINE not in plan_text(_env("signal", LIBRARY))


def test_control_own_signal_and_check_print_none() -> None:
    with _toolsets.level1_context(ON):
        assert OWN_SIGNAL_LINE not in plan_text(_env("signal", OWN))
        assert OWN_SIGNAL_LINE not in plan_text(_env("check", LIBRARY))
