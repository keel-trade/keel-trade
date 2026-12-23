"""`keel live limits` and `keel live terms` (``keel.cli.commands.live_owner``), over a faked transport."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import click
import pytest
from click.testing import CliRunner
from keel.cli.commands import live_owner
from keel.cli.main import cli
from keel.errors import KeelError
from keel.tools.outcomes._cli_adapter import CARD_HEADING


TERMS = {"terms_version": "terms:2026-08-22", "documents": [], "accepted": False}


@pytest.fixture
def client(monkeypatch):
    fake = MagicMock()
    fake.get.side_effect = lambda path: {
        "/v1/live/limits": {"limits": []},
        "/v1/terms/current": TERMS,
    }[path]
    fake.put.return_value = {"limits": [{"scope": "org"}]}
    monkeypatch.setattr(live_owner, "_client", lambda: fake)
    return fake


def _run(group: click.Group, *argv: str):
    return CliRunner().invoke(group, list(argv), obj={"format": "json"})


@pytest.mark.parametrize("argv", [(), ("show",)])
def test_each_group_alone_reads(client, argv):
    limits = _run(live_owner.limits, *argv)
    terms = _run(live_owner.terms, *argv)
    assert (limits.exit_code, json.loads(limits.stdout)) == (0, {"limits": []})
    assert (terms.exit_code, json.loads(terms.stdout)) == (0, TERMS)
    client.put.assert_not_called()
    client.post.assert_not_called()


def test_set_sends_the_amount_the_end_and_every_action(client):
    before = datetime.now(timezone.utc)
    out = _run(live_owner.limits, "set", "--max-usd", "500.50", "--days", "30")
    assert out.exit_code == 0, out.output
    path, body = client.put.call_args.args[0], client.put.call_args.kwargs["json"]
    assert path == "/v1/live/limits"
    ends = datetime.fromisoformat(body.pop("expires_at"))
    assert timedelta(0) <= ends - before - timedelta(days=30) < timedelta(minutes=1)
    assert body == {
        "scope": "org",
        "max_notional_usd": "500.50",
        "permitted_actions": ["deploy", "update", "resume", "trigger"],
    }


def test_set_one_keys_limit_with_named_actions(client):
    argv = "set --max-usd 50 --days 1 --key cred_1 --allow resume --allow deploy".split()
    assert _run(live_owner.limits, *argv).exit_code == 0
    body = client.put.call_args.kwargs["json"]
    assert (body["scope"], body["credential_id"]) == ("credential", "cred_1")
    assert body["permitted_actions"] == ["resume", "deploy"]


@pytest.mark.parametrize(
    "argv",
    [
        ["set", "--days", "30"],
        ["set", "--max-usd", "500"],
        ["set", "--max-usd", "lots", "--days", "30"],
        ["set", "--max-usd=-5", "--days", "30"],
        ["set", "--max-usd", "NaN", "--days", "30"],
        ["set", "--max-usd", "Infinity", "--days", "30"],
        ["set", "--max-usd", "500", "--days", "0"],
        ["set", "--max-usd", "500", "--days", "30", "--allow", "stop"],
    ],
)
def test_an_incomplete_or_wrong_limit_sends_nothing(client, argv):
    assert _run(live_owner.limits, *argv).exit_code == 2
    client.put.assert_not_called()


def test_accept_signs_the_version_named_and_no_other(client, monkeypatch):
    signer = MagicMock(address="0x" + "a1" * 20, chain_id=8453)
    signer.sign_message.return_value = "0xsig"
    monkeypatch.setattr("keel.signer.load_signer", lambda: signer)
    client.api_url = "https://api.usekeel.io"
    message = (
        "api.usekeel.io wants you to sign in with your Ethereum account:\n"
        f"{signer.address}\n\nI accept Keel's terms {TERMS['terms_version']}\n\n"
        "URI: https://api.usekeel.io/v1/terms/accept\nChain ID: 8453\nNonce: nonce00000001"
    )

    def post(path, json=None):
        if path == "/v1/terms/challenge":
            return {"message": message, "terms_version": TERMS["terms_version"]}
        return {"accepted_at": "2026-12-22T00:00:00Z"}

    client.post.side_effect = post
    stale = _run(live_owner.terms, "accept", "--version", "terms:2020-01-01")
    assert stale.exit_code == 6 and "terms_version_not_current" in stale.stderr
    signer.sign_message.assert_not_called()

    assert _run(live_owner.terms, "accept", "--version", TERMS["terms_version"]).exit_code == 0
    assert client.post.call_args.kwargs["json"] == {
        "terms_version": TERMS["terms_version"],
        "message": message,
        "signature": "0xsig",
    }
    # The version is never filled in for the reader.
    assert _run(live_owner.terms, "accept").exit_code == 2


def test_a_refusal_keeps_its_words_code_and_exit_code(client):
    client.put.side_effect = KeelError(
        "Only the account's owner can set this.",
        error_code="owner_credential_required",
        exit_code=4,
    )
    out = _run(live_owner.limits, "set", "--max-usd", "500", "--days", "30")
    assert out.exit_code == 4 and out.stdout == ""
    assert "Only the account's owner" in out.stderr and "owner_credential_required" in out.stderr


@pytest.mark.parametrize("group", [live_owner.limits, live_owner.terms])
def test_each_group_prints_its_card(group):
    text = CliRunner().invoke(group, ["--help"], terminal_width=200).output
    assert CARD_HEADING in text
    assert group.commands
    for name in group.commands:
        assert name in text


@pytest.mark.parametrize(
    "argv",
    [("limits", "set", "--max-usd", "5", "--days", "1"), ("terms", "accept", "--version", "v")],
)
def test_the_commands_are_reachable_and_a_dry_run_writes_nothing(client, argv):
    """Registered under `keel live`; the two reads run under --dry-run and the two writes refuse it."""
    dry = CliRunner().invoke(cli, ["--format", "json", "--dry-run", "live", *argv])
    assert dry.exit_code != 0, dry.output
    client.put.assert_not_called()
    client.post.assert_not_called()
    read = CliRunner().invoke(cli, ["--format", "json", "--dry-run", "live", argv[0]])
    assert read.exit_code == 0, read.output
