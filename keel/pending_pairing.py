"""A pairing one ``keel auth login --pair`` starts and a later one finishes.

At a terminal the command prints its code and waits. An agent's shell shows a
command's output only once the command ends, so there the code would appear when
it had already expired. With no terminal the command therefore answers at once
with the link and the code, and keeps the device code here; run again, it waits a
short while for the approval and signs in.

The device code collects the tokens, so it is stored as the login itself is: in
``~/.keel``, readable by its owner only, and never printed.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict

from keel import config
from keel.browser_login import Pairing, PairingCode, start_pairing, wait_for_approval
from keel.errors import AuthError


#: How long a run that finds a pairing open waits for its approval. Under the limits agents' shells put on a command.
PATIENCE_SECONDS = 60.0


def _path():
    return config.CONFIG_DIR / "pairing.json"


def clear() -> None:
    _path().unlink(missing_ok=True)


def _save(pairing: Pairing) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    clear()  # so the file is always made here, with this mode
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(
            {
                "shown": asdict(pairing.shown),
                "device_code": pairing.device_code,
                "interval": pairing.interval,
                "api_url": pairing.api_url,
                "expires_at": time.time() + pairing.shown.expires_in,
            },
            f,
        )


def _load(api_url: str) -> tuple[Pairing, float] | None:
    """The open pairing for this server and the seconds it has left; None when there is none to wait for."""
    try:
        stored = json.loads(_path().read_text())
        pairing = Pairing(
            shown=PairingCode(**stored["shown"]),
            device_code=stored["device_code"],
            interval=int(stored["interval"]),
            api_url=stored["api_url"],
        )
        left = float(stored["expires_at"]) - time.time()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if pairing.api_url != api_url or left <= pairing.interval:
        return None
    return pairing, left


def start_or_finish(api_url: str):
    """``(result, None)`` once approved, else ``(None, waiting)`` with what to tell the person.

    Raises AuthError when the code was denied or refused; the next run then starts a new one."""
    open_now = _load(api_url)
    if open_now is None:
        pairing = start_pairing(api_url)
        _save(pairing)
        return None, _waiting(pairing, pairing.shown.expires_in)
    pairing, left = open_now
    try:
        result = wait_for_approval(pairing, expires_in=left, patience=PATIENCE_SECONDS)
    except AuthError:
        clear()
        raise
    if result is None:
        return None, _waiting(pairing, left - PATIENCE_SECONDS)
    clear()
    return result, None


def _waiting(pairing: Pairing, left: float) -> dict:
    """The answer while a code is open. The keys are ``keel_auth_login``'s, plus the code."""
    left = max(0, int(left))
    shown = pairing.shown
    return {
        "authenticated": False,
        "sign_in": "waiting",
        "sign_in_url": shown.verification_uri_complete,
        "code": shown.user_code,
        "sign_in_seconds_left": left,
        "sign_in_line": (
            f"Not signed in yet. Open {shown.verification_uri_complete}, check that the page shows the code "
            f"{shown.user_code}, and approve. The code works for about {max(1, left // 60)} more minute(s)."
        ),
        "next": [
            "keel auth login --pair                   # run again: it finishes the sign-in once it is approved",
        ],
    }
