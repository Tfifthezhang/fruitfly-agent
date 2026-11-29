"""Public, replaceable evidence-selection implementation and configuration."""
from .configuration import MaterialSettings, SelectionSettings
from .methods.focused import FocusedGroupSelector
from .methods.representative.algorithm import RepresentativeSelector


def create_evidence_selector(component_settings=None, *, bounded: bool = False, read=None):
    """Instantiate the configured evidence selector without exposing concrete method imports."""
    material_settings = MaterialSettings.from_parameters((component_settings or {}).get('evidence_selection', {}))
    return FocusedGroupSelector(material_settings.material_policy, material_settings.optional_categories,
                                bounded=bounded, read=read)


__all__ = ['MaterialSettings', 'RepresentativeSelector', 'SelectionSettings', 'create_evidence_selector']
