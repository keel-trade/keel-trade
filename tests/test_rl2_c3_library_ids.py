"""Lane C3 of round L2: L2-86 (A-25), a library signal's id from signals search reads with strategy get and keel get."""

from __future__ import annotations

from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets


_bootstrap()
ON = _toolsets.Level1State(on=True, capabilities=frozenset(_toolsets.LEVEL1_CAPABILITIES))


# ── L2-86 (A-25): a library signal's id from `signals search` reads with `strategy get` and `keel get` ──

LIB = "str_01m7gtmtny6k30kjw749p06qn9"  # the shape of J04 m1b's answer: a Keel library signal's block id
LIBRARY_BLOCK = {
    "block": LIB,
    "name": "7-day funding carry",
    "kind": "signal",
    "scope": "library",
    "share_id": None,
    "outputs": [{"output": "carry_7d", "role": "signal"}],
    "versions": [{"version": 1}],
    "source": 'Outputs(slots=["carry_7d"], roles={"carry_7d": "signal"})\n',
}


class _LibraryClient:
    """keel-api as J04 m1b met it: the strategy and get reads are scoped to the caller's org, so another org's
    (Keel's library) strategy is not found there; the blocks read serves the library."""

    def __init__(self):
        self.calls: list[tuple] = []

    def get(self, path, **params):
        from keel.errors import NotFoundError

        self.calls.append(("get", path, params))
        if path == f"/v1/blocks/{LIB}":
            return dict(LIBRARY_BLOCK)
        raise NotFoundError("Not found")

    def post(self, path, json=None, **params):
        self.calls.append(("post", path, json))
        if path == "/v1/get":
            return {
                "cards": [
                    {"ref": ref, "found": False, "why": "not_found"}
                    if ref.startswith(LIB)
                    else {"ref": ref, "kind": "run", "name": "a run"}
                    for ref in json["refs"]
                ]
            }
        raise AssertionError(path)


def _ctx(client):
    from keel.tools.outcomes._base import ToolContext

    return ToolContext(api_client=client)


def test_strategy_get_reads_a_library_signals_id_with_level1_on():
    client = _LibraryClient()
    with _toolsets.level1_context(ON):
        out = (
            OUTCOMES["keel_strategy_get"].handler({"strategy_id": LIB}, _ctx(client)).to_envelope()
        )
    assert out["block"] == LIB and out["scope"] == "library" and out["kind"] == "signal"
    assert "carry_7d" in out["source"]
    assert "Keel library signal" in out["words"] and "keel_blocks_get" in out["words"]
    # keel_strategy_get starts its other reads beside the strategy read (lane S2), on threads, so their order is not
    # the answer's; the library read is made once, after the strategy read was not found.
    paths = [c[1] for c in client.calls]
    assert f"/v1/strategies/{LIB}" in paths and paths.count(f"/v1/blocks/{LIB}") == 1


def test_strategy_get_with_level1_off_refuses_as_today():
    import pytest
    from keel.errors import NotFoundError

    client = _LibraryClient()
    with pytest.raises(NotFoundError, match=f"Strategy not found: {LIB}"):
        OUTCOMES["keel_strategy_get"].handler({"strategy_id": LIB}, _ctx(client))
    paths = [c[1] for c in client.calls]
    assert f"/v1/strategies/{LIB}" in paths
    assert (
        f"/v1/blocks/{LIB}" not in paths
    )  # no library read with level 1 off (the reads S2 starts together aside)


def test_an_unknown_id_is_still_not_found_with_level1_on():
    """Control arm: the blocks read answers nothing either, so the refusal is today's."""
    import pytest
    from keel.errors import NotFoundError

    other = "str_" + "z" * 26
    with (
        _toolsets.level1_context(ON),
        pytest.raises(NotFoundError, match=f"Strategy not found: {other}"),
    ):
        OUTCOMES["keel_strategy_get"].handler({"strategy_id": other}, _ctx(_LibraryClient()))


def test_keel_get_reads_the_ref_signals_search_returns():
    client = _LibraryClient()
    with _toolsets.level1_context(ON):
        out = (
            OUTCOMES["keel_get"]
            .handler({"refs": [f"{LIB}@1", "btr_x"]}, _ctx(client))
            .to_envelope()
        )
    card, run = out["cards"]
    assert "found" not in card and card["ref"] == f"{LIB}@1"
    assert (
        card["kind"] == "signal"
        and card["scope"] == "library"
        and card["name"] == "7-day funding carry"
    )
    assert card["outputs"] == LIBRARY_BLOCK["outputs"]
    assert card["more"] == [
        {"tool": "keel_blocks_get", "args": {"block": LIB}, "adds": "its source and versions"}
    ]
    assert run == {
        "ref": "btr_x",
        "kind": "run",
        "name": "a run",
    }  # control: an ordinary card is untouched
    assert out["found"] == 2 and "words" not in out
