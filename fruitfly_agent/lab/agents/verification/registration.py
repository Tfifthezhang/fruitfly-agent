"""Register task-verification through the shared Catalog."""
from fruitfly_agent.lab.catalog.models import define_mechanism, ParameterDescriptor, MechanismEffects
from fruitfly_agent.lab.catalog.classification import AGENTS
from fruitfly_agent.runtime_spec.documents import parameter_default
from fruitfly_agent.lab.catalog.model_roles import ModelRoleRequirement
from .factory import install
from .improvement import register

RESOURCE = ('fruitfly_agent.lab.agents.verification.methods.evidence_based', 'defaults.yaml')
BOUNDS = {'review_image_bytes': (0, 16777216), 'review_tokens': (128, 4096), 'review_bytes': (512, 64000), 'review_seconds': (1, 180), 'max_visible_checks': (1, 32)}


def definition():
    fields = {
        'review_image_bytes': ('Cited image budget', 'Total base64 bytes for cited images. Zero disables forwarding.'),
        'quality_prompt': ('Text review instructions', 'Evaluate bounded, cited materials in an independent request.'),
        'review_tokens': ('Review output tokens', 'Maximum output for one advisory review.'),
        'review_bytes': ('Review input bytes', 'Maximum serialized review material.'),
        'review_seconds': ('Review timeout', 'Maximum seconds for an advisory review.'),
        'max_visible_checks': ('Visible evidence limit',
            'Maximum number of evidence references displayed in a verification receipt.'),
        'review': ('Verification instructions',
            'Guidance for checking recorded evidence and reporting limitations.'),
    }
    paths = {k: ('settings.' if k in BOUNDS else 'instructions.') + k for k in fields}
    params = tuple(ParameterDescriptor(k, 'integer' if k in BOUNDS else 'string',
        *fields[k], parameter_default(*RESOURCE, path), minimum=BOUNDS.get(k, (None, None))[0],
        maximum=BOUNDS.get(k, (None, None))[1]) for k, path in paths.items())
    params += (ParameterDescriptor('model_review', 'boolean', 'Advisory model review',
        'Allow explicit quality checks to send cited materials to the reviewer model. May incur costs.',
        parameter_default(*RESOURCE, 'settings.model_review')),
        ParameterDescriptor('model_profile', 'string', 'Reviewer model', 'Inherits executor by default.', ''))
    paths['model_profile'] = 'settings.model_profile'
    paths['model_review'] = 'settings.model_review'
    owner = define_mechanism('task-verification', layer='capability',
        family='tools', context_phase=None, label='Task verification',
        description='Verify execution and optional exact result text. Advisory model review is opt-in. Report missing checks and unresolved conditions.', order=31,
        requires=frozenset({'task-management'}),
        display_order=20, install=install, feature_path=(AGENTS,), parameters=params, parameter_paths=paths,
        model_role_parameters={'task_reviewer': ModelRoleRequirement('model_profile',
            'Review cited task materials.', required_when=lambda values: values.get('model_review', False))},
        default_resource=RESOURCE, effects=MechanismEffects(uses_provider=True, uses_network=True,
        cost_notice='Optional reviews may incur model costs.', tools=('verify_progress',), writes_files=True),
        implementation_path='fruitfly_agent/lab/agents/verification/methods/evidence_based/algorithm.py',
        documentation_path='fruitfly_agent/lab/agents/verification/README.md')
    return register(owner)
