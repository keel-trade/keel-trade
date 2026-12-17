"""L2-33 (A-1, A-22): a finished study's next call names every view; a partial study's next call is its retry.

W08 Opus followed the finished study's ``next_call`` (the read of view 0) and never read view 5, "Against chance":
the answer was a partial. The call to view 0 stays (the rows behind the headline); its reason now lists every view by
title. A study that finished in part names the retry of what failed (W09). Level 1 on only, as every
``study_next_call`` is.
"""

from __future__ import annotations

from keel.tools.outcomes._research_commands import study_next_call, views_line


#: W08 Opus's study (``09-run-carry.json``), its views by index and title only.
W08_VIEWS = [
    {"index": 0, "title": "How well it ranks, 1 to 30 days ahead"},
    {"index": 1, "title": "Each fifth over time"},
    {"index": 2, "title": "Ranking skill through time"},
    {"index": 3, "title": "Next-day return by fifth"},
    {"index": 4, "title": "Each month"},
    {"index": 5, "title": "Against chance"},
    {"index": 6, "title": "Overlap with Keel's signals"},
    {"index": 7, "title": "How much the top fifth changes"},
    {"index": 8, "title": "How much of the market it scores"},
    {"index": 9, "title": "What it adds beyond Keel's signals"},
    {"index": 10, "title": "Latest ranking"},
    {"index": 11, "title": "Ranking skill before and after the split"},
]


def _env(state: str, views=W08_VIEWS) -> dict:
    return {"study": {"study_id": "stu_a", "state": state, "version": 1}, "views": views}


def test_a_finished_study_names_every_view_and_keeps_the_call_to_view_0():
    call = study_next_call(_env("completed"))
    assert call["tool"] == "keel_research_get"
    assert call["args"] == {"study_id": "stu_a", "version": 1, "view": 0}
    assert "5 Against chance" in call["reason"]
    assert all(f"{v['index']} {v['title']}" in call["reason"] for v in W08_VIEWS)
    assert call["reason"].endswith("Read any with view=N.")


def test_a_one_view_study_says_nothing_more():
    """The control: one view is the whole study."""
    call = study_next_call(_env("completed", W08_VIEWS[:1]))
    assert (
        call["reason"]
        == "The study is done; this reads its first view, the rows behind its headline."
    )
    assert views_line({"views": []}) == ""


def test_a_partial_study_names_its_retry():
    call = study_next_call(_env("completed_partial"))
    assert call == {
        "tool": "keel_research_plan",
        "args": {"study_id": "stu_a", "version": 1, "retry": True},
        "reason": "Part of the study did not run; this plans a retry of what failed (planning spends nothing).",
    }


# ── L2-21 (open list L1-38, L1-39; Q-10361): a finished Check's next call names what it already holds ─────────────

HELD = "Already in this study, each read by its view's title: Sharpe as costs rise and Sharpe when trading late."


def test_l2_21_a_finished_checks_next_call_leads_with_what_it_holds():
    call = study_next_call({**_env("completed"), "holds_words": HELD})
    assert call["args"] == {"study_id": "stu_a", "version": 1, "view": 0}
    assert call["reason"].startswith(HELD + " The study is done; this reads its first view")
    assert call["reason"].endswith("Read any with view=N.")  # the views stay named
    partial = study_next_call({**_env("completed_partial"), "holds_words": HELD})
    assert partial["reason"].startswith(HELD + " Part of the study did not run")


def test_l2_21_control_nothing_served_is_todays_reason():
    for held in (None, ""):
        call = study_next_call({**_env("completed", W08_VIEWS[:1]), "holds_words": held})
        assert (
            call["reason"]
            == "The study is done; this reads its first view, the rows behind its headline."
        )
