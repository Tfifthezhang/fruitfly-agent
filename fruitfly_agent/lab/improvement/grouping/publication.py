"""Publish selected records and retain the composition receipt separately."""
from typing import Any, Callable
from fruitfly_agent.improvement.contracts.research import ResearchBatch
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash

from .methods.text import select as select_text
from .registration import METHODS, normalize


def compose(pool, source, settings, position, members, *, features=None, read_bytes=None, stage_profiles=None):
    if type(position) is not int or position < 0:
        raise ValueError('group position must be a nonnegative integer')
    settings = normalize({'settings': settings})['settings']
    tasks = {task.task_id: task for task in pool.tasks}
    method = settings['method']
    research_decision = {}
    chosen = None
    offline_profiles: Callable[..., dict[str, Any]]
    validate_profiles: Callable[..., dict[str, Any]]
    plan_groups: Callable[..., dict[str, Any]]
    if method in {'causal_contrastive', 'coding_causal_contrastive'}:
        if members is not None:
            raise ValueError(f'{method} does not accept fixed members')
        if method == 'causal_contrastive':
            from .methods.causal_contrastive import (
                offline_causal_profiles as causal_offline,
                plan_causal_contrastive as causal_plan,
                validate_causal_profiles as causal_validate,
            )
            offline_profiles = causal_offline
            validate_profiles = causal_validate
            plan_groups = causal_plan
            profile_scope = 'domain-agnostic causal version-space signatures; causal efficacy requires downstream verification'
        else:
            from .methods.coding_causal_contrastive import (
                offline_stage_profiles as stage_offline,
                plan_stage_contrastive as stage_plan,
                validate_stage_profiles as stage_validate,
            )
            offline_profiles = stage_offline
            validate_profiles = stage_validate
            plan_groups = stage_plan
            profile_scope = '4-stage observable trajectory signatures; causal efficacy requires downstream verification'
        resolved = (validate_profiles(stage_profiles, pool) if stage_profiles is not None
                    else offline_profiles(pool, read_bytes, settings))
        records_by_id = {r.run_id: r for r in pool.records}
        partition = plan_groups(pool, resolved, read_bytes, settings)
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
            'profile_scope': profile_scope,
            'discrimination': chosen['quality']['discrimination'],
        }
    elif method in METHODS:
        selected = METHODS[method](tasks, members, position, settings['batch_size'], settings['seed'])
    else:
        if members is not None or features is None or set(features) != set(tasks):
            raise ValueError('text grouping requires a feature table for the exact pool')
        selected = select_text(tasks, features, method=method, position=position,
                               size=settings['batch_size'], seed=settings['seed'])

    grants = selected if method in {'fixed', 'causal_contrastive', 'coding_causal_contrastive'} else dict.fromkeys(selected)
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
    if len(harnesses) == 1 and all(task.environment_id != 'retained-eval-evidence' for task in pool.tasks):
        parent = {'assurance': 'recorded', 'harness_id': next(iter(harnesses))}
    if method in {'causal_contrastive', 'coding_causal_contrastive'} and chosen is not None and chosen['identity'] is not None:
        parent = {'assurance': 'recorded', 'harness_id': chosen['identity'][0],
                  'conditions_id': chosen['identity'][1]}
    decision = {**research_decision, 'source_pool': source, 'settings': settings, 'position': position,
                'policy_id': content_hash(canonical_json(settings)),
                'members': [{'task_id': task, 'run_ids': runs_by_task[task]} for task in selected],
                'incomplete_group': False if method in {'causal_contrastive', 'coding_causal_contrastive'} else len(selected) != settings['batch_size'],
                'coverage': {'pool_tasks': len(tasks), 'chosen_tasks': len(selected),
                             'chosen_runs': len(records), 'tasks_without_runs': sum(not runs for runs in runs_by_task.values())},
                'parent': parent}
    return batch, decision
