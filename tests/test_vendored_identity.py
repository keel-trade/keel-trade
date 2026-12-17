"""The SDK's vendored engine equals ``libs/`` (hip3-markets S01-AC27).

``scripts/build_data.py`` vendors the DSL subset of ``libs/pipeline_engine``
and the whole of ``libs/timeframes`` into the wheel, so ``keel strategy
validate`` and ``keel_strategy_compose(dry_run=true)`` run the platform's own
parser, validator, seal and universe readings offline. A vendored module that
lags its source is a wheel whose local verdict silently differs from the
platform's: the hip3 batch changed ``dsl/spec.py`` (``asset_classes``, the
``SUPPORTED_BUILDER_DEXES`` twin), ``dsl/universe_seal.py``,
``dsl/validator.py``, ``universe_symbols.py`` and ``backtest_config.py``, and
until the build was re-run the SDK carried none of it.

Every file under the vendored roots is one of three kinds, and an
unclassified file fails, so a new kind is a decision made here:

- **Byte copies**: every vendored file with a ``libs/`` counterpart that is
  not named below. Equal to ``libs/`` byte for byte.
- **Rendered** (``RENDERED``): written by a ``build_data`` function, either
  from a ``libs/`` source (``types.py`` with its pandas import stubbed,
  ``dsl/__init__.py`` with the resolver imports dropped) or from a fixed
  template (the shims and the registry-loader stub). Equal to what that
  function writes over today's ``libs/``.
- **Written inline** (``WRITTEN_INLINE``): written inside a build step that
  also needs the live engine (the fixtures stub and its projected table, the
  package ``__init__`` files the corpus builder writes). Named with why; the
  build's own ``assert_vendored_bundle_self_contained`` proves them.

SEEDED (S01-L2-vendored): appending one byte to the vendored
``dsl/universe_seal.py`` reds ``test_every_byte_copy_equals_libs`` naming that
file; appending one to the vendored ``types.py`` reds
``test_rendered_files_equal_what_the_build_writes`` naming it. The tmp-tree
arms below keep a seeded drift and its unseeded control in the suite.
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest


SDK_ROOT = Path(__file__).resolve().parents[1]
# tests/ -> keel-sdk -> keel-trade -> packages -> <repo root>
REPO_ROOT = Path(__file__).resolve().parents[4]
LIBS_DIR = REPO_ROOT / "libs"
BUILD_SCRIPT = SDK_ROOT / "scripts" / "build_data.py"

#: The vendored trees, each mirroring ``libs/<root>``.
VENDORED_ROOTS = ("pipeline_engine", "timeframes")

#: Vendored path -> the ``build_data`` function that writes it.
RENDERED: dict[str, str] = {
    "pipeline_engine/__init__.py": "_write_pe_init",
    "pipeline_engine/base/__init__.py": "_write_base_init",
    "pipeline_engine/base/registry.py": "_write_registry_shim",
    "pipeline_engine/base/step.py": "_write_step_shim",
    "pipeline_engine/dsl/__init__.py": "_patch_imports",
    "pipeline_engine/registry_loader.py": "_write_registry_loader_stub",
    "pipeline_engine/types.py": "_write_sdk_types_module",
}

#: Vendored path -> why it is written inside a step this suite cannot run.
WRITTEN_INLINE: dict[str, str] = {
    "pipeline_engine/pipeline/__init__.py": (
        "copy_dsl_subset writes a one-line package docstring (the libs package imports the runtime)"
    ),
    "pipeline_engine/reference/__init__.py": (
        "copy_corpus_builder writes it; the libs one loads markdown the wheel keeps elsewhere"
    ),
    "pipeline_engine/reference/system/__init__.py": (
        "copy_corpus_builder writes it; the libs one assembles the chat corpus from both layers"
    ),
    "pipeline_engine/dsl/fixtures/__init__.py": (
        "_write_fixtures_bundle writes the stub package; libs' fixtures/ is the test-corpus home"
    ),
    "pipeline_engine/dsl/fixtures/loader.py": (
        "_write_fixtures_bundle's load-only stub over the vendored tables"
    ),
    "pipeline_engine/dsl/fixtures/tombstoned_options.json": (
        "projected from registry_metadata.json by the live loader at build time"
    ),
}

#: The modules the hip3 batch changed: each must be among the byte copies.
HIP3_MODULES = (
    "pipeline_engine/backtest_config.py",
    "pipeline_engine/dsl/catalog.py",
    "pipeline_engine/dsl/emitter.py",
    "pipeline_engine/dsl/fixtures/validation_tables.json",
    "pipeline_engine/dsl/parser.py",
    "pipeline_engine/dsl/spec.py",
    "pipeline_engine/dsl/universe_seal.py",
    "pipeline_engine/dsl/validator.py",
    "pipeline_engine/universe_symbols.py",
)

REBUILD = "PYTHONPATH=libs python packages/keel-trade/keel-sdk/scripts/build_data.py"


def vendored_files(sdk_root: Path) -> list[str]:
    """Every file under the vendored roots, as a path relative to ``sdk_root``."""
    out: list[str] = []
    for root in VENDORED_ROOTS:
        for path in sorted((sdk_root / root).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                out.append(path.relative_to(sdk_root).as_posix())
    return out


def byte_copies(files: list[str], libs_dir: Path) -> list[str]:
    """The files that must equal ``libs/``: a libs counterpart, not named above."""
    named = RENDERED.keys() | WRITTEN_INLINE.keys()
    return [rel for rel in files if rel not in named and (libs_dir / rel).is_file()]


def unclassified(files: list[str], libs_dir: Path) -> list[str]:
    """Vendored files with no ``libs/`` counterpart and no writer named above."""
    named = RENDERED.keys() | WRITTEN_INLINE.keys()
    return [rel for rel in files if rel not in named and not (libs_dir / rel).is_file()]


def byte_copy_drift(sdk_root: Path, libs_dir: Path, copies: list[str]) -> list[str]:
    """The byte copies whose bytes differ from their ``libs/`` source."""
    return [rel for rel in copies if (sdk_root / rel).read_bytes() != (libs_dir / rel).read_bytes()]


@pytest.fixture(scope="module")
def build_data():
    """``scripts/build_data.py``, imported by path (a script, not a module)."""
    spec = importlib.util.spec_from_file_location("_build_data_for_identity", BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def files() -> list[str]:
    assert LIBS_DIR.is_dir(), f"libs/ missing at {LIBS_DIR}: this guard runs in the monorepo"
    return vendored_files(SDK_ROOT)


def test_every_vendored_file_is_classified(files):
    assert unclassified(files, LIBS_DIR) == [], (
        "vendored with no libs/ source and no writer named in RENDERED or WRITTEN_INLINE"
    )


def test_every_named_file_exists(files):
    """A name for a file the build no longer writes is stale."""
    missing = sorted((RENDERED.keys() | WRITTEN_INLINE.keys()) - set(files))
    assert missing == [], f"named but not vendored: {missing}; re-run {REBUILD}"


def test_every_byte_copy_equals_libs(files):
    copies = byte_copies(files, LIBS_DIR)
    # Non-vacuity, on quantities no drift can move: the population is the real
    # tree, and it holds every module the hip3 batch changed.
    assert len(copies) >= 40, copies
    assert set(HIP3_MODULES) <= set(copies), sorted(set(HIP3_MODULES) - set(copies))
    drift = byte_copy_drift(SDK_ROOT, LIBS_DIR, copies)
    assert drift == [], f"vendored copies differ from libs/: {drift}; re-run {REBUILD}"


def test_rendered_files_equal_what_the_build_writes(build_data, tmp_path, monkeypatch):
    """Each rendered file equals its writer's output over today's ``libs/``."""
    monkeypatch.setattr(build_data, "SDK_PE_DIR", tmp_path / "pipeline_engine")
    (tmp_path / "pipeline_engine" / "base").mkdir(parents=True)
    (tmp_path / "pipeline_engine" / "dsl").mkdir()
    # _patch_imports rewrites the copied dsl/__init__.py in place, as the build does.
    shutil.copy2(
        LIBS_DIR / "pipeline_engine" / "dsl" / "__init__.py",
        tmp_path / "pipeline_engine" / "dsl" / "__init__.py",
    )
    for writer in sorted(set(RENDERED.values())):
        getattr(build_data, writer)()
    drift = [
        rel
        for rel in sorted(RENDERED)
        if (SDK_ROOT / rel).read_bytes() != (tmp_path / rel).read_bytes()
    ]
    assert drift == [], (
        f"vendored files differ from what build_data writes: {drift}; re-run {REBUILD}"
    )


# ── The guard proves itself on a tmp tree: a seeded drift reds, the control holds ──


def _tmp_trees(tmp_path: Path) -> tuple[Path, Path, list[str]]:
    """A copy of three real modules as a libs tree and as a vendored tree."""
    rels = [
        "pipeline_engine/dsl/spec.py",
        "pipeline_engine/universe_symbols.py",
        "timeframes/core.py",
    ]
    libs, sdk = tmp_path / "libs", tmp_path / "sdk"
    for rel in rels:
        for root in (libs, sdk):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(LIBS_DIR / rel, root / rel)
    return sdk, libs, rels


def test_control_identical_trees_report_no_drift(tmp_path):
    sdk, libs, rels = _tmp_trees(tmp_path)
    copies = byte_copies(vendored_files(sdk), libs)
    assert copies == sorted(rels)
    assert byte_copy_drift(sdk, libs, copies) == []


@pytest.mark.parametrize("seeded", ["vendored_lags", "libs_moved_on"])
def test_seeded_one_byte_drift_is_named(tmp_path, seeded):
    sdk, libs, _rels = _tmp_trees(tmp_path)
    target = (sdk if seeded == "vendored_lags" else libs) / "pipeline_engine/dsl/spec.py"
    target.write_bytes(target.read_bytes() + b"\n")
    copies = byte_copies(vendored_files(sdk), libs)
    assert byte_copy_drift(sdk, libs, copies) == ["pipeline_engine/dsl/spec.py"]


def test_seeded_unnamed_file_with_no_source_is_unclassified(tmp_path):
    sdk, libs, _rels = _tmp_trees(tmp_path)
    (sdk / "pipeline_engine/dsl/orphan.py").write_text("X = 1\n")
    assert unclassified(vendored_files(sdk), libs) == ["pipeline_engine/dsl/orphan.py"]
