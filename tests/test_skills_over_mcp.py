"""Keel's skills over MCP: the Skills extension, served per caller (QD-95; lane E2, round L2; spike §6).

Every test drives a real ``create_server()`` through fastmcp's in-memory client, which negotiates protocol
2026-07-28 (or 2025-11-25 in ``mode="legacy"``) exactly as a host does. Most tests name a test-only list; the
"shipped list" arms read ``SERVED_OVER_MCP`` as it ships (three skills since fix round 2).

The caller's level 1 state is bound around the client session with ``level1_context``, as the hosted server's HTTP
shell binds it (``services/mcp-server/src/main.py``); the unbound local read is test 5's.

``test_the_sdk_knows_the_capability`` is an expected failure until the integrator adds ``skills_over_mcp`` to
``_toolsets.LEVEL1_PENDING_CAPABILITIES`` (handoffs/RL2-E2.md); every other test adds the name for itself.

SEEDS (2026-12-15, a scratch copy of the SDK, each reverted by reversing the edit, the file green after each):
1. ``skill_files_for`` keeps its first answer for every later caller (a module-level memo): 11 tests red, among
   them ``test_each_caller_gets_its_own_rendering`` and ``test_a_level1_content_fence_moves_the_digest``;
   ``test_a_rendering_frozen_at_import_would_be_caught`` runs that seed on every run.
2. ``register_skills_over_mcp`` adds no fence middleware: the three off-caller arms, the empty-list arm and the
   legacy off arm red (discover advertises the extension and ``skills/list`` answers instead of today's
   ``Method not found``); every list stays today's, because the catalog is empty for that caller.
3. ``served_skill_names`` ignores the listed exclusions: ``test_each_caller_gets_its_own_rendering`` reds
   (``screen-creation`` reaches the listed caller with screens off).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
from contextlib import contextmanager

import httpx
import pytest
import respx


if os.environ.get("CI"):
    import fastmcp.skills  # noqa: F401  # CI installs the lock's fastmcp 4.2.9: a missing package is a red here
else:
    pytest.importorskip(
        "fastmcp.skills", reason="skills over MCP need fastmcp>=4.2.9 (the SDK's pin)"
    )

from fastmcp import Client  # noqa: E402
from fastmcp.skills.client import SkillsClientExtension  # noqa: E402
from fastmcp.skills.models import (  # noqa: E402
    GetSkillParams,
    GetSkillRequest,
    GetSkillResult,
    ListSkillsParams,
    ListSkillsRequest,
    ListSkillsResult,
)
from keel import skills  # noqa: E402
from keel.mcp import skills_over_mcp as som  # noqa: E402
from keel.mcp.server import create_server  # noqa: E402
from keel.skills import BUNDLED_SKILLS, level1_withheld, render_store  # noqa: E402
from keel.tools.outcomes import _l1_local, _toolsets  # noqa: E402
from keel.tools.outcomes._toolsets import LEVEL1_OFF, Level1State, level1_context  # noqa: E402
from mcp.shared.exceptions import MCPError  # noqa: E402


_SDK_KNOWS_THE_CAPABILITY = som.SKILLS_CAPABILITY in _toolsets.LEVEL1_CAPABILITIES
ON = Level1State(on=True, capabilities=frozenset({som.SKILLS_CAPABILITY}))
ON_WITHOUT = Level1State(
    on=True, capabilities=frozenset({"records"})
)  # level 1 on, this capability not listed
API = "https://keel-api.test"
SCANNED_FILE_CAP = 100 * 1024  # Claude Code: a scanned skill's text file
SCANNED_SKILL_CAP = 400 * 1024  # Claude Code: a scanned skill
SHOWN_PER_SERVER = 100  # Claude Code: skills shown per server
#: The skills a served list may name: every bundled skill whose level 1 text is not withheld (F167; the guard in
#: ``served_skill_names`` refuses the rest). The mechanism arms serve these where they served every skill.
SERVABLE = tuple(n for n in BUNDLED_SKILLS if not level1_withheld(n))
TOKEN_BUDGET = 5_000  # tests/test_skills.py's activation budget, len // 4


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    """A local full-profile process with the capability known to the SDK (the integrator's
    ``LEVEL1_PENDING_CAPABILITIES`` line; ``test_the_sdk_knows_the_capability`` holds it)."""
    monkeypatch.delenv("KEEL_EXECUTION_MODE", raising=False)
    monkeypatch.delenv("KEEL_SERVER_PROFILE", raising=False)
    monkeypatch.delenv("KEEL_LISTED_SCREENS_HOSTS", raising=False)
    if som.SKILLS_CAPABILITY not in _toolsets.LEVEL1_CAPABILITIES:
        monkeypatch.setattr(
            _toolsets,
            "LEVEL1_CAPABILITIES",
            _toolsets.LEVEL1_CAPABILITIES | {som.SKILLS_CAPABILITY},
        )
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()
    yield
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()


def _serve(monkeypatch, *names: str) -> None:
    monkeypatch.setattr(som, "SERVED_OVER_MCP", tuple(names))


def _today():
    """``create_server()`` with no skills over MCP: today's server, whether or not ``create_server`` registers them
    (the integrator's line in ``keel/mcp/server.py``)."""
    real = som.register_skills_over_mcp
    som.register_skills_over_mcp = lambda mcp: None
    try:
        server = create_server()
    finally:
        som.register_skills_over_mcp = real
    assert not som.is_registered(server)
    return server


def _served():
    server = create_server()
    som.register_skills_over_mcp(server)
    assert som.is_registered(server)
    return server


def _dump(model):
    return model.model_dump(by_alias=True, mode="json", exclude_none=True)


@contextmanager
def _as(state: Level1State | None):
    if state is None:
        yield
    else:
        with level1_context(state):
            yield


async def _attempt(call) -> dict:
    """A request's result, or its error as the wire carries it (code, message, data)."""
    try:
        return {"result": _dump(await call)}
    except MCPError as exc:
        return {
            "error": {"code": exc.error.code, "message": exc.error.message, "data": exc.error.data}
        }


async def _surface(server, state: Level1State | None, *, mode: str = "auto") -> dict:
    """What a host reads from ``server`` as a caller in ``state``: the opening result, the lists, and the Skills
    methods and a ``skill://`` read sent raw, whatever the server advertises."""
    uri = "skill://backtest-and-analyze/SKILL.md"
    with _as(state):
        async with Client(server, mode=mode, extensions=[SkillsClientExtension()]) as client:
            out = {"protocol": client.protocol_version}
            if client.initialize_result is not None:
                out["opened"] = _dump(client.initialize_result)
            else:
                out["opened"] = _dump(await client.session.discover())
            out["resources"] = [_dump(r) for r in await client.list_resources()]
            out["templates"] = [_dump(t) for t in await client.list_resource_templates()]
            out["prompts"] = [_dump(p) for p in await client.list_prompts()]
            session = client.session
            out["skills_list"] = await _attempt(
                session.send_request(ListSkillsRequest(params=ListSkillsParams()), ListSkillsResult)
            )
            out["skills_get"] = await _attempt(
                session.send_request(
                    GetSkillRequest(params=GetSkillParams(uri=uri)), GetSkillResult
                )
            )
            out["skill_read"] = await _attempt(session.read_resource(uri))
            return out


async def _read_all(server, state: Level1State) -> dict[str, dict]:
    """Every served skill as the caller reads it: the entry, the verified read, and the plain resource read."""
    with _as(state):
        async with Client(server, extensions=[SkillsClientExtension()]) as client:
            listed = await client.list_skills_mcp(cache_mode="bypass")
            out = {}
            for entry in listed.skills:
                skill = await client.read_skill(
                    entry.uri, cache_mode="bypass"
                )  # verifies size and sha256
                got = await client.get_skill(entry.uri, cache_mode="bypass")
                contents = await client.read_resource(entry.uri)
                out[entry.uri] = {
                    "entry": entry,
                    "got": got,
                    "files": dict(skill.files),
                    "read": contents[0].text.encode("utf-8"),
                    "list_wire": _dump(listed),
                }
            return out


def _digests(read: dict[str, dict]) -> dict[str, str]:
    return {uri: r["entry"].resources[0].digest for uri, r in read.items()}


# ── 1. an on caller: coherence ─────────────────────────────────────────────


def test_an_on_caller_lists_and_reads_each_served_skill_with_its_real_digest(monkeypatch):
    _serve(monkeypatch, "backtest-and-analyze", "deploy-and-monitor", "screen-creation")
    server = _served()
    read = asyncio.run(_read_all(server, ON))

    assert read, "non-vacuity: the on caller is served skills"
    assert sorted(read) == [f"skill://{n}/SKILL.md" for n in sorted(som.SERVED_OVER_MCP)]
    with level1_context(ON):
        expected = som.skill_files_for()
    for uri, r in read.items():
        name = uri.removeprefix("skill://").removesuffix("/SKILL.md")
        entry = r["entry"]
        assert entry.frontmatter.root["name"] == name  # the last path segment is the name
        assert set(entry.frontmatter.root) == {"name", "description"}
        [resource] = entry.resources
        raw = r["files"]["SKILL.md"]
        assert resource.digest == "sha256:" + hashlib.sha256(raw).hexdigest()
        assert resource.size == len(raw)
        # the bytes promised, the bytes read as a plain resource, and the store rendering are one
        assert r["read"] == raw == expected[name]
        assert raw.decode() == render_store(name, profile="full", level1=True)
        assert _dump(r["got"]) == _dump(entry)


# ── 2. per caller ──────────────────────────────────────────────────────────


def _per_caller(monkeypatch, profile: str, screens: bool) -> dict[str, str]:
    monkeypatch.setenv("KEEL_SERVER_PROFILE", profile)
    if screens:
        monkeypatch.setenv("KEEL_LISTED_SCREENS_HOSTS", "all")
    else:
        monkeypatch.delenv("KEEL_LISTED_SCREENS_HOSTS", raising=False)
    return _digests(asyncio.run(_read_all(_served(), ON)))


def test_each_caller_gets_its_own_rendering(monkeypatch):
    _serve(monkeypatch, *SERVABLE)
    full = _per_caller(monkeypatch, "full", screens=False)
    listed = _per_caller(monkeypatch, "listed", screens=False)
    listed_screens = _per_caller(monkeypatch, "listed", screens=True)

    names = {
        p: {u.split("/")[2] for u in d}
        for p, d in (("full", full), ("listed", listed), ("ls", listed_screens))
    }
    assert names["full"] == set(SERVABLE)
    # Q-11033: the listed profile serves deploy-and-monitor's level 1 text (paper, monitoring, the app hand-off).
    assert names["listed"] == set(SERVABLE) - {"screen-creation"}
    assert names["ls"] == set(SERVABLE)
    # A profile fence moves the bytes: a skill that carries one has another digest on the listed profile. Read over
    # the screens-on listing: since lane E1 (round L2b) the level 1 text's profile fence is screen-creation's refresh
    # line, and the five removed skills render no level 1 text.
    fenced = [
        n
        for n in names["ls"]
        if render_store(n, profile="full", level1=True)
        != render_store(n, profile="listed", level1=True)
    ]
    assert fenced, "non-vacuity: some served skill carries a profile fence"
    for n in fenced:
        uri = f"skill://{n}/SKILL.md"
        assert full[uri] != listed_screens[uri]
        if n in names["listed"]:
            assert listed[uri] == listed_screens[uri]


def test_a_level1_content_fence_moves_the_digest(monkeypatch):
    _serve(monkeypatch, "backtest-and-analyze")
    uri = "skill://backtest-and-analyze/SKILL.md"
    before = _digests(asyncio.run(_read_all(_served(), ON)))[uri]
    real = skills._read_skill_file
    monkeypatch.setattr(
        skills,
        "_read_skill_file",
        lambda n: (
            real(n) + "<!-- level1: on -->\nA level 1 line.\n<!-- /level1 -->\n"
            if n == "backtest-and-analyze"
            else real(n)
        ),
    )
    skills.load_skill.cache_clear()
    after = asyncio.run(_read_all(_served(), ON))
    assert after[uri]["entry"].resources[0].digest != before
    assert b"A level 1 line." in after[uri]["files"]["SKILL.md"]


def test_a_rendering_frozen_at_import_would_be_caught(monkeypatch):
    """Seed 1 run every time: a provider that renders once and serves that to every caller gives two callers the
    same digest, so the per-caller assertion above cannot pass vacuously."""
    _serve(monkeypatch, *SERVABLE)
    real = som.skill_files_for
    frozen: dict = {}

    def once(state=None):
        if not frozen:
            frozen.update(real(state))
        return dict(frozen)

    monkeypatch.setattr(som, "skill_files_for", once)
    full = _per_caller(monkeypatch, "full", screens=False)
    listed = _per_caller(monkeypatch, "listed", screens=False)
    shared = set(full) & set(listed)
    assert shared and all(full[u] == listed[u] for u in shared)


# ── 3. an off caller: today's surface, byte for byte ──────────────────────


@pytest.mark.parametrize(
    "state", [None, LEVEL1_OFF, ON_WITHOUT], ids=["unbound", "off", "on-without-capability"]
)
def test_an_off_caller_sees_todays_surface_byte_for_byte(monkeypatch, state):
    _serve(monkeypatch, *SERVABLE)
    today = asyncio.run(_surface(_today(), state))
    served = asyncio.run(_surface(_served(), state))

    assert served["protocol"] == today["protocol"] == "2026-07-28"
    assert served == today  # discover, the three lists, the Skills methods and a skill:// read
    assert som.SKILLS_EXTENSION_ID not in (served["opened"]["capabilities"].get("extensions") or {})
    assert not [r for r in served["resources"] if r["uri"].startswith("skill://")]
    assert served["skills_list"]["error"]["message"] == "Method not found"
    # non-vacuity: today's surface is a real one, and the served server does serve an on caller
    assert len(today["prompts"]) >= 8 and today["resources"]
    assert "result" in asyncio.run(_surface(_served(), ON))["skills_list"]


def test_an_on_caller_is_advertised_the_extension(monkeypatch):
    _serve(monkeypatch, "backtest-and-analyze")
    on = asyncio.run(_surface(_served(), ON))
    assert som.SKILLS_EXTENSION_ID in on["opened"]["capabilities"]["extensions"]
    assert [s["uri"] for s in on["skills_list"]["result"]["skills"]] == [
        "skill://backtest-and-analyze/SKILL.md"
    ]
    assert on["skills_get"]["result"]["skill"]["uri"] == "skill://backtest-and-analyze/SKILL.md"
    assert "result" in on["skill_read"]


def test_nothing_is_served_while_the_list_is_empty(monkeypatch):
    """Round L2 ships SERVED_OVER_MCP empty: even an on caller reads today's surface."""
    _serve(monkeypatch)
    today = asyncio.run(_surface(_today(), ON))
    served = asyncio.run(_surface(_served(), ON))
    assert served == today
    assert som.SERVED_OVER_MCP == ()


def test_a_skill_outside_the_served_list_is_never_served(monkeypatch):
    _serve(monkeypatch, "backtest-and-analyze")
    server = _served()

    async def probe():
        with level1_context(ON):
            async with Client(server, extensions=[SkillsClientExtension()]) as client:
                uris = [s.uri for s in (await client.list_skills_mcp(cache_mode="bypass")).skills]
                resources = [str(r.uri) for r in await client.list_resources()]
                with pytest.raises(Exception, match="Unknown skill URI"):
                    await client.get_skill(
                        "skill://strategy-creation/SKILL.md", cache_mode="bypass"
                    )
                with pytest.raises(Exception):
                    await client.read_resource("skill://strategy-creation/SKILL.md")
                return uris, resources

    uris, resources = asyncio.run(probe())
    assert uris == ["skill://backtest-and-analyze/SKILL.md"]
    assert not [u for u in resources if u.startswith("skill://") and "backtest-and-analyze" not in u]


def test_an_unknown_name_in_the_served_list_raises(monkeypatch):
    _serve(monkeypatch, "backtest-and-analyze", "not-a-skill")
    with pytest.raises(ValueError, match="not-a-skill"):
        som.served_skill_names(ON)


# ── 4. caps ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("profile", ["full", "listed"])
def test_every_served_rendering_fits_the_hosts_caps(monkeypatch, profile):
    _serve(monkeypatch, *SERVABLE)
    monkeypatch.setenv("KEEL_SERVER_PROFILE", profile)
    monkeypatch.setenv("KEEL_LISTED_SCREENS_HOSTS", "all")
    with level1_context(ON):
        files = som.skill_files_for()
    assert files and len(files) <= SHOWN_PER_SERVER
    for name, raw in files.items():
        assert len(raw) <= SCANNED_FILE_CAP and len(raw) <= SCANNED_SKILL_CAP, name
        assert len(raw.decode()) // 4 <= TOKEN_BUDGET, name
        description = skills.load_skill(name).description
        assert 1 <= len(" ".join(description.split())) <= 1024, name


# ── 5. no request context ──────────────────────────────────────────────────


def _load(provider) -> list:
    return asyncio.run(provider.load_skills())


def test_load_skills_with_nothing_bound_never_raises_and_reads_at_most_once(
    monkeypatch, real_local_level1_read
):
    _l1_local.forget()
    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    monkeypatch.setenv("KEEL_API_URL", API)
    me = {
        "level1": {
            "state": "on",
            "capabilities": [som.SKILLS_CAPABILITY],
            "hosted_definitions": "reviewed",
        }
    }
    provider = som.catalog_provider()
    with respx.mock(assert_all_mocked=True) as mock:
        route = mock.get(f"{API}/v1/me").mock(return_value=httpx.Response(200, json=me))
        _serve(monkeypatch)
        assert _load(provider) == [] and route.call_count == 0  # an empty list reads nothing
        _serve(monkeypatch, "backtest-and-analyze")
        first, second = _load(provider), _load(provider)
        assert [s.name for s in first] == [s.name for s in second] == ["backtest-and-analyze"]
        assert route.call_count == 1  # the cached local read, once per process
        monkeypatch.setenv("KEEL_SERVER_PROFILE", "listed")
        assert _load(provider) == []  # unbound on the listed profile is off, with no request
        assert route.call_count == 1


def test_a_failed_local_read_serves_nothing_and_raises_nothing(monkeypatch, real_local_level1_read):
    _l1_local.forget()
    monkeypatch.setenv("KEEL_API_KEY", "keel_test_key")
    monkeypatch.setenv("KEEL_API_URL", API)
    _serve(monkeypatch, "backtest-and-analyze")
    with respx.mock(assert_all_mocked=True) as mock:
        mock.get(f"{API}/v1/me").mock(side_effect=httpx.ConnectError("down"))
        assert _load(som.catalog_provider()) == []


# ── 6. a legacy connection ─────────────────────────────────────────────────


@pytest.mark.parametrize("state", [LEVEL1_OFF, ON], ids=["off", "on"])
def test_a_2025_11_25_client_sees_no_skills_and_todays_handshake(monkeypatch, state):
    _serve(monkeypatch, "backtest-and-analyze")
    today = asyncio.run(_surface(_today(), state, mode="legacy"))
    served = asyncio.run(_surface(_served(), state, mode="legacy"))
    assert served["protocol"] == "2025-11-25"
    assert "extensions" not in served["opened"]["capabilities"]
    assert (
        served["skills_list"]["error"]["code"] == -32601
    )  # METHOD_NOT_FOUND on every legacy connection
    assert served["prompts"] == today["prompts"] and len(today["prompts"]) >= 8
    keel_resources = [r for r in served["resources"] if r["uri"].startswith("keel://")]
    assert keel_resources and keel_resources == [
        r for r in today["resources"] if r["uri"].startswith("keel://")
    ]
    if state is LEVEL1_OFF:
        assert served == today
    else:  # the on caller: still no skill on a legacy connection, only fastmcp's own words for the refusal
        assert "not available at protocol version" in served["skills_list"]["error"]["message"]


# ── 9. cache scope ─────────────────────────────────────────────────────────


def test_every_skills_result_is_private_to_the_caller(monkeypatch):
    _serve(monkeypatch, "backtest-and-analyze")
    read = asyncio.run(_read_all(_served(), ON))
    [r] = read.values()
    assert r["list_wire"]["cacheScope"] == "private" and r["list_wire"]["ttlMs"] == 0
    assert _dump(r["got"])  # skills/get's entry; its result envelope is checked below

    on = asyncio.run(_surface(_served(), ON))
    for key in ("skills_list", "skills_get", "skill_read"):
        assert on[key]["result"]["cacheScope"] == "private", key
        assert on[key]["result"]["ttlMs"] == 0, key


# ── the switch's own guards ────────────────────────────────────────────────


def test_registration_refuses_a_capability_the_sdk_does_not_know(monkeypatch):
    monkeypatch.setattr(
        _toolsets,
        "LEVEL1_CAPABILITIES",
        frozenset(_toolsets.LEVEL1_CAPABILITIES - {som.SKILLS_CAPABILITY}),
    )
    server = _today()
    with pytest.raises(ValueError, match=som.SKILLS_CAPABILITY):
        som.register_skills_over_mcp(server)


def test_registration_is_idempotent():
    server = _served()
    providers = len(server.providers)
    som.register_skills_over_mcp(server)
    assert len(server.providers) == providers


def test_the_served_list_is_the_skill_test_result():
    """QD-95 point 2: a skill is served over MCP only once it passes the skill test. Skill test 2
    (``SCORES-skills2.md`` §7, fix round 2) served three; skill test 3 (lane SKILLS, Q-11030) measures the other six."""
    assert set(som.SERVED_OVER_MCP) == {
        "strategy-creation",
        "screen-creation",
        "strategy-fork-and-iterate",
        "backtest-and-analyze",
        "overfit-check",
        "deploy-and-monitor",
        "portfolio-review",
        "component-discovery",
        "recover-from-error",
    }
    assert len(som.SERVED_OVER_MCP) == len(set(som.SERVED_OVER_MCP))
    assert set(som.SERVED_OVER_MCP) <= set(BUNDLED_SKILLS)


def _served_or_held_gaps(served, held) -> list[str]:
    """What breaks the rule that every bundled skill is served over MCP or held with a written reason (Q-11032)."""
    gaps = [f"{n}: neither served nor held" for n in BUNDLED_SKILLS if n not in served and n not in held]
    gaps += [f"{n}: both served and held" for n in set(served) & set(held)]
    gaps += [f"{n}: held with no reason" for n, why in held.items() if not str(why).strip()]
    gaps += [f"{n}: not a bundled skill" for n in set(served) | set(held) if n not in BUNDLED_SKILLS]
    return gaps


def test_every_bundled_skill_is_served_or_held_with_a_reason():
    """Q-11032: the served list was an allow-list, so six bundled skills sat unserved with no reason anywhere but a
    comment, and the founder asked why. Now each is served, or ``HELD_FROM_MCP`` says what holds it.

    SEED (2026-12-17, reversed by reversing the exact edit): ``"strategy-creation"`` removed from ``HELD_FROM_MCP``
    while it is not served -> this arm reds naming it ("neither served nor held"); the control below stays green."""
    assert not _served_or_held_gaps(som.SERVED_OVER_MCP, som.HELD_FROM_MCP)
    assert len(som.SERVED_OVER_MCP) + len(som.HELD_FROM_MCP) == len(BUNDLED_SKILLS) == 9


def test_control_the_served_or_held_check_names_each_gap():
    """Control: the same check fires on each kind of gap, so the arm above is not green for the wrong reason."""
    some, rest = BUNDLED_SKILLS[0], BUNDLED_SKILLS[1:]
    assert len(_served_or_held_gaps((), {})) == len(BUNDLED_SKILLS)
    assert _served_or_held_gaps(rest, {}) == [f"{some}: neither served nor held"]
    assert _served_or_held_gaps(BUNDLED_SKILLS, {some: "why"}) == [f"{some}: both served and held"]
    assert _served_or_held_gaps(rest, {some: " "}) == [f"{some}: held with no reason"]
    assert _served_or_held_gaps(BUNDLED_SKILLS, {}) == []


# ── the shipped list (fix round 2): off is today, on is the three with their level 1 text ──────────────────────


@pytest.mark.parametrize(
    "state", [None, LEVEL1_OFF, ON_WITHOUT], ids=["unbound", "off", "on-without-capability"]
)
@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_shipped_list_leaves_an_off_caller_on_todays_surface(monkeypatch, state, mode):
    """Seed (2026-12-15): ``served_skill_names`` without its ``supports`` check: all six arms red (the modern ones on
    the surface, the extension advertised and ``skills/list`` answering; the legacy ones on ``skill_files_for``,
    since fastmcp binds the methods to the modern revisions only)."""
    assert som.SERVED_OVER_MCP  # non-vacuity: the shipped list names skills
    today = asyncio.run(_surface(_today(), state, mode=mode))
    served = asyncio.run(_surface(create_server(), state, mode=mode))
    assert served == today
    with _as(state):
        assert som.skill_files_for() == {}


def _shipped(monkeypatch, profile: str, screens: bool) -> dict[str, bytes]:
    monkeypatch.setenv("KEEL_SERVER_PROFILE", profile)
    if screens:
        monkeypatch.setenv("KEEL_LISTED_SCREENS_HOSTS", "all")
    else:
        monkeypatch.delenv("KEEL_LISTED_SCREENS_HOSTS", raising=False)
    read = asyncio.run(_read_all(create_server(), ON))
    return {uri.split("/")[2]: r["files"]["SKILL.md"] for uri, r in read.items()}


@pytest.mark.parametrize(
    ("profile", "screens", "names"),
    [
        ("full", False, set(som.SERVED_OVER_MCP)),
        ("listed", False, set(som.SERVED_OVER_MCP) - {"screen-creation"}),
        ("listed", True, set(som.SERVED_OVER_MCP)),
    ],
    ids=["full", "listed", "listed-screens"],
)
def test_the_shipped_list_serves_an_on_caller_its_level1_text(monkeypatch, profile, screens, names):
    """An on caller reads exactly the served list on the full profile; the listed profile also serves
    ``deploy-and-monitor``'s level 1 text (Q-11033) and ``screen-creation`` with screens on. Each file is the level 1
    rendering, which differs from the off rendering for every one, so the arm can tell them apart."""
    served = _shipped(monkeypatch, profile, screens)
    assert set(served) == names
    for name, raw in served.items():
        assert raw.decode() == render_store(name, profile=profile, level1=True), name
        assert raw.decode() != render_store(name, profile=profile, level1=False), name


def test_the_extension_id_is_fastmcps():
    from fastmcp.skills._constants import SKILLS_EXTENSION_ID

    assert som.SKILLS_EXTENSION_ID == SKILLS_EXTENSION_ID


@pytest.mark.xfail(
    not _SDK_KNOWS_THE_CAPABILITY,
    strict=True,
    reason="the integrator's line: _toolsets.LEVEL1_PENDING_CAPABILITIES gains skills_over_mcp (handoffs/RL2-E2.md)",
)
def test_the_sdk_knows_the_capability():
    """The SDK knows the capability, so ``register_skills_over_mcp`` can run in ``create_server()``. An expected
    failure until the integrator adds ``"skills_over_mcp"`` to ``_toolsets.LEVEL1_PENDING_CAPABILITIES``; the
    condition reads the SDK's list at import, before this file's fixture adds the name for every other test, so the
    marker turns itself off once the line lands."""
    assert _SDK_KNOWS_THE_CAPABILITY


# ── F167: a withheld skill is never served ─────────────────────────────────


def _withhold(monkeypatch, name: str) -> None:
    """``name`` read with its level 1 body cut to its heading (what lane E1 left five skills until Q-11030)."""
    real = skills._read_skill_file

    def read(skill_name: str) -> str:
        raw = real(skill_name)
        if skill_name != name:
            return raw
        head, sep, _ = raw.partition("<!-- level1: on -->")
        assert sep, f"{name} carries a level 1 block to cut"
        return head.rstrip("\n") + "\n"

    monkeypatch.setattr(skills, "_read_skill_file", read)
    skills.load_skill.cache_clear()
    skills.list_skills.cache_clear()


def test_a_withheld_skill_in_the_served_list_raises(monkeypatch):
    """F167 (open list L4-20): a skill whose level 1 text is withheld (its body only its heading) would be served as
    that heading. SEED (2026-12-16, reversed by reversing the edit): the guard in ``served_skill_names`` removed ->
    this arm reds (the heading is served); the control and the servable count stay green. No bundled skill is
    withheld since Q-11030, so the subject is cut here."""
    _withhold(monkeypatch, "overfit-check")
    assert level1_withheld("overfit-check")
    _serve(monkeypatch, "backtest-and-analyze", "overfit-check")
    with pytest.raises(ValueError, match=r"overfit-check.*withheld"):
        som.served_skill_names(ON)


def test_the_listed_level1_admission_is_the_level1_reader_only():
    """Q-11033: deploy-and-monitor's level 1 text is served on listed (Skills extension); a level 1 off reader (the
    prompts, registered once for every caller, and an off caller's ``keel_help``) still never gets its off text,
    which names the live tools. SEED (2026-12-17): ``listed_excluded_skills`` ignoring ``level1`` reds this arm and
    ``test_each_caller_gets_its_own_rendering``."""
    from keel.mcp.server import LISTED_EXCLUDED_SKILLS, LISTED_LEVEL1_ADMITTED_SKILLS, listed_excluded_skills

    assert "deploy-and-monitor" in listed_excluded_skills(level1=False)
    assert "deploy-and-monitor" not in listed_excluded_skills(level1=True)
    assert LISTED_LEVEL1_ADMITTED_SKILLS <= LISTED_EXCLUDED_SKILLS
    # The off text is why the rule stands: it names a live tool the listed profile never registers.
    assert "keel_live_deploy" in render_store("deploy-and-monitor", profile="listed", level1=False)
    assert "keel_live_deploy" not in render_store("deploy-and-monitor", profile="listed", level1=True)


def test_control_no_bundled_skill_is_withheld():
    withheld = {n for n in BUNDLED_SKILLS if level1_withheld(n)}
    assert withheld == set()
    assert len(SERVABLE) == 9
