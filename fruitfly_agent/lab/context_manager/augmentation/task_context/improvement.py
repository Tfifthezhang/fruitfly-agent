"""Authorized policy fields. Store and execution rules remain protected."""
from fruitfly_agent.lab.catalog.adapters.parameters import editable_parameters


def register(definition):
    return editable_parameters(definition, ('usage', 'max_context_tokens', 'max_visible_items', 'max_recent_evidence'))
