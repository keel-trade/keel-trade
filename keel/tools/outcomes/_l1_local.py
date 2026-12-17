"""Level 1 on a LOCAL surface (the CLI, a full-profile ``keel mcp serve``, the desktop bundle).

Two things live here, both about what is local.

**The read.** keel-api's ``/v1/me`` carries a ``level1`` block, ``{state, capabilities, hosted_definitions}``
(``level1.rollout``, per org). The hosted server reads it per request with the caller's token. A local process has
one caller, the credential it acts as, so it reads that caller's ``/v1/me`` the same way, through the one parser
(``_toolsets.level1_from_me``). This is the mirror of ``_xyz_local`` and ``_research_local`` for that block. A local
surface uses ``state`` and ``capabilities`` only; ``hosted_definitions`` is the hosted connector's.

The read is cached twice, so the CLI's start pays for it at most once per :data:`TTL_S`:

- in the process (the first caller pays; every later one reads the answer);
- on disk at ``<KEEL_CONFIG_DIR>/level1.json``, keyed by the API URL and a hash of the credential (never the
  credential itself), so a different login or API never reads another's answer.

No credential is signed out, not "could not tell": the read is never made (it would mint an anonymous org) and the
state is :data:`SIGNED_OUT`, level 1 on with every capability keel-api serves when on (QD-115 and QD-117: level 1 is
on for everyone, so a signed-out CLI lists the commands a sign-in will serve; RW-55, ``keel find`` and ``keel get``
were "No such command" until signed in). "Could not tell" is never on: a non-2xx,
a network failure or a body that is not an object reads the last good answer on disk when there is one, and off
when there is none. A body with no ``level1`` block is an older keel-api: off, and that IS an answer (it is cached).
One request, :data:`TIMEOUT_S`, no retries. Only ``_toolsets.level1_state()`` calls :func:`local_level1`, and only
for an unbound read on a local, non-listed profile, and only once some registered tool declares level 1.

**The local-only marker.** A level 1 tool that must never be on the hosted connector declares
``level1=Level1(..., local_only=True)``. ``_toolsets.is_tool_loaded`` then never registers it on a hosted server
or a listed profile, whatever any list says, and :func:`local_only_tools` names every such tool so a test can hold
the hosted list (``_toolsets.LISTED_LEVEL1_TOOLS``) clear of them.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from ._toolsets import (
    LEVEL1_CAPABILITIES,
    LEVEL1_OFF,
    LEVEL1_PENDING_CAPABILITIES,
    Level1State,
    level1_from_me,
)


#: How long a read answer stays fresh, seconds (keel-api's own settings cache is 60 s).
TTL_S = 300
#: The one request's budget, seconds: the CLI's start waits at most this long.
TIMEOUT_S = 3.0
CACHE_NAME = "level1.json"

_PROCESS: dict[str, Level1State] = {}

#: A local surface with no credential (RW-55): on, with what keel-api's block lists when on (its
#: ``LEVEL1_CAPABILITIES``, the SDK's list less the pending names), since level 1 is on for everyone (QD-115,
#: QD-117). A staging org kept off (``level1.rollout``'s ``except``) is a signed-in org, read as itself.
SIGNED_OUT = Level1State(on=True, capabilities=LEVEL1_CAPABILITIES - LEVEL1_PENDING_CAPABILITIES)


def local_only_tools() -> frozenset[str]:
    """The level 1 tools marked local only (``Level1(local_only=True)``): never registered on hosted."""
    from . import _toolsets

    return frozenset(name for name, d in _toolsets._LEVEL1_DECLARED.items() if d.local_only)


def _cache_path():
    import keel.config as config  # read at call time: the suite patches CONFIG_DIR

    return config.CONFIG_DIR / CACHE_NAME


def _key(api_url: str, api_key: str) -> str:
    return f"{api_url.rstrip('/')}#{hashlib.sha256(api_key.encode()).hexdigest()[:16]}"


def _block(state: Level1State) -> dict[str, Any]:
    """``state`` as the block ``/v1/me`` serves, so the disk row is re-read by the one parser."""
    return {
        "state": "on" if state.on else "off",
        "capabilities": sorted(state.capabilities),
        "hosted_definitions": state.hosted_definitions,
    }


def _read_disk(key: str) -> tuple[Level1State, float] | None:
    try:
        row = json.loads(_cache_path().read_text()).get(key)
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(row, dict) or not isinstance(row.get("level1"), dict):
        return None
    at = row.get("at")
    return level1_from_me(row), float(at) if isinstance(at, (int, float)) else 0.0


def _write_disk(key: str, state: Level1State) -> None:
    path = _cache_path()
    try:
        try:
            rows: dict[str, Any] = json.loads(path.read_text())
            if not isinstance(rows, dict):
                rows = {}
        except (OSError, ValueError):
            rows = {}
        rows[key] = {"level1": _block(state), "at": time.time()}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows))
        tmp.replace(path)
    except OSError:
        pass  # a read-only home only costs the next start one read


def _read_me(config: Any) -> Level1State:
    """One ``GET /v1/me`` as ``config``'s credential; raises when it cannot tell."""
    import httpx

    from keel.client import KeelClient

    client = KeelClient(config)
    try:
        response = client._client.get("/v1/me", timeout=TIMEOUT_S)
    finally:
        client._client.close()
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict):
        raise httpx.DecodingError("Keel's account check answered in an unexpected form; try again.")
    return level1_from_me(body)


def local_level1() -> Level1State:
    """This local process's caller's level 1 state now (see the module doc)."""
    from keel.config import load_config

    try:
        config = load_config()
    except Exception:  # noqa: BLE001 - an unreadable config cannot tell
        return LEVEL1_OFF
    if not config.api_key:
        return SIGNED_OUT
    key = _key(config.api_url, config.api_key)
    if key in _PROCESS:
        return _PROCESS[key]
    cached = _read_disk(key)
    if cached is not None and time.time() - cached[1] < TTL_S:
        _PROCESS[key] = cached[0]
        return cached[0]
    try:
        state = _read_me(config)
    except Exception:  # noqa: BLE001 - could not tell: the last good answer, else off
        state = cached[0] if cached is not None else LEVEL1_OFF
    else:
        _write_disk(key, state)
    _PROCESS[key] = state
    return state


def forget() -> None:
    """Test seam: drop the process cache (a new process)."""
    _PROCESS.clear()
