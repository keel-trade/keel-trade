"""Claude Code's instructions cut, the first 512 characters, and today's strings (round L2, L2-59).

What one Claude Code session receives was recorded first (2026-12-15, Claude Code 2.1.319, the level 2 kit's
local-mcp shape: `keel-artifacts/projects/fable/quant-direction-and-plans/level-2-runs/
_lane-D-instructions-received/`). The local server's 2,670-character, 2,694-byte string arrived whole, under
"# MCP Server Instructions" / "## keel", and the session printed it back character for character. The CLI's code
cuts at 4,096 characters, counted as a JavaScript string's length (UTF-16 code units). So:

* every instructions string the builder assembles fits 4,096 characters (`assemble.INSTRUCTIONS_MAX_CHARS`, measured
  with `assemble.host_chars`): each profile under every flag it reads, in both claims texts;
* the first 512 characters (ChatGPT and Codex read them first) are today's, in both claims texts;
* every string is today's, byte for byte: a digest per profile, flag set and claims text. The recorded session's
  string is one of them (`_RECORDED`).

A deliberate copy change updates the golden in the same commit, with its reason; each failure prints what moved.
The last test holds T3's resource description to L2-45's path (the config dir).
"""

from __future__ import annotations

import hashlib

import pytest
from keel.data.claims import live_claims

from pipeline_engine.reference.system import assemble


_PHASES = ("crypto_only", "live")

#: The first 512 characters of every instructions string, per claims text: recorded 2026-12-15 (`b7a6733474`),
#: re-captured 2026-12-17 (INT9) after the head states the category and the card as facts (Q-10187, LN4) and names
#: "Hyperliquid's crypto perps" as the market claims do.
HEAD_512 = {
    "crypto_only": (
        "Keel builds strategies for Hyperliquid's crypto perps. keel_account_status reports identity, quota and "
        "capabilities when a task needs them. Omitted arguments take platform defaults; a run's result names its "
        "window and declarations. When a result carries `view`, the card the host draws already shows names, ids "
        "and links. One run: keel_backtest_summarize; several: keel_backtest_compare once.\n\nNew strategy: "
        "keel_components_search → keel_components_get_many → keel_strategy_compose(dry_run=true) until clean → sa"
    ),
    "live": (
        "Keel builds strategies for Hyperliquid perps: crypto, stocks, indices, commodities and FX. "
        "keel_account_status reports identity, quota and capabilities when a task needs them. Omitted arguments "
        "take platform defaults; a run's result names its window and declarations. When a result carries `view`, "
        "the card the host draws already shows names, ids and links. One run: keel_backtest_summarize; several: "
        "keel_backtest_compare once.\n\nNew strategy: keel_components_search → keel_components_get_many → "
        "keel_strategy_co"
    ),
}

#: sha256 (first 16 hex) of every instructions string (2026-12-15, `b7a6733474`; re-captured 2026-12-17 with the
#: head above; re-captured again 2026-12-17 by J7, Q-10503: the research line and the listed paper row trimmed so
#: every listed string fits OpenClaw's 2,000, see the guard below), keyed
#: "<claims text> <assemble.instruction_variants key>".
TODAY = {
    "crypto_only listed paper_listed=0 screens_listed=0 research_served=0": "78399c6ee15d4990",
    "crypto_only listed paper_listed=1 screens_listed=0 research_served=0": "4c517854c05ecb60",
    "crypto_only listed paper_listed=0 screens_listed=1 research_served=0": "1da2a0d1f235fe41",
    "crypto_only listed paper_listed=1 screens_listed=1 research_served=0": "5a2e888a1fb4ca1c",
    "crypto_only listed paper_listed=0 screens_listed=0 research_served=1": "78399c6ee15d4990",
    "crypto_only listed paper_listed=1 screens_listed=0 research_served=1": "4c517854c05ecb60",
    "crypto_only listed paper_listed=0 screens_listed=1 research_served=1": "8c39b091a0fde185",
    "crypto_only listed paper_listed=1 screens_listed=1 research_served=1": "70764a3a921837b0",
    "crypto_only full-hosted live_write_loaded=0 paper_loaded=0 research_served=0": "a2d0d3e4d2806b9b",
    "crypto_only full-hosted live_write_loaded=1 paper_loaded=0 research_served=0": "571355998625cf53",
    "crypto_only full-hosted live_write_loaded=0 paper_loaded=1 research_served=0": "ed820624a84a6ebb",
    "crypto_only full-hosted live_write_loaded=1 paper_loaded=1 research_served=0": "561fae528da4e9cb",
    "crypto_only full-hosted live_write_loaded=0 paper_loaded=0 research_served=1": "fed19d66d762e268",
    "crypto_only full-hosted live_write_loaded=1 paper_loaded=0 research_served=1": "bc0251e20bea6195",
    "crypto_only full-hosted live_write_loaded=0 paper_loaded=1 research_served=1": "fc99373b7db74b98",
    "crypto_only full-hosted live_write_loaded=1 paper_loaded=1 research_served=1": "2dc7d2edf8ddf6d7",
    "crypto_only full-local live_write_loaded=0 paper_loaded=0 research_served=0": "4e314e708b55d7bd",
    "crypto_only full-local live_write_loaded=1 paper_loaded=0 research_served=0": "861b6e9a23889410",
    "crypto_only full-local live_write_loaded=0 paper_loaded=1 research_served=0": "7ee7498e0e0e4ba3",
    "crypto_only full-local live_write_loaded=1 paper_loaded=1 research_served=0": "53c894a222d136b0",
    "crypto_only full-local live_write_loaded=0 paper_loaded=0 research_served=1": "8fb64b38e694bc3e",
    "crypto_only full-local live_write_loaded=1 paper_loaded=0 research_served=1": "d23fb8101d3b0b66",
    "crypto_only full-local live_write_loaded=0 paper_loaded=1 research_served=1": "7cf00f94d9c252eb",
    "crypto_only full-local live_write_loaded=1 paper_loaded=1 research_served=1": "ef374258d6a01867",
    "live listed paper_listed=0 screens_listed=0 research_served=0": "45fe361fc3beba0e",
    "live listed paper_listed=1 screens_listed=0 research_served=0": "6fccb0c6cd570d9a",
    "live listed paper_listed=0 screens_listed=1 research_served=0": "5c70f0fca46b40c6",
    "live listed paper_listed=1 screens_listed=1 research_served=0": "91fbc910b7baf0dd",
    "live listed paper_listed=0 screens_listed=0 research_served=1": "45fe361fc3beba0e",
    "live listed paper_listed=1 screens_listed=0 research_served=1": "6fccb0c6cd570d9a",
    "live listed paper_listed=0 screens_listed=1 research_served=1": "a5b94a2854945dd0",
    "live listed paper_listed=1 screens_listed=1 research_served=1": "52d5f0aea58bd362",
    "live full-hosted live_write_loaded=0 paper_loaded=0 research_served=0": "14b6636ff95fc2a6",
    "live full-hosted live_write_loaded=1 paper_loaded=0 research_served=0": "ed1f9fc1a16a1d18",
    "live full-hosted live_write_loaded=0 paper_loaded=1 research_served=0": "e59a567102d85ac0",
    "live full-hosted live_write_loaded=1 paper_loaded=1 research_served=0": "6d67afaccda625cb",
    "live full-hosted live_write_loaded=0 paper_loaded=0 research_served=1": "6214ae7823b2083e",
    "live full-hosted live_write_loaded=1 paper_loaded=0 research_served=1": "f214178a0854b181",
    "live full-hosted live_write_loaded=0 paper_loaded=1 research_served=1": "b5d490bdc61cf75e",
    "live full-hosted live_write_loaded=1 paper_loaded=1 research_served=1": "1fc1fe841dce062f",
    "live full-local live_write_loaded=0 paper_loaded=0 research_served=0": "b4d7382aa2e38bd8",
    "live full-local live_write_loaded=1 paper_loaded=0 research_served=0": "6bb7e00a9886f121",
    "live full-local live_write_loaded=0 paper_loaded=1 research_served=0": "3e15e560f44be9b7",
    "live full-local live_write_loaded=1 paper_loaded=1 research_served=0": "309fae1246ef6c52",
    "live full-local live_write_loaded=0 paper_loaded=0 research_served=1": "aa30ef2b6ed8e734",
    "live full-local live_write_loaded=1 paper_loaded=0 research_served=1": "51c983df294f64de",
    "live full-local live_write_loaded=0 paper_loaded=1 research_served=1": "2695b5bbf71671a2",
    "live full-local live_write_loaded=1 paper_loaded=1 research_served=1": "39ca37545be09b3d",
}

#: The string the recorded session received (a Free caller served Research, xyz live, paper loaded, the default
#: toolsets): its sha256 was this key's digest, 5039f6cd88bdc558, until the head moved (Q-10187), then 44d6d74c2e29d9a5
#: until the research line was trimmed (Q-10503); the key now holds that string with today's head and research line.
_RECORDED = "live full-local live_write_loaded=0 paper_loaded=1 research_served=1"


def _claims(phase: str):
    return None if phase == "crypto_only" else live_claims()


def _variants(*, level1: bool = False) -> dict[str, str]:
    return {
        f"{phase} {key}": text
        for phase in _PHASES
        for key, text in assemble.instruction_variants(_claims(phase), level1=level1).items()
    }


def _both_level1_states() -> dict[str, str]:
    """Every string with level 1 off and on (L2-79 moves the full-local one with it on)."""
    return {
        f"level1={int(on)} {key}": text
        for on in (False, True)
        for key, text in _variants(level1=on).items()
    }


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@pytest.fixture
def seeded_live_head(monkeypatch):
    """Seed the live head (the `live` claims text) with ``extra`` after its first sentence; reverted by the
    monkeypatch and the cache clear, never by an edit of a file."""

    def seed(extra: str) -> None:
        first = assemble.LIVE_SECTION_EDITS["head"][0][0]
        monkeypatch.setitem(assemble.LIVE_SECTION_EDITS, "head", ((first, "{identity}" + extra),))
        assemble._live_sections.cache_clear()

    yield seed
    assemble._live_sections.cache_clear()


# ─── The cut ─────────────────────────────────────────────────────────────


def test_every_assembled_string_fits_claude_codes_cut() -> None:
    variants = _both_level1_states()
    over = assemble.instructions_cut_violations(variants)
    assert not over, "instructions Claude Code would cut:\n" + "\n".join(over)
    sizes = sorted(assemble.host_chars(t) for t in variants.values())
    print(f"instructions: {len(variants)} strings, {sizes[0]} to {sizes[-1]} characters")
    # Not vacuous, on quantities no copy change moves: three profiles under every flag they read, both texts,
    # both level 1 states; and the old 2,048-byte figure would have refused strings this guard measures.
    assert len(variants) == 96
    assert {k.split()[2] for k in variants} == set(assemble.PROFILE_TAGS)
    assert max(len(t.encode()) for t in variants.values()) > 2048


def test_the_cut_counts_utf16_units_not_bytes() -> None:
    """The verdict's own arms: one past the cut reds, the cut itself is green, a two-byte character counts one,
    a character outside the Basic Multilingual Plane counts two."""
    limit = assemble.INSTRUCTIONS_MAX_CHARS
    assert limit == 4096
    assert assemble.instructions_cut_violations({"at": "a" * limit}) == []
    assert (
        assemble.instructions_cut_violations({"e-acute": "é" * limit}) == []
    )  # 8,192 bytes, 4,096 characters
    assert len(assemble.instructions_cut_violations({"over": "a" * (limit + 1)})) == 1
    emoji = "😀" * (limit // 2 + 1)  # 2,049 code points, 4,098 UTF-16 units
    assert assemble.host_chars(emoji) == limit + 2
    assert assemble.instructions_cut_violations({"emoji": emoji}) == [
        f"emoji: {limit + 2} characters (> {limit}, Claude Code's cut)"
    ]


def test_a_padded_head_reds_the_cut(seeded_live_head) -> None:
    """SEED: the live head grows by 1,600 characters. Control: the crypto_only text, which the seed does not
    touch, stays inside the cut."""
    seeded_live_head(" Keel." * 267)
    live = assemble.instruction_variants(live_claims())
    crypto = assemble.instruction_variants(None)
    assert assemble.instructions_cut_violations(live), "a 1,600-character head did not red the cut"
    assert not assemble.instructions_cut_violations(crypto)


# ─── OpenClaw keeps the first 2,000 characters (Q-10503) ─────────────────

#: OpenClaw "keeps at most the first 2,000 characters per server" of a server's instructions
#: (https://docs.openclaw.ai/tools/mcp, read 2026-12-17 UTC; level-4-connect/OTHER-HOSTS-2026-12-17.md §2.2). Every
#: LISTED string (the hosted connector's) fits it whole. The full-local strings (what a local `keel mcp serve` sends)
#: are longer, 1,953 to 2,879 characters on 2026-12-17: OpenClaw keeps their head, sequence, auth and live lines and
#: cuts the tail, whose routing the tool descriptions and keel_help also carry (the sole-carrier guard). Measured, not
#: asserted, for them: shortening the local string is the founder's call (J7 handoff).
OPENCLAW_KEEP_CHARS = 2000


def _listed(variants: dict[str, str]) -> dict[str, str]:
    return {k: t for k, t in variants.items() if " listed " in f" {k} "}


def test_every_listed_string_fits_openclaws_keep() -> None:
    listed = _listed(_both_level1_states())
    over = {k: assemble.host_chars(t) for k, t in listed.items() if assemble.host_chars(t) > OPENCLAW_KEEP_CHARS}
    assert not over, f"listed instructions OpenClaw would cut at {OPENCLAW_KEEP_CHARS}: {over}"
    # Not vacuous: both claims texts, both level 1 states, every listed flag set; the largest is the one the hosted
    # connector serves a Research caller with xyz live (paper and screens on): 2,013 characters on this branch before
    # the trim, 1,932 after (production served a Claude session its 2,018-character predecessor on 2026-12-17).
    assert len(listed) == 32
    largest = max(listed, key=lambda k: len(listed[k]))
    assert largest.endswith("live listed paper_listed=1 screens_listed=1 research_served=1"), largest


def test_a_longer_listed_string_reds_openclaws_keep(seeded_live_head) -> None:
    """SEED: the live head grows by 80 characters, past the listed strings' headroom. Control: the crypto_only
    strings, which the seed does not touch, still fit."""
    seeded_live_head(" Keel." * 14)
    live = _listed(assemble.instruction_variants(live_claims()))
    crypto = _listed(assemble.instruction_variants(None))
    assert any(assemble.host_chars(t) > OPENCLAW_KEEP_CHARS for t in live.values()), "the seed did not red the keep"
    assert all(assemble.host_chars(t) <= OPENCLAW_KEEP_CHARS for t in crypto.values())


# ─── The first 512 characters ────────────────────────────────────────────


def test_the_first_512_characters_are_todays_on_every_string() -> None:
    """Level 1 off and on: L2-79's local line changes nothing in the first 512 characters."""
    variants = _both_level1_states()
    moved = {k: t[: assemble.HEAD_MAX_CHARS] for k, t in variants.items()}
    moved = {k: v for k, v in moved.items() if v != HEAD_512[k.split()[1]]}
    assert not moved, (
        f"the first 512 characters moved on {len(moved)} strings, e.g. {next(iter(moved.items()))}"
    )
    # Not vacuous: 96 strings, and each golden is exactly 512 characters.
    assert len(variants) == 96
    assert {len(h) for h in HEAD_512.values()} == {assemble.HEAD_MAX_CHARS}


def test_a_moved_head_reds_the_512_golden(seeded_live_head) -> None:
    """SEED: one word put in the live head's first sentence. Control: the crypto_only head is untouched."""
    seeded_live_head(" Built for agents.")
    for key, text in assemble.instruction_variants(live_claims()).items():
        assert text[: assemble.HEAD_MAX_CHARS] != HEAD_512["live"], key
    for key, text in assemble.instruction_variants(None).items():
        assert text[: assemble.HEAD_MAX_CHARS] == HEAD_512["crypto_only"], key


# ─── Today's strings, byte for byte ──────────────────────────────────────


def test_every_string_is_todays() -> None:
    now = {k: _digest(t) for k, t in _variants().items()}
    moved = {k: (TODAY.get(k), v) for k, v in now.items() if TODAY.get(k) != v}
    assert not moved, "instructions moved (golden, new):\n" + "\n".join(
        f"  {k!r}: {v!r},  # was {was!r}" for k, (was, v) in moved.items()
    )
    # Not vacuous: every golden key was assembled, and the recorded session's string is one of them.
    assert set(now) == set(TODAY) and len(TODAY) == 48
    assert TODAY[_RECORDED] == "2695b5bbf71671a2"


def test_level1_on_moves_only_the_full_local_strings() -> None:
    """L2-79: with level 1 on, every listed and full-hosted string is still today's; every full-local one moved
    (its build line names a screen or a signal). Off is the test above."""
    on = {k: _digest(t) for k, t in _variants(level1=True).items()}
    hosted_moved = sorted(k for k, v in on.items() if "full-local" not in k and v != TODAY[k])
    local_kept = sorted(k for k, v in on.items() if "full-local" in k and v == TODAY[k])
    assert not hosted_moved, f"level 1 moved a hosted or listed string: {hosted_moved}"
    assert not local_kept, f"level 1 left a full-local string as it was: {local_kept}"
    # Not vacuous: 32 hosted or listed strings compared, 16 full-local strings moved.
    assert sum("full-local" not in k for k in on) == 32 and sum("full-local" in k for k in on) == 16


# ─── T3's resource names the config dir (L2-45's path) ───────────────────


def test_the_user_context_resource_names_the_config_dir(monkeypatch) -> None:
    """``keel://context/user`` reads ``context.md`` in the Keel config dir since L2-45; its description said
    ``~/.keel/context.md``. A local server only (a hosted or listed one registers no such resource)."""
    import asyncio

    from keel.mcp.server import create_server

    for name in (
        "KEEL_EXECUTION_MODE",
        "KEEL_SERVER_PROFILE",
        "KEEL_TOOLSETS",
        "KEEL_LISTED_CLIENT",
    ):
        monkeypatch.delenv(name, raising=False)
    resources = {str(r.uri): r for r in asyncio.run(create_server().list_resources())}
    description = resources["keel://context/user"].description or ""
    assert "KEEL_CONFIG_DIR" in description and "~/.keel" in description, description
    # Not vacuous: the local server registered both filesystem layers.
    assert {"keel://context/user", "keel://context/project"} <= set(resources)
