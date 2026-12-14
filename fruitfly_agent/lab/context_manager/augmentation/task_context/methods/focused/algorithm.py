"""Request-local projection of work, independent of transcript reduction."""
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
        messages = tuple(m for m in messages if not (
            isinstance(m, CustomMessage) and m.kind == 'task-review'))
        message = CustomMessage('task-context', render(view, self.settings))
        return replace(frame, messages=(*messages, message))


def install(state, context, parameters):
    focus = Focus(state.components['task-focus'], parameters)
    return state.with_context_stage(ContextStage('task-context', 'augmentation', focus, order=49))
