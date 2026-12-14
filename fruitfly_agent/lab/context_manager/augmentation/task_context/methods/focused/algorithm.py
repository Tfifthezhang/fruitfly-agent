"""Request-local projection of work, independent of transcript reduction."""
from dataclasses import replace
import json
from fruitfly_agent.core.context import ContextStage
from fruitfly_agent.core.data_model import CustomMessage


class Focus:
    def __init__(self, snapshot, settings):
        self.snapshot, self.settings = snapshot, settings

    def transform(self, frame):
        messages = tuple(m for m in frame.messages if not (
            isinstance(m, CustomMessage) and m.kind == 'task-context'))
        view = self.snapshot()
        if view.get('status') in (None, 'completed', 'cancelled', 'partial'):
            return replace(frame, messages=messages)
        data = {k: view[k] for k in ('revision', 'status', 'pending_sources', 'unknown',
                                    'objective', 'constraints', 'requirements')}
        items = sorted(view['items'], key=lambda i: i['status'] in ('completed', 'cancelled', 'pending'))
        data['items'] = [dict(id=i['id'], status=i['status'], description=i['description'], note=i['note'])
                         for i in items[:self.settings['max_visible_items']]]
        data['evidence'] = [r['source'] for i in view['items'] for r in i['evidence']][-self.settings['max_recent_evidence']:]
        content = (self.settings['usage'] + '\n' + json.dumps(data, ensure_ascii=False)).encode()
        budget = self.settings['max_context_tokens']
        if len(content) > budget:
            content = content[:budget-32] + b'... [truncated; use get_plan]'
        message = CustomMessage('task-context', content.decode(errors='ignore'))
        return replace(frame, messages=(*messages, message))


def install(state, context, parameters):
    focus = Focus(state.components['task-progress'].snapshot, parameters)
    return state.with_context_stage(ContextStage('task-context', 'augmentation', focus, order=49))
