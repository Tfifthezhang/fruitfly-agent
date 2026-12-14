# Network routing

[Up: Runtime Architecture](../README.md)

The network policy resolves model connections to direct, environment or named
proxy routes. Direct is the default. The policy does not change the process
environment. A broken proxy fails the request without a direct retry.

The selected configuration can declare `network: {file: network.yaml}`.
The path is relative to that configuration. The network file accepts a
`default: {mode: direct}`, named `proxies` with credential-free URLs and
`routes.connections` entries keyed by model catalog connection name.
Specify `{mode: proxy, proxy: local}` to select a proxy named `local`.
`{mode: environment}` uses the HTTP library's process environment proxy handling, including its
`NO_PROXY` rules. A frozen file preserves this choice and the receiving
process supplies its own environment variables.

## Configure connections

Open **Configure → Network and proxy** before starting a session, or use
**/config → Network and proxy** in an idle session. All network services appear
on one page, grouped as **API key**, **Subscription**, and **Services**.
Choose **Add proxy…** to enter an address, or **Edit proxy…** to change the
existing address. Then press Space or Enter on a service to switch
its Direct / Proxy selection. Numbered terminals accept the service number.
Each switch stages settings immediately. Back returns to the ordinary
save/apply or discard flow.

**Direct** ignores HTTP_PROXY, HTTPS_PROXY, ALL_PROXY and NO_PROXY in the
terminal environment. **Proxy** uses the address displayed at the top of the
page. A selected proxy does not grant network access beyond the owner's
permission policy. System VPN and TUN routing still apply to application sockets.

All API models for the same declared service share one switch. Existing inline
API models appear automatically, without grouping them manually. Named API
connections for that service are updated together. Custom API entries with the
same generic service also share a switch. Subscription switches cover the
integration and its configured connections, including inference, directory queries
and token refresh. New models inherit their service's selection.

Explicitly authored per-connection routes are preserved until that service is
toggled. The page displays **Mixed** if existing connections use different routes.
A manually authored environment route is labelled **Terminal environment**.
Toggling it selects Direct. Selecting Proxy after that requires an explicit
proxy address. Existing named proxy and authentication documents remain valid.
If several proxies exist, the first proxy supplies the top address and newly
selected Proxy routes. Existing routes retain their named proxy until toggled.

Save and apply to use staged changes in the current conversation. Named API
connections still share endpoint and credential configuration. Use **Group API
models…** under **model** to stage that connection structure, or **Add model on
API connection…** to reuse an existing connection. Network switches work for
inline API models as well.

```yaml
connections:
  deepseek-main:
    api:
      sdk: openai
      protocol: responses
      service: deepseek
      base_url: https://api.deepseek.com
      api_key_env: DEEPSEEK_API_KEY
models:
  daily:
    connection: deepseek-main
    model: deepseek-flash
    context_window: 1000000
    max_output_tokens: 32768
```

An explicit `routes.services.bash-tool` route supplies proxy variables to local
shell commands, including managed starts. Omission preserves the selected
execution policy even when the default network route is a proxy. Direct clears
proxy variables. Environment mode requires credential-free HTTP, HTTPS or
SOCKS5 proxy URLs with ports. SSH and injected backends receive no local
overrides. Programs decide whether to use these settings.

Use `routes.services` for `web-search-tool`, `web-fetch-tool`, `live-http`,
`remote-env`, and `mcp.<server-name>`. SSH accepts direct routes and explicit
HTTP(S) CONNECT or SOCKS5 proxies. MCP routes supply proxy variables to the selected
stdio process. The process decides whether to honor them.
For HTTP clients, a proxy may reference `username_env` and `password_env`.
Declare these variable references in YAML and supply their values through the
secret environment. The SSH and MCP adapters
accept unauthenticated named proxies. The host diagnostic API can send an unauthenticated HEAD request to a model
endpoint. The simplified page stages settings without network probes. Browser traffic and
system VPN or TUN routing follow their own settings.

For subscription setup before a named connection exists, use the integration
ID, such as `chatgpt`, under `routes.connections`. Named connections take
precedence. Inline API service routes use `api.<service>` (for example
`api.deepseek`) under `routes.connections`. Named API connections fall back to
this service route. The flat menu updates both service and named routes together. The standalone authorization CLI accepts `--network-file` and an
optional `--connection` route key.

## Integrate a network service

Run resolves the selected policy when it prepares a runtime. Catalog owners
obtain client options through `AssemblyContext.network_options` using a stable
service ID. SSH consumes `network_socket_factory`. External process preparation
consumes `ToolProviderContext.network_environment`. Providers obtain separate
client options for each resolved connection. An injected registry remains
responsible for its own clients and transport.

Keep TLS verification, destination checks, timeouts and cancellation in the
owning adapter. Close clients through its existing lifecycle. Route settings
are protected runtime infrastructure and should never enter tool arguments or
algorithm parameters. Explicit network documents are copied and hash checked
in frozen bundles. Loopback proxy addresses point to the host or container
running the client. A Harbor subscription relay applies its upstream route
on the relay host.
