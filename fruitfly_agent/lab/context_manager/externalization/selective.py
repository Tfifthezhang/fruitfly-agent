"""Register selective-externalization through the shared Catalog."""
from fruitfly_agent.lab.catalog.models import define_mechanism, ParameterDescriptor, MechanismEffects
from fruitfly_agent.lab.catalog.classification import CONTEXT, EXTERNALIZATION
from fruitfly_agent.runtime_spec.documents import parameter_default
from .methods.selective.algorithm import install
from fruitfly_agent.lab.catalog.adapters.parameters import editable_parameters

RESOURCE = ('fruitfly_agent.lab.context_manager.externalization.methods.selective', 'defaults.yaml')
BOUNDS = {'threshold_chars': (2048, 64000), 'preview_chars': (128, 1536), 'keep_recent': (1, 16)}


def definition():
    fields = {
        'threshold_chars': ('Externalization threshold',
            'Minimum tool-result length in characters eligible for externalization.'),
        'preview_chars': ('Preview length',
            'Number of original characters retained in the preview.'),
        'keep_recent': ('Recent results to keep',
            'Number of recent tool results preserved in full.'),
        'usage': ('Retrieval instructions',
            'Guidance for retrieving original content from resource references.'),
    }
    paths = {k: ('settings.' if k in BOUNDS else 'instructions.') + k for k in fields}
    params = tuple(ParameterDescriptor(k, 'integer' if k in BOUNDS else 'string',
        *fields[k], parameter_default(*RESOURCE, path), minimum=BOUNDS.get(k, (None, None))[0],
        maximum=BOUNDS.get(k, (None, None))[1]) for k, path in paths.items())
    owner = define_mechanism('selective-externalization', layer='online',
        family='context', context_phase='externalization', label='Selective externalization',
        description='Replace older large tool results with compact previews and readable references. Keep recent results available and retrieve original content on demand.', order=65,
        requires=frozenset({'read-tool'}), exclusive_group='externalization', selection_group='externalization', selection_group_label='Externalization',
        display_order=60, install=install, feature_path=(CONTEXT, EXTERNALIZATION,), parameters=params, parameter_paths=paths,
        default_resource=RESOURCE, effects=MechanismEffects(tools=(), writes_files=True),
        implementation_path='fruitfly_agent/lab/context_manager/externalization/methods/selective/algorithm.py',
        documentation_path='fruitfly_agent/lab/context_manager/externalization/methods/selective/README.md')
    return editable_parameters(owner, ('usage', 'threshold_chars', 'preview_chars', 'keep_recent'))
