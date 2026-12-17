"""The Claude Desktop bundle names the Python it needs before it installs anything (Q-9816, CONNECT walk F6).

On a Mac's own python3 (3.9.6) the 0.11.0 bundle's first launch ran pip against the pinned lock and ended in
"ERROR: No matching distribution found for PyYAML==6.0.4 … pip install failed with exit code 1. Ensure pip + internet
are available, then restart Claude Desktop." The lock has no wheels below keel-trade's floor (Python 3.11), so the
message blamed the network for a version. The bootstrap now checks the version first and says, in plain words, which
Python it found, the one it needs, where to get it, and the connector that needs no install.

- the message names both versions, the interpreter, python.org and the connector; 3.11 and newer get none;
- ``main`` on an old Python exits 1 before installing anything; control: on 3.11 it goes on to install;
- the floor is keel-trade's own (``pyproject.toml`` and the bundle manifest), so the three cannot drift apart.
SEED (reversed by reversing the edit, 2026-12-16): the check dropped from ``main`` reds the old-Python arm (no exit,
pip runs); the message and control arms stay green.
"""

from __future__ import annotations

import importlib.util
import json
import re
import tomllib
from pathlib import Path

import pytest


SDK_ROOT = Path(__file__).resolve().parent.parent
BOOTSTRAP = SDK_ROOT / "scripts" / "mcpb_bootstrap.py"


def _load():
    spec = importlib.util.spec_from_file_location("mcpb_bootstrap_under_test", BOOTSTRAP)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_an_old_python_is_named_in_plain_words():
    boot = _load()
    message = boot.python_too_old_message((3, 9, 6, "final", 0), "/usr/bin/python3")
    assert message is not None
    for words in (
        "Python 3.11 or newer",
        "Python 3.9.6",
        "/usr/bin/python3",
        "python.org",
        "Connectors",
    ):
        assert words in message, words
    assert "internet" not in message


@pytest.mark.parametrize("version", [(3, 11, 0), (3, 12, 4), (3, 13, 1)])
def test_a_supported_python_gets_no_message(version):
    assert _load().python_too_old_message(version, "/x/python3") is None


def _run_main(boot, monkeypatch, version):
    real = boot.python_too_old_message
    installs: list[Path] = []
    monkeypatch.setattr(boot, "python_too_old_message", lambda: real(version, "/usr/bin/python3"))
    monkeypatch.setattr(boot, "try_import_sentinels", lambda: False)
    monkeypatch.setattr(boot, "install_deps", lambda target: installs.append(target))
    # main() edits sys.path and drops the sentinel modules from sys.modules: neither may leak into this process.
    monkeypatch.setattr(boot, "clear_cached_imports", lambda: None)
    monkeypatch.setattr(boot.sys, "path", list(boot.sys.path))
    return installs


def test_main_refuses_an_old_python_before_installing(monkeypatch, capsys, tmp_path):
    boot = _load()
    monkeypatch.setenv("KEEL_HOME", str(tmp_path))
    installs = _run_main(boot, monkeypatch, (3, 9, 6))
    with pytest.raises(SystemExit) as exit_info:
        boot.main()
    assert exit_info.value.code == 1
    assert installs == []
    assert "Python 3.11 or newer" in capsys.readouterr().err


def test_control_a_supported_python_goes_on_to_install(monkeypatch, capsys, tmp_path):
    boot = _load()
    monkeypatch.setenv("KEEL_HOME", str(tmp_path))
    installs = _run_main(boot, monkeypatch, (3, 11, 0))
    # The sentinels stay unimportable (patched), so main ends at its own "still not importable" exit after the
    # install it attempted: the point is that the install was reached.
    with pytest.raises(SystemExit):
        boot.main()
    assert len(installs) == 1
    assert "Python 3.11 or newer" not in capsys.readouterr().err


def test_the_floor_is_keel_trades_own():
    floor = ".".join(str(p) for p in _load().MIN_PYTHON)
    requires = tomllib.loads((SDK_ROOT / "pyproject.toml").read_text())["project"][
        "requires-python"
    ]
    assert re.fullmatch(rf">=\s*{re.escape(floor)}", requires.strip()), requires
    manifest = json.loads((SDK_ROOT / "scripts" / "manifest.template.json").read_text())
    assert manifest["compatibility"]["runtimes"]["python"] == f">={floor}"
