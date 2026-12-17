"""A share id from whatever is pasted where a share id goes (level 1, tool spec T14).

A person holds a share LINK (``https://app.usekeel.io/share/<id>?ref=…``); every tool that takes a share took only
the bare id, so the link had to be cut by hand. And an id may begin with ``-`` (it is url-safe base64), which a CLI
reads as an option when it is a bare positional (finding D31). :func:`share_id_of` is the one parser: an id, a share
link, or the path form ``share/<id>``, which never begins with ``-``.

It only FINDS the id. Whether the id names a share, and of which kind, is the service's answer as before: a value
this does not recognise is returned unchanged and refused by the route it is sent to, in that route's own words.

A tool applies it to its share argument through :func:`share_argument`, which does so only while level 1 is on for
the caller: off, the argument is sent as it was given, which is today's call.

Quick Start:
    >>> share_id_of("https://app.usekeel.io/share/RLPLF4EaUX7IlFFP5hBRmk?ref=AB12")
    'RLPLF4EaUX7IlFFP5hBRmk'
    >>> share_id_of("share/-dXjURKqWPs8CZ4eXdqA")
    '-dXjURKqWPs8CZ4eXdqA'
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit


__all__ = ["share_argument", "share_id_of"]

#: A share id as Keel mints them: url-safe base64, 21 characters (a strategy, backtest, live or paper link), 22 (a
#: screen) or 23 (a study). The bounds are loose on purpose: this finds an id, the service judges it.
_ID = r"[A-Za-z0-9_-]{16,32}"
_BARE = re.compile(rf"^{_ID}$")
#: ``…/share/<id>`` (the app's and the site's page, and its ``/card/<n>`` child) or ``…/s/<id>`` (the API's read).
_IN_PATH = re.compile(rf"(?:^|/)(?:share|s)/({_ID})(?:/|$)")


def share_id_of(value: Any) -> Any:
    """The share id in ``value``: the id itself, a share link, or ``share/<id>``. Anything else comes back
    unchanged (a non-string, an id of another shape, a link to some other page)."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text or _BARE.match(text):
        return text or value
    # A link's query (`?ref=…&ch=…`) and fragment are not part of the id; a value with no scheme is a path.
    path = urlsplit(text).path if "://" in text else text.split("?", 1)[0].split("#", 1)[0]
    found = _IN_PATH.search(path)
    return found.group(1) if found else value


def share_argument(value: Any) -> Any:
    """``value`` as a tool sends it: its share id (:func:`share_id_of`) while level 1 is on for this caller, else
    exactly what was given (today's call).

    A bare id, which is every call made today, is returned without asking whether level 1 is on: the switch is
    read only for a value that is not an id, which today's service refuses whatever it is."""
    if not isinstance(value, str) or _BARE.match(value.strip()):
        return value
    found = share_id_of(value)
    if found == value:
        return value
    from ._toolsets import level1_on

    return found if level1_on() else value
