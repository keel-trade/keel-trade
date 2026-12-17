"""Q-7804 and F152: the tool reference generator gives the same CLI table standalone as in the suite, and names a
positional by the inputs it stands for.

- Q-7804: run standalone (the documented regeneration), the generator wrote "-" for every research command's
  arguments and options: no login means Research off, so the CLI it imported had no `keel research` verb. The drift
  test passed only because the suite's conftest pins Research on before the import.
- F152: `keel strategy diff` and `keel strategy search` printed their positional as `positional_scalar_values...`,
  the Click destination, not the inputs it takes.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

SDK = Path(__file__).resolve().parents[1]
GENERATOR = SDK / "scripts" / "generate_agent_reference_docs.py"


def _in_session_table() -> str:
    spec = importlib.util.spec_from_file_location("generate_agent_reference_docs", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._cli_outcome_table()


def _standalone_table(tmp_path: Path) -> str:
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "KEEL_API_KEY", "KEEL_TOOLSETS"}}
    env["KEEL_CONFIG_DIR"] = str(tmp_path)
    code = (
        "import sys; sys.path[:0] = ['scripts', '.']\n"
        "import generate_agent_reference_docs as g\n"
        "print(g._cli_outcome_table())\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=SDK, env=env, capture_output=True, text=True, timeout=300
    )
    assert out.returncode == 0, out.stderr[-2000:]
    return out.stdout.rstrip("\n")


def _rows(table: str, prefix: str) -> list[str]:
    return [line for line in table.splitlines() if line.startswith(f"| `{prefix}")]


def test_standalone_the_research_rows_carry_their_arguments_and_options(tmp_path):
    standalone = _standalone_table(tmp_path)
    research = _rows(standalone, "keel research ")
    # Not vacuous: the research commands are rows of the table.
    assert len(research) >= 5, research
    empty = [row for row in research if row.endswith("| - | - |")]
    assert empty == []
    assert research == _rows(_in_session_table(), "keel research ")


def test_a_positional_is_named_by_the_inputs_it_takes():
    table = _in_session_table()
    assert "positional_scalar_values" not in table and "also_positional_values" not in table
    (search,) = _rows(table, "keel strategy search`")
    assert "`query...`" in search
    (diff,) = _rows(table, "keel strategy diff`")
    assert "`ref_a`" in diff and "`ref_b`" in diff
    # Control: an ordinary positional still reads by its own name.
    (get,) = _rows(table, "keel strategy get`")
    assert "`strategy_id`" in get or "`ref`" in get, get
