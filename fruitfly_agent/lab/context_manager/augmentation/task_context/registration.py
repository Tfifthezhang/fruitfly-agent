"""Register task-context through the shared Catalog."""
from fruitfly_agent.lab.catalog.models import define_mechanism, ParameterDescriptor, MechanismEffects
from fruitfly_agent.lab.catalog.classification import CONTEXT, AUGMENTATION
from fruitfly_agent.runtime_spec.documents import parameter_default
from .factory import install
from .improvement import register

RESOURCE = ('fruitfly_agent.lab.context_manager.augmentation.task_context.methods.focused', 'defaults.yaml')
BOUNDS = {'max_context_tokens': (512, 16384), 'max_visible_items': (1, 64), 'max_recent_evidence': (1, 32)}


def definition():
    fields = {
        'max_context_tokens': ('Task context budget',
            'Budget for the task projection, enforced using a conservative UTF-8 byte limit.'),
        'max_visible_items': ('Visible work items',
            'Maximum number of work items included in each projection.'),
        'max_recent_evidence': ('Recent evidence references',
            'Maximum number of recent evidence references included in the projection.'),
        'usage': ('Task context instructions',
            'Guidance for using the projected task state.'),
    }
    paths = {k: ('settings.' if k in BOUNDS else 'instructions.') + k for k in fields}
    params = tuple(ParameterDescriptor(k, 'integer' if k in BOUNDS else 'string',
        *fields[k], parameter_default(*RESOURCE, path), minimum=BOUNDS.get(k, (None, None))[0],
        maximum=BOUNDS.get(k, (None, None))[1]) for k, path in paths.items())
    owner = define_mechanism('task-context', layer='online',
        family='context', context_phase='augmentation', label='Task context',
        description='Include the current objective, constraints, unfinished work, and recent evidence in model requests using a bounded context budget.', order=49,
        requires=frozenset({'task-management'}),
        install=install, feature_path=(CONTEXT, AUGMENTATION,), parameters=params, parameter_paths=paths,
        default_resource=RESOURCE, effects=MechanismEffects(tools=(), writes_files=False),
        implementation_path='fruitfly_agent/lab/context_manager/augmentation/task_context/methods/focused/algorithm.py',
        documentation_path='fruitfly_agent/lab/context_manager/augmentation/task_context/README.md')
    return register(owner)
