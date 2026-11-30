"""Extension inspection and idle reload through public Application operations."""
from fruitfly_agent.interactive.contracts.commands import CommandResult


def bind_extension_commands(registry, application, factory):
    if factory.extensions is not None:
        factory.extensions.bind_commands(registry)

    def describe(command):
        extensions = application.runtime_factory.extensions
        rows = extensions.identities if extensions is not None else ()
        return CommandResult(text='\n'.join(
            row['source'] + ' · ' + row['implementation'] for row in rows))

    async def reload(command):
        if application.state.value != 'idle':
            raise RuntimeError('finish active work before reloading extensions')
        replacement = application.runtime_factory.replacement_extensions()
        commit = registry.prepare_group('extensions', replacement.extensions.command_entries())
        await application.replace_factory(replacement)
        commit()
        return CommandResult(text='Extensions reloaded; conversation retained.')

    registry.register('extensions', describe, summary='Inspect loaded Python extensions')
    registry.register('reload', reload, summary='Reload extensions while idle')
