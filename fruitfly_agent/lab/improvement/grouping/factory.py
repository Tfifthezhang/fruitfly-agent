"""Grouping profiler and stage execution factory; keeps hosts free of method branches."""
from __future__ import annotations

import json
from typing import Any, Callable

from fruitfly_agent.improvement.contracts.activities import ActivityResult
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash

from .eligibility import attach_group_context
from .features import frozen_features
from .publication import compose
from .registration import normalize


def create_profiler(config, artifacts, *, instruction: str, settings: dict[str, Any], identity: Any, sessions=None):
    """Instantiate the registered profiler for the active grouping method."""
    method = settings.get('method')
    if method == 'causal_contrastive':
        from .methods.causal_contrastive import CausalContrastiveProfiler
        return CausalContrastiveProfiler(
            config, artifacts, instruction=instruction, settings=settings, identity=identity, sessions=sessions,
        )
    if method == 'coding_causal_contrastive':
        from .methods.coding_causal_contrastive import StageContrastiveProfiler
        return StageContrastiveProfiler(
            config, artifacts, instruction=instruction, settings=settings, identity=identity, sessions=sessions,
        )
    raise ValueError('only contrastive grouping methods support model profiling')


async def execute_group_stage(ports, spec, inputs) -> ActivityResult:
    """Execute one of the registered grouping methods over a frozen research pool."""
    if len(inputs.batches) != 1:
        raise ValueError('group requires exactly one pool batch')
    source, = inputs.batches
    pool = ports.read_batch(source)
    parameters = normalize({
        'settings': spec.parameters.get('grouping', {}),
        **({'instructions': spec.parameters['profile_instructions']} if 'profile_instructions' in spec.parameters else {}),
    })
    settings = parameters['settings']
    context = [ports.read(r) for r in inputs.context]
    outputs = []
    stage_doc = None
    producer: dict[str, Any] = {}

    offline_profiles: Callable[..., dict[str, Any]]
    validate_profiles: Callable[..., dict[str, Any]]
    if settings['method'] in {'causal_contrastive', 'coding_causal_contrastive'}:
        if settings['method'] == 'causal_contrastive':
            from .methods.causal_contrastive import (
                CHECKPOINT_KIND, PROFILE_KIND,
                offline_causal_profiles as causal_offline,
                validate_causal_profiles as causal_validate,
            )
            offline_profiles = causal_offline
            validate_profiles = causal_validate
        else:
            from .methods.coding_causal_contrastive import (
                CHECKPOINT_KIND, PROFILE_KIND,
                offline_stage_profiles as stage_offline,
                validate_stage_profiles as stage_validate,
            )
            offline_profiles = stage_offline
            validate_profiles = stage_validate
        stage_supplied = [value for value in context if isinstance(value, dict) and value.get('kind') == PROFILE_KIND]
        stage_checkpoints = [value for value in context if isinstance(value, dict) and value.get('kind') == CHECKPOINT_KIND]
        if len(stage_supplied) > 1 or len(stage_checkpoints) > 1 or (stage_supplied and stage_checkpoints):
            raise ValueError(f"{settings['method']} accepts one profile table or one checkpoint")
        if stage_supplied:
            stage_doc = validate_profiles(stage_supplied[0], pool)
        elif settings['profile_mode'] == 'model':
            if ports.group_profiler is None:
                raise ValueError('register the grouping analysis role for model profiling')
            async with ports.create_services() as services:
                stage_doc = await services.operation(ports.group_profiler.profile(
                    pool, services,
                    checkpoint=stage_checkpoints[0] if stage_checkpoints else None,
                    retry_pending=spec.parameters.get('retry_pending', False),
                ), stage='organizer')
            stage_doc = validate_profiles(stage_doc, pool)
        elif settings['profile_mode'] == 'supplied':
            raise ValueError(f"{settings['method']} supplied mode requires a {PROFILE_KIND} artifact")
        else:
            stage_doc = offline_profiles(pool, ports.read_bytes, settings)

        outputs.append(ports.put('stage-profiles.json', stage_doc))
        producer = stage_doc.get('producer', {})
        if producer.get('checkpoint') and ports.read_bytes is not None:
            outputs.append(ports.put('checkpoint.json', json.loads(ports.read_bytes(producer['checkpoint']))))

    table = frozen_features(pool, ports.read)
    feature_receipt = ports.put('features.json', {
        'source_pool': source.artifact_id,
        'implementation': 'group-features-v1',
        'tasks': table,
    })
    batch, decision = compose(
        pool, source.artifact_id, settings,
        spec.parameters.get('position', 0), spec.parameters.get('members'),
        features=table, read_bytes=ports.read_bytes, stage_profiles=stage_doc,
    )
    if 'group_plan' in decision:
        if ports.put_bytes is not None:
            batch = attach_group_context(batch, decision, ports.put_bytes)
        plan = decision.pop('group_plan')
        plan['source_pool'] = source.artifact_id
        plan['implementation_source'] = spec.parameters.get('implementation_source')
        plan['plan_id'] = content_hash(canonical_json({k: v for k, v in plan.items() if k != 'plan_id'}))
        reference = ports.put('group-plan.json', plan)
        outputs.append(reference)
        decision['group_plan'] = reference.artifact_id
    decision['features'] = feature_receipt.artifact_id
    decision['implementation_source'] = spec.parameters.get('implementation_source')
    if stage_doc is not None:
        decision['stage_profiles'] = next((r.artifact_id for r in outputs if r.path == 'stage-profiles.json'), None)
        decision['profiling_producer'] = producer
    selected = ports.put('batch.json', batch.to_dict())
    decision['batch'] = selected.artifact_id
    outputs.insert(0, selected)
    return ActivityResult((*outputs, ports.put('grouping.json', decision), feature_receipt),
                          content_status='accepted', detail='')
