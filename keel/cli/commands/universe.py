"""Universe management commands — 5 local + 4 remote tools."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import click

from keel.tools.outcomes._cli_adapter import HandWrittenCardGroup

from keel.cli.main import _get_format
from keel.errors import KeelError
from keel.output import emit, emit_error
from pipeline_engine.dsl.spec import ASSET_CLASSES, UNIVERSE_TAGS
from pipeline_engine.universe_picks_switch import universe_picks_enabled


#: The five pick options parse either way (keel-api refuses them while KEEL_UNIVERSE_PICKS is off),
#: but they are listed in help, and so in the generated tool reference, only while the switch is on:
#: with it off the CLI's surface is main's (golive review B, finding 8c).
_PICKS_HIDDEN = not universe_picks_enabled()


#: The class vocabulary (hip3-markets S01 §5.2), read from the vendored DSL so
#: the choice cannot drift from the validator's (S06 SG5).
_ASSET_CLASS_CHOICE = click.Choice(list(ASSET_CLASSES))
#: The tag vocabulary (universe-picks design §5), the same way.
_TAG_CHOICE = click.Choice(list(UNIVERSE_TAGS))


#: A saved strategy's id (3C-42): `keel universe get str_…` looked for a file of that name and said only "File not
#: found", naming no read for a saved strategy's markets (W08-opus).
_STRATEGY_ID = re.compile(r"str_[A-Za-z0-9]+")


def _saved_strategy_refusal(strategy_id: str) -> KeelError:
    """The answer to a strategy id where a file is read: these commands read and edit a local file; a saved
    strategy's markets are its source's ``Universe(...)``, which ``keel strategy get`` reads."""
    err = KeelError(
        f"keel universe reads and edits a local strategy file; {strategy_id} is a saved strategy, not a file: "
        f"keel strategy get {strategy_id} reads its markets (its Universe declaration).",
        error_code="usage_error",
        exit_code=2,
        suggestion=f"Run keel strategy get {strategy_id}.",
    )
    err.next_call = {"tool": "keel_strategy_get", "args": {"strategy_id": strategy_id}}
    return err


def _read_source(file_arg: str) -> str:
    """Read source from file, stdin, or auto-detected workspace."""
    if file_arg != "-":
        p = Path(file_arg)
        if not p.exists():
            if _STRATEGY_ID.fullmatch(file_arg):
                raise _saved_strategy_refusal(file_arg)
            raise click.BadParameter(f"File not found: {file_arg}")
        return p.read_text()

    if not sys.stdin.isatty():
        content = sys.stdin.read()
        if content.strip():
            return content

    from keel.workspace import find_workspace_strategy, read_local_source

    ws = find_workspace_strategy()
    if ws:
        return read_local_source(ws.strategy_id)

    raise click.UsageError("No file, stdin, or workspace strategy found.")


def _pick_count_line(row: dict) -> str:
    """One pick's count as a line: "stocks: 10 of 84 with 180d listed (107 listed)"."""
    classes = " + ".join(str(c) for c in row.get("classes") or [])
    taken, pool, after = row.get("taken"), row.get("pool"), row.get("after_history_floor")
    floor = row.get("min_history")
    if floor and after is not None and after != pool:
        return f"{classes}: {taken} of {after} with {floor} listed ({pool} listed)"
    return f"{classes}: {taken} of {pool}"


def _write_back_if_workspace(file_arg: str, new_source: str) -> bool:
    """If the source came from a workspace, write the new source back.

    Returns True if written back to workspace, False otherwise.
    """
    if file_arg != "-":
        # Explicit file — write back to that file
        Path(file_arg).write_text(new_source)
        return True

    if not sys.stdin.isatty():
        return False  # Piped input — can't write back

    from keel.workspace import find_workspace_strategy, write_local_source

    ws = find_workspace_strategy()
    if ws:
        write_local_source(ws.strategy_id, new_source)
        return True

    return False


@click.group(cls=HandWrittenCardGroup)
def universe() -> None:
    """Manage strategy universe (asset selection)."""


@universe.command("set")
@click.argument("file")
@click.option("--mode", required=True, type=click.Choice(["manual", "category", "top_volume"]))
@click.option("--market", default="perp")
@click.option("--symbols", multiple=True, help="Symbol list (manual mode)")
@click.option("--categories", multiple=True, help="Category tags (category mode)")
@click.option("--top-n", type=int, help="Number of assets (top_volume mode)")
@click.option("--exclusions", multiple=True)
@click.option("--inclusions", multiple=True)
@click.option(
    "--lookback",
    type=click.Choice(["7d", "30d", "90d"]),
    default=None,
    help="Dollar-volume ranking lookback window (top_volume mode)",
)
@click.option(
    "--volume-quartiles",
    "volume_quartiles",
    multiple=True,
    type=click.Choice(["q1", "q2", "q3", "q4"]),
    help=(
        "Dollar-volume quartile filter, e.g. q1=top 25% by traded dollar volume (top_volume mode)"
    ),
)
@click.option(
    "--asset-classes",
    "asset_classes",
    multiple=True,
    type=_ASSET_CLASS_CHOICE,
    help=(
        "Asset classes the top_volume ranking draws from: "
        + ", ".join(ASSET_CLASSES)
        + ". Repeat for a mix; pass crypto alone to clear; omitted, an existing universe "
        "keeps its classes and a new one is crypto."
    ),
)
@click.option(
    "--picks",
    "picks",
    default=None,
    help=(
        "Two or more picks as JSON, each with its classes and one size, for a count per class: "
        '\'[{"classes": ["crypto"], "top_n": 50}, {"classes": ["stocks"], "top_n": 10}]\'. '
        "Not beside --asset-classes, --top-n, --top-fraction, --all or --min-history."
    ),
    hidden=_PICKS_HIDDEN,
)
@click.option(
    "--all",
    "all_",
    is_flag=True,
    default=False,
    help="Every market of --asset-classes (all stocks). A word, never a large --top-n.",
    hidden=_PICKS_HIDDEN,
)
@click.option(
    "--top-fraction",
    "top_fraction",
    type=float,
    default=None,
    help="The share of --asset-classes to keep by volume: 0.5 is the top half.",
    hidden=_PICKS_HIDDEN,
)
@click.option(
    "--min-history",
    "min_history",
    default=None,
    help='Keep only markets listed at least this long, as days ("180d").',
    hidden=_PICKS_HIDDEN,
)
@click.option(
    "--exclude-tags",
    "exclude_tags",
    multiple=True,
    type=_TAG_CHOICE,
    help="Kinds of market to leave out: " + ", ".join(UNIVERSE_TAGS) + ". Repeat for several.",
    hidden=_PICKS_HIDDEN,
)
@click.option(
    "--no-resolve",
    "no_resolve",
    is_flag=True,
    default=False,
    help=(
        "Write the criteria only (offline). By default the universe is resolved in the "
        "same call, so the file carries the baked asset list."
    ),
)
@click.pass_context
def set_universe(
    ctx: click.Context,
    file: str,
    mode: str,
    market: str,
    symbols: tuple[str, ...],
    categories: tuple[str, ...],
    top_n: int | None,
    exclusions: tuple[str, ...],
    inclusions: tuple[str, ...],
    lookback: str | None,
    volume_quartiles: tuple[str, ...],
    asset_classes: tuple[str, ...],
    picks: str | None,
    all_: bool,
    top_fraction: float | None,
    min_history: str | None,
    exclude_tags: tuple[str, ...],
    no_resolve: bool,
) -> None:
    """Set or replace universe criteria on a strategy, and resolve it."""
    import json

    from keel.errors import KeelError
    from keel.tools.local import universe_set

    try:
        source = _read_source(file)
        kwargs: dict = {"source": source, "mode": mode, "market": market}
        if picks is not None:
            try:
                kwargs["picks"] = json.loads(picks)
            except ValueError as exc:
                raise click.BadParameter(f"--picks must be a JSON list: {exc}") from exc
        if all_:
            kwargs["all"] = True
        if top_fraction is not None:
            kwargs["top_fraction"] = top_fraction
        if min_history:
            kwargs["min_history"] = min_history
        if exclude_tags:
            kwargs["exclude_tags"] = list(exclude_tags)
        if symbols:
            kwargs["symbols"] = list(symbols)
        if categories:
            kwargs["categories"] = list(categories)
        if top_n is not None:
            kwargs["top_n"] = top_n
        if exclusions:
            kwargs["exclusions"] = list(exclusions)
        if inclusions:
            kwargs["inclusions"] = list(inclusions)
        if lookback:
            kwargs["lookback"] = lookback
        if volume_quartiles:
            kwargs["volume_quartiles"] = list(volume_quartiles)
        if asset_classes:
            kwargs["asset_classes"] = list(asset_classes)
        if no_resolve:
            kwargs["resolve"] = False
        result = universe_set(**kwargs)
        if result.get("reformatted"):
            click.echo(
                "warning: surgical span edit failed; the file was re-emitted "
                "canonically and comments/formatting outside Universe(...) were lost.",
                err=True,
            )
        # Write back modified source to file/workspace
        if "source" in result:
            _write_back_if_workspace(file, result["source"])
        emit(result, _get_format(ctx))
    except click.BadParameter:
        raise
    except KeelError as e:
        # e.g. UNSUPPORTED_MARKET (Q-2416), exit 7 like every validation refusal
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)
    except ValueError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(7)
    except Exception as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(1)


@universe.command("get")
@click.argument("file")
@click.pass_context
def get_universe(ctx: click.Context, file: str) -> None:
    """Read universe configuration from a strategy."""
    from keel.tools.local import universe_get

    try:
        source = _read_source(file)
        result = universe_get(source=source)
        emit(result, _get_format(ctx))
    except click.BadParameter:
        raise
    except Exception as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(1)


@universe.command("add-group")
@click.argument("file")
@click.argument("name")
@click.option("--symbols", multiple=True, help="Symbols in this group")
@click.pass_context
def add_group(ctx: click.Context, file: str, name: str, symbols: tuple[str, ...]) -> None:
    """Add a named group to the universe."""
    from keel.tools.local import universe_add_group

    try:
        source = _read_source(file)
        kwargs: dict = {"source": source, "name": name}
        if symbols:
            kwargs["symbols"] = list(symbols)
        result = universe_add_group(**kwargs)
        if "source" in result:
            _write_back_if_workspace(file, result["source"])
        emit(result, _get_format(ctx))
    except click.BadParameter:
        raise
    except ValueError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(7)
    except Exception as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(1)


@universe.command("modify-group")
@click.argument("file")
@click.argument("name")
@click.option("--add", multiple=True, help="Symbols to add")
@click.option("--remove", multiple=True, help="Symbols to remove")
@click.pass_context
def modify_group(
    ctx: click.Context, file: str, name: str, add: tuple[str, ...], remove: tuple[str, ...]
) -> None:
    """Modify an existing universe group."""
    from keel.tools.local import universe_modify_group

    try:
        source = _read_source(file)
        kwargs: dict = {"source": source, "name": name}
        if add:
            kwargs["add"] = list(add)
        if remove:
            kwargs["remove"] = list(remove)
        result = universe_modify_group(**kwargs)
        if "source" in result:
            _write_back_if_workspace(file, result["source"])
        emit(result, _get_format(ctx))
    except click.BadParameter:
        raise
    except ValueError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(7)
    except Exception as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(1)


@universe.command("remove-group")
@click.argument("file")
@click.argument("name")
@click.pass_context
def remove_group(ctx: click.Context, file: str, name: str) -> None:
    """Remove a named group from the universe."""
    from keel.tools.local import universe_remove_group

    try:
        source = _read_source(file)
        result = universe_remove_group(source=source, name=name)
        if "source" in result:
            _write_back_if_workspace(file, result["source"])
        emit(result, _get_format(ctx))
    except click.BadParameter:
        raise
    except ValueError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(7)
    except Exception as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(1)


# ═══════════════════════════════════════════════════════════════════════════════
# REMOTE COMMANDS (require API key)
# ═══════════════════════════════════════════════════════════════════════════════


def _client():
    from keel.client import KeelClient

    return KeelClient()


@universe.command()
@click.argument("file", required=False, default=None)
@click.option(
    "--mode",
    type=click.Choice(["manual", "category", "top_volume"]),
    help="DEPRECATED: pass criteria via a strategy file instead.",
)
@click.option("--market", default=None, help="DEPRECATED with --mode.")
@click.option("--symbols", multiple=True, help="DEPRECATED with --mode.")
@click.option("--categories", multiple=True, help="DEPRECATED with --mode.")
@click.option("--top-n", type=int, default=None, help="DEPRECATED with --mode.")
@click.option("--exclusions", multiple=True, help="DEPRECATED with --mode.")
@click.option("--inclusions", multiple=True, help="DEPRECATED with --mode.")
@click.option(
    "--lookback",
    type=click.Choice(["7d", "30d", "90d"]),
    default=None,
    help="DEPRECATED with --mode. Volume-ranking window (server default: 7d).",
)
@click.option(
    "--volume-quartiles",
    "volume_quartiles",
    multiple=True,
    type=click.Choice(["q1", "q2", "q3", "q4"]),
    help="DEPRECATED with --mode. Volume quartile filter.",
)
@click.pass_context
def resolve(
    ctx: click.Context,
    file: str | None,
    mode: str | None,
    market: str | None,
    symbols: tuple[str, ...],
    categories: tuple[str, ...],
    top_n: int | None,
    exclusions: tuple[str, ...],
    inclusions: tuple[str, ...],
    lookback: str | None,
    volume_quartiles: tuple[str, ...],
) -> None:
    """Resolve a strategy's universe and bake the asset list back into source.

    Reads criteria from the strategy file (or stdin / workspace), calls the
    API to resolve into a concrete symbol list, and writes the source back
    with `resolved=[...]` and `resolved_at=...` populated.

    The DSL source is the source of truth — no need to repeat `--mode`,
    `--top-n` etc., they're already in the Universe(...) declaration. Every
    declared selector (including `lookback` and `volume_quartiles`) is sent
    to the resolver, and only the `resolved` / `resolved_at` argument spans
    are rewritten — your comments and formatting are preserved.

    Examples:
        keel universe resolve my_strategy.strategy   # read + write back
        cat my.strategy | keel universe resolve -    # stdin → stdout
        keel universe resolve                        # auto-detect from workspace

    DEPRECATED form (still works, emits a warning):
        keel universe resolve --mode top_volume --top-n 50
    """
    from keel.errors import KeelError

    # ─── Deprecated flag form ─────────────────────────────────────────
    # Detect old usage: --mode without a file. Keep working through 0.6.x.
    using_deprecated_flags = mode is not None or any(
        (
            symbols,
            categories,
            exclusions,
            inclusions,
            volume_quartiles,
            top_n is not None,
            lookback is not None,
        )
    )
    if using_deprecated_flags and file is None:
        click.echo(
            "warning: `keel universe resolve --mode ...` is deprecated. "
            "Pass a strategy file instead; the criteria live in the DSL.",
            err=True,
        )
        try:
            body: dict = {"mode": mode, "market": market or "perp"}
            if symbols:
                body["symbols"] = list(symbols)
            if categories:
                body["categories"] = list(categories)
            if top_n is not None:
                body["top_n"] = top_n
            if exclusions:
                body["exclusions"] = list(exclusions)
            if inclusions:
                body["inclusions"] = list(inclusions)
            if lookback:
                body["lookback"] = lookback
            if volume_quartiles:
                body["volume_quartiles"] = list(volume_quartiles)
            result = _client().post("/v1/universe/resolve", json=body)
            emit(result, _get_format(ctx))
        except KeelError as e:
            emit_error(e, _get_format(ctx))
            ctx.exit(e.exit_code)
        return

    # ─── DSL-as-truth path ────────────────────────────────────────────
    # New form: read source, resolve from in-source criteria, write back.
    try:
        source = _read_source(file or "-")
    except click.ClickException:
        # If both file and flags were missing, give a clean usage error.
        if not using_deprecated_flags:
            raise click.UsageError(
                "Provide a strategy file path, pipe DSL via stdin, or run inside "
                "a Keel workspace. See `keel universe resolve --help`."
            )
        raise

    try:
        from keel.tools.local import universe_resolve as _resolve_tool

        result = _resolve_tool(source=source)
    except (ValueError, KeelError) as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(getattr(e, "exit_code", 1))
        return

    # Write the resolved source back where it came from (file or workspace).
    # `result["source"]` is a span edit of the original text — only the
    # Universe(...) arguments changed; comments/headers survive byte-exact.
    # `reformatted=True` means that net failed and the file was re-emitted
    # canonically (comments lost), which we surface LOUDLY.
    new_source = result["source"]
    reformatted = bool(result.get("reformatted"))
    if reformatted:
        click.echo(
            "warning: surgical span edit failed; the file was re-emitted "
            "canonically and comments/formatting outside Universe(...) were lost.",
            err=True,
        )
    wrote_back = _write_back_if_workspace(file or "-", new_source)

    for note in result.get("warnings") or []:
        click.echo(f"warning: {note}", err=True)
    written_down = result.get("top_n_written_down")
    if written_down:
        click.echo(
            f"warning: {written_down['reason']}; top_n written down to "
            f"{written_down['achievable']}",
            err=True,
        )

    # universe-picks design §4.5: the label, the class split and the per-pick
    # counts the server reported, so the CLI says what the app and the chat say.
    counts = {
        key: result[key]
        for key in ("label", "class_counts", "pick_counts")
        if result.get(key) is not None
    }
    if wrote_back:
        payload = {
            "resolved_count": result["count"],
            "resolved_at": result["resolved_at"],
            "wrote_back": True,
            "reformatted": reformatted,
            **counts,
        }
        if result.get("warnings"):
            payload["warnings"] = result["warnings"]
        if written_down:
            payload["top_n_written_down"] = written_down
        emit(payload, _get_format(ctx))
    else:
        # Piped input → print updated source to stdout; the counts go to
        # stderr so the source stays pipeable.
        if counts.get("label"):
            click.echo(f"universe: {counts['label']}", err=True)
        if counts.get("class_counts"):
            split = ", ".join(f"{cls} {n}" for cls, n in counts["class_counts"].items())
            click.echo(f"classes: {split}", err=True)
        for row in counts.get("pick_counts") or []:
            click.echo(f"pick: {_pick_count_line(row)}", err=True)
        click.echo(new_source)


@universe.command()
@click.pass_context
def categories(ctx: click.Context) -> None:
    """List available instrument categories (remote)."""
    from keel.errors import KeelError

    try:
        result = _client().get("/v1/universe/categories")
        emit(result, _get_format(ctx))
    except KeelError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)


@universe.command()
@click.option(
    "--market",
    default="perp",
    help="Market: perp, Hyperliquid perpetuals (the only value).",
)
@click.option(
    "--asset-classes",
    "asset_classes",
    multiple=True,
    type=_ASSET_CLASS_CHOICE,
    help="Classes to list; repeat for several. Omitted: crypto.",
)
@click.option(
    "--include-unclassified",
    "include_unclassified",
    is_flag=True,
    default=False,
    help="Also list markets that have no class (selectable by name only).",
)
@click.pass_context
def instruments(
    ctx: click.Context,
    market: str,
    asset_classes: tuple[str, ...],
    include_unclassified: bool,
) -> None:
    """List available instruments (remote)."""
    from keel.errors import KeelError
    from keel.tools.local import require_supported_market

    try:
        # Q-2416: the same sentence and exit 7 the validator gives, and no
        # HTTP call for a market Keel does not trade.
        require_supported_market(market)
        # hip3-markets S01 §5.10's query parameters, sent only when given, so
        # a plain listing is the request it always was.
        params: dict = {"market": market}
        if asset_classes:
            params["asset_classes"] = ",".join(asset_classes)
        if include_unclassified:
            params["include_unclassified"] = "true"
        result = _client().get("/v1/universe/instruments", **params)
        emit(result, _get_format(ctx))
    except KeelError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)


@universe.command()
@click.pass_context
def classes(ctx: click.Context) -> None:
    """List the asset classes and how many live markets each has (remote)."""
    from keel.errors import KeelError

    try:
        result = _client().get("/v1/universe/classes")
        emit(result, _get_format(ctx))
    except KeelError as e:
        emit_error(e, _get_format(ctx))
        ctx.exit(e.exit_code)
