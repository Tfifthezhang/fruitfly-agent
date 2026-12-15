"""Request-local projection of work, independent of transcript reduction."""
import json
from dataclasses import replace
from .rendering import render
from fruitfly_agent.core.context import ContextStage
from fruitfly_agent.core.data_model import CustomMessage


class Focus:
    def __init__(self, snapshot, settings):
        self.snapshot, self.settings = snapshot, settings

    def transform(self, frame):
        messages = tuple(m for m in frame.messages if not (
            isinstance(m, CustomMessage) and m.kind == 'task-context'))
        view = self.snapshot(self.settings['max_recent_evidence'])
        if view is None:
            return replace(frame, messages=messages)
        message = CustomMessage('task-context', render(view, self.settings))
        if view.get('review') and 'review' not in json.loads(message.text):
            return replace(frame, messages=messages)
        messages = tuple(m for m in messages if not (
            isinstance(m, CustomMessage) and m.kind == 'task-review' and view.get('review')))
        return replace(frame, messages=(*messages, message))


def install(state, context, parameters):
    snapshot = state.components.get('task-focus', lambda limit: None)
    focus = Focus(snapshot, parameters)
    return state.with_context_stage(ContextStage('task-context', 'augmentation', focus, order=49))
