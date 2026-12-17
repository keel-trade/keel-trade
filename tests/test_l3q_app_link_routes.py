"""Every web-app link the SDK can put in an answer opens a page keel-app has (F-A1, level 3 walk 2026-12-15).

``keel_share_create`` linked ``/share-links``, ``keel_audit_list_last`` linked ``/audit`` and the account tools linked
``/accounts/{id}``: none is a keel-app route, so each opened the app's "This page doesn't exist". Nothing compared an
SDK link with the app's route table, so each test pinned the dead string and stayed green.

This is a static check, both sides read from source:

* the route table: every ``page.tsx`` under ``services/keel-app/src/app`` (route groups dropped, ``[x]`` one segment,
  ``[...x]`` one or more, ``[[...x]]`` zero or more), minus the ``(app)/[...rest]`` catch-all that exists only to
  render the 404 (its page calls ``notFound()``);
* the links: every f-string under ``keel/`` that appends a path to the app origin (``{ctx.app_url}/…``, ``{base}/…``,
  ``{app_base(ctx)}/…``, …), every kind ``app_url_for`` builds, and the two route tables it reads
  (``keel/data/research_link_routes.json``, ``screener_link_routes.json``).

SEEDS (2026-12-15, each reversed by reversing the edit): ``hero_url=f"{ctx.app_url}/share-links"`` back in
``share_create.py`` reds ``test_every_composed_app_link_is_a_route`` naming ``/share-links``; dropping the
``notFound()`` exclusion makes ``test_the_matcher_discriminates`` red (the catch-all swallows ``/share-links``).
Level 3 (2026-12-16) built ``/records`` (L3A) and ``/share-links`` (L3D), so both resolve now and ``share_create``
links ``/share-links`` again with level 1 ``shares`` on; the dead controls are ``/audit`` and ``/accounts/{id}``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest


SDK = Path(__file__).resolve().parents[1] / "keel"
APP_DIR = Path(__file__).resolve().parents[4] / "services" / "keel-app" / "src" / "app"

#: The app origin, however a builder names it.
_ORIGIN = (
    r"\{(?:ctx\.app_url|app_url|base|app_base\(ctx\)|_app_url\(\)|configured_app_origin\(\))\}"
)
_LINK = re.compile(_ORIGIN + r"(/[A-Za-z0-9_\-./{}]*)")

#: A composed path that is a ROOT another builder appends to, not a page; each says where it is checked instead.
ROOTS = {
    "/share": "share_root(): app_url_for('share', id) appends the share id; checked in test_every_builder_kind",
}


def _segments(path: str) -> list[str]:
    return [s for s in path.split("?")[0].split("#")[0].split("/") if s]


def _route_table() -> list[list[str]]:
    routes = []
    for page in APP_DIR.rglob("page.tsx"):
        rel = page.parent.relative_to(APP_DIR)
        segs = [s for s in rel.parts if not (s.startswith("(") and s.endswith(")"))]
        if any(s.startswith("_") or s == "__tests__" for s in segs):
            continue  # private folders are not routes
        if (
            segs
            and segs[-1].startswith("[...")
            and "notFound()" in page.read_text(encoding="utf-8")
        ):
            continue  # the 404 catch-all: matching it is not a page
        routes.append(segs)
    return routes


def _matches(route: list[str], path: list[str]) -> bool:
    if not route:
        return not path
    head, rest = route[0], route[1:]
    if head.startswith("[[..."):
        return any(_matches(rest, path[i:]) for i in range(len(path) + 1))
    if head.startswith("[..."):
        return any(_matches(rest, path[i:]) for i in range(1, len(path) + 1))
    if not path:
        return False
    if head.startswith("["):
        return _matches(rest, path[1:])
    # A placeholder (`{param}`) is any value, so it resolves only against a dynamic segment.
    return head == path[0] and _matches(rest, path[1:])


def _resolves(path: str, routes: list[list[str]]) -> bool:
    segs = ["{param}" if s.startswith("{") else s for s in _segments(path)]
    return any(_matches(r, segs) for r in routes)


def _composed_links() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for py in sorted(SDK.rglob("*.py")):
        for n, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            for m in _LINK.finditer(line):
                path = m.group(1).rstrip(".")
                found.setdefault(path, []).append(f"{py.relative_to(SDK.parent)}:{n}")
    return found


@pytest.fixture(scope="module")
def routes() -> list[list[str]]:
    table = _route_table()
    # Non-vacuous: the app's tree was read (it has well over fifty pages) and holds the pages answers link most.
    assert len(table) > 50, len(table)
    return table


def test_the_matcher_discriminates(routes):
    """CONTROL and non-vacuity: known pages resolve, the walk's dead links do not."""
    for good in (
        "/",
        "/strategies/{param}/edit",
        "/backtests/x",
        "/paper",
        "/paper/x",
        "/share/x",
        "/accounts",
        "/records",  # level 3 item 1 (L3A, 2026-12-16): the records page exists now
        "/share-links",  # level 3 item 6 (L3D, 2026-12-16): the shares page exists now
    ):
        assert _resolves(good, routes), good
    for dead in ("/audit", "/accounts/acc_x"):
        assert not _resolves(dead, routes), dead


def test_every_composed_app_link_is_a_route(routes):
    links = _composed_links()
    # Non-vacuous: the scan reaches the builders it exists for.
    assert {"/paper", "/library/{slug}", "/settings"} <= set(links), sorted(links)
    assert len(links) >= 15, sorted(links)
    dead = {p: where for p, where in links.items() if p not in ROOTS and not _resolves(p, routes)}
    assert not dead, f"app links with no keel-app page: {dead}"
    # Every ROOTS entry still exempts something (a stale exemption hides nothing).
    assert set(ROOTS) <= set(links), set(ROOTS) - set(links)


@pytest.mark.parametrize(
    "kind",
    [
        "strategy",
        "backtest",
        "live",
        "paper",
        "share",
        "study",
        "project",
        "result",
        "screener",
        "actions",
    ],
)
def test_every_builder_kind(routes, kind, monkeypatch):
    from keel.tools.outcomes._base import ToolContext
    from keel.tools.outcomes.open_in_app import app_url_for

    for var in ("KEEL_APP_URL", "KEEL_SHARE_URL_ROOT"):
        monkeypatch.delenv(var, raising=False)
    origin = "https://app.example.test"
    url = app_url_for(kind, "x1", ToolContext(api_client=None, app_url=origin))
    assert url.startswith(origin), url
    assert _resolves(url[len(origin) :], routes), url


@pytest.mark.parametrize("table", ["research_link_routes.json", "screener_link_routes.json"])
def test_every_route_table_entry(routes, table):
    entries = json.loads((SDK / "data" / table).read_text(encoding="utf-8"))
    assert entries, table
    for name, route in entries.items():
        path = route["path"].replace("{id}", "{param}")
        assert _resolves(path, routes), (table, name, path)
