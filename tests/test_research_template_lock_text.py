"""Q-8761 (agent-tool audit F7): the plan text at the wall of a study type the plan lacks.

keel-api now serves a study-type lock's row in the type's words ("Settings maps aren't included in this account's
plan.", with the plans in ``locked.more``). The Steps line names the steps it locks once, before those words, as the
card draws each row's label beside them; and the call that works now (keel-api's ``other_template`` remedy) leads the
wall instead of following it.

SEED (each reversed by reversing the exact edit in ``_research_view.plan_text``): (a) drop the study-type grouping
arm -> the grouping arm reds (each row printed alone, its steps unnamed); the label-led control stays green.
(b) print the wall before the way-on line again -> the order arm reds.

Research spec 14 §3.3 (Q-8790) moved the finding to the top of the answer: at a wall the order is now the wall, the
call that works now, one line for the plan, and no Steps line. The Steps-line arms read a plan that runs without the
locked steps (``walled=False``), where that line is still written.
"""

from __future__ import annotations

from keel.tools.outcomes import _research_view as rv


MAPS = "Settings maps aren't included in this account's plan."
SIGNALS = "Signal studies aren't included in this account's plan."
WALL = (
    "Settings maps are included on Trader, Quant and Pro. Free runs the Check, which covers costs, delay and "
    "chance. Plans are changed in the Keel web app."
)
SAME = "A Check of the same strategy runs on your plan now."
FORM = {"template": "check", "subjects": ['Strategy("str_a@3")']}


def _row(sid: str, label: str, words: str, unit: str, more: str = "Trader, Quant and Pro") -> dict:
    return {
        "id": sid,
        "label": label,
        "to_run": 1,
        "runnable": False,
        "locked": {"unit": unit, "words": words, "more": more},
    }


def _plan(steps: list[dict], *, walled: bool = True) -> dict:
    return {
        "study": {"kind_label": {"name": "Map a strategy's settings"}, "title": "t"},
        "words": {"work": "28 runs", "limit": WALL if walled else None},
        "run_allowed": not walled,
        "plan_id": "pln_x",
        "steps": steps,
        "limits": [
            {
                "moment": "template_gate",
                "unit": "feature:research_template_map",
                "steps": ["map"],
                "remedy": {"kind": "other_template", "words": SAME, "plan_form": FORM},
            }
        ],
        "links": {"app": "https://app.usekeel.io/research"},
    }


def _lines(env: dict) -> list[str]:
    return rv.plan_text(env).splitlines()


def _steps(env: dict) -> str:
    return next(line for line in _lines(env) if line.startswith("Steps ("))


FREE_MAP = [
    _row("map", "Every setting", MAPS, "feature:research_template_map"),
    _row(
        "split",
        "Before and after the split",
        SIGNALS,
        "feature:research_template_signal",
        "Quant and Pro",
    ),
    _row("nearby", "Nearby settings", MAPS, "feature:research_template_map"),
]


def test_a_study_type_lock_names_its_steps_once_before_the_types_words() -> None:
    # a plan that runs without the steps another study type adds (research spec 14: a walled plan has no Steps line)
    assert _steps(_plan(FREE_MAP, walled=False)) == (
        "Steps (3): Every setting, Nearby settings: "
        + MAPS.rstrip(".")
        + " · Before and after the split: "
        + SIGNALS.rstrip(".")
    )


def test_the_call_that_works_now_leads_the_wall() -> None:
    lines = _lines(_plan(FREE_MAP))
    way = f"{SAME} {rv.next_call('keel_research_plan', FORM)} plans it."
    # Research spec 14 §3.3 (Q-8790): the wall leads the answer and the call follows it (the call led the wall, both
    # after the plan's own lines); one line for the plan follows, and no Steps line
    assert lines[:3] == [
        WALL,
        way,
        "Planned, not run here: Map a strategy's settings · t · 28 runs",
    ]
    assert not any(line.startswith("Steps (") for line in lines)


def test_control_label_led_rows_group_as_before() -> None:
    rows = [
        _row("map", "Every setting", "Every setting: included on Trader, Quant and Pro.", "u"),
        _row(
            "nearby", "Nearby settings", "Nearby settings: included on Trader, Quant and Pro.", "u"
        ),
    ]
    assert (
        _steps(_plan(rows, walled=False))
        == "Steps (2): Every setting, Nearby settings: included on Trader, Quant and Pro"
    )


def test_control_a_map_over_the_bound_leads_with_its_wall() -> None:
    row = {
        "id": "map",
        "label": "Every setting",
        "to_run": 37,
        "runnable": False,
        "locked": {"unit": "research_backtests_max", "words": "This map has 36 settings; …"},
    }
    # Research spec 14 §3.3 (Q-8790): a map over the plan's size leads with its wall and has no Steps line (the
    # line read "Steps (1): Every setting: too many settings (below)", pointing at a wall that followed it)
    lines = _lines(_plan([row]))
    assert lines[0] == WALL and not any(line.startswith("Steps (") for line in lines)
