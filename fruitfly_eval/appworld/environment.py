"""Persistent code interpreter and a separate, fresh scoring process."""
from .sandbox import launch, exchange
from ..backends.material import write

TOOL = {'name': 'appworld_execute',
        'description': 'Execute Python in the persistent task world. Use print to see output.',
        'parameters': {'type': 'object', 'properties': {'code': {'type': 'string'}},
                       'required': ['code'], 'additionalProperties': False}}
POLICY = """Solve the task using the Python tool. Access application APIs through apis.
Inspect apis.api_docs.show_app_descriptions(), show_api_descriptions(app_name=...)
and show_api_doc(app_name=..., api_name=...). Use apis.supervisor.show_account_passwords()
for account access. Call apis.supervisor.complete_task(answer=...) when finished.
Do not access the file system or the evaluation implementation."""


def interact(client, process):
    instruction = exchange(process)['instruction']
    client.open(POLICY, [TOOL])
    response = client.user(instruction)
    completed = False
    count = errors = 0
    while response['type'] == 'tool_calls':
        results = []
        for call in response['calls']:
            if call['name'] != TOOL['name']:
                raise ValueError('undeclared world tool')
            if completed:
                results.append(dict(id=call['id'], content='Task already completed. Call skipped.',
                                    is_error=True, terminate=True))
                continue
            value = exchange(process, {'type': 'execute', 'code': call['arguments']['code']})
            count += 1
            completed = value['completed']
            if type(completed) is not bool:
                raise ValueError('invalid completion signal')
            failed = value['content'].startswith('Execution failed. Traceback:')
            errors += int(failed)
            results.append(dict(id=call['id'], content=value['content'], is_error=failed, terminate=completed))
        if completed:
            for result in results:
                result['terminate'] = True
        response = client.results(results)
    process.stdin.write(b'{"type":"finish"}\n')
    process.stdin.flush()
    return completed, count, errors


def execute(payload, client, root):
    task = payload['task_id']
    settings = payload['settings']
    with launch(root, settings, 'execute', task) as process:
        completed, count, errors = interact(client, process)
    client.close()
    with launch(root, settings, 'score', task) as process:
        score = exchange(process)
    log = root / 'experiments/outputs/trial/tasks' / task / 'logs/api_calls.jsonl'
    calls = None
    if log.is_file() and not log.is_symlink() and log.resolve().is_relative_to(root / 'experiments'):
        with log.open('rb') as stream:
            calls = sum(bool(line.strip()) for line in stream)
    write(root / 'official/evaluation.json', score)
    return {**score, 'termination': 'task_completed' if completed else 'assistant_stop',
            'measurements': {'execution_count': count, 'execution_error_count': errors,
                             'api_call_count': calls}}
