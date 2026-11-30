"""Host policy construction and minimal child-process environments."""
from pathlib import Path
from fruitfly_agent.lab.catalog import PermissionPolicy


def execution_environment(environment):
    return PermissionPolicy.prepare_environment(environment)


def default_permission_policy(workspace, config_path, *, user_root=None, secret_path=None, private_root=None):
    from fruitfly_agent.providers.auth.stores import auth_directory
    root = Path(workspace).resolve()
    personal = Path(user_root) if user_root is not None else root / '.fruitfly'
    sensitive = (root / '.env', root / '.fruitfly' / 'secrets.env', auth_directory(), personal)
    sensitive += tuple(path for path in (secret_path, private_root) if path is not None)
    return PermissionPolicy(root, sensitive_paths=sensitive)
