"""Explicit synthetic benchmarks. No external services or workspace data."""
import argparse
import asyncio
import hashlib
import json
import math
import platform
from statistics import median
from time import perf_counter
import tracemalloc
from types import SimpleNamespace

from fruitfly_agent.core.data_model import ContextItem, ProviderView, UserMessage
from fruitfly_agent.core.data_model.runtime import AgentLoopContext
from fruitfly_agent.core.extensions.hooks import HookRegistry
from fruitfly_agent.core.loop import _prepare_request
from fruitfly_agent.lab.context_manager.measurement.budget import MeasurementService
from fruitfly_agent.lab.context_manager.reduction import LayeredCompactionReducer
from fruitfly_agent.lab.improvement.evidence.observations import ObservationIndex, official_outcome
from fruitfly_agent.lab.improvement.grouping.methods.causal_contrastive.features import extract_record_reward
from fruitfly_agent.lab.improvement.grouping.registration import normalize
from tests.support.compaction import source_messages, snapshot


async def measure(name, operation, repeats):
    result = await operation()
    samples = []
    for _ in range(repeats):
        start = perf_counter()
        current = await operation()
        samples.append((perf_counter() - start) * 1000)
        if current != result:
            raise ValueError('non-deterministic result in ' + name)
    tracemalloc.start()
    try:
        await operation()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    print(json.dumps(dict(case=name, median_ms=round(median(samples), 4),
        p95_ms=round(sorted(samples)[math.ceil(.95 * repeats) - 1], 4), peak_bytes=peak,
        result_sha256=hashlib.sha256(repr(result).encode()).hexdigest())), flush=True)


async def main(args):
    print(platform.python_implementation(), platform.python_version(), platform.system(), args)
    meter = MeasurementService()
    reducer = LayeredCompactionReducer()
    reducer.history.resource_prefix = 'resource://offline/'
    varied = ''.join(f'File {n}/report.py  检查结果 {n * 31 % 997} – {"⚠" if n % 3 else "ok"}\n'
                     for n in range(9000))
    for size in ([1000, 10000, 100000, 200000] if args.full else [198000]):
        for label, pattern in [('ascii', 'print(123)\n'), ('mixed', 'this is 中文\n'), ('cjk', '上下文测量数据集文字统计'),
                               ('varied', varied)]:
            text = (pattern * (size // len(pattern) + 1))[:size]
            for count in ([10, 100, 500] if args.full else [99]):
                messages = [UserMessage(text[i * size // count:(i + 1) * size // count]) for i in range(count)]
                items = [ContextItem(str(i), m) for i, m in enumerate(messages)]
                view = ProviderView('', messages, [], 'offline', 4096)

                async def estimate():
                    return meter.estimate(view)

                async def prepare():
                    ctx = AgentLoopContext('', list(messages), [], None, None, 262144, 2,
                        'offline', 4096, context_meter=meter, provider=object(), canonical_items=items)
                    await _prepare_request(ctx, HookRegistry(), reducer, None)
                    return ctx.measurement, ctx.messages

                for op in (estimate, prepare):
                    await measure(f'{op.__name__}-{label}-{size}-{count}', op, args.repeats)

    for count in ([100, 500, 3000, 10000] if args.full else [500, 3000]):
        records = [SimpleNamespace(run_id=str(i), status='completed') for i in range(count)]
        observations = tuple({'run_id': r.run_id, 'value': .5, 'semantics':
            {'outcome': 'unmet', 'scope': 'execution'}} for r in records)

        async def lookup():
            pool = ObservationIndex(observations)
            return [(official_outcome(pool, r), extract_record_reward(pool, r)) for r in records]

        await measure(f'observations-{count}', lookup, args.repeats)

    async def configuration():
        return normalize({})

    await measure('grouping-defaults', configuration, args.repeats)
    for tools in (True, False):
        source = snapshot(source_messages(tools=tools))

        async def compact():
            decision = await reducer.check_budget(source)
            return decision

        await measure(f'compaction-tools-{tools}', compact, args.repeats)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--full', action='store_true')
    parser.add_argument('--repeats', type=int, default=5)
    options = parser.parse_args()
    if options.repeats < 1:
        parser.error('repeats must be positive')
    asyncio.run(main(options))
