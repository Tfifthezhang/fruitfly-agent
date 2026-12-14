"""Owned local and remote environment registration."""
from dataclasses import replace
import os
from pathlib import Path
from fruitfly_agent.runtime_spec.documents import parameter_default
from fruitfly_agent.lab.catalog.models import define_mechanism as _definition
from fruitfly_agent.lab.catalog.models import MechanismDefinition, ParameterDescriptor, MechanismEffects
from fruitfly_agent.lab.catalog.classification import OptimizationCoverage
from fruitfly_agent.lab.catalog.assembly import AssemblyState, AssemblyContext, require_workspace_path
from typing import Any, Mapping
from fruitfly_agent.lab.catalog.classification import ENVIRONMENT
from . import LocalEnv
from .description import EXECUTION_ENVIRONMENT_COMPONENT, ExecutionEnvironmentDescription
from .methods.remote.registration import definition as remote_definition


LOCAL_DEFAULTS = ('fruitfly_agent.lab.environment.methods.local', 'defaults.yaml')


def _validate_local(parameters):
    paths = parameters.get('extra_path', ())
    if not isinstance(paths, (list, tuple)) or len(paths) > 16:
        raise ValueError('extra_path requires up to 16 absolute directories')
    seen = set()
    for item in paths:
        if (not isinstance(item, str) or item.strip() != item or os.pathsep in item
                or any(ord(c) < 32 for c in item) or not Path(item).is_absolute()
                or '..' in Path(item).parts or Path(item) in seen):
            raise ValueError('extra_path requires unique absolute directories')
        seen.add(Path(item))


def definitions():
    return (_definition(
            "local-env",
            optimization_coverage=OptimizationCoverage('protected', 'Execution backend binding; tool and context owners expose optimization surfaces.'),
            layer="capability",
            family="environment",
            label="Local environment",
            description="Use the workspace filesystem and local shell.",
            install=_install_local_env,
            default_resource=LOCAL_DEFAULTS,
            parameters=(ParameterDescriptor('extra_path', 'string_list', 'Extra shell directories',
                'Append local executable directories after the configured search path.',
                tuple(parameter_default(*LOCAL_DEFAULTS, 'settings.extra_path'))),),
            parameter_paths={'extra_path': 'settings.extra_path'},
            validate_parameters=_validate_local,
            implementation_path='fruitfly_agent/lab/environment/methods/local/algorithm.py',
            documentation_path='fruitfly_agent/lab/environment/README.md',
            default=True,
            order=10,
            exclusive_group="environment",
            provides=frozenset({"execution-env"}),
            execution_description=lambda parameters, workspace: ExecutionEnvironmentDescription('Local', str(workspace)),
        feature_path=(ENVIRONMENT,),
), remote_definition())


def _install_local_env(state: AssemblyState, context: AssemblyContext, parameters: Mapping[str, Any]) -> AssemblyState:
    backend = context.execution_env or LocalEnv(str(context.workspace))
    paths = parameters['extra_path']
    if paths and context.execution_env is not None:
        raise ValueError('extra_path requires the native local environment')
    if context.execution_env is None:
        if any(not Path(item).is_dir() for item in paths):
            raise ValueError('extra_path directory unavailable')
        overrides = {}
        if paths:
            base = (context.process_environment or {}).get('PATH') or os.defpath
            overrides['PATH'] = os.pathsep.join((base, *paths))
        state = state.with_component('local-process-routing', overrides)
    return replace(
        state,
        config=replace(state.config, env=backend),
    ).with_component(EXECUTION_ENVIRONMENT_COMPONENT,
        ExecutionEnvironmentDescription("Local", backend.cwd))
