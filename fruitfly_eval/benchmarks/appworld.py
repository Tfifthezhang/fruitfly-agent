"""Separate task populations sharing the official application runtime."""
from .interaction import InteractionAdapter
from ..appworld import configuration, metrics, sandbox


class AppWorldBenchmarkAdapter(InteractionAdapter):
    owner = 'appworld'
    config = configuration
    metrics = metrics
    isolation = 'private_appworld_container'

    def external_identity(self, host):
        return sandbox.inspect_image(host.settings['sandbox'])

    def worker_environment(self, host, home, package, run, credentials=None):
        env = super().worker_environment(host, home, package, run, credentials)
        if run:
            env.update(sandbox.docker_env())
        return env

    def cleanup(self, host, trial):
        sandbox.cleanup(trial)


def appworld_adapters():
    return tuple(AppWorldBenchmarkAdapter(split, 'AppWorld ' + split)
                 for split in ('train', 'dev', 'test_normal', 'test_challenge'))
