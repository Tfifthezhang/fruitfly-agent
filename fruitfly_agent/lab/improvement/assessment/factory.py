"""Assessment comparison dispatch; keeps stage adapters free of concrete methods."""
from __future__ import annotations

from fruitfly_agent.improvement.contracts.activities import ActivityResult

from .methods.measured import compare_measured
from .methods.measured.policy import compare_batches
from .methods.measured.reporting import exports
from .methods.model.research_comparison import compare_model


async def execute_comparison(ports, spec, inputs, *, context=()) -> ActivityResult:
    policy = spec.parameters.get('measured_policy')
    if policy is not None and len(inputs.batches) != 2:
        raise ValueError('measured comparison requires before and after batches')
    batches = [ports.read_batch(resource) for resource in inputs.batches]
    input_ids = [resource.artifact_id for resource in inputs.batches]
    if spec.parameters.get('comparison_method', 'measured') == 'model' and policy is None:
        result = await compare_model(
            ports, batches, context=context,
            input_ids=input_ids, policy=spec.parameters.get('role_identity', {}),
        )
    elif policy is not None:
        result = compare_measured(batches[0], batches[1], policy, input_ids)
    else:
        if len(batches) != 2:
            raise ValueError('measured comparison requires before and after batches')
        scope_id = spec.parameters.get('task_scope_id')
        if scope_id is not None and scope_id not in input_ids:
            raise ValueError('task_scope must reference an input batch')
        result = compare_batches(
            batches[0], batches[1], input_ids,
            settings=spec.parameters.get('comparison_settings'),
            scope=batches[input_ids.index(scope_id)] if scope_id is not None else None,
            read=getattr(ports, 'read', None),
        )
    outputs = [ports.put('comparison.json', result)]
    if result['method'] == 'measured' and getattr(ports, 'put_text', None):
        outputs.extend(ports.put_text(path, text, media) for path, (text, media) in exports(result).items())
    return ActivityResult(tuple(outputs))
