"""Route only agent-visible messages. The simulator owns user tools."""
def declarations(environment):
    return [dict(name=fn['name'], description=fn['description'], parameters=fn['parameters'])
            for fn in (tool.openai_schema['function'] for tool in environment.get_tools())]


def tool_results(message):
    batch = getattr(message, 'tool_messages', None) or [message]
    if any(m.role != 'tool' or m.requestor != 'assistant' for m in batch):
        raise ValueError('expected assistant tool results')
    return [dict(id=m.id, content=m.content, is_error=m.error, terminate=False) for m in batch]


def outgoing(row):
    from tau2.data_model.message import AssistantMessage, ToolCall
    if row['type'] == 'assistant_message':
        return AssistantMessage(role='assistant', content=row['content'])
    return AssistantMessage(role='assistant', tool_calls=[
        ToolCall(**c, requestor='assistant') for c in row['calls']])


def history(messages):
    from fruitfly_agent.core.data_model.messages import (
        UserMessage, AssistantMessage, ToolResultMessage, ToolCallBlock, TextBlock)
    rows = []
    for m in messages:
        if getattr(m, 'role', None) == 'assistant':
            blocks = [TextBlock(m.content)] if m.content else []
            blocks.extend(ToolCallBlock(c.id, c.name, c.arguments) for c in m.tool_calls or ())
            rows.append(AssistantMessage(content=blocks, stop_reason='toolUse' if m.tool_calls else 'stop'))
        elif getattr(m, 'role', None) == 'user':
            rows.append(UserMessage(m.content))
        else:
            rows.extend(ToolResultMessage(r['id'], [TextBlock(r['content'])], is_error=r['is_error'])
                        for r in tool_results(m))
    return [m.to_dict() for m in rows]
