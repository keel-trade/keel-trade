"""One ``Idempotency-Key`` per logical write, and the one resend it makes safe (open list L2-13, L2-27).

keel-api's ``POST /v1/backtests`` (Q-6799) and ``POST /v1/records`` (Q-9913) take an ``Idempotency-Key``: a resent
request under the same key answers the run or record the first one made, nothing run, charged or written twice; the
same key with another body is refused (``idempotency_key_reused``). The client itself never resends a write whose
request reached the server (``keel.client``, Q-2273 L1), so without a key a timeout or an uncoded 5xx left the call
"may have been applied". With one, the write is resent once under the same key, as ``screener_run`` and
``research_run`` already do. A coded refusal is never resent: nothing was applied.
"""

from __future__ import annotations

import uuid
from typing import Any

from keel.errors import KeelError


#: The codes of a write failure whose answer was lost or carried no code (a timeout, a broken connection, an
#: uncoded 5xx): the write may have been applied, and only the same key makes resending it safe.
UNCODED = (None, "server_error", "error")


def write_key(kind: str) -> dict[str, str]:
    """A fresh ``Idempotency-Key`` header for one logical write of ``kind`` (``backtest``, ``record`` …)."""
    return {"Idempotency-Key": f"sdk-{kind}-{uuid.uuid4()}"}


def failure_code(err: KeelError) -> Any:
    """A refusal's code: the body's ``code`` when it has one, else the error's own."""
    detail = err.detail if isinstance(getattr(err, "detail", None), dict) else {}
    code = detail.get("code")
    return code if isinstance(code, str) else err.error_code


def post_keyed(
    client: Any, path: str, *, json: dict, kind: str, resend: bool = True, **params: Any
) -> Any:
    """``client.post`` with one key for the call; resent once under it on an uncoded failure when ``resend``.

    ``resend`` is False for a route that takes no key (the request still carries it, which such a route ignores)."""
    headers = write_key(kind)
    try:
        return client.post(path, json=json, headers=headers, **params)
    except KeelError as err:
        if not resend or failure_code(err) not in UNCODED:
            raise
        return client.post(path, json=json, headers=headers, **params)
