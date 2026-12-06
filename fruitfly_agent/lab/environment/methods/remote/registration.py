"""Catalog registration of the SSH backend and its non-secret inputs."""
from fruitfly_agent.runtime_spec.documents import parameter_default
from dataclasses import replace
from fruitfly_agent.lab.catalog.classification import ENVIRONMENT, OptimizationCoverage
from pathlib import Path

from fruitfly_agent.core.mechanisms import MechanismContribution, MechanismDescriptor, MechanismEffects, ParameterDescriptor
from fruitfly_agent.lab.catalog.models import MechanismDefinition, MechanismSetup, SetupCredential
from fruitfly_agent.improvement.contracts.versions import EXPERIMENT_BLOCKERS_COMPONENT
from fruitfly_agent.lab.environment.description import EXECUTION_ENVIRONMENT_CHECK, EXECUTION_ENVIRONMENT_COMPONENT, EXECUTION_ENVIRONMENT_RESPONSE, EXECUTION_WORKSPACE_RESOLVER, ExecutionEnvironmentDescription
from fruitfly_agent.lab.environment.methods.remote.config import SshConfig
from fruitfly_agent.lab.environment.methods.remote.environment import SshEnv


def definition():
    return MechanismDefinition(
        MechanismDescriptor('remote-env', 'Remote environment',
            'Read and write remote files and run Bash commands through verified SSH.',
            contributions=(MechanismContribution('capability', 'environment'),),
            parameters=(
                ParameterDescriptor('host', 'string', 'Server address', 'Hostname or IP address; no account or port.', parameter_default('fruitfly_agent.lab.environment.methods.remote', 'defaults.yaml', 'host')),
                ParameterDescriptor('port', 'integer', 'SSH port', 'Server SSH TCP port.', parameter_default('fruitfly_agent.lab.environment.methods.remote', 'defaults.yaml', 'port'), minimum=1, maximum=65535),
                ParameterDescriptor('cwd', 'string', 'Remote directory', 'Existing absolute POSIX working directory on the server.', parameter_default('fruitfly_agent.lab.environment.methods.remote', 'defaults.yaml', 'cwd')),
                ParameterDescriptor('username_env', 'string', 'Account variable', 'Secret environment variable name, never the account value.', parameter_default('fruitfly_agent.lab.environment.methods.remote', 'defaults.yaml', 'username_env')),
                ParameterDescriptor('password_env', 'string', 'Password variable', 'Secret environment variable name, never the password value.', parameter_default('fruitfly_agent.lab.environment.methods.remote', 'defaults.yaml', 'password_env')),
                ParameterDescriptor('known_hosts', 'string', 'Known hosts file', 'Local verified OpenSSH known_hosts file; relative to the local workspace.', parameter_default('fruitfly_agent.lab.environment.methods.remote', 'defaults.yaml', 'known_hosts')),
                ParameterDescriptor('connect_timeout_seconds', 'number', 'Connection deadline', 'Seconds for each SSH connection phase.', parameter_default('fruitfly_agent.lab.environment.methods.remote', 'defaults.yaml', 'connect_timeout_seconds'), minimum=.1, maximum=300),
                ParameterDescriptor('operation_timeout_seconds', 'number', 'I/O deadline', 'Seconds for SFTP and SSH channel operations.', parameter_default('fruitfly_agent.lab.environment.methods.remote', 'defaults.yaml', 'operation_timeout_seconds'), minimum=.1, maximum=300),
            ),
            exclusive_group='environment', install_order=10,
            conflicts=frozenset({'ipython-tool'}),
            effects=MechanismEffects(uses_network=True, writes_files=True,
                cost_notice='Selected file and Bash tools operate on the configured server with the remote account permissions.')),
        install, network_services=lambda _parameters, _workspace: ('remote-env',), implementation_id='remote-env-v1', default_resource=(__package__, 'defaults.yaml'), feature_path=(ENVIRONMENT,), optimization_coverage=OptimizationCoverage('protected', 'Remote execution binding and verified credentials are protected infrastructure.'), provides=frozenset({'execution-env'}),
        implementation_path='fruitfly_agent/lab/environment/methods/remote/environment.py',
        documentation_path='fruitfly_agent/lab/environment/methods/remote/README.md',
        input_parameters=('host', 'port', 'cwd', 'username_env', 'password_env', 'known_hosts'),
        validate_parameters=validate,
        execution_description=describe_execution,
        setup=MechanismSetup(
            fields=('host', 'port', 'cwd', 'known_hosts'),
            required_fields=('host', 'cwd', 'known_hosts'),
            credentials=(
                SetupCredential('username_env', 'Account', 'Enter the SSH login account. Hidden input is excluded from history.'),
                SetupCredential('password_env', 'Password', 'Enter the SSH login password. Hidden input is excluded from history.'),
            ),
            guidance='The server needs SFTP, python3, /bin/bash and an existing working directory. '
                'Verify its host-key fingerprint through a trusted source using your SSH client first; '
                'unknown or changed host keys are rejected. Setup makes no network requests.',
        ),
    )


def validate(parameters):
    # Reject literal credential fields without reflecting their values in errors.
    if any(key in parameters for key in ('username', 'password', 'account', 'api_key')):
        raise ValueError('SSH credentials belong in the secret environment; use username_env and password_env')
    known = SshConfig.__dataclass_fields__
    SshConfig(**{key: value for key, value in parameters.items() if key in known})


def describe_execution(parameters, workspace):
    """Describe selected execution offline, without resolving credentials."""
    config = SshConfig(**parameters)
    host = '[' + config.host + ']' if ':' in config.host else config.host
    return ExecutionEnvironmentDescription('Remote SSH', config.cwd, host + ':' + str(config.port))


def install(state, context, parameters):
    config = SshConfig(**parameters)
    secrets = context.secret_resolver
    username = secrets(config.username_env) if secrets is not None else None
    password = secrets(config.password_env) if secrets is not None else None
    if not username or not password:
        raise ValueError('SSH account or password is missing from the host secret environment. Open Configure → Environment → Remote environment → Set up… '
                         'or set the configured secret variables in .fruitfly/secrets.env')
    # Resolve only the local host-key path here; remote paths never use resolve().
    known_hosts = Path(config.known_hosts).expanduser()
    if not known_hosts.is_absolute():
        known_hosts = context.workspace / known_hosts
    backend = context.own(SshEnv(replace(config, known_hosts=str(known_hosts)), username=username, password=password,
        socket_factory=context.network_socket_factory("remote-env")))
    prompt = ('Execution environment: remote SSH server ' + config.host + ':' + str(config.port) +
              '. File and Bash tools use remote directory ' + config.cwd +
              '. Sessions and frozen readable resources remain on the client. Project content is captured from the selected remote workspace.')
    state = replace(state, config=replace(state.config, env=backend,
        system_prompt=(state.config.system_prompt + '\n\n' + prompt).strip()))
    return state.with_component(EXECUTION_ENVIRONMENT_COMPONENT,
        describe_execution(parameters, context.workspace)
    ).with_component(EXECUTION_ENVIRONMENT_CHECK, backend.check_connection).with_component(
        EXECUTION_ENVIRONMENT_RESPONSE, backend.latest_response
    ).with_component(
        EXECUTION_WORKSPACE_RESOLVER, backend.resolve_workspace
    ).with_component('remote-environment', backend).with_component(EXPERIMENT_BLOCKERS_COMPONENT,
        (*state.components.get(EXPERIMENT_BLOCKERS_COMPONENT, ()),
         'Remote SSH workspace has no isolated frozen task snapshot'))
