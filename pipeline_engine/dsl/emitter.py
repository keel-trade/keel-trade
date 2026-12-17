"""DSL emitter and graph/spec converters.

This module bridges StrategyFile spec objects and the browser graph model.
"""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass, field
from typing import Any

from pipeline_engine.dsl.spec import (
    EXECUTION_PARAM_META,
    MISSING,
    ComponentRef,
    ExecutionSpec,
    FactoryCallSpec,
    FactoryDef,
    FactoryParam,
    GlobalsSpec,
    ParallelSpec,
    PipelineSpec,
    SlotExtractSpec,
    SlotLoadSpec,
    SlotStoreSpec,
    SlotStoreValueSpec,
    SourceLocation,
    StrategyFile,
    UniverseSpec,
    VariableAssignment,
    VariableRef,
    dollar_volume_floor_to_emit,
    exclude_tags_to_emit,
    file_kind,
    universe_selection_to_emit,
)


# ─── Canonical numeric rendering ───────────────────────────────────────────────
#
# When a param is declared ``float`` (incl. ``Optional[float]``) and the value
# is a whole-number int — typically produced by a JS round-trip stripping the
# trailing ``.0`` — the emitter renders it as a float literal (``0.0`` not
# ``0``) so the saved source survives further round-trips without the
# validator/agent churn. Plumbed via the ComponentSignature for each call
# site; emission without a signature falls back to the historical ``repr``.


def _resolve_emitter_registry(registry):
    """Build a ``{component_name: ComponentSignature}`` map.

    Pass ``None`` to use the live ``COMPONENT_REGISTRY`` (latest version of
    each component). Passing an explicit dict overrides the lookup; an
    explicit empty dict (``registry={}``) is the documented opt-out that
    disables canonical numeric rendering.

    Raises:
        ImportError: when ``registry is None`` and the live registry module
            cannot be imported. ``spec_to_dsl`` is the canonicalization
            point on the production save path (keel-api, chat-api, MCP
            tools); silently emitting non-canonical source on import
            failure is exactly the environment-dependent drift Option C
            was built to kill, so a broken registry install must fail
            loudly here — never degrade. (No-silent-fallbacks house rule;
            mirrors ``_resolve_type_name`` in registry_types.py.)
    """
    if registry is not None:
        return registry
    try:
        from pipeline_engine.base.registry import COMPONENT_REGISTRY, get_latest
    except ImportError as e:
        raise ImportError(
            "spec_to_dsl: cannot import the live component registry "
            "(pipeline_engine.base.registry), so canonical numeric "
            "rendering is unavailable. Fix the pipeline_engine install "
            "(the registry module and its dependencies must be "
            "importable), or pass an explicit registry mapping — "
            "registry={} to intentionally disable canonicalization."
        ) from e
    return {name: get_latest(name) for name in COMPONENT_REGISTRY}


def _unwrap_target_type(target_type):
    """Return the non-None members of a possibly-Optional/Union type."""
    if target_type is None:
        return ()
    import types as _types
    import typing

    origin = typing.get_origin(target_type)
    if origin is typing.Union or isinstance(target_type, _types.UnionType):
        return tuple(a for a in typing.get_args(target_type) if a is not type(None))
    return (target_type,)


def _should_render_as_float(target_type, value) -> bool:
    """True iff ``value`` is a whole int that should be emitted as ``N.0``.

    Fires only when the declared type set is exactly ``{float}`` after
    Optional unwrap. Ambiguous targets like ``int | float`` keep the input
    form so the user's choice survives.
    """
    if not isinstance(value, int) or isinstance(value, bool):
        return False
    members = _unwrap_target_type(target_type)
    return members == (float,)


def _dict_value_type(target_type):
    """Pull the value type out of ``dict[K, V]`` / ``Optional[dict[K, V]]``."""
    if target_type is None:
        return None
    import typing

    args = typing.get_args(target_type)
    origin = typing.get_origin(target_type)
    if origin is dict and len(args) == 2:
        return args[1]
    # Optional/Union wrappers — recurse into members
    for a in args:
        nested = _dict_value_type(a)
        if nested is not None:
            return nested
    return None


def _list_elem_type(target_type):
    """Pull the element type out of ``list[T]`` / ``Optional[list[T]]``."""
    if target_type is None:
        return None
    import typing

    args = typing.get_args(target_type)
    origin = typing.get_origin(target_type)
    if origin is list and len(args) == 1:
        return args[0]
    for a in args:
        nested = _list_elem_type(a)
        if nested is not None:
            return nested
    return None


def _block_id(parent_id: str, index: int, block_type: str, label: str = "") -> str:
    seed = f"{parent_id}:{index}:{block_type}:{label}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]


def _loc(context: str, counter: list[int] | None = None) -> SourceLocation:
    """Create a SourceLocation with a monotonically increasing synthetic line number.

    Graph-converted specs have no real source positions. Incrementing line numbers
    preserve definition-before-use ordering so the validator's forward-reference
    check works correctly.
    """
    if counter is not None:
        counter[0] += 1
        return SourceLocation(line=counter[0], col=0, context=context)
    return SourceLocation(line=0, col=0, context=context)


@dataclass
class GraphBlock:
    id: str
    type: str
    component: str | None = None
    params: dict[str, Any] | None = None
    branches: dict[str, list["GraphBlock"]] | None = None
    factoryName: str | None = None
    factoryArgs: dict[str, Any] | None = None
    slotName: str | None = None
    slotValue: Any = None
    extractKey: str | None = None
    variableName: str | None = None
    useRef: str | None = None
    useOutput: str | None = None
    useAs: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"id": self.id, "type": self.type}
        if self.component is not None:
            data["component"] = self.component
        if self.params is not None:
            data["params"] = _serialize_value(self.params)
        if self.branches is not None:
            data["branches"] = {
                name: [block.to_dict() for block in blocks]
                for name, blocks in self.branches.items()
            }
        if self.factoryName is not None:
            data["factoryName"] = self.factoryName
        if self.factoryArgs is not None:
            data["factoryArgs"] = _serialize_value(self.factoryArgs)
        if self.slotName is not None:
            data["slotName"] = self.slotName
        if self.slotValue is not None:
            data["slotValue"] = _serialize_value(self.slotValue)
        if self.extractKey is not None:
            data["extractKey"] = self.extractKey
        if self.variableName is not None:
            data["variableName"] = self.variableName
        for key in ("useRef", "useOutput", "useAs"):
            value = getattr(self, key)
            if value is not None:
                data[key] = value
        return data

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "GraphBlock":
        block_type = data.get("type")
        block_id = data.get("id")
        if not isinstance(block_type, str) or not block_type:
            raise ValueError("Graph block missing non-empty 'type'")
        if not isinstance(block_id, str) or not block_id:
            raise ValueError("Graph block missing non-empty 'id'")

        branches_raw = data.get("branches")
        branches: dict[str, list[GraphBlock]] | None = None
        if branches_raw is not None:
            if not isinstance(branches_raw, dict):
                raise ValueError(f"Block '{block_id}' has invalid 'branches'")
            branches = {}
            for branch_name, branch_blocks in branches_raw.items():
                if not isinstance(branch_name, str):
                    raise ValueError(f"Block '{block_id}' branch name must be a string")
                if not isinstance(branch_blocks, list):
                    raise ValueError(f"Block '{block_id}' branch '{branch_name}' must be a list")
                branches[branch_name] = [
                    GraphBlock.from_dict(item) for item in branch_blocks if isinstance(item, dict)
                ]
                if len(branches[branch_name]) != len(branch_blocks):
                    raise ValueError(
                        f"Block '{block_id}' branch '{branch_name}' contains invalid block entries"
                    )

        return GraphBlock(
            id=block_id,
            type=block_type,
            component=data.get("component"),
            params=data.get("params"),
            branches=branches,
            factoryName=data.get("factoryName"),
            factoryArgs=data.get("factoryArgs"),
            slotName=data.get("slotName"),
            slotValue=data.get("slotValue"),
            extractKey=data.get("extractKey"),
            variableName=data.get("variableName"),
            useRef=data.get("useRef"),
            useOutput=data.get("useOutput"),
            useAs=data.get("useAs"),
        )


@dataclass
class GraphFactoryParam:
    name: str
    default: Any = MISSING
    annotation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"name": self.name}
        if self.default is not MISSING:
            data["default"] = _serialize_value(self.default)
        if self.annotation is not None:
            data["annotation"] = self.annotation
        return data

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "GraphFactoryParam":
        name = data.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("Factory param missing non-empty 'name'")
        return GraphFactoryParam(
            name=name,
            default=data.get("default", MISSING),
            annotation=data.get("annotation"),
        )


@dataclass
class GraphFactoryDef:
    """A factory (or promoted pipeline variable) in the browser graph model.

    ``bodyName`` (Q-2516) is the ``name=`` the SOURCE declared on the body
    ``Pipeline([...])``, verbatim, or ``None`` when it declared none (absent
    on the wire). The one rule both writers follow: a body keeps a name
    only if the source declared one; otherwise it is emitted with no name
    and the resolver's automatic naming applies (a parameterised call is
    named ``<factory>_<k>=<v>…``, an unnamed variable body or no-arg call
    after its variable or factory). Before, every body was named after its factory, which collapses a
    parameterised factory's per-call names into one, so an unedited visual
    save changed the canonical hash and minted a version.
    """

    name: str
    params: list[GraphFactoryParam]
    body: list[GraphBlock]
    bodyName: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "params": [param.to_dict() for param in self.params],
            "body": [block.to_dict() for block in self.body],
        }
        if self.bodyName is not None:
            data["bodyName"] = self.bodyName
        return data

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "GraphFactoryDef":
        name = data.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("Factory definition missing non-empty 'name'")
        params_raw = data.get("params", [])
        body_raw = data.get("body", [])
        if not isinstance(params_raw, list) or not isinstance(body_raw, list):
            raise ValueError(f"Factory '{name}' has invalid params/body")
        params = [GraphFactoryParam.from_dict(p) for p in params_raw if isinstance(p, dict)]
        if len(params) != len(params_raw):
            raise ValueError(f"Factory '{name}' has invalid param entries")
        body = [GraphBlock.from_dict(b) for b in body_raw if isinstance(b, dict)]
        if len(body) != len(body_raw):
            raise ValueError(f"Factory '{name}' has invalid body block entries")
        body_name = data.get("bodyName")
        if body_name is not None and (not isinstance(body_name, str) or not body_name):
            raise ValueError(f"Factory '{name}' has an invalid 'bodyName'")
        return GraphFactoryDef(name=name, params=params, body=body, bodyName=body_name)


@dataclass
class GraphVariableDef:
    name: str
    steps: list[GraphBlock] = field(default_factory=list)
    literalValue: Any = MISSING

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"name": self.name}
        if self.steps:
            data["steps"] = [block.to_dict() for block in self.steps]
        if self.literalValue is not MISSING:
            data["literalValue"] = _serialize_value(self.literalValue)
        return data

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "GraphVariableDef":
        name = data.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("Variable definition missing non-empty 'name'")
        steps_raw = data.get("steps", [])
        if steps_raw is None:
            steps_raw = []
        if not isinstance(steps_raw, list):
            raise ValueError(f"Variable '{name}' has invalid 'steps'")
        steps = [GraphBlock.from_dict(b) for b in steps_raw if isinstance(b, dict)]
        if len(steps) != len(steps_raw):
            raise ValueError(f"Variable '{name}' has invalid step entries")
        return GraphVariableDef(
            name=name,
            steps=steps,
            literalValue=data.get("literalValue", MISSING),
        )


@dataclass
class GraphModel:
    blocks: list[GraphBlock]
    factories: list[GraphFactoryDef] = field(default_factory=list)
    variables: list[GraphVariableDef] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)
    pipelineName: str | None = None
    globals_: dict[str, Any] | None = None
    universe: dict[str, Any] | None = None
    execution: dict[str, Any] | None = None
    outputs: list[str] | None = None
    output_roles: dict[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "blocks": [block.to_dict() for block in self.blocks],
        }
        if self.factories:
            data["factories"] = [factory.to_dict() for factory in self.factories]
        if self.variables:
            data["variables"] = [var.to_dict() for var in self.variables]
        if self.metadata:
            data["metadata"] = self.metadata
        if self.globals_ is not None:
            data["globals"] = self.globals_
        if self.universe is not None:
            data["universe"] = self.universe
        if self.execution is not None:
            data["execution"] = self.execution
        if self.outputs is not None:
            data["outputs"] = list(self.outputs)
        if self.output_roles is not None:
            data["output_roles"] = dict(self.output_roles)
        return data

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "GraphModel":
        blocks_raw = data.get("blocks")
        if not isinstance(blocks_raw, list):
            raise ValueError("Graph model requires 'blocks' list")
        blocks = [GraphBlock.from_dict(b) for b in blocks_raw if isinstance(b, dict)]
        if len(blocks) != len(blocks_raw):
            raise ValueError("Graph model contains invalid block entries")

        factories_raw = data.get("factories") or []
        variables_raw = data.get("variables") or []
        metadata_raw = data.get("metadata") or {}
        if not isinstance(factories_raw, list):
            raise ValueError("Graph model 'factories' must be a list")
        if not isinstance(variables_raw, list):
            raise ValueError("Graph model 'variables' must be a list")
        if not isinstance(metadata_raw, dict):
            raise ValueError("Graph model 'metadata' must be an object")

        factories = [GraphFactoryDef.from_dict(f) for f in factories_raw if isinstance(f, dict)]
        if len(factories) != len(factories_raw):
            raise ValueError("Graph model contains invalid factory entries")
        variables = [GraphVariableDef.from_dict(v) for v in variables_raw if isinstance(v, dict)]
        if len(variables) != len(variables_raw):
            raise ValueError("Graph model contains invalid variable entries")

        metadata = {str(k): str(v) for k, v in metadata_raw.items()}
        # Read pipelineName for backward compat but discard it — top-level
        # pipeline naming is no longer exposed through the graph model.
        data.get("pipelineName")

        globals_raw = data.get("globals")
        universe_raw = data.get("universe")
        execution_raw = data.get("execution")
        outputs_raw = data.get("outputs")
        roles_raw = data.get("output_roles")
        if outputs_raw is not None and (
            not isinstance(outputs_raw, list) or any(not isinstance(v, str) for v in outputs_raw)
        ):
            raise ValueError("Graph model 'outputs' must be a list of strings")
        if roles_raw is not None and (
            not isinstance(roles_raw, dict)
            or any(not isinstance(k, str) or not isinstance(v, str) for k, v in roles_raw.items())
        ):
            raise ValueError("Graph model 'output_roles' must be a string-to-string object")

        return GraphModel(
            blocks=blocks,
            factories=factories,
            variables=variables,
            metadata=metadata,
            pipelineName=None,
            globals_=globals_raw if isinstance(globals_raw, dict) else None,
            universe=universe_raw if isinstance(universe_raw, dict) else None,
            execution=execution_raw if isinstance(execution_raw, dict) else None,
            outputs=outputs_raw,
            output_roles=roles_raw,
        )


def _serialize_value(value: Any) -> Any:
    if isinstance(value, VariableRef):
        return {"$ref": value.name}
    if isinstance(value, dict):
        return {k: _serialize_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_serialize_value(v) for v in value]
    return value


def _deserialize_value(value: Any, context: str, counter: list[int] | None = None) -> Any:
    if isinstance(value, dict) and set(value.keys()) == {"$ref"} and isinstance(value["$ref"], str):
        return VariableRef(name=value["$ref"], location=_loc(context, counter))
    if isinstance(value, dict):
        return {k: _deserialize_value(v, context, counter) for k, v in value.items()}
    if isinstance(value, list):
        return [_deserialize_value(v, context, counter) for v in value]
    return value


def graph_to_spec(graph: GraphModel | dict[str, Any]) -> StrategyFile:
    """Convert browser graph model to StrategyFile."""
    model = GraphModel.from_dict(graph) if isinstance(graph, dict) else graph
    # Monotonically increasing line counter so factories (emitted first) get
    # lower line numbers than pipeline steps that reference them.
    lc: list[int] = [0]

    factories: list[FactoryDef] = []
    variables: list[VariableAssignment] = []
    for factory in model.factories:
        params = [
            FactoryParam(
                name=p.name,
                default=_deserialize_value(
                    p.default, f"factory[{factory.name}].param[{p.name}]", lc
                )
                if p.default is not MISSING
                else MISSING,
                annotation=p.annotation,
            )
            for p in factory.params
        ]
        body_steps = [
            _graph_block_to_step(block, f"factory[{factory.name}].{block.id}", lc)
            for block in factory.body
        ]
        if factory.params:
            factories.append(
                FactoryDef(
                    name=factory.name,
                    params=params,
                    body=PipelineSpec(
                        steps=body_steps,
                        name=factory.bodyName,
                        location=_loc(f"factory[{factory.name}]", lc),
                    ),
                    location=_loc(f"factory[{factory.name}]", lc),
                )
            )
        else:
            # Zero-param factory → convert back to VariableAssignment
            variables.append(
                VariableAssignment(
                    name=factory.name,
                    value=PipelineSpec(
                        steps=body_steps,
                        name=factory.bodyName,
                        location=_loc(f"factory[{factory.name}]", lc),
                    ),
                    location=_loc(f"factory[{factory.name}]", lc),
                )
            )

    for var in model.variables:
        if var.literalValue is not MISSING:
            variables.append(
                VariableAssignment(
                    name=var.name,
                    value=_deserialize_value(var.literalValue, f"var[{var.name}]", lc),
                    location=_loc(f"var[{var.name}]", lc),
                )
            )
            continue
        steps = [
            _graph_block_to_step(block, f"var[{var.name}].{block.id}", lc) for block in var.steps
        ]
        variables.append(
            VariableAssignment(
                name=var.name,
                value=PipelineSpec(
                    steps=steps, name=var.name, location=_loc(f"var[{var.name}]", lc)
                ),
                location=_loc(f"var[{var.name}]", lc),
            )
        )

    # Post-pass: demote factory_call(0 args) → VariableRef when the target
    # is a zero-param factory (i.e., a promoted variable).
    variable_names = {v.name for v in variables if isinstance(v.value, PipelineSpec)}

    def _demote_factory_calls(steps: list) -> list:
        result = []
        for step in steps:
            if isinstance(step, FactoryCallSpec) and not step.args and step.name in variable_names:
                result.append(VariableRef(name=step.name, location=step.location))
            elif isinstance(step, ParallelSpec):
                new_branches = {k: _demote_factory_calls(v) for k, v in step.branches.items()}
                result.append(ParallelSpec(branches=new_branches, location=step.location))
            elif isinstance(step, PipelineSpec):
                result.append(
                    PipelineSpec(
                        steps=_demote_factory_calls(step.steps),
                        name=step.name,
                        location=step.location,
                    )
                )
            else:
                result.append(step)
        return result

    pipeline_steps = _demote_factory_calls(
        [_graph_block_to_step(block, f"pipeline.{block.id}", lc) for block in model.blocks]
    )

    # Also demote in factory bodies (factories can call other variables)
    for f in factories:
        f.body = PipelineSpec(
            steps=_demote_factory_calls(f.body.steps),
            name=f.body.name,
            location=f.body.location,
        )

    # Also demote in variable bodies (variables can reference other variables)
    for v in variables:
        if isinstance(v.value, PipelineSpec):
            v.value = PipelineSpec(
                steps=_demote_factory_calls(v.value.steps),
                name=v.value.name,
                location=v.value.location,
            )

    # Reconstruct GlobalsSpec from graph model
    globals_spec = None
    if model.globals_:
        globals_spec = GlobalsSpec(
            target_timeframe=model.globals_.get("target_timeframe"),
            bar_offset=model.globals_.get("bar_offset"),
            location=_loc("globals", lc),
        )

    # Reconstruct UniverseSpec from graph model
    universe_spec = None
    if model.universe:
        universe_spec = UniverseSpec(
            mode=model.universe.get("mode", "manual"),
            market=model.universe.get("market", "perp"),
            symbols=model.universe.get("symbols"),
            categories=model.universe.get("categories"),
            top_n=model.universe.get("top_n"),
            exclusions=model.universe.get("exclusions"),
            inclusions=model.universe.get("inclusions"),
            lookback=model.universe.get("lookback"),
            volume_quartiles=model.universe.get("volume_quartiles"),
            min_trailing_dollar_volume=model.universe.get("min_trailing_dollar_volume"),
            min_trailing_notional_proxy=model.universe.get("min_trailing_notional_proxy"),
            # S01 §5.7: as the graph carries it; a {"$ref": name} becomes the
            # variable reference the source declared, so the printer writes
            # the name back and the validator reports it.
            asset_classes=_deserialize_value(model.universe.get("asset_classes"), "universe"),
            # The picks model likewise (UNIVERSE-DESIGN §3.2): a `{"$ref"}`
            # anywhere inside these is the source's variable reference, so a
            # source -> graph -> source round trip prints the name back and
            # both validators judge a reference, never a dict that looks like
            # a pick.
            picks=_deserialize_value(model.universe.get("picks"), "universe"),
            all=_deserialize_value(model.universe.get("all"), "universe"),
            top_fraction=_deserialize_value(model.universe.get("top_fraction"), "universe"),
            min_history=_deserialize_value(model.universe.get("min_history"), "universe"),
            exclude_tags=_deserialize_value(model.universe.get("exclude_tags"), "universe"),
            resolved=model.universe.get("resolved"),
            resolved_at=model.universe.get("resolved_at"),
            groups=model.universe.get("groups"),
            max_leverages=model.universe.get("max_leverages"),
            resolution=model.universe.get("resolution"),
            location=_loc("universe", lc),
        )

    # Reconstruct ExecutionSpec from graph model. Per-param fallbacks come from
    # EXECUTION_PARAM_META (single source of truth in spec.py) — NOT hardcoded
    # literals. Hardcoding rebalance_method's fallback as "to_edge" here (its
    # real default is "to_center") was a B12 drift surface: a graph that omitted
    # rebalance_method got "to_edge" injected, which then tripped a spurious
    # IRRELEVANT_EXECUTION_PARAM warning in non-buffered modes.
    execution_spec = None
    if model.execution:

        def _exec_default(param: str):
            return EXECUTION_PARAM_META[param]["default"]

        execution_spec = ExecutionSpec(
            rebalance=model.execution.get("rebalance", _exec_default("rebalance")),
            on_change_tolerance=model.execution.get(
                "on_change_tolerance", _exec_default("on_change_tolerance")
            ),
            buffer_threshold=model.execution.get(
                "buffer_threshold", _exec_default("buffer_threshold")
            ),
            buffer_mode=model.execution.get("buffer_mode", _exec_default("buffer_mode")),
            rebalance_method=model.execution.get(
                "rebalance_method", _exec_default("rebalance_method")
            ),
            min_trade_size=model.execution.get("min_trade_size", _exec_default("min_trade_size")),
            location=_loc("execution", lc),
            # The graph dict's key-set IS its explicitness signal: spec_to_graph
            # emits exactly the explicit param set (execution_params_to_emit),
            # and the TS editor's parser likewise only includes keys the user
            # wrote. Unknown keys are not explicitness (they aren't params).
            explicit=frozenset(k for k in model.execution if k in EXECUTION_PARAM_META),
        )

    outputs_spec = None
    if model.outputs is not None:
        from pipeline_engine.dsl.parser import DSLParseError, _catalog_fix, _parse_outputs_call

        if model.execution is not None:
            raise DSLParseError(
                "Execution(...) and Outputs(...) cannot both appear: Execution makes a strategy, Outputs makes a screener",
                code="DECLARATION_CONFLICT",
                suggestion=_catalog_fix("DECLARATION_CONFLICT"),
            )
        text = "Outputs(slots=" + repr(model.outputs)
        if model.output_roles is not None:
            text += ", roles=" + repr(model.output_roles)
        call = ast.parse(text + ")", mode="eval").body
        outputs_spec = _parse_outputs_call(call)
        outputs_spec.location = _loc("outputs", lc)
    elif model.output_roles is not None:
        from pipeline_engine.dsl.parser import DSLParseError, _catalog_fix

        raise DSLParseError(
            "Output roles require an Outputs declaration",
            code="DECLARATION_ARG_SHAPE",
            suggestion=_catalog_fix("DECLARATION_ARG_SHAPE"),
        )

    return StrategyFile(
        metadata=dict(model.metadata) if model.metadata else {},
        factories=factories,
        variables=variables,
        pipeline=PipelineSpec(
            steps=pipeline_steps,
            name=None,
            location=_loc("pipeline", lc),
        ),
        globals_=globals_spec,
        universe=universe_spec,
        execution=execution_spec,
        outputs=outputs_spec,
    )


def _graph_block_to_step(block: GraphBlock, context: str, counter: list[int] | None = None):
    if block.type == "use":
        from pipeline_engine.dsl.use import UseSpec

        return UseSpec(block.useRef, block.useOutput, block.useAs, _loc(block.id, counter))
    if block.type == "component":
        if not block.component:
            raise ValueError(f"Graph block '{block.id}' missing component name")
        # Strip empty-string params — these are unset UI fields, not intentional values.
        # Letting them through would override meaningful defaults (e.g. timeframe='15min').
        raw_params = block.params or {}
        cleaned_params = {k: v for k, v in raw_params.items() if v != ""}
        params = _deserialize_value(cleaned_params, context, counter)
        return ComponentRef(
            name=block.component,
            params=params,
            location=_loc(block.id, counter),
        )
    if block.type == "parallel":
        branches = {}
        if not block.branches:
            raise ValueError(f"Parallel block '{block.id}' missing branches")
        for branch_name, branch_blocks in block.branches.items():
            branches[branch_name] = [
                _graph_block_to_step(b, f"{context}.branch[{branch_name}]", counter)
                for b in branch_blocks
            ]
        return ParallelSpec(branches=branches, location=_loc(block.id, counter))
    if block.type == "slot_store":
        if not block.slotName:
            raise ValueError(f"slot_store block '{block.id}' missing slotName")
        return SlotStoreSpec(slot_name=block.slotName, location=_loc(block.id, counter))
    if block.type == "slot_store_value":
        if not block.slotName:
            raise ValueError(f"slot_store_value block '{block.id}' missing slotName")
        # slotValue is the canonical field; fall back to params.value for compat
        value = block.slotValue
        if value is None and block.params:
            value = block.params.get("value")
        return SlotStoreValueSpec(
            slot_name=block.slotName,
            value=value,
            location=_loc(block.id, counter),
        )
    if block.type == "slot_load":
        if not block.slotName:
            raise ValueError(f"slot_load block '{block.id}' missing slotName")
        return SlotLoadSpec(slot_name=block.slotName, location=_loc(block.id, counter))
    if block.type == "slot_extract":
        key = block.extractKey
        if not key:
            raise ValueError(f"slot_extract block '{block.id}' missing extractKey")
        return SlotExtractSpec(key=key, location=_loc(block.id, counter))
    if block.type == "factory_call":
        if not block.factoryName:
            raise ValueError(f"factory_call block '{block.id}' missing factoryName")
        args = _deserialize_value(block.factoryArgs or {}, context, counter)
        return FactoryCallSpec(name=block.factoryName, args=args, location=_loc(block.id, counter))
    if block.type == "variable_ref":
        if not block.variableName:
            raise ValueError(f"variable_ref block '{block.id}' missing variableName")
        return VariableRef(name=block.variableName, location=_loc(block.id, counter))
    raise ValueError(f"Unsupported graph block type '{block.type}'")


def spec_to_graph(spec: StrategyFile) -> GraphModel:
    """Convert StrategyFile to browser graph model."""
    file_kind(spec)
    factories = []
    for factory in spec.factories:
        factories.append(
            GraphFactoryDef(
                name=factory.name,
                params=[
                    GraphFactoryParam(
                        name=param.name,
                        default=param.default,
                        annotation=param.annotation,
                    )
                    for param in factory.params
                ],
                body=_steps_to_graph_blocks(factory.body.steps, factory.name),
                bodyName=factory.body.name,
            )
        )

    # Unify pipeline variables as zero-param factories.
    # Literal variables stay in the variables array.
    variables: list[GraphVariableDef] = []
    for var in spec.variables:
        if isinstance(var.value, PipelineSpec):
            # Pipeline variable → factory with 0 params
            factories.append(
                GraphFactoryDef(
                    name=var.name,
                    params=[],
                    body=_steps_to_graph_blocks(var.value.steps, var.name),
                    bodyName=var.value.name,
                )
            )
        else:
            variables.append(
                GraphVariableDef(
                    name=var.name,
                    literalValue=_serialize_value(var.value),
                )
            )

    blocks = _steps_to_graph_blocks(spec.pipeline.steps, "root")

    # Post-pass: convert variable_ref blocks to factory_call when the variable
    # was promoted to a factory (pipeline variables).
    factory_names = {f.name for f in factories}
    _promote_to_factory_calls(blocks, factory_names)
    for f in factories:
        _promote_to_factory_calls(f.body, factory_names)

    # Convert GlobalsSpec to dict for graph model
    globals_dict = None
    if spec.globals_ is not None:
        globals_dict = {}
        if spec.globals_.target_timeframe is not None:
            globals_dict["target_timeframe"] = spec.globals_.target_timeframe
        if spec.globals_.bar_offset is not None:
            globals_dict["bar_offset"] = spec.globals_.bar_offset

    # Convert UniverseSpec to dict for graph model
    universe_dict = None
    if spec.universe is not None:
        universe_dict = {"mode": spec.universe.mode, "market": spec.universe.market}
        for attr in (
            "symbols",
            "categories",
            "top_n",
            "exclusions",
            "inclusions",
            "lookback",
            "volume_quartiles",
            # Both floor names, AS DECLARED: a graph represents the source
            # (the editor's validator must still see a deprecated alias to
            # warn on it). The DSL printer below is the writer that renames.
            "min_trailing_dollar_volume",
            "min_trailing_notional_proxy",
            "resolved",
            "resolved_at",
            "groups",
            "max_leverages",
            "resolution",
        ):
            val = getattr(spec.universe, attr)
            if val is not None:
                universe_dict[attr] = val
        # Asset classes as declared when set (S01 §5.7): a graph represents
        # the source, like the floor alias. A variable reference is the
        # graph's {"$ref": name}. Absent emits nothing, so a graph without
        # classes is byte-identical.
        if spec.universe.asset_classes is not None:
            universe_dict["asset_classes"] = _serialize_value(spec.universe.asset_classes)
        # The picks model as declared (UNIVERSE-DESIGN §3.2), like the classes:
        # the graph represents the source, the printer canonicalises. Absent
        # emits nothing, so a graph without picks is byte-identical.
        for attr in ("picks", "all", "top_fraction", "min_history", "exclude_tags"):
            val = getattr(spec.universe, attr)
            if val is not None:
                universe_dict[attr] = _serialize_value(val)

    # Convert ExecutionSpec to dict for graph model. The param set comes from
    # execution_params_to_emit — the SAME policy spec_to_dsl renders — so the
    # stored DSL and the derived graph can never disagree about which
    # Execution params exist (B6).
    execution_dict = None
    if spec.execution is not None:
        from pipeline_engine.dsl.spec import execution_params_to_emit

        execution_dict = dict(execution_params_to_emit(spec.execution))

    return GraphModel(
        blocks=blocks,
        factories=factories,
        variables=variables,
        metadata=dict(spec.metadata or {}),
        pipelineName=None,
        globals_=globals_dict,
        universe=universe_dict,
        execution=execution_dict,
        outputs=list(spec.outputs.slots) if spec.outputs is not None else None,
        output_roles=dict(spec.outputs.roles)
        if spec.outputs is not None and spec.outputs.roles is not None
        else None,
    )


def _promote_to_factory_calls(blocks: list[GraphBlock], factory_names: set[str]) -> None:
    """Convert variable_ref and forward-referenced component blocks to factory_call."""
    for i, block in enumerate(blocks):
        # variable_ref → factory_call
        if (
            block.type == "variable_ref"
            and block.variableName
            and block.variableName in factory_names
        ):
            blocks[i] = GraphBlock(
                id=block.id,
                type="factory_call",
                factoryName=block.variableName,
                factoryArgs={},
            )
        # component that's actually a forward-referenced factory/variable
        if block.type == "component" and block.component and block.component in factory_names:
            blocks[i] = GraphBlock(
                id=block.id,
                type="factory_call",
                factoryName=block.component,
                factoryArgs=block.params or {},
            )
        if block.type == "parallel" and block.branches:
            for branch_blocks in block.branches.values():
                _promote_to_factory_calls(branch_blocks, factory_names)


def _steps_to_graph_blocks(steps, parent_id: str) -> list[GraphBlock]:
    """Convert a list of spec steps to graph blocks, flattening nested PipelineSpecs.

    The graph model has no grouping block, so a nested pipeline's steps are
    spliced into the parent's list. Their ids are seeded with the nested
    step's own path, ``{parent_id}:{idx}:pipeline`` (Q-7154): seeded with the
    parent's id and the inner index, inner step ``j`` and outer step ``j`` of
    the same type and label shared one id. Every block outside a nested
    pipeline keeps its id. keel-app's ``dsl/parser.ts`` and keel-site's
    ``parseDsl.ts`` do the same; ``fixtures/block_id_vectors.json`` holds the
    three equal.
    """
    blocks: list[GraphBlock] = []
    for idx, step in enumerate(steps):
        if isinstance(step, PipelineSpec):
            blocks.extend(_steps_to_graph_blocks(step.steps, f"{parent_id}:{idx}:pipeline"))
        else:
            blocks.append(_step_to_graph_block(step, parent_id, idx))
    return blocks


def _step_to_graph_block(step, parent_id: str, index: int) -> GraphBlock:
    from pipeline_engine.dsl.use import UseSpec

    if isinstance(step, UseSpec):
        return GraphBlock(
            id=_block_id(parent_id, index, "use", step.ref),
            type="use",
            useRef=step.ref,
            useOutput=step.output,
            useAs=step.as_,
        )
    if isinstance(step, ComponentRef):
        block_id = _block_id(parent_id, index, "component", step.name)
        return GraphBlock(
            id=block_id,
            type="component",
            component=step.name,
            params=_serialize_value(step.params or {}),
        )
    if isinstance(step, ParallelSpec):
        block_id = _block_id(parent_id, index, "parallel")
        branches = {}
        for branch_name, branch_steps in step.branches.items():
            branches[branch_name] = _steps_to_graph_blocks(
                branch_steps, f"{block_id}:{branch_name}"
            )
        return GraphBlock(id=block_id, type="parallel", branches=branches)
    if isinstance(step, SlotStoreSpec):
        block_id = _block_id(parent_id, index, "slot_store", step.slot_name)
        return GraphBlock(id=block_id, type="slot_store", slotName=step.slot_name)
    if isinstance(step, SlotStoreValueSpec):
        block_id = _block_id(parent_id, index, "slot_store_value", step.slot_name)
        return GraphBlock(
            id=block_id,
            type="slot_store_value",
            slotName=step.slot_name,
            slotValue=step.value,
        )
    if isinstance(step, SlotLoadSpec):
        block_id = _block_id(parent_id, index, "slot_load", step.slot_name)
        return GraphBlock(id=block_id, type="slot_load", slotName=step.slot_name)
    if isinstance(step, SlotExtractSpec):
        block_id = _block_id(parent_id, index, "slot_extract", step.key)
        return GraphBlock(id=block_id, type="slot_extract", extractKey=step.key)
    if isinstance(step, FactoryCallSpec):
        block_id = _block_id(parent_id, index, "factory_call", step.name)
        return GraphBlock(
            id=block_id,
            type="factory_call",
            factoryName=step.name,
            factoryArgs=_serialize_value(step.args or {}),
        )
    if isinstance(step, VariableRef):
        block_id = _block_id(parent_id, index, "variable_ref", step.name)
        return GraphBlock(id=block_id, type="variable_ref", variableName=step.name)
    if isinstance(step, PipelineSpec):
        raise ValueError(
            "PipelineSpec in _step_to_graph_block should be handled by _steps_to_graph_blocks"
        )
    raise ValueError(f"Unsupported step type for graph conversion: {type(step).__name__}")


def spec_to_dsl(spec: StrategyFile, registry: dict | None = None) -> str:
    """Emit canonical DSL text from StrategyFile.

    Args:
        spec: The strategy to render.
        registry: Optional ``{component_name: ComponentSignature}`` map. When
            omitted, the live ``COMPONENT_REGISTRY`` is used. Pass an empty
            dict to disable canonical numeric rendering (legacy behaviour).
    """
    file_kind(spec)
    registry = _resolve_emitter_registry(registry)
    lines: list[str] = []

    # Emit metadata block (``# key: value``, insertion order) — the leading
    # comment lines parser._extract_metadata harvests. Emitting them back makes
    # metadata survive the parse→emit round trip (spec 04 §4.5 / W8): the
    # regex shape is identical in both directions, so emit∘parse is idempotent
    # by construction. TS graphToDsl mirrors this from GraphModel.metadata.
    if spec.metadata:
        for key, value in spec.metadata.items():
            lines.append(f"# {key}: {value}")
        lines.append("")

    # Emit Globals declaration
    if spec.globals_ is not None:
        globals_args = []
        if spec.globals_.target_timeframe is not None:
            globals_args.append(f"target_timeframe={_emit_value(spec.globals_.target_timeframe)}")
        if spec.globals_.bar_offset is not None:
            globals_args.append(f"bar_offset={_emit_value(spec.globals_.bar_offset)}")
        lines.append(f"Globals({', '.join(globals_args)})")
        lines.append("")

    # Emit Universe declaration
    if spec.universe is not None:
        universe_args = [f"mode={_emit_value(spec.universe.mode)}"]
        if spec.universe.market != "perp":
            universe_args.append(f"market={_emit_value(spec.universe.market)}")
        # Asset classes right after market (S01 §5.7): the normalised list
        # when valid, nothing for absent or crypto alone (so every stored
        # source is byte-identical), the value as declared when invalid.
        # The selection (UNIVERSE-DESIGN §3.2 rule 2): one pick prints FLAT
        # (asset_classes unless crypto, then its one size, then min_history),
        # two or more print as picks=[...] with no flat size or classes, so a
        # round trip is canonical. A declaration using none of the pick fields
        # prints asset_classes here and top_n below, byte-identical to before;
        # an invalid selection prints as declared (the validator reports it).
        selection = universe_selection_to_emit(spec.universe)
        for name, val in selection:
            universe_args.append(f"{name}={_emit_value(val)}")
        emitted = {name for name, _ in selection}
        for attr in (
            "symbols",
            "categories",
            "top_n",
            "top_fraction",
            "all",
            "min_history",
            "exclusions",
            "inclusions",
            "lookback",
            "volume_quartiles",
            "min_trailing_dollar_volume",
            "exclude_tags",
            "resolved",
            "resolved_at",
            "groups",
            "max_leverages",
            "resolution",
        ):
            if attr in emitted:
                continue
            if attr == "min_trailing_dollar_volume":
                # The floor, under its current name even when it was declared
                # through the deprecated alias (DV6b — the printer is a
                # writer); both names are printed only when both were declared.
                for name, floor in dollar_volume_floor_to_emit(spec.universe):
                    universe_args.append(f"{name}={_emit_value(floor)}")
                continue
            if attr == "exclude_tags":
                # Sorted and unique when valid, nothing for absent or empty,
                # as declared when invalid (the validator reports it).
                tags = exclude_tags_to_emit(spec.universe.exclude_tags)
                if tags is not None:
                    universe_args.append(f"exclude_tags={_emit_value(tags)}")
                continue
            val = getattr(spec.universe, attr)
            if val is not None:
                universe_args.append(f"{attr}={_emit_value(val)}")
        lines.append(f"Universe({', '.join(universe_args)})")
        lines.append("")

    # Emit Execution declaration. The param set comes from
    # execution_params_to_emit (spec.py) — the SAME policy spec_to_graph
    # dict-ifies — so a save can never persist a DSL and a graph that disagree
    # about Execution params (B6: the old hand-written loop here silently
    # dropped set-but-mode-irrelevant params that the graph loop kept).
    # Mode-irrelevant explicit params are kept; the validator's
    # IRRELEVANT_EXECUTION_PARAM advisory informs instead.
    if spec.execution is not None:
        import typing as _typing

        from pipeline_engine.dsl.spec import execution_params_to_emit

        # Resolve dataclass annotations (spec.py uses ``from __future__ import
        # annotations``) so float / float|None canonicalization fires correctly
        # for params like ``min_trade_size`` and ``buffer_threshold``. This can
        # only fail if spec.py's own annotations are broken — an engine bug
        # that must propagate, not silently degrade Execution emission to
        # non-canonical output (the old ``except Exception: exec_arg_types =
        # {}`` did exactly that).
        exec_arg_types = _typing.get_type_hints(ExecutionSpec)
        exec_args = []
        for param_name, val in execution_params_to_emit(spec.execution):
            target_type = exec_arg_types.get(param_name)
            exec_args.append(f"{param_name}={_emit_value(val, target_type=target_type)}")
        lines.append(f"Execution({', '.join(exec_args)})")
        lines.append("")

    if spec.outputs is not None:
        output_args = [f"slots={_emit_value(spec.outputs.slots)}"]
        if spec.outputs.roles is not None:
            roles = {
                name: spec.outputs.roles[name]
                for name in spec.outputs.slots
                if name in spec.outputs.roles
            }
            output_args.append(f"roles={_emit_value(roles)}")
        lines.append(f"Outputs({', '.join(output_args)})")
        lines.append("")

    for factory in spec.factories:
        params = []
        for param in factory.params:
            if param.default is MISSING:
                params.append(param.name)
            else:
                params.append(f"{param.name}={_emit_value(param.default)}")
        lines.append(f"def {factory.name}({', '.join(params)}):")
        pipeline_expr = _emit_pipeline_expr(factory.body, indent=4, registry=registry)
        lines.append(f"    return {pipeline_expr[0]}")
        for extra_line in pipeline_expr[1:]:
            lines.append(extra_line)
        lines.append("")

    for var in spec.variables:
        if isinstance(var.value, PipelineSpec):
            expr_lines = _emit_pipeline_expr(var.value, indent=0, registry=registry)
            lines.append(f"{var.name} = {expr_lines[0]}")
            lines.extend(expr_lines[1:])
        else:
            lines.append(f"{var.name} = {_emit_value(var.value)}")
        lines.append("")

    # Clear top-level pipeline name before emitting — inner pipeline names
    # (factories, variables) are kept for debugging, but the top-level name
    # is no longer exposed in DSL output.
    top_pipeline = PipelineSpec(
        steps=spec.pipeline.steps,
        name=None,
        location=spec.pipeline.location,
    )
    main_expr = _emit_pipeline_expr(top_pipeline, indent=0, registry=registry)
    lines.extend(main_expr)

    # Normalize trailing whitespace and final newline
    return "\n".join(line.rstrip() for line in lines).strip() + "\n"


def _emit_pipeline_expr(pipeline: PipelineSpec, indent: int, registry=None) -> list[str]:
    pad = " " * indent
    lines: list[str] = ["Pipeline(["]
    for step in pipeline.steps:
        step_lines = _emit_step_expr(step, indent + 4, registry)
        if len(step_lines) == 1:
            lines.append(f"{' ' * (indent + 4)}{step_lines[0]},")
        else:
            lines.append(f"{' ' * (indent + 4)}{step_lines[0]}")
            for mid in step_lines[1:-1]:
                lines.append(mid)
            lines.append(f"{step_lines[-1]},")
    closing = f"{pad}]"
    if pipeline.name is not None:
        closing += f", name={_emit_value(pipeline.name)}"
    closing += ")"
    lines.append(closing)
    return [f"{pad}{line}" if i == 0 else line for i, line in enumerate(lines)]


def _emit_step_expr(step, indent: int, registry=None) -> list[str]:
    from pipeline_engine.dsl.use import UseSpec, format_use_call

    if isinstance(step, UseSpec):
        return [format_use_call(step)]
    if isinstance(step, ComponentRef):
        sig = registry.get(step.name) if registry else None
        return [_emit_call(step.name, step.params, sig=sig)]
    if isinstance(step, FactoryCallSpec):
        # Factory calls bind to FactoryParam, not ComponentSignature.
        # The factory may produce typed canonicalization too if its FactoryParam
        # has a declared type, but the bigger problem (component params) is
        # already covered. Leave as-is for now.
        return [_emit_call(step.name, step.args)]
    if isinstance(step, SlotStoreSpec):
        return [f"Store({_emit_value(step.slot_name)})"]
    if isinstance(step, SlotStoreValueSpec):
        return [f"StoreValue({_emit_value(step.slot_name)}, {_emit_value(step.value)})"]
    if isinstance(step, SlotLoadSpec):
        return [f"Load({_emit_value(step.slot_name)})"]
    if isinstance(step, SlotExtractSpec):
        return [f"Extract(key={_emit_value(step.key)})"]
    if isinstance(step, VariableRef):
        return [step.name]
    if isinstance(step, PipelineSpec):
        return _emit_pipeline_expr(step, indent, registry)
    if isinstance(step, ParallelSpec):
        pad = " " * indent
        lines = ["{"]
        for branch_name, branch_steps in step.branches.items():
            lines.append(f"{pad}    {_emit_value(branch_name)}: [")
            for branch_step in branch_steps:
                branch_step_lines = _emit_step_expr(branch_step, indent + 8, registry)
                if len(branch_step_lines) == 1:
                    lines.append(f"{pad}        {branch_step_lines[0]},")
                else:
                    lines.append(f"{pad}        {branch_step_lines[0]}")
                    for mid in branch_step_lines[1:-1]:
                        lines.append(mid)
                    lines.append(f"{branch_step_lines[-1]},")
            lines.append(f"{pad}    ],")
        lines.append(f"{pad}}}")
        return lines
    raise ValueError(f"Unsupported step type for DSL emission: {type(step).__name__}")


def _emit_call(name: str, args: dict[str, Any] | None, sig=None) -> str:
    if not args:
        return f"{name}()"
    parts: list[str] = []
    for key, value in args.items():
        pinfo = sig.parameters.get(key) if sig is not None else None
        target_type = pinfo.type_ if pinfo is not None else None
        parts.append(f"{key}={_emit_value(value, target_type=target_type)}")
    return f"{name}({', '.join(parts)})"


def _emit_value(value: Any, target_type: Any = None) -> str:
    if isinstance(value, VariableRef):
        return value.name
    if value is MISSING:
        return "None"
    if isinstance(value, str):
        return repr(value)
    if isinstance(value, dict):
        # Recurse with the declared value type so e.g. weights: dict[str, float]
        # canonicalizes {"a": 1} → {'a': 1.0}.
        v_type = _dict_value_type(target_type)
        items = [
            f"{_emit_value(k)}: {_emit_value(v, target_type=v_type)}" for k, v in value.items()
        ]
        return "{" + ", ".join(items) + "}"
    if isinstance(value, list):
        elem_type = _list_elem_type(target_type)
        return "[" + ", ".join(_emit_value(v, target_type=elem_type) for v in value) + "]"
    if isinstance(value, tuple):
        inner = ", ".join(_emit_value(v) for v in value)
        if len(value) == 1:
            inner += ","
        return "(" + inner + ")"
    # Canonical numeric: int → declared-float param renders with explicit ``.0``
    if _should_render_as_float(target_type, value):
        return f"{value}.0"
    return repr(value)


__all__ = [
    "GraphBlock",
    "GraphFactoryDef",
    "GraphFactoryParam",
    "GraphModel",
    "GraphVariableDef",
    "graph_to_spec",
    "spec_to_dsl",
    "spec_to_graph",
]
