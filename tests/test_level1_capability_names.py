"""Every level 1 capability name the SDK's source uses is one the SDK knows (quant-direction-and-plans, lane D1).

A name the SDK does not know raises: at import for a ``Level1(…)`` tool or an ``"x-level1": …`` input, and at the
call for ``level1_on(…)``. The import raise stops every tool lane at collection; the call raise is reached only on
the path that asks. This reads the source, so both are caught before anything runs.
``tests/test_level1_switch.py::test_the_sdk_knows_exactly_keel_apis_capabilities`` holds the other half: the SDK's
list is keel-api's plus the pending names, and nothing else.

A name is a string literal, a module-level string constant of the same file, or one imported by a relative import
(``from .share_create import SHARES_CAPABILITY``). A bare name that is none of these is unreadable and fails ("could
not tell" is never "fine"); a computed one (``level1_on(capability[name])``) is left to ``level1_on``'s own raise.

Seeded: a pending name taken out of ``_toolsets.LEVEL1_PENDING_CAPABILITIES`` while a tool still names it reds the
first test, naming the file and the line.
"""

from __future__ import annotations

import ast
from pathlib import Path

from keel.tools.outcomes._toolsets import LEVEL1_CAPABILITIES


SOURCE_ROOT = Path(__file__).resolve().parents[1] / "keel"


def _constants(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Constant):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            out.update(
                {
                    t.id: node.value.value
                    for t in targets
                    if isinstance(t, ast.Name) and isinstance(node.value.value, str)
                }
            )
    return out


def _imported(path: Path, tree: ast.Module) -> dict[str, str]:
    """Module constants a file imports relatively, at module level or inside a function (lane F3's paper start
    imports ``paper_deploy.BOOKS_CAPABILITY`` in the function, where a module-level import would cycle)."""
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level and node.module:
            base = path.parent
            for _ in range(node.level - 1):
                base = base.parent
            source = base.joinpath(*node.module.split(".")).with_suffix(".py")
            if source.exists():
                found = _constants(source)
                out.update(
                    {a.asname or a.name: found[a.name] for a in node.names if a.name in found}
                )
    return out


def _named() -> tuple[list[tuple[str, str]], list[str]]:
    """``([(name, where)], [unreadable where])`` for ``Level1(…)``, ``level1_on(…)`` and ``"x-level1": …``."""
    found: list[tuple[str, str]] = []
    unreadable: list[str] = []
    for path in sorted(SOURCE_ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        known = {**_imported(path, tree), **_constants(path)}
        params = {
            a.arg
            for f in ast.walk(tree)
            if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
            for a in (*f.args.posonlyargs, *f.args.args, *f.args.kwonlyargs)
        }

        def read(value: ast.AST, where: str) -> None:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                found.append((value.value, where))
            elif isinstance(value, ast.Name) and value.id in known:
                found.append((known[value.id], where))
            elif (
                isinstance(value, ast.Name) and value.id not in params
            ):  # a parameter: a helper passing it on
                unreadable.append(where)
            # A computed name (a lookup, a conditional) is checked where it is used: level1_on raises on it.

        for node in ast.walk(tree):
            where = f"{path.relative_to(SOURCE_ROOT.parent)}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.Call):
                func = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else getattr(node.func, "attr", "")
                )
                if func in ("Level1", "level1_on") and node.args:
                    read(node.args[0], where)
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values, strict=True):
                    if isinstance(key, ast.Constant) and key.value == "x-level1":
                        read(value, where)
    return found, unreadable


def test_every_capability_the_source_names_is_known():
    named, unreadable = _named()
    assert len(named) >= 3 and any(name == "screens" for name, _ in named), named  # not vacuous
    assert not unreadable, (
        f"capabilities this guard cannot read (a literal or a module constant): {unreadable}"
    )
    unknown = sorted((name, where) for name, where in named if name not in LEVEL1_CAPABILITIES)
    assert not unknown, (
        f"names the SDK does not know (add each to _toolsets.LEVEL1_PENDING_CAPABILITIES until keel-api lists "
        f"it): {unknown}"
    )
