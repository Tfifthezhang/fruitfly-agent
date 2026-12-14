"""Shorten older plain text results with exact Session matches only."""
from dataclasses import replace
from fruitfly_agent.core.context import ContextStage
from fruitfly_agent.core.context.validation import can_rebase_context
from fruitfly_agent.core.data_model import TextBlock
from fruitfly_agent.lab.context_manager.resources import mount_history


class Selective:
    def __init__(self, history, settings, provider):
        self.provider = provider
        self.history, self.settings = history, settings

    def transform(self, frame):
        if self.history.session is None or not self.history.resource_prefix:
            return None
        entries = self.history.session.context_items()
        results = {e.message.tool_call_id: e for e in entries if e.message.role == 'toolResult'}
        messages = list(frame.messages)
        indices = [i for i, m in enumerate(messages) if m.role == 'toolResult']
        for i in indices[:-self.settings['keep_recent']]:
            m = messages[i]
            entry = results.get(m.tool_call_id)
            if (not entry or entry.message != m or m.is_error or len(m.content) != 1
                    or not isinstance(m.content[0], TextBlock)):
                continue
            text = m.content[0].text
            if len(text) >= self.settings['threshold_chars']:
                ref = self.history.resource_prefix + 'messages/' + entry.id
                preview = text[:self.settings['preview_chars']] + '\n' + 'Source: ' + entry.id + '\n' + self.settings['usage'] + ' ' + ref
                if len(preview) < len(text):
                    messages[i] = replace(m, content=[TextBlock(preview)])
        if messages == list(frame.messages) or not can_rebase_context(self.provider, frame.messages, messages):
            return None
        return replace(frame, messages=tuple(messages))


def install(state, context, parameters):
    history = mount_history(context, namespace='selective', artifact_subdir='selective')
    return state.with_context_stage(ContextStage('selective-externalization', 'externalization',
                                                Selective(history, parameters, state.config.provider), order=65))
