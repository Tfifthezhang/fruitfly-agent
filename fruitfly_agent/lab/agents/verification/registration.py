"""Register task-verification through the shared Catalog."""
from fruitfly_agent.lab.catalog.models import define_mechanism, ParameterDescriptor, MechanismEffects
from fruitfly_agent.lab.catalog.classification import AGENTS
from fruitfly_agent.runtime_spec.documents import parameter_default
from .factory import install
from .improvement import register

RESOURCE = ('fruitfly_agent.lab.agents.verification.methods.evidence_based', 'defaults.yaml')
BOUNDS = {'max_visible_checks': (1, 32)}


def definition():
    fields = {
        'max_visible_checks': ('Visible evidence limit',
            'Maximum number of evidence references displayed in a verification receipt.'),
        'review': ('Verification instructions',
            'Guidance for checking recorded evidence and reporting limitations.'),
    }
    paths = {k: ('settings.' if k in BOUNDS else 'instructions.') + k for k in fields}
    params = tuple(ParameterDescriptor(k, 'integer' if k in BOUNDS else 'string',
        *fields[k], parameter_default(*RESOURCE, path), minimum=BOUNDS.get(k, (None, None))[0],
        maximum=BOUNDS.get(k, (None, None))[1]) for k, path in paths.items())
    owner = define_mechanism('task-verification', layer='capability',
        family='tools', context_phase=None, label='Task verification',
        description='Check recorded execution evidence against declared task requirements before marking work complete. Report missing checks and unresolved conditions.', order=31,
        requires=frozenset({'task-management'}),
        display_order=20, install=install, feature_path=(AGENTS,), parameters=params, parameter_paths=paths,
        default_resource=RESOURCE, effects=MechanismEffects(tools=('verify_progress',), writes_files=True),
        implementation_path='fruitfly_agent/lab/agents/verification/methods/evidence_based/algorithm.py',
        documentation_path='fruitfly_agent/lab/agents/verification/README.md')
    return register(owner)
