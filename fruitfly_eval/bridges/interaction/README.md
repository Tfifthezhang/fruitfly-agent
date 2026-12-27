# Exchange environment messages

[Up: Bridges](../README.md) · [Native host](../../../fruitfly_agent/run/interaction_host/README.md)

`runtime.freeze_runtime` uses the selected API profile and Catalog materializer.
It freezes declared resources before execution. Remote environments, additional
tool services and subscription catalogs are unsupported. The Agent receives only
its selected credential variables. Configure API models with tool and streaming
support and use a profile appropriate for the provided tools.

`client.InteractionClient` exchanges bounded JSON lines on a trial-private socket.
Open once, submit a user message or initial public history, then respond to each
ordered batch with exactly one result per ID. An assistant response makes the
client ready for a new turn. Closing during a pending batch sends cancellation.
The parent supervises both peers and retires them on timeout or disconnection.
Worker output cannot become protocol input.

Run `python -m unittest tests.eval.test_interaction_bridge` offline.
