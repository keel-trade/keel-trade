"""Q-9734 (item 23): a dry run refused for a parameter (``UNKNOWN_PARAM``, ``PARAM_TYPE_MISMATCH``) carries, in the
component's one-line contract (K3, level 1), each parameter's type and an example value from the contract. J08
Sonnet read "use one of: ['window']", wrote ``window=7`` and was refused again (``expects str``)."""

from __future__ import annotations

from keel.tools.outcomes import _bootstrap, _toolsets
from keel.tools.outcomes.strategy_compose import failed_dry_run_reads


_bootstrap()
ON = _toolsets.Level1State(on=True, capabilities=frozenset())

UNKNOWN = {
    "code": "UNKNOWN_PARAM",
    "message": "Component 'RollingMean' has no parameter 'duration'. Strategy params: ['window'].",
    "suggestion": "Remove 'duration' or use one of: ['window'].",
}


def _reads(*issues):
    with _toolsets.level1_context(ON):
        return failed_dry_run_reads(list(issues))


def test_an_unknown_parameter_carries_the_parameters_form():
    """SEED (reversed by reversing the edit): the forms not appended -> red."""
    (line,) = _reads(UNKNOWN)["contracts"]
    assert line.startswith("RollingMean: SignalSeries → SignalSeries")
    assert "window: str, e.g. window='7d'" in line


def test_control_a_type_error_elsewhere_keeps_the_bare_contract():
    issue = {"code": "TYPE_MISMATCH", "message": "'RollingMean' expects SignalSeries."}
    (line,) = _reads(issue)["contracts"]
    assert line == "RollingMean: SignalSeries → SignalSeries"
