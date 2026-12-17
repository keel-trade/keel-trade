"""Manage the server's refresh registration, never a local timer."""

# grounded-in: reference/screener.md; reference/view_language.md;
# system/tool_usage.md — stored evidence, exact preview pins, separate views.

from keel.api_path import seg

from ._screener_commands import SID, B, lines_result, register_command


REQUIRED_ACTION = "screener.auto_refresh"


def _handler(args, ctx):
    client = ctx.get_client()
    sid = args["strategy_id"]
    path = f"/v1/screeners/{seg(sid)}/refresh"
    if args.get("off") or args.get("on") is False:
        result = client.delete(path)
    else:
        shared = client.get("/v1/screener-shares", strategy_id=sid).get("items", [])
        if shared:
            commit_id = shared[0].get("commit_id")
        else:
            screen = client.get(f"/v1/strategies/{seg(sid)}")
            commit_id = screen.get("head_commit_id")
        if not commit_id:
            from ._screener_view import invalid

            invalid("Screen has no published or latest commit to refresh.")
        # A screen whose bars close faster than the plan refreshes saved screens is turned on at the plan's
        # pace and says so, never refused (Q-8395: fitted in one call, as the web's switch does).
        result = client.post(path, json={"commit_id": commit_id, "fit_to_plan": True})
        result = with_fit_names(result)
    result = without_internals(result or {})
    return lines_result(result, refresh_lines(result))


#: 3C-14: the schedule row's keys an answer does not need: the org, the principal and the execution key.
SCHEDULE_INTERNALS = frozenset({"org_id", "principal_id", "execution_key"})


def without_internals(result):
    """With level 1 on (``screens``), the refresh answer's ``schedule`` without the org, principal and execution key
    (``next_due_at`` and the rest stay); off, today's answer."""
    from ._toolsets import level1_on

    schedule = result.get("schedule") if isinstance(result, dict) else None
    if not isinstance(schedule, dict) or not level1_on("screens"):
        return result
    return {
        **result,
        "schedule": {k: v for k, v in schedule.items() if k not in SCHEDULE_INTERNALS},
    }


def first_run_line(schedule):
    """3C-15: when a refresh has not run yet, when its first run is due (``next_due_at``)."""
    if not isinstance(schedule, dict) or schedule.get("latest_run_id"):
        return None
    from ._paper_book import instant_words, parse_instant

    due = parse_instant(schedule.get("next_due_at"))
    return f"Its first run is due about {instant_words(due)}." if due else None


def with_fit_names(result):
    """``plan_fitted`` as an agent surface carries it: the facts, its words and the NAMES of the plans that
    refresh faster (``more_plans``), never keel-api's ``higher_plans`` entries."""
    fitted = result.get("plan_fitted") if isinstance(result, dict) else None
    if not isinstance(fitted, dict):
        return result
    from keel.errors import more_plan_names

    projected = {k: v for k, v in fitted.items() if k != "higher_plans"}
    projected["more_plans"] = more_plan_names(fitted)
    return {**result, "plan_fitted": projected}


def refresh_lines(result):
    """§D1.7: whether the screen now refreshes, and how often. A refresh fitted to the plan says keel-api's own
    words for it ("Saved screens on Free refresh daily; this screen's bars close hourly. Trader, Quant and Pro
    run faster."): the schedule's `cadence_minutes` is the screen's clock, which is not how often it refreshes."""
    schedule = result.get("schedule") or {}
    if not result.get("enabled"):
        return ["Auto-refresh is off."]
    fitted = result.get("plan_fitted") if isinstance(result.get("plan_fitted"), dict) else {}
    words = fitted.get("message")
    first = first_run_line(schedule)
    if isinstance(words, str) and words.strip():
        from keel.errors import assert_plan_copy

        return [x for x in (f"Auto-refresh is on. {assert_plan_copy(words.strip())}", first) if x]
    every = cadence_words(fitted.get("refresh_minutes") or schedule.get("cadence_minutes"))
    return [
        x
        for x in (f"Auto-refresh is on: it recomputes {every}, after each closed bar.", first)
        if x
    ]


def cadence_words(minutes):
    """``60`` → ``hourly``, ``240`` → ``every 4 hours`` (copy.cadence_words' twin)."""
    if not minutes:
        return "on its bar clock"
    for size, one, many in ((1440, "daily", "days"), (60, "hourly", "hours")):
        if minutes % size == 0:
            n = minutes // size
            return one if n == 1 else f"every {n} {many}"
    return "every minute" if minutes == 1 else f"every {minutes} minutes"


TOOL = register_command(
    "screener_refresh",
    ("screener", "refresh"),
    "Turn screen auto-refresh on or off. Plans limit how many screens refresh and how "
    "often; see `keel_plan_usage`.",
    {"strategy_id": SID, "on": {**B, "default": True}, "off": B},
    ["strategy_id"],
    REQUIRED_ACTION,
    _handler,
    idempotent=True,
    title="Set Screen Auto-Refresh",
    rate_tier="mutation",
)
