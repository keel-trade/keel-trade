#!/usr/bin/env python3
"""Release helpers for keel-trade's public release workflow (.github/workflows/release.yml).

One version, from the tag: the release workflow builds and publishes the wheel,
the sdist, the .mcpb bundle and the MCP Registry entry from this repository,
and every version string in them comes from the pushed tag `v<X.Y.Z>`. These
helpers are the checks and stamps that make that true, and they refuse rather
than guess:

  publisher     which repo publishes today (`.github/release-publisher`:
                `monorepo` while the private monorepo still uploads, `public`
                after the cutover); anything else is refused
  check-version the tag is `v<X.Y.Z>` and equals pyproject.toml's version AND
                keel/__init__.py's __version__
  dev-version   for a TestPyPI dry run: rewrite both to `<X.Y.Z>.dev<N>`
  stamp         stamp server.json (version, the PyPI package version, the
                .mcpb URL, version and sha256), glama.json (only if it
                carries a version) and every plugin/extension manifest in
                VERSIONED_MANIFESTS (each must carry a version) from the
                version and the built bundle; refuse if any other version
                string is left behind. Nothing is written unless every file
                stamps cleanly.

Stdlib only (Python 3.11+). Maintained in the Keel monorepo at
packages/keel-trade/public-overlay/.github/scripts/release_tools.py and tested
there (infrastructure/ci/public_release_workflow_test.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path


PUBLISHERS = ("monorepo", "public")
TAG_RE = re.compile(r"^v(\d+\.\d+\.\d+)$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
INIT_VERSION_RE = re.compile(r'^__version__ = "([^"]+)"$', re.MULTILINE)
# Any dotted release-shaped version inside a string (a URL, a field). The
# schema URL's date (2025-12-11) is dashed and does not match. A version may be
# followed by a dot that starts no further number ("since 0.9.0." or
# "keel-trade-0.9.0.mcpb"); "1.2.3.4" is not a version.
ANY_VERSION_RE = re.compile(r"(?<![\d.])\d+\.\d+\.\d+(?:\.dev\d+)?(?!\.?\d)")
# The plugin and extension manifests that carry the release's version (one
# version everywhere, spec 05 §4): the Claude plugin (plugins/keel-trade/, which
# the Claude directory reads on its own) and the Codex plugin
# (plugins/keel-trade-codex/) and the Grok plugin (plugins/keel-trade-grok/), one
# folder per consumer, the
# Gemini CLI extension and the portable plugin (Hermes), at the root. The
# marketplace file and the two MCP server files carry none
# (a plugin.json version wins over a marketplace entry's).
VERSIONED_MANIFESTS = (
    "plugins/keel-trade/.claude-plugin/plugin.json",
    "plugins/keel-trade-codex/.codex-plugin/plugin.json",
    "plugins/keel-trade-grok/.cursor-plugin/plugin.json",
    "plugins/keel-trade-hermes/plugin.json",
    "gemini-extension.json",
    "plugin.json",
)


class ReleaseError(RuntimeError):
    """A check refused; the message says what and why."""


def read_publisher(path: Path) -> str:
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ReleaseError(f"cannot read the publisher switch {path}: {exc}") from exc
    if value not in PUBLISHERS:
        raise ReleaseError(f"{path} says {value!r}; expected one of {PUBLISHERS}")
    return value


def _pyproject_version(root: Path) -> str:
    with (root / "pyproject.toml").open("rb") as f:
        return tomllib.load(f)["project"]["version"]


def _init_version(root: Path) -> str:
    text = (root / "keel" / "__init__.py").read_text(encoding="utf-8")
    found = INIT_VERSION_RE.findall(text)
    if len(found) != 1:
        raise ReleaseError(
            f"keel/__init__.py has {len(found)} __version__ lines; expected exactly 1"
        )
    return found[0]


def check_version(root: Path, tag: str) -> str:
    match = TAG_RE.match(tag)
    if not match:
        raise ReleaseError(f"tag {tag!r} is not v<X.Y.Z>")
    version = match.group(1)
    py, init = _pyproject_version(root), _init_version(root)
    if py != version or init != version:
        raise ReleaseError(
            f"tag {tag} says {version}, pyproject.toml says {py}, keel/__init__.py says {init}; all three must agree"
        )
    return version


def dev_version(root: Path, number: str) -> str:
    if not number.isdigit():
        raise ReleaseError(f"dev number {number!r} is not digits")
    base = _pyproject_version(root)
    if not VERSION_RE.match(base) or _init_version(root) != base:
        raise ReleaseError(
            f"pyproject.toml ({base}) and keel/__init__.py must agree on a plain X.Y.Z first"
        )
    new = f"{base}.dev{number}"
    pyproject = root / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    old_line = f'version = "{base}"'
    if text.count(old_line) != 1:
        raise ReleaseError(
            f"pyproject.toml has {text.count(old_line)} lines {old_line!r}; expected exactly 1"
        )
    pyproject.write_text(text.replace(old_line, f'version = "{new}"'), encoding="utf-8")
    init = root / "keel" / "__init__.py"
    init_text = init.read_text(encoding="utf-8")
    init.write_text(
        init_text.replace(f'__version__ = "{base}"', f'__version__ = "{new}"'), encoding="utf-8"
    )
    if _pyproject_version(root) != new or _init_version(root) != new:
        raise ReleaseError("dev version did not land in both files")
    return new


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def stamp_server(server: dict, version: str, mcpb_sha256: str, repo: str) -> dict:
    """server.json for this release. Refuses a shape it cannot stamp completely."""
    owner = repo.split("/")[0]
    name = server.get("name", "")
    # GitHub OIDC grants this repo's workflow io.github.<owner>/* only.
    if not name.startswith(f"io.github.{owner}/"):
        raise ReleaseError(
            f"server.json name {name!r} is outside io.github.{owner}/*, which this repo's OIDC can publish"
        )
    if not re.fullmatch(r"[0-9a-f]{64}", mcpb_sha256):
        raise ReleaseError(f"not a sha256: {mcpb_sha256!r}")
    packages = server.get("packages", [])
    pypi = [p for p in packages if p.get("registryType") == "pypi"]
    mcpb = [p for p in packages if p.get("registryType") == "mcpb"]
    if len(pypi) != 1 or len(mcpb) != 1 or len(packages) != 2:
        raise ReleaseError(
            f"server.json packages are {[p.get('registryType') for p in packages]}; expected exactly one pypi and one mcpb"
        )
    server["version"] = version
    pypi[0]["version"] = version
    mcpb[0]["version"] = version
    mcpb[0]["identifier"] = (
        f"https://github.com/{repo}/releases/download/v{version}/keel-trade-{version}.mcpb"
    )
    mcpb[0]["fileSha256"] = mcpb_sha256
    stale = sorted({v for s in _strings(server) for v in ANY_VERSION_RE.findall(s) if v != version})
    if stale:
        raise ReleaseError(f"server.json still carries other versions after stamping: {stale}")
    return server


def stamp_glama(glama: dict, version: str) -> tuple[dict, bool]:
    """glama.json carries no version today; stamp it only if it ever does."""
    if "version" in glama:
        glama["version"] = version
        return glama, True
    return glama, False


def stamp_manifest(doc: dict, version: str, label: str) -> dict:
    """A plugin/extension manifest for this release: its top-level version set,
    refused if it carries none or still names another version anywhere."""
    if not isinstance(doc.get("version"), str):
        raise ReleaseError(f"{label} carries no version string to stamp")
    doc["version"] = version
    # A `$schema` URL names the schema's own version (the portable plugin's
    # agent-plugins.org/schemas/1.0.0/...), never the release's: not scanned.
    body = {k: v for k, v in doc.items() if k != "$schema"}
    stale = sorted({v for s in _strings(body) for v in ANY_VERSION_RE.findall(s) if v != version})
    if stale:
        raise ReleaseError(f"{label} still carries other versions after stamping: {stale}")
    return doc


def _write_json(path: Path, doc: dict) -> None:
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="keel-trade release helpers")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("publisher")
    p.add_argument("--file", type=Path, default=Path(".github/release-publisher"))
    c = sub.add_parser("check-version")
    c.add_argument("--root", type=Path, default=Path("."))
    c.add_argument("--tag", required=True)
    d = sub.add_parser("dev-version")
    d.add_argument("--root", type=Path, default=Path("."))
    d.add_argument("--number", required=True)
    s = sub.add_parser("stamp")
    s.add_argument("--version", required=True)
    s.add_argument("--mcpb", type=Path, required=True)
    s.add_argument("--repo", required=True)
    s.add_argument("--server", type=Path, default=Path("server.json"))
    s.add_argument("--glama", type=Path, default=Path("glama.json"))
    s.add_argument(
        "--root",
        type=Path,
        default=None,
        help="where VERSIONED_MANIFESTS live (default: server.json's directory)",
    )
    args = parser.parse_args(argv)

    try:
        if args.cmd == "publisher":
            print(read_publisher(args.file))
        elif args.cmd == "check-version":
            print(check_version(args.root, args.tag))
        elif args.cmd == "dev-version":
            print(dev_version(args.root, args.number))
        else:
            if not VERSION_RE.match(args.version):
                raise ReleaseError(f"{args.version!r} is not X.Y.Z")
            if not args.mcpb.is_file():
                raise ReleaseError(f"bundle {args.mcpb} does not exist")
            server = stamp_server(
                json.loads(args.server.read_text(encoding="utf-8")),
                args.version,
                sha256_file(args.mcpb),
                args.repo,
            )
            glama, stamped = stamp_glama(
                json.loads(args.glama.read_text(encoding="utf-8")), args.version
            )
            root = args.root if args.root is not None else args.server.parent
            manifests = {}
            for rel in VERSIONED_MANIFESTS:
                path = root / rel
                if not path.is_file():
                    raise ReleaseError(f"manifest {path} does not exist")
                manifests[path] = stamp_manifest(
                    json.loads(path.read_text(encoding="utf-8")), args.version, rel
                )
            # Every file stamped cleanly: only now write any of them.
            _write_json(args.server, server)
            if stamped:
                _write_json(args.glama, glama)
            for path, doc in manifests.items():
                _write_json(path, doc)
            print(
                f"stamped server.json and {len(manifests)} manifests to {args.version}; "
                f"glama.json {'stamped' if stamped else 'has no version'}"
            )
    except ReleaseError as exc:
        print(f"release-tools: REFUSED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
