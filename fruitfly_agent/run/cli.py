"""Thin CLI bootstrap for the interactive-first FruitFlyAgent application."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import replace
import json
from hashlib import sha256
import os
from pathlib import Path
import sys
from typing import Any

from fruitfly_agent.core.errors import SessionCorruptError
from fruitfly_agent.interactive import AgentApplication, TerminalConfigurationFrontend, TerminalFrontend, TerminalRenderer
from fruitfly_agent.interactive.terminal import transient_screen
from fruitfly_agent.interactive.terminal.features.startup import TerminalStartupFrontend
from fruitfly_agent.interactive.contracts.runtime import RuntimeCleanupError
from fruitfly_agent.interactive.terminal.io.live import InputInterrupted
from fruitfly_agent.interactive.terminal.io.controls import InputEnded
from fruitfly_agent.run.startup import describe_startup
from fruitfly_agent.providers.config import load_env
from fruitfly_agent.run.configuration.paths import DailyConfigurationPaths
from fruitfly_agent.run.configuration.project_instructions import DEFAULT_INSTRUCTION_BYTES, ProjectInstructionPolicy

from fruitfly_agent.run.extensions import load_extensions
from fruitfly_agent.run.application import RunApplicationFactory, resolve_session_path as _resolve_path
from fruitfly_agent.lab.catalog import PermissionPolicy
from fruitfly_agent.providers.registry import default_registry
from fruitfly_agent.run.runtime.usage import ModelUsage, ObservedProviderRegistry
from fruitfly_agent.core.data_model import TextBlock
from fruitfly_agent.core.data_model.media import UserContent
from fruitfly_agent.interactive.terminal.features.tool_services.approval import approve_start
from fruitfly_agent.interactive.contracts.tool_services import ToolServiceStartPlan


class ConfigurationLoadError(ValueError):
    def __init__(self, path: Path, reason: str) -> None:
        self.path = path
        super().__init__(f"{path}: {reason}")


def _workspace_factory(args, cwd, config_override, *, single_task, unrestricted, execution_workspace=None):
    frozen = bool(getattr(args, 'system_bundle', None))
    paths = DailyConfigurationPaths.resolve(cwd, config_override, personal_root=Path.home() / ".fruitfly")
    if config_override and not frozen and not Path(config_override).is_relative_to((Path.home() / '.fruitfly').resolve()):
        raise ValueError('daily --config must be inside ~/.fruitfly; use --system-bundle for frozen execution')
    if execution_workspace is not None:
        paths = paths.remote(cwd, execution_workspace.identity)
    environment = {**load_env(paths.secrets), **os.environ}
    if 'FRUITFLY_MAX_MODEL_CALLS' in environment:
        raise ValueError('FRUITFLY_MAX_MODEL_CALLS is unsupported; use stage times')
    usage_path=environment.get('FRUITFLY_MODEL_USAGE_PATH')
    access_path = environment.get('FRUITFLY_MODEL_ACCESS_FILE')
    from fruitfly_agent.runtime_spec.profiles import inspect_harness_sources, load_harness_config
    config_source = paths.config
    try:
        read_config = load_harness_config if single_task or frozen else inspect_harness_sources
        selected = read_config(config_source).select(args.profile) if config_source.is_file() else None
    except (ValueError, OSError) as exc:
        raise ConfigurationLoadError(config_source, str(exc)) from exc
    declared = selected.extensions if selected is not None else ()
    registry: Any
    if access_path:
        from fruitfly_agent.providers.gateway.access import access_registry
        from fruitfly_agent.run.runtime.network import runtime_routes, select_model_route
        options = None
        if selected is not None:
            default_route, routes, _ = runtime_routes(config_source, selected)
            options = lambda spec: select_model_route(spec, default_route, routes).client_options(environment)
        base_registry = access_registry(Path(access_path), network_options=options)
        registry = ObservedProviderRegistry(base_registry, ModelUsage(receipt=usage_path)) if usage_path else base_registry
    else:
        registry = ObservedProviderRegistry(default_registry(), ModelUsage(receipt=usage_path), route_builtin=True) if usage_path else None
    extensions = load_extensions((*declared, *(getattr(args, 'extension', []) or [])), workspace=cwd)
    factory = RunApplicationFactory(
        cwd=cwd, environment=environment, config_path=config_override,
        profile_id=args.profile, allow_incomplete=not single_task,
        permission_policy=PermissionPolicy.unrestricted(cwd) if unrestricted else None,
        provider_registry=registry,
        tool_service_startup_approval=approve_start,
        extensions=extensions if extensions.registrations else None,
        retained_state_enabled=not single_task,
        use_project_instructions=not frozen,
        instruction_policy=ProjectInstructionPolicy(
            getattr(args, 'project_instructions_bytes', DEFAULT_INSTRUCTION_BYTES),
            getattr(args, 'strict_project_instructions', False)),
        daily_paths=paths if not frozen else None,
        user_root=paths.workspace_memory_host if not frozen else None,
        execution_workspace=execution_workspace,
    )
    return factory, extensions, paths


def _report_project_instructions(application: AgentApplication) -> None:
    guidance = application.runtime_manifest.get('harness', {}).get('project_instructions', {})
    if notice := guidance.get('notice'):
        print(f'warning: {notice} Use --project-instructions-bytes to increase the budget.', file=sys.stderr)


async def run_cli(args: argparse.Namespace) -> int:
    cwd = Path(args.cwd).resolve() if args.cwd else Path.cwd().resolve()
    application: AgentApplication | None = None
    try:
        attachments = getattr(args, 'attachments', None) or [('--image', p) for p in (getattr(args, 'image', None) or [])]
        single_task = bool(args.task or attachments)
        configure = getattr(args, 'configure', False)
        if configure and single_task:
            raise ValueError('--configure requires interactive mode; omit the task, --attach and --image')
        if args.approve_tools and (not single_task or args.resume):
            raise ValueError("--approve-tools requires a new non-interactive task")
        unrestricted = getattr(args, "unrestricted", False)
        if unrestricted and (not single_task or args.resume or args.approve_tools):
            raise ValueError("--unrestricted requires a fresh non-interactive task and conflicts with --approve-tools")
        bundle = getattr(args, 'system_bundle', None)
        if bundle and (args.config or not single_task or args.resume or configure):
            raise ValueError('--system-bundle requires a fresh non-interactive task and conflicts with --config')
        config_override = str((cwd / Path(args.config).expanduser()).resolve()) if args.config else None
        if bundle:
            from fruitfly_agent.run.configuration.bundle import validate_system_bundle
            config_override = str(validate_system_bundle(cwd / Path(bundle).expanduser()))

        def open_workspace(directory, execution_workspace=None):
            return _workspace_factory(args, directory, config_override, single_task=single_task,
                                      unrestricted=unrestricted, execution_workspace=execution_workspace)

        while True:
            try:
                factory, _, paths = open_workspace(cwd)
                break
            except ConfigurationLoadError as exc:
                if single_task:
                    raise
                with transient_screen(sys.stdin, sys.stdout):
                    if not TerminalStartupFrontend().recover_configuration(str(exc)):
                        return 2
        if not single_task:
            application = await _start_interactive(args, factory, cwd, open_workspace=open_workspace)
            if application is None:
                return 0
        else:
            factory.prepare_workspace_storage()
            session_path = resolve_session_path(args, cwd, state_root=paths.workspace_state if not bundle else None)
            application = AgentApplication(factory)
        if args.approve_tools:
            async def approve_tool(prompt):
                return "once"
            application.set_authorization_handler(approve_tool)
        if single_task:
            await application.start(resume=bool(args.resume), session_path=session_path)
        _report_project_instructions(application)
        if args.resume and single_task:
            print(
                f"[resumed {application.status.message_count} messages "
                f"from {session_path}]"
            )
        if single_task:
            content: UserContent = args.task
            if attachments:
                content = [TextBlock(args.task)] if args.task else []
                for option, path in attachments:
                    block = application.load_attachment(path)
                    if option == "--image" and block.type != "image":
                        raise ValueError("--image requires an image file")
                    content.append(block)
            application.validate_input(content)
            renderer = TerminalRenderer(sys.stdout)
            event_stream = None
            event_stream_path = os.environ.get("FRUITFLY_EVENT_STREAM_PATH")
            if event_stream_path:
                event_path = Path(event_stream_path)
                event_path.parent.mkdir(parents=True, exist_ok=True)
                descriptor = os.open(
                    event_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                )
                event_stream = os.fdopen(descriptor, "w", encoding="utf-8")

            async def render_and_forward(event):
                if event_stream is not None:
                    event_stream.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
                    event_stream.flush()
                await renderer.render(event)

            application.set_event_sink(render_and_forward)
            try:
                result = await application.submit(content)
                return 1 if result.is_error else 0
            finally:
                await renderer.close()
                if event_stream is not None:
                    event_stream.close()

        from fruitfly_agent.interactive.terminal.bindings import TerminalBindings
        from .runtime.clipboard import read_clipboard_image
        async def activate_workspace(new_factory):
            extensions = new_factory.extensions
            entries = extensions.command_entries() if extensions is not None else {}
            publish_commands = frontend.commands.prepare_group('extensions', entries)
            await application.replace_factory(new_factory, preserve_session=False)
            publish_commands()
            _report_project_instructions(application)

        async def change_directory(path):
            status = application.status
            current = status.execution_environment
            if path is None:
                return current.working_directory if current else status.working_directory
            remote = await application.resolve_execution_workspace(path)
            if remote is not None:
                if current is None or remote.directory != current.working_directory:
                    new_factory, _, _ = open_workspace(Path(status.working_directory), remote)
                    await activate_workspace(new_factory)
                return remote.directory
            target = _resolve_directory(path, Path(status.working_directory))
            if target != Path(status.working_directory):
                new_factory, _, _ = open_workspace(target)
                await activate_workspace(new_factory)
            return str(target)

        frontend = TerminalFrontend(application, bindings=replace(
            TerminalBindings.from_session(application), clipboard_image=read_clipboard_image,
            change_directory=change_directory))
        if getattr(application.runtime_factory, 'extensions', None) is not None:
            from fruitfly_agent.run.extensions.commands import bind_extension_commands
            bind_extension_commands(frontend.commands, application, application.runtime_factory)
        return await frontend.run()
    except (ValueError, OSError, RuntimeError, SessionCorruptError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        if application is not None:
            try:
                await application.close()
            except Exception as exc:  # cleanup must not crash the CLI process
                print(f"warning: {exc}", file=sys.stderr)


def _resolve_directory(path: str, base: Path) -> Path:
    directory = (base / Path(path).expanduser()).resolve()
    if not directory.is_dir():
        raise ValueError(f'directory does not exist: {directory}')
    return directory


def resolve_session_path(args: argparse.Namespace, cwd: Path, *, state_root: Path | None = None) -> Path:
    """Compatibility wrapper around the application factory's path policy."""

    return _resolve_path(
        cwd=cwd,
        session_path=args.session,
        resume=bool(args.resume),
        state_root=state_root,
    )


async def _start_interactive(args: argparse.Namespace, factory: RunApplicationFactory,
                             cwd: Path, *, open_workspace=None) -> AgentApplication | None:
    notice = ''
    configure = getattr(args, 'configure', False)
    automatic_start = not configure and sys.stdin.isatty() and sys.stdout.isatty()
    from .storage.projects import ProjectStore
    from .adapters.projects import ProjectService
    from fruitfly_agent.interactive.terminal.features.startup.projects import choose
    from fruitfly_agent.interactive.contracts.projects import ProjectEntry
    projects = ProjectService(ProjectStore(Path.home() / '.fruitfly/projects'))
    pending_project = None
    selected_local_project = False
    with transient_screen(sys.stdin, sys.stdout):
        panel = TerminalStartupFrontend()
        async def start(application: AgentApplication, session_path: Path, *, bind_remote: bool) -> None:
            approval = factory.tool_service_startup_approval
            async def approve(plan: ToolServiceStartPlan) -> bool:
                if approval is None:
                    return False
                async with panel.lend_input():
                    return await approval(plan)
            factory.tool_service_startup_approval = approve
            try:
                await application.start(resume=bool(args.resume) and not bind_remote, session_path=session_path)
                if bind_remote:
                    remote = await application.resolve_execution_workspace(
                        pending_project.directory if pending_project else '.')
                    if remote is None:
                        raise ValueError('remote environment did not provide a workspace binding')
                    if pending_project and 'remote-' + remote.identity != pending_project.identity:
                        raise ValueError('SSH project identity differs from the selected project')
                    target, _, _ = open_workspace(cwd, remote)
                    target.tool_service_startup_approval = approve
                    fresh_path = None
                    if args.session and not args.resume:
                        fresh_path = (target.state_root / 'sessions' / args.session).resolve()
                    await application.replace_factory(target, preserve_session=False, session_path=fresh_path)
                    if args.resume:
                        if args.session:
                            path = (cwd / args.session).resolve()
                            if not path.is_relative_to(target.state_root / 'sessions'):
                                raise ValueError('remote session must belong to the active execution workspace')
                        else:
                            sessions = [item for item in application.resumable_sessions() if item.available]
                            if not sessions:
                                raise ValueError('no resumable session in the remote workspace')
                            path = Path(sessions[0].path)
                        await application.resume(path)
            finally:
                factory.tool_service_startup_approval = approval
        while True:
            if configure:
                try:
                    result = TerminalConfigurationFrontend(factory.configuration).run_for_startup()
                    if result.saved:
                        factory.reload_configuration()
                        notice = 'Configuration saved. Select Start session when ready.'
                except InputEnded:
                    return None
                except (KeyboardInterrupt, InputInterrupted):
                    notice = 'Configuration editor closed. Draft retained.'
                configure = False
            configuration_view = factory.configuration.snapshot()
            save_before_start = configuration_view.changed and not factory.read_only_configuration
            read_saved = getattr(factory.configuration, 'saved_snapshot', None)
            saved_view = read_saved() if save_before_start and read_saved is not None else None
            snapshot = describe_startup(configuration_view, catalog=factory.catalog,
                workspace=cwd, resume=bool(args.resume), session=args.session,
                configuration_path=str(factory.configuration.config_path))
            local_identity = sha256(str(cwd.resolve()).encode()).hexdigest()
            current_entry = next((item for item in projects.entries()
                if item.identity == (pending_project.identity if pending_project else local_identity)), None)
            project_label = current_entry.name if current_entry else cwd.name
            panel_snapshot = replace(snapshot, working_directory=project_label + ' · ' + (
                pending_project.directory if pending_project else str(cwd)),
                save_before_start=save_before_start,
                saved_model=(saved_view.model_profile or '') if saved_view and saved_view.ready else '',
                reload_available=not save_before_start and any(
                    problem.code in {'source_changed', 'invalid_profile_source', 'invalid_catalog'}
                    for problem in configuration_view.problems))
            # At most one automatic attempt. Recovery always requires an action.
            start_now = automatic_start and snapshot.ready
            automatic_start = False
            action = 'start' if start_now else panel.run(panel_snapshot, notice=notice)
            if action == 'exit':
                return None
            if action == 'configure':
                configure = True
                continue
            if action == 'reload':
                try:
                    factory.reload_configuration()
                    notice = 'Configuration reloaded.'
                except (OSError, TypeError, ValueError) as exc:
                    notice = f'Could not reload configuration: {exc}'
                continue
            if action == 'directory':
                try:
                    choice = choose(panel, projects)
                    if choice is None:
                        continue
                    if factory.configuration.snapshot().changed:
                        result = TerminalConfigurationFrontend(factory.configuration).run_for_startup()
                        if not result.saved and factory.configuration.snapshot().changed:
                            notice = 'Save or discard the draft before switching projects.'
                            continue
                    if isinstance(choice, ProjectEntry) and choice.kind == 'remote':
                        if not choice.directory:
                            entered = panel.read_directory()
                            if not entered:
                                continue
                            choice = replace(choice, directory=entered)
                        pending_project = choice
                        selected_local_project = False
                        notice = 'SSH project selected. Start will verify its identity.'
                        continue
                    if isinstance(choice, ProjectEntry) and choice.problem:
                        notice = choice.problem
                        continue
                    entered = choice.directory if isinstance(choice, ProjectEntry) else choice
                    if entered and open_workspace is not None:
                        target = _resolve_directory(entered, cwd)
                        factory, _, _ = open_workspace(target)
                        cwd = target
                        pending_project = None
                        selected_local_project = True
                        notice = f'Working directory set to {cwd}'
                except (ValueError, OSError, RuntimeError) as exc:
                    notice = f'Directory switch failed: {exc}'
                except (KeyboardInterrupt, InputInterrupted, InputEnded):
                    notice = 'Directory selection cancelled.'
                continue
            application = None
            started = False
            try:
                prepare_storage = getattr(factory, 'prepare_workspace_storage', None)
                if prepare_storage is not None:
                    prepare_storage()
                # Starting also persists a synthesized first-run baseline.
                if action == 'start' and save_before_start:
                    saved = factory.configuration.save()
                    if not saved.saved:
                        raise ValueError(saved.message)
                    factory.reload_configuration()
                if action == 'start_saved' and saved_view is not None:
                    snapshot = describe_startup(saved_view, catalog=factory.catalog, workspace=cwd,
                        resume=bool(args.resume), session=args.session)
                if selected_local_project and snapshot.remote_execution:
                    raise ValueError('Select a local execution configuration before opening this project')
                if pending_project and not snapshot.remote_execution:
                    raise ValueError('Select an SSH execution configuration before opening this project')
                bind_remote = snapshot.remote_execution and open_workspace is not None
                if bind_remote and args.session and args.resume:
                    from fruitfly_agent.core.session import Session
                    from .runtime.recovery import session_manifests
                    history = Session.inspect((cwd / args.session).resolve())
                    session_manifests(history)
                    if history.locked or not history.canonical_messages():
                        raise ValueError('the selected session is locked or empty')
                if (args.resume or args.session) and not bind_remote:
                    session_path = resolve_session_path(args, cwd, state_root=getattr(factory, 'state_root', None))
                else:
                    session_path = factory.new_session_path()
                application = AgentApplication(factory)
                task = asyncio.create_task(start(application, session_path, bind_remote=bind_remote))
                if await panel.wait_for_start(task, environment=snapshot.environment):
                    started = True
                    return application
                notice = 'Startup cancelled. No session was activated.'
            except RuntimeCleanupError:
                raise
            except (ValueError, OSError, RuntimeError, SessionCorruptError) as exc:
                notice = f'Startup failed: {exc}'
            finally:
                # Application.start retires failed handles; close also covers cancellation
                # just after activation but before the waiting frontend returns.
                if application is not None and not started:
                    await application.close()


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fruitfly-agent",
        description="interactive-first agent harness",
    )
    parser.add_argument('--extension', action='append', default=[], metavar='SOURCE',
                        help='load a trusted local Python extension or entrypoint:NAME; repeat for multiple sources')
    parser.add_argument(
        "task",
        nargs="?",
        default="",
        help="task to run; omit task, --attach and --image to enter interactive mode",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="resume the latest non-empty session, or select a path with --session",
    )
    parser.add_argument('--configure', action='store_true',
                        help='edit configuration before returning to the startup panel')
    parser.add_argument("--approve-tools", action="store_true",
                        help="approve tool confirmation requests for a new task in a trusted isolated environment")
    parser.add_argument("--unrestricted", action="store_true",
                        help="disable application tool permission checks for a fresh task in an externally isolated environment")
    parser.add_argument("--cwd", default=None, help="working directory")
    parser.add_argument('--project-instructions-bytes', type=int, default=DEFAULT_INSTRUCTION_BYTES,
                        metavar='N', help='AGENTS.md prompt budget in UTF-8 bytes (default %(default)s)')
    parser.add_argument('--strict-project-instructions', action='store_true',
                        help='reject AGENTS.md above the prompt budget instead of truncating it')
    class AttachmentAction(argparse.Action):
        def __call__(self, parser, namespace, values, option_string=None):
            namespace.attachments = [*namespace.attachments, (option_string, values)]

    parser.set_defaults(attachments=[])
    parser.add_argument('--attach', action=AttachmentAction, metavar='PATH',
                        help='attach local media in argument order, repeat for multiple files')
    parser.add_argument('--image', action=AttachmentAction, metavar='PATH',
                        help='attach a local PNG/JPEG/GIF/WebP image; repeat for multiple images; paths resolve from --cwd')
    parser.add_argument(
        "--session",
        default=None,
        help="session jsonl path; new runs otherwise create a timestamped path",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="settings file inside ~/.fruitfly (default: ~/.fruitfly/config.yaml)",
    )
    parser.add_argument("--system-bundle", metavar="DIR", help="execute a complete frozen system without personal content discovery")
    parser.add_argument(
        "--profile",
        default=None,
        help="named runtime profile from the settings file",
    )
    return parser


def main() -> None:
    args = create_parser().parse_args()
    try:
        sys.exit(asyncio.run(run_cli(args)))
    except KeyboardInterrupt:
        print("\n[interrupted]")
        sys.exit(130)


__all__ = ["create_parser", "resolve_session_path", "run_cli", "main"]
