# Run a private interaction session

[Up: Run](../README.md) · [Protocol](../../runtime_spec/interaction.py)

The process entry takes an inherited socket descriptor and a validated system
bundle directory. Only a trusted parent should start it, in a new private working
directory. It has no listener or service discovery. The peer supplies a policy,
an explicit tool list, and user turns. Opening a Session starts runtime resources.
Submitting messages may incur model charges.

| File | Responsibility |
|---|---|
| `session.py` | Build the selected profile, own the runtime handle, append each user turn once and record usage |
| `tools.py` | Collect the permitted calls after hooks, preserve order and dispatch a single external batch |
| `authorization.py` | Restrict dispatch to declared external tools |
| `__main__.py` | Process and socket lifetime |

The regular Run assembly manifest is retained alongside the effective tool
schema, host policy hash and dispatch identity. The external list replaces
model-visible local tools for this Session. The host prepares up to 1024 arguments
in parallel to avoid waiting for the rest of a batch while holding a local queue
slot. Effects run in the peer's order. The Core per-turn budget still applies.
A failed transfer never triggers an automatic replay. Historical messages can
seed the first turn once. There is no mid-call recovery or shared learning state.

Offline check: `python -m unittest tests.run.test_interaction_host`.
