"""Whether xyz is active for a LOCAL surface's caller (the CLI, a full-profile ``keel mcp serve``, the MCPB bundle).

hip3-markets S00 §3.8 gives every phase-dependent sentence two texts, ``crypto_only`` and ``live``. The hosted server
binds the caller's state per request from its ``/v1/me`` (``services/mcp-server`` ``auth.xyz_active_from_me``). A
local process has one caller, the credential it acts as, so it reads that caller's ``/v1/me`` the same way: xyz is
active exactly when the body carries ``xyz_active: true``, which keel-api serves only while ``xyz.rollout`` makes xyz
active for the caller's org. Until 2026-12-12 an unbound local surface always read false, so a logged-in user of the
published wheel was told "HIP-3 markets (e.g. `xyz:AAPL`) are not supported yet, coming soon" after xyz went live
for every org (Q-9551). This module is the mirror of ``_research_local`` for that one key.

The read is cached twice, so the CLI's start pays for it at most once per :data:`TTL_S`:

- in the process (the first caller pays; every later one reads the answer);
- on disk at ``<KEEL_CONFIG_DIR>/xyz-active.json``, keyed by the API URL and a hash of the credential (never the
  credential itself), so a different login or API never reads another's answer.

"Could not tell" is never live: no credential (the read would mint an anonymous org, so it is never made, which also
keeps every generator that renders the unbound surface deterministic), a non-2xx, a network failure or a body that
is not an object reads the last good answer on disk when there is one, and false when there is none. One request,
:data:`TIMEOUT_S`, no retries. Only ``_toolsets.xyz_active()`` calls this, and only for an unbound read on a local,
non-listed profile: the hosted server's own build stays ``crypto_only`` (it swaps a live caller's copy in per
request), so with the flag off nothing a running surface serves changes (HM-42).
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any


#: How long a read answer stays fresh, seconds (keel-api's own settings cache is 60 s).
TTL_S = 300
#: The one request's budget, seconds: the CLI's start waits at most this long.
TIMEOUT_S = 3.0
CACHE_NAME = "xyz-active.json"

_PROCESS: dict[str, bool] = {}


def active_from_me(me: object) -> bool:
    """Whether a ``/v1/me`` body says xyz is active for the caller's org: its ``xyz_active`` is exactly ``true``.
    The hosted server's rule (``mcp-server/src/auth.py`` ``xyz_active_from_me``), so both surfaces decide alike."""
    return isinstance(me, dict) and me.get("xyz_active") is True


def _cache_path():
    import keel.config as config  # read at call time: the suite patches CONFIG_DIR

    return config.CONFIG_DIR / CACHE_NAME


def _key(api_url: str, api_key: str) -> str:
    return f"{api_url.rstrip('/')}#{hashlib.sha256(api_key.encode()).hexdigest()[:16]}"


def _read_disk(key: str) -> tuple[bool, float] | None:
    try:
        row = json.loads(_cache_path().read_text()).get(key)
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(row, dict) or not isinstance(row.get("active"), bool):
        return None
    at = row.get("at")
    return row["active"], float(at) if isinstance(at, (int, float)) else 0.0


def _write_disk(key: str, active: bool) -> None:
    path = _cache_path()
    try:
        try:
            rows: dict[str, Any] = json.loads(path.read_text())
            if not isinstance(rows, dict):
                rows = {}
        except (OSError, ValueError):
            rows = {}
        rows[key] = {"active": active, "at": time.time()}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows))
        tmp.replace(path)
    except OSError:
        pass  # a read-only home only costs the next start one read


def _read_me(config: Any) -> bool:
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
    return active_from_me(body)


def local_xyz_active() -> bool:
    """Whether xyz is active for this local process's caller now (see the module doc)."""
    from keel.config import load_config

    try:
        config = load_config()
    except Exception:  # noqa: BLE001 - an unreadable config cannot tell
        return False
    if not config.api_key:
        return False
    key = _key(config.api_url, config.api_key)
    if key in _PROCESS:
        return _PROCESS[key]
    cached = _read_disk(key)
    if cached is not None and time.time() - cached[1] < TTL_S:
        _PROCESS[key] = cached[0]
        return cached[0]
    try:
        active = _read_me(config)
    except Exception:  # noqa: BLE001 - could not tell: the last good answer, else crypto_only
        active = cached[0] if cached is not None else False
    else:
        _write_disk(key, active)
    _PROCESS[key] = active
    return active


def forget() -> None:
    """Test seam: drop the process cache (a new process)."""
    _PROCESS.clear()
