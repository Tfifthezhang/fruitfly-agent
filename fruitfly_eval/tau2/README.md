# Evaluate text collaboration with τ²-bench

[Up: Eval](../README.md) · [Run a task](../../examples/experiments/tau2/README.md)

Use the [v0.2.0 source tag](https://github.com/sierra-research/tau2-bench/tree/v0.2.0)
for the [dual-control benchmark](https://arxiv.org/abs/2506.07982). The tag
declares 0.2.1-dev in its project file. Use a reviewed SHA-256 of the source
and data to distinguish this release from later revisions. The installed
environment needs Python 3.11+, the tag's dependencies, PyYAML and HTTPX.
Keep the environment outside the checkout's src and data directories.

| Entry | Contract |
|---|---|
| `tau2-airline`, `tau2-retail`, `tau2-telecom` | A single official domain per job |
| `configuration.py` | Strict backend settings, simulator model and credential variable names, seed and limits |
| `worker.py` | SDK inventory, environment, official user simulator, orchestrator and evaluation |
| `agent.py`, `messages.py` | Relay public history, business policy, tool schemas and ordered results to a native Session |
| `results.py`, `metrics.py` | Official reward, termination, user costs, observed counts and reliability |

The worker is the only peer with the simulator credentials. Supply exact
environment variable names through `simulation.secret_env`. Choose a fixed
upstream-compatible user model. Real runs may call the executor, simulated
user and official graders. Check local SDK configuration for network and cost.
The simulator seed advances by attempt. Executor sampling follows the selected
Provider. User-only tools are never given to the Agent.

Each task uses an independent world and Session. Official pass^k is the mean
of C(successes, k) / C(attempts, k) across tasks. The adapter withholds
reliability for incomplete populations or insufficient trials. An official
zero remains a scored failure. Missing cost and usage remain unknown.
Original simulator messages and grader details are private under
`artifacts/tau2/trials/<index>/official/`. Only permitted native Session
material enters the portable projection. No voice, solo or oracle mode is used.

Offline check: `python -m unittest tests.eval.tau2.test_agent tests.eval.test_interaction_bridge`.
