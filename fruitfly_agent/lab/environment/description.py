"""Public, non-secret execution metadata published by environment installers."""
from dataclasses import dataclass, field


EXECUTION_ENVIRONMENT_CHECK = "execution-environment-check"
EXECUTION_ENVIRONMENT_RESPONSE = "execution-environment-response"
EXECUTION_ENVIRONMENT_COMPONENT = "execution-environment-description"
EXECUTION_WORKSPACE_RESOLVER = "execution-workspace-resolver"


@dataclass(frozen=True)
class ExecutionWorkspace:
    directory: str
    identity: str
    mechanism: str
    parameter: str
    instructions: str
    source_files: dict[str, bytes] = field(default_factory=dict)


@dataclass(frozen=True)
class ExecutionEnvironmentDescription:
    """Describe installed file/Bash execution, without transport or credentials."""

    label: str
    working_directory: str
    server: str = ""
