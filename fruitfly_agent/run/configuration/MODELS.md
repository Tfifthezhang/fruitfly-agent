# Configure model access

[Up: Harness configuration](README.md) · [File selection](../../../CONFIGURATION.md#files-and-precedence) · [Subscription setup](../../../CONFIGURATION.md#connect-a-subscription-plan)

A catalog entry gives an endpoint a local name. Assign that name to a role in
the selected profile. Store credentials separately from the catalog.

## Add an API model

Run the interactive CLI and choose **Configure → Model → Add model…**. In chat use **/config → Model → Add model…**; `--configure` opens the shared editor first. For API access, choose a service and protocol, then enter the model ID, documented token limits and hidden API key. For an existing plan, choose a Subscription entry, connect the account and select from its cached model directory. The SDK is automatic and appears read-only in review. Custom services need a base URL. Review and stage the settings; **Save and return** saves them offline and returns to the startup panel, while **Save and apply to this conversation** commits them after candidate startup succeeds.

| Service | Protocol choices |
|---|---|
| OpenAI | Responses or Chat Completions |
| Anthropic | Native Messages or Chat Completions compatibility |
| DeepSeek | Responses, Messages or Chat Completions |
| Qwen | Responses, Messages or Chat Completions |
| Custom service… | Registered protocols; supply the gateway/server's address and key |

Every API service opens a protocol selection before its form; subscription integrations supply their registered protocol and directory picker. Choices come from
Provider service rules intersected with registered adapters. The protocol determines
request, streaming, and tool-call formats. Choose what your service actually
supports; the model name alone does not establish compatibility. See
[protocol configuration](../../../fruitfly_agent/providers/PROVIDER_GUIDE.md#choose-the-protocol-and-service).

After protocol selection, each field has its own screen with the selected service and step count. `models.<name>` is the catalog entry name shown in menus; `model` is the service model ID. Press Enter to accept a displayed default. After capabilities, edit the complete `parameters` JSON object or accept service defaults. Enter `{}` to omit optional request parameters. Invalid parameter input retries before reading the hidden API key. `back` returns to protocol selection; Back there returns to services. Per-protocol drafts retain edits. The final review displays the exact parameters and transport defaults that will be saved. API form validation makes no inference request. Subscription authorization and directory refresh may use the network; they do not establish inference compatibility.

With the daily defaults, the wizard writes `~/.fruitfly/models.yaml` beside the personal configuration. A selected profile may reference a different catalog.

| Wizard behavior | Contract |
|---|---|
| Supported services | Four named services and the existing custom entry, declared in the [service table](../../../fruitfly_agent/providers/services.yaml); the protocol page warns that some models may not support the selected protocol. |
| Limits | Enter model ID and documented limits explicitly. Positive integers; output smaller than context. No model-specific defaults or network discovery. |
| Capabilities | Checkbox page: only `tools` and `streaming` are required. Other flags default false and describe declared support; they do not generate or change API options. |
| Request defaults | Editable JSON object. Optional request parameters default to `{}`, leaving their values to the service. Explicit overrides are validated for the selected protocol. |
| Transport defaults | All choices display and save the same bounded waiting/retry defaults used by adapters; no manual input. |
| Credentials | Hidden input bypasses readline history. Blank input reuses the named environment variable. Blank variable name generates `FRUITFLY_MODEL_<LABEL>_API_KEY`, replacing label punctuation with underscores. |
| Existing key | The Model menu shows only set/missing status. **Set API key…** supplies a missing key; an already-set different value is rejected. |
| Saving | Append a unique model label to the editable catalog, update only supplied credential entries, and save harness selection. `~/.fruitfly/secrets.env` writes use owner-only permissions. Existing comments/models and unrelated environment lines remain. |
| Field order | All model entries follow service, protocol, automatic SDK, model, base URL, context/output limits, credential variable, capabilities, parameters and transport. Saving reorders existing entries without changing their values or comments; transport is last. |
| Cancellation | `/cancel`, EOF, review cancellation, or configuration discard leaves the corresponding draft unsaved. Exiting startup discards pending changes. |
| Failures | Ordinary save failures attempt to restore model/credential files and retain the draft for retry; no cross-process or crash transaction. |
| Validation | Offline format/required-field checks only; no automatic network requests or connection tests. |

The wizard adds models with new labels; editing existing model specifications remains a YAML operation. It refuses additions to external or flow-style catalogs rather than rewriting them. Saving alone leaves the active runtime unchanged. Newly saved credentials are available when settings are applied or a session starts in the same process.

## Edit YAML by hand

For manual daily setup, create `~/.fruitfly/`, then copy `examples/configuration/models.example.yaml` to `~/.fruitfly/models.yaml` and `examples/configuration/.env.example` to `~/.fruitfly/secrets.env` only if the local files do not already exist. The single catalog contains `deepseek-flash-openai` and `deepseek-flash-anthropic`, both using `deepseek-flash` and `DEEPSEEK_API_KEY` with DeepSeek endpoints. Configure your key and select one profile before making requests. See [example setup, budgets, and thinking limits](../../../examples/configuration/README.md). Local `~/.fruitfly/models.yaml` is excluded from source distributions.

| Field | What to enter |
|---|---|
| Key under `models` | Your profile name, selected in the terminal or via `FRUITFLY_MODEL_PROFILE` |
| `sdk` | Required client library ID; automatically resolved for the chosen protocol in the wizard, still explicitly stored in YAML |
| `protocol` | Required API format: built-in pairs are `openai` + `responses`, `openai` + `chat-completions`, and `anthropic` + `messages` |
| `service` | Registered endpoint rules: `generic` (default), `openai`, `anthropic`, `deepseek`, or `qwen`; never inferred from the URL |
| `model` | Exact model ID accepted by the service |
| `base_url` | Service URL for that protocol; omission uses the registered service/protocol address, or the SDK default for generic services |
| `api_key_env` | Environment variable name; the template uses `DEEPSEEK_API_KEY`, whose value belongs in `~/.fruitfly/secrets.env` |
| `context_window`, `max_output_tokens` | Actual model limits; template numbers are examples |
| `capabilities` | Actual model and endpoint support, including tools and streaming |
| `parameters` | Protocol-native API options, including thinking and structured output; see the [Provider guide](../../../fruitfly_agent/providers/PROVIDER_GUIDE.md#select-thinking-and-structured-output) |
| `transport` | Client waiting deadlines and retry settings; see [waiting policy](../../../fruitfly_agent/providers/PROVIDER_GUIDE.md#bound-waiting-and-retries) |

Keep only usable profiles. For different credentials, assign distinct `api_key_env` names and add their values to `~/.fruitfly/secrets.env`. Offline parsing validates the catalog structure; it does not verify remote API compatibility, model access, or declared limits. Requests use the network and may incur charges.

| Reference | Details |
|---|---|
| [Providers](../../../fruitfly_agent/providers/README.md) | Model specifications and request behavior |
| [Provider guide](../../../fruitfly_agent/providers/PROVIDER_GUIDE.md) | Protocol-specific parameters and reasoning limitations |
| [Core runtime rules](../../../fruitfly_agent/core/README.md#runtime-rules) | Tool/turn budget semantics and the fixed three-response truncation ceiling |
| [Harness schema](../../../fruitfly_agent/run/configuration/README.md) | YAML example, validation, and persistence |
| [Run](../../../fruitfly_agent/run/README.md) | CLI, assembly, artifacts, and recovery |
