"""Explicit local checks. Only --run performs inference and may incur charges."""
import argparse
from pathlib import Path
import json
from fruitfly_eval.catalog import builtin_catalog
from fruitfly_eval.contracts import EvaluationRequest
from fruitfly_eval.execution import execute_request
from fruitfly_eval.service import prepare_evaluation, check_evaluation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True)
    parser.add_argument('--host-config', required=True)
    parser.add_argument('--run', action='store_true', help='execute one paid smoke')
    args = parser.parse_args()
    request = EvaluationRequest.read(args.request)
    adapter = builtin_catalog().get(request.benchmark.benchmark_id)
    if getattr(adapter, 'archive', None) is None or request.benchmark.variant != 'smoke':
        parser.error('expected a private interaction smoke request')
    if request.execution.attempts != 1 or request.execution.concurrency != 1:
        parser.error('use attempts=1 and concurrency=1')
    prepare_evaluation(request, host_config_path=args.host_config)
    check = check_evaluation(request, host_config_path=args.host_config)
    print(json.dumps(check))
    if not check['available'] or check['task_count'] != 1:
        return 3
    if not args.run:
        return 0
    report, store = execute_request(request, host_config_path=args.host_config,
        output_root=Path(request.runtime.working_directory) / '.fruitfly/eval')
    print(store.path / 'report.json')
    return 0 if report.status == 'completed' and not report.errors else 1


if __name__ == '__main__':
    raise SystemExit(main())
