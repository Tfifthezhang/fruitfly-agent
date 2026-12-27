"""Synchronous participant for the upstream half-duplex orchestrator."""
from .messages import declarations, outgoing, tool_results


class FruitFlyTau2Agent:
    def __init__(self, client, environment):
        self.client = client
        self.environment = environment

    def set_seed(self, seed):
        self.seed = seed

    def get_init_state(self, message_history=None):
        self.client.open(self.environment.get_policy(), declarations(self.environment))
        return list(message_history or ())

    @staticmethod
    def is_stop(message):
        # In dialogue mode the user or the official limits end the simulation.
        return False

    def generate_next_message(self, message, state):
        if state:
            from .messages import history
            row = self.client.resume(history([*state, message]))
        elif getattr(message, 'role', None) == 'user':
            row = self.client.user(message.content)
        else:
            row = self.client.results(tool_results(message))
        return outgoing(row), []
