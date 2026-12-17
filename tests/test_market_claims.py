"""SG8: the SDK's claims reader equals ``db.market_claims`` (hip3-markets S06 §5.8.2, S06 §5.14).

``keel.data.claims.claim_from`` returns what S07a's vector file expects for
every key and phase of every vector set, raises where it expects an error,
and the bundled ``keel/data/market_claims.json`` equals
``libs/db/market_claims.json`` byte for byte. The vector file is monorepo
data, so this module is skipped where it is absent (the wheel's own tree);
the monorepo lane runs it. ``build_data.copy_market_claims`` writes the copy
and refuses a missing source.

SEED: edit one byte of the SDK copy and the byte-equality arm reds.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from keel.data import claims as sdk_claims


SDK_ROOT = Path(__file__).resolve().parents[1]
MONO_ROOT = SDK_ROOT.parents[2]
LIBS_JSON = MONO_ROOT / "libs" / "db" / "market_claims.json"
VECTORS = MONO_ROOT / "libs" / "db" / "market_claims_vectors.json"
SDK_JSON = SDK_ROOT / "keel" / "data" / "market_claims.json"

pytestmark = pytest.mark.skipif(
    not VECTORS.is_file(), reason="monorepo lane: the claims vectors live in libs/db"
)


def _vectors() -> dict:
    return json.loads(VECTORS.read_text(encoding="utf-8"))


def test_the_bundled_document_is_the_monorepos_byte_for_byte():
    assert SDK_JSON.read_bytes() == LIBS_JSON.read_bytes()
    assert sdk_claims.load_doc()["version"] == sdk_claims.DOC_VERSION


def test_every_vector_renders_as_the_vectors_expect():
    data = _vectors()
    sets = data["sets"]
    assert sets  # non-vacuity
    seen_phases = set()
    count = 0
    for vector_set in sets:
        doc = vector_set["doc"]
        for case in vector_set["cases"]:
            got = sdk_claims.claim_from(doc, case["key"], phase=case["phase"], **case["vars"])
            assert got == case["expected"], (vector_set["supported"], case)
            seen_phases.add(case["phase"])
            count += 1
    assert seen_phases == set(sdk_claims.PHASES)  # at least one key per phase
    assert count >= 20


def test_every_error_vector_raises():
    data = _vectors()
    doc = data["sets"][0]["doc"]
    assert data["errors"]
    for case in data["errors"]:
        expected = {"key": KeyError, "phase": ValueError, "type": TypeError}[case["error"]]
        with pytest.raises(expected):
            sdk_claims.claim_from(doc, case["key"], phase=case["phase"], **case["vars"])


def test_the_reader_matches_db_market_claims_on_the_bundled_document():
    db_claims = pytest.importorskip("db.market_claims")
    doc = sdk_claims.load_doc()
    for key in doc["claims"]:
        for phase in sdk_claims.PHASES:
            assert sdk_claims.claim(key, phase=phase) == db_claims.claim(key, phase=phase)
    assert sdk_claims.claim("what_works") == sdk_claims.claim("what_works", phase="crypto_only")


def test_seed_one_byte_of_the_copy_reds(tmp_path):
    seeded = bytearray(SDK_JSON.read_bytes())
    index = seeded.index(b"Keel")
    seeded[index] = ord("k")
    copy = tmp_path / "market_claims.json"
    copy.write_bytes(bytes(seeded))
    assert copy.read_bytes() != LIBS_JSON.read_bytes()  # the equality arm would red
    assert SDK_JSON.read_bytes() == LIBS_JSON.read_bytes()  # control


def test_build_data_copies_and_refuses_a_missing_source(tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_build_data_for_claims", SDK_ROOT / "scripts" / "build_data.py"
    )
    build_data = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_data)
    (tmp_path / "libs" / "db").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(build_data, "LIBS_DIR", tmp_path / "libs")
    monkeypatch.setattr(build_data, "KEEL_DATA_DIR", tmp_path / "data")
    with pytest.raises(FileNotFoundError, match="make market-claims"):
        build_data.copy_market_claims()
    (tmp_path / "libs" / "db" / "market_claims.json").write_bytes(LIBS_JSON.read_bytes())
    build_data.copy_market_claims()
    assert (tmp_path / "data" / "market_claims.json").read_bytes() == LIBS_JSON.read_bytes()
