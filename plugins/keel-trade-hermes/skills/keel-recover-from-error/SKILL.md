---
name: keel-recover-from-error
description: "Use when Keel's own tools (keel_*) keep failing and the user asks Keel what is wrong (\"Keel keeps failing\", \"why does my Keel backtest error\"). Collects the errors, reads the account and connection status, sorts the failure by its error code and proposes one next step. Not for errors from other tools, and not for a single failure, whose own message already says what to do."
license: "MIT"
compatibility: "Needs Keel's MCP server (https://mcp.usekeel.io/mcp; sign in once with hermes mcp login keel) or the keel-trade CLI (pipx install keel-trade==0.13.1). Hermes does not ask before calls made through the CLI; use the MCP server to keep Hermes's approvals."
metadata:
  author: "Keel"
  homepage: "https://usekeel.io"
  repository: "https://github.com/keel-trade/keel-trade"
---

# Method

## Gotchas

- **A refusal carries its fix.** An error answer has a `code`, a message and a
  `suggestion` or `detail.allowed` (the values accepted), and often the next
  call filled in. A validation code's lesson is `keel_help(topic="rule:<CODE>")`.
- **The same call again** is the next step only where the answer says so: a
  `rate_limited` answer says when. A plan limit gives the person's numbers and
  the reset, and a retry meets the same limit.
- **Failures with different codes in a row.** `keel_connection_check` says
  whether the connection, the key and the account answer; `keel_account_status`
  gives the plan, quota and capabilities.
- **What Keel keeps for the person.** A standing rule Keel has a name for
  (costs, cash, period, universe, measures, bars, report: the `preferences`
  topic) is saved with `keel_record(kind="preference", prefers={...})`, and
  later runs apply it. A rule with none (buy and hold beside every result, a
  count of versions, a leverage limit) is kept where it outlasts this
  conversation: a `stated_fact` about the strategy once there is one, and until
  then the agent's own memory or notes. Say where each rule lives and who can
  read it (the answer's `records_line` for Keel's).
- **Something Keel has no home for**: say what was not saved and where it lives
  instead.
- **A Keel defect** goes to Keel with `keel_feedback`, with the codes and the
  calls that met it.

## Output

What failed, the code, what it means, and the call that moves on; for kept
rules, each with where it lives.

# References

Reference topics this workflow cites (keel_help topics):

- Any step — `rule:<CODE>` — the lesson behind a validation issue code
- Any step — `mistakes` — structural mistakes that validate but do not work
