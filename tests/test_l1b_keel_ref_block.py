"""Lane L1B, R12-API's SDK half of L2-31 (F127; Q-10234): a ``keel/`` ref given as an id names the read that answers it.

keel-api's get card for a ``keel/<name>@<n>`` ref is now the block it is (``block``, ``version``, scope, outputs, and
``more`` naming the read of its source; L2-31). A ``keel/`` ref sent to a tool that takes an id
(``keel_strategy_get(strategy_id="keel/carry_7d@1")``, the form a study pins a library subject by) was refused only
with "ids are letters, digits, `_` and `-`". The refusal now says what the ref is and names the read that answers it
(``keel_get``, or ``keel_find(question="get")`` where ``keel_get`` is not listed), as its recovery call.

Seed: ``_keel_ref_refusal`` returning None at once -> the keel arm red; the plain bad-id and pinned-id controls stay
green.
"""

from __future__ import annotations

import pytest

from keel.errors import KeelError
from keel.tools.outcomes import OUTCOMES, _bootstrap, _toolsets
from tests.test_rl2_c3_library_ids import ON, _ctx

_bootstrap()


class _NoCalls:
    def __getattr__(self, name):
        raise AssertionError(f"no request is made for a refused id ({name})")


def _refused(strategy_id: str) -> KeelError:
    with _toolsets.level1_context(ON), pytest.raises(KeelError) as caught:
        OUTCOMES["keel_strategy_get"].handler({"strategy_id": strategy_id}, _ctx(_NoCalls()))
    return caught.value


def test_a_keel_ref_names_the_read_that_answers_its_block():
    err = _refused("keel/carry_7d@1")
    assert "is a Keel library item" in str(err), str(err)
    assert err.recovery_tool in ("keel_get", "keel_find")
    refs = (err.recovery_tool_args or {}).get("refs")
    assert refs == ["keel/carry_7d@1"], err.recovery_tool_args


def test_control_a_bad_id_reads_as_before():
    err = _refused("not an id!")
    assert "ids are letters, digits" in str(err) and err.recovery_tool is None


def test_control_a_pinned_id_still_names_its_version():
    err = _refused("str_01aaaaaaaaaaaaaaaaaaaaaaaa@3")
    assert "is version 3 of" in str(err), str(err)
