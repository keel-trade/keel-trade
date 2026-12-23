"""Generate the public skills manifest — `.well-known/skills/index.json`.

Renders ``services/keel-site/public/.well-known/skills/index.json``
(served at ``https://usekeel.io/.well-known/skills/index.json``) from
the live bundled-skill registry (``keel.skills.list_skills()``) — the
same source the CLI (``keel skills list``) and the MCP prompts surface
render from. Follows the Stripe-style shape (top-level ``skills`` array
of ``{name, description, ...}``) with per-skill install/usage pointers
(``install``, ``usage``, ``mcp_prompt``), since Keel skills ship inside the
``keel-trade`` package and the hosted MCP.

Served kit skills. Every bundled skill the public agent kit publishes
(``packages/keel-trade/public_kit/build_public_kit.py``: the listed set, so
``deploy-and-monitor`` stays out) ALSO carries ``url`` and ``files`` and is
served at ``public/.well-known/skills/<public name>/SKILL.md``. The public name
is the kit's ``keel-<package name>`` (``build_public_kit.public_skill_name``,
founder 2026-12-19), and such an entry's ``name`` IS that public name: web
installers build the file URL from ``name`` (Hermes: ``<base>/<name>/SKILL.md``;
it never reads ``url``), and the served file's frontmatter says the same name.
``usage`` and ``mcp_prompt`` keep the package name, which the CLI and the MCP
prompts answer to. That is the
well-known skills discovery shape (``{"skills": [{"name", "description",
"files": ["SKILL.md"]}]}``, each file fetched from
``<origin>/.well-known/skills/<name>/<file>``) that web installers such as the
Hermes skills hub read; they ignore the other keys. The served file is a byte
copy of the kit's generated copy in
``packages/keel-trade/public-overlay/skills/<public name>/SKILL.md`` (spec-valid
frontmatter, the store rendering), so the site, the public repo and every
store carry one text. The kit's own ``--check`` holds the overlay to a fresh
render; this builder, the drift test and ``check_surface_routing.py`` hold
the site copy to the overlay byte for byte.

Drift-gated by ``tests/test_skills_manifest.py`` (monorepo only): any
change to a skill's frontmatter without regeneration fails CI. Since
agent-surface 2.8 the file is ALSO a whole-file consumer of
``check_surface_routing.py`` (``--write`` renders it): the ``hosted``
block and the hosted-first install pointers come from
``shared/agent-surface.json`` + ``LISTED_EXCLUDED_SKILLS`` (Q-1467).

Site-only skills. A skill for a Keel product outside the keel-trade package
(no CLI, no MCP prompt; first ``keel-indicators``, the Indicators API) has its
source at ``services/keel-site/skills/<name>/SKILL.md`` and is listed in
``SITE_SKILLS``. While published, it gets an entry in this index (``url`` and
``files``, the shape web installers read) and a byte copy at
``public/.well-known/skills/<name>/SKILL.md``. It is published only while
its service is deployed in prod, read as the existence of that service's
``values-prod.yaml`` (which lands only with the service's go-live commit), so
an unrelated release cannot list a skill for an API prod does not run; the
go-live commit makes the drift test red until this script is re-run. The
wheel never carries these: they live outside ``keel/skills/``.

Regenerate:

    python packages/keel-trade/keel-sdk/scripts/build_skills_manifest.py

Never hand-edit the generated JSON.
"""

from __future__ import annotations

import functools
import json
import sys
from pathlib import Path


SDK_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SDK_ROOT.parents[2]
MANIFEST_PATH = (
    REPO_ROOT / "services" / "keel-site" / "public" / ".well-known" / "skills" / "index.json"
)
AGENT_SURFACE_PATH = REPO_ROOT / "shared" / "agent-surface.json"
SITE_ORIGIN = "https://usekeel.io"
SITE_SKILLS_ROOT = REPO_ROOT / "services" / "keel-site" / "skills"
#: The public agent kit: its builder (which names the skills it publishes) and
#: the overlay it writes the spec-valid SKILL.md copies into.
KIT_BUILDER = REPO_ROOT / "packages" / "keel-trade" / "public_kit" / "build_public_kit.py"
KIT_SKILLS_ROOT = REPO_ROOT / "packages" / "keel-trade" / "public-overlay" / "skills"

#: Site-only skills, in index order: name -> the repo-relative prod values file
#: of the service the skill is for. The skill is published while it exists.
SITE_SKILLS: dict[str, str] = {
    "keel-indicators": "infrastructure/helm/indicator-api/values-prod.yaml",
    "keel-trading-agent": "infrastructure/helm/keel-api/values-prod.yaml",
}

INSTALL_BLOCK = {
    "package": "keel-trade",
    "pypi": "https://pypi.org/project/keel-trade/",
    "command": "pipx install keel-trade",
    "mcp_server": "keel mcp serve",
    "mcp_registry": "io.github.keel-trade/keel-trade",
    "claude_desktop_bundle": (
        "https://github.com/keel-trade/keel-trade/releases/latest/download/keel-trade-latest.mcpb"
    ),
}


def _one_line(text: str) -> str:
    """Collapse multi-line frontmatter strings to a single line."""
    return " ".join(text.split())


def deployed_in_prod(prod_values: str) -> bool:
    """Whether the service is deployed in prod: its prod values file
    (repo-relative) exists. A service's ``values-prod.yaml`` lands only in its
    go-live commit, together with its prod ApplicationSet element, so the
    checked-in tree says what prod runs; a local run and the drift test agree
    with no shell or cluster read."""
    return (REPO_ROOT / prod_values).is_file()


def published_site_skills() -> list[str]:
    return [name for name, values in SITE_SKILLS.items() if deployed_in_prod(values)]


def site_skill_source(name: str) -> str:
    return (SITE_SKILLS_ROOT / name / "SKILL.md").read_text(encoding="utf-8")


def site_skill_frontmatter(name: str) -> dict:
    """The source's frontmatter, checked: its ``name`` is the directory's and
    it has a description."""
    import yaml

    parts = site_skill_source(name).split("---", 2)
    if len(parts) < 3 or parts[0].strip():
        raise ValueError(f"site skill {name!r}: SKILL.md has no leading --- frontmatter")
    fm = yaml.safe_load(parts[1]) or {}
    if fm.get("name") != name:
        raise ValueError(f"site skill {name!r}: frontmatter name is {fm.get('name')!r}")
    if not str(fm.get("description") or "").strip():
        raise ValueError(f"site skill {name!r}: frontmatter has no description")
    return fm


def served_skill_path(name: str) -> Path:
    """Where a served skill's SKILL.md lives in keel-site's public tree."""
    return MANIFEST_PATH.parent / name / "SKILL.md"


def served_skill_url(name: str) -> str:
    return f"{SITE_ORIGIN}/.well-known/skills/{name}/SKILL.md"


site_skill_served_path = served_skill_path


@functools.cache
def _load_kit_builder():
    """The public kit builder, loaded by path without writing bytecode beside it."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("build_public_kit", KIT_BUILDER)
    module = importlib.util.module_from_spec(spec)
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def kit_public_name(name: str) -> str:
    """The public kit's name for the package skill ``name`` (``keel-<name>``): its served folder, its served
    frontmatter ``name`` and its index ``name``. The mapping lives in the kit builder only."""
    return _load_kit_builder().public_skill_name(name)


def kit_skills() -> tuple[str, ...]:
    """The bundled skills the public kit publishes, in bundled order (the kit
    builder's own ``kit_skills``, so the rule that keeps ``deploy-and-monitor``
    out lives in one place)."""
    if str(SDK_ROOT) not in sys.path:
        sys.path.insert(0, str(SDK_ROOT))
    return tuple(_load_kit_builder().kit_skills())


def kit_skill_source(name: str) -> str:
    """The kit's generated SKILL.md for the package skill ``name``: the one source of the served copy."""
    path = KIT_SKILLS_ROOT / kit_public_name(name) / "SKILL.md"
    if not path.is_file():
        raise FileNotFoundError(
            f"{path.relative_to(REPO_ROOT)} is missing: the kit publishes {name!r} but its copy "
            "was not generated. Run python packages/keel-trade/public_kit/build_public_kit.py first."
        )
    return path.read_text(encoding="utf-8")


def site_skill_entry(name: str) -> dict:
    fm = site_skill_frontmatter(name)
    return {
        "name": name,
        "description": _one_line(fm["description"]),
        "url": served_skill_url(name),
        "files": ["SKILL.md"],
    }


def render_kit_skill_files() -> dict[str, str]:
    """Repo-relative served path -> content, for every skill the kit publishes:
    a byte copy of the kit's generated SKILL.md."""
    return {
        str(served_skill_path(kit_public_name(name)).relative_to(REPO_ROOT)): kit_skill_source(name)
        for name in kit_skills()
    }


def render_site_skill_files() -> dict[str, str]:
    """Repo-relative served path -> content, for every published site skill."""
    return {
        str(site_skill_served_path(name).relative_to(REPO_ROOT)): site_skill_source(name)
        for name in published_site_skills()
    }


def render_served_skill_files() -> dict[str, str]:
    """Every SKILL.md served beside the index: the kit's skills, then the published site-only ones."""
    return {**render_kit_skill_files(), **render_site_skill_files()}


def orphan_served_skill_files() -> list[Path]:
    """Files under ``.well-known/skills/<dir>/`` that no served skill accounts for
    (a site skill whose service is not in prod, a skill the kit stopped
    publishing, any extra file). They must not exist."""
    expected = {REPO_ROOT / rel for rel in render_served_skill_files()}
    root = MANIFEST_PATH.parent
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob("*/**/*") if p.is_file() and p not in expected)


def level1_every_org() -> bool:
    """Whether keel-api serves level 1, with the new hosted definitions, to every org: the kit builder's one reader of
    keel-api's registry defaults (``build_public_kit.level1_every_org``, QD-117)."""
    return _load_kit_builder().level1_every_org()


def prod_screens_every_host() -> bool:
    """Whether prod's hosted connector serves screens to every host: ``check_surface_routing``'s one reader of the
    mcp-server prod values (``prod_listed_screens_all_hosts``)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "check_surface_routing", Path(__file__).resolve().parent / "check_surface_routing.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.prod_listed_screens_all_hosts()


def hosted_skill_split() -> tuple[list[str], list[str]]:
    """``(served, excluded)``: the bundled skills the hosted connector serves EVERY caller, and the rest, in bundled
    order. The one owner of the hosted skill set for this index's ``hosted`` block and the published skill count
    (``check_surface_routing.compute_numbers()['skills_hosted']``).

    The listed profile withholds ``keel.mcp.server.listed_excluded_skills(level1=...)`` per caller: the excluded
    skills, less those a level 1 reader is admitted to (``deploy-and-monitor``'s level 1 text, Q-11033) while level 1
    is on for every org (:func:`level1_every_org`), and the screen skills unless prod serves screens to every host
    (:func:`prod_screens_every_host`). Until agent-surface-quality D6 this block subtracted both sets whatever prod
    served, so the index said seven while prod served nine (usage review report E §1.4)."""
    sys.path.insert(0, str(SDK_ROOT))
    from keel.mcp.server import (
        LISTED_EXCLUDED_SKILLS,
        LISTED_LEVEL1_ADMITTED_SKILLS,
        LISTED_SCREEN_SKILLS,
    )
    from keel.skills import BUNDLED_SKILLS

    withheld = set(LISTED_EXCLUDED_SKILLS)
    if level1_every_org():
        withheld -= set(LISTED_LEVEL1_ADMITTED_SKILLS)
    if not prod_screens_every_host():
        withheld |= set(LISTED_SCREEN_SKILLS)
    served = [name for name in BUNDLED_SKILLS if name not in withheld]
    excluded = [name for name in BUNDLED_SKILLS if name in withheld]
    return served, excluded


def build_manifest() -> dict:
    """Build the manifest dict from the live skill registry."""
    sys.path.insert(0, str(SDK_ROOT))
    from keel.skills import BUNDLED_SKILLS, list_skills

    surface = json.loads(AGENT_SURFACE_PATH.read_text(encoding="utf-8"))
    endpoint = surface["endpoint"]["hosted"]
    # The hosted endpoint as every caller is served it (agent-surface-quality D6: level 1 and prod's screens flag).
    served, excluded = hosted_skill_split()
    skills_map = list_skills()
    kit = set(kit_skills())
    skills = []
    for name in BUNDLED_SKILLS:
        skill = skills_map[name]
        entry = {"name": skill.name, "description": _one_line(skill.description)}
        if name in kit:
            public = kit_public_name(name)
            entry["name"] = public
            entry["url"] = served_skill_url(public)
            entry["files"] = ["SKILL.md"]
        entry.update(
            {
                "trigger": _one_line(skill.trigger),
                "install": "pipx install keel-trade",
                "usage": f"keel skills show {skill.name}",
                "mcp_prompt": skill.name,
            }
        )
        skills.append(entry)
    site = published_site_skills()
    skills.extend(site_skill_entry(name) for name in site)
    served_note = (
        " An entry with `url` and `files` has its SKILL.md served beside this index, at the `url`;"
        " its `name` is the served skill's: `keel-` plus the package skill name the CLI and the MCP prompt use."
        if kit or site
        else ""
    )
    site_note = " Entries without `mcp_prompt` are not in the package." if site else ""

    return {
        "product": "Keel",
        "website": "https://usekeel.io",
        "description": (
            "Agent skills for building, backtesting and reading systematic "
            "strategies on Hyperliquid. Each skill is an Anthropic Agent Skill: a "
            "markdown workflow plus composed platform knowledge. The hosted "
            "endpoint serves them through the keel_help tool; the keel-trade "
            "package bundles the same set for the CLI (`keel skills`) and the "
            "local stdio MCP server (prompts/list / prompts/get)." + served_note + site_note
        ),
        "hosted": {
            "endpoint": endpoint,
            "setup": surface["setup_page_url"],
            "tool_path": (
                'keel_help(topic="skills") lists them; keel_help(topic="skill:<name>") returns one'
            ),
            "served": served,
            "excluded": excluded,
        },
        "install": {
            "hosted_endpoint": endpoint,
            "hosted_setup": surface["setup_page_url"],
            **INSTALL_BLOCK,
            "docs": surface["agents_page_url"],
        },
        "skills": skills,
    }


def render_manifest() -> str:
    return json.dumps(build_manifest(), indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(render_manifest(), encoding="utf-8")
    print(f"wrote {MANIFEST_PATH}")
    for rel, text in render_served_skill_files().items():
        path = REPO_ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path}")
    for path in orphan_served_skill_files():
        path.unlink()
        if not any(path.parent.iterdir()):
            path.parent.rmdir()
        print(f"removed {path} (no served skill accounts for it)")


if __name__ == "__main__":
    main()
