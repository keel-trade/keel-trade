"""The CLI's human views (level 3, spec 03 §7.8 item 8; G4, F-L1).

At a prompt `--format human` printed most answers as their envelope, field by field, each structured value as
indented JSON: `overview` 457 lines, `live monitor` 396, `status` 290, `plan status` 225, `deployments list` 172,
and `backtest summarize` 748, six of them for a person (the walk's captures, 2026-12-15). This module gives those
commands, plus `record`, `find` and (lane R10B, F184) every per-book view of `live monitor`, and (F185)
`paper deploy`, `paper control`, `share create`, `get` and `strategy log`, a view a person reads: the result, what it assumed, what is left, and the next
commands; ids only where a command takes them; no JSON. `backtest compare` was already the model (F-L2): its table,
its hold and cost lines, its links.

**Only the human output.** `--format json` and `--format tsv` are untouched, level 1 on or off. Since F186 (QD-117:
every switch defaults on) :func:`human_view` is asked for every account at a prompt (``_cli_adapter._render``), with
the answer's next calls given their commands whether level 1 is on or off, so one answer prints one view; until then
it was level 1 only (QD-86). A tool, or a view of one, that has no person view here answers ``None``, so the command
prints what it printed before. Every view ends with :data:`EVERY_FIELD_LINE` and the answer's link.

**Every fact is the answer's own.** A view reorders and words what the answer carries: the service's own sentences
(``book_notes``, ``talking_points``, ``where``, a ``line``) as served, numbers as served, and nothing computed that
the answer does not hold. A key a view does not name is still printed when it reads as words (:func:`_rest_lines`),
so a line a later build adds to an answer reaches the person without a change here.

Quick Start:
    >>> lines = human_view("keel_plan_usage", {"plan_name": "Free", "talking_points": ["Plan: Free."]})
    >>> lines[0]
    'Plan: Free.'
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any


__all__ = ["EVERY_FIELD_LINE", "HUMAN_VIEWS", "human_view"]

#: The last line before the link: where every field is (the answer's JSON is unchanged).
EVERY_FIELD_LINE = "Every field: the same command with --format json."

#: Keys that are the answer's links or its envelope plumbing: printed as the last line, or never.
_LINK_KEYS = frozenset({"share_url", "hero_url", "url_line", "resource_uri", "run_id"})

#: Keys no person view prints: how a chat host draws the card, and the card's series.
_CARD_KEYS = frozenset({"render", "curve", "card_data", "card_summary"})


# ── words for numbers, times and lists ────────────────────────────────────────────────────────────────────────────


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _money(value: Any) -> str | None:
    n = _num(value)
    if n is None:
        return None
    return f"-${-n:,.2f}" if n < 0 else f"${n:,.2f}"


def _pct(value: Any) -> str | None:
    n = _num(value)
    return None if n is None else f"{n:+.2f}%"


def _count(value: Any) -> str | None:
    n = _num(value)
    if n is None:
        return None
    return f"{int(n):,}" if n == int(n) else f"{n:,}"


def _when(value: Any) -> str | None:
    """An instant as ``2026-12-15 22:25 UTC`` (a date alone as served); ``None`` when unreadable."""
    from ._paper_book import parse_instant

    if isinstance(value, str) and len(value.strip()) == 10:
        return value.strip()
    at = parse_instant(value)
    return None if at is None else f"{at:%Y-%m-%d %H:%M} UTC"


def _day(value: Any) -> str | None:
    from ._paper_book import parse_instant

    at = parse_instant(value)
    return None if at is None else f"{at:%Y-%m-%d}"


def _words(value: Any) -> str | None:
    """A value as words, or ``None`` when it would need JSON to say: a string as served, a number, a yes or no, a
    list of those joined, a block by its own sentence (``line``, ``words``, ``sentence``, ``text``) or its
    ``command``."""
    if value is None or value == "" or value == [] or value == {}:
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return _count(value)
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        if all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in value):
            return ", ".join(str(x) for x in value)
        if all(isinstance(x, str) for x in value):
            return ", ".join(value)
        return None
    if isinstance(value, dict):
        for member in ("line", "words", "sentence", "text", "command"):
            words = value.get(member)
            if isinstance(words, str) and words.strip():
                return words.strip()
    return None


def _label(key: str) -> str:
    return key.replace("_", " ")


def _rest_lines(envelope: dict, used: set[str]) -> list[str]:
    """Every key a view did not name that reads as words, as ``label: words``, in the answer's order."""
    lines = []
    for key, value in envelope.items():
        if key in used or key in _LINK_KEYS or key in _CARD_KEYS:
            continue
        words = _words(value)
        if words is not None:
            lines.append(f"{_label(key)}: {words}")
    return lines


def _command(call: Any) -> str | None:
    """A call the answer carries as the ``keel`` command that makes it (level 1's ``command``), else ``None``."""
    if isinstance(call, dict) and isinstance(call.get("command"), str) and call["command"].strip():
        return call["command"].strip()
    return None


def _command_lines(calls: Any, *, indent: str = "  ") -> list[str]:
    """Each call with a command as ``<command>  # <what it adds>`` (a line a person can paste whole)."""
    items = calls if isinstance(calls, list) else [calls]
    lines = []
    for call in items:
        command = _command(call)
        if command is None:
            continue
        adds = call.get("adds") if isinstance(call, dict) else None
        lines.append(
            f"{indent}{command}  # {adds}"
            if isinstance(adds, str) and adds
            else f"{indent}{command}"
        )
    return lines


def _link(envelope: dict) -> str | None:
    for key in ("hero_url", "share_url"):
        if isinstance(envelope.get(key), str) and envelope[key]:
            return envelope[key]
    line = envelope.get("url_line")
    return line if isinstance(line, str) and line else None


def _finish(body: list[str], envelope: dict, *, link: str | None = None) -> list[str]:
    """``body``, then :data:`EVERY_FIELD_LINE` and the answer's link last (easy to click; ``link`` when the view names
    another, a share's link), each line in the CLI's words (every connector tool named as its ``keel`` command)."""
    from ._cli_adapter import cli_names

    while body and not body[-1].strip():
        body.pop()
    lines = [cli_names(line) for line in body]
    lines += ["", EVERY_FIELD_LINE]
    link = link or _link(envelope)
    if link:
        lines.append(link)
    return lines


# ── backtest run, watch and summarize: the words, then stop ────────────────────────────────────────────────────────

#: The level 1 lines of a backtest answer a person reads (``_channels.LEVEL1_TEXT_LINES["backtest"]``): what applied,
#: the versions tried, the P&L by source, the orders, the window a slice used, a repeat, readiness, what was not
#: read. Left to `--format json`: the warm-up paragraph, the measure ids and units, the carry's field names, the
#: results-file note and what the JSON leaves out. ``next_call`` and ``more`` print as commands.
BACKTEST_PERSON_KEYS = (
    "applied_line",
    "applied",
    "variation",
    "tried",
    "by_source",
    "activity",
    "window_line",
    "repeat_of",
    # D-04 (Q-2439): an identical re-run answered from the stored run says so, in keel-api's words.
    "reused",
    "readiness_line",
    "level1_not_read",
)


def backtest_view(envelope: dict) -> list[str] | None:
    """A backtest's words (``view.markdown``), its catalogue lines (window, coins, costs, …: the lines the model
    reads, ``_mcp_adapter.operational_lines``), the person's level 1 lines, then its next commands. ``None`` when
    the answer has no words to print."""
    from ._channels import level1_lines
    from ._mcp_adapter import operational_lines

    view = envelope.get("view")
    markdown = view.get("markdown") if isinstance(view, dict) else None
    if not isinstance(markdown, str) or not markdown.strip():
        return None
    body = [markdown.rstrip(), ""]
    body += operational_lines(envelope)
    person = {k: envelope[k] for k in BACKTEST_PERSON_KEYS if k in envelope}
    body += level1_lines(person, "backtest")
    for key in ("next", "next_call"):
        command = _command(envelope.get(key))
        if command:
            body.append(f"next: {command}")
    more = _command_lines(envelope.get("more"))
    if more:
        body += ["", "more:", *more]
    return _finish(body, envelope)


# ── status ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def status_view(envelope: dict) -> list[str] | None:
    """`keel status`: its three human lines and the link; the capabilities, routes, limits and commands are the
    JSON's."""
    view = envelope.get("view")
    markdown = view.get("markdown") if isinstance(view, dict) else None
    if not isinstance(markdown, str) or not markdown.strip():
        return None
    return _finish([markdown.rstrip()], envelope)


# ── plan status ─────────────────────────────────────────────────────────────────────────────────────────────────────


def plan_view(envelope: dict) -> list[str] | None:
    """`keel plan status`: the plan's own sentences (``talking_points``: each limit, what is used, when it resets,
    which plans include more)."""
    points = [p for p in envelope.get("talking_points") or [] if isinstance(p, str) and p.strip()]
    if not points:
        return None
    return _finish([p.strip() for p in points], envelope)


# ── deployments list ────────────────────────────────────────────────────────────────────────────────────────────────


def _warning_lines(row: dict, *, indent: str) -> list[str]:
    lines = []
    for key in (
        "universe_warnings",
        "account_warnings",
        "serving_warnings",
        "live_window_warnings",
    ):
        for item in row.get(key) or []:
            if isinstance(item, dict):
                detail = item.get("detail") or item.get("message")
                symbol = item.get("symbol")
                if isinstance(detail, str) and detail:
                    lines.append(f"{indent}{symbol}: {detail}" if symbol else f"{indent}{detail}")
            elif isinstance(item, str) and item:
                lines.append(f"{indent}{item}")
    for item in row.get("known_issues") or []:
        words = _words(item)
        if words:
            lines.append(f"{indent}{words}")
    return lines


def _deployment_lines(row: dict) -> list[str]:
    name = row.get("name") or row.get("deployment_id") or "A deployment"
    head = [str(name)]
    status = row.get("label") or row.get("status")
    if status:
        head.append(str(status))
    if row.get("deployed_version_string"):
        head.append(str(row["deployed_version_string"]))
    if isinstance(row.get("age"), str) and row["age"]:
        head.append(row["age"])
    detail = []
    if row.get("deployment_id"):
        detail.append(str(row["deployment_id"]))
    if row.get("health") and row.get("health") != "running":
        detail.append(f"health {row['health']}")
    reason = row.get("pause_reason") or row.get("paused_reason")
    if isinstance(reason, str) and reason:
        detail.append(f"paused: {reason}")
    if _count(row.get("position_count")) is not None:
        detail.append(f"{_count(row['position_count'])} positions")
    if _money(row.get("total_pnl")) is not None:
        detail.append(f"realised P&L {_money(row['total_pnl'])}")
    next_run = _when(row.get("next_run_at"))
    if next_run:
        detail.append(f"next run {next_run}")
    lines = ["- " + " · ".join(head)]
    if detail:
        lines.append("  " + " · ".join(detail))
    return lines + _warning_lines(row, indent="  ")


def deployments_view(envelope: dict) -> list[str] | None:
    """`keel deployments list`: one or two lines a deployment (name, state, version, age; its id, positions, next
    run) and any warning the service wrote for it."""
    rows = envelope.get("deployments")
    if not isinstance(rows, list):
        return None
    total = envelope.get("deployment_count")
    count = total if isinstance(total, int) and not isinstance(total, bool) else len(rows)
    body = [f"{count} deployment{'' if count == 1 else 's'}" + (":" if rows else ".")]
    for row in rows:
        if isinstance(row, dict):
            body += _deployment_lines(row)
    body += _rest_lines(envelope, {"deployments", "deployment_count"})
    return _finish(body, envelope)


# ── live monitor: one book, and all books ───────────────────────────────────────────────────────────────────────────


def _graduation_line(graduation: Any) -> str | None:
    """The go-live hand-off's state in its own counts: ready or not, the days and evaluations against what it
    needs."""
    if not isinstance(graduation, dict) or not isinstance(graduation.get("ready"), bool):
        return None
    if graduation["ready"]:
        since = _when(graduation.get("ready_since"))
        return "Go-live hand-off: ready" + (f" since {since}." if since else ".")
    criteria = graduation.get("criteria") if isinstance(graduation.get("criteria"), dict) else {}
    parts = []
    age = criteria.get("age") if isinstance(criteria.get("age"), dict) else {}
    if _count(age.get("days")) is not None and _count(age.get("required_days")) is not None:
        parts.append(f"{_count(age['days'])} of {_count(age['required_days'])} days")
    evals = criteria.get("evals") if isinstance(criteria.get("evals"), dict) else {}
    if _count(evals.get("count")) is not None and _count(evals.get("required")) is not None:
        parts.append(f"{_count(evals['count'])} of {_count(evals['required'])} evaluations")
    return "Go-live hand-off: not ready yet" + (f" ({', '.join(parts)})." if parts else ".")


#: The live monitor's keys a book view says in words of its own, or that only a chart or the JSON reads.
_BOOK_USED = frozenset(
    {
        "view",
        "label",
        "freshness",
        "data",
        "graduation",
        "graduation_means",
        "stats",
        "comparison",
        "next_run",
        "last_run",
        "book",
        "book_notes",
    }
)


def _book_view(envelope: dict) -> list[str]:
    data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
    head = [str(data.get("name") or envelope.get("run_id") or "This book")]
    if isinstance(envelope.get("label"), str) and envelope["label"]:
        head.append(envelope["label"])
    if data.get("deployed_version_string"):
        head.append(str(data["deployed_version_string"]))
    if isinstance(data.get("health"), str) and data["health"]:
        head.append(data["health"])
    body = [" · ".join(head)]
    ids = [
        x for x in (data.get("deployment_id"), data.get("strategy_id")) if isinstance(x, str) and x
    ]
    if ids:
        body.append(" · ".join(ids))
    for key in ("next_run", "last_run"):
        text = envelope.get(key, {}).get("text") if isinstance(envelope.get(key), dict) else None
        if isinstance(text, str) and text:
            body.append(text)
    grad = _graduation_line(envelope.get("graduation"))
    if grad:
        body.append(grad)
    notes = [n for n in envelope.get("book_notes") or [] if isinstance(n, str) and n]
    if notes:
        body += ["", *notes]
    warnings = _warning_lines(data, indent="")
    if warnings:
        body += ["", *warnings]
    freshness = envelope.get("freshness")
    if isinstance(freshness, dict) and isinstance(freshness.get("note"), str):
        body += ["", freshness["note"]]
    rest = _rest_lines(envelope, set(_BOOK_USED))
    if rest:
        body += ["", *rest]
    return body


def _book_row_lines(row: dict) -> list[str]:
    head = [str(row.get("name") or row.get("deployment_id") or "A book")]
    if row.get("status"):
        head.append(str(row["status"]))
    if row.get("deployed_version_string"):
        head.append(str(row["deployed_version_string"]))
    ret = row.get("book_return") if isinstance(row.get("book_return"), dict) else None
    money = []
    if ret is not None:
        # D-09: one rule on every surface (``_paper_pnl``): not yet measured until a mark after the start, then the
        # P&L including open positions, labelled.
        from ._paper_pnl import PNL_LABEL, book_return_measure

        measure = book_return_measure(row) or {}
        if measure.get("measured"):
            value, start = _money(ret.get("account_value")), _money(ret.get("starting_capital"))
            if value:
                money.append(f"value {value}" + (f" from {start}" if start else ""))
            figure = measure["pnl_including_open"]
            pct = _pct(measure.get("return_pct_including_open"))
            money.append(
                f"{PNL_LABEL} {'-' if figure < 0 else '+'}${abs(figure):,.2f}"
                + (f" ({pct})" if pct else "")
            )
        else:
            money.append(f"{PNL_LABEL} not yet measured")
    elif _money(row.get("total_pnl")) is not None:
        money.append(f"realised P&L {_money(row['total_pnl'])}")
    head += money
    if _count(row.get("position_count")) is not None:
        head.append(f"{_count(row['position_count'])} positions")
    lines = ["- " + " · ".join(head)]
    detail = [x for x in (row.get("deployment_id"), row.get("age")) if isinstance(x, str) and x]
    if detail:
        lines.append("  " + " · ".join(detail))
    return lines


def _section_lines(label: str, section: Any) -> list[str]:
    """One portfolio section (paper or live): its totals as served, then each book."""
    if not isinstance(section, dict):
        return []
    rows = section.get("deployments")
    if not isinstance(rows, list):
        return []
    head = [label]
    active, total = _count(section.get("active_count")), _count(section.get("total_count"))
    if active is not None and total is not None:
        head.append(f"{active} of {total} running")
    for key, words in (
        ("total_account_value", "value"),
        ("total_realized_pnl", "realised"),
        ("total_unrealized_pnl", "open"),
        ("total_funding", "funding"),
        ("total_fees", "fees"),
    ):
        if _money(section.get(key)) is not None:
            head.append(f"{words} {_money(section[key])}")
    lines = [" · ".join(head)]
    for row in rows:
        if isinstance(row, dict):
            lines += _book_row_lines(row)
    return lines


def _portfolio_view(envelope: dict) -> list[str]:
    from .live_monitor import _PENDING_WORDS

    body: list[str] = []
    paper_only = isinstance(envelope.get("portfolio_note"), str)
    if paper_only:
        body.append("No live account: every book here is a paper book (simulated).")
    paper_label = (
        envelope.get("paper_label") if isinstance(envelope.get("paper_label"), str) else "Paper"
    )
    paper = _section_lines(paper_label, envelope.get("paper"))
    if paper:
        body += paper
    data = envelope.get("data")
    live = _section_lines("Live", data)
    if live:
        body += ([""] if body else []) + live
    elif not paper_only and isinstance(data, dict) and data.get("return_quality") == "unavailable":
        codes = [c for c in data.get("reason_codes") or [] if isinstance(c, str)]
        why = "; ".join(_PENDING_WORDS.get(c, c) for c in codes)
        body += ([""] if body else []) + [
            f"Live: not measured yet ({why})." if why else "Live: not measured yet."
        ]
    means = envelope.get("total_pnl_means")
    if isinstance(means, str) and means:
        body += [
            "",
            "Realised P&L counts closed trades only; the return includes open positions and costs.",
        ]
    freshness = envelope.get("freshness")
    if isinstance(freshness, dict) and isinstance(freshness.get("note"), str):
        body += ["", freshness["note"]]
    used = {
        "view",
        "portfolio_note",
        "paper_label",
        "paper",
        "paper_unavailable",
        "data",
        "freshness",
        "total_pnl_means",
    }
    unavailable = envelope.get("paper_unavailable")
    if isinstance(unavailable, str) and unavailable:
        body += ["", unavailable]
    rest = _rest_lines(envelope, used)
    if rest:
        body += ["", *rest]
    return body


def live_monitor_view(envelope: dict) -> list[str] | None:
    """`keel live monitor`: all books (the portfolio), one book's overview, or one of its other views (positions,
    trades, orders, executions, weights and their history, equity, P&L, stats, funding; F184). A view it cannot say
    answers ``None`` and prints as before."""
    view = envelope.get("view")
    if view == "portfolio":
        return _finish(_portfolio_view(envelope), envelope)
    if view == "overview":
        return _finish(_book_view(envelope), envelope)
    if view in _LIVE_VIEWS:
        body = _live_view(envelope, view)
        return None if body is None else _finish(body, envelope)
    return None


# ── live monitor: a book's other views (F184) ──────────────────────────────────────────────────────────────────────
#
# Positions, trades, orders, executions, weights, their history, equity, P&L, stats and funding printed their `data`
# as indented JSON (the walk's `--view positions` ran to 70 lines for four positions). Each view below says its rows
# one line each, in the answer's own numbers, then the answer's freshness note; every field stays behind
# `--format json`. Rows past :data:`ROWS_SHOWN` are counted, not printed.

#: The rows of a long list a view prints (the newest, in the order served); the rest are counted.
ROWS_SHOWN = 10


def _signed(value: Any) -> str | None:
    """Money with its sign always said (a P&L): ``+$132.10``, ``-$54.43``."""
    n = _num(value)
    if n is None:
        return None
    return f"-${-n:,.2f}" if n < 0 else f"+${n:,.2f}"


def _price(value: Any) -> str | None:
    """A price: cents at a dollar or more, four significant digits under one (``$0.5349``)."""
    n = _num(value)
    if n is None:
        return None
    return f"${n:,.2f}" if abs(n) >= 1 else f"${n:.4g}"


def _rate(value: Any) -> str | None:
    """A rate in percent, unsigned (a win rate, a fill rate): ``56.0%``."""
    n = _num(value)
    return None if n is None else f"{n:.1f}%"


def _weight(value: Any) -> str | None:
    """A target weight as served, signed (``+0.25``, ``-0.25``)."""
    n = _num(value)
    return None if n is None else f"{n:+g}"


def _paper_facts(envelope: dict) -> dict:
    """A paper book's name, version, clock and next run, as the answer carries them for its card (``render.paper``,
    the route's own row); empty for a live book."""
    render = envelope.get("render")
    paper = render.get("paper") if isinstance(render, dict) else None
    return paper if isinstance(paper, dict) else {}


def _view_head(envelope: dict, what: str) -> list[str]:
    """``<name> · <label> · <what>`` and, under it, the book's id."""
    name = _paper_facts(envelope).get("name")
    run_id = envelope.get("run_id")
    head = [str(name or run_id or "This book")]
    if isinstance(envelope.get("label"), str) and envelope["label"]:
        head.append(envelope["label"])
    head.append(what)
    lines = [" · ".join(head)]
    if name and isinstance(run_id, str) and run_id:
        lines.append(run_id)
    return lines


def _more_line(rows: list, total: int | None = None, *, what: str) -> list[str]:
    """The count of rows not printed, when some are not."""
    total = total if isinstance(total, int) and not isinstance(total, bool) else len(rows)
    hidden = total - min(len(rows), ROWS_SHOWN)
    return [f"{hidden:,} more {what} in the JSON."] if hidden > 0 else []


def _positions_lines(data: dict) -> list[str]:
    if "perp_positions" not in data and "account_value" not in data:
        return []  # a shape this view does not know prints as before
    rows = [p for p in data.get("perp_positions") or [] if isinstance(p, dict)]
    margin = data.get("margin_summary") if isinstance(data.get("margin_summary"), dict) else {}
    head = []
    if _money(data.get("account_value")) is not None:
        head.append(f"Account value {_money(data['account_value'])}")
    head.append(f"{len(rows)} open position{'' if len(rows) == 1 else 's'}")
    if _money(margin.get("total_ntl_pos")) is not None:
        head.append(f"notional {_money(margin['total_ntl_pos'])}")
    if _money(margin.get("total_margin_used")) is not None:
        head.append(f"margin used {_money(margin['total_margin_used'])}")
    lines = [" · ".join(head)]
    for row in rows[:ROWS_SHOWN]:
        line = f"- {row.get('symbol')} {str(row.get('side') or '').lower()} {_count(row.get('size')) or ''}".rstrip()
        if _price(row.get("entry_price")):
            line += f" at {_price(row['entry_price'])}"
        parts = [line]
        if _signed(row.get("unrealized_pnl")):
            parts.append(f"open P&L {_signed(row['unrealized_pnl'])}")
        if _num(row.get("leverage")) is not None:
            parts.append(f"{_count(row['leverage'])}x")
        if _price(row.get("liquidation_price")):
            parts.append(f"liquidation {_price(row['liquidation_price'])}")
        if isinstance(row.get("dex"), str) and row["dex"]:
            parts.append(f"on {row['dex']}")
        lines.append(" · ".join(parts))
    lines += _more_line(rows, what="positions")
    spot = [b for b in data.get("spot_balances") or [] if isinstance(b, dict)]
    if spot:
        lines.append("Spot balances:")
        for row in spot[:ROWS_SHOWN]:
            line = f"- {row.get('coin')} {_count(row.get('total')) or ''}".rstrip()
            if _num(row.get("hold")):
                line += f" ({_count(row['hold'])} on hold)"
            lines.append(line)
    return lines


def _trade_line(row: dict) -> str:
    parts = [_when(row.get("trade_time")) or ""]
    deal = f"{row.get('symbol')} {str(row.get('side') or '').lower()} {_count(row.get('quantity')) or ''}".rstrip()
    if _price(row.get("price")):
        deal += f" at {_price(row['price'])}"
    parts.append(deal)
    if _money(row.get("notional")) is not None:
        parts.append(_money(row["notional"]))
    if _money(row.get("fee")) is not None:
        parts.append(f"fee {_money(row['fee'])}")
    if _signed(row.get("closed_pnl")) is not None:
        parts.append(f"closed P&L {_signed(row['closed_pnl'])}")
    if _num(row.get("slippage_bps")) is not None:
        parts.append(f"slippage {_num(row['slippage_bps']):.1f} bp")
    return "- " + " · ".join(p for p in parts if p)


def _page_command(envelope: dict, view: str, cursor: Any) -> str | None:
    """The command that reads the next page of a paged view, from the cursor the answer carries."""
    from ._research_commands import cli_call

    if not isinstance(cursor, str) or not cursor or not isinstance(envelope.get("run_id"), str):
        return None
    return cli_call(
        "keel_live_monitor",
        {"deployment_id": envelope["run_id"], "view": view, "cursor": cursor},
    )


def _trades_lines(envelope: dict, data: Any) -> list[str]:
    rows = data.get("data") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return []
    rows = [r for r in rows if isinstance(r, dict)]
    lines = [f"{len(rows)} trade{'' if len(rows) == 1 else 's'}" + (":" if rows else ".")]
    lines += [_trade_line(r) for r in rows[:ROWS_SHOWN]]
    lines += _more_line(rows, what="trades")
    page = data.get("pagination") if isinstance(data, dict) else None
    if isinstance(page, dict) and page.get("has_more"):
        command = _page_command(envelope, "trades", page.get("cursor"))
        lines.append(f"next page: {command}" if command else "More trades than these.")
    return lines


def _orders_lines(data: Any) -> list[str]:
    if not isinstance(data, list):
        return []
    rows = [r for r in data if isinstance(r, dict)]
    lines = [f"{len(rows)} order{'' if len(rows) == 1 else 's'}" + (":" if rows else ".")]
    for row in rows[:ROWS_SHOWN]:
        deal = f"{row.get('symbol')} {str(row.get('side') or '').lower()} {_count(row.get('quantity')) or ''}".rstrip()
        if row.get("order_type"):
            deal += f" {str(row['order_type']).lower()}"
        if _price(row.get("limit_price")):
            deal += f" at {_price(row['limit_price'])}"
        parts = [_when(row.get("submit_time")) or "", deal, str(row.get("status") or "").lower()]
        if isinstance(row.get("reject_reason"), str) and row["reject_reason"]:
            parts.append(f"rejected: {row['reject_reason']}")
        lines.append("- " + " · ".join(p for p in parts if p))
    lines += _more_line(rows, what="orders")
    return lines


def _executions_lines(data: Any) -> list[str]:
    from keel.output import format_execution_rows, is_execution_rows

    if not is_execution_rows(data):
        return ["No runs recorded yet."] if data == [] else []
    lines = [f"{len(data)} run{'' if len(data) == 1 else 's'}, each an evaluation and its orders:"]
    lines += format_execution_rows(data[:ROWS_SHOWN]).split("\n")
    lines += _more_line(data, what="runs")
    return lines


def _weights_lines(data: dict) -> list[str]:
    if not isinstance(data.get("weights"), list):
        return []
    rows = [w for w in data.get("weights") or [] if isinstance(w, dict)]
    at = _when(data.get("as_of_time"))
    lines = [
        f"Target weights{f' as of {at}' if at else ''}: {len(rows)} coin{'' if len(rows) == 1 else 's'}."
    ]
    if isinstance(data.get("signal_run_id"), str):
        lines.append(f"From signal run {data['signal_run_id']}.")
    for row in rows:
        lines.append(f"- {row.get('symbol')} {_weight(row.get('weight')) or ''}".rstrip())
    return lines


def _weights_history_lines(data: dict) -> list[str]:
    if not isinstance(data.get("points"), list):
        return []
    points = [p for p in data.get("points") or [] if isinstance(p, dict)]
    total = data.get("total_count")
    n = total if isinstance(total, int) and not isinstance(total, bool) else len(points)
    lines = [f"{n:,} target{'' if n == 1 else 's'} recorded" + (":" if points else ".")]
    for point in points[-ROWS_SHOWN:]:
        weights = point.get("weights") if isinstance(point.get("weights"), dict) else {}
        said = ", ".join(f"{coin} {_weight(w) or w}" for coin, w in weights.items()) or "all cash"
        lines.append(f"- {_when(point.get('timestamp')) or point.get('timestamp')}: {said}")
    lines += _more_line(points, total, what="targets")
    return lines


def _equity_lines(data: dict) -> list[str]:
    if not any(k in data for k in ("current_value", "baseline_value", "points")):
        return []
    head = []
    for key, words in (
        ("current_value", "Value now"),
        ("baseline_value", "baseline"),
        ("initial_deposit", "deposited"),
    ):
        if _money(data.get(key)) is not None:
            head.append(f"{words} {_money(data[key])}")
    lines = [" · ".join(head)] if head else []
    points = [p for p in data.get("points") or [] if isinstance(p, dict)]
    if points:
        lines.append(
            f"{len(points)} point{'' if len(points) == 1 else 's'}"
            + (f", the last {ROWS_SHOWN}:" if len(points) > ROWS_SHOWN else ":")
        )
    for point in points[-ROWS_SHOWN:]:
        parts = [_when(point.get("timestamp")) or "", _money(point.get("equity")) or ""]
        if _signed(point.get("pnl")) is not None:
            parts.append(f"P&L {_signed(point['pnl'])}")
        if _pct(point.get("twr_pct")) is not None:
            parts.append(f"return {_pct(point['twr_pct'])}")
        if _signed(point.get("flow")) is not None:
            parts.append(f"flow {_signed(point['flow'])}")
        lines.append("- " + " · ".join(p for p in parts if p))
    fresh = data.get("money_freshness") if isinstance(data.get("money_freshness"), dict) else {}
    if fresh.get("state"):
        through = _when(fresh.get("synced_through"))
        lines.append(
            f"Money: {_label(str(fresh['state'])).lower()}"
            + (f", synced through {through}." if through else ".")
        )
    return lines


def _pnl_lines(data: dict) -> list[str]:
    from .live_monitor import _PENDING_WORDS

    if str(data.get("contract_version") or "").startswith("account_performance"):
        points = [p for p in data.get("points") or [] if isinstance(p, dict)]
        if data.get("return_quality") == "unavailable" or not points:
            codes = [c for c in data.get("reason_codes") or [] if isinstance(c, str)]
            why = "; ".join(_PENDING_WORDS.get(c, _label(c)) for c in codes)
            return [f"Return: not measured yet ({why})." if why else "Return: not measured yet."]
        pct = data.get("exact_twr_pct")
        pct = pct if _num(pct) is not None else data.get("estimated_return_pct")
        lines = [
            f"Return: {_pct(pct) or 'not stated'} ({_label(str(data.get('return_quality')))})."
        ]
        for point in points[-ROWS_SHOWN:]:
            parts = [
                _when(point.get("observed_at")) or "",
                f"value {_money(point.get('value'))}" if _money(point.get("value")) else "",
            ]
            if _signed(point.get("pnl")) is not None:
                parts.append(f"P&L {_signed(point['pnl'])}")
            if _pct(point.get("return_pct")) is not None:
                parts.append(f"return {_pct(point['return_pct'])}")
            lines.append("- " + " · ".join(p for p in parts if p))
        lines += _more_line(points, what="points")
        return lines
    if not isinstance(data.get("points"), list):
        return []
    points = [p for p in data["points"] if isinstance(p, dict)]
    lines = [
        f"Daily P&L, {len(points)} day{'' if len(points) == 1 else 's'}" + (":" if points else ".")
    ]
    for point in points[-ROWS_SHOWN:]:
        parts = [str(point.get("date") or "")]
        for key, words in (("net", "net"), ("realized_pnl", "realised"), ("funding", "funding")):
            if _signed(point.get(key)) is not None:
                parts.append(f"{words} {_signed(point[key])}")
        if _money(point.get("fees")) is not None:
            parts.append(f"fees {_money(point['fees'])}")
        lines.append("- " + " · ".join(p for p in parts if p))
    lines += _more_line(points, what="days")
    return lines


#: The stats a view says, each line's keys in order: (key, words, how to say the number).
_STATS_LINES: tuple[tuple[tuple[str, str, Callable[[Any], str | None]], ...], ...] = (
    (
        ("total_return_pct", "Return", _pct),
        ("sharpe", "Sharpe", _count),
        ("sortino", "Sortino", _count),
        ("max_drawdown_pct", "max drawdown", _pct),
        ("max_drawdown_duration_days", "longest drawdown (days)", _count),
        ("current_drawdown_pct", "drawdown now", _pct),
    ),
    (
        ("net_pnl", "Net P&L", _signed),
        ("total_realized_pnl", "realised", _signed),
        ("total_fees", "fees", _money),
        ("total_funding", "funding", _signed),
        ("today_pnl", "today", _signed),
        ("today_flows", "today's flows", _signed),
    ),
    (
        ("total_trades", "Trades", _count),
        ("trade_count_winning", "winning", _count),
        ("trade_count_losing", "losing", _count),
        ("win_rate_pct", "win rate", _rate),
        ("profit_factor", "profit factor", _count),
        ("fee_trade_count", "trades with a fee", _count),
    ),
    (
        ("total_orders", "Orders", _count),
        ("order_fill_rate_pct", "filled", _rate),
        ("rejected_orders", "rejected", _count),
        ("cancelled_orders", "cancelled", _count),
        ("skipped_min_notional_orders", "skipped under the minimum order", _count),
        ("skipped_below_min_trade_sessions", "bars skipped under the minimum trade", _count),
    ),
    (
        ("eval_success_rate_pct", "Evaluations succeeded", _rate),
        ("avg_execution_latency_s", "average latency (s)", _count),
    ),
)
#: Stats said by the slippage line (``keel.output``'s one renderer of a slippage with its lane and population).
_SLIPPAGE_KEYS = ("avg_slippage_bps", "avg_slippage_lane", "slippage_measured_sessions")


def _stats_lines(data: dict) -> list[str]:
    from keel.output import render_field

    known = {key for row in _STATS_LINES for key, _, _ in row}
    if not known & set(data):
        return []
    lines, used = [], set(_SLIPPAGE_KEYS)
    for row in _STATS_LINES:
        parts = []
        for key, words, say in row:
            used.add(key)
            said = say(data.get(key))
            if said is not None:
                parts.append(f"{words} {said}")
        if parts:
            lines.append(" · ".join(parts))
    if "avg_slippage_bps" in data:
        lines.append(
            f"Slippage: {render_field('avg_slippage_bps', data['avg_slippage_bps'], data)}"
        )
    lines += _rest_lines(data, used)
    return lines


def _funding_lines(data: dict) -> list[str]:
    if "events" not in data and "total_funding" not in data:
        return []
    events = [e for e in data.get("events") or [] if isinstance(e, dict)]
    head = f"Funding {_signed(data.get('total_funding')) or 'not stated'} over {len(events)} payment{'' if len(events) == 1 else 's'}"
    by_symbol = data.get("total_by_symbol") if isinstance(data.get("total_by_symbol"), dict) else {}
    said = ", ".join(
        f"{coin} {_signed(v)}" for coin, v in by_symbol.items() if _signed(v) is not None
    )
    lines = [head + (f": {said}." if said else ".")]
    for event in events[-ROWS_SHOWN:]:
        parts = [_when(event.get("event_time")) or ""]
        held = f"{event.get('symbol')} {str(event.get('position_side') or '').lower()} {_count(event.get('position_size')) or ''}".rstrip()
        parts.append(held)
        if _num(event.get("funding_rate")) is not None:
            parts.append(f"rate {_num(event['funding_rate']):.4%}")
        if _signed(event.get("payment_amount")) is not None:
            parts.append(_signed(event["payment_amount"]))
        lines.append("- " + " · ".join(p for p in parts if p))
    lines += _more_line(events, what="payments")
    return lines


#: Each per-book view's words for its head line, and how its `data` reads.
_LIVE_VIEWS: dict[str, tuple[str, Callable[[dict, Any], list[str]]]] = {
    "positions": (
        "positions",
        lambda env, data: _positions_lines(data) if isinstance(data, dict) else [],
    ),
    "trades": ("trades", _trades_lines),
    "orders": ("orders", lambda env, data: _orders_lines(data)),
    "executions": ("runs", lambda env, data: _executions_lines(data)),
    "weights": (
        "target weights",
        lambda env, data: _weights_lines(data) if isinstance(data, dict) else [],
    ),
    "weights-history": (
        "target weights over time",
        lambda env, data: _weights_history_lines(data) if isinstance(data, dict) else [],
    ),
    "equity": ("equity", lambda env, data: _equity_lines(data) if isinstance(data, dict) else []),
    "pnl": ("P&L", lambda env, data: _pnl_lines(data) if isinstance(data, dict) else []),
    "stats": ("stats", lambda env, data: _stats_lines(data) if isinstance(data, dict) else []),
    "funding": (
        "funding",
        lambda env, data: _funding_lines(data) if isinstance(data, dict) else [],
    ),
}


def _live_view(envelope: dict, view: str) -> list[str] | None:
    """One book's ``view``: its head, its rows in words, the next run for a paper book, the freshness note."""
    what, lines_of = _LIVE_VIEWS[view]
    rows = lines_of(envelope, envelope.get("data"))
    if not rows:
        return None
    body = [*_view_head(envelope, what), "", *rows]
    next_run = _paper_facts(envelope).get("next_run")
    if isinstance(next_run, str) and next_run:
        body.append(f"Next run: {next_run}.")
    freshness = envelope.get("freshness")
    if isinstance(freshness, dict) and isinstance(freshness.get("note"), str):
        body += ["", freshness["note"]]
    rest = _rest_lines(envelope, {"view", "label", "freshness", "data"})
    if rest:
        body += ["", *rest]
    return body


# ── overview (and find's overview question) ─────────────────────────────────────────────────────────────────────────

#: What each attention code means, in words (``libs/research/db/overview.py`` ``ATTENTION``).
ATTENTION_WORDS = {
    "paused": "paused",
    "missed_runs": "missed runs",
    "idle_pause_due": "an idle pause is due",
    "gap_outside_band": "its gap to its test is outside the band",
    "terms_due": "terms are due",
    "newer_version": "a newer version is saved",
}

#: Meter units in words (the plan's own words, ``keel plan status``).
UNIT_WORDS = {
    "backtest_runs": "backtest runs",
    "backtest_compute_seconds": "backtest compute seconds",
    "research_studies": "studies",
    "paper_strategies_max": "paper books",
    "live_strategies_max": "live books",
    "screeners_max": "saved screens",
    "screeners_live_max": "auto-refreshing screens",
    "screeners_published_max": "public screens",
    "screeners_private_max": "private auto-refreshing screens",
}


def _work_row_lines(row: dict) -> list[str]:
    """One job: what it is, its id, how it stands and when it was asked for, then the command for each next step."""
    effect = row.get("effect")
    ref = (effect.get("id") if isinstance(effect, dict) else None) or row.get("order_id")
    head = [_label(str(row.get("type") or "job")), str(ref or "no id yet")]
    if row.get("work_state"):
        head.append(_label(str(row["work_state"])))
    if row.get("payment_state") and row.get("funding") != "plan":
        head.append(f"payment {_label(str(row['payment_state']))}")
    at = _when(row.get("created_at"))
    if at:
        head.append(at)
    term = row.get("term")
    ends = _when(term.get("paid_through")) if isinstance(term, dict) else None
    if ends:
        head.append(f"paid through {ends}")
    return ["- " + " \u00b7 ".join(head), *_command_lines(row.get("next"), indent="    ")]


def _work_lines(work: Any) -> list[str]:
    """Open work (``_work.open_work``, ``keel work``, ``keel find --question work``): the jobs, then what ends soon."""
    if not isinstance(work, dict):
        return []
    if work.get("not_read"):
        return [str(work.get("words"))]
    rows = work.get("cards") if isinstance(work.get("cards"), list) else work.get("items")
    lines = [line for row in rows or [] for line in _work_row_lines(row)]
    for fact in work.get("expiring") or []:
        what = "API key" if fact.get("kind") == "key" else "paper run"
        lines.append(
            f"- {what} {fact.get('name') or fact.get('id')} ends {_when(fact.get('ends_at'))}"
        )
    return lines


def work_view(envelope: dict) -> list[str] | None:
    """`keel work` and `keel find --question work`."""
    if envelope.get("question") != "work":
        return None
    body = ["Work:", *_work_lines(envelope)]
    if len(body) == 1:
        body = ["Nothing is running or waiting."]
    command = _command(envelope.get("next"))
    if command:
        body.append(f"next page: {command}")
    return _finish(body, envelope)


def _open_work_lines(work: Any) -> list[str]:
    lines = _work_lines(work)
    if not lines or work.get("not_read"):
        return lines
    total = work.get("total")
    return [f"Open work: {total}." if total else "Ending soon:", *lines]


def _running_lines(running: Any) -> list[str]:
    if not isinstance(running, dict):
        return []
    total = running.get("total")
    if not isinstance(total, int) or isinstance(total, bool):
        return []
    if total == 0:
        return ["Running: no paper or live book."]
    head = f"Running: {total} book{'' if total == 1 else 's'}"
    parts = [
        f"{_count(running.get(k))} {k}"
        for k in ("paper", "live")
        if _count(running.get(k)) is not None
    ]
    if parts:
        head += " (" + ", ".join(parts) + ")"
    attention = running.get("needing_attention")
    if isinstance(attention, int) and attention:
        head += f"; {attention} need{'s' if attention == 1 else ''} attention"
    lines = [head + "."]
    if running.get("money") not in (None, "served"):
        lines.append("Values and returns were not read for these books.")
    gap_words = running.get("gap_words") if isinstance(running.get("gap_words"), dict) else {}
    said: list[str] = []
    for book in running.get("books") or []:
        if not isinstance(book, dict):
            continue
        head_parts = [str(book.get("name") or book.get("ref") or "A book")]
        if book.get("mode"):
            head_parts.append(str(book["mode"]))
        version = book.get("version")
        if version:
            newest = book.get("newest")
            head_parts.append(
                f"{version} (newest {newest})" if newest and newest != version else str(version)
            )
        value, capital = _money(book.get("value")), _money(book.get("capital"))
        if value:
            pct = _pct(book.get("return_pct"))
            head_parts.append(
                f"value {value}"
                + (f" from {capital}" if capital else "")
                + (f" ({pct})" if pct else "")
            )
        if isinstance(book.get("age"), str) and book["age"]:
            head_parts.append(f"{book['age']} old")
        lines.append("- " + " · ".join(head_parts))
        detail = [str(book["ref"])] if book.get("ref") else []
        if book.get("status") and book.get("status") != "RUNNING":
            detail.append(str(book["status"]).lower())
        if isinstance(book.get("holding"), str) and book["holding"]:
            detail.append(book["holding"])
        gap = _num(book.get("gap_bps"))
        if gap is not None:
            detail.append(f"gap to its test {gap:+.1f} bp")
        if isinstance(book.get("rank"), str) and book["rank"]:
            detail.append(book["rank"])
        if detail:
            lines.append("  " + " · ".join(detail))
        attention = [ATTENTION_WORDS.get(a, _label(str(a))) for a in book.get("attention") or []]
        if attention:
            lines.append("  Needs attention: " + "; ".join(attention) + ".")
        if isinstance(book.get("pause_reason"), str) and book["pause_reason"]:
            lines.append(f"  Paused: {book['pause_reason']}")
        why = book.get("gap_why")
        if isinstance(why, str) and isinstance(gap_words.get(why), str) and why not in said:
            said.append(why)
        lines += _command_lines(book.get("more"), indent="  ")
    for why in said:
        lines.append(gap_words[why])
    more = running.get("more")
    if isinstance(more, dict) and _count(more.get("count")):
        command = _command(more.get("list"))
        lines.append(f"{_count(more['count'])} more" + (f": {command}" if command else "."))
    return lines


def _member_names(node: Any, out: list[str]) -> None:
    if isinstance(node, dict):
        for member in node.get("members") or []:
            if isinstance(member, dict) and member.get("name") and member["name"] not in out:
                out.append(str(member["name"]))
        for key in ("sittings", "shapes"):
            for child in node.get(key) or []:
                _member_names(child, out)


def _folded_lines(folded: Any) -> list[str]:
    if not isinstance(folded, dict) or not isinstance(folded.get("total"), int):
        return []
    total = folded["total"]
    if total == 0:
        return []
    lines = [f"Other strategies: {total}, by stage:"]
    for stage in folded.get("stages") or []:
        if not isinstance(stage, dict):
            continue
        names: list[str] = []
        _member_names(stage, names)
        line = f"- {_label(str(stage.get('stage') or 'other'))}: {_count(stage.get('count')) or 0}"
        if names:
            line += " (" + ", ".join(names) + ")"
        lines.append(line)
    return lines


def _had_lines(had: Any) -> list[str]:
    if not isinstance(had, dict) or not had.get("total"):
        return []
    lines = [f"Had a book, none running now: {_count(had['total'])}"]
    for item in had.get("items") or []:
        if isinstance(item, dict):
            parts = [str(item.get("name") or item.get("ref"))]
            if item.get("ref"):
                parts.append(str(item["ref"]))
            if item.get("ended"):
                parts.append(f"ended {item['ended']}")
            lines.append("- " + " · ".join(parts))
    return lines


def _record_row(kind: str, row: dict) -> str:
    head = kind
    if row.get("choice"):
        head += f" ({_label(str(row['choice']))})"
    if row.get("about"):
        head += f" about {row['about']}"
    fact = row.get("fact")
    words = f"{head}: {fact}" if isinstance(fact, str) and fact else head
    extra = [str(row["ref"])] if row.get("ref") else []
    if row.get("due"):
        extra.append(f"due {row['due']}")
    if row.get("next_on"):
        extra.append(f"next review {_day(row['next_on']) or row['next_on']}")
    return f"- {words}" + (f" ({', '.join(extra)})" if extra else "")


#: The record lists an overview carries, each list's name and the kind of one record in it.
_RECORD_LISTS = (
    ("open_records", "terms", "terms"),
    ("open_records", "hypotheses", "hypothesis"),
    ("open_records", "reviews_due", "review due"),
    ("newest_records", "decisions", "decision"),
    ("newest_records", "findings", "finding"),
)


def _records_lines(envelope: dict) -> list[str]:
    lines = []
    for block, name, kind in _RECORD_LISTS:
        group = envelope.get(block, {}).get(name) if isinstance(envelope.get(block), dict) else None
        if not isinstance(group, dict):
            continue
        for row in group.get("items") or []:
            if isinstance(row, dict):
                lines.append(_record_row(kind, row))
        shown = len(group.get("items") or [])
        total = group.get("total")
        if isinstance(total, int) and total > shown:
            lines.append(f"  {total - shown} more {_label(name)}")
    return (["Records:"] + lines) if lines else ["Records: none open, no decision or finding yet."]


def _value_words(value: Any) -> str:
    if isinstance(value, dict):
        if value.get("cut") is True:
            return "(long: read it by its record)"
        parts = [f"{_label(str(k))} {_words(v) or '…'}" for k, v in value.items()]
        return ", ".join(parts)
    return _words(value) or "…"


def _preference_lines(envelope: dict) -> list[str]:
    prefs = envelope.get("preferences")
    if isinstance(prefs, list) and prefs:
        lines = ["Preferences:"]
        for pref in prefs:
            if isinstance(pref, dict):
                line = f"- {pref.get('name')}"
                if "value" in pref:
                    line += f": {_value_words(pref['value'])}"
                if pref.get("applied") is False:
                    line += " (saved; Keel does not apply it today)"
                lines.append(line)
        return lines
    none = envelope.get("preferences_none")
    return [none] if isinstance(none, str) and none else ["Preferences: none saved."]


def _meter_lines(meters: Any) -> list[str]:
    if not isinstance(meters, list) or not meters:
        return []
    lines = ["Left on the plan:"]
    for meter in meters:
        if not isinstance(meter, dict):
            continue
        if "unit" not in meter:
            if isinstance(meter.get("read"), str) and _count(meter.get("count")):
                lines.append(f"- {_count(meter['count'])} meters, each read by {meter['read']}")
            continue
        unit = UNIT_WORDS.get(str(meter.get("unit")), _label(str(meter.get("unit"))))
        left, limit = _count(meter.get("left")), _count(meter.get("limit"))
        if left is None:
            continue
        line = f"- {unit}: {left} of {limit}" if limit is not None else f"- {unit}: {left}"
        resets = _day(meter.get("resets_at"))
        if resets:
            line += f" (resets {resets})"
        lines.append(line)
    return lines if len(lines) > 1 else []


def _changed_lines(changed: Any) -> list[str]:
    if not isinstance(changed, dict):
        return []
    since = changed.get("since") if isinstance(changed.get("since"), dict) else {}
    applied = since.get("applied")
    events = [e for e in changed.get("events") or [] if isinstance(e, dict)]
    if applied == "nothing_yet" or not events:
        return ["Changes: none recorded yet."]
    if applied == "given":
        head = f"Changed since {_when(since.get('given')) or since.get('given')}:"
    else:
        head = "Newest change:"
    lines = [head]
    for event in events:
        parts = [_when(event.get("at")) or "", str(event.get("what") or "")]
        if event.get("name"):
            parts.append(str(event["name"]))
        if event.get("ref"):
            parts.append(str(event["ref"]))
        lines.append("- " + " · ".join(p for p in parts if p))
    more = changed.get("more")
    if isinstance(more, dict) and _count(more.get("count")):
        lines.append(f"  {_count(more['count'])} more")
    return lines


#: The overview's keys the view says (``keel.overview/1``); any other key that reads as words follows them.
_OVERVIEW_USED = frozenset(
    {
        "schema",
        "as_of",
        "max_bytes",
        "running",
        "open_work",
        "had_a_book",
        "folded",
        "open_records",
        "newest_records",
        "preferences",
        "preferences_none",
        "meters",
        "changed",
        "trimmed",
        "truncated",
        "question",
    }
)


def overview_body(envelope: dict) -> list[str]:
    """The account in one read, as a person reads it: the running books first, with their value, age and what needs
    attention; what has had a book; the other strategies by stage; records; preferences; what is left; the newest
    change."""
    body: list[str] = []
    when = _when(envelope.get("as_of"))
    body.append(f"Your Keel account{f' as of {when}' if when else ''}.")
    for section in (
        _running_lines(envelope.get("running")),
        _open_work_lines(envelope.get("open_work")),
        _had_lines(envelope.get("had_a_book")),
        _folded_lines(envelope.get("folded")),
        _records_lines(envelope),
        _preference_lines(envelope),
        _meter_lines(envelope.get("meters")),
        _changed_lines(envelope.get("changed")),
    ):
        if section:
            body += ["", *section]
    trimmed = envelope.get("trimmed")
    if isinstance(trimmed, dict) and isinstance(trimmed.get("words"), str):
        body += ["", trimmed["words"]]
    rest = _rest_lines(envelope, set(_OVERVIEW_USED))
    if rest:
        body += ["", *rest]
    return body


def overview_view(envelope: dict) -> list[str] | None:
    if envelope.get("schema") != "keel.overview/1":
        return None
    return _finish(overview_body(envelope), envelope)


# ── find ────────────────────────────────────────────────────────────────────────────────────────────────────────────

#: A card's keys its first line says, and those no line says (the JSON keeps them): a shape hash, the family id and
#: the sitting are what a `where` filter takes, never what a person reads.
_CARD_HEAD = ("name", "what", "kind", "ref", "at")
_CARD_QUIET = frozenset({"shape", "family", "sitting", "type", "record_kind"})
#: A served code (``on_paper``, ``top_volume``) read as words; an id holds digits and never matches.
_CODE = re.compile(r"[a-z]+(?:_[a-z]+)+")


def _record_card_lines(card: dict, record: dict) -> list[str]:
    """A record's card (`keel get rec_…`, F185): the record's kind and choice, what it is about and when, then its
    fact and what it rests on, in the record's own words."""
    head = [str(record.get("record_id") or card.get("ref") or "A record"), "record"]
    for key in ("kind", "choice"):
        if isinstance(record.get(key), str) and record[key]:
            head.append(_label(record[key]))
    about = record.get("about")
    if isinstance(about, dict) and about.get("ref"):
        head.append(f"about {about['ref']}")
    at = _when(record.get("created_at") or card.get("at"))
    if at:
        head.append(at)
    lines = ["- " + " · ".join(head)]
    if isinstance(record.get("fact"), str) and record["fact"].strip():
        lines.append("  " + record["fact"].strip())
    rests = [str(r) for r in record.get("rests_on") or [] if r]
    if rests:
        lines.append("  Rests on " + ", ".join(rests))
    return lines


def _card_lines(card: dict) -> list[str]:
    if isinstance(card.get("record"), dict):
        return _record_card_lines(card, card["record"])
    title = card.get("name") or card.get("id") or card.get("ref") or "A result"
    kind = card.get("record_kind") or card.get("what") or card.get("kind")
    head = [str(title)]
    if kind and kind != title:
        head.append(_label(str(kind)))
    if card.get("ref") and card.get("ref") != title:
        head.append(str(card["ref"]))
    at = _when(card.get("at"))
    if at:
        head.append(at)
    detail = []
    for key, value in card.items():
        if key in _CARD_HEAD or key in _CARD_QUIET or key == "id":
            continue
        if isinstance(value, list) and len(value) > 6:
            detail.append(f"{_label(key)} {len(value)}")
            continue
        if value is False:
            continue
        words = _when(value) if key.endswith("_at") else None
        words = words or _words(value)
        if words is None:
            continue
        if isinstance(value, str) and _CODE.fullmatch(value):
            words = _label(value)
        detail.append(f"{_label(key)} {words}")
    lines = ["- " + " · ".join(head)]
    if detail:
        lines.append("  " + " · ".join(detail))
    return lines


def find_view(envelope: dict) -> list[str] | None:
    """`keel find`: the overview question as the overview; every other question as one or two lines a card, then
    the answer's own words (counts, `since`, the next page's command)."""
    if envelope.get("schema") == "keel.overview/1":
        return _finish(overview_body(envelope), envelope)
    if envelope.get("question") == "work":
        return work_view(envelope)
    cards = envelope.get("cards")
    if not isinstance(cards, list):
        return None
    question = str(envelope.get("question") or "find")
    asked, found, total = envelope.get("asked"), envelope.get("found"), envelope.get("total")
    if isinstance(found, int) and isinstance(asked, int):
        head = f"{question}: {found} of {asked} found."
    elif isinstance(total, int):
        head = f"{question}: {len(cards)} shown of {total}."
    else:
        head = f"{question}: {len(cards)} shown."
    body = [head]
    for card in cards:
        if isinstance(card, dict):
            body += _card_lines(card)
    words = envelope.get("words")
    if isinstance(words, str) and words.strip():
        body.append(words.strip())  # the answer's own sentence (a miss, `keel_get`'s `misses_line`)
    used = {"question", "cards", "asked", "found", "total", "next", "next_cursor", "words"}
    rest = _rest_lines(envelope, used)
    if rest:
        body += ["", *rest]
    command = _command(envelope.get("next"))
    if command:
        body.append(f"next page: {command}")
    return _finish(body, envelope)


# ── record ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def record_view(envelope: dict) -> list[str] | None:
    """`keel record`: where it went (the answer's own sentence), the record in one line and its words, the
    preferences in force after a preference, and the read that shows it whole."""
    record = envelope.get("record")
    if not isinstance(record, dict):
        return None
    body = []
    if isinstance(envelope.get("where"), str) and envelope["where"]:
        body.append(envelope["where"])
    parts = [str(record.get("record_id") or "")]
    for key in ("kind", "choice"):
        if record.get(key):
            parts.append(_label(str(record[key])))
    at = _when(record.get("created_at"))
    if at:
        parts.append(at)
    body.append("Record " + " · ".join(p for p in parts if p))
    if isinstance(record.get("fact"), str) and record["fact"]:
        body.append(record["fact"])
    prefers = record.get("prefers")
    if isinstance(prefers, dict) and prefers.get("name"):
        body.append(f"Prefers {prefers['name']}: {_value_words(prefers.get('value'))}")
    rests = [str(r) for r in record.get("rests_on") or [] if r]
    if rests:
        body.append("Rests on " + ", ".join(rests))
    in_force = envelope.get("preferences_in_force")
    if isinstance(in_force, list):
        body += ["", *_preference_lines({"preferences": in_force})]
    rest = _rest_lines(envelope, {"record", "where", "preferences_in_force", "next"})
    if rest:
        body += ["", *rest]
    command = _command(envelope.get("next"))
    if command:
        body.append(f"next: {command}")
    return _finish(body, envelope)


# ── paper deploy and paper control (F185) ──────────────────────────────────────────────────────────────────────────


def _paper_head(envelope: dict, state: Any) -> str:
    """``<name> · <version> · <state> · $10,000.00 simulated``: the run's card facts (``render.paper``, the route's own
    row) and the answer's own state and capital."""
    facts = _paper_facts(envelope)
    head = [str(facts.get("name") or envelope.get("deployment_id") or "The paper run")]
    version = envelope.get("version") or facts.get("version")
    if isinstance(version, str) and version:
        head.append(version)
    if isinstance(state, str) and state:
        head.append(state)
    capital = envelope.get("simulated_capital", facts.get("capital"))
    if _money(capital) is not None:
        head.append(f"{_money(capital)} simulated")
    return " · ".join(head)


def _paper_detail(envelope: dict, *, strategy: Any = None) -> list[str]:
    ids = [x for x in (envelope.get("deployment_id"), strategy) if isinstance(x, str) and x]
    facts = _paper_facts(envelope)
    if isinstance(facts.get("clock"), str) and facts["clock"]:
        ids.append(f"every {facts['clock']}")
    lines = [" · ".join(ids)] if ids else []
    if isinstance(facts.get("next_run"), str) and facts["next_run"]:
        lines.append(f"Next run: {facts['next_run']}.")
    return lines


def _notes(envelope: dict, *keys: str) -> list[str]:
    """Each sentence the answer carries under ``keys`` (a string, or a list of strings), split at line breaks."""
    out: list[str] = []
    for key in keys:
        value = envelope.get(key)
        items = value if isinstance(value, list) else [value]
        for item in items:
            if isinstance(item, str) and item.strip():
                out += [line.strip() for line in item.strip().split("\n") if line.strip()]
    return out


#: The paper deploy keys the view says in words of its own (the rest that read as words follow).
_DEPLOY_USED = frozenset(
    {
        "deployment_id",
        "venue",
        "status",
        "strategy_id",
        "schedule",
        "simulated_capital",
        "url",
        "remaining",
        "quota",
        "quota_notice",
        "disclosures",
        "run_notes",
        # D-09: when the first run is; its words ride `run_notes`.
        "first_trade",
        "book",
        "book_notes",
        "repeat",
    }
)


def paper_deploy_view(envelope: dict) -> list[str] | None:
    """`keel paper deploy`: the run that started (its name, version, state and simulated capital), its ids and next
    run, the slot notice, what the book rests on, and the run's notes."""
    if not isinstance(envelope.get("deployment_id"), str):
        return None
    body = [_paper_head(envelope, envelope.get("status"))]
    body += _paper_detail(envelope, strategy=envelope.get("strategy_id"))
    notes = _notes(envelope, "quota_notice", "book_notes")
    if notes:
        body += ["", *notes]
    run_notes = _notes(envelope, "run_notes")
    if run_notes:
        body += ["", *run_notes]
    rest = _rest_lines(envelope, set(_DEPLOY_USED))
    if rest:
        body += ["", *rest]
    return _finish(body, envelope)


#: The paper control keys the view says in words of its own.
_CONTROL_USED = frozenset(
    {
        "label",
        "action",
        "new_state",
        "deployment_id",
        "url",
        "version",
        "venue",
        "restarted_from",
        "replaced",
        "result",
        "run",
        "book",
        "book_notes",
        "quota",
        "quota_notice",
        "remaining",
    }
)


def paper_control_view(envelope: dict) -> list[str] | None:
    """`keel paper control`: what was done to which run (``Paused: <name> · v2 · Paused``), its id (and the run it
    restarted or replaced), the run a resume or restart asked for, and the book's notes."""
    from .paper_control import _ACTION_PHRASE

    action = envelope.get("action")
    if not isinstance(action, str) or not isinstance(envelope.get("deployment_id"), str):
        return None
    row = envelope.get("result") if isinstance(envelope.get("result"), dict) else {}
    facts = _paper_facts(envelope)
    name = facts.get("name") or row.get("name")
    head = f"Paper run {_ACTION_PHRASE.get(action, _label(action))}"
    body = [head + (f": {name}" if name else "") + "."]
    state = [
        x
        for x in (envelope.get("version") or facts.get("version"), envelope.get("new_state"))
        if isinstance(x, str) and x
    ]
    detail = [envelope["deployment_id"], *state]
    if isinstance(envelope.get("restarted_from"), str):
        detail.append(f"restarted from {envelope['restarted_from']}")
    if isinstance(envelope.get("replaced"), str):
        detail.append(f"replaces {envelope['replaced']}")
    body.append(" · ".join(detail))
    if isinstance(facts.get("next_run"), str) and facts["next_run"]:
        body.append(f"Next run: {facts['next_run']}.")
    run = envelope.get("run")
    if isinstance(run, dict) and run.get("request_id"):
        body.append(
            f"Run requested now: {run['request_id']} ({_label(str(run.get('status') or ''))})."
        )
    notes = _notes(envelope, "quota_notice", "book_notes")
    if notes:
        body += ["", *notes]
    rest = _rest_lines(envelope, set(_CONTROL_USED))
    if rest:
        body += ["", *rest]
    return _finish(body, envelope)


# ── share create (F185) ─────────────────────────────────────────────────────────────────────────────────────────────

#: The share keys the view says in words of its own.
_SHARE_USED = frozenset(
    {
        "share_id",
        "share_type",
        "include_source",
        "permission",
        "expires_at",
        "snapshot_line",
        "preview_note",
        "ref_line",
    }
)


def share_view(envelope: dict) -> list[str] | None:
    """`keel share create` (a strategy, a backtest or a paper book; a study's share prints its own receipt): what the
    link shares and allows, its id, the answer's snapshot, preview and referral lines, then the page in Keel and the
    share link last."""
    share_id, kind = envelope.get("share_id"), envelope.get("share_type")
    if not isinstance(share_id, str) or not isinstance(kind, str):
        return None
    allows = {"view": "view only", "fork": "can be forked"}.get(
        str(envelope.get("permission")), None
    )
    parts = [f"Share link made for a {_label(kind)}"]
    if allows:
        parts.append(allows)
    if isinstance(envelope.get("include_source"), bool):
        parts.append("source included" if envelope["include_source"] else "source not included")
    expires = _when(envelope.get("expires_at"))
    parts.append(f"stops working {expires}" if expires else "no end date")
    body = [" · ".join(parts) + ".", f"Share id {share_id} (keel share end takes it)."]
    notes = _notes(envelope, "snapshot_line", "preview_note", "ref_line")
    if notes:
        body += ["", *notes]
    rest = _rest_lines(envelope, set(_SHARE_USED))
    if rest:
        body += ["", *rest]
    hero = envelope.get("hero_url")
    if isinstance(hero, str) and hero:
        body += ["", f"In Keel: {hero}"]
    share_url = envelope.get("share_url")
    return _finish(
        body, envelope, link=share_url if isinstance(share_url, str) and share_url else None
    )


# ── strategy log (F185) ─────────────────────────────────────────────────────────────────────────────────────────────


def strategy_log_view(envelope: dict) -> list[str] | None:
    """`keel strategy log`: each version, newest first as served, one line for its number, time and message and one for
    its commit and who made it; then the answer's own next steps."""
    commits = envelope.get("commits")
    if not isinstance(commits, list):
        return None
    count = envelope.get("count") if isinstance(envelope.get("count"), int) else len(commits)
    head = f"{envelope.get('strategy_id') or 'This strategy'}: {count} version{'' if count == 1 else 's'}"
    if isinstance(envelope.get("head_sequence"), int):
        head += f"; the newest is v{envelope['head_sequence']}"
    body = [head + (":" if commits else ".")]
    for commit in commits:
        if not isinstance(commit, dict):
            continue
        parts = [f"v{commit.get('sequence_number')}", _when(commit.get("created_at")) or ""]
        if isinstance(commit.get("message"), str) and commit["message"].strip():
            parts.append(commit["message"].strip())
        body.append("- " + " · ".join(p for p in parts if p))
        detail = [
            x
            for x in (commit.get("commit_id"), commit.get("modified_via"))
            if isinstance(x, str) and x
        ]
        tags = [str(t) for t in commit.get("tags") or [] if t]
        if tags:
            detail.append("tags " + ", ".join(tags))
        if detail:
            body.append("  " + " · ".join(detail))
    steps = _notes(envelope, "next")
    if steps:
        body += ["", *steps]
    rest = _rest_lines(envelope, {"strategy_id", "commits", "count", "head_sequence", "next"})
    if rest:
        body += ["", *rest]
    return _finish(body, envelope)


# ── get (F185) ──────────────────────────────────────────────────────────────────────────────────────────────────────


def get_view(envelope: dict) -> list[str] | None:
    """`keel get`: one or two lines a card, as `keel find --question get` prints them (:func:`find_view`)."""
    if not isinstance(envelope.get("cards"), list):
        return None
    return find_view({"question": "get", **envelope})


# ── the table ───────────────────────────────────────────────────────────────────────────────────────────────────────

#: Each tool with a person view. Every view answers ``None`` for an answer it cannot say, so the command prints as
#: before.
# ── an indicator, and what a call would use (agentic-finance) ───────────────────────────────────────────────────────

#: The most values `keel indicator screen --mode history` prints for one coin at a prompt; the JSON has every one.
_HISTORY_SHOWN = 10


def dry_run_view(envelope: dict) -> list[str]:
    """A dry run (``_orders.dry_run_answer``): what the call would use, what it would run, and the command."""
    body = _notes(envelope, "summary")
    body += [f"  {line}" for line in _rest_lines(envelope.get("resolved") or {}, set())]
    command = _command(envelope.get("next_call"))
    if command:
        body.append(f"to run it: {command}")
    return _finish(body, envelope)


def indicator_view(envelope: dict) -> list[str] | None:
    """`keel indicator screen`: the sentence that says what was read and when, one line a coin, the notes, the cells
    used and the next command."""
    rows = envelope.get("rows")
    if not isinstance(rows, list):
        return None
    body = _notes(envelope, "summary")
    width = max((len(str(r.get("coin"))) for r in rows), default=0)
    for row in rows:
        coin = str(row.get("coin")).ljust(width)
        if isinstance(row.get("values"), list):
            tail = row["values"][-_HISTORY_SHOWN:]
            said = ", ".join("none" if v is None else f"{v:g}" for v in tail)
            said = f"last {len(tail)}: {said}"
        else:
            said = "  ".join(
                f"{'' if k == 'value' else _label(k) + ' '}{'none' if v is None else v if isinstance(v, str) else f'{v:g}'}"
                for k, v in row.items()
                if k != "coin"
            )
        body.append(f"  {coin}  {said}")
    notes = _notes(envelope, "notes")
    if notes:
        body += ["", *notes]
    if _count(envelope.get("cells")):
        body.append(f"Indicator values used: {_count(envelope['cells'])}.")
    command = _command(envelope.get("next_call"))
    if command:
        body.append(f"next: {command}")
    return _finish(body, envelope)


def paper_renew_view(envelope: dict) -> list[str] | None:
    """`keel paper renew`: until when the run is paid, what was paid, and any time nothing was simulated in."""
    body = _notes(envelope, "summary")
    if not body:
        return None
    paid = envelope.get("payment")
    if isinstance(paid, dict) and paid.get("price_usd"):
        body.append(f"  paid ${paid['price_usd']} in USDC")
    if envelope.get("order_id"):
        body.append(f"  order {envelope['order_id']}")
    for gap in envelope.get("gaps") or []:
        body.append(f"  not simulated from {gap.get('from')} to {gap.get('to')}")
    return _finish(body, envelope)


HUMAN_VIEWS: dict[str, Callable[[dict], list[str] | None]] = {
    "keel_indicator_screen": indicator_view,
    "keel_backtest_run": backtest_view,
    "keel_backtest_watch": backtest_view,
    "keel_backtest_summarize": backtest_view,
    "keel_account_status": status_view,
    "keel_plan_usage": plan_view,
    "keel_deployments_list": deployments_view,
    "keel_live_monitor": live_monitor_view,
    "keel_overview": overview_view,
    "keel_find": find_view,
    "keel_work_list": work_view,
    "keel_record": record_view,
    # F185 (lane R10B): the writes and reads level 3 left out.
    "keel_paper_deploy": paper_deploy_view,
    "keel_paper_control": paper_control_view,
    "keel_paper_renew": paper_renew_view,
    "keel_share_create": share_view,
    "keel_strategy_history": strategy_log_view,
    "keel_get": get_view,
}


def human_view(tool_name: str | None, envelope: dict) -> list[str] | None:
    """The lines ``tool_name``'s answer prints as at a prompt (every account, F186), or ``None`` for today's output: a
    tool with no person view, an error envelope, or an answer its view cannot say."""
    from ._channels import is_error_envelope

    view = HUMAN_VIEWS.get(tool_name or "")
    if view is None or not isinstance(envelope, dict) or is_error_envelope(envelope):
        return None
    if envelope.get("dry_run") is True and isinstance(envelope.get("cost"), dict):
        return dry_run_view(envelope)
    return view(envelope)
