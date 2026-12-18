# Measure request budgets

[Up: Context Manager](../README.md)

Catalog installs one shared `MeasurementService` automatically. It serves final
request capacity checks, reduction, tool/image estimates and auxiliary budgets.
Core owns the measurement contracts and capacity rule; Lab owns the estimator.
[registration.py](registration.py) assembles the service without a selectable
component or Improvement target. Embeddings can inject a meter directly.

| Result | Meaning |
|---|---|
| `exact` | A declared Provider count endpoint measured the encoded request. |
| `tokenizer` | Reserved contract quality for an injected complete tokenizer; no built-in tokenizer claims it. |
| `heuristic` | [Text/image estimator](methods/heuristic/README.md), explicit framing uncertainty and margin. |
| `unknown` | No usable measurement; cannot pass preflight. |

Core measures after request hooks and transformations, checks again after
reduction hooks, and refuses an over-budget main request. The condition is
`input_tokens + effective_output_reserve + margin <= context_window`. Output
allowance is capped by the actual Provider; hidden tools do not consume input.
Tool-result images count just like user images. Replay state is included in
request identity and marked uncertain in heuristic results.

Providers may expose `input_estimation_messages(view)` for the actual portable
media projection. Chat encoding and measurement share the same attributed media
observation projection, including its extra text and framing. Transparent budget
wrappers forward this port. Estimates remain heuristic; image and audio token counts are
model-specific and protocol overhead remains uncertain.

`provider_count=false` is the offline default. When enabled, native OpenAI
Responses with explicit `service: openai` shares the request encoder with
`responses.input_tokens.count`. Generic proxies and Chat Completions do not
inherit that endpoint. Unsupported/failing counting falls back with heuristic
quality; `strict=true` instead requires exact counting and fails closed.
Counting has a separate timeout and cancellation check; an unconfirmed
cancellation is terminal. A bounded cache uses Provider request identity,
including options, tools, replay and output settings. Counting is a network
operation, separate from model generation allowances; remote costs are not
inferred. No real requests run in default tests.

The same service checks auxiliary requests when a reduction installer receives it.
Auxiliary receipts calibrate their own Provider/model/options/tool scope; they do
not replace the main request occupancy.

Reported usage calibrates estimates upward within bounded Provider/model/options/tool/
continuation groups. Calibration never changes quality to exact. Responses input
already includes cache hits; Anthropic input occupancy adds separately reported
cache reads and creation. Missing usage remains unknown. Calibration is runtime
local and is not carried into independent candidates or Sessions.

`MeasurementConfig` is an internal service policy. Counting support, precision,
calibration and safety margins are outside model edit grants.
Heuristics may undercount unfamiliar encodings; Provider overflow recovery
remains necessary. Exact counting does not prove content quality.

```bash
.venv/bin/python -m unittest tests.lab.test_context_measurement tests.providers.test_token_counting -v
```

`MeasurementService.new_scope()` preserves its fixed policy and resets calibration,
request observations and exact-count caches. Independent Agent role invocations
use this entry through `new_measurement_scope`. Registered candidate backends
must likewise reset measurement state between independent trials. Custom
meters may provide the same method; otherwise their initial object state is copied.
These lifecycle operations do not add a configuration or optimization target.

Core uses the same occupancy, including margin, for
[shared reduction thresholds](../budget/README.md). Direct Core callers
must provide a meter; ordinary Lab assembly and independent role runners supply
one. Missing/unknown measurement cannot authorize a main request.

## Measure account connections

Connection capabilities, rather than the service hostname, determine whether
exact counting is supported. Account routes currently use marked heuristic
measurement; strict counting rejects them. A provider that cannot enforce a
requested output limit reserves its confirmed model maximum, including for
auxiliary roles. Token refresh does not reset account identity or reduce this
reservation. Model-directory refresh changes no active budgets. See
[subscription request policies](../../../providers/connections/README.md#preserve-harness-behavior).
