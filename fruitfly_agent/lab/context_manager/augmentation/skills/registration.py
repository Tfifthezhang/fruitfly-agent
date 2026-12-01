"""Public registration entry for the current progressive Skill loader."""
from .methods.indexed_documents.registration import definition
from .methods.installation_tool.algorithm import install
from fruitfly_agent.lab.catalog.classification import CONTEXT, AUGMENTATION, SKILLS
from fruitfly_agent.lab.catalog.models import MechanismEffects, define_mechanism
from fruitfly_agent.lab.tools.improvement import native_tool


def installation_tool():
    return native_tool(define_mechanism(
        'skill-install-tool', layer='capability', family='tools', label='Install Skills with confirmation',
        description='Request Skill installation through the daily host.',
        install=install, order=35, requires=frozenset({'skills'}),
        effects=MechanismEffects(uses_network=True, writes_files=True, tools=('install_skill',)),
        implementation_path='fruitfly_agent/lab/context_manager/augmentation/skills/methods/installation_tool/algorithm.py',
        documentation_path='fruitfly_agent/lab/context_manager/augmentation/skills/README.md',
        default_resource=('fruitfly_agent.lab.context_manager.augmentation.skills.methods.installation_tool', 'defaults.yaml'),
        feature_path=(CONTEXT, AUGMENTATION, SKILLS),
    ))


def definitions():
    return (definition(), installation_tool())
