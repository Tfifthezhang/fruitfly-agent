# Evaluate AppWorld code tasks

[Up: Eval](../README.md) · [Run a task](../../examples/experiments/appworld/README.md)

The [AppWorld benchmark](https://arxiv.org/abs/2407.18901) uses persistent
application state. This adapter supports `appworld-train`, `appworld-dev`,
`appworld-test-normal` and `appworld-test-challenge`. Use Python 3.11+
with AppWorld 0.1.3.post1, its matching installed data, PyYAML and HTTPX in
a separate environment. Use a reviewed local image with the same SDK and
unpacked application implementation, Python on PATH, and no bundled task data,
answers or credentials. The image must work with a read-only root and
a non-privileged user. Full preparation checks the local image identity.
Task execution requires a local Docker daemon and writable private trial space.

| File | Responsibility |
|---|---|
| `configuration.py` | SDK, data, cache and pinned image settings |
| `worker.py` | Official split inventory and data version |
| `environment.py` | The only environment tool is appworld_execute(code). It preserves interpreter state until completion or Agent stop |
| `sandbox.py` | Distinct execution and grading containers with no network, automatic pulls or Docker socket mounts |
| `container.py` | Standalone entry for world.execute, save and the official evaluate_task over persisted state |
| `metrics.py` | TGC and complete, three-variant SGC groups per attempt |

The execution container sees API documentation, base databases and only the
selected public task specification and database differences. A fresh grading
container sees the original data and private outputs after execution ends.
Both have CPU, memory and PID limits. Keep the upstream safety guards enabled.
Use a trusted engine installation and a dedicated machine. The Docker daemon
is a privileged dependency. No model-generated Python runs in the controller.
There is no fallback to unsandboxed execution or MCP.

Use one independent attempt for official test reporting. Repeated attempts are
research conditions. SGC stays null when no full scenario was observed. Follow
[submission rules](https://appworld.dev/appworld/leaderboard) and
[upstream distribution restrictions](https://github.com/StonyBrookNLP/appworld).
Never publish private data, grading details or application state. Use
`python -m unittest tests.eval.appworld.test_environment` for offline checks.
