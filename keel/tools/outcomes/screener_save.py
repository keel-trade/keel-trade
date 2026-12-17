"""Save the look a screen run showed as a screen of your own, keeping that run's values as its first result."""

# grounded-in: reference/screener.md; system/tool_usage.md — stored evidence, a save starts no run.

from ._screener_commands import S, lines_result, register_command, route


REQUIRED_ACTION = "strategy.create"
_SAVE = route("post", "/v1/result-runs/{run_id}/save")

RUN = {
    **S,
    "x-cli-positional": True,
    "description": "The run to save, by its id (keel screener run prints it).",
}

#: L1-25 (Q-10382): why a saved screen did not keep the run's values (keel-api ``keep_run``'s reasons), and what does.
NOT_KEPT = {
    "execution_key_differs": (
        "this run's values were not kept: the saved version does not compute exactly what the run did"
    ),
    "run_not_keepable": "this run's values were not kept: the run can no longer be kept",
}


def _save(args, ctx):
    """keel-api's ``POST /v1/result-runs/{run_id}/save``: the save, then the run adopted as its first result when the
    saved version computes what the run did. It never starts a run (``runs_started`` is always 0), so the lines say
    what was kept and, when the values were not, the call that runs the saved screen."""
    result = _SAVE(args, ctx)
    out = result.extra
    strategy = out.get("strategy") if isinstance(out.get("strategy"), dict) else {}
    sid = strategy.get("id") or strategy.get("strategy_id") or ""
    name = strategy.get("name") or args.get("name") or "the screen"
    head = f"Saved {name} as your screen {sid}".rstrip()
    if out.get("values_kept"):
        lines = [f"{head}, with this run's values as its first result. No run started."]
    else:
        why = NOT_KEPT.get(str(out.get("reason")), "this run's values were not kept")
        lines = [
            f"{head}, but {why}. No run started.",
            f"keel screener run {sid} gives it a result of its own." if sid else None,
        ]
    return lines_result(out, lines)


TOOL = register_command(
    "screener_save",
    ("screener", "save"),
    "Save the look a screen run showed as a screen of your own, keeping that run's values as its first result. "
    "Starts no run.",
    {
        "run_id": RUN,
        "name": {**S, "description": "The saved screen's name."},
        "description": S,
        "message": S,
    },
    ["run_id", "name"],
    REQUIRED_ACTION,
    _save,
    title="Save Screen Run",
    # No Level1 declaration: like every CLI-only screen command it is registered for every caller (the CLI lists it,
    # test_hosted_toolsets), and keel-api's own level 1 gate on the route (``screens``) is the one that refuses.
    cli_only=True,
)
