"""Public configuration API for Catalog consumers."""

from .surfaces import (
    PreparedContent as PreparedContent,
    ConfigurationSurface as ConfigurationSurface,
    configuration_surfaces as configuration_surfaces,
)
from .normalization import (
    configure_profile as configure_profile,
    load_system_config as load_system_config,
)
from .inventory import (
    edit_grants as edit_grants,
    text_edit_options as text_edit_options,
    configuration_inventory as configuration_inventory,
    validate_component_options as validate_component_options,
)
from .materialization import (
    component_profile as component_profile,
    materialize_system as materialize_system,
)
from .bindings import (
    bind_component_changes as bind_component_changes,
    restore_component_settings as restore_component_settings,
    reset_artifact_binding as reset_artifact_binding,
    normalize_configuration_binding as normalize_configuration_binding,
)
from .content_inputs import (
    configuration_resources as configuration_resources,
    prepare_content_inputs as prepare_content_inputs,
    personal_source_loaders as personal_source_loaders,
)
