"""Publish selected records and retain the composition receipt separately."""
import json
from fruitfly_agent.improvement.contracts.activities import ActivityResult
from fruitfly_agent.improvement.contracts.research import ResearchBatch
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash

from .eligibility import attach_group_context, execution_identity
from .factory import contrastive_method, select_tasks
from .features import frozen_features
from .registration import normalize


def compose(pool, source, settings, position, members, *, features=None, read_bytes=None, stage_profiles=None):
    batch, decision, _ = _compose(pool, source, settings, position, members, features, read_bytes, stage_profiles)
    return batch, decision


def _compose(pool, source, settings, position, members, features, read_bytes, stage_profiles):
    resolved = None
    if type(position) is not int or position < 0:
        raise ValueError('group position must be a nonnegative integer')
    settings = normalize({'settings': settings})['settings']
    tasks = {task.task_id: task for task in pool.tasks}
    method = settings['method']
    research_decision = {}
    chosen = None
    policy = contrastive_method(method)
    if policy is not None:
        if members is not None:
            raise ValueError(f'{method} does not accept fixed members')
        if stage_profiles is None and settings['profile_mode'] == 'supplied':
            raise ValueError('supplied mode requires a frozen profile table')
        resolved = (policy.validate(stage_profiles, pool, read=read_bytes, settings=settings)
                    if stage_profiles is not None else policy.offline(pool, read_bytes, settings))
        records_by_id = {r.run_id: r for r in pool.records}
        partition = policy.plan(pool, resolved, read_bytes, settings)
        partition['source_pool'] = source
        partition['plan_id'] = content_hash(canonical_json({k: v for k, v in partition.items() if k != 'plan_id'}))
        if position >= len(partition['groups']):
            raise ValueError('group position is outside source pool plan')
        chosen = partition['groups'][position]
        selected: dict[str, list[str]] = {}
        selected_runs = [*chosen['run_ids'], *chosen.get('support_run_ids', ())]
        for run_id in selected_runs:
            record = records_by_id[run_id]
            selected.setdefault(record.task_id, []).append(run_id)
        research_decision = {
            **{key: value for key, value in chosen.items() if key not in {'run_ids', 'identity', 'quality'}},
            'primary_run_ids': chosen['run_ids'],
            'status': 'selected',
            'quality': chosen['quality'],
            'group_plan': partition,
            'background_similarity': chosen['quality']['background_similarity'],
            'profile_scope': policy.scope,
            'discrimination': chosen['quality']['discrimination'],
        }
    else:
        selected = select_tasks(tasks, members, position, settings, features)

    grants = selected
    runs_by_task: dict[str, list[str]] = {task: [] for task in grants}
    records = []
    for record in pool.records:
        granted_runs = grants.get(record.task_id)
        if record.task_id in grants and (granted_runs is None or record.run_id in granted_runs):
            runs_by_task[record.task_id].append(record.run_id)
            records.append(record)
    for task, granted in grants.items():
        if granted is not None and set(granted) != set(runs_by_task[task]):
            raise ValueError('fixed grouping run is outside its task grant')
    run_ids = {record.run_id for record in records}
    observations = tuple(item for item in pool.observations if isinstance(item, dict)
                         and isinstance(item.get('run_id'), str) and item['run_id'] in run_ids
                         and item.get('semantics', {}).get('scope', 'execution') == 'execution')
    batch = ResearchBatch(tuple(tasks[task] for task in selected), tuple(records), observations)
    harnesses = {record.harness_id for record in pool.records}
    parent = {'assurance': 'unknown'}
    if chosen is not None:
        identities = {execution_identity(tasks[r.task_id], r, read_bytes) for r in records}
        identity = chosen['identity']
        if identities != {identity} or chosen['quality']['identity_known'] != (identity is not None):
            raise ValueError('group identity differs from selected execution records')
        if identity is not None:
            parent = {'assurance': 'recorded', 'harness_id': identity[0], 'conditions_id': identity[1]}
    elif len(harnesses) == 1 and all(task.environment_id != 'retained-eval-evidence' for task in pool.tasks):
        parent = {'assurance': 'recorded', 'harness_id': next(iter(harnesses))}
    decision = {**research_decision, 'source_pool': source, 'settings': settings, 'position': position,
                'policy_id': content_hash(canonical_json(settings)),
                'members': [{'task_id': task, 'run_ids': runs_by_task[task]} for task in selected],
                'incomplete_group': not chosen['template_complete'] if chosen is not None else len(selected) != settings['batch_size'],
                'coverage': {'pool_tasks': len(tasks), 'chosen_tasks': len(selected),
                             'chosen_runs': len(records), 'tasks_without_runs': sum(not runs for runs in runs_by_task.values())},
                'parent': parent}
    return batch, decision, resolved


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
    producer = {}

    policy = contrastive_method(settings['method'])
    if policy is not None:
        stage_supplied = [value for value in context if isinstance(value, dict) and value.get('kind') == policy.profile_kind]
        stage_checkpoints = [value for value in context if isinstance(value, dict) and value.get('kind') == policy.checkpoint_kind]
        if len(stage_supplied) > 1 or len(stage_checkpoints) > 1 or (stage_supplied and stage_checkpoints):
            raise ValueError(f"{settings['method']} accepts one profile table or one checkpoint")
        if len(context) != len(stage_supplied) + len(stage_checkpoints):
            raise ValueError('unexpected grouping context for selected method')
        if stage_checkpoints and settings['profile_mode'] != 'model':
            raise ValueError('a grouping checkpoint requires model profiling')
        if stage_supplied:
            stage_doc = stage_supplied[0]
        elif settings['profile_mode'] == 'model':
            if ports.group_profiler is None:
                raise ValueError('register the grouping analysis role for model profiling')
            async with ports.create_services() as services:
                stage_doc = await services.operation(ports.group_profiler.profile(
                    pool, services,
                    checkpoint=stage_checkpoints[0] if stage_checkpoints else None,
                    retry_pending=spec.parameters.get('retry_pending', False),
                ), stage='organizer')
        elif settings['profile_mode'] == 'supplied':
            raise ValueError(f"{settings['method']} supplied mode requires a {policy.profile_kind} artifact")

    table = frozen_features(pool, ports.read)
    feature_receipt = ports.put('features.json', {
        'source_pool': source.artifact_id,
        'implementation': 'group-features-v1',
        'tasks': table,
    })
    batch, decision, stage_doc = _compose(
        pool, source.artifact_id, settings,
        spec.parameters.get('position', 0), spec.parameters.get('members'),
        features=table, read_bytes=ports.read_bytes, stage_profiles=stage_doc,
    )
    if stage_doc is not None:
        outputs.append(ports.put('stage-profiles.json', stage_doc))
        producer = stage_doc.get('producer', {})
        if not stage_supplied and producer.get('checkpoint') and ports.read_bytes is not None:
            outputs.append(ports.put('checkpoint.json', json.loads(ports.read_bytes(producer['checkpoint']))))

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
