"""L2-5 (T10, A-4) and FR1 lane P: ``built_from`` beside a source and no settings is a source save, and a new strategy records it.

J09 Opus and Sonnet and W13 Opus sent ``keel strategy compose --built-from`` with a new source and were refused
"A save of `settings` applies them to a saved strategy" with no next call: ``built_from`` is a settings input, so any
call carrying it went to the settings path. Now the source is saved and ``built_from`` is recorded on the version it
makes: the create's (FR1 lane P) and, since round 11, the update's (RW-37, Q-9915). With ``settings`` it stays a save
of settings.
"""

from __future__ import annotations

from keel.tools.outcomes import _toolsets
from keel.tools.outcomes.strategy_compose import BUILT_FROM_NOT_RECORDED, variation_given

from tests.test_strategy_view_screen import STRATEGY, _boot, _Client, _compose  # noqa: F401


ON = _toolsets.Level1State(on=True, capabilities=frozenset({"variations"}))
REF = "str_01jabcdefghjkmnpqrstvwxyz0@3"


class _Recording(_Client):
    """The canned client, keeping each POST's body."""

    def __init__(self, source: str):
        super().__init__(source)
        self.bodies: dict[str, dict] = {}

    def post(self, path, json=None, **params):
        self.bodies[path] = dict(json or {})
        return super().post(path, json=json, **params)

    def patch(self, path, json=None):
        self.bodies[f"PATCH {path}"] = dict(json or {})
        return super().patch(path, json=json)


def test_built_from_with_a_source_is_a_source_save_that_records_it():
    """FR1 lane P (J09 wave 2, ``20.err``): a NEW strategy saved with ``built_from`` records it on the create.

    # SEED: drop the ``payload["built_from"]`` line in the create branch → red on the create body."""
    assert variation_given({"source": STRATEGY, "built_from": [REF]}) is False
    client = _Recording(STRATEGY)
    with _toolsets.level1_context(ON):
        env = _compose({"source": STRATEGY, "name": "S", "built_from": [REF]}, client)
    assert env["strategy_id"] == "str_scr1"
    assert client.bodies["/v1/strategies"]["built_from"] == [REF]
    assert env["built_from"] == [REF]
    assert "built_from_note" not in env


def test_a_source_file_with_built_from_is_a_source_save(tmp_path):
    """J09 wave 2 sent ``--source-file`` (arriving as ``source_file``), which the L2-5 rule did not read, so the save
    went down the settings path and was refused "pass `strategy_id`".

    # SEED: read only ``args.get("source")`` in ``variation_given`` → red."""
    path = tmp_path / "s.py"
    path.write_text(STRATEGY)
    assert variation_given({"source_file": str(path), "built_from": [REF]}) is False
    client = _Recording(STRATEGY)
    with _toolsets.level1_context(ON):
        env = _compose({"source_file": str(path), "name": "S", "built_from": [REF]}, client)
    assert client.bodies["/v1/strategies"]["built_from"] == [REF]
    assert env["built_from"] == [REF]


def test_an_edit_saved_from_source_records_built_from_on_the_update():
    """RW-37 (open list L2-44, Q-9915): keel-api's update takes ``built_from`` since round 11, so an edit saved from
    source sends it and its answer says it was recorded; no create is made.

    # SEED: drop the ``payload["built_from"]`` line in the update branch → red on the PATCH body."""
    client = _Recording(STRATEGY)
    with _toolsets.level1_context(ON):
        env = _compose({"strategy_id": "str_scr1", "source": STRATEGY, "built_from": [REF]}, client)
    assert "/v1/strategies" not in client.bodies
    assert client.bodies["PATCH /v1/strategies/str_scr1"]["built_from"] == [REF]
    assert env["built_from"] == [REF]
    assert "built_from_note" not in env


def test_an_unchanged_edit_says_built_from_was_not_recorded():
    """Control: a source that matched the saved version made no version, so nothing recorded ``built_from``."""
    client = _Recording(STRATEGY)
    client.unchanged = True
    with _toolsets.level1_context(ON):
        env = _compose({"strategy_id": "str_scr1", "source": STRATEGY, "built_from": [REF]}, client)
    assert env["unchanged"] is True
    assert env["built_from_note"] == BUILT_FROM_NOT_RECORDED
    assert "built_from" not in env


def test_an_edit_without_built_from_sends_none():
    """Control: the update body gains nothing when no ``built_from`` was given."""
    client = _Recording(STRATEGY)
    with _toolsets.level1_context(ON):
        _compose({"strategy_id": "str_scr1", "source": STRATEGY}, client)
    assert "built_from" not in client.bodies["PATCH /v1/strategies/str_scr1"]


def test_built_from_with_settings_stays_a_save_of_settings():
    """The control."""
    assert variation_given(
        {"strategy_id": "str_a", "settings": {"step[1].period": 7}, "built_from": [REF]}
    )
    assert variation_given({"built_from": [REF]})  # no source: still the settings path's to answer
