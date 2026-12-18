# Data Model

[Up: Core](../README.md)

Shared message, context, and runtime values. This module performs no I/O and implements no algorithms.

| File | Defines |
|---|---|
| [messages.py](messages.py) | User, assistant, and tool messages; content blocks; usage; loop results |
| [media.py](media.py) | `UserContent`, bounded submission validation, image container checks, byte decoding and safe display labels |
| [context.py](context.py) | `ContextSnapshot`, `ContextDecision`, `ContextItem` and passive `ContextActivity` values |
| [runtime.py](runtime.py) | Loop context, Provider request views, and callback results |
| [__init__.py](__init__.py) | Public exports |

| Rule | Meaning |
|---|---|
| [media_capabilities.py](media_capabilities.py) | Immutable MIME sets, input limits, metadata, inline Base64 and SHA-256 resource references. A reference grants no access. |
| Mixed records | User and tool messages preserve ordered text, images, audio and video. Structured blocks require a source and matching metadata. Legacy flat image and audio records remain readable. Fresh timed attachments require bounded inline content and duration. Session grants are checked by the host. |
| Message serialization | Used by [Session](../session/README.md); field changes require compatibility tests. |
| Context decisions | Proposals committed by Core, not by algorithms. |
| Optional cancellation signal | Run-local `asyncio.Event`, default `None`; not persisted or restored. |
| Algorithm state | Owned by its Lab implementation or explicit artifacts. |
| `LoopDiagnostics` | Optional immutable terminal facts on `AgentLoopResult`; counts and termination, not quality or verification |
| `AgentToolResult.is_error` | Defaults false; `.error(...)` sets true and Core preserves it |
| `AssistantMessage.provider_state` | Optional finite JSON continuation; Core stores it, Providers validate and interpret it; omitted from repr and text summaries |
| `AssistantMessage.continue_turn` | Explicit non-final response; Core requests continuation within its bounded policy |
| `Usage.reasoning_tokens` | Optional output-token subset; never added again to total_tokens; missing means unknown |

No module-specific environment variables or installation steps.

```bash
.venv/bin/python -m unittest tests.core.test_data_model tests.core.test_session -v
```
