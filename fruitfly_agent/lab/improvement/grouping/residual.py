"""Publish diagnostic groups without attributing a mixed pool to one parent."""
from collections import defaultdict
from fruitfly_agent.improvement.contracts.versions import canonical_json


def residual_groups(pool, identities, tie, sizing_mode):
    partitions = defaultdict(list)
    for record in pool.records:
        partitions[identities[record.run_id]].append(record)
    groups = []
    for identity, records in sorted(partitions.items(), key=lambda item: canonical_json(item[0])):
        all_ids = sorted((r.run_id for r in records), key=tie)
        groups.append({
            'run_ids': all_ids,
            'support_run_ids': [],
            'identity': identity,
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
                'tasks': len({r.task_id for r in records}),
                'failure_evidence': 0,
                'normal_anchors': 0,
                'contrast_structure': False,
                'identity_known': identity is not None,
                'background_similarity': 0.0,
                'failure_background_similarity': 0.0,
                'unknown_members': len(all_ids),
                'conflict_count': 0,
                'gap_count': len(all_ids),
                'discrimination': {'scope': 'residual_diagnostic', 'stage': 'residual', 'sizing_mode': sizing_mode},
            },
        })
    return groups
