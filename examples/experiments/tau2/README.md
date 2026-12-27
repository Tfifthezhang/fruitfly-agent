# Run tau2-telecom with Eval

[Up: Experiments](../README.md) · [Backend requirements](../../../fruitfly_eval/tau2/README.md)

Use a dedicated workspace with an API-only Agent profile in
`.fruitfly/default-config.yaml`, its model file and credentials in
`.fruitfly/secrets.env` or the environment. Copy the three example files
into the workspace under their existing names. Replace the absolute paths
and placeholders. Downloading prerequisites separately needs network access.
The following commands use an installed checkout from the workspace root.

Use the reviewed v0.2.0 release. Hash the local material with the following command after checking its origin. Replace the path and set `source_sha256` to the output.

```bash
python -c "from pathlib import Path; from fruitfly_eval.tau2.configuration import source_identity; print(source_identity(Path('/absolute/path/to/tau2')))"
```

Set the simulator model and only its required environment variable names.

Use `full` with `prepare --tasks-only` to list official IDs without Agent execution.
Set `smoke_task` to one exact quoted ID and restore `smoke` for the commands below.
Preparation reads local installed material without inference. The integration
entry is available in a source checkout with the tests package.

```bash
python -m fruitfly_eval prepare --request request.example.json --host-config eval-host.example.yaml
python -m fruitfly_eval check --request request.example.json --host-config eval-host.example.yaml
# Executes model requests and can incur charges.
python -m fruitfly_eval run --request request.example.json --host-config eval-host.example.yaml --events jsonl
python -m fruitfly_eval report '<evaluation-id>' --json
```

Inspect the per-attempt result and evidence status separately. Keep private
artifacts local. Use the [explicit integration check](../../../tests/integration/README.md#check-an-interaction-engine)
for a single task.
