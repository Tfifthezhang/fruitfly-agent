"""Contrastive identifiability grouper over 4-stage trajectory signatures.

Implements:
    max_{B = F_homo U S_anchor}  Align_C(F_homo) - lambda * Sim_Z(F_homo) + gamma * NearMiss(S_anchor | F_homo)
with:
- Failure eligibility covering terminal_fail, timeout, and error executions
- Fixed (2+1) or adaptive minimal-core expansion (up to max_failures, max_anchors)
- Sub-mechanism coherence inside termination_budget (zero-write vs post-write debug)
- Reusable Near-Miss successful anchor pool (explicitly recorded)
- Explicit residual bucket for unclustered/low-signal executions
"""
from __future__ import annotations

from collections import Counter, defaultdict
from fractions import Fraction
from functools import lru_cache
from typing import Any

from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash

from ...anchors import eligible_anchors
from ...eligibility import execution_identity
from ...residual import residual_groups
from ...similarity import task_similarity
from .digest import STAGES


def _rational(value: Fraction) -> float:
    return round(float(value), 6)


def _sub_overlap(a: str, b: str) -> Fraction:
    ta = set(a.split('_')) - {'', 'the', 'and', 'for', 'with'}
    tb = set(b.split('_')) - {'', 'the', 'and', 'for', 'with'}
    if not ta or not tb:
        return Fraction(0)
    return Fraction(len(ta & tb), len(ta | tb))


def _write_regime(entry: dict[str, Any]) -> str | None:
    sub = entry.get('sub_mechanism', '')
    if 'zero_write' in sub:
        return 'zero_write'
    if 'post_write' in sub:
        return 'post_write'
    feats = entry.get('features') or {}
    if feats:
        return 'zero_write' if feats.get('write_count', 0) == 0 else 'post_write'
    return None


def _pair_failure_score(
    a: dict[str, Any],
    b: dict[str, Any],
    stage: str,
    similarity,
    sim_weight: Fraction,
) -> tuple[Fraction, Fraction, Fraction]:
    """Return (score, align_c, sim_z) for pairing two failures in the same stage."""
    align = Fraction(2)
    align += _sub_overlap(a['sub_mechanism'], b['sub_mechanism'])
    if a['outcome_type'] == b['outcome_type']:
        align += Fraction(1, 2)
    if stage == 'termination_budget':
        ra, rb = _write_regime(a), _write_regime(b)
        if ra and rb:
            align += Fraction(1, 2) if ra == rb else Fraction(-1, 2)
    sim = similarity(a['task_id'], b['task_id'])
    return align - sim_weight * sim, align, sim


def _best_pair(remaining, stage, similarity, sim_weight, tie, best_by_run):
    """Keep one best partner per row while the ordered bucket only shrinks."""
    active = {entry['run_id']: entry for entry in remaining}
    best = None
    for i, left in enumerate(remaining):
        rid = left['run_id']
        candidate = best_by_run.get(rid)
        if candidate is None or candidate[-1] not in active:
            candidate = None
            for j in range(i + 1, len(remaining)):
                right = remaining[j]
                if left['task_id'] == right['task_id']:
                    continue
                score, _, sim = _pair_failure_score(left, right, stage, similarity, sim_weight)
                other = right['run_id']
                rank = (-score, sim, tie(rid), tie(other), rid, other)
                if candidate is None or rank < candidate:
                    candidate = rank
            if candidate is None:
                continue
            best_by_run[rid] = candidate
        if best is None or candidate < best:
            best = candidate
    return None if best is None else (active[best[-2]], active[best[-1]])


def _anchor_score(
    anchor: dict[str, Any],
    failures: list[dict[str, Any]],
    stage: str,
    similarity,
    reuse_count: int,
) -> Fraction:
    """Near-Miss score for a passing execution against a failure cohort."""
    if anchor['primary_stage'] == stage:
        base = Fraction(2)
    elif stage in anchor.get('stage_triggers', ()):
        base = Fraction(1)
    else:
        return Fraction(-1)
    sub_bonus = max((_sub_overlap(anchor['sub_mechanism'], f['sub_mechanism']) for f in failures), default=Fraction(0))
    avg_sim = sum((similarity(anchor['task_id'], f['task_id']) for f in failures), Fraction()) / len(failures)
    cross_domain_bonus = Fraction(1, 2) * (Fraction(1) - avg_sim)
    reuse_penalty = Fraction(reuse_count, 4)
    return base + sub_bonus + cross_domain_bonus - reuse_penalty


def _cohort_metrics(
    chosen: list[dict[str, Any]],
    stage: str,
    similarity,
    sim_weight: Fraction,
) -> tuple[Fraction, Fraction, Fraction]:
    pairs = [_pair_failure_score(chosen[i], chosen[j], stage, similarity, sim_weight)
             for i in range(len(chosen)) for j in range(i + 1, len(chosen))]
    mean_align = sum((pair[1] for pair in pairs), Fraction()) / max(1, len(pairs))
    mean_sim = sum((pair[2] for pair in pairs), Fraction()) / max(1, len(pairs))
    # Harmonic diminishing corroboration bonus for distinct cross-task failures (2 -> +1/3, 3 -> +1/4).
    corroboration = sum((Fraction(1, i + 1) for i in range(2, len(chosen))), Fraction())
    return mean_align, mean_sim, corroboration


def plan_stage_contrastive(
    pool,
    stage_profiles: dict[str, Any],
    read,
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Build ranked contrastive groups from 4-stage profiles."""
    if not pool.records:
        raise ValueError('group requires a nonempty execution pool')
    tasks = {t.task_id: t for t in pool.tasks}
    by_run = {e['run_id']: e for e in stage_profiles['entries']}
    similarity = task_similarity(pool, r'[a-z0-9_]{3,}')

    sizing_mode = settings['sizing_mode']
    failures_per_group = int(settings['failures_per_group'])
    configured_max_anchors = int(settings['max_anchors'])
    max_failures = int(settings['max_failures']) if sizing_mode == 'adaptive' else failures_per_group
    max_anchors = 0 if configured_max_anchors == 0 else (configured_max_anchors if sizing_mode == 'adaptive' else 1)
    min_marginal_gain = Fraction(str(settings['min_marginal_gain']))
    allow_anchor_reuse = bool(settings['allow_anchor_reuse'])
    sim_weight = Fraction(int(settings['similarity_weight']), 2)
    anchor_weight = Fraction(int(settings['anchor_weight']), 4)
    seed = int(settings['seed'])

    @lru_cache(maxsize=4096)
    def tie(run_id: str) -> str:
        return content_hash(canonical_json([seed, run_id]))

    identities = {}
    partitions: dict[Any, list[Any]] = defaultdict(list)
    for record in pool.records:
        identity = execution_identity(tasks[record.task_id], record, read)
        identities[record.run_id] = identity
        partitions[identity].append(record)

    groups: list[dict[str, Any]] = []
    residual_runs: list[str] = []
    anchor_usage: Counter[str] = Counter()

    for identity, records in sorted(partitions.items(), key=lambda item: canonical_json(item[0])):
        entries = [by_run[r.run_id] for r in records]
        passes = [e for e in entries if e['outcome_type'] == 'pass']
        failures = [e for e in entries if e['outcome_type'] != 'pass']

        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for f in failures:
            if f['primary_stage'] in STAGES:
                buckets[f['primary_stage']].append(f)
            else:
                residual_runs.append(f['run_id'])

        for stage in STAGES:
            remaining = sorted(buckets.get(stage, []), key=lambda e: (
                0 if e['confidence'] == 'high' else 1 if e['confidence'] == 'medium' else 2,
                tie(e['run_id']),
            ))
            best_by_run: dict[str, tuple] = {}
            while len(remaining) >= 2:
                pair = _best_pair(remaining, stage, similarity, sim_weight, tie, best_by_run)
                if pair is None:
                    break
                chosen = list(pair)
                chosen_ids = {chosen[0]['run_id'], chosen[1]['run_id']}
                remaining = [e for e in remaining if e['run_id'] not in chosen_ids]

                while len(chosen) < max_failures and remaining:
                    chosen_tasks = {e['task_id'] for e in chosen}
                    candidates = [e for e in remaining if e['task_id'] not in chosen_tasks]
                    if not candidates:
                        break
                    base_align, base_sim, base_corr = _cohort_metrics(chosen, stage, similarity, sim_weight)
                    base_obj = base_align + base_corr - sim_weight * base_sim
                    best_extra = None
                    for cand in candidates:
                        cand_align, cand_sim, cand_corr = _cohort_metrics([*chosen, cand], stage, similarity, sim_weight)
                        cand_obj = cand_align + cand_corr - sim_weight * cand_sim
                        gain = cand_obj - base_obj
                        if sizing_mode == 'adaptive' and gain < min_marginal_gain:
                            continue
                        effective_gain = gain if sizing_mode == 'adaptive' else cand_obj
                        row = (effective_gain, -cand_sim, tie(cand['run_id']), cand)
                        if best_extra is None or row[:2] > best_extra[:2] or (row[:2] == best_extra[:2] and row[2] < best_extra[2]):
                            best_extra = row
                    if best_extra is None:
                        break
                    nxt = best_extra[3]
                    chosen.append(nxt)
                    remaining = [e for e in remaining if e['run_id'] != nxt['run_id']]

                mean_align, mean_sim, corroboration = _cohort_metrics(chosen, stage, similarity, sim_weight)

                # Select Near-Miss pass anchor(s) for this stage (skip when max_anchors == 0 for failure-only ablation)
                ranked_anchors = []
                if max_anchors > 0:
                    for p in eligible_anchors(passes, chosen, anchor_usage, reuse=allow_anchor_reuse):
                        a_score = _anchor_score(p, chosen, stage, similarity, anchor_usage[p['run_id']])
                        if a_score > 0:
                            ranked_anchors.append((a_score, tie(p['run_id']), p))

                selected_anchors: list[dict[str, Any]] = []
                anchor_scores: list[Fraction] = []
                if ranked_anchors:
                    ranked_anchors.sort(key=lambda row: (-row[0], row[1]))
                    first_score, _, first_anchor = ranked_anchors[0]
                    selected_anchors.append(first_anchor)
                    anchor_scores.append(first_score)
                    if sizing_mode == 'adaptive' and max_anchors >= 2:
                        for cand_score, _, cand_anchor in ranked_anchors[1:]:
                            if len(selected_anchors) >= max_anchors:
                                break
                            if cand_anchor['task_id'] in {a['task_id'] for a in selected_anchors}:
                                continue
                            # Add a second anchor only if it provides a distinct Near-Miss discipline
                            # and remains high-scoring (reduces regression blind spots).
                            anchor_sep = Fraction(1) - similarity(first_anchor['task_id'], cand_anchor['task_id'])
                            sub_diff = cand_anchor['sub_mechanism'] != first_anchor['sub_mechanism']
                            if cand_score >= Fraction(3, 2) and (sub_diff or anchor_sep >= Fraction(4, 5)):
                                selected_anchors.append(cand_anchor)
                                anchor_scores.append(cand_score)

                support_ids = [a['run_id'] for a in selected_anchors]
                anchor_reused = any(anchor_usage[a['run_id']] > 0 for a in selected_anchors)
                for a in selected_anchors:
                    anchor_usage[a['run_id']] += 1

                near_miss_score = sum(anchor_scores, Fraction()) / len(anchor_scores) if anchor_scores else Fraction(0)
                total_score = mean_align + corroboration - sim_weight * mean_sim + anchor_weight * near_miss_score
                complete = len(chosen) >= 2 and bool(selected_anchors) and identity is not None
                members_detail = [
                    {
                        'run_id': e['run_id'],
                        'task_id': e['task_id'],
                        'task_name': e['task_name'],
                        'role': 'failure',
                        'outcome_type': e['outcome_type'],
                        'primary_stage': e['primary_stage'],
                        'sub_mechanism': e['sub_mechanism'],
                        'confidence': e['confidence'],
                        'role_summary': e['role_summary'],
                    }
                    for e in chosen
                ]
                for a in selected_anchors:
                    members_detail.append({
                        'run_id': a['run_id'],
                        'task_id': a['task_id'],
                        'task_name': a['task_name'],
                        'role': 'success_anchor',
                        'outcome_type': 'pass',
                        'primary_stage': a['primary_stage'],
                        'sub_mechanism': a['sub_mechanism'],
                        'confidence': a['confidence'],
                        'role_summary': a['role_summary'],
                        'reused': anchor_usage[a['run_id']] > 1,
                    })

                groups.append({
                    'run_ids': [e['run_id'] for e in chosen],
                    'support_run_ids': support_ids,
                    'identity': identity,
                    'stage': stage,
                    'template_complete': complete,
                    'anchor_missing': not selected_anchors,
                    'anchor_reused': anchor_reused,
                    'evidence_purpose': 'complete_contrast' if complete else 'failure_cohort_no_anchor',
                    'score': _rational(total_score),
                    'score_breakdown': {
                        'align_c': _rational(mean_align),
                        'failure_sim_z': _rational(mean_sim),
                        'near_miss_anchor': _rational(near_miss_score),
                        'similarity_penalty': _rational(sim_weight * mean_sim),
                        'anchor_contribution': _rational(anchor_weight * near_miss_score),
                    },
                    'members_detail': members_detail,
                    'quality': {
                        'members': len(chosen) + len(support_ids),
                        'tasks': len({m['task_id'] for m in members_detail}),
                        'failure_evidence': len(chosen),
                        'normal_anchors': len(support_ids),
                        'contrast_structure': complete and identity is not None,
                        'identity_known': identity is not None,
                        'background_similarity': _rational(mean_sim),
                        'failure_background_similarity': _rational(mean_sim),
                        'unknown_members': 0,
                        'conflict_count': 0,
                        'gap_count': 0 if complete else 1,
                        'discrimination': {
                            'scope': '4-stage causal version-space contrastive grouping',
                            'stage': stage,
                            'sizing_mode': sizing_mode,
                        },
                    },
                })

            for leftover in remaining:
                residual_runs.append(leftover['run_id'])

    groups.sort(key=lambda g: (
        not g['template_complete'],
        -g['score'],
        tuple(sorted(tie(r) for r in g['run_ids'])),
    ))

    if not groups:
        groups = residual_groups(pool, identities, tie, sizing_mode)

    stage_dist: dict[str, dict[str, int]] = defaultdict(lambda: Counter())
    for e in stage_profiles['entries']:
        stage_dist[e['primary_stage']][e['outcome_type']] += 1

    plan_doc = {
        'kind': 'trajectory-group-plan',
        'method': 'coding_causal_contrastive',
        'groups': groups,
        'complete_contrast_groups': sum(1 for g in groups if g['template_complete']),
        'residual_run_ids': sorted(set(residual_runs)),
        'anchor_reuse_counts': dict(sorted(anchor_usage.items())),
        'stage_distribution': {k: dict(v) for k, v in sorted(stage_dist.items())},
        'settings': dict(settings),
        'executions': len(pool.records),
        'stage_profiles_id': content_hash(canonical_json(stage_profiles)),
    }
    return {**plan_doc, 'plan_id': content_hash(canonical_json(plan_doc))}
