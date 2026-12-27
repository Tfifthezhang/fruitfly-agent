"""Separate simulation measurements from the native executor receipts."""


def outcome(simulation, reward):
    messages = simulation.messages
    agent = [m for m in messages if m.role == 'assistant']
    user = [m for m in messages if m.role == 'user']

    def usage(key):
        values = [(m.usage or {}).get(key) for m in user]
        return sum(values) if values and all(type(v) is int for v in values) else None

    return {'task_id': str(simulation.task_id), 'reward': reward.reward,
            'termination': getattr(simulation.termination_reason, 'value', simulation.termination_reason),
            'measurements': {'agent_turns': len(agent), 'user_turns': len(user),
                'tool_calls': sum(len(m.tool_calls or []) for m in agent),
                'user_tool_calls': sum(len(m.tool_calls or []) for m in user),
                'simulator_cost_usd': simulation.user_cost,
                'simulator_input_tokens': usage('prompt_tokens'),
                'simulator_output_tokens': usage('completion_tokens')}}
