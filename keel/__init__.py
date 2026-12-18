"""Keel Agent SDK — CLI and MCP server for AI-driven strategy development."""

# Kept equal to pyproject.toml's [project].version by
# tests/test_version.py — the fallback identity for contexts where the
# wheel metadata is absent (.mcpb bundle, source checkouts).
__version__ = "0.13.0"

# The first keel-trade release that carries screens (INV-71, spec 06 §D6.6):
# older wheels vendor a parser that refuses `Outputs`, so the screen reference
# states this version, and tests/test_screens_sdk_version.py binds the line,
# the CHANGELOG section and pyproject.toml to it. It never moves with later
# releases: it is the release screens arrived in.
SCREENS_MIN_SDK_VERSION = "0.10.0"


def connector_token(
    *,
    key: str | None = None,
    api_url: str | None = None,
    fresh: bool = False,
    resource: str | None = None,
):
    """A one-hour token for the hosted connector, from a connector key (``KEEL_CONNECTOR_KEY``).

    The Python form of ``keel connector token``; see :mod:`keel.connector`. Imported on call,
    so ``import keel`` stays as light as it was."""
    from keel.connector import connector_token as _connector_token

    return _connector_token(key=key, api_url=api_url, fresh=fresh, resource=resource)
