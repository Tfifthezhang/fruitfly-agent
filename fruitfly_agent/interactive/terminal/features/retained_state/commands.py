"""No model work or implementation dispatch in retained document commands."""
from fruitfly_agent.interactive.contracts.commands import CommandResult
from .views import markdown_memory_result, memory_result, render_state


def retained_handler(*, kind, describe, read, review, run=None):
    async def execute(command):
        args = command.arguments
        try:
            state = describe(kind) if kind == 'memory' else None
            if state and state.get('markdown_path'):
                if args:
                    return CommandResult(text='usage: /memory\n')
                return markdown_memory_result(state)
            if kind == 'skill' and len(args) == 2 and args[0] == 'prepare':
                return CommandResult(text=await review(args[1], 'prepare-skill') + '\n')
            if kind == 'memory' and (not args or (args[0] == 'details' and len(args) <= 2)):
                state = describe(kind)
                if len(args) == 2:
                    selected = state.get('completed_operations', {}).get(args[1])
                    if selected is None:
                        raise ValueError('completed memory operation is unavailable')
                    state = {**state, 'last_result': selected}
                return memory_result(state, detailed=bool(args))
            if not args:
                return CommandResult(text=render_state(describe(kind), kind=kind))
            if kind == 'memory' and len(args) in {1, 2} and args[0] == 'run' and run is not None:
                status = await run(kind, args[1] if len(args) == 2 else None)
                if status == 'completed':
                    state = describe(kind)
                    if state.get('last_result'):
                        return memory_result(state)
                return CommandResult(text='Memory maintenance ' + status + '.\n')
            if kind == 'memory' and len(args) in {2, 3} and args[0] == 'apply':
                action = 'apply:' + args[2] if len(args) == 3 else 'apply'
                return CommandResult(text=await review(args[1], action) + '\n')
            if kind == 'memory' and len(args) == 2 and args[0] == 'share':
                return CommandResult(text=await review(args[1], 'share-memory') + '\n')
            if kind == 'memory' and len(args) == 2 and args[0] == 'edit':
                return CommandResult(text=await review(args[1], 'edit') + '\n')
            if len(args) == 2 and args[0] == 'read':
                return CommandResult(text=read(kind, args[1]) + '\n')
            if len(args) == 2 and (args[0] in {'commit', 'reject'} or (kind == 'memory' and args[0] in {'retry', 'import', 'discard'})):
                status = await review(args[1], args[0])
                return CommandResult(text='Retained update ' + status + '.\n')
        except (ValueError, RuntimeError, StopIteration, OSError) as exc:
            return CommandResult(text='Retained state: ' + str(exc) + '\n')
        retry = '|run [OPERATION]|details [OPERATION]|edit ID|apply ID [HASH]|share ID|retry OPERATION|discard OPERATION|import WORKSPACE' if kind == 'memory' else ''
        return CommandResult(text='usage: /' + command.name + ' [' + retry.lstrip('|') + ('|' if retry else '') + 'read ID|commit UPDATE|reject UPDATE]\n')
    return execute


def skill_creator_handler(review):
    async def execute(command):
        instruction = (command.raw_arguments or ' '.join(command.arguments)).strip()
        if not instruction:
            return CommandResult(text='usage: /skill-creator <instruction or URL/path>\n')
        try:
            procedure = await review('skill-creator', 'invoke-skill')
        except (ValueError, RuntimeError, StopIteration, OSError) as exc:
            return CommandResult(text='Skill creator: ' + str(exc) + '\n')
        prompt = (
            'Follow the skill-creator procedure below to handle this explicit /skill-creator request.\n\n'
            '<skill name="skill-creator">\n'
            f'{procedure}\n'
            '</skill>\n\n'
            f'User request:\n{instruction}'
        )
        return CommandResult(submit_prompt=prompt)
    return execute
