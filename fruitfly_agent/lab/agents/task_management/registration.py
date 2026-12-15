"""Register task-management through the shared Catalog."""
from fruitfly_agent.lab.catalog.models import define_mechanism, ParameterDescriptor, MechanismEffects
from fruitfly_agent.lab.catalog.classification import AGENTS
from fruitfly_agent.runtime_spec.documents import parameter_default
from .factory import install
from .improvement import register

RESOURCE = ('fruitfly_agent.lab.agents.task_management.methods.structured', 'defaults.yaml')
BOUNDS = {'max_work_items': (1, 256), 'max_dependencies': (1, 32), 'progress_reminder_interval': (2, 100), 'max_completion_followups': (0, 1)}


def definition():
    fields = {
        'max_work_items': ('Maximum work items',
            'Maximum number of items allowed in one objective.'),
        'max_dependencies': ('Dependencies per item',
            'Maximum number of prerequisite items for each work item.'),
        'progress_reminder_interval': ('Progress reminder interval',
            'Successful non-management tool results between progress reminders.'),
        'max_completion_followups': ('Completion follow-ups',
            'Maximum additional reminders when the agent attempts to finish with active work. Zero disables them.'),
        'planning': ('Planning instructions',
            'Guide the creation and revision of objectives and dependent work items.'),
        'progress': ('Progress reporting instructions',
            'Explain when to record progress, blockers and evidence.'),
        'read': ('Plan inspection instructions',
            'Explain how to inspect the plan and retrieve user corrections.'),
        'request': ('User input instructions',
            'Guide requests for clarification, resources and review.'),
        'recovery': ('Recovery instructions',
            'Guide inspection of uncertain effects before retrying.'),
        'review': ('Completion review instructions',
            'Guide review of outstanding requirements before finishing.'),
    }
    paths = {k: ('settings.' if k in BOUNDS else 'instructions.') + k for k in fields}
    params = tuple(ParameterDescriptor(k, 'integer' if k in BOUNDS else 'string',
        *fields[k], parameter_default(*RESOURCE, path), minimum=BOUNDS.get(k, (None, None))[0],
        maximum=BOUNDS.get(k, (None, None))[1]) for k, path in paths.items())
    owner = define_mechanism('task-management', layer='capability',
        family='tools', context_phase=None, label='Task management',
        description='Track objectives, requirements, dependencies, and progress across execution steps. Preserve task state for inspection and recovery after interruption.', order=30,
        display_order=10, install=install, feature_path=(AGENTS,), parameters=params, parameter_paths=paths,
        default_resource=RESOURCE, effects=MechanismEffects(tools=('update_plan', 'get_plan', 'record_progress', 'request_user_input'), writes_files=True),
        implementation_path='fruitfly_agent/lab/agents/task_management/methods/structured/algorithm.py',
        documentation_path='fruitfly_agent/lab/agents/task_management/README.md')
    return register(owner)
