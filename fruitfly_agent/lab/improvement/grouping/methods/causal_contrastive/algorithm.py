"""Domain-agnostic causal-contrastive trajectory batching algorithm.

Composes minimal identifiable contrastive batches:
    max_{B = F_homo U S_anchor} Align_C(F_homo) - lambda * Sim_Z(F_homo) + gamma * NearMiss(S_anchor | F_homo)
with:
- Continuous-reward stratification (hard_error_timeout, low_score_fail, near_miss_fail, pass)
- Domain-agnostic 5-dimension Harness mechanism clustering (or open-ended model clusters)
- Bounded anchor reuse with high-score near-miss fallback when pass anchors are scarce
- Explicit residual bucket for zero-signal/unmatched records
"""
from __future__ import annotations

from collections import Counter, defaultdict
from fractions import Fraction
import re
from typing import Any

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from ...eligibility import execution_identity


def _rational(value: Fraction) -> float:
    return round(float(value), 6)


def _token_sets(pool) -> tuple[dict[str, set[str]], dict[str, int]]:
    tokens = {t.task_id: set(re.findall(r'[a-z0-9_\u4e00-\u9fff]{2,}', (t.instruction or '').casefold())) for t in pool.tasks}
    freq = Counter(word for words in tokens.values() for word in words)
    n_tasks = max(1, len(pool.tasks))
    weights = {word: n_tasks - count + 1 for word, count in freq.items()}
    return tokens, weights


def _sim_z(left_task: str, right_task: str, tokens: dict[str, set[str]], weights: dict[str, int]) -> Fraction:
    if left_task == right_task:
        return Fraction(1)
    x, y = tokens.get(left_task, set()), tokens.get(right_task, set())
    if not x or not y:
        return Fraction(1)
    inter = sum(weights[w] for w in x & y)
    union = sum(weights[w] for w in x | y)
    return Fraction(inter, union) if union else Fraction(1)


def _anchor_score(anchor: dict[str, Any], failures: list[dict[str, Any]], cluster: str, reuse_count: int) -> Fraction:
    base = Fraction(1)
    if anchor['primary_stage'] == cluster:
        base += Fraction(1)
    elif cluster in anchor.get('stage_triggers', ()):
        base += Fraction(1, 2)
    if anchor.get('outcome_type') == 'pass':
        base += Fraction(1, 2)
    elif isinstance(anchor.get('reward'), (int, float)):
        base += Fraction(min(100, max(0, int(round(anchor['reward'] * 100)))), 200)
    f_calls = sum(f.get('features', {}).get('tool_call_count', 0) for f in failures) / max(1, len(failures))
    a_calls = anchor.get('features', {}).get('tool_call_count', 0)
    if f_calls > 0 and a_calls > 0:
        ratio = min(f_calls, a_calls) / max(f_calls, a_calls)
        base += Fraction(int(round(ratio * 100)), 100)
    return base / Fraction(1 + reuse_count)


def plan_causal_contrastive(pool, stage_profiles: dict[str, Any], read_bytes, settings: dict[str, Any]) -> dict[str, Any]:
    """Compose domain-agnostic contrastive groups with continuous-reward awareness."""
    entries_by_id = {e['run_id']: e for e in stage_profiles['entries']}
    records_by_id = {r.run_id: r for r in pool.records}
    tokens, weights = _token_sets(pool)

    seed = int(settings['seed'])
    sizing_mode = settings['sizing_mode']
    k_base = int(settings['failures_per_group'])
    max_failures = int(settings['max_failures'])
    max_anchors = int(settings['max_anchors'])
    min_gain = Fraction(str(settings['min_marginal_gain']))
    allow_reuse = bool(settings['allow_anchor_reuse'])
    sim_weight = Fraction(int(settings['similarity_weight']))
    anchor_weight = Fraction(int(settings['anchor_weight']))
    max_reuse_cap = max(3, (len(pool.records) + 7) // 8)

    def tie(run_id: str) -> str:
        return content_hash(f'{seed}:{run_id}')

    tasks_by_id = {t.task_id: t for t in pool.tasks}
    partitions: dict[tuple[str, str] | None, list[dict[str, Any]]] = defaultdict(list)
    for record in pool.records:
        entry = entries_by_id[record.run_id]
        key = execution_identity(tasks_by_id[record.task_id], record, read_bytes)
        partitions[key].append(entry)

    groups: list[dict[str, Any]] = []
    residual_runs: list[str] = []
    anchor_usage: Counter[str] = Counter()

    for identity, part_entries in sorted(partitions.items(), key=lambda kv: (kv[0] is None, kv[0] or ('', ''))):
        pass_anchors = [e for e in part_entries if e['outcome_type'] == 'pass']
        # When true passes are scarce (< 2), allow highest-reward near-miss runs as secondary fallback anchors.
        near_miss_pool = sorted(
            [e for e in part_entries if e.get('reward_stratum') == 'near_miss_fail'],
            key=lambda e: (-(e.get('reward') or 0.0), tie(e['run_id'])),
        )
        failures = [e for e in part_entries if e['outcome_type'] != 'pass']

        by_bucket: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for f in failures:
            if f['primary_stage'] == 'other':
                residual_runs.append(f['run_id'])
                continue
            stratum = f.get('reward_stratum') or 'binary_fail'
            by_bucket[(f['primary_stage'], stratum)].append(f)

        # Merge singleton stratum buckets into their primary_stage if needed so we don't drop singletons.
        merged_buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
        leftover_by_stage: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for (stage, stratum), items in sorted(by_bucket.items()):
            if len(items) >= k_base:
                merged_buckets[(stage, stratum)] = items
            else:
                leftover_by_stage[stage].extend(items)
        for stage, items in sorted(leftover_by_stage.items()):
            if len(items) >= k_base:
                merged_buckets[(stage, 'mixed')] = items
            elif items:
                merged_buckets[(stage, 'mixed')] = items

        for (stage, stratum), bucket_failures in sorted(merged_buckets.items()):
            remaining = sorted(bucket_failures, key=lambda e: (e.get('reward') if e.get('reward') is not None else 0.0, tie(e['run_id'])))
            while remaining:
                if len(remaining) == 1 and len(merged_buckets) > 1:
                    residual_runs.append(remaining.pop(0)['run_id'])
                    break
                target_k = min(k_base, len(remaining))
                chosen = [remaining.pop(0)]
                while len(chosen) < target_k and remaining:
                    best_idx = max(
                        range(len(remaining)),
                        key=lambda idx: (
                            -sum(_sim_z(chosen[-1]['task_id'], remaining[idx]['task_id'], tokens, weights) for _ in [0]),
                            tie(remaining[idx]['run_id']),
                        ),
                    )
                    chosen.append(remaining.pop(best_idx))

                if sizing_mode == 'adaptive' and len(chosen) < max_failures and remaining:
                    while len(chosen) < max_failures and remaining:
                        cur_sim = (
                            sum(_sim_z(chosen[i]['task_id'], chosen[j]['task_id'], tokens, weights)
                                for i in range(len(chosen)) for j in range(i + 1, len(chosen)))
                            / Fraction(max(1, len(chosen) * (len(chosen) - 1) // 2))
                        ) if len(chosen) >= 2 else Fraction(0)
                        best_cand = None
                        best_gain = min_gain
                        for idx, cand in enumerate(remaining):
                            trial = [*chosen, cand]
                            new_sim = sum(
                                _sim_z(trial[i]['task_id'], trial[j]['task_id'], tokens, weights)
                                for i in range(len(trial)) for j in range(i + 1, len(trial))
                            ) / Fraction(len(trial) * (len(trial) - 1) // 2)
                            gain = Fraction(1, 2) - sim_weight * (new_sim - cur_sim)
                            if gain > best_gain:
                                best_gain = gain
                                best_cand = idx
                        if best_cand is None:
                            break
                        chosen.append(remaining.pop(best_cand))

                chosen_tasks = {c['task_id'] for c in chosen}
                chosen_ids = {c['run_id'] for c in chosen}

                def pick_anchors(pool_list: list[dict[str, Any]], cap: int) -> list[dict[str, Any]]:
                    picked: list[dict[str, Any]] = []
                    for _ in range(cap):
                        cands = [
                            a for a in pool_list
                            if a['run_id'] not in chosen_ids
                            and a['task_id'] not in chosen_tasks
                            and a['run_id'] not in {p['run_id'] for p in picked}
                            and (allow_reuse or anchor_usage[a['run_id']] == 0)
                            and anchor_usage[a['run_id']] < max_reuse_cap
                        ]
                        if not cands:
                            break
                        best_a = max(
                            cands,
                            key=lambda a: (_anchor_score(a, chosen, stage, anchor_usage[a['run_id']]), tie(a['run_id'])),
                        )
                        picked.append(best_a)
                    return picked

                anchors = pick_anchors(pass_anchors, min(1, max_anchors)) if max_anchors > 0 else []
                anchor_kind = 'pass'
                if not anchors and max_anchors > 0 and len(pass_anchors) < 2:
                    # Only use near-miss fallback when failure group is strictly lower-scoring than fallback anchor.
                    max_fail_r = max((c.get('reward') or 0.0) for c in chosen)
                    eligible_nm = [a for a in near_miss_pool if (a.get('reward') or 0.0) > max_fail_r + 0.1]
                    anchors = pick_anchors(eligible_nm, min(1, max_anchors))
                    if anchors:
                        anchor_kind = 'near_miss_fallback'
                if not anchors and max_anchors > 0 and pass_anchors:
                    # Allow capped reuse if all pass anchors hit soft cap
                    cands = [a for a in pass_anchors if a['task_id'] not in chosen_tasks]
                    if cands:
                        anchors = [max(cands, key=lambda a: (_anchor_score(a, chosen, stage, anchor_usage[a['run_id']]), tie(a['run_id'])))]

                for a in anchors:
                    anchor_usage[a['run_id']] += 1

                pair_count = max(1, len(chosen) * (len(chosen) - 1) // 2)
                mean_sim = (
                    sum(_sim_z(chosen[i]['task_id'], chosen[j]['task_id'], tokens, weights)
                        for i in range(len(chosen)) for j in range(i + 1, len(chosen))) / Fraction(pair_count)
                ) if len(chosen) >= 2 else Fraction(0)
                align_c = Fraction(len(chosen) + (1 if len(chosen) >= 2 else 0), 2) + Fraction(1)
                nm_score = _anchor_score(anchors[0], chosen, stage, max(0, anchor_usage[anchors[0]['run_id']] - 1)) if anchors else Fraction(0)
                total_score = align_c - sim_weight * mean_sim + anchor_weight * nm_score

                members_detail = [
                    {
                        'run_id': c['run_id'],
                        'task_id': c['task_id'],
                        'task_name': c['task_name'],
                        'role': 'failure',
                        'outcome_type': c['outcome_type'],
                        'reward': c.get('reward'),
                        'reward_stratum': c.get('reward_stratum'),
                        'primary_stage': c['primary_stage'],
                        'sub_mechanism': c['sub_mechanism'],
                        'role_summary': c['role_summary'],
                        'confidence': c['confidence'],
                    }
                    for c in chosen
                ] + [
                    {
                        'run_id': a['run_id'],
                        'task_id': a['task_id'],
                        'task_name': a['task_name'],
                        'role': 'success_anchor',
                        'anchor_kind': anchor_kind,
                        'outcome_type': a['outcome_type'],
                        'reward': a.get('reward'),
                        'reward_stratum': a.get('reward_stratum'),
                        'primary_stage': a['primary_stage'],
                        'sub_mechanism': a['sub_mechanism'],
                        'role_summary': a['role_summary'],
                        'confidence': a['confidence'],
                        'reused': anchor_usage[a['run_id']] > 1,
                    }
                    for a in anchors
                ]
                complete = len(chosen) >= 2 and bool(anchors) and identity is not None
                support_ids = [a['run_id'] for a in anchors]
                groups.append({
                    'run_ids': [c['run_id'] for c in chosen],
                    'support_run_ids': support_ids,
                    'identity': identity,
                    'stage': stage,
                    'reward_stratum': stratum,
                    'template_complete': complete,
                    'anchor_missing': not anchors,
                    'anchor_reused': any(anchor_usage[a['run_id']] > 1 for a in anchors),
                    'evidence_purpose': 'complete_contrast' if complete else 'partial_contrast',
                    'score': _rational(total_score),
                    'score_breakdown': {
                        'align_c': _rational(align_c),
                        'failure_sim_z': _rational(mean_sim),
                        'near_miss_anchor': _rational(nm_score),
                        'similarity_penalty': _rational(sim_weight * mean_sim),
                        'anchor_contribution': _rational(anchor_weight * nm_score),
                    },
                    'members_detail': members_detail,
                    'quality': {
                        'members': len(chosen) + len(support_ids),
                        'tasks': len({m['task_id'] for m in members_detail}),
                        'failure_evidence': len(chosen),
                        'normal_anchors': len(support_ids),
                        'contrast_structure': complete,
                        'identity_known': identity is not None,
                        'background_similarity': _rational(mean_sim),
                        'failure_background_similarity': _rational(mean_sim),
                        'unknown_members': 0,
                        'conflict_count': 0,
                        'gap_count': 0 if complete else 1,
                        'discrimination': {
                            'scope': 'domain-agnostic causal version-space contrastive grouping',
                            'stage': stage,
                            'reward_stratum': stratum,
                            'sizing_mode': sizing_mode,
                        },
                    },
                })

    # Prioritize complete contrast groups, with severe failures (hard_error/low_score) ahead of near_miss.
    stratum_rank = {'hard_error_timeout': 0, 'low_score_fail': 1, 'binary_fail': 2, 'mixed': 3, 'near_miss_fail': 4}
    groups.sort(key=lambda g: (
        not g['template_complete'],
        stratum_rank.get(g.get('reward_stratum', 'mixed'), 5),
        -g['score'],
        tuple(sorted(tie(r) for r in g['run_ids'])),
    ))

    if not groups:
        all_ids = [r.run_id for r in sorted(pool.records, key=lambda r: tie(r.run_id))]
        identity0 = next(iter(partitions)) if partitions else None
        groups.append({
            'run_ids': all_ids,
            'support_run_ids': [],
            'identity': identity0,
            'stage': 'residual',
            'template_complete': False,
            'anchor_missing': True,
            'anchor_reused': False,
            'evidence_purpose': 'residual_diagnostic',
            'score': 0.0,
            'score_breakdown': {'align_c': 0.0, 'failure_sim_z': 0.0, 'near_miss_anchor': 0.0},
            'members_detail': [],
            'quality': {
                'members': len(all_ids),
                'tasks': len({r.task_id for r in pool.records}),
                'failure_evidence': 0,
                'normal_anchors': 0,
                'contrast_structure': False,
                'identity_known': identity0 is not None,
                'background_similarity': 0.0,
                'failure_background_similarity': 0.0,
                'unknown_members': len(all_ids),
                'conflict_count': 0,
                'gap_count': len(all_ids),
                'discrimination': {'scope': 'residual_diagnostic', 'stage': 'residual', 'sizing_mode': sizing_mode},
            },
        })

    stage_dist: dict[str, dict[str, int]] = defaultdict(lambda: Counter())
    for e in stage_profiles['entries']:
        stage_dist[e['primary_stage']][e['outcome_type']] += 1

    plan_doc = {
        'kind': 'trajectory-group-plan',
        'method': 'causal_contrastive',
        'groups': groups,
        'complete_contrast_groups': sum(1 for g in groups if g['template_complete']),
        'residual_run_ids': sorted(set(residual_runs)),
        'anchor_reuse_counts': dict(sorted(anchor_usage.items())),
        'stage_distribution': {k: dict(v) for k, v in sorted(stage_dist.items())},
        'settings': dict(settings),
        'executions': len(pool.records),
        'stage_profiles_id': content_hash(canonical_json(stage_profiles)),
    }
    plan_doc['plan_id'] = content_hash(canonical_json(plan_doc))
    return plan_doc
