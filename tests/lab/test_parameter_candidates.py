"""Owner parameter grants project into independently assembled candidate runtimes."""
from tests.support.configuration import component_parameters, with_component_parameters, with_component_text, parameter_payload
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.core.errors import Result
from fruitfly_agent.core.env import ExecResult
from fruitfly_agent.core.tool_runtime import ToolCallContext
from fruitfly_agent.lab.catalog import builtin_catalog, assemble_lab, AssemblyContext, load_system_config
from fruitfly_agent.lab.catalog.configuration import materialize_system
from fruitfly_agent.lab.catalog.adapters.parameters import ParameterTarget
from fruitfly_agent.lab.improvement.editor.instructions import EditorInstructionTarget
from fruitfly_agent.lab.improvement.system_configuration import restore_editor, editor_edit_options
from fruitfly_agent.runtime_spec import HarnessProfile, MechanismSelection
from fruitfly_agent.runtime_spec.execution import apply_profile_binding


class ParameterCandidateTests(unittest.IsolatedAsyncioTestCase):
    def test_yaml_candidate_unifies_text_and_number_and_protects_role_and_model_bindings(self):
        import yaml
        from fruitfly_agent.lab.improvement.components import TextComponentAdapter
        from fruitfly_agent.improvement.contracts.components import ComponentFile
        definition = builtin_catalog().get('working-memory-reduction')
        target = ParameterTarget(definition, {}, {'memory_tokens', 'update_instructions'})
        adapter = TextComponentAdapter(target, 'mechanism-parameters')
        original = adapter.snapshot()
        self.assertEqual(original.files[0].path, 'parameters.yaml')
        values = component_parameters(original)
        self.assertNotIn('memory_model_profile', values['settings'])
        values['settings']['memory_tokens'] = 3072
        values['instructions']['update'] = 'Keep verified evidence and pending work.'
        changed = with_component_parameters(original, values)
        adapter.validate_change(changed, {'editable_fields': [
            'parameters.settings.memory_tokens', 'parameters.instructions.update']})
        exported = json.loads(adapter.export(changed).text)
        self.assertEqual(exported['memory_tokens'], 3072)
        self.assertEqual(exported['update_instructions'], values['instructions']['update'])
        payload = yaml.safe_load(changed.files[0].text)
        payload['role'] = 'S'
        tampered = replace(changed, files=(ComponentFile('parameters.yaml', yaml.safe_dump(payload)),))
        with self.assertRaisesRegex(ValueError, 'role'):
            adapter.validate(tampered)
        values['settings']['memory_model_profile'] = 'another-model'
        with self.assertRaisesRegex(ValueError, 'model roles'):
            adapter.validate(with_component_parameters(original, values))
        with self.assertRaisesRegex(ValueError, 'formatting'):
            adapter.validate(replace(original, files=(ComponentFile('parameters.yaml', original.files[0].text + '\n'),)))

    def test_owned_parameter_descriptions_include_semantics_defaults_bounds_and_grants(self):
        from fruitfly_agent.lab.improvement.components import ComponentRegistry, TextComponentAdapter
        from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
        definition = builtin_catalog().get('working-memory-reduction')
        target = ParameterTarget(definition, {}, {'memory_tokens', 'update_instructions'})
        registry = ComponentRegistry((TextComponentAdapter(target, 'mechanism-parameters'),))
        registry.configure({'working-memory-reduction': {'editable_fields': ['parameters.settings.memory_tokens'],
            'bounds': {'parameters.settings.memory_tokens': {'minimum': 512, 'maximum': 4096}}}})
        data = registry.descriptions(('working-memory-reduction',))
        fields = {f['path']: f for f in data['working-memory-reduction']['fields']}
        memory = fields['parameters.settings.memory_tokens']
        self.assertEqual((memory['kind'], memory['unit'], memory['current'], memory['default']), ('integer', 'tokens', 2048, 2048))
        self.assertEqual((memory['minimum'], memory['maximum']), (1, 32000))
        self.assertIn('capacity', memory['description'])
        self.assertEqual(['parameters.settings.memory_tokens'], data['working-memory-reduction']['grant']['editable_fields'])
        self.assertIn('parameters.instructions.update', fields)
        from fruitfly_agent.improvement.contracts.components import ComponentFile, HarnessSnapshot
        document = registry.snapshot().component('working-memory-reduction')
        values = component_parameters(document); values['settings']['memory_tokens'] = 3072
        candidate = HarnessSnapshot((with_component_parameters(document, values),))
        actual = registry.descriptions(('working-memory-reduction',), snapshot=candidate)
        updated = next(f for f in actual['working-memory-reduction']['fields'] if f['path'] == 'parameters.settings.memory_tokens')
        self.assertEqual((updated['current'], updated['default']), (3072, 2048))
        identity = content_hash(canonical_json(data))
        data['working-memory-reduction']['fields'][0]['description'] += ' changed'
        self.assertNotEqual(identity, content_hash(canonical_json(data)))
        self.assertEqual(target.values['memory_tokens'], 2048)

    async def test_information_candidate_changes_the_number_of_hits_sent_to_the_provider(self):
        from fruitfly_agent.core.loop import run_agent_loop
        from fruitfly_agent.core.data_model import UserMessage
        from fruitfly_agent.lab.context_manager.augmentation.information import InformationArtifact, InformationRef, create_static_lexical_space
        from tests.support.faux_provider import FauxProvider
        catalog = builtin_catalog()
        counts = []
        with tempfile.TemporaryDirectory() as directory:
            baseline = HarnessProfile('default', mechanisms=(MechanismSelection('information-context'),))
            target = ParameterTarget(catalog.get('information-context'), {}, {'top_k'})
            values = json.loads(target.snapshot().text); values['settings']['top_k'] = 1
            candidate = apply_profile_binding(baseline, 'configuration', 'component.information-context', target.export_text(json.dumps(values)))
            for index, profile in enumerate((baseline, candidate)):
                path = materialize_system(profile, Path(directory) / str(index) / 'config.yaml', catalog=catalog)
                provider = FauxProvider(); provider.respond_text('done')
                runtime = assemble_lab(AgentLoopConfig(provider=provider), catalog=catalog,
                    selections=load_system_config(path).select().mechanisms,
                    context=AssemblyContext(Path(directory), None, '', lambda *args: None))
                runtime.components['information'].register(create_static_lexical_space('probe', tuple(
                    InformationArtifact(InformationRef('probe', str(i)), 'Python evidence ' + str(i)) for i in range(3))))
                result = await run_agent_loop(runtime.config, [UserMessage('Python evidence')], context_pipeline=runtime.context_pipeline)
                self.assertFalse(result.is_error)
                counts.append(provider.calls[0]['system_prompt'].count('[probe:'))
            self.assertEqual(counts, [3, 1])
            self.assertEqual(baseline.mechanisms[0].parameters, {})

    async def test_skill_catalog_size_candidate_changes_the_projected_catalog(self):
        from fruitfly_agent.core.context import ContextFrame
        catalog = builtin_catalog()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            skill = root / '.skills/example/SKILL.md'; skill.parent.mkdir(parents=True)
            skill.write_text('---\nname: example\ndescription: ' + 'evidence ' * 100 + '\n---\nDo the task.\n')
            baseline = HarnessProfile('default', mechanisms=(
                MechanismSelection('local-env'),
                MechanismSelection('read-tool'),
                MechanismSelection('skills', parameters={'enable_project': True}),
            ))
            target = ParameterTarget(catalog.get('skills'), {'enable_project': True}, {'max_chars'})
            values = json.loads(target.snapshot().text); values['settings']['max_chars'] = 256
            candidate = apply_profile_binding(baseline, 'configuration', 'component.skills', target.export_text(json.dumps(values)))
            omitted = []
            for index, profile in enumerate((baseline, candidate)):
                path = materialize_system(profile, root / str(index) / 'config.yaml', catalog=catalog)
                runtime = assemble_lab(AgentLoopConfig(provider=lambda *args: None), catalog=catalog,
                    selections=load_system_config(path).select().mechanisms,
                    context=AssemblyContext(root, None, '', lambda *args: None))
                transform = next(stage.mechanism for stage in runtime.context_pipeline.stages if stage.stage_id == 'skills')
                index_uri = transform.directory
                index = runtime.config.readable_resources.read(index_uri).decode()
                self.assertIn('<name>example</name>', index)
                self.assertNotIn('Do the task.', index)
                result = transform.transform(ContextFrame('base', (), (), 'fake', 32))
                omitted.append(result.metadata['catalog_omitted'])
            self.assertEqual(omitted, [False, True])

    async def test_bash_candidate_materializes_and_changes_actual_execution_timeout(self):
        catalog = builtin_catalog()
        definition = catalog.get('bash-tool')
        target = ParameterTarget(definition, {}, {'default_timeout_seconds'})
        options = {'editable_fields': ['parameters.settings.default_timeout_seconds'],
            'bounds': {'parameters.settings.default_timeout_seconds': {'minimum': 1, 'maximum': 1200}}}
        target.validate_options(options)
        values = json.loads(target.snapshot().text)
        values['settings']['default_timeout_seconds'] = 7
        text = json.dumps(values)
        target.validate_change(text, options)
        baseline = HarnessProfile('default', mechanisms=(MechanismSelection('local-env'), MechanismSelection('bash-tool')))
        candidate = apply_profile_binding(baseline, 'configuration', 'component.bash-tool', target.export_text(text))
        with tempfile.TemporaryDirectory() as directory:
            destination = materialize_system(candidate, Path(directory) / 'candidate/config.yaml', catalog=catalog)
            restored = load_system_config(destination).select()
            resources = []
            result = assemble_lab(AgentLoopConfig(provider=lambda *a, **k: None), catalog=catalog,
                selections=restored.mechanisms,
                context=AssemblyContext(Path(directory), None, '', lambda *args: None, resource_sink=resources))
            try:
                execute = AsyncMock(return_value=Result.success(ExecResult('done', '', 0)))
                result.config.env.exec = execute
                tool = next(tool for tool in result.config.tools if tool.name == 'bash')
                await tool.execute(ToolCallContext('call', 'bash', {'command': 'fixture'}, env=result.config.env))
                self.assertEqual(execute.call_args.args[1].timeout_seconds, 7)
                self.assertEqual(baseline.mechanisms[-1].parameters, {})
            finally:
                for resource in reversed(resources):
                    if hasattr(resource, 'aclose'): await resource.aclose()

    def test_parameter_grants_reject_secrets_unknown_fields_and_out_of_bounds(self):
        definition = builtin_catalog().get('web-search-tool')
        target = ParameterTarget(definition, {}, {'timeout_seconds'})
        with self.assertRaises(ValueError): target.validate_options({'editable_fields': ['api_key']})
        values = json.loads(target.snapshot().text)
        values['settings']['timeout_seconds'] = 10
        with self.assertRaises(ValueError):
            target.validate_change(json.dumps(values), {'editable_fields': ['parameters.settings.timeout_seconds'],
                'bounds': {'parameters.settings.timeout_seconds': {'maximum': 5}}})
        with self.assertRaises(ValueError): target.parse('{"timeout_seconds":1,"timeout_seconds":2}')

    def test_editor_instruction_grants_and_exact_restoration(self):
        target=EditorInstructionTarget()
        options=editor_edit_options(['parameters.instructions.propose'],{})
        target.validate_options(options)
        value=json.loads(target.snapshot().text);value['instructions']['propose']='Inspect source evidence and test a behavioral change.'
        text=json.dumps(value,indent=2);target.validate_change(text,options)
        restored=restore_editor({'model_role':'editor'},text)
        self.assertEqual(restored['instructions']['propose'],value['instructions']['propose'])
        self.assertEqual(EditorInstructionTarget.parse_document(text).propose,value['instructions']['propose'])
        with self.assertRaises(ValueError):target.validate_change(text,{'editable_fields':['parameters.instructions.reflect']})
        with self.assertRaises(ValueError):editor_edit_options(['parameters.max_tool_calls'],{})

    async def test_context_prompt_candidates_materialize_and_change_real_auxiliary_requests(self):
        from fruitfly_agent.core.data_model import ContextItem, ContextSnapshot, UserMessage, AssistantMessage, ToolCallBlock, ToolResultMessage, TextBlock
        from fruitfly_agent.lab.catalog import ProviderBinding
        from tests.support.faux_provider import FauxProvider
        for name, field in (('working-memory-reduction', 'update_instructions'),):
            with self.subTest(method=name), tempfile.TemporaryDirectory() as directory:
                catalog = builtin_catalog(); definition = catalog.get(name)
                target = ParameterTarget(definition, {'memory_model_profile': 'fake'}, {field})
                grant = {'editable_fields': ['parameters.instructions.update']}
                target.validate_options(grant)
                values = json.loads(target.snapshot().text)
                values['instructions']['update'] = 'EXACT candidate prompt\nKeep verified constraints and pending tests.'
                text = json.dumps(values)
                target.validate_change(text, grant)
                baseline = HarnessProfile('default', mechanisms=(MechanismSelection(name, parameters={'memory_model_profile': 'fake'}),))
                candidate = apply_profile_binding(baseline, 'configuration', 'component.' + name, target.export_text(text))
                path = materialize_system(candidate, Path(directory) / 'candidate/config.yaml', catalog=catalog)
                restored = load_system_config(path).select()
                provider = FauxProvider(); provider.respond_text('completed inspection; next run verifier')
                runtime = assemble_lab(AgentLoopConfig(provider=FauxProvider()), catalog=catalog,
                    selections=restored.mechanisms, context=AssemblyContext(Path(directory), None, 'fake',
                        lambda *args: ProviderBinding(provider, 'fake', 'fake', 16000, 64)))
                messages = (UserMessage('Complete the task'), AssistantMessage([ToolCallBlock('c', 'read', {})]),
                    ToolResultMessage('c', [TextBlock('full evidence ' + 'x' * 12000)]), UserMessage('Keep the correction'))
                snapshot = ContextSnapshot(tuple(ContextItem(str(i), m) for i, m in enumerate(messages)), messages,
                    '', (), 2048, 'fake', 32, 'budget')
                decision = await runtime.context_pipeline.check_budget(snapshot)
                self.assertIsNotNone(decision)
                self.assertIn(values['instructions']['update'], provider.calls[0]['messages'][0].content)
                installed = runtime.components['text-target:' + name].snapshot()
                self.assertNotEqual(target.snapshot().content_hash, installed.content_hash)
                self.assertEqual(values['instructions']['update'], json.loads(installed.text)['instructions']['update'])
                self.assertEqual({'memory_model_profile': 'fake'}, baseline.mechanisms[-1].parameters)

    async def test_measurement_is_shared_without_a_selectable_or_editable_component(self):
        from fruitfly_agent.lab.context_manager.measurement.budget import MeasurementService
        from tests.support.faux_provider import FauxProvider
        catalog = builtin_catalog()
        with self.assertRaises(ValueError): catalog.get('context-measurement')
        runtime = assemble_lab(AgentLoopConfig(FauxProvider()), catalog=catalog, selections=(),
            context=AssemblyContext(Path.cwd(), None, '', lambda *a: None))
        self.assertIsInstance(runtime.config.context_meter, MeasurementService)
        self.assertNotIn('text-target:context-measurement', runtime.components)

    def test_history_has_no_independent_optimization_registration(self):
        catalog = builtin_catalog()
        with self.assertRaises(ValueError):
            catalog.get('context-history')
        method = catalog.get('working-memory-reduction')
        self.assertNotIn('context-history', method.descriptor.requires)
        self.assertIn('readback_instructions', method.parameter_paths)

    async def test_media_limit_candidate_changes_isolated_extraction_and_preserves_source(self):
        import httpx
        import hashlib
        from unittest.mock import patch
        from fruitfly_agent.lab.tools.web.client import WebClient
        from tests.support.faux_provider import FauxProvider
        catalog = builtin_catalog()
        parameters = {}
        target = ParameterTarget(catalog.get('web-fetch-tool'), parameters, {'max_media_items'})
        payload = json.loads(target.snapshot().text)
        payload['settings']['max_media_items'] = 1
        text = json.dumps(payload)
        target.validate_change(text, {'editable_fields': ['parameters.settings.max_media_items']})
        with self.assertRaises(ValueError):
            catalog.get('web-fetch-tool').configuration_edit(['parameters.settings.media_backend'], {})
        baseline = HarnessProfile('default', mechanisms=(MechanismSelection('web-fetch-tool', parameters=parameters),))
        candidate = apply_profile_binding(baseline, 'configuration', 'component.web-fetch-tool', target.export_text(text))
        counts, identities = [], []
        async def public(url):
            pass
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, profile in enumerate((baseline, candidate)):
                path = materialize_system(profile, root / str(index) / 'config.yaml', catalog=catalog)
                original = path.read_bytes()
                resources, stored = [], {}
                def put(data, mime, origin):
                    identity = 'sha256:' + hashlib.sha256(data).hexdigest()
                    stored[identity] = data
                    return identity
                def client(config, *, network_options):
                    return WebClient(config, check_url=public, transport=httpx.MockTransport(lambda request:
                        httpx.Response(200, headers={'Content-Type': 'text/html'}, text='<img src="/a.png"><img src="/b.png">')))
                with patch('fruitfly_agent.lab.tools.web.registration.WebClient', side_effect=client):
                    result = assemble_lab(AgentLoopConfig(FauxProvider()), catalog=catalog,
                        selections=load_system_config(path).select().mechanisms,
                        context=AssemblyContext(root, None, '', lambda *a: None, resource_sink=resources,
                                                media_reader=stored.__getitem__, media_writer=put))
                try:
                    tool = next(t for t in result.config.tools if t.name == 'web_fetch')
                    outcome = await tool.execute(ToolCallContext('extract', 'web_fetch',
                        {'action': 'extract_media', 'url': 'https://example.com'}, env=None))
                    counts.append(outcome.details['returned_count'])
                    identities.append(result.components['text-target:web-fetch-tool'].snapshot().content_hash)
                    self.assertEqual(original, path.read_bytes())
                finally:
                    for resource in reversed(resources):
                        if hasattr(resource, 'close'):
                            value = resource.close()
                            if hasattr(value, '__await__'):
                                await value
        self.assertEqual([2, 1], counts)
        self.assertNotEqual(*identities)
        self.assertEqual({}, parameters)

    async def test_read_candidate_changes_observed_frames_in_isolated_mounts(self):
        from contextlib import nullcontext
        from fruitfly_agent.core.data_model import MediaCapabilities
        from enum import IntFlag
        from types import SimpleNamespace
        from unittest.mock import patch
        from fruitfly_agent.lab.environment import LocalEnv
        from tests.support.faux_provider import FauxProvider

        class Disposition(IntFlag):
            attached_pic = 1

        track = SimpleNamespace(codec_context=SimpleNamespace(width=10, height=10), disposition=Disposition(0))
        container = SimpleNamespace(streams=SimpleNamespace(video=[track], audio=[]),
            start_time=0, decode=lambda stream: (SimpleNamespace(time=i/6, width=10, height=10)
                                                 for i in range(6)))
        catalog = builtin_catalog()
        owner = catalog.get("read-tool")
        target = ParameterTarget(owner, {}, {"default_preview_frames"})
        payload = json.loads(target.snapshot().text)
        payload["settings"]["default_preview_frames"] = 3
        text = json.dumps(payload)
        target.validate_change(text, {"editable_fields": ["parameters.settings.default_preview_frames"]})
        with self.assertRaises(ValueError):
            owner.configuration_edit(["parameters.settings.resource_max_bytes"], {})
        base = HarnessProfile("default", mechanisms=(MechanismSelection("local-env"), MechanismSelection("read-tool")))
        candidate = apply_profile_binding(base, "configuration", "component.read-tool", target.export_text(text))
        counts, identities = [], []
        with tempfile.TemporaryDirectory() as directory:
            for index, profile in enumerate((base, candidate)):
                root = Path(directory) / str(index)
                path = materialize_system(profile, root / "config.yaml", catalog=catalog)
                original = path.read_bytes()
                (root / "clip").write_bytes(bytes(4) + b"ftypisom" + bytes(32))
                result = assemble_lab(AgentLoopConfig(FauxProvider()), catalog=catalog,
                    selections=load_system_config(path).select().mechanisms,
                    context=AssemblyContext(root, None, "", lambda *a: None, media_capabilities=MediaCapabilities()))
                tool = next(t for t in result.config.tools if t.name == "read")
                with patch("fruitfly_agent.lab.tools.media.previews._open_container",
                           return_value=nullcontext(container)):
                    observed = await tool.execute(ToolCallContext("select", "read",
                        {"path": "clip", "start": 0, "end": 1}, LocalEnv(str(root))))
                counts.append(sum("observed frame" in block.text for block in observed.content))
                identities.append(result.components["text-target:read-tool"].snapshot().content_hash)
                self.assertEqual(path.read_bytes(), original)
                result.components["readable-resources"].close()
        self.assertEqual(counts, [6, 3])
        self.assertNotEqual(*identities)
