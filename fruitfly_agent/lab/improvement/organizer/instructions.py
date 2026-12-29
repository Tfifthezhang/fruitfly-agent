"""Organizer I instructions, independent of editor and assessor implementations."""
from dataclasses import dataclass, asdict, field
from fruitfly_agent.runtime_spec.documents import parameter_default
from fruitfly_agent.improvement.contracts.validation import bounded
from ..components.instructions import InstructionTarget


@dataclass(frozen=True)
class OrganizerInstructions:
    system: str = field(default_factory=lambda: parameter_default(__package__ + '.methods.layered', 'defaults.yaml', 'instructions.system'))
    organize: str = field(default_factory=lambda: parameter_default(__package__ + '.methods.layered', 'defaults.yaml', 'instructions.organize'))

    extract: str = field(default_factory=lambda: parameter_default(__package__ + '.methods.layered', 'defaults.yaml', 'instructions.extract'))

    def __post_init__(self):
        for value in asdict(self).values():
            bounded(value, 16000)


def default_instructions(method: str = 'layered') -> OrganizerInstructions:
    if method not in {'layered', 'contrastive', 'direct'}:
        raise ValueError('organizer method must be layered, contrastive, or direct')
    pkg = __package__ + '.methods.' + method
    return OrganizerInstructions(
        system=parameter_default(pkg, 'defaults.yaml', 'instructions.system'),
        organize=parameter_default(pkg, 'defaults.yaml', 'instructions.organize'),
        extract=parameter_default(pkg, 'defaults.yaml', 'instructions.extract'),
    )


def instruction_target(instructions=None, *, text=None, defaults=None):
    resolved_defaults = defaults or OrganizerInstructions()
    return InstructionTarget('improvement-organizer', instructions or resolved_defaults,
        defaults=resolved_defaults, label='Improvement evidence organizer', text=text,
        descriptions={'system': 'Role boundary and faithful use of original evidence.',
            'extract': 'Task-local interpretation of event metadata.',
            'organize': 'Readable structure, summaries, navigation and source attribution.'})
