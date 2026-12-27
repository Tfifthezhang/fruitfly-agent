"""Standalone entry inside a pinned, networkless image. Only JSON goes to the peer."""
import contextlib
import importlib.metadata
import json
import sys


def reply(value):
    print(json.dumps(value, allow_nan=False), file=sys.__stdout__, flush=True)


def main(mode, task, version):
    if importlib.metadata.version('appworld') != version:
        raise ValueError('incompatible sandbox SDK')
    from appworld import AppWorld
    if mode == 'score':
        from appworld.evaluator import evaluate_task
        tracker = evaluate_task(task_id=task, experiment_name='trial', suppress_errors=False, save_report=False)
        if not tracker.passes and not tracker.failures:
            raise ValueError('no official assertions executed')
        reply({'task_id': task, 'reward': int(tracker.success), 'tests': tracker.to_dict()})
        return
    with AppWorld(task_id=task, experiment_name='trial', load_ground_truth=False,
                  raise_on_unsafe_syntax=True, raise_on_unsafe_execution=True) as world:
        reply({'instruction': world.task.instruction})
        for line in sys.stdin:
            item = json.loads(line)
            if item['type'] == 'finish':
                world.save()
                return
            output = world.execute(item['code'])
            reply({'content': str(output), 'completed': world.task_completed()})


if __name__ == '__main__':
    with contextlib.redirect_stdout(sys.stderr):
        main(*sys.argv[1:])
