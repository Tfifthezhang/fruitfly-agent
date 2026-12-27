"""One immutable text domain per benchmark ID."""
from .interaction import InteractionAdapter
from ..tau2 import configuration, metrics


class Tau2BenchmarkAdapter(InteractionAdapter):
    owner = 'tau2'
    config = configuration
    metrics = metrics
    simulator = True
    isolation = 'private_simulation_process'

    def secrets(self, host):
        return tuple(host.settings['simulation']['secret_env'])


def tau2_adapters():
    return tuple(Tau2BenchmarkAdapter(domain, 'τ²-bench ' + domain)
                 for domain in ('airline', 'retail', 'telecom'))
