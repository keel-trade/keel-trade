"""S07a's market claims, read from the bundled ``market_claims.json`` (hip3-markets S06 §5.8.2).

The wheel never imports ``db``: this is the SDK's reader of the same
version-3 document ``db.market_claims`` reads (``keel/data/market_claims.json``
is a byte copy of ``libs/db/market_claims.json``, written by
``make market-claims`` and checked by ``scripts/build_data.py``). Every claim
has two texts (hip3-markets S00 §3.8): ``crypto_only``, what a caller sees
where xyz is not active for its org, and ``live``. The default is
``crypto_only``, the text that is true with the flag off.

Quick Start:
    >>> from keel.data.claims import claim
    >>> claim("what_works")
    "Keel builds and runs strategies on Hyperliquid's crypto perps."
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from functools import cache
from importlib import resources
from typing import Any


__all__ = ["DOC_VERSION", "PHASES", "claim", "claim_from", "live_claims", "load_doc", "phase_for"]

#: The document version this reader reads (``db.market_claims.DOC_VERSION``).
DOC_VERSION = 3

#: The two texts every claim carries (``db.market_claims.PHASES``).
PHASES: tuple[str, ...] = ("crypto_only", "live")

_PLACEHOLDER = re.compile(r"\{(@?[A-Za-z_]+)\}")


@cache
def load_doc() -> dict[str, Any]:
    """The bundled claims document, read once. A wrong version raises."""
    text = resources.files("keel.data").joinpath("market_claims.json").read_text(encoding="utf-8")
    doc = json.loads(text)
    if doc.get("version") != DOC_VERSION:
        raise ValueError(
            f"keel/data/market_claims.json is version {doc.get('version')!r}; this reader reads "
            f"{DOC_VERSION}. Re-run: PYTHONPATH=libs python "
            "packages/keel-trade/keel-sdk/scripts/build_data.py"
        )
    return doc


def claim_from(doc: Mapping[str, Any], key: str, *, phase: str, **variables: str) -> str:
    """:func:`claim` over an explicit document (a vector set's document)."""
    if phase not in PHASES:
        raise ValueError(f"phase must be one of {list(PHASES)}, got {phase!r}")
    for name, value in variables.items():
        if type(value) is not str:
            raise TypeError(f"claim {key!r} variable {name!r} must be a str, got {value!r}")
    if key in doc["claims"]:
        if variables:
            raise KeyError(f"claim {key!r} declares no variables; got {sorted(variables)}")
        return doc["claims"][key][phase]
    if key in doc["templates"]:
        template = doc["templates"][key]
        declared = set(template["vars"])
        if set(variables) != declared:
            raise KeyError(
                f"claim {key!r} takes exactly {sorted(declared)}; got {sorted(variables)}"
            )
        return _PLACEHOLDER.sub(
            lambda m: variables.get(m.group(1), m.group(0)), template["text"][phase]
        )
    raise KeyError(f"no claim {key!r}")


def claim(key: str, *, phase: str = "crypto_only", **variables: str) -> str:
    """S07a's claim ``key`` in ``phase``, with exactly its declared variables.

    Raises ``KeyError`` for a key in neither section or a variable missing
    from or outside the key's declared set, and never for a phase in
    :data:`PHASES` (every key has a text in both)."""
    return claim_from(load_doc(), key, phase=phase, **variables)


def phase_for(active: bool, doc: Mapping[str, Any] | None = None) -> str:
    """The text a caller reads (hip3-markets S00 §2, §3.8): ``live`` when xyz
    is on (``active``, keel-api's ``/v1/me`` ``xyz_active``, the global switch)
    and the document's live text names the dexes it covers; ``crypto_only``
    otherwise.

    ``db.market_claims.phase_for(SUPPORTED_BUILDER_DEXES if active else ())``,
    the chat's read (``services/chat-api/src/agent/xyz_phase.py``): a document
    generated with no supported dex names none, so an active org reads
    ``crypto_only`` from it. Not active reads no document at all."""
    if type(active) is not bool:
        raise TypeError(f"phase_for takes a bool, got {active!r}")
    if not active:
        return "crypto_only"
    supported = (load_doc() if doc is None else doc).get("supported_builder_dexes")
    return "live" if supported else "crypto_only"


def live_claims(doc: Mapping[str, Any] | None = None) -> dict[str, str]:
    """``{key: live text}`` for every variable-free claim of the bundled
    document (or ``doc``): what the corpus renders into the live head and
    sections (``assemble.live_claims_from_doc``, the one reader of that shape)."""
    from pipeline_engine.reference.system.assemble import live_claims_from_doc

    return live_claims_from_doc(load_doc() if doc is None else doc)
