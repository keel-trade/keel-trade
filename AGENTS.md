<!-- mcp-name: io.github.keel-trade/keel-trade -->

# Keel Agent SDK

Keel is an agent-native research environment for Hyperliquid systematic
trading. The Python package provides one `keel` CLI and one stdio MCP command.
Both surfaces bind to the same outcome-tool registry.

This file is the package README and agent instruction entry point. Keep it
short, current, and operational. A command inventory is added here only once it
is checked against the outcome registry.

## Choosing a Surface

The default surface is the hosted remote MCP. This package is the other way
to connect — the `keel` CLI and the local stdio MCP server (also shipped as the
Claude Desktop `.mcpb` bundle) — for terminals, scripts, CI, and file-based
workspaces. This package also carries the `live-write` tools, which load only
on an explicit `KEEL_TOOLSETS` opt-in (Current MCP Tools, below).

<!-- agent-surface:begin -->
<!-- GENERATED from shared/agent-surface.json + LISTED_PROFILE_TOOLS — edit there, then run
     python packages/keel-trade/keel-sdk/scripts/check_surface_routing.py --write -->
- **Hosted endpoint (default)** — `https://mcp.usekeel.io/mcp`: one endpoint, a 43-tool research/backtest/read surface with simulated paper runs, nothing to install. Add Keel from its official listing in Claude (https://claude.ai/directory/connectors/keel) or ChatGPT (https://chatgpt.com/plugins/plugin_asdk_app_6abdbe58e6a481919a03773b4c124fe0); in Cursor, VS Code, goose, Zed or any remote-MCP client that supports Client ID Metadata Documents, paste the URL and sign in or sign up when prompted; Claude Code: `claude mcp add --transport http --scope user keel https://mcp.usekeel.io/mcp`; Codex: `codex mcp add keel --url https://mcp.usekeel.io/mcp`. Devin Desktop, OpenClaw, Gemini CLI, Cline and LibreChat run the local server with an API key instead (below). The agent builds, tests and reads. When you want to run a strategy on your account, it hands it to the Keel app and you take it from there. Per-client steps: https://usekeel.io/agents
<!-- agent-surface:end -->

<!-- agent-hosts:begin -->
<!-- GENERATED from shared/agent-surface.json + LISTED_PROFILE_TOOLS — edit there, then run
     python packages/keel-trade/keel-sdk/scripts/check_surface_routing.py --write -->

Other agent hosts. Each has a guide of its own on https://usekeel.io/agents (for example https://usekeel.io/agents/hermes).

Hosted URL with a browser sign-in: these hosts publish a Client ID Metadata Document of the kind Keel's sign-in accepts. None has been walked end to end against Keel yet.

- **VS Code**: Add the server to ~/.copilot/mcp-config.json (Chat: Open Customizations → MCP Servers → Add Server writes the same entry), or open the install link: `{"mcpServers": {"keel": {"type": "http", "url": "https://mcp.usekeel.io/mcp"}}}`. VS Code asks you to sign in on first use.
- **Hermes Agent**: `hermes mcp add keel --url https://mcp.usekeel.io/mcp --auth oauth` then `hermes mcp login keel`. Hermes opens your browser for the sign-in.
- **goose**: Add the extension to ~/.config/goose/config.yaml, or in goose Desktop add a custom extension with the URL: `{extensions: {keel: {name: Keel, type: streamable_http, uri: "https://mcp.usekeel.io/mcp", enabled: true, timeout: 300}}}`. goose opens your browser for the sign-in on first use.
- **Zed**: Add the server to Zed's settings.json, or use Settings → AI → MCP Servers → Add Server with the URL: `{"context_servers": {"keel": {"url": "https://mcp.usekeel.io/mcp"}}}`. Zed asks you to sign in on first use.
- **Antigravity**: `agy mcp add -t http keel https://mcp.usekeel.io/mcp`. In agy, run /mcp, choose keel, then Authenticate.

Local server with an API key: these hosts cannot finish the hosted sign-in, or run where no browser opens, so they launch `keel mcp serve` on their own machine with `KEEL_API_KEY` in its environment. The package needs Python 3.11 or newer. No browser is needed, so a server or a chat gateway works.

- **Devin Desktop** (local server, API key): `pipx install keel-trade`, create a key at https://app.usekeel.io/settings?tab=api-keys, then add Keel to ~/.config/devin/mcp_config.json: `{"mcpServers": {"keel": {"command": "keel", "args": ["mcp", "serve"], "env": {"KEEL_API_KEY": "<your-api-key>"}}}}`.
- **OpenClaw** (local server, API key): `pipx install keel-trade`, create a key at https://app.usekeel.io/settings?tab=api-keys, then add Keel to ~/.openclaw/openclaw.json: `{"mcp": {"servers": {"keel": {"command": "keel", "args": ["mcp", "serve"], "env": {"KEEL_API_KEY": "<your-api-key>"}, "requestTimeoutMs": 120000}}}}`.
- **Gemini CLI** (local server, API key): `pipx install keel-trade`, create a key at https://app.usekeel.io/settings?tab=api-keys, then `gemini mcp add -s user -e KEEL_API_KEY=<your-api-key> keel keel mcp serve`.
- **Cline** (local server, API key): `pipx install keel-trade`, create a key at https://app.usekeel.io/settings?tab=api-keys, then add Keel to cline_mcp_settings.json: `{"mcpServers": {"keel": {"command": "keel", "args": ["mcp", "serve"], "env": {"KEEL_API_KEY": "<your-api-key>"}, "disabled": false}}}`.
- **LibreChat** (local server, API key): `pipx install keel-trade`, create a key at https://app.usekeel.io/settings?tab=api-keys and set KEEL_API_KEY to it where the host reads its environment, then add Keel to librechat.yaml: `{mcpServers: {keel: {command: keel, args: [mcp, serve], env: {KEEL_API_KEY: "${KEEL_API_KEY}"}, timeout: 120000, serverInstructions: true}}}`.

<!-- agent-hosts:end -->

<!-- surface-routing:begin -->
<!-- GENERATED from shared/surface-routing.json — edit there, then run
     python packages/keel-trade/keel-sdk/scripts/check_surface_routing.py --write -->
| You are… | Default path (shown first) | Also works |
| --- | --- | --- |
| Using Claude/ChatGPT on web or phone | Official listing in Claude or ChatGPT (one click), or paste the hosted URL | CLI + local MCP |
| Working in Claude Code / Cursor / terminal | Hosted endpoint — one command, or paste the URL | CLI + local MCP |
| Running a strategy from the Keel app | Keel web app (connect an account, review sizing, start it there) | reads on every surface |
| Trying a strategy forward without a connected exchange account | Paper run (simulated) — Keel web app, or `keel paper` on the CLI | hosted endpoint, in-app chat, local MCP |
| Building your own agent/scripts | SDK + API key | CLI |
| Just browsing/running strategies | Web app + library | hosted endpoint |
<!-- surface-routing:end -->

## Install

```bash
pipx install keel-trade
claude mcp add --scope user keel -- keel mcp serve
```

`uv tool install keel-trade` also works. Agent hosts launch the MCP command as
a stdio child process:

```bash
keel mcp serve
```

## First Contact

When an agent starts with Keel:

1. Call `keel_account_status`.
2. If `authenticated` is false, call `keel_auth_login`.
3. Read `workflow_routes` from `keel_account_status` before choosing lower-level tools.
4. With no strategy idea given, the fastest first result is a Keel Library
   entry: `keel_library_list` (its `sort` and `limit` give a short list),
   `keel_library_fork` with the chosen slug, then `keel_backtest_run` on the
   new strategy, a finished backtest in three calls. `keel_paper_deploy` on
   the copy starts it on paper instead: also three calls. Keel's first prompt
   ("Use Keel to pick a strategy from its library, backtest it on the top 10
   Hyperliquid perps, and walk me through the result.") asks for exactly this.
5. For a strategy idea the person describes, or substantial edits, load the
   `strategy-creation` prompt before composing source.
6. Search components with `keel_components_search`.
7. Fetch exact component schemas with `keel_components_get_many`.
8. Compose or validate DSL with `keel_strategy_compose`.
9. Run evidence with `keel_backtest_run`.
10. If the run is still active, watch it with `keel_backtest_watch`.
11. Summarize evidence with `keel_backtest_summarize`.
12. `keel_share_create` publishes a strategy or a backtest at a public
    usekeel.io/share page, with or without its source.

Every Keel command is in `keel --help`, every tool in `tools/list`, and
`keel_help` answers how each works.

## Authentication

Preferred agent path:

```text
keel_account_status -> keel_auth_login -> retry original tool
```

`keel_auth_login` opens the OAuth browser flow, captures the loopback redirect,
and stores credentials in `~/.keel/config.yaml`. The CLI uses the same state:

```bash
keel auth login
```

Headless environments can use:

```bash
keel auth login --key <token>
```

Live-trading consent is requested explicitly:

```text
keel_auth_login(scope="live")
```

or:

```bash
keel auth login --scope live
```

## Recommended Strategy Workflow

Use prompts for workflow, resources for context, tools for actions, and URLs for
human handoff.

From the Keel Library (a first result with no idea of your own):

```text
keel_library_list(sort="sharpe", limit=5)
keel_library_fork(slug="funding-carry")
keel_backtest_run(strategy_id="str_...")
```

```bash
keel library list --sort sharpe --limit 5 --format json
keel library fork funding-carry --format json
keel backtest run str_abc123 --format json
```

From a strategy idea:

```text
strategy-creation prompt
keel_components_search(keyword="momentum")
keel_components_get_many(names=["ROC", "ForecastScaler", "..."])
keel_strategy_compose(source_file="strategy.py", dry_run=true)
keel_strategy_compose(source_file="strategy.py", name="momentum-baseline")
keel_backtest_run(strategy_id="str_...", start_date="2025-01-01")
keel_backtest_watch(backtest_id="bt_...")
keel_backtest_summarize(backtest_id="bt_...")
```

CLI equivalents:

```bash
keel components search momentum --format json
keel components describe-batch ROC ForecastScaler --format json
keel strategy compose --source-file strategy.py --dry-run --format json
keel strategy compose --source-file strategy.py --name momentum-baseline --format json
keel backtest run str_abc123 --start-date 2025-01-01 --format json
keel backtest watch bt_abc123 --format json
keel backtest summarize bt_abc123 --format json
```

For checked-out local strategy work:

```bash
keel project init
keel strategy checkout str_abc123
keel strategy status str_abc123
keel strategy push str_abc123 -m "describe the change"
keel backtest run str_abc123 --auto-push --start-date 2025-01-01
keel strategy log str_abc123
keel strategy restore str_abc123 --ref 3
```

Backtests run server-side strategy versions. Local edits that are ahead are
pushed automatically before the run (write-through default; pass
`auto_push=false` / `--no-auto-push` to opt out).
`end_date` / `--end-date` is optional and defaults to today's UTC date.

## State Model & Sync (read this once)

**Server HEAD is the single source of truth for strategy source.** Every
runnable action — backtest, deploy, share — resolves against a server
commit, never a local file. The local workspace (`keel_strategy_checkout`)
is a working copy: convenient, disposable, always reconcilable.

- **Write-through by default.** `keel_backtest_run` and the
  `keel_live_deploy` preview push unpushed local edits automatically
  (generated commit message, or pass `push_message`) and pin to the
  pushed commit, so you always run what you actually have. Opt out with
  `auto_push=false` — then a locally-ahead strategy raises `local_ahead`
  instead of silently testing old server code.
- **Pull-through on server-side edits.** `keel_strategy_compose` updates
  a same-machine checkout in the same operation (`workspace_sync` in the
  response). Edits made elsewhere (web editor, another machine, hosted
  MCP) are detected by hash on the next local tool touch;
  `keel_strategy_status` then says exactly one thing to do
  (`keel_strategy_pull`).
- **Conflicts never resolve silently.** A true conflict (local edited AND
  server moved) stops any push/pull/backtest/deploy with a `sync_conflict`
  envelope carrying three-way context (`base_hash`, `local_hash`,
  `server_hash`, `server_last_modified`, `server_modified_via`) and
  exactly three recovery options: `pull_force` (take server, lose local),
  manual merge via `keel_strategy_diff`, or pinning an explicit
  `commit_id` on the blocked action. There is no auto-merge and no
  force-push recommendation, ever.
- **Commits carry surface attribution.** `keel_strategy_history` shows
  `modified_via` per commit ("modified via claude.ai, 2h ago") so
  multi-surface work stays legible.
- Remote/hosted MCP is file-free: no workspace tools, inline `source`
  only; web and chat write the server directly.

## Current MCP Tools

MCP tools are callable by canonical `keel_*` names. `KEEL_TOOLSETS` filters the
MCP surface only; the CLI command tree is generated independently.
For the exact generated schema/annotation/CLI mapping, see
`packages/keel-trade/docs/tool-reference.md`.

Always loaded:

- `keel_auth_login`
- `keel_auth_logout`
- `keel_connection_check`
- `keel_feedback`
- `keel_help`
- `keel_account_status`

Read-only:

- `keel_accounts_list`
- `keel_audit_list_last`
- `keel_components_search`
- `keel_components_get` (single known component schema/detail)
- `keel_components_get_many` (several component schemas before composing)
- `keel_library_list`
- `keel_library_get`
- `keel_app_link`
- `keel_strategy_readiness`
- `keel_plan_usage`
- `keel_strategy_get`
- `keel_strategy_search`
- `keel_strategy_diff`
- `keel_strategy_history`
- `keel_strategy_notes_read`
- `keel_strategy_workspaces`
- `keel_screener_list` (screens you own or follow, and listed community screens)
- `keel_screener_view` (one screen's latest ranking, as a card)
- `keel_find` (level 1: one read across strategies, runs, records and markets)
- `keel_shares_list` (level 1: the links you have shared)
- `keel_indicator_screen` (level 1: one indicator across up to 200 markets, now or over time)

Research and backtest:

- `keel_strategy_compose`
- `keel_strategy_checkout`
- `keel_strategy_delete`
- `keel_strategy_discard`
- `keel_strategy_fork`
- `keel_strategy_notes_add`
- `keel_strategy_pull`
- `keel_strategy_push`
- `keel_strategy_restore`
- `keel_strategy_status`
- `keel_library_fork`
- `keel_backtest_run`
- `keel_backtest_watch`
- `keel_backtest_summarize`
- `keel_backtest_compare`
- `keel_backtest_cancel` (level 1: stop a queued or running backtest)
- `keel_backtest_positions` (one run's positions, each entry to exit: a
  summary by default, one page per `asset` / `start`–`end` scope; CLI
  `keel backtest positions`, alias `keel backtest trades`)
- `keel_screener_run` (run a screen now)
- `keel_screener_view_set` (change a screen's saved view: show, colour, conditions)
- `keel_record` (level 1: keep a finding, decision or note that `keel_find` returns later)

Research studies (while Research is served to the account):

- `keel_research_plan`
- `keel_research_run`
- `keel_research_get`

Paper, simulated (no real orders, no real capital; on the hosted endpoint too):

- `keel_paper_deploy`
- `keel_paper_control`

Sharing:

- `keel_share_create`

Live read, loaded by default:

- `keel_live_monitor` (12 views; `view='executions'` takes `expand_orders`
  and `execution_run_id`)
- `keel_deployments_list`
- `keel_live_receipt` (one EPISODE's sealed receipt — a multi-episode run
  has one per episode and no single run-level receipt)
- `keel_live_quality`
- `keel_accounts_safety` (execution HALT state; operator-gated, and its
  refusal is not an auth problem)

Live write, loaded only when `KEEL_TOOLSETS` includes `live-write`:

- `keel_live_deploy`
- `keel_live_control`
- `keel_live_update`

Default MCP toolsets are `always,read-only,backtest,share,live-read,paper`.
This value adds the live write tools to them:

```bash
export KEEL_TOOLSETS=always,read-only,backtest,share,live-read,paper,live-write
```

`KEEL_TOOLSETS=live` remains a deprecated compatibility alias for
`live-read,live-write`; new configs should use the explicit split.

## MCP Prompts

These prompts are bundled as MCP prompts under the `keel-skill` tag and are also
used as workflow guidance in other Keel agent contexts:

- `strategy-creation`: before a first `keel_strategy_compose` call in a session.
- `screen-creation`: before writing a screen, a ranking of coins now.
- `backtest-and-analyze`: before interpreting backtest results.
- `deploy-and-monitor`: when a backtested strategy is to run on the person's
  account, and for its first monitoring reads.

- `strategy-fork-and-iterate`: before changing a strategy the person has, or
  copying one from the Library or a share.
- `overfit-check`: when the person asks whether a result is real, fragile or
  lucky.
- `portfolio-review`: when the person asks about their running books together.
- `component-discovery`: when the person names a concept and asks what in Keel
  does it.
- `recover-from-error`: after a refusal the answer's own fix does not move past,
  and when the person asks Keel to keep how they work.

## MCP Resources

Use resources for read-only context that should not be recomputed through tool
calls:

- `keel://components/catalog`
- `keel://components/{name}/schema`
- `keel://strategy/{strategy_id}/source`
- `keel://strategy/{strategy_id}/lockfile`
- `keel://backtest/{backtest_id}/results`
- `keel://backtest/latest`
- `keel://strategy/{strategy_id}/backtest/latest`
- `keel://dsl/reference/{topic}`
- `keel://knowledge/{section}`
- `keel://context/strategy/{strategy_id}`

Local server only (stdio MCP / `.mcpb`; not on the hosted endpoint, where the
server's filesystem is not yours):

- `keel://context/user` — `context.md` in the Keel config dir (`$KEEL_CONFIG_DIR`, else `~/.keel`)
- `keel://context/project` — `keel.md` or the `## Keel` block of `CLAUDE.md`
  in the server's working directory

## Monitoring and Arming

`keel_live_monitor` returns a `freshness` block: `view="positions"` is an
on-demand Hyperliquid snapshot, while the portfolio and history views come from
Keel's recorded history and can lag the dashboard stream.

Acting on a running strategy's real positions (`keel_live_control`: pause,
resume, stop, trigger) is the person's call, and this machine must be armed for
it:

```bash
keel arm live set --account acct_...
```

Arming is a local authorization for one account until it expires, not a sizing
or risk cap. The `live-write` tools carry their other arguments, states and
prerequisites in their own descriptions.

## CLI Contract

All outcome commands support:

```bash
--format json|table|tsv|human
```

Agents should prefer `--format json`. Human progress should not be parsed from
stdout; parse stable JSON fields such as `hero_url`, `resource_uri`,
`share_url`, `summary_metrics`, `backtest_id`, and `strategy_id`.

Agent mode is enabled by `KEEL_AGENT_MODE=true`, common agent environment
variables, or non-TTY stdout. `KEEL_AGENT_MODE=false` forces human defaults and
is the script/CI opt-out.

Destructive CLI commands, and `keel share create` (its page is public), take
`--yes` in agent mode; without it the CLI returns a structured
`cli_confirmation_required` error naming the tool and the same command with
`--yes`. Of them, `keel live control` acts on a running strategy's real
positions, the person's call (Monitoring and Arming, above).

## Current CLI Shape

Outcome-backed CLI commands use the same nouns as MCP tools:

```bash
keel status
keel doctor
keel help <topic>
keel components search <keyword>
keel components compose-help <name>
keel components describe-batch <name1> <name2>
keel strategy search
keel strategy get <strategy_id>
keel strategy compose
keel strategy checkout <strategy_id>
keel strategy status <strategy_id>
keel strategy push <strategy_id> -m "message"
keel strategy pull <strategy_id>
keel strategy log <strategy_id>
keel strategy restore <strategy_id> --ref <ref>
keel backtest run <strategy_id> --start-date YYYY-MM-DD [--end-date YYYY-MM-DD]
keel backtest watch <backtest_id>
keel backtest summarize <backtest_id>
keel share create <target_id> --yes
keel accounts list
keel live deploy <strategy_id>
keel live deploy <strategy_id> --intent-token <token>
keel live monitor <deployment_id>
keel live control <deployment_id> --action pause|resume|stop|trigger --yes
keel audit list-last
```

CLI-only operational commands include:

```bash
keel auth login
keel auth status
keel auth whoami
keel auth logout
keel mcp serve
keel project init
keel context show --layer user|project
keel arm live set --account <account_id>
keel arm status
keel arm disarm
```

## Current Shapes

- Current MCP tools are direct `keel_*` tools; the meta-tool pattern of older
  docs was removed.
- The current commands are the ones `keel --help` lists, in the CLI shape above;
  an older command it does not list is gone.
- A backtest result is what a `keel_backtest_run` result or
  `keel_backtest_summarize` evidence says.
