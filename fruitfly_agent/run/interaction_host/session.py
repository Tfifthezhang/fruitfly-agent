"""Use the normal profile, Provider, Lab assembly and Core loop across user turns."""
from dataclasses import replace
import asyncio
import hashlib
import json
import os
import shutil
from pathlib import Path

from fruitfly_agent.core.data_model.messages import AssistantMessage, UserMessage, message_from_dict
from fruitfly_agent.core.loop import run_agent_loop
from fruitfly_agent.core.session.storage import Session
from fruitfly_agent.interactive.application.runtime import RuntimeHandle
from fruitfly_agent.lab.catalog import builtin_catalog, load_system_config
from fruitfly_agent.providers.registry import default_registry
from fruitfly_agent.run.configuration.bundle import validate_system_bundle
from fruitfly_agent.run.runtime.assembly import build_runtime
from fruitfly_agent.run.runtime.recovery import record_session_manifest
from fruitfly_agent.run.runtime.usage import ModelUsage, ObservedProviderRegistry
from fruitfly_agent.runtime_spec.interaction import send, receive
from .tools import BatchBridge


async def serve(stream, bundle: Path, directory: Path, registry=None):
    config = validate_system_bundle(bundle)
    if (bundle / 'resources').is_dir():
        shutil.copytree(bundle / 'resources', directory / 'workspace')
    workspace = directory / 'workspace'
    workspace.mkdir(exist_ok=True)
    catalog = builtin_catalog()
    profile = load_system_config(config, catalog=catalog).select(None)
    request = receive(stream, 'open')
    usage = ModelUsage(receipt=directory / 'model-usage.json')
    providers = ObservedProviderRegistry(registry or default_registry(), usage, route_builtin=registry is None)
    with Session(directory / 'session.jsonl') as session:
        owned = []
        try:
            runtime = build_runtime(profile, config_path=config, catalog=catalog, environment=dict(os.environ),
                                    session=session, cwd=workspace, provider_registry=providers, resource_sink=owned)
        except BaseException:
            await RuntimeHandle(session, {}, dict(enumerate(owned))).close()
            raise
        handle = RuntimeHandle(session, runtime.manifest.to_dict(), runtime.components)
        try:
            await handle.start()
            bridge = BatchBridge(stream)
            bound = bridge.bind(runtime.config, request['tools'], request['policy'])
            record_session_manifest(session, runtime)
            identity = {'manifest': runtime.manifest.to_dict(), 'external_tools': request['tools'],
                        'policy_sha256': hashlib.sha256(request['policy'].encode()).hexdigest(),
                        'dispatch': 'ordered-external-batches', 'capacity': bridge.capacity,
                        'local_tools': False}
            identity['identity'] = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
            (directory / 'runtime.json').write_text(json.dumps(identity))
            session.append('meta', {'kind': 'interaction', 'identity': identity['identity']})
            close_id = await converse(stream, session, replace(runtime, config=bound), bridge, request['request_id'])
        finally:
            await handle.close()
    send(stream, 'closed', close_id)


async def converse(stream, session, runtime, bridge, first):
    seen = {first}
    send(stream, 'ready', first)
    while True:
        row = receive(stream, 'user_message', 'history', 'cancel', 'close')
        key = row['request_id']
        if key in seen:
            raise ValueError('replayed input')
        seen.add(key)
        if row['type'] == 'history':
            if len(seen) != 2:
                raise ValueError('history already initialized')
            messages = [message_from_dict(item) for item in row['messages']]
            if any(m.role not in ('user', 'assistant', 'toolResult') for m in messages):
                raise ValueError('unsupported historical message')
        elif row['type'] == 'user_message':
            messages = [*session.messages(), UserMessage(row['content'])]
        else:
            return key
        bridge.reset()
        try:
            result = await (runtime.run_loop or run_agent_loop)(
                runtime.config, messages,
                context_pipeline=runtime.context_pipeline)
        except asyncio.CancelledError:
            if bridge.cancel_id:
                return bridge.cancel_id
            raise
        if result.is_error or bridge.failed or result.stop_reason == 'aborted':
            raise RuntimeError('native interaction failed')
        last = result.messages[-1]
        content = last.text if isinstance(last, AssistantMessage) else ''
        if not content and not getattr(last, 'terminate', False):
            raise RuntimeError('missing completed assistant response')
        send(stream, 'assistant_message', key, content=content)
