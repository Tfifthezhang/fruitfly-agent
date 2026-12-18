<p align="center">
  <img src="assets/logo.svg" alt="FruitFlyAgent fruit-fly logo" width="144" height="144">
</p>
<p align="center">
  <img src="https://img.shields.io/badge/version-0.1-cc9046?style=flat-square" alt="Version 0.1">
  <img src="https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square" alt="Python 3.11 or newer">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-587f62?style=flat-square" alt="MIT license"></a>
</p>

# FruitFlyAgent

[Get started](GETTING_STARTED.md) · [Configure](CONFIGURATION.md) · [Use the terminal](fruitfly_agent/interactive/terminal/COMMANDS.md) · [Build an algorithm](fruitfly_agent/lab/README.md#develop-an-algorithm) · [Run an experiment](examples/experiments/README.md)

FruitFlyAgent is an interactive Python Agent harness. Use it to work with a
model and tools, replace an algorithm, or compare candidate changes on a fixed
set of tasks. The terminal and experiments share the same runtime configuration.
Benchmark support is optional.

| At a glance | Details |
|---|---|
| Version | 0.1 |
| Runtime | Python 3.11+ on macOS or Linux |
| Model APIs | Responses, Chat Completions and Messages |
| Tools | Local or SSH execution, optional MCP services and managed subagents |
| License | [MIT](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) |

## Quickstart

Install from a source checkout. Installation may download packages.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m examples.extensions.offline_guidance
```

The offline example uses a fixed Provider. Expect
`Offline response: example-guidance is active.`

To use your own model, run `.venv/bin/python -m fruitfly_agent --configure`.
Choose **Model → Add model…**, select API or Subscription access and review the
settings. Choose **Save and return**, then **Start session**. Later, a configured
terminal opens chat directly with `.venv/bin/python -m fruitfly_agent`.

Account authorization and directory refresh can contact the service. Model
requests may incur charges. Local tools run with your user permissions.
Review the [first session guide](GETTING_STARTED.md) before approving commands.

## Work in the terminal

| Task | Command or guide |
|---|---|
| Inspect the current model, workspace and tools | `/status` |
| Change the runtime or switch models | `/config` or `/model [ALIAS]` |
| Check remaining input capacity | `/context` |
| Start fresh or continue saved work | `/new` or `/resume` |
| Inspect delegated work | `/tasks` and [Subagents](fruitfly_agent/lab/agents/subagent/README.md) |
| Read audio with a compatible Chat model | [Audio input](fruitfly_agent/providers/PROVIDER_GUIDE.md#send-audio-from-file-reads) |
| Attach local images, audio and video | [Media input](fruitfly_agent/run/README.md#submit-images) |
| Choose the tool environment | [SSH](fruitfly_agent/lab/environment/methods/remote/README.md) · [MCP tools](fruitfly_agent/lab/mcp/README.md) |
| Add knowledge, memory or Skills | [Context manager](fruitfly_agent/lab/context_manager/README.md) |

## Compare changes

A profile names the Agent's behavior **H**, retained state **S** and
improvement policies **I**. Each component owner declares its defaults and
editable fields. An experiment grants permission to change specific fields in
an isolated candidate. [Configuration](CONFIGURATION.md) explains the file layout.

| Goal | Start here |
|---|---|
| Prepare evidence and propose a change | [Improvement](fruitfly_agent/lab/improvement/README.md) · [Grouping example](examples/experiments/grouping/README.md) |
| Run one explicitly selected stage | [Experiment CLI](fruitfly_agent/experiments/README.md) |
| Review verified candidates for adoption | [Improvement host](fruitfly_agent/run/improvement/README.md) |
| Evolve a version through an injected host | [RSI](fruitfly_agent/lab/rsi/README.md) |
| Run a fixed Agent on a benchmark | [Eval](fruitfly_eval/README.md) · [Remote Linux walkthrough](examples/experiments/TB4_SERVER.md) |

Each `improvement step` runs one stage. Execution requires a registered task
backend. Selecting an output confers no verification or activation authority.
Ordinary chat creates no training tasks. Offline checks establish behavior
only. Benchmark and model runs can incur costs.

## Project layout

| Directory | Responsibility |
|---|---|
| [fruitfly_agent/](fruitfly_agent/README.md) | Runtime architecture and module entry points |
| [fruitfly_eval/](fruitfly_eval/README.md) | Optional benchmark execution and reports |
| [examples/](examples/README.md) | Runnable extensions and task packs |
| [tests/](tests/README.md) | Offline contracts, architecture and behavior checks |
| [AGENTS.md](AGENTS.md) | Engineering rules for AI-assisted development |

## Contribute

Read the [architecture](fruitfly_agent/README.md), the affected module guide and
[Contributing](CONTRIBUTING.md). Keep algorithm decisions in Lab and lifecycle
in Application. Update public behavior, tests and documentation together.

```bash
.venv/bin/python -m unittest discover -s tests -t .
```

## License

FruitFlyAgent is released under the [MIT License](LICENSE). See [Third-party notices](THIRD_PARTY_NOTICES.md) for attribution and upstream licenses.

## Acknowledgments

The project takes its name from Thomas Hunt Morgan's fruit-fly research.

| Source | Contribution |
|---|---|
| [Pi](https://github.com/earendil-works/pi) | Runtime design and adapted Agent loop, Session, and tool infrastructure. Code attribution and the upstream license are recorded in [Third-party notices](THIRD_PARTY_NOTICES.md). |
| [Harness²](https://arxiv.org/abs/2610.14224) | Role-separated candidate editing, comparison and attributed experience. [Implemented scope](fruitfly_agent/lab/improvement/README.md). |
| [Prime Agent](https://github.com/PrimeIntellect-ai/prime-agent) | Inspiration for externalizing context into a programmable Python environment. See [Programmatic context](fruitfly_agent/lab/context_manager/externalization/methods/programmatic_context/README.md). |
| [Learn Claude Code](https://github.com/shareAI-lab/learn-claude-code) and the user-supplied `learning harness/compact` reference | Inspiration for cheap previews before history summaries and structured continuity sections. [Implemented scope](fruitfly_agent/lab/context_manager/reduction/methods/layered_compaction/README.md). |

Research sources and the scope of each adaptation are documented in the corresponding algorithm modules.
