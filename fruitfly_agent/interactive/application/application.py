"""Frontend-neutral application lifecycle above one or more runtime sessions."""

from __future__ import annotations

import asyncio
from collections import deque
import copy
import math
from dataclasses import replace
from enum import StrEnum
from inspect import isawaitable
from pathlib import Path
from typing import Any, Mapping

from fruitfly_agent.core.observation import (ObservationContext, OperationScope, bind_observation, current_observation, operation, start_operation)
from fruitfly_agent.core.data_model import AgentLoopResult, ImageBlock
from fruitfly_agent.core.data_model.media import UserContent, normalize_input

from fruitfly_agent.interactive.contracts.configuration import ConfigurationController
from fruitfly_agent.interactive.contracts.events import EventSink
from fruitfly_agent.interactive.contracts.events import InteractiveEvent
from fruitfly_agent.interactive.contracts.models import (
    ConversationMessage,
    InteractiveStatus,
    ResumableSession,
)
from fruitfly_agent.interactive.contracts.runtime import RuntimeFactory, RuntimeHandle
from fruitfly_agent.interactive.contracts.improvement import (
    ImprovementService,
    ImprovementPreview,
    ImprovementProgress,
    ComponentImprovementClient,
)
from fruitfly_agent.interactive.contracts.candidates import CandidateView, CandidateService
from fruitfly_agent.interactive.contracts.task_packs import TaskPackService
from fruitfly_agent.interactive.contracts.experience import ExperienceReviewClient
from fruitfly_agent.interactive.session.materials import TaskMaterials


class ApplicationState(StrEnum):
    STARTING = "starting"
    IDLE = "idle"
    RUNNING = "running"
    IMPROVING = "improving"
    REBUILDING = "rebuilding"
    RESUMING = "resuming"
    CLOSING = "closing"
    CLOSED = "closed"


class AgentApplication:
    """Own runtime rebuilds and serialize user work independently of a frontend."""

    def __init__(self, factory: RuntimeFactory, *, shutdown_timeout: float = 10.0) -> None:
        if isinstance(shutdown_timeout, bool) or not math.isfinite(shutdown_timeout) or shutdown_timeout <= 0:
            raise ValueError("shutdown_timeout must be finite and positive")
        self._shutdown_timeout = shutdown_timeout
        self._factory = factory
        self._handle: RuntimeHandle | None = None
        self._state = ApplicationState.CLOSED
        self._submission_lock = asyncio.Lock()
        self._pending: deque[tuple[UserContent, OperationScope]] = deque()
        self._worker: asyncio.Task[None] | None = None
        self._maintenance_task: asyncio.Task[None] | None = None
        self._maintenance_requested = False
        self._retained_refresh_error = ''
        self._event_sink: EventSink | None = None
        self._authorization_enabled = False
        self._authorization_handler = None
        self._last_result: AgentLoopResult | None = None
        self._last_error: BaseException | None = None
        self._materials = TaskMaterials(
            service=self._task_pack_service,
            items=lambda: self._require_handle().session.canonical_items(),
            session_path=lambda: self.status.session_path,
            manifest=lambda: self.runtime_manifest,
        )

    @property
    def state(self) -> ApplicationState:
        return self._state

    @property
    def running(self) -> bool:
        return self._state == ApplicationState.RUNNING

    @property
    def configuration(self) -> ConfigurationController:
        return self._factory.configuration

    @property
    def runtime_factory(self) -> RuntimeFactory:
        return self._factory

    @property
    def runtime_manifest(self) -> Mapping[str, Any]:
        """Return a read-only snapshot suitable for an external consumer."""

        return copy.deepcopy(dict(self._require_handle().manifest))

    @property
    def status(self) -> InteractiveStatus:
        handle = self._require_handle()
        prompt = handle.manifest.get("base_prompt", {})
        response = handle.execution_environment_response
        if response is not None:
            observed = response()
            if observed > handle.execution_environment_last_response:
                handle.execution_environment_last_response = observed
                handle.execution_environment_observation = 'Verified · ' + observed
        return replace(
            self._require_handle().session.status,
            application_state=self._state.value,
            model_profile=str(handle.manifest.get('model_profile', '')),
            execution_environment_observation=getattr(self._require_handle(), "execution_environment_observation", ""),
            pending_count=len(self._pending),
            improvement_available=isinstance(self._require_handle().improvement, ComponentImprovementClient),
            prompt_label=str(prompt.get("label", "")),
            prompt_hash=str(prompt.get("content_hash", "")),
            permission_grants=self.authorization.status()['grants'] if self.authorization is not None else 0,
            local_execution_approved=self.authorization.status()['local_execution'] if self.authorization is not None else False,
            permission_pending=self.authorization.status()['pending'] if self.authorization is not None else '',
            permission_read_roots=tuple(self._require_handle().manifest.get('permissions', {}).get('read_roots', ())),
            permission_write_roots=tuple(self._require_handle().manifest.get('permissions', {}).get('write_roots', ())),
        )

    async def check_execution_environment(self) -> str:
        from datetime import datetime, timezone
        handle = self._require_handle()
        check = getattr(handle, 'execution_environment_check', None)
        if check is None or self._state != ApplicationState.IDLE or self._pending:
            return handle.execution_environment_observation
        result = await check()
        if handle is self._handle:
            timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
            handle.execution_environment_observation = f'{result} · {timestamp}'
            if result != 'Verified' and handle.execution_environment_last_response:
                handle.execution_environment_observation += ' · last response ' + handle.execution_environment_last_response
        return handle.execution_environment_observation

    async def resolve_execution_workspace(self, path: str):
        if not self._handle or self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError('finish active work before switching the execution directory')
        resolve = self._handle.execution_workspace_resolver
        return await resolve(path) if resolve is not None else None

    @property
    def operations(self):
        return self._require_handle().operations

    @property
    def attach_resource(self):
        return getattr(self._require_handle(), 'attach_resource', None)

    @property
    def task_progress(self):
        return getattr(self._require_handle(), "task_progress", None)

    @property
    def subagents(self):
        return self._require_handle().subagents

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    @property
    def last_result(self) -> AgentLoopResult | None:
        return self._last_result

    @property
    def last_error(self) -> BaseException | None:
        return self._last_error

    async def start(
        self,
        *,
        resume: bool = False,
        session_path: Path | None = None,
    ) -> None:
        if self._handle is not None:
            raise RuntimeError("application is already started")
        self._state = ApplicationState.STARTING
        handle: RuntimeHandle | None = None
        try:
            handle = await self._factory.open(
                resume=resume,
                session_path=session_path,
            )
            await handle.start()
            if handle.activate_callback is not None:
                handle.activate_callback()
        except BaseException:
            try:
                if handle is not None:
                    await handle.close()
            finally:
                self._state = ApplicationState.CLOSED
            raise
        self._handle = handle
        handle.session.set_event_sink(self._event_sink)
        if handle.authorization is not None:
            handle.authorization.available = self._authorization_enabled
            handle.authorization.handler = self._authorization_handler
        self._state = ApplicationState.IDLE

    @property
    def authorization(self):
        return self._handle.authorization if self._handle is not None else None

    def enable_authorization(self, enabled=True):
        self._authorization_enabled = bool(enabled)
        if self.authorization is not None:
            self.authorization.available = bool(enabled)
            if not enabled:
                self.authorization.clear()

    def set_authorization_handler(self, handler):
        self._authorization_handler = handler
        if self.authorization is not None:
            self.authorization.handler = handler

    def clear_authorizations(self):
        if self.authorization is not None:
            self.authorization.clear()

    def set_event_sink(self, sink: EventSink | None) -> None:
        self._event_sink = sink
        if self._handle is not None:
            self._handle.session.set_event_sink(sink)

    def trace(self, limit: int = 12) -> list[InteractiveEvent]:
        return self._require_handle().session.trace(limit)

    def conversation(self) -> tuple[ConversationMessage, ...]:
        """Return the active session's immutable canonical conversation view."""
        return self._require_handle().session.conversation()

    def resumable_sessions(self) -> tuple[ResumableSession, ...]:
        """Return persisted sessions and availability without transcript contents."""

        handle = self._require_handle()
        discover = getattr(self._factory, "resumable_sessions", None)
        if discover is None:
            raise RuntimeError("this runtime factory does not support session discovery")
        return discover(
            current_path=Path(handle.session.status.session_path),
        )

    def resumable_sessions_progress(self, on_update):
        """Optional progressive discovery; callbacks contain metadata only."""
        discover = getattr(self._factory, 'resumable_sessions_progress', None)
        if discover is None:
            sessions = self.resumable_sessions()
            on_update(sessions)
            return sessions
        return discover(current_path=Path(self._require_handle().session.status.session_path), on_update=on_update)

    def _check_submission_state(self, operation: str) -> None:
        if self._state not in {ApplicationState.IDLE, ApplicationState.RUNNING}:
            raise RuntimeError(f"cannot {operation} while application is {self._state}")

    def validate_input(self, prompt: UserContent) -> UserContent:
        content = normalize_input(prompt)
        validate = getattr(self._require_handle().session, 'validate_input', None)
        if callable(validate):
            validate(content)
        return content

    @property
    def attachments_available(self) -> bool:
        session = self._require_handle().session
        return bool(getattr(session, 'attachments_available', callable(getattr(session, 'load_attachment', None))))

    def load_attachment(self, path: str) -> ImageBlock:
        return self._require_handle().session.load_attachment(path)

    async def submit(self, prompt: UserContent) -> AgentLoopResult:
        prompt = self.validate_input(prompt)
        refresh = getattr(self._factory, 'prepare_retained_refresh', None)
        waits_for_maintenance = getattr(self._factory, 'refresh_requires_idle_maintenance', True)
        if (refresh is not None and self._state == ApplicationState.IDLE
                and (not waits_for_maintenance or self._maintenance_task is None or self._maintenance_task.done())):
            expected = str(self.runtime_manifest['digest'])
            try:
                candidate = await refresh(session_path=Path(self.status.session_path))
                if candidate is not None:
                    await self.activate_runtime(candidate, expected_manifest_digest=expected)
                self._retained_refresh_error = ''
            except Exception as exc:
                self._retained_refresh_error = type(exc).__name__ + ': ' + str(exc)
        context = self._observation_context()
        with bind_observation(context):
            with operation('application.queue_lock', origin='application'):
                await self._submission_lock.acquire()
            try:
                self._check_submission_state("submit")
                self._state = ApplicationState.RUNNING
                completed = False
                try:
                    result = await self._require_handle().session.submit(prompt)
                    self._last_result = result
                    completed = not result.is_error and result.stop_reason not in {'aborted', 'cancelled'}
                    return result
                finally:
                    maintenance = getattr(self._require_handle(), 'maintenance', None)
                    if maintenance is not None:
                        try:
                            maintenance.observe(completed=completed)
                        except Exception as exc:
                            self._last_error = exc
                    if self._state == ApplicationState.RUNNING:
                        self._state = ApplicationState.IDLE
                    self._schedule_maintenance()
            finally:
                self._submission_lock.release()

    def _observation_context(self) -> ObservationContext:
        return getattr(self._handle, 'observation_context', None) or current_observation()

    def _schedule_maintenance(self) -> None:
        service = getattr(self._handle, 'maintenance', None)
        if service is None or self._pending or self._state != ApplicationState.IDLE:
            return
        self._maintenance_requested = True
        if self._maintenance_task is not None and not self._maintenance_task.done():
            return

        async def run() -> None:
            while self._maintenance_requested:
                self._maintenance_requested = False
                if self._state != ApplicationState.IDLE or self._pending:
                    return
                await service.run()

        self._maintenance_task = asyncio.create_task(run())

    async def _stop_maintenance(self) -> None:
        self._maintenance_requested = False
        task = self._maintenance_task
        if task is None:
            return
        try:
            async with asyncio.timeout(self._shutdown_timeout / 2):
                await asyncio.shield(task)
        except TimeoutError:
            task.cancel()
        except asyncio.CancelledError:
            if not task.cancelled():
                raise
        except Exception as exc:
            self._last_error = exc
        async with asyncio.timeout(self._shutdown_timeout / 2):
            await asyncio.gather(task, return_exceptions=True)
        self._maintenance_task = None

    def retained_state(self, kind: str) -> dict[str, Any]:
        service = getattr(self._require_handle(), 'retained_state', None)
        state = service.describe(kind) if service is not None else {'entries': [], 'pending': []}
        state['refresh_error'] = self._retained_refresh_error
        return state

    def retained_document(self, kind: str, identity: str) -> str:
        service = getattr(self._require_handle(), 'retained_state', None)
        if service is None:
            raise ValueError('retained state is unavailable')
        return service.read_document(kind, identity)

    async def run_retained(self, kind: str = 'memory', operation_id: str | None = None) -> str:
        """Run owner-validated retained maintenance on explicit user request."""
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError('finish active work before running memory maintenance')
        if self._maintenance_is_running():
            raise RuntimeError('memory maintenance is already running')
        await self._stop_maintenance()
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError('finish active work before running memory maintenance')
        service = getattr(self._require_handle(), 'retained_state', None)
        if service is None:
            raise ValueError('retained state is unavailable')
        with bind_observation(self._observation_context()):
            return await service.run(kind, operation_id)

    def _maintenance_is_running(self) -> bool:
        task = self._maintenance_task
        service = getattr(self._handle, 'maintenance', None) if self._handle is not None else None
        return ((task is not None and not task.done()) or getattr(service, 'task', None) is not None)

    async def retained_action(self, identity: str, action: str) -> str:
        if self._maintenance_is_running():
            raise RuntimeError('memory maintenance is already running; wait for its batch to finish')
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError('finish active work before reviewing retained state')
        await self._stop_maintenance()
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError('finish active work before reviewing retained state')
        service = getattr(self._require_handle(), 'retained_state', None)
        if service is None:
            raise ValueError('retained state is unavailable')
        if action == 'commit':
            prepare = getattr(self._factory, 'prepare_retained_update', None)
            if prepare is None:
                raise ValueError('this host cannot prepare retained activation')
            expected = str(self.runtime_manifest['digest'])
            candidate = await prepare(identity, session_path=Path(self.status.session_path))
            await self.activate_runtime(candidate, expected_manifest_digest=expected)
            return 'committed'
        async with self._submission_lock:
            if self._state != ApplicationState.IDLE or self._pending:
                raise RuntimeError('finish active work before reviewing retained state')
            result = service.review(identity, action)
            if isawaitable(result):
                operation_task = asyncio.ensure_future(result)
                try:
                    result = await asyncio.shield(operation_task)
                except asyncio.CancelledError:
                    await asyncio.gather(operation_task, return_exceptions=True)
                    raise
        if action == 'retry':
            with bind_observation(self._observation_context()):
                result = await service.run('memory', identity)
            return 'retry authorized; maintenance ' + result
        return result

    def _clear_pending(self) -> None:
        while self._pending:
            _, observed = self._pending.popleft()
            observed.state = 'cancelled'
            observed.finish()

    def enqueue(self, prompt: UserContent) -> int:
        prompt = self.validate_input(prompt)
        self._check_submission_state("queue")
        with bind_observation(self._observation_context()):
            observed = start_operation('application.queue', origin='application')
        self._pending.append((prompt, observed))
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._drain_queue())
        return len(self._pending)

    def steer(self, prompt: UserContent) -> bool:
        return self._require_handle().session.steer(prompt)

    def cancel(self) -> bool:
        had_pending = bool(self._pending)
        if self._maintenance_task is not None and not self._maintenance_task.done():
            self._maintenance_task.cancel()
            had_pending = True
        self._clear_pending()
        return self._require_handle().session.cancel() or had_pending

    def _improvement_service(self) -> ImprovementService:
        service = self._require_handle().improvement
        if service is None:
            raise RuntimeError("this runtime has no improvement service")
        return service

    @property
    def task_packs_available(self) -> bool:
        return self._handle is not None and self._handle.task_packs is not None

    def _task_pack_service(self) -> TaskPackService:
        service = self._require_handle().task_packs
        if service is None:
            raise RuntimeError("task package service is unavailable")
        return service

    def task_packs(self):
        return self._task_pack_service().task_packs()

    def task_packs_for_target(self, target_id):
        service = self._task_pack_service()
        query = getattr(service, 'task_packs_for_target', None)
        return query(target_id) if query is not None else service.task_packs()

    def task_pack_holdout(self, pack_id):
        return self._task_pack_service().task_pack_holdout(pack_id)

    def correction_tasks(self):
        return self._materials.corrections()

    def save_training_task(self, task_id, pack_id, input, expected, **options):
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError("finish active work before saving a task")
        return self._materials.save(task_id, pack_id, input, expected, **options)

    def workflow_configuration(self):
        service = self._improvement_service()
        return service.workflow_configuration() if isinstance(service, ComponentImprovementClient) else None


    def improvement_targets(self):
        configuration = self.workflow_configuration()
        return configuration.components if configuration is not None else ()

    def improvement_history(self):
        query = getattr(self._improvement_service(), 'improvement_history', None)
        return query() if query is not None else ()

    def improvement_run_logs(self, run_id):
        query = getattr(self._improvement_service(), 'improvement_run_logs', None)
        return query(run_id) if query is not None else 'This host does not provide search logs.'

    def pending_experience(self):
        service = self._improvement_service()
        return service.pending_experience() if isinstance(service, ExperienceReviewClient) else ()

    def experience_action(self, job_id, action):
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError('finish active work before reviewing experience')
        service = self._improvement_service()
        if not isinstance(service, ExperienceReviewClient):
            raise RuntimeError('experience review is unavailable')
        return service.experience_action(job_id, action)





    def _candidate_service(self) -> CandidateService:
        service = self._require_handle().candidates
        if service is None:
            raise RuntimeError("this runtime has no candidate service")
        return service

    def candidates(self) -> tuple[CandidateView, ...]:
        service = self._require_handle().candidates
        return () if service is None else service.candidates()

    def candidate_notice(self) -> tuple[str, ...]:
        service = self._require_handle().candidates
        return () if service is None else service.candidate_notice()

    def acknowledge_candidate_notice(self, candidate_ids: tuple[str, ...]) -> None:
        self._candidate_service().acknowledge_candidate_notice(candidate_ids)

    def candidate_detail(self, candidate_id: str) -> tuple[CandidateView, str]:
        return self._candidate_service().candidate_detail(candidate_id)

    def candidate_action(self, candidate_id: str, action: str) -> CandidateView:
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError("finish active work before reviewing candidates")
        return self._candidate_service().candidate_action(self.runtime_manifest, candidate_id, action)

    async def adopt_candidate(self, candidate_id: str) -> CandidateView:
        """Prepare and activate a candidate as a fresh session atomically at the host boundary."""
        await self._stop_maintenance()
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError("finish active work before activating a candidate")
        if self._handle is None:
            raise RuntimeError("application is not started")
        service = self._require_handle().candidate_activation
        if service is None:
            raise RuntimeError("candidate activation is unavailable")
        candidate_view = next((item for item in self.candidates()
                               if item.candidate_id == candidate_id), None)
        if candidate_view is None:
            # History may reference a retained candidate outside the latest inbox.
            # Host preparation still validates scope, parent, binding and artifact.
            candidate_view, _ = self.candidate_detail(candidate_id)
        previous = self._handle
        expected = self.runtime_manifest.get("digest")
        self._state = ApplicationState.REBUILDING
        candidate = None
        try:
            async with self._submission_lock:
                if self._handle is not previous or self.runtime_manifest.get("digest") != expected:
                    raise RuntimeError("active runtime changed before candidate activation")
                candidate = await service.prepare_candidate(self.runtime_manifest, candidate_id)
                await self._prepare_handle(candidate)
                self._handle = candidate
        except BaseException:
            try:
                if candidate is not None:
                    await candidate.close()
            finally:
                self._state = ApplicationState.IDLE
            raise
        self._last_result = None
        self._last_error = None
        self._state = ApplicationState.IDLE
        await self._close_previous(previous)
        return replace(candidate_view, status="adopted")

    async def wait_until_idle(self) -> None:
        worker = self._worker
        if worker is not None:
            await asyncio.shield(worker)

    async def _quiesce(self) -> None:
        """Bound retirement waits without closing a still-active handle."""
        try:
            async with asyncio.timeout(self._shutdown_timeout):
                await self._stop_maintenance()
                await self.wait_until_idle()
                async with self._submission_lock:
                    pass
        except TimeoutError as exc:
            error = RuntimeError("active work did not stop before the shutdown deadline; runtime retained")
            self._last_error = error
            raise error from exc

    async def apply_configuration(self) -> None:
        """Apply the host's draft through assembly without changing conversation identity."""
        await self._stop_maintenance()
        if self._handle is None:
            raise RuntimeError("application is not started")
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError("finish or cancel active work before applying configuration")
        async with self._submission_lock:
            if self._state != ApplicationState.IDLE or self._pending:
                raise RuntimeError("finish or cancel active work before applying configuration")
            previous = self._handle
            self._state = ApplicationState.REBUILDING
            candidate: RuntimeHandle | None = None
            try:
                candidate = await self._factory.prepare_configuration(
                    session_path=Path(previous.session.status.session_path))
                await self._prepare_handle(candidate)
            except BaseException:
                try:
                    if candidate is not None:
                        await candidate.close()
                finally:
                    self._state = ApplicationState.IDLE
                raise
            self._handle = candidate
            self._last_result = None
            self._last_error = None
            await self._close_previous(previous)
            self._state = ApplicationState.IDLE

    async def replace_factory(self, factory: RuntimeFactory, *, preserve_session: bool = True,
                              session_path: Path | None = None) -> None:
        """Replace an idle host using the same checked runtime activation boundary."""
        await self._stop_maintenance()
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError('finish active work before replacing the runtime host')
        expected = self.runtime_manifest['digest']
        previous = self._require_handle()
        if preserve_session and session_path is not None:
            raise ValueError('an explicit session path requires a fresh session')
        path = (Path(previous.session.status.session_path) if preserve_session
                else session_path or factory.new_session_path())
        candidate = await factory.open(resume=preserve_session, session_path=path)
        await self._activate_runtime(candidate, expected_manifest_digest=expected, factory=factory,
                                     expected_handle=previous)

    async def rebuild(self, *, preserve_session: bool = False) -> None:
        """Replace the runtime; recover its Session only when explicitly selected."""

        if self._handle is None:
            raise RuntimeError("application is not started")
        if self._state == ApplicationState.IMPROVING:
            raise RuntimeError("cancel or finish improvement before rebuilding")
        self._state = ApplicationState.REBUILDING
        self._clear_pending()
        self.cancel()
        try:
            await self._quiesce()
        except BaseException:
            self._state = ApplicationState.RUNNING if self._require_handle().session.running else ApplicationState.IDLE
            raise
        # Queue workers use submit(), but an embedding host may call submit()
        # directly.  Serialize replacement with both paths so no live run can
        # retain resources from the handle being closed.
        async with self._submission_lock:
            previous = self._handle
            candidate: RuntimeHandle | None = None
            try:
                self._factory.reload_configuration()
                candidate = await self._factory.open(resume=preserve_session, session_path=(
                    Path(previous.session.status.session_path) if preserve_session
                    else self._factory.new_session_path()))
                await self._prepare_handle(candidate)
            except BaseException:
                try:
                    if candidate is not None:
                        await candidate.close()
                finally:
                    self._state = ApplicationState.IDLE
                raise
            self._handle = candidate
            self._last_result = None
            self._last_error = None
            await self._close_previous(previous)
            self._state = ApplicationState.IDLE

    async def resume(self, session_path: str | Path) -> None:
        """Replace an idle runtime with a successfully restored candidate."""
        await self._stop_maintenance()

        if self._handle is None:
            raise RuntimeError("application is not started")
        if self._state != ApplicationState.IDLE or self._pending:
            raise RuntimeError("finish or cancel active work before resuming a session")
        target = Path(session_path)
        current = Path(self._handle.session.status.session_path)
        if target.resolve() == current.resolve():
            raise ValueError("the requested session is already active")

        async with self._submission_lock:
            if self._state != ApplicationState.IDLE or self._pending:
                raise RuntimeError(
                    "finish or cancel active work before resuming a session"
                )
            previous = self._handle
            self._state = ApplicationState.RESUMING
            candidate: RuntimeHandle | None = None
            try:
                recover = getattr(self._factory, 'recover_workspace_session', None)
                if recover is not None:
                    candidate = await recover(target, previous.execution_workspace_resolver)
                else:
                    candidate = await self._factory.open(resume=True, session_path=target)
                await self._prepare_handle(candidate)
            except BaseException as exc:
                if candidate is not None:
                    try:
                        await candidate.close()
                    except BaseException:
                        pass
                self._state = ApplicationState.IDLE
                if isinstance(exc, Exception):
                    raise RuntimeError(f"could not restore session: {exc}") from exc
                raise

            self._handle = candidate
            self._last_result = None
            self._last_error = None
            self._state = ApplicationState.IDLE
            await self._close_previous(previous)

    async def activate_runtime(self, candidate: RuntimeHandle, *, expected_manifest_digest: str) -> None:
        await self._activate_runtime(candidate, expected_manifest_digest=expected_manifest_digest)

    async def _activate_runtime(self, candidate: RuntimeHandle, *, expected_manifest_digest: str,
                                factory: RuntimeFactory | None = None,
                                expected_handle: RuntimeHandle | None = None) -> None:
        """Consume a prepared handle; failure closes it and retains the incumbent.

        The injected host must bind/verify candidate content before preparing it.
        This method owns startup and the active-version conditional switch.
        """
        await self._stop_maintenance()
        if candidate is self._handle:
            raise ValueError("candidate must be a distinct prepared handle")
        switching = False
        try:
            if self._state != ApplicationState.IDLE or self._pending:
                raise RuntimeError("finish active work before activating a candidate")
            async with self._submission_lock:
                if self._state != ApplicationState.IDLE or self._pending or self.runtime_manifest.get("digest") != expected_manifest_digest:
                    raise ValueError("active runtime changed before candidate activation")
                previous = self._require_handle()
                if expected_handle is not None and previous is not expected_handle:
                    raise ValueError("active runtime changed before host replacement")
                self._state = ApplicationState.REBUILDING
                switching = True
                await self._prepare_handle(candidate)
                self._handle = candidate
                if factory is not None:
                    self._factory = factory
                    self._last_result = None
                    self._last_error = None
        except BaseException:
            try:
                await candidate.close()
            finally:
                if switching:
                    self._state = ApplicationState.IDLE
            raise
        await self._close_previous(previous)
        self._state = ApplicationState.IDLE

    async def _prepare_handle(self, handle: RuntimeHandle) -> None:
        """Start and bind a replacement before committing it as active."""
        await handle.start()
        handle.session.set_event_sink(self._event_sink)
        if handle.authorization is not None:
            handle.authorization.available = self._authorization_enabled
            handle.authorization.handler = self._authorization_handler
        if handle.activate_callback is not None:
            handle.activate_callback()

    async def _close_previous(self, handle: RuntimeHandle) -> None:
        """Keep a successful switch active when retiring the old runtime fails."""
        try:
            await handle.close()
        except BaseException as exc:
            self._last_error = exc

    async def close(self) -> None:
        if self._state == ApplicationState.CLOSED and self._handle is None:
            return
        if self._state == ApplicationState.IMPROVING:
            self.cancel()
        self._state = ApplicationState.CLOSING
        self._clear_pending()
        if self._handle is not None:
            self._handle.session.cancel()
        await self._quiesce()
        async with self._submission_lock:
            handle, self._handle = self._handle, None
            try:
                if handle is not None:
                    await handle.close()
            finally:
                self._state = ApplicationState.CLOSED

    async def health(self) -> dict[str, Any]:
        return await self._require_handle().health()

    async def _drain_queue(self) -> None:
        self._last_error = None
        while self._pending:
            prompt, observed = self._pending.popleft()
            observed.finish()
            try:
                await self.submit(prompt)
            except BaseException as exc:
                self._last_error = exc
                self._clear_pending()
                return

    def _require_handle(self) -> RuntimeHandle:
        if self._handle is None:
            raise RuntimeError("application is not started")
        return self._handle


__all__ = [
    "AgentApplication",
    "ApplicationState",
    "RuntimeFactory",
    "RuntimeHandle",
]
